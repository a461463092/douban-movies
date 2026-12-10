# -*- coding: utf-8 -*-
"""
电影列表的界面。

就是一个能滚动的区域，里面一行放一部电影：
左边海报，右边片名、评分、导演主演这些。

海报是网络图片，所以单独开几条线程在后台下，下好了再往界面上贴，
不然一次性下几十张图，窗口会先卡住好几秒。
"""

import io
import queue
import threading
import tkinter as tk
from tkinter import ttk

import douban

# 有 Pillow 就显示海报，没有也能跑，只是海报位置是个灰块。
# 这样即使用户懒得装依赖，软件也不会直接报错退出。
try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

POSTER_W = 92
POSTER_H = 130
TEXT_WIDTH = 600      # 右边文字最多占这么宽，超了就换行，免得把窗口撑大

BG = "#f2f3f5"
CARD_BG = "#ffffff"
CARD_HOVER = "#f5f8fd"
TEXT = "#1f2328"
SUB_TEXT = "#8b949e"
SCORE = "#e09015"
BORDER = "#e6e8eb"


class PosterLoader:
    """后台下海报。主线程只负责把下好的字节转成图片贴上去。"""

    def __init__(self, root, workers=4):
        self._root = root
        self._cache = {}
        self._queue = queue.Queue()
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def load(self, url, callback):
        if not url:
            return
        if url in self._cache:
            callback(self._cache[url])
            return
        self._queue.put((url, callback))

    def _work(self):
        while True:
            url, callback = self._queue.get()
            try:
                data = douban.download_poster(url)
            except Exception:
                # 海报下不到就算了，不影响别的功能
                continue

            if not data:
                continue

            # tkinter 不是线程安全的，转图片和贴图都得回主线程做
            try:
                self._root.after(0, self._make_photo, url, data, callback)
            except tk.TclError:
                # 窗口已经关了，这条线程也不用再待着
                return

    def _make_photo(self, url, data, callback):
        try:
            image = Image.open(io.BytesIO(data)).convert("RGB")
            image = image.resize((POSTER_W, POSTER_H), Image.LANCZOS)
            photo = ImageTk.PhotoImage(image)
        except Exception:
            return

        # 缓存别无限涨，太多了就把旧的清掉重新下
        if len(self._cache) > 400:
            self._cache.clear()
        self._cache[url] = photo

        try:
            callback(photo)
        except tk.TclError:
            # 卡片刚好被刷新掉了，这张图就不要了
            pass


