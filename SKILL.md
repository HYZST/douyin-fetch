---
name: douyin-fetch
description: >-
  从抖音分享链接/分享文案下载无水印视频（mp4）与图文作品原图（图集），
  自动识别 /video/ 与 /note/ 类型。支持短链、长链、纯作品 ID、整段分享口令、
  批量列表，多通道自动降级（SSR → 公开解析 API → 本地浏览器无头渲染 → yt-dlp）。
---

# 抖音链接收割（视频 + 图文）

把一段抖音分享文案变成本地文件。视频拿无水印 mp4（挑最高码率），图文拿图集图片；
输入可以是整段口令、短链、长链或纯 `aweme_id`。

## 什么时候用

- 用户贴了 `v.douyin.com/...` 短链、`douyin.com/video/<id>`、`douyin.com/note/<id>`，
  或 App 里复制出来的「7.43 复制打开抖音，看看【某某的作品】…」整段文字。
- 需求是「下载/保存/扒下来/存到某目录」这类**取样到本地**的动作。
- 批量：给一个 txt，每行一条链接，一次跑完。

不适用：直播流、私密/仅好友可见作品、需要登录态的评论或私信数据。

## 怎么跑

```bash
# 下载到当前目录（默认）
python scripts/douyin_fetch.py "<分享文案或链接>"

# 指定输出目录（Windows 路径加引号）
python scripts/douyin_fetch.py "https://v.douyin.com/XXXXXX/" -o "D:\pro\音乐视频"

# 视频顺带存背景音乐
python scripts/douyin_fetch.py "<链接>" -o "<目录>" --music

# 只解析不下载（先看会产出什么文件）
python scripts/douyin_fetch.py "<链接>" --dry-run

# 批量（文件里每行一条，支持 # 注释）
python scripts/douyin_fetch.py --batch links.txt -o "<目录>"

# 通道健康自检（换机器/接口失效时先跑这个）
python scripts/douyin_fetch.py --check

# 给程序读结果
python scripts/douyin_fetch.py "<链接>" --json
```

零第三方依赖，只用 Python 3.10+ 标准库。脚本结束码：`0` 成功，`1` 有失败或部分失败。

## 产出长什么样

```
<输出目录>/
├── dam_好解压#听歌10000分钟_7713395060531908837.mp4        # 视频：作者_标题_ID.mp4
├── dam_好解压#听歌10000分钟_7713395060531908837.mp3        # 仅 --music 时
└── 图文作者_三张图的图文笔记_7431266008815910153/          # 图文：一个作品一个目录
    ├── 01.jpeg
    ├── 02.jpeg
    └── 03.jpeg
```

命名规则：`作者_标题_aweme_id`，非法字符（`\ / : * ? " < > |`）会被去掉，标题截断到 40 字。

## 通道与降级顺序

脚本按下面顺序自动尝试，前一条通就不往后走：

| # | 通道 | 说明 |
|---|------|------|
| 1 | `ssr` | 抓 `iesdouyin.com/share/...` 的 `_ROUTER_DATA`。最轻最快，抖音目前对无 cookie 请求返回空壳页，通常秒失败。 |
| 2 | `api` | 公开解析接口（见 `references/channels.md` 的接口池）。公益接口，会限流或临时失效。 |
| 3 | `chrome` | **本地 Chrome/Edge 无头渲染**，让页面自己完成签名，从渲染后的 DOM 里取 `douyinvod.com` 直链或图片地址。自建、不依赖第三方，通常 20~40 秒。 |
| 4 | `yt-dlp` | 本机装了 yt-dlp 时的兜底；Chrome 的 cookie 常被 DPAPI 加密读不出来，可用 `--cookies cookies.txt` 手动给。 |

`--no-chrome` / `--no-ytdlp` 可以关掉对应通道。

## 三个必须知道的坑

1. **抖音对失效路径不报错，会静默回落到推荐流。**
   所以脚本用页面里的 `canonical` / `awemeId` 校验「这页是不是该作品」。校验不过就换通道，
   绝不把推荐流里的视频当成果。别把这个校验删了。

2. **视频直链 1~2 小时过期。**
   报「直链全部下载失败」时不要修代码，重跑一次拿新链即可。

3. **图片原图 URL 的签名覆盖整条路径，不能改 `tplv-` 模板。**
   把 `:640:480:q80.webp` 改大或去掉 `~tplv-` 段都会 403。
   原图只能来自接口（第 2 通道）给出的 `images[].url_list`；第 3 通道拿到的是页面渲染尺寸。

## 排错

| 现象 | 处理 |
|---|---|
| `短链展开失败` | 链接过期或被平台拦截，让用户重新复制分享文案 |
| `解析通道全部失败` | 第 2 通道挂了，正常会继续走第 3 通道；若第 3 也失败，看下一行 |
| `没找到 Chrome/Edge` | 装 Chrome，或设环境变量 `DOUYIN_CHROME=<浏览器 exe 绝对路径>` |
| `页面里没有该作品` | 作品被删/私密，或 ID 来自 `/note/` 却填进了 `/video/`（脚本会自动两个都试） |
| `yt-dlp: Fresh cookies ...` | 需要访问 cookie：从浏览器导出 `cookies.txt`，加 `--cookies` |
| 图片大量 403 | 图片直链已过期或通道拿错了页面，重跑；仍失败说明该页是回落的推荐流 |

## 维护

外部接口随时会变。通道失效时先跑 `--check` 看是哪一层断了，
再按 `references/channels.md` 换接口或自建（自建服务端最稳，一次投入长期可用）。
