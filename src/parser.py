# -*- coding: utf-8 -*-
"""
豆瓣页面里数据的抠取。

豆瓣的「正在热映」页是服务端直接把数据渲染进 HTML 的，没有现成的 JSON 接口，
所以只能自己从 HTML 里把电影信息捞出来。

没用 BeautifulSoup，因为这儿要抠的东西很固定，标准库里的 html.parser 就够了，
少一个第三方依赖，打包出来的 exe 也能小一点。
"""

from html.parser import HTMLParser

# 这些标签是自闭合的，后面没有 </xxx>，统计层级的时候不能算进去
VOID_TAGS = {
    "br", "img", "hr", "input", "meta", "link", "source",
    "area", "base", "col", "embed", "param", "track", "wbr",
}


class NowPlayingParser(HTMLParser):
    """
    解析 /cinema/nowplaying/beijing/ 这种页面，一次拿两样东西：

    cities: [{'name': '北京', 'uid': 'beijing', 'id': '108288'}, ...]
    movies: [{'id': '36778103', 'title': '悲惨世界', 'score': '8.3', ...}, ...]

    页面上其实有两块列表：「正在上映」和「即将上映」，两块的 li 长得一模一样，
    只有外层 div 的 id 不一样。这里只收 #nowplaying 里面的。
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cities = []
        self.movies = []

        self._div_level = 0        # 当前在第几层 div
        self._section_level = 0    # #nowplaying 所在的那一层，出了这层就不再收电影
        self._city = None          # 正在读的城市
        self._movie = None         # 正在读的电影

    # ---------- 内部小工具 ----------

    def _close_city(self):
        """一个 <a class="city-item"> 读完了，把城市存起来"""
        if self._city is None:
            return
        name = "".join(self._city["name"]).strip()
        if name and self._city["uid"]:
            self.cities.append({
                "name": name,
                "uid": self._city["uid"],
                "id": self._city["id"],
            })
        self._city = None

    def _close_movie(self):
        """一部电影读完了，存起来。没标题或者没 id 的就当没读到"""
        if self._movie is None:
            return
        # 豆瓣没评分的片子 data-score 是空的，偶尔会给个 0，统一成空字符串
        if self._movie["score"].strip() in ("0", "0.0"):
            self._movie["score"] = ""
        if self._movie["id"] and self._movie["title"]:
            self.movies.append(self._movie)
        self._movie = None

    # ---------- 下面三个是 HTMLParser 的钩子 ----------

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)

        # 自闭合标签单独处理，别影响层级统计
        if tag in VOID_TAGS:
            if tag == "img" and self._movie is not None and not self._movie["poster"]:
                self._movie["poster"] = attr.get("src", "")
            return

        if tag == "div":
            self._div_level += 1
            if attr.get("id") == "nowplaying":
                self._section_level = self._div_level
            return

        if tag == "a" and "city-item" in (attr.get("class") or ""):
            self._city = {"name": [], "uid": attr.get("uid", ""), "id": attr.get("id", "")}
            return

        if tag == "li" and "list-item" in (attr.get("class") or ""):
            # 只有「正在上映」那一段才要
            if self._section_level == 0:
                return
            self._close_movie()
            self._movie = {
                "id": attr.get("data-subject") or attr.get("id", ""),
                "title": attr.get("data-title", ""),
                "score": attr.get("data-score", ""),
                "year": attr.get("data-release", ""),
                "region": attr.get("data-region", ""),
                "duration": attr.get("data-duration", ""),
                "director": attr.get("data-director", ""),
                "actors": attr.get("data-actors", ""),
                "votes": attr.get("data-votecount", ""),
                "poster": "",
            }

    def handle_endtag(self, tag):
        if tag == "div" and self._div_level > 0:
            if self._div_level == self._section_level:
                # 走出 #nowplaying 了，把最后一部顺手存掉
                self._close_movie()
                self._section_level = 0
            self._div_level -= 1
            return

        if tag == "a" and self._city is not None:
            self._close_city()

    def handle_data(self, data):
        if self._city is not None:
            self._city["name"].append(data)

    def close(self):
        super().close()
        self._close_movie()
        self._close_city()


class DetailParser(HTMLParser):
    """
    只从详情页里抠两样东西：片名和剧情简介。

    评分、导演那些走 /j/subject_abstract 的 JSON 接口更稳，
    网页这边只是简介拿不到才用的。
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.intro = ""

        self._target = ""      # 正在抠哪个字段：title / intro / 空
        self._level = 0        # 抠的时候已经进到第几层标签
        self._buffer = []

    def _start_grab(self, kind, tag):
        self._target = kind
        self._level = 1
        self._buffer = []

    def _finish_grab(self):
        text = " ".join("".join(self._buffer).split())
        if self._target == "title":
            self.title = text
        elif self._target == "intro":
            self.intro = text
        self._target = ""
        self._buffer = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)

        if self._target:
            if tag not in VOID_TAGS:
                self._level += 1
            return

        # <span property="v:itemreviewed">片名</span>
        if tag == "span" and attr.get("property") == "v:itemreviewed":
            self._start_grab("title", tag)
            return

        # <span property="v:summary">剧情简介…</span>
        if attr.get("property") == "v:summary":
            self._start_grab("intro", tag)

    def handle_endtag(self, tag):
        if not self._target:
            return
        if tag in VOID_TAGS:
            return
        self._level -= 1
        if self._level <= 0:
            self._finish_grab()

    def handle_data(self, data):
        if self._target:
            self._buffer.append(data)

    def close(self):
        super().close()
        if self._target:
            self._finish_grab()
