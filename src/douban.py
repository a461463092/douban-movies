# -*- coding: utf-8 -*-
"""
跟豆瓣打交道的一层，别的地方不要直接发请求。

用到的地址（都是抓豆瓣网页时看出来的，不是官方文档里的）：

1. 正在热映（按城市）
   https://movie.douban.com/cinema/nowplaying/beijing/
   服务端渲染的整页 HTML，城市用拼音拼在路径里

2. 搜索联想
   https://movie.douban.com/j/subject_suggest?q=关键词
   网页搜索框打字时就是请求它，返回 JSON 数组

3. 电影基本信息
   https://movie.douban.com/j/subject_abstract?subject_id=xxx
   也是 JSON，评分、导演、主演、类型、片长都在里面，很稳

4. 电影详情（手机版）
   https://m.douban.com/rexxar/api/v2/movie/xxx
   桌面详情页有风控，经常直接跳到验证页，简介就抓不到。
   手机版这个接口反而干净，简介、评分、演员、类型一次全给。
   代价是请求头里必须带 m.douban.com 的 Referer，不带就返回 400。

所以取详情的顺序是：先用 3 打底，再用 4 补上简介，两条都失败才去啃网页。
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
REXXAR_URL = "https://m.douban.com/rexxar/api/v2/movie/{movie_id}"
MOBILE_HOME = "https://m.douban.com/"

# 手机版接口要求的请求头，Referer 必须是 m.douban.com 开头的
MOBILE_HEADERS = dict(HEADERS)
MOBILE_HEADERS["Referer"] = MOBILE_HOME
MOBILE_HEADERS["Accept"] = "application/json"

# 开一个带 cookie 的 opener，第一次访问页面时豆瓣会给个 bid cookie，
# 后面再请求就像同一个浏览器了，不那么容易被当成爬虫
_cookie_jar = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_cookie_jar))

_mobile_ready = False   # 有没有去 m.douban.com 拿过 cookie


class DoubanError(Exception):
    """请求豆瓣出错，message 已经是可以直接给用户看的中文"""
    pass


def _fetch(url, timeout=12, retry=1, headers=None):
    """
    发一个 GET，返回 (内容字符串, 最终地址)。

    失败会重试一次，还是不行就抛 DoubanError。
    最终地址要返回，是因为详情页可能被重定向到 sec.douban.com，
    上层需要知道到底有没有真的拿到目标页面。
    """
    last_error = None
    for _ in range(retry + 1):
        try:
            req = urllib.request.Request(url, headers=headers or HEADERS)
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


def _fetch_json(url, timeout=10, headers=None, retry=1):
    text, _ = _fetch(url, timeout=timeout, headers=headers, retry=retry)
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
    拿一部电影的详情，三个来源依次上：

    1. subject_abstract：最稳，先把评分、导演、演员、类型这些打底
    2. m.douban.com 的手机版接口：把简介补上，顺便修一下不完整的字段
    3. 桌面详情页：前两条都没简介时才去啃 HTML（大概率被风控挡）

    只要第 1 步成功了就算成功，后面两条拿不到也照样返回。
    """
    detail = _detail_base(movie_id, title_hint)

    rexxar = _try_rexxar(movie_id)
    if rexxar:
        _fill_from_rexxar(detail, rexxar)

    if not detail["intro"]:
        _try_page_intro(detail, movie_id)

    return detail


def _detail_base(movie_id, title_hint):
    """打底：走 subject_abstract，这个接口基本不会被挡"""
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

    if not detail["title"]:
        detail["title"] = subject.get("title", "") or ""

    return detail


