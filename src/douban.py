# -*- coding: utf-8 -*-
"""
跟豆瓣打交道的一层，别的地方不要直接发请求。

用到的三个地址（都是抓豆瓣网页时看出来的，不是官方文档里的）：

1. 正在热映（按城市）
   https://movie.douban.com/cinema/nowplaying/beijing/
   服务端渲染的整页 HTML，城市用拼音拼在路径里

2. 搜索联想
   https://movie.douban.com/j/subject_suggest?q=关键词
   网页搜索框打字时就是请求它，返回 JSON 数组

3. 电影基本信息
   https://movie.douban.com/j/subject_abstract?subject_id=xxx
   也是 JSON，评分、导演、主演、类型、片长都在里面

详情页 https://movie.douban.com/subject/xxx/ 有时候会被豆瓣的风控挡到
sec.douban.com 去，所以简介是「能拿就拿，拿不到就算了」，不影响其它信息。
"""

import gzip
import http.cookiejar
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

from parser import DetailParser, NowPlayingParser

# 不带 User-Agent 豆瓣基本不给看，这里装成一个普通的 Chrome
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://movie.douban.com/cinema/nowplaying/",
}

NOWPLAYING_URL = "https://movie.douban.com/cinema/nowplaying/{city}/"
SUGGEST_URL = "https://movie.douban.com/j/subject_suggest"
ABSTRACT_URL = "https://movie.douban.com/j/subject_abstract"
SUBJECT_URL = "https://movie.douban.com/subject/{movie_id}/"

# 开一个带 cookie 的 opener，第一次访问页面时豆瓣会给个 bid cookie，
# 后面再请求详情页就像同一个浏览器了，不那么容易被当成爬虫
_cookie_jar = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar))


class DoubanError(Exception):
    """请求豆瓣出错，message 已经是可以直接给用户看的中文"""
    pass


def _fetch(url, timeout=12, retry=1):
    """
    发一个 GET，返回 (内容字符串, 最终地址)。

    失败会重试一次，还是不行就抛 DoubanError。
    最终地址要返回，是因为详情页可能被重定向到 sec.douban.com，
    上层需要知道到底有没有真的拿到目标页面。
    """
    last_error = None
    for _ in range(retry + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with _opener.open(req, timeout=timeout) as resp:
                data = resp.read()

                # 豆瓣有时候会压一下，没主动要也被压了，那就自己解开
                encoding = (resp.headers.get("Content-Encoding") or "").lower()
                if encoding == "gzip":
                    data = gzip.decompress(data)
                elif encoding == "deflate":
                    data = zlib.decompress(data)
                charset = resp.headers.get_content_charset() or "utf-8"
                return data.decode(charset, "ignore"), resp.geturl()
        except urllib.error.HTTPError as e:
            last_error = DoubanError("豆瓣返回了 %s，可能是访问太快被拦了，等一会儿再试" % e.code)
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            last_error = DoubanError("连不上豆瓣（%s），检查一下网络" % reason)
        except socket.timeout:
            last_error = DoubanError("豆瓣响应太慢，等会儿再试一次")
        except Exception as e:  # 兜一下，别让界面直接崩
            last_error = DoubanError("请求出错了：%s" % e)

        time.sleep(0.8)

    raise last_error


def _fetch_json(url, timeout=10):
    text, _ = _fetch(url, timeout=timeout)
    try:
        return json.loads(text)
    except ValueError:
        raise DoubanError("豆瓣返回的不是正常数据，可能被限制了")


def get_nowplaying(city_uid):
    """
    拿某个城市正在上映的电影。

    参数 city_uid 是豆瓣的城市拼音，比如 beijing / shanghai。
    返回 (城市列表, 电影列表)。
    """
    url = NOWPLAYING_URL.format(city=city_uid)
    html, final_url = _fetch(url)

    if "sec.douban.com" in final_url:
        raise DoubanError("豆瓣要求验证了，换个城市或者等几分钟再试")

    p = NowPlayingParser()
    p.feed(html)
    p.close()

    if not p.movies:
        raise DoubanError("这个城市暂时没读到电影，可能城市代码不对，或者豆瓣改版了")

    return p.cities, p.movies


def search_movies(keyword):
    """按关键词搜电影，返回的顺序就是豆瓣给的顺序"""
    query = urllib.parse.urlencode({"q": keyword})
    data = _fetch_json("%s?%s" % (SUGGEST_URL, query))

    movies = []
    for item in data:
        # 联想结果里也会混进演员、电视剧之类，只要电影
        if item.get("type") != "movie":
            continue
        movies.append({
            "id": str(item.get("id", "")),
            "title": item.get("title", ""),
            "score": "",          # 搜索接口不给评分，详情里才有
            "year": item.get("year", ""),
            "region": "",
            "duration": "",
            "director": "",
            "actors": "",
            "votes": "",
            "poster": item.get("img", ""),
        })
    return movies


def get_movie_detail(movie_id, title_hint=""):
    """
    拿一部电影的详情。

    先用 JSON 接口把能拿的都拿了，再试着抓详情页补上剧情简介。
    详情页抓不到不算错，简介给个空字符串就行。
    """
    detail = {
        "id": movie_id,
        "title": title_hint,
        "year": "",
        "score": "",
        "star": 0,
        "region": "",
        "duration": "",
        "directors": [],
        "actors": [],
        "types": [],
        "intro": "",
        "short_comment": "",
        "url": SUBJECT_URL.format(movie_id=movie_id),
    }

    data = _fetch_json("%s?subject_id=%s" % (ABSTRACT_URL, movie_id))
    subject = data.get("subject") or {}
    if not subject:
        raise DoubanError("豆瓣没返回这部电影的信息，可能已经下架了")

    detail["year"] = subject.get("release_year", "") or ""
    detail["score"] = subject.get("rate", "") or ""
    detail["star"] = subject.get("star", 0) or 0
    detail["region"] = subject.get("region", "") or ""
    detail["duration"] = subject.get("duration", "") or ""
    detail["directors"] = subject.get("directors") or []
    detail["actors"] = subject.get("actors") or []
    detail["types"] = subject.get("types") or []

    comment = subject.get("short_comment") or {}
    if isinstance(comment, dict):
        detail["short_comment"] = comment.get("content", "") or ""

    # 片名优先用列表里的（干净），没有就用接口给的
    if not detail["title"]:
        detail["title"] = subject.get("title", "") or ""

    # 再抓详情页，主要为了剧情简介
    try:
        html, final_url = _fetch(SUBJECT_URL.format(movie_id=movie_id), timeout=10, retry=0)
        if "sec.douban.com" not in final_url:
            p = DetailParser()
            p.feed(html)
            p.close()
            if p.intro:
                detail["intro"] = p.intro
            if not detail["title"] and p.title:
                detail["title"] = p.title
    except DoubanError:
        # 简介拿不到不影响评分那些，界面上提示一句就行
        pass

    return detail


def download_poster(url):
    """下载海报图片的原始字节，界面上再转成能显示的图"""
    if not url:
        return None
    req = urllib.request.Request(url, headers={
        "User-Agent": HEADERS["User-Agent"],
        "Referer": "https://movie.douban.com/",
    })
    with _opener.open(req, timeout=10) as resp:
        return resp.read()
# probe
