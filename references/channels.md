# 抖音采集通道现状与维护

> 实测环境：Windows + Chrome 无登录态，2026-12-01。
> 抖音的反爬是持续加码的，下面每条都带「怎么判断它挂了」和「挂了怎么办」。

## 结论先行

- 能长期指望的只有两条：**本地浏览器无头渲染**（自建，脚本已内置）和**自建解析服务**。
- 所有公开免费解析接口都是"今天能用、明天限流"的状态，只能当加速层，不能当唯一来源。
- 不要试图裸 HTTP 直连官方 `aweme/detail`：它有三道墙，见下。

## 官方接口的三道墙（别在这上面浪费时间）

| 墙 | 表现 | 说明 |
|---|---|---|
| `__ac_signature` | 首页只下发 `__ac_nonce` | 需要执行 JS 挑战才能算出签名 cookie |
| `UIFID` | `403 Blocked by ArgusSecurityPlugin Uifid Not Found` | 前端 webmssdk 生成的设备指纹，纯 HTTP 拿不到 |
| `a_bogus` | 缺签名时返回空 body 或 `status_code != 0` | 由 msToken + UA + 参数生成，算法随版本变 |

实测补充：
- 注册匿名 `ttwid`（`ttwid.bytedance.com/ttwid/union/register/`）**有效**，但补上 `ttwid` 后仍然 403，因为挡在前面的是 `UIFID`。
- `aweme.snssdk.com/aweme/v1/aweme/detail/`、`api.amemv.com/...` 返回 **0 字节**（缺 `X-Gorgon`）。
- `iesdouyin.com/web/api/v2/aweme/iteminfo/` 已加密封锁（`encrypt_data_miss`）。

需要官方数据时，走自建服务（下面「自建」一节），别自己复刻签名。

## 通道 1：SSR 分享页

```
https://www.iesdouyin.com/share/{video|note|slides}/{aweme_id}/
```

- 判断：页面里 `window._ROUTER_DATA` 的 `loaderData.*.videoInfoRes.item_list` 是否非空。
- 现状：**已失效**。2026-08 起对无 cookie 请求返回空壳页（`video_layout: null`，无 `play_addr`/`uri`），
  `share/slides/` 甚至没有 `_ROUTER_DATA`。脚本保留它，因为成本极低（3 次请求、几秒），
  万一抖音回滚就能立刻用上。

## 通道 2：公开解析接口

脚本里的接口池在 `scripts/douyin_fetch.py` 的 `API_CHANNELS`，格式是 `(名字, URL 模板)`，
`{url}` 会替换成 URL 编码后的分享链接：

```python
API_CHANNELS = (
    ("xingzhige", "https://api.xingzhige.com/API/douyin/?url={url}"),
)
```

**返回结构不需要和抖音一致**：`parse_payload()` 会做通用归一并兼容常见变体：

- 视频：`item.url` / `item.ury`（高码率）/ `video.play_addr.url_list` / 任意 `douyinvod.com` 地址
- 图集：`images[]` / `image_list[]` / `pic_list[]`，元素可以是
  `{"url_list": [...]}`、`["url", ...]`、`"url"`；自动优选 `.jpeg` 原图
- 元信息：`title`/`desc`、`author.nickname`/`name`、`aweme_id`、`music`/`muisic`、`duration`

加接口只需往元组里加一行，不用改解析代码。

**已知失效记录**

| 接口 | 状态 |
|---|---|
| `api.xingzhige.com/API/douyin/` | 2026-12-01 起返回 `{"code":-404,"msg":"源异常"}`（上游源故障，曾正常试用过） |
| `api.52vmy.cn/api/video/dy` | HTTP 522 |
| `api.pearktrue.cn` / `api.kekehub.com` / `api.dylink.cn` / `api.mrye.cn` | DNS 解析失败 |
| `video.zacao.top/api/parse` | 需要鉴权（401） |
| `api.douyin.wtf` | 404（项目已改路径/下线） |