class MovieList(ttk.Frame):
    """能滚动的电影列表，点某一行会回调 on_click(movie)"""

    def __init__(self, master, on_click):
        super().__init__(master)
        self.on_click = on_click
        self._loader = PosterLoader(self.winfo_toplevel()) if HAS_PIL else None

        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.inner = tk.Frame(self.canvas, bg=BG)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    # ---------- 滚动 ----------

    def _on_inner_configure(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        # 里面那层跟着窗口一起变宽，卡片才能占满
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_mousewheel(self, event):
        if not self.winfo_exists():
            return
        # 鼠标得在自己身上才滚，不然会把详情窗口一起带着滚
        widget = self.winfo_containing(event.x_root, event.y_root)
        while widget is not None:
            if widget is self:
                self.canvas.yview_scroll(int(-event.delta / 120), "units")
                return
            widget = getattr(widget, "master", None)

    # ---------- 显示数据 ----------

    def show_movies(self, movies, current_city_ids=None):
        """把电影铺到列表里。current_city_ids 是用来标「本城热映」的"""
        self._clear()
        current_city_ids = current_city_ids or set()

        if not movies:
            self.show_message("这里什么都没有，换个城市或者换个词试试")
            return

        for movie in movies:
            self._add_card(movie, movie["id"] in current_city_ids)

        self.canvas.yview_moveto(0)

    def show_message(self, text):
        """加载中、出错这种就显示一行字"""
        self._clear()
        tk.Label(self.inner, text=text, bg=BG, fg=SUB_TEXT, wraplength=700,
                 font=("微软雅黑", 11)).pack(pady=60)

    def _clear(self):
        for child in self.inner.winfo_children():
            child.destroy()

    def _add_card(self, movie, is_local):
        card = tk.Frame(self.inner, bg=CARD_BG, cursor="hand2",
                        highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", padx=12, pady=5)

        # 海报先占个灰块，图下回来了再替换
        box = tk.Frame(card, bg="#dcdfe3", width=POSTER_W, height=POSTER_H)
        box.pack(side="left", padx=10, pady=10)
        box.pack_propagate(False)
        poster = tk.Label(box, bg="#dcdfe3")
        poster.pack(fill="both", expand=True)
        if self._loader is not None:
            # 图下回来了就把灰块换成图片
            self._loader.load(movie["poster"],
                              lambda photo, lb=poster: self._set_poster(lb, photo))

        info = tk.Frame(card, bg=CARD_BG)
        info.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=10)

        title_row = tk.Frame(info, bg=CARD_BG)
        title_row.pack(fill="x")

        title = movie.get("title") or "（没有片名）"
        tk.Label(title_row, text=title, bg=CARD_BG, fg=TEXT, wraplength=TEXT_WIDTH,
                 font=("微软雅黑", 12, "bold"), anchor="w").pack(side="left")

        if is_local:
            tk.Label(title_row, text="本城热映", bg="#eaf6ee", fg="#2f9e44",
                     font=("微软雅黑", 8), padx=6).pack(side="left", padx=8)

        score = movie.get("score") or ""
        if score:
            tk.Label(title_row, text=score, bg=CARD_BG, fg=SCORE,
                     font=("微软雅黑", 13, "bold")).pack(side="right")
        else:
            tk.Label(title_row, text="暂无评分", bg=CARD_BG, fg=SUB_TEXT,
                     font=("微软雅黑", 9)).pack(side="right")

        director = movie.get("director") or ""
        actors = movie.get("actors") or ""
        if director:
            tk.Label(info, text="导演：" + director, bg=CARD_BG, fg=SUB_TEXT,
                     font=("微软雅黑", 9), anchor="w", wraplength=TEXT_WIDTH,
                     justify="left").pack(fill="x", pady=(6, 0))
        if actors:
            text = self._cut("主演：" + actors.replace(" / ", "、"), 46)
            tk.Label(info, text=text, bg=CARD_BG, fg=SUB_TEXT, font=("微软雅黑", 9),
                     anchor="w", wraplength=TEXT_WIDTH,
                     justify="left").pack(fill="x", pady=(2, 0))

        bits = [movie.get("year"), movie.get("region"), movie.get("duration")]
        line = " · ".join([b for b in bits if b])
        if line:
            tk.Label(info, text=line, bg=CARD_BG, fg=SUB_TEXT, wraplength=TEXT_WIDTH,
                     font=("微软雅黑", 9), anchor="w").pack(fill="x", pady=(4, 0))

        self._bind_card(card, movie)

    def _set_poster(self, label, photo):
        """
        把下好的图片贴到卡片上。

        图片是后台慢慢下的，等的这会儿用户可能已经切了城市，
        原来那张卡片连着 label 一起被销毁了。这时候再 configure 会报
        invalid command name，所以先问一下控件还在不在。
        """
        try:
            if label.winfo_exists():
                label.configure(image=photo)
        except tk.TclError:
            pass

    def _cut(self, text, length):
        """太长就截断，加个省略号，免得多行把卡片撑变形"""
        return text if len(text) <= length else text[:length] + "…"

    def _bind_card(self, widget, movie):
        widget.bind("<Button-1>", lambda _e: self.on_click(movie))
        widget.bind("<Enter>", lambda _e: self._hover(widget, True))
        widget.bind("<Leave>", lambda _e: self._hover(widget, False))
        for child in widget.winfo_children():
            self._bind_card(child, movie)

    def _hover(self, card, inside):
        if not inside:
            # 指针只是移到卡片里的其它控件上，不算离开
            x, y = card.winfo_pointerxy()
            target = card.winfo_containing(x, y)
            while target is not None:
                if target is card:
                    return
                target = getattr(target, "master", None)
        self._paint(card, CARD_HOVER if inside else CARD_BG)

    def _paint(self, widget, color):
        """把卡片里所有控件的底色一起换，看起来才像整块在变"""
        try:
            widget.configure(bg=color)
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            self._paint(child, color)
