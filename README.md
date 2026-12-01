# douyin-fetch

> 把一段抖音分享文案变成本地文件：无水印视频（mp4）+ 图文作品原图（图集）。

一个面向 AI Agent 的 skill（同时也能当普通命令行工具用），纯 Python 标准库实现，零第三方依赖。

```
7.43 复制打开抖音，看看【某某的作品】这个视频真的绝了 https://v.douyin.com/AbCdEfG/ …
        ↓
某某_这个视频真的绝了_7000000000000000001.mp4      （mp4，无水印，自动挑最高码率）
```

## 特性

- **视频 / 图文通吃**：自动识别 `/video/` 与 `/note/`，视频挑最高码率，图文出一个目录的图
- **输入随便给**：整段分享口令、`v.douyin.com` 短链、`douyin.com/video/<id>`、`douyin.com/note/<id>`、纯 `aweme_id`
- **多通道自动降级**：SSR → 公开解析 API → 本地浏览器无头渲染 → yt-dlp
- **零依赖**：只用标准库（Windows 上 pip 原源经常不通，不能赌）
- **批量**：txt 每行一条，限速跑完
- **可诊断**：`--check` 逐条报告每个通道是否可用

## 快速开始

```bash
git clone git@github.com:HYZST/douyin-fetch.git
cd douyin-fetch

# 下载到当前目录
python scripts/douyin_fetch.py "<分享文案或链接>"

# 指定输出目录
python scripts/douyin_fetch.py "https://v.douyin.com/XXXXXX/" -o "/path/to/out"

# 视频顺带存背景音乐
python scripts/douyin_fetch.py "<链接>" -o "<目录>" --music

# 只解析不下载
python scripts/douyin_fetch.py "<链接>" --dry-run

# 批量（每行一条，支持 # 注释）
python scripts/douyin_fetch.py --batch links.txt -o "<目录>"

# 通道健康自检（需要给一个当前可见的作品当样本）
python scripts/douyin_fetch.py --check "https://v.douyin.com/AbCdEfG/"
```

要求 Python 3.10+。退出码：`0` 成功，`1` 有失败或部分失败。

## 产出

```
<输出目录>/
├── 某某_这个视频真的绝了_7000000000000000001.mp4        # 视频：作者_标题_ID.mp4
├── 某某_这个视频真的绝了_7000000000000000001.mp3        # 仅 --music
└── 某某_三条图的图文笔记_7000000000000000002/           # 图文：一作品一目录
    ├── 01.jpeg
    ├── 02.jpeg
    └── 03.jpeg
```

## 通道

| # | 通道 | 说明 |
|---|------|------|
| 1 | `ssr` | 抓 `iesdouyin.com/share/...` 的 `_ROUTER_DATA`。最轻，抖音目前返回空壳页，通常秒失败 |
| 2 | `api` | 公开解析接口池。公益接口，会限流/临时失效 |
| 3 | `chrome` | **本地 Chrome/Edge 无头渲染**，让页面自己完成签名，从 DOM 取直链。自建，不依赖第三方，20~40 秒 |
| 4 | `yt-dlp` | 本机装了 yt-dlp 时的兜底，可配 `--cookies` |

`--no-chrome` / `--no-ytdlp` 可关闭对应通道。

## 三个坑（踩过，已写进代码）

1. **抖音对失效路径不报错，会静默回落到推荐流。**
   脚本用页面 `canonical` + 内嵌 `awemeId` 做身份锚点，校验不过就换通道，绝不把推荐流里的别人的视频当成果。
2. **视频直链 1~2 小时过期。** 报"直链全部下载失败"时重跑拿新链，不用改代码。
3. **图片签名覆盖整条路径。** 改 `tplv-` 模板或去掉它一律 403，原图只能来自接口返回的 `images[].url_list`。

更多通道原理、官方接口三道墙（`__ac_signature` / `UIFID` / `a_bogus`）的实测记录、以及怎么接入自建服务，
见 [references/channels.md](references/channels.md)。

## 作为 Agent Skill 使用

仓库根目录的 [SKILL.md](SKILL.md) 是 skill 说明。把它整个目录放进 Agent 的 skills 目录即可，例如：

```
~/.dsh/skills/douyin-fetch/        # DeepSeek Harness
~/.claude/skills/douyin-fetch/     # Claude Code
```

然后对 Agent 说「用 douyin-fetch 把这个链接下下来」就行。

## 测试

```bash
python tests/test_offline.py
```

43 项离线回归，不联网：链接识别、视频/图集归类、三种供应商 JSON 变体、同图去重、
头像过滤、`br` 排序、浏览器通道的各分支（含"推荐流必须拒绝"）。需要验证真实链路时用 `--check "<链接>"`。

## 不适用

直播流、私密/仅好友可见作品、需要登录态的评论或私信数据。

## License

MIT © 2026 HYZST