def _try_rexxar(movie_id):
    """试一把手机版接口，成功了返回原始 dict，不行返回 None"""
    global _mobile_ready

    try:
        if not _mobile_ready:
            # 先去 m.douban.com 走一圈，让 cookie 里带上它自己的 bid，
            # 后面调接口才像正常访问过手机版页面的人
            try:
                _fetch(MOBILE_HOME, timeout=8, retry=0, headers=MOBILE_HEADERS)
            except DoubanError:
                pass
            _mobile_ready = True

        data = _fetch_json(REXXAR_URL.format(movie_id=movie_id),
                           timeout=10, headers=MOBILE_HEADERS, retry=0)
    except DoubanError:
        return None

    if not isinstance(data, dict) or not data.get("id"):
        return None
    return data


def _fill_from_rexxar(detail, data):
    """把手机版接口返回的东西合并进 detail。这一步只是拼装，可以单独测"""
    rating = data.get("rating") or {}
    if rating.get("value"):
        detail["score"] = "%.1f" % float(rating["value"])
        detail["star"] = rating.get("star_count") or 0

    if data.get("year"):
        detail["year"] = str(data["year"])

    countries = data.get("countries") or []
    if countries:
        detail["region"] = " / ".join(countries)

    durations = data.get("durations") or []
    if durations:
        detail["duration"] = " / ".join(durations)

    directors = [d.get("name", "") for d in (data.get("directors") or []) if d.get("name")]
    if directors:
        detail["directors"] = directors

    actors = [a.get("name", "") for a in (data.get("actors") or []) if a.get("name")]
    if actors:
        detail["actors"] = actors

    if data.get("genres"):
        detail["types"] = data["genres"]

    if data.get("title"):
        detail["title"] = data["title"]

    intro = data.get("intro") or ""
    if intro:
        detail["intro"] = intro.strip()


def _try_page_intro(detail, movie_id):
    """兜底：去桌面详情页里找 property="v:summary" 那段"""
    try:
        html, final_url = _fetch(SUBJECT_URL.format(movie_id=movie_id), timeout=10, retry=0)
    except DoubanError:
        return

    if "sec.douban.com" in final_url:
        return

    p = DetailParser()
    p.feed(html)
    p.close()

    if p.intro:
        detail["intro"] = p.intro


# 豆瓣的海报放在这几个镜像域名上，同一个文件每个域名都有
POSTER_HOSTS = ("img3", "img2", "img1", "img9")   # 按实测的靠谱程度排，img3 最稳


def _looks_like_image(data):
    """看开头几个字节是不是真的图片，防止把豆瓣的错误页当成海报"""
    if not data:
        return False
    return (data[:3] == b"\xff\xd8\xff"            # jpg
            or data[:8] == b"\x89PNG\r\n\x1a\n"     # png
            or data[:4] == b"RIFF"                  # webp
            or data[:6] in (b"GIF87a", b"GIF89a"))


def _mirror_urls(url):
    """把这个图片地址换成其它镜像域名的地址，不是豆瓣图床就返回空列表"""
    parts = urllib.parse.urlsplit(url)
    if not parts.netloc.endswith("doubanio.com"):
        return []

    current = parts.netloc.split(".")[0]
    urls = []
    for host in POSTER_HOSTS:
        if host == current:
            continue
        urls.append(urllib.parse.urlunsplit(parts._replace(netloc=host + ".doubanio.com")))
    return urls


def download_poster(url):
    """
    下载海报图片的原始字节，界面上再转成能显示的图。

    豆瓣的海报在 img1/img2/img3/img9 几个镜像域名上，同一个文件每个域名都有。
    实测 img9 有时候会抽风返回 418，同一个地址换到 img3 就能正常出图，
    所以碰到失败就换个域名再试，别因为一个域名犯病整部电影就没封面。

    全都拿不到就返回 None，界面上留个灰块，不影响别的信息。
    """
    if not url:
        return None

    for candidate in [url] + _mirror_urls(url):
        try:
            req = urllib.request.Request(candidate, headers={
                "User-Agent": HEADERS["User-Agent"],
                "Referer": "https://movie.douban.com/",
            })
            with _opener.open(req, timeout=8) as resp:
                data = resp.read()
            if _looks_like_image(data):
                return data
        except Exception:
            # 这个域名不行，换下一个
            continue

    return None