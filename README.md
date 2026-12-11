# 豆瓣热映 · 桌面版

看豆瓣「正在热映」电影的 Windows 桌面小工具：切城市、搜电影、点进去看详情。
数据实时从豆瓣网站取，本地不存库。

## 功能

- 打开就显示当前城市正在上映的电影（默认北京），带海报、评分、导演、主演、片长
- 顶部下拉框换城市，城市列表从豆瓣页面上读，不是写死的
- 搜索片名，结果里本城正在上映的会标一个「本城热映」
- 点任意一部弹详情：评分、导演、主演、类型、地区、片长、剧情简介、热门短评

## 技术栈

- **Python 3.8+**（开发用 3.12），界面用标准库自带的 **tkinter**，不引 PyQt 这类框架
- 网络请求用 **urllib**，HTML 解析用 **html.parser**，都是标准库，没有 requests 和 BeautifulSoup
- 海报显示依赖 **Pillow**，不装也能跑，只是没有图
- 打包用 **PyInstaller**，产出单文件 exe

## 本地运行

```bat
pip install -r requirements.txt
python src\main.py
```

## 打包成 exe

```bat
build.bat
```

手动等价于：

```bat
pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name DoubanHot src\main.py
```

产物在 `dist\DoubanHot.exe`，单个文件，拷到别的 Windows 机器上双击就能用。

## 目录结构

```
src/
  main.py        程序入口，主窗口：工具栏 + 列表 + 状态栏，城市切换和搜索也在这
  douban.py      所有网络请求，统一处理异常
  parser.py      把豆瓣页面拆成一条条电影数据
  ui_list.py     电影列表控件，顺带管海报的异步下载
  ui_detail.py   详情窗口
requirements.txt
build.bat
```

## 数据来源

| 用途 | 地址 |
| --- | --- |
| 正在热映 / 城市列表 | `movie.douban.com/cinema/nowplaying/{城市拼音}/` |
| 搜索 | `movie.douban.com/j/subject_suggest?q=关键词` |
| 基本信息 | `movie.douban.com/j/subject_abstract?subject_id=xxx` |
| 剧情简介 | `m.douban.com/rexxar/api/v2/movie/xxx`（要带 `Referer: https://m.douban.com/`） |

## 反爬与异常处理

- 带完整的浏览器请求头，用 cookiejar 保持 cookie，让请求看起来像正常访问
- 请求失败重试一次；网络请求全放后台线程，界面不卡
- 每个请求带序号，切城市时旧结果回来会被丢掉
- 海报按 img3 → img2 → img1 换域名重试，并用文件头确认拿到的是真图片
- 桌面详情页有风控，简介走手机版接口，详情页只做兜底

## 说明

数据来自豆瓣电影，仅供学习交流使用，请勿用于商业用途。
