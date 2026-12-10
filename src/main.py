# -*- coding: utf-8 -*-
"""
豆瓣热映桌面版 —— 程序入口。

界面分三块：
上面一条工具栏（切城市、搜索），中间电影列表，最下面一行状态提示。

所有网络请求都丢到后台线程里做，结果用 root.after 回到主线程更新界面，
tkinter 不允许在别的线程里直接改控件。
"""

import threading
import tkinter as tk
from tkinter import ttk

import douban
from ui_detail import DetailWindow
from ui_list import MovieList

BG = "#f2f3f5"
TEXT = "#1f2328"
SUB_TEXT = "#8b949e"


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("豆瓣热映 - 桌面版")
        self.root.geometry("920x680")
        self.root.minsize(780, 560)
        self.root.configure(bg=BG)

        self.cities = []                # 城市列表，第一次加载之后才有
        self.city_uid_by_name = {}      # 城市名 -> 拼音
        self.city_name = "北京"
        self.city_uid = "beijing"

        self.nowplaying_movies = []     # 当前城市正在上映的
        self.nowplaying_ids = set()
        self._token = 0                 # 用来丢弃过期的请求结果

        self._build_ui()
        self.load_city(self.city_uid, self.city_name)

    # ---------- 界面 ----------

    def _build_ui(self):
        header = tk.Frame(self.root, bg="#ffffff")
        header.pack(fill="x")

        tk.Label(header, text="豆瓣热映", bg="#ffffff", fg=TEXT,
                 font=("微软雅黑", 14, "bold")).pack(side="left", padx=(16, 20), pady=12)

        tk.Label(header, text="城市", bg="#ffffff", fg=SUB_TEXT,
                 font=("微软雅黑", 9)).pack(side="left")

        self.city_box = ttk.Combobox(header, width=10, state="readonly",
                                     font=("微软雅黑", 9))
        self.city_box.pack(side="left", padx=(6, 10), pady=12)
        self.city_box.bind("<<ComboboxSelected>>", self._on_city_selected)

        ttk.Button(header, text="刷新", width=6,
                   command=self._on_refresh).pack(side="left", pady=12)

        # 搜索框放右边
        self.search_entry = tk.Entry(header, width=22, font=("微软雅黑", 10),
                                     relief="solid", bd=1)
        self.search_entry.pack(side="right", padx=(0, 16), pady=14)
        self.search_entry.bind("<Return>", lambda _e: self.do_search())

        ttk.Button(header, text="搜索", width=6,
                   command=self.do_search).pack(side="right", padx=(0, 6), pady=12)

        # 列表上方那行标题
        self.list_title = tk.Label(self.root, text="正在加载…", bg=BG, fg=TEXT,
                                   font=("微软雅黑", 11, "bold"), anchor="w")
        self.list_title.pack(fill="x", padx=16, pady=(12, 6))

        self.movie_list = MovieList(self.root, self._on_movie_click)
        self.movie_list.pack(fill="both", expand=True)

        self.status = tk.Label(self.root, text="数据来自豆瓣，仅作学习使用", bg="#ffffff",
                               fg=SUB_TEXT, font=("微软雅黑", 8), anchor="w")
        self.status.pack(fill="x", ipady=4)

    def _set_status(self, text):
        self.status.configure(text=text)

    # ---------- 城市 ----------

    def _on_city_selected(self, _event=None):
        name = self.city_box.get()
        uid = self.city_uid_by_name.get(name)
        if uid:
            self.search_entry.delete(0, "end")
            self.load_city(uid, name)

    def _on_refresh(self):
        # 有搜索词就重新搜，没有就重新拉当前城市
        if self.search_entry.get().strip():
            self.do_search()
        else:
            self.load_city(self.city_uid, self.city_name)

    def _fill_city_box(self):
        # 页面上「热门」和下面 A-Z 里会有重复的城市，按名字去个重
        names = []
        for city in self.cities:
            if city["name"] not in names:
                names.append(city["name"])
        self.city_box["values"] = names
        if self.city_name in names:
            self.city_box.set(self.city_name)

    def load_city(self, uid, name):
        """切到某个城市，重新拉这个城市正在上映的电影"""
        self.city_uid = uid
        self.city_name = name
        self.list_title.configure(text="正在加载%s的电影…" % name)
        self.movie_list.show_message("正在加载…")
        self._set_status("正在请求豆瓣…")

        token = self._next_token()

        def work():
            try:
                cities, movies = douban.get_nowplaying(uid)
                self.root.after(0, self._on_city_loaded, token, name, cities, movies)
            except douban.DoubanError as e:
                self.root.after(0, self._on_failed, token, str(e))
            except Exception as e:
                self.root.after(0, self._on_failed, token, "出错了：%s" % e)

        threading.Thread(target=work, daemon=True).start()

    def _on_city_loaded(self, token, name, cities, movies):
        if token != self._token:
            return  # 用户已经切到别的城市了，这批结果不要了

        if cities:
            self.cities = cities
            self.city_uid_by_name = {c["name"]: c["uid"] for c in cities}
            self._fill_city_box()

        self.nowplaying_movies = movies
        self.nowplaying_ids = set(m["id"] for m in movies)

        self.list_title.configure(text="%s · 正在热映（%d 部）" % (name, len(movies)))
        self.movie_list.show_movies(movies)
        self._set_status("数据来自豆瓣，仅作学习使用")

    # ---------- 搜索 ----------

    def do_search(self):
        keyword = self.search_entry.get().strip()
        if not keyword:
            # 搜索框清空了，就回到当前城市的列表
            self.load_city(self.city_uid, self.city_name)
            return

        self.list_title.configure(text="正在搜索「%s」…" % keyword)
        self.movie_list.show_message("正在搜索…")
        self._set_status("正在请求豆瓣…")

        token = self._next_token()

        def work():
            try:
                movies = douban.search_movies(keyword)
                self.root.after(0, self._on_search_done, token, keyword, movies)
            except douban.DoubanError as e:
                self.root.after(0, self._on_failed, token, str(e))
            except Exception as e:
                self.root.after(0, self._on_failed, token, "出错了：%s" % e)

        threading.Thread(target=work, daemon=True).start()

    def _on_search_done(self, token, keyword, movies):
        if token != self._token:
            return

        if not movies:
            self.list_title.configure(text="「%s」没搜到相关电影" % keyword)
            self.movie_list.show_message("换个词试试，比如输入片名的一部分")
            return

        self.list_title.configure(text="搜索结果「%s」（%d 部）" % (keyword, len(movies)))
        # 搜索结果里如果有本城正在上映的，就顺手标出来
        self.movie_list.show_movies(movies, self.nowplaying_ids)
        self._set_status("搜索用的是豆瓣的联想接口，看到的顺序和网页上一致")

    # ---------- 其它 ----------

    def _next_token(self):
        self._token += 1
        return self._token

    def _on_failed(self, token, message):
        if token != self._token:
            return
        self.list_title.configure(text="加载失败")
        self.movie_list.show_message(message)
        self._set_status(message)

    def _on_movie_click(self, movie):
        DetailWindow(self.root, movie)


def main():
    root = tk.Tk()
    try:
        # 高 DPI 屏幕上字会糊，这行能让界面清晰一点
        root.tk.call("tk", "scaling", 1.2)
    except tk.TclError:
        pass
    App(root)
    # 内容都摆好之后再定一次窗口大小，不然会被控件撑宽
    root.update_idletasks()
    root.geometry("920x680")
    root.mainloop()


if __name__ == "__main__":
    main()
