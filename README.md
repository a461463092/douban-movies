# 豆瓣热映 · 桌面版

一个 Windows 桌面小工具，用来看豆瓣「正在热映」的电影：切城市、搜电影、点进去看详情。

数据全部实时从豆瓣电影网站取，本地不存数据库，也不缓存列表。

## 功能

- 打开就是当前城市正在上映的电影列表（默认北京），带海报、评分、导演、主演、片长
- 顶部下拉框可以换城市，城市列表不是写死的，是从豆瓣页面上读下来的
- 搜索框输入片名的一部分就能搜，搜到的结果里如果本城正在上映会标一个「本城热映」
- 点任意一部电影弹出详情窗：评分、导演、主演、类型、地区、片长、剧情简介、热门短评
- 详情窗里有按钮可以直接在浏览器打开豆瓣原页面

## 运行环境

- Windows 10 / 11
- Python 3.8 以上（开发时用的是 3.12）
- 依赖只有一个 Pillow，用来显示海报。**不装也能跑**，只是海报位置是个灰块
- 不需要 requests、BeautifulSoup，网络请求和 HTML 解析都用的 Python 自带的库

## 本地跑起来

```bat
pip install -r requirements.txt
python src\main.py
```

想跳过装依赖直接试，`python src\main.py` 也能启动，只是没海报。

## 打包成 exe

双击 `build.bat`，或者手动执行：

```bat
pip install -r requirements.txt
pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name DoubanHot src\main.py
```

打好的文件在 `dist\DoubanHot.exe`，单个 exe，拷到别的 Windows 机器上直接双击就能用。

> 打包时 `--windowed` 是不要黑框命令行窗口，`--onefile` 是合成一个文件。
> 第一次打包会慢一点，PyInstaller 要把 Python 解释器和 Pillow 一起塞进去。

## 目录结构

```
src/
  main.py        程序入口，主窗口：工具栏 + 列表 + 状态栏，城市切换和搜索的逻辑也在这
  douban.py      所有跟豆瓣打交道的代码：发请求、拼地址、统一处理异常
  parser.py      解析 HTML，把豆瓣页面拆成一条条电影数据
  ui_list.py     电影列表控件（可滚动），顺带管海报的异步下载
  ui_detail.py   详情窗口
requirements.txt
build.bat
```

## 用到的豆瓣接口

这几个地址是抓豆瓣网页时看出来的，不是官方文档里的东西，随时可能变。

| 用途 | 地址 | 说明 |
| --- | --- | --- |
| 正在热映 | `movie.douban.com/cinema/nowplaying/{城市拼音}/` | 服务端渲染的整页 HTML，城市用拼音拼在路径里，比如 `beijing`、`shanghai` |
| 城市列表 | 同上，页面里的 `#cities-list` | 每个城市是 `<a class="city-item" uid="beijing" id="108288">北京</a>`，uid 就是路径里要用的拼音 |
| 电影列表 | 同上，页面里的 `#nowplaying` | 每部电影是一个 `<li class="list-item">`，片名、评分、导演、主演、片长都写在 `data-*` 属性里，不用再去解析里面的标签 |
| 搜索 | `movie.douban.com/j/subject_suggest?q=关键词` | 返回 JSON 数组，豆瓣网页的搜索框打字时请求的就是它 |
| 基本信息 | `movie.douban.com/j/subject_abstract?subject_id=xxx` | 返回 JSON，评分、导演、主演、类型、地区、片长都在里面 |
| 剧情简介 | `m.douban.com/rexxar/api/v2/movie/xxx` | 手机版豆瓣用的接口，简介在 `intro` 字段里，还顺带给了评分、演员、类型。**请求头必须带 `Referer: https://m.douban.com/`**，不带直接返回 400 |
| 详情页（兜底） | `movie.douban.com/subject/xxx/` | 只有上面两个都拿不到简介时，才去这个 HTML 里找 `property="v:summary"`。它经常被风控重定向到 `sec.douban.com` |

几个抓页面时踩到的点：

1. 列表页里「正在上映」和「即将上映」两块用的是一模一样的 `<li class="list-item">`，只能靠外层 `div` 的 id 区分，所以解析器里专门记了层级，只收 `#nowplaying` 里面的。
2. 豆瓣的评分有两种情况：有评分时 `data-score` 是 `"8.3"`，没有时是空字符串，界面上要显示「暂无评分」而不是空白。
3. 详情页有时会被风控重定向到 `sec.douban.com` 的验证页，这时候简介就拿不到了。

## 反爬和异常处理

这块没什么花活，就是让请求看起来正常一点，出错了别让界面崩：

- **带上完整的浏览器请求头**，User-Agent、Accept、Accept-Language、Referer 都写了，一个裸的 `Python-urllib/3.x` 基本会被直接拒绝
- **保持 cookie**，用 `http.cookiejar` 开了一个带 cookie 的 opener。第一次请求列表页时豆瓣会下发 `bid`，后面请求详情页就是同一个"浏览器"了
- **请求失败重试一次**，超时、连接失败、5xx 都算，隔 0.8 秒再来一次，还不行就抛一个带中文说明的异常上去
- **所有网络请求都在后台线程**，界面不会卡住；请求结果回来时用 `after()` 切回主线程再改控件，tkinter 不允许跨线程操作
- **每个请求带一个序号**，用户连着点两次切换城市时，先发出去的那次结果如果后回来会被丢掉，不会出现"点了上海却显示北京"的情况
- **出错只影响当前操作**，列表上方和状态栏会写明是超时、被拦还是城市没数据，用户可以点「刷新」再来
- **海报单独下载**，四线程排队慢慢下，某张图挂了就让它空着，不影响文字信息
- **贴图前先确认控件还在**：海报是异步下的，等图片回来的时候用户可能已经切了城市，原来那张卡片连着控件一起被销毁了，这时候再 `configure` 会报 `invalid command name`。所以贴之前先 `winfo_exists()` 问一句，窗口整个关掉时后台线程也直接退出

## 已知问题和取舍

- 简介优先走手机版接口，正常情况都能拿到。万一手机版也被挡了，会退回去啃详情页 HTML，两条都不行才显示「简介这次没拿到」，界面上会给出提示和「去网页看」的按钮，评分那些不受影响。
- 城市下拉框里是页面上全部 300 多个城市，没有做输入过滤，因为 Combobox 本身可以按键盘首字母跳。
- 没有做本地缓存，每次切城市都重新请求。数据量很小，几十 KB，做缓存反而容易看到过期数据。
- 只做了电影，电视剧、综艺不在范围内。

## 说明

数据来自豆瓣电影，仅供学习交流使用，请勿用于商业用途。请求频率保持在一分钟几十次以内，不会给豆瓣造成压力。
