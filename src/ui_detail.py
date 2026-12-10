# -*- coding: utf-8 -*-
"""
点某部电影弹出来的详情窗口。

窗口先开出来显示「正在加载」，数据在后台线程拿，
拿回来再填进去，这样点一下不会觉得卡。
"""

import io
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

import douban

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

BG = "#ffffff"
TEXT = "#1f2328"
SUB_TEXT = "#8b949e"
SCORE = "#e09015"

POSTER_W = 160
POSTER_H = 225


class DetailWindow(tk.Toplevel):
    def __init__(self, master, movie):
        super().__init__(master)
        self.movie = movie
        self.configure(bg=BG)
        self.title(movie.get("title") or "电影详情")
        self.geometry("560x640")
        self.minsize(520, 560)
        self.resizable(True, True)

        self._poster_photo = None
        self._poster_label = None

        self._build()
        self._load_detail()

    # ---------- 界面 ----------

    def _build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=18, pady=(18, 8))

        # 海报先放一个和图片一样大的灰块，图回来了再塞进去
        box = tk.Frame(top, bg="#dcdfe3", width=POSTER_W, height=POSTER_H)
        box.pack(side="left")
        box.pack_propagate(False)
        self._poster_label = tk.Label(box, bg="#dcdfe3")
        self._poster_label.pack(fill="both", expand=True)

        right = tk.Frame(top, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(16, 0), anchor="n")

        self.title_label = tk.Label(right, text=self.movie.get("title", ""), bg=BG, fg=TEXT,
                                    font=("微软雅黑", 15, "bold"), anchor="w",
                                    justify="left", wraplength=320)
        self.title_label.pack(fill="x", anchor="w")

        self.score_label = tk.Label(right, text="", bg=BG, fg=SCORE,
                                    font=("微软雅黑", 22, "bold"), anchor="w")
        self.score_label.pack(fill="x", anchor="w", pady=(6, 0))

        self.info_label = tk.Label(right, text="", bg=BG, fg=TEXT,
                                   font=("微软雅黑", 9), anchor="w", justify="left",
                                   wraplength=320)
        self.info_label.pack(fill="x", anchor="w", pady=(8, 0))

        self.tip_label = tk.Label(right, text="正在加载详情…", bg=BG, fg=SUB_TEXT,
                                  font=("微软雅黑", 9), anchor="w", justify="left",
                                  wraplength=320)
        self.tip_label.pack(fill="x", anchor="w", pady=(10, 0))

        tk.Label(self, text="剧情简介", bg=BG, fg=TEXT,
                 font=("微软雅黑", 10, "bold"), anchor="w").pack(fill="x", padx=18, pady=(10, 4))

        self.intro_text = tk.Text(self, height=9, wrap="char", bd=0, bg="#fafafa",
                                  fg="#333333", font=("微软雅黑", 10),
                                  padx=10, pady=8, state="disabled")
        self.intro_text.pack(fill="both", expand=True, padx=18)

        bottom = tk.Frame(self, bg=BG)
        bottom.pack(fill="x", padx=18, pady=12)

        ttk.Button(bottom, text="在浏览器里打开豆瓣页面",
                   command=self._open_in_browser).pack(side="left")
        ttk.Button(bottom, text="关闭", command=self.destroy).pack(side="right")

    def _set_intro(self, text):
        self.intro_text.configure(state="normal")
        self.intro_text.delete("1.0", "end")
        self.intro_text.insert("1.0", text)
        self.intro_text.configure(state="disabled")
        self.intro_text.yview_moveto(0)

    # ---------- 数据 ----------

    def _load_detail(self):
        thread = threading.Thread(target=self._work, daemon=True)
        thread.start()

    def _work(self):
        try:
            detail = douban.get_movie_detail(self.movie["id"], self.movie.get("title", ""))
        except douban.DoubanError as e:
            self._safe_after(self._fill_error, str(e))
        except Exception as e:
            self._safe_after(self._fill_error, "出错了：%s" % e)
        else:
            self._safe_after(self._fill, detail)

    def _safe_after(self, func, *args):
        """窗口被关掉之后 after 会抛 TclError，这里直接忽略"""
        try:
            self.after(0, func, *args)
        except tk.TclError:
            pass

    def _fill(self, detail):
        if not self.winfo_exists():
            return

        self.title_label.configure(text=detail["title"] or self.movie.get("title", ""))

        if detail["score"]:
            self.score_label.configure(text=detail["score"])
        else:
            self.score_label.configure(text="暂无评分", font=("微软雅黑", 12), fg=SUB_TEXT)

        lines = []
        head = " · ".join([x for x in [detail["year"], detail["region"], detail["duration"]] if x])
        if head:
            lines.append(head)
        if detail["directors"]:
            lines.append("导演：" + "、".join(detail["directors"]))
        if detail["actors"]:
            lines.append("主演：" + "、".join(detail["actors"][:5]))
        if detail["types"]:
            lines.append("类型：" + "、".join(detail["types"]))
        self.info_label.configure(text="\n".join(lines))

        if detail["short_comment"]:
            self.tip_label.configure(text="热评：" + detail["short_comment"])
        else:
            self.tip_label.configure(text="")

        if detail["intro"]:
            self._set_intro(detail["intro"])
        else:
            self._set_intro("简介这次没拿到。\n豆瓣的两个接口都没给出来，多半是网络抖了一下，"
                            "关掉重新点一次这部电影试试；还不行就点下面的按钮去网页上看。")

        self._load_poster(self.movie.get("poster", ""))

    def _fill_error(self, message):
        if not self.winfo_exists():
            return
        self.tip_label.configure(text="加载失败：" + message)
        self._set_intro("没拿到简介。")
        self._load_poster(self.movie.get("poster", ""))

    def _load_poster(self, url):
        if not HAS_PIL or not url:
            return

        def work():
            try:
                data = douban.download_poster(url)
                if data:
                    self._safe_after(show, data)
            except Exception:
                pass

        def show(data):
            if not self.winfo_exists():
                return
            try:
                image = Image.open(io.BytesIO(data)).convert("RGB")
                image = image.resize((POSTER_W, POSTER_H), Image.LANCZOS)
                photo = ImageTk.PhotoImage(image)
            except Exception:
                return
            self._poster_photo = photo
            self._poster_label.configure(image=photo, width=0, height=0)

        threading.Thread(target=work, daemon=True).start()

    def _open_in_browser(self):
        webbrowser.open("https://movie.douban.com/subject/%s/" % self.movie["id"])