判断接口是否恢复：`python scripts/douyin_fetch.py --check "<任意公开作品链接>"`。

## 通道 3：本地浏览器无头渲染（主力，自建）

原理：让**真实浏览器**加载 `https://www.douyin.com/{video|note}/{id}`，
页面自己的 SDK 完成全部签名，等播放器起播后，媒体直链就出现在渲染后的 DOM 里。
脚本用 `--dump-dom` 拿 DOM，再正则提取，全程不碰抖音的接口协议。

```python
CHROME_CANDIDATES  # 常见安装路径；也可用环境变量 DOUYIN_CHROME 指定
```

关键参数（改之前先读）：

| 参数 | 作用 |
|---|---|
| `--headless=new` | 新版无头，渲染行为接近有头 |
| `--virtual-time-budget=40000` | **最重要的一个**。给页面 40s 虚拟时间让播放器起播；给 20s 常常抓不到直链 |
| `--disable-blink-features=AutomationControlled` | 降低自动化特征 |
| `--autoplay-policy=no-user-gesture-required` | 允许自动播放，否则不请求视频流 |
| `--user-data-dir=<临时目录>` | 每次用独立 profile，结束即删 |

Windows 上必须把浏览器 stdout 重定向到**文件**，用 `PIPE` 会拿到空字符串。

**身份校验（不能省）**：抖音对失效/错误路径不报错，而是静默回落到推荐流。
所以脚本用页面里的

```html
<link rel="canonical" href="https://www.douyin.com/video/<id>">
```

以及内嵌 JSON 的 `\"awemeId\":\"<id>\"`（注意是双重转义）来确认"这页就是该作品"。
少了这一步会把推荐流里的别人的视频当成果下载。

**码率选择**：同一视频通常有多条 `douyinvod.com` 直链，URL 里带 `br=<kbps>`，
脚本按 `br` 降序挑最高的一条（实测同一条作品 API 给 2688kbps，浏览器通道给到 2705kbps）。

**图文的局限**：浏览器通道拿到的是页面渲染尺寸的图（常见 `tplv-dy-vqe2-sr-opt1:640:480:q80.webp`）。
不能靠改 URL 拿原图——签名覆盖整条路径，动 `tplv-` 或删掉它都会 403（已实测）。
原图只能来自通道 2 的 `images[].url_list`。

## 通道 4：yt-dlp

```bash
yt-dlp --cookies cookies.txt "https://www.douyin.com/video/<id>"
```

- 直接跑报 `Fresh cookies (not necessarily logged in) are needed`：它要的是**访问 cookie**，不是登录态。
- `--cookies-from-browser chrome` 在本机失败：`Failed to decrypt with DPAPI`
  （新版 Chrome 的 app-bound 加密，yt-dlp 解不开）。
- 可行做法：浏览器装 cookies 导出扩展，导出 Netscape 格式 `cookies.txt`，用 `--cookies` 传进去。
- yt-dlp 只负责视频；图文作品不在它的处理范围。

## 自建（长期方案）

想彻底摆脱"接口今天挂"的焦虑，就本地跑一份解析服务，把它加进 `API_CHANNELS`：

```python
API_CHANNELS = (
    ("local", "http://127.0.0.1:8000/api/hybrid/video_data?url={url}"),
    ("xingzhige", "https://api.xingzhige.com/API/douyin/?url={url}"),
)
```

服务端负责签名与设备指纹（有成熟开源实现可自部署），脚本这边只吃 JSON。
这样签名跟着服务端升级，采集脚本永远不用改。

## 直链寿命

- 视频 `douyinvod.com`：约 1~2 小时（`x-expires` / 时间戳签名）。
- 图片 `douyinpic.com`：看 `x-expires`，通常也是小时级。
- **不要缓存直链**，只缓存 `aweme_id`；每次下载重新解析。
