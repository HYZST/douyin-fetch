#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
douyin_fetch.py — 抖音链接收割器（视频无水印 + 图文原图）

用法:
    python douyin_fetch.py "<分享文案或链接>" [输出目录]
    python douyin_fetch.py "<链接>" -o "D:\\out" --music --json
    python douyin_fetch.py --batch links.txt -o "D:\\out"
    python douyin_fetch.py --check "<链接>"        # 通道健康自检

设计要点:
  * 零第三方依赖，仅标准库（Windows 上原源 pip 常不可用，不能赌能装包）。
  * 多通道 fallback，任何一条通就可能成功；全部失败时逐条报出失败原因。
  * 视频/图文共用一套流程：先拿 aweme 结构化数据，再看有没有 images。
  * 直链有效期约 1~2 小时，过期只需重新解析，不要缓存链接。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ----------------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------------

UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

URL_PATTERNS = (
    re.compile(r"https?://v\.douyin\.com/[A-Za-z0-9_\-]+"),
    re.compile(r"https?://(?:www\.)?douyin\.com/(?:video|note|slides)/\d+"),
    re.compile(r"https?://(?:www\.)?iesdouyin\.com/share/(?:video|note|slides)/\d+"),
    re.compile(r"https?://(?:www\.)?douyin\.com/discover\?modal_id=\d+"),
)
ID_RE = re.compile(r"(?<!\d)(\d{15,25})(?!\d)")

# 公开解析通道。{url} 会被替换成 URL 编码后的分享链接或长链。
# 这些是社区公益接口，随时可能限流/下线；--check 会实测。
API_CHANNELS = (
    ("xingzhige", "https://api.xingzhige.com/API/douyin/?url={url}"),
)

VIDEO_HOST_HINTS = ("douyinvod.com", "douyin.com/aweme/v1/play")
IMAGE_HOST_HINTS = ("douyinpic.com", "douyinpic.cn", "pstatp.com")

IMAGE_KEYS = ("images", "image_list", "img_list", "pic_list", "pics", "photos")

VIDEO_EXTS = (".mp4", ".m4v", ".mov")
IMAGE_EXTS = (".jpeg", ".jpg", ".png", ".webp", ".heic")


# ----------------------------------------------------------------------------
# 基础 IO
# ----------------------------------------------------------------------------

def log(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"[!] {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"[✓] {msg}", flush=True)


def ensure_utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def http_get(url: str, *, ua: str = UA_MOBILE, referer: str = "https://www.douyin.com/",
             timeout: int = 25, retries: int = 2, drop_referer_on_403: bool = True):
    """返回 (status, headers, body_bytes)。失败抛 RuntimeError(带原因)。"""
    headers = {
        "User-Agent": ua,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": referer,
    }
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code == 403 and drop_referer_on_403 and attempt == 0:
                headers.pop("Referer", None)
                continue
            if 400 <= e.code < 500:
                # 4xx 再试也不会变，直接失败
                raise RuntimeError(f"{last} ({url[:90]})") from e
        except Exception as e:  # 网络层
            last = f"{type(e).__name__}: {e}"
        time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"{last} ({url[:90]})")


# ----------------------------------------------------------------------------
# 链接识别
# ----------------------------------------------------------------------------

def extract_url(text: str) -> str | None:
    for rx in URL_PATTERNS:
        m = rx.search(text)
        if m:
            return m.group(0)
    return None


def extract_id(text: str) -> str | None:
    m = ID_RE.search(text)
    return m.group(1) if m else None


def resolve_target(raw: str) -> dict:
    """
    把任意输入（分享文案 / 短链 / 长链 / 纯 ID）归一成:
        {"aweme_id": str, "kind_hint": "video"|"note"|None, "share_url": str|None,
         "resolved_url": str|None, "input": str}
    """
    raw = (raw or "").strip()
    info = {"input": raw, "aweme_id": None, "kind_hint": None,
            "share_url": None, "resolved_url": None, "error": None}

    url = extract_url(raw)
    if not url:
        aid = extract_id(raw)
        if aid:
            info["aweme_id"] = aid
            return info
        info["error"] = "输入里没有抖音链接，也没有 15 位以上的作品 ID"
        return info

    info["share_url"] = url

    # 已经是长链:直接取 ID 与类型
    m = re.search(r"/(video|note|slides)/(\d+)", url)
    if m:
        info["kind_hint"] = "note" if m.group(1) in ("note", "slides") else "video"
        info["aweme_id"] = m.group(2)
        info["resolved_url"] = url
        return info
    m = re.search(r"modal_id=(\d+)", url)
    if m:
        info["aweme_id"] = m.group(1)
        return info

    # 短链:跟随 302
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA_MOBILE,
                                                   "Referer": "https://www.douyin.com/"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            final = resp.geturl()
    except Exception as e:
        info["error"] = f"短链展开失败: {type(e).__name__}: {e}"
        return info

    info["resolved_url"] = final
    m = re.search(r"/(video|note|slides)/(\d+)", final)
    if m:
        info["kind_hint"] = "note" if m.group(1) in ("note", "slides") else "video"
        info["aweme_id"] = m.group(2)
        return info
    m = re.search(r"modal_id=(\d+)", final)
    if m:
        info["aweme_id"] = m.group(1)
        return info
    aid = extract_id(final)
    if aid:
        info["aweme_id"] = aid
        return info
    info["error"] = f"短链跳到 {final[:90]}，但里面没有作品 ID"
    return info


# ----------------------------------------------------------------------------
# 通道 1：iesdouyin 分享页 SSR（_ROUTER_DATA）
# ----------------------------------------------------------------------------

def _dig_item(obj):
    """在 _ROUTER_DATA 里挖出第一个非空 item_list[0]。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "item_list" and isinstance(v, list) and v:
                first = v[0]
                if isinstance(first, dict):
                    return first
            found = _dig_item(v)
            if found:
                return found
    elif isinstance(obj, list):
        for it in obj:
            found = _dig_item(it)
            if found:
                return found
    return None


def channel_ssr(aweme_id: str, kind_hint: str | None) -> dict | None:
    paths = []
    if kind_hint:
        paths.append(kind_hint)
    paths += [p for p in ("video", "note", "slides") if p not in paths]

    for path in paths:
        url = f"https://www.iesdouyin.com/share/{path}/{aweme_id}/"
        try:
            _, _, body = http_get(url, ua=UA_MOBILE, timeout=20, retries=0)
        except Exception as e:
            warn(f"ssr {path}: {e}")
            continue
        html = body.decode("utf-8", "ignore")
        m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\});?\s*</script>", html, re.S)
        if not m:
            warn(f"ssr {path}: 页面里没有 _ROUTER_DATA（长度 {len(html)}）")
            continue
        try:
            data = json.loads(m.group(1))
        except Exception as e:
            warn(f"ssr {path}: _ROUTER_DATA 不是合法 JSON: {e}")
            continue
        item = _dig_item(data)
        if item:
            ok(f"ssr {path}: 命中 item_list")
            return item
        warn(f"ssr {path}: item_list 为空（抖音已对无 cookie 请求降级为空壳页）")
    return None


# ----------------------------------------------------------------------------
# 通道 2：公开解析 API（结构随供应商不同，做通用提取）
# ----------------------------------------------------------------------------

def _looks_video(u: str) -> bool:
    if not isinstance(u, str) or not u.startswith("http"):
        return False
    low = u.lower()
    if low.split("?")[0].endswith(VIDEO_EXTS):
        return True
    return any(h in low for h in VIDEO_HOST_HINTS)


def _looks_image(u: str) -> bool:
    if not isinstance(u, str) or not u.startswith("http"):
        return False
    low = u.lower()
    if low.split("?")[0].endswith(IMAGE_EXTS):
        return True
    return any(h in low for h in IMAGE_HOST_HINTS)


def _collect_urls(node, videos: list, images: list) -> None:
    if isinstance(node, str):
        if _looks_video(node):
            videos.append(node)
        elif _looks_image(node):
            images.append(node)
    elif isinstance(node, dict):
        for v in node.values():
            _collect_urls(v, videos, images)
    elif isinstance(node, list):
        for v in node:
            _collect_urls(v, videos, images)


def _pick_best_url(urls) -> str | None:
    """同一张图的多个候选地址里，优选 jpeg 原图，其次任意 http 地址。"""
    http_urls = [u for u in urls if isinstance(u, str) and u.startswith("http")]
    if not http_urls:
        return None
    jpeg = [u for u in http_urls if re.search(r"\.(jpe?g)(\?|$)", u, re.I)]
    return (jpeg or http_urls)[0]


def _flatten_images(node) -> list[str]:
    """从 images / image_list / pic_list 等字段里按顺序取每组的第一优先地址。

    兼容三种分组形态:
        ["url", ...]                 每组就是字符串
        [["url", "url"], ...]        每组是 url 列表
        [{"url_list": [...]}, ...]   每组是对象
    """
    if not isinstance(node, list):
        return []
    out = []
    for group in node:
        cand = None
        if isinstance(group, str):
            cand = _pick_best_url([group])
        elif isinstance(group, list):
            cand = _pick_best_url(group)
        elif isinstance(group, dict):
            # 抖音原图字段常见:url_list / download_url_list / url / display_image
            for key in ("url_list", "download_url_list", "display_image", "url"):
                v = group.get(key)
                if isinstance(v, list) and v:
                    cand = _pick_best_url(v)
                    break
                if isinstance(v, dict):
                    cand = _pick_best_url([v.get("url") or v.get("src")])
                    if cand:
                        break
                if isinstance(v, str) and v.startswith("http"):
                    cand = _pick_best_url([v])
                    break
        if cand:
            out.append(cand)
    return out


def parse_payload(payload) -> dict:
    """
    把任意供应商的解析 JSON 归一成:
      {"kind": "video"|"image", "title": str, "author": str, "aweme_id": str,
       "videos": [url...], "images": [url...], "music": str|None, "duration": float|None}
    """
    result = {"kind": None, "title": "", "author": "", "aweme_id": "",
              "videos": [], "images": [], "music": None, "duration": None,
              "cover": None}

    # 先做通用递归收集，作为兜底
    all_videos: list[str] = []
    all_images: list[str] = []
    _collect_urls(payload, all_videos, all_images)

    # 逐层找结构化字段（不同供应商有的包一层 data / item / aweme_detail）
    def find_first_key(node, keys, want_type=None):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in keys and (want_type is None or isinstance(v, want_type)):
                    return v
            for v in node.values():
                r = find_first_key(v, keys, want_type)
                if r is not None:
                    return r
        elif isinstance(node, list):
            for v in node:
                r = find_first_key(v, keys, want_type)
                if r is not None:
                    return r
        return None

    for key in ("title", "desc", "text", "caption"):
        v = find_first_key(payload, (key,), str)
        if v:
            result["title"] = v.strip()
            break

    author = find_first_key(payload, ("nickname", "author_name", "name", "unique_id"), str)
    if isinstance(author, str):
        result["author"] = author.strip()
    if not result["author"]:
        a = find_first_key(payload, ("author",), dict)
        if isinstance(a, dict):
            result["author"] = str(a.get("nickname") or a.get("name") or "").strip()

    for key in ("aweme_id", "item_id", "id", "video_id"):
        v = find_first_key(payload, (key,), str)
        if v and v.isdigit():
            result["aweme_id"] = v
            break

    for key in ("music", "muisic", "music_url", "audio"):
        v = find_first_key(payload, (key,), str)
        if isinstance(v, str) and v.startswith("http"):
            result["music"] = v
            break
    if not result["music"]:
        m = find_first_key(payload, ("muisic", "music_url"), str)
        if isinstance(m, str) and m.startswith("http"):
            result["music"] = m

    dur = find_first_key(payload, ("duration",), (int, float))
    if isinstance(dur, (int, float)) and 0 < dur < 100000:
        result["duration"] = float(dur)

    # 图集：优先结构化 images 字段
    for key in IMAGE_KEYS:
        node = find_first_key(payload, (key,), list)
        if isinstance(node, list) and node:
            imgs = _flatten_images(node)
            if imgs:
                result["images"] = imgs
                break

    # 视频：结构化字段优先（item.url / item.ury / play_addr）
    if not result["images"]:
        struct_video = []
        item = find_first_key(payload, ("item", "aweme_detail"), dict)
        if isinstance(item, dict):
            for key in ("ury", "url", "play", "video_url", "download_url"):
                v = item.get(key)
                if isinstance(v, str) and _looks_video(v):
                    struct_video.append(v)
        pa = find_first_key(payload, ("play_addr",), dict)
        if isinstance(pa, dict):
            for u in pa.get("url_list") or []:
                if _looks_video(u):
                    struct_video.append(u)

        seen = set()
        for u in struct_video + all_videos:
            if u not in seen:
                seen.add(u)
                result["videos"].append(u)

    if result["images"]:
        result["kind"] = "image"
    elif result["videos"]:
        result["kind"] = "video"

    # 去掉封面/头像等噪音图，只在有 images 时保留
    if result["kind"] == "image":
        cleaned = []
        for u in result["images"]:
            low = u.lower()
            if "avatar" in low or "aweme-avatar" in low:
                continue
            cleaned.append(u)
        if cleaned:
            result["images"] = cleaned

    if not result["cover"]:
        cov = find_first_key(payload, ("cover", "origin_cover", "dynamic_cover"), str)
        if isinstance(cov, str) and cov.startswith("http"):
            result["cover"] = cov

    return result


def channel_api(aweme_id: str, share_url: str | None, resolved_url: str | None,
                timeout: int = 30) -> dict | None:
    targets = []
    for cand in (share_url, resolved_url,
                 f"https://www.douyin.com/video/{aweme_id}"):
        if cand and cand not in targets:
            targets.append(cand)

    errors = []
    for name, tpl in API_CHANNELS:
        for target in targets:
            url = tpl.format(url=urllib.parse.quote(target, safe=""))
            try:
                _, _, body = http_get(url, ua=UA_DESKTOP, timeout=timeout, retries=1)
            except Exception as e:
                errors.append(f"{name}: {e}")
                break  # 同一通道换 target 大概率同样失败，换下一个通道
            text = body.decode("utf-8", "ignore").strip()
            if not text:
                errors.append(f"{name}: 空响应")
                break
            try:
                payload = json.loads(text)
            except Exception:
                errors.append(f"{name}: 返回非 JSON：{text[:120]}")
                break
            parsed = parse_payload(payload)
            if parsed["kind"]:
                ok(f"api:{name}: 命中（{parsed['kind']}）")
                return parsed
            # 供应商自己的错误码
            msg = ""
            if isinstance(payload, dict):
                msg = str(payload.get("msg") or payload.get("message") or "")[:120]
            errors.append(f"{name}: 无媒体字段 {msg}".strip())
            break
    if errors:
        warn("解析通道全部失败：" + " | ".join(errors))
    return None


# ----------------------------------------------------------------------------
# 通道 3：本地 Chrome/Edge 无头渲染（自建，不依赖第三方；视频最可靠）
# ----------------------------------------------------------------------------

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def find_browser() -> str | None:
    import shutil

    for key in ("DOUYIN_CHROME", "CHROME_BIN"):
        p = os.environ.get(key)
        if p and os.path.exists(p):
            return p
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    return None


def render_dom(url: str, browser: str, *, timeout: int = 150, budget_ms: int = 30000) -> str:
    """用无头浏览器加载页面并返回渲染后的 DOM。

    Windows 上不能靠 PIPE 抓浏览器 stdout，统一重定向到文件再读。
    """
    import shutil
    import subprocess
    import tempfile

    prof = tempfile.mkdtemp(prefix="dyprof_")
    out = os.path.join(prof, "dom.html")
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        with open(out, "wb") as f:
            subprocess.run(
                [browser, "--headless=new", "--disable-gpu", "--no-sandbox",
                 "--no-first-run", "--no-default-browser-check",
                 "--disable-blink-features=AutomationControlled",
                 "--disable-dev-shm-usage",
                 "--autoplay-policy=no-user-gesture-required",
                 "--mute-audio",
                 f"--user-data-dir={prof}",
                 f"--virtual-time-budget={budget_ms}",
                 "--window-size=1280,900", "--dump-dom", url],
                stdout=f, stderr=subprocess.DEVNULL, timeout=timeout,
                creationflags=flags, check=False,
            )
        if not os.path.exists(out):
            return ""
        with open(out, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def _page_is_target(flat: str, aweme_id: str, kind: str | None = None) -> bool:
    """确认页面真的是这个作品。

    抖音对失效/错误路径不报错，而是静默回落到推荐流（页面里会混进一堆别人的
    视频和图片）。只认作品自身的身份锚点，避免把推荐流当作品：
      * <link rel="canonical" href="https://www.douyin.com/{kind}/{id}">
      * 内嵌 JSON 里的 awemeId（注意是双重转义）
    """
    kinds = (kind,) if kind else ("video", "note", "slides")
    for k in kinds:
        for host in ("www.douyin.com", "m.douyin.com"):
            for prefix in (f"{host}/{k}/", f"{host}/share/{k}/"):
                if f'href="https://{prefix}{aweme_id}"' in flat:
                    return True
                if f'"https://{prefix}{aweme_id}"' in flat:
                    return True
    # 内嵌 JSON（双重转义形态）
    for key in ("awemeId", "aweme_id"):
        if f'\\"{key}\\":\\"{aweme_id}\\"' in flat:
            return True
        if f'"{key}":"{aweme_id}"' in flat:
            return True
    return False


def _dom_urls(dom: str, host_hint: str) -> list[str]:
    import html as _html

    text = dom.replace("\\u002F", "/").replace("\\/", "/").replace("\\u0026", "&")
    pat = re.compile(r'https://[^"\'\s<>\\]+' + re.escape(host_hint) + r'[^"\'\s<>\\]+')
    seen = set()
    out = []
    for m in pat.finditer(text):
        u = _html.unescape(m.group(0)).rstrip("),;")
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _dedup_images(urls: list[str]) -> list[str]:
    """同一张图常给出多个签名/模板变体，按路径主干归组，组内保留尺寸最大的那个，并保序。"""
    best: dict[str, str] = {}
    order: list[str] = []
    for u in urls:
        key = re.sub(r"~tplv-.*$", "", u.split("?")[0])
        if key not in best:
            best[key] = u
            order.append(key)
        elif _img_area(u) > _img_area(best[key]):
            best[key] = u
    return [best[k] for k in order]


def _img_area(url: str) -> int:
    """从 tplv 模板里粗估图片面积，用于挑更大的渲染尺寸。"""
    m = re.search(r":(\d{2,5}):(\d{2,5})", url)
    if m:
        return int(m.group(1)) * int(m.group(2))
    m = re.search(r":(\d{3,5})(?=[:.]|$)", url)
    if m:
        return int(m.group(1)) ** 2
    return 0


def _dom_meta(flat: str) -> dict:
    """从渲染后的 DOM 里取标题与作者，用于生成可读文件名。"""
    import html as _html

    meta = {"title": "", "author": ""}
    m = re.search(r'<meta[^>]+(?:property|name)="og:title"[^>]+content="([^"]*)"', flat)
    if m:
        meta["title"] = _html.unescape(m.group(1))
    if not meta["title"]:
        m = re.search(r"<title>(.*?)</title>", flat, re.S)
        if m:
            meta["title"] = _html.unescape(m.group(1))
    meta["title"] = re.sub(r"\s*[-–]\s*抖音\s*$", "", meta["title"]).strip()
    meta["title"] = meta["title"].replace("抖音", "", 1).strip(" -|") if meta["title"].startswith("抖音") else meta["title"]

    # 作者名在不同页面形态里位置不同，按可靠性依次尝试
    author_pats = (
        r'content="[^"]*?-\s*([^"<>于]{1,40}?)于\d{8}发布在抖音',   # meta description
        r'\\"nickname\\":\\"([^"\\]{1,40})\\"',             # 内嵌 JSON（双重转义）
        r'"nickname"\s*:\s*"([^"]{1,40})"',                         # 内嵌 JSON（普通）
        r'<img[^>]+aweme-avatar[^>]+alt="([^"]{1,40})"',              # 头像 alt
        r'<img[^>]+alt="([^"]{1,40})"[^>]+aweme-avatar',
    )
    for pat in author_pats:
        m = re.search(pat, flat)
        if m:
            cand = _html.unescape(m.group(1)).strip()
            if cand and cand not in ("抖音", "Douyin"):
                meta["author"] = cand
                break
    return meta


def channel_chrome(aweme_id: str, kind_hint: str | None) -> tuple[dict | None, str]:
    browser = find_browser()
    if not browser:
        return None, "没找到 Chrome/Edge（可用 DOUYIN_CHROME 环境变量指定）"

    if kind_hint == "note":
        paths = ["note", "video"]
    elif kind_hint == "video":
        paths = ["video", "note"]
    else:
        paths = ["video", "note"]

    last_reason = ""
    for kind in paths:
        url = f"https://www.douyin.com/{kind}/{aweme_id}"
        budget = 40000
        for attempt in (1, 2):
            try:
                dom = render_dom(url, browser, budget_ms=budget)
            except Exception as e:
                last_reason = f"{kind}: 渲染失败 {type(e).__name__}: {e}"
                warn(f"chrome {last_reason}")
                break
            if not dom or len(dom) < 2000:
                last_reason = f"{kind}: DOM 太小（{len(dom)}B），可能被风控"
                warn(f"chrome {last_reason}")
                break

            flat = dom.replace("\\u002F", "/").replace("\\/", "/")
            if not _page_is_target(flat, aweme_id, kind):
                last_reason = f"{kind}: 页面里没有该作品（抖音静默回落到推荐流）"
                warn(f"chrome {last_reason}")
                break

            meta = _dom_meta(flat)
            videos = _dom_urls(flat, "douyinvod.com")
            if videos:
                videos.sort(
                    key=lambda u: int(re.search(r"br=(\d+)", u).group(1))
                    if re.search(r"br=(\d+)", u) else 0,
                    reverse=True)
                top_br = re.search(r"br=(\d+)", videos[0])
                top_br = top_br.group(1) if top_br else "?"
                log(f"[i] chrome: 命中 {len(videos)} 条视频直链（最高 br={top_br}）")
                return {"kind": "video", "videos": videos, "images": [],
                        "title": meta["title"], "author": meta["author"],
                        "aweme_id": aweme_id, "music": None,
                        "duration": None, "cover": None}, ""

            if kind == "note":
                imgs = [u for u in _dom_urls(flat, "douyinpic.com")
                        if "avatar" not in u.lower() and "x-expires" in u]
                imgs = _dedup_images(imgs)
                imgs.sort(key=_img_area, reverse=True)
                if imgs:
                    log(f"[i] chrome: 命中 {len(imgs)} 个图片地址")
                    return {"kind": "image", "videos": [], "images": imgs,
                            "title": meta["title"], "author": meta["author"],
                            "aweme_id": aweme_id, "music": None,
                            "duration": None, "cover": None}, ""

            last_reason = f"{kind}: 页面渲染了，但没有媒体直链（第 {attempt} 次）"
            warn(f"chrome {last_reason}")
            budget = 60000  # 视频地址要等播放器起播，给足虚拟时间再试一次

    return None, last_reason


# ----------------------------------------------------------------------------
# 通道 4：yt-dlp（可选，需要本机已安装；视频专用）
# ----------------------------------------------------------------------------

def channel_ytdlp(aweme_id: str, out_dir: str, cookies: str | None = None) -> str | None:
    import shutil
    import subprocess

    if not shutil.which("yt-dlp") and not os.environ.get("YTDLP_BIN"):
        # 允许模块方式
        try:
            subprocess.run([sys.executable, "-m", "yt_dlp", "--version"],
                           capture_output=True, timeout=20, check=True)
            cmd = [sys.executable, "-m", "yt_dlp"]
        except Exception:
            return None
    else:
        cmd = [os.environ.get("YTDLP_BIN") or "yt-dlp"]

    url = f"https://www.douyin.com/video/{aweme_id}"
    args = cmd + ["--no-warnings", "--no-playlist", "-f", "b",
                  "-o", os.path.join(out_dir, "%(uploader)s_%(title).40s_%(id)s.%(ext)s")]
    if cookies:
        args += ["--cookies", cookies]
    args.append(url)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=300)
    except Exception as e:
        warn(f"yt-dlp: {type(e).__name__}: {e}")
        return None
    if r.returncode != 0:
        tail = (r.stderr or "").strip().splitlines()
        warn("yt-dlp: " + (tail[-1] if tail else "失败"))
        return None
    for line in (r.stdout or "").splitlines():
        if "[download] Destination" in line or "has already been downloaded" in line:
            return line
    return "ok"


# ----------------------------------------------------------------------------
# 下载
# ----------------------------------------------------------------------------

def safe_name(text: str, limit: int = 40) -> str:
    text = re.sub(r"[\\/:*?\"<>|\r\n\t]", "", text or "")
    text = re.sub(r"\s+", " ", text).strip().strip(". ")
    return text[:limit]


def probe_ext(url: str) -> str:
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".jpeg", ".jpg", ".png", ".webp", ".heic") + VIDEO_EXTS:
        if path.endswith(ext):
            return ext
    return ""


def sniff_magic(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp":
        return "mp4"
    return None


def download_file(url: str, path: str, *, ua: str = UA_MOBILE, expect_min: int = 1024,
                  referer: str = "https://www.douyin.com/", quiet: bool = False) -> tuple[bool, str]:
    tmp = path + ".part"
    try:
        headers = {"User-Agent": ua, "Referer": referer, "Accept": "*/*"}
        req = urllib.request.Request(url, headers=headers)
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                headers.pop("Referer", None)
                resp = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
            else:
                raise
        with resp, open(tmp, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            got = 0
            head = b""
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                if len(head) < 16:
                    head += chunk[:16]
                f.write(chunk)
                got += len(chunk)
            if not quiet and total:
                pass
        size = os.path.getsize(tmp)
        magic = sniff_magic(open(tmp, "rb").read(16))
        if size < expect_min:
            os.replace(tmp, path)
            return False, f"太小({size}B)，可能是错误页 magic={magic}"
        os.replace(tmp, path)
        return True, f"{size} bytes magic={magic}"
    except Exception as e:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False, f"{type(e).__name__}: {e}"


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------

def build_basename(author: str, title: str, aweme_id: str) -> str:
    parts = [p for p in (safe_name(author, 20), safe_name(title, 40)) if p]
    base = "_".join(parts) if parts else "douyin"
    return f"{base}_{aweme_id}"


def fetch_one(raw: str, out_dir: str, *, music: bool = False, dry_run: bool = False,
              cookies: str | None = None, allow_ytdlp: bool = True,
              allow_chrome: bool = True) -> dict:
    report = {"input": raw, "status": "failed", "kind": None, "files": [],
              "aweme_id": None, "channel": None, "error": None}

    tgt = resolve_target(raw)
    report["aweme_id"] = tgt["aweme_id"]
    if not tgt["aweme_id"]:
        report["error"] = tgt["error"] or "没拿到作品 ID"
        warn(report["error"])
        return report
    aweme_id = tgt["aweme_id"]
    log(f"[i] aweme_id={aweme_id}  kind_hint={tgt['kind_hint']}  resolved={ (tgt['resolved_url'] or '')[:80] }")

    os.makedirs(out_dir, exist_ok=True)

    # --- 通道 1：SSR（最轻，失效时几秒即过）---
    item = channel_ssr(aweme_id, tgt["kind_hint"])
    media = None
    if item:
        media = parse_payload({"item": item, "aweme_detail": item})
        if media["kind"]:
            report["channel"] = "ssr"

    # --- 通道 2：公开解析 API ---
    if not media or not media["kind"]:
        media = channel_api(aweme_id, tgt["share_url"], tgt["resolved_url"])
        if media and media["kind"]:
            report["channel"] = "api"

    # --- 通道 3：本地浏览器无头渲染（自建，视频最稳）---
    if (not media or not media["kind"]) and allow_chrome:
        log("[i] 轻量通道未命中，启动本地浏览器渲染（首次约 10~25 秒）…")
        dom_media, reason = channel_chrome(aweme_id, tgt["kind_hint"])
        if dom_media and dom_media["kind"]:
            media = dom_media
            report["channel"] = "chrome"
        elif reason:
            warn(f"浏览器通道: {reason}")

    # --- 通道 4（仅视频）---
    if (not media or not media["kind"]) and allow_ytdlp:
        warn("解析通道失败，尝试 yt-dlp 兜底…")
        res = channel_ytdlp(aweme_id, out_dir, cookies)
        if res:
            report.update(status="ok", kind="video", channel="ytdlp")
            log(f"[✓] yt-dlp: {res}")
            return report

    if not media or not media["kind"]:
        report["error"] = "所有解析通道都失败（见上面每条通道的失败原因）"
        warn(report["error"])
        return report

    media["aweme_id"] = media.get("aweme_id") or aweme_id
    report["kind"] = media["kind"]
    report["title"] = media.get("title", "")
    report["author"] = media.get("author", "")
    base = build_basename(report["author"], report["title"], aweme_id)

    log(f"[i] 类型={ '图文' if media['kind']=='image' else '视频' }  作者={report['author'] or '?'}  标题={report['title'] or '?'}")

    # ---- 图文 ----
    if media["kind"] == "image":
        target_dir = os.path.join(out_dir, base)
        log(f"[i] 共 {len(media['images'])} 张图 → {target_dir}")
        if dry_run:
            for i, u in enumerate(media["images"], 1):
                ext = probe_ext(u) or ".jpeg"
                log(f"    [dry] {i:02d}{ext}  ←  {u[:100]}")
            report.update(status="dry-run")
            return report

        os.makedirs(target_dir, exist_ok=True)
        good = 0
        for i, u in enumerate(media["images"], 1):
            ext = probe_ext(u) or ".jpeg"
            path = os.path.join(target_dir, f"{i:02d}{ext}")
            okk, detail = download_file(u, path, expect_min=2048)
            log(f"    {'[✓]' if okk else '[×]'} {os.path.basename(path)}  {detail}")
            if okk:
                good += 1
                report["files"].append(path)
        report["status"] = "ok" if good == len(media["images"]) else ("partial" if good else "failed")
        if good < len(media["images"]):
            report["error"] = f"{len(media['images']) - good} 张图下载失败（直链可能已过期，重跑即可）"
        return report

    # ---- 视频 ----
    # 同一个视频通常给多条 CDN 直链，取字节最大的那条（码率最高）
    vids = media["videos"]
    log(f"[i] 视频候选直链 {len(vids)} 条")
    path_mp4 = os.path.join(out_dir, base + ".mp4")
    if dry_run:
        for u in vids[:3]:
            log(f"    [dry] {u[:110]}")
        report.update(status="dry-run")
        return report

    best = None
    for u in vids[:4]:
        tmp = path_mp4 + ".probe"
        good, detail = download_file(u, tmp, expect_min=100000)
        if good:
            size = os.path.getsize(tmp)
            log(f"    候选下载成功 {size} bytes ← {u[:70]}")
            if best is None or size > best[0]:
                if best is not None:
                    try:
                        os.remove(best[1])
                    except OSError:
                        pass
                best = (size, tmp)
            else:
                os.remove(tmp)
            # 已经拿到一个能用的就够，除非想要更高码率
            break
        else:
            log(f"    [×] {detail} ← {u[:70]}")

    if not best:
        report["error"] = "视频直链全部下载失败（有效期约 1~2 小时，重跑可换新链）"
        warn(report["error"])
        return report

    os.replace(best[1], path_mp4)
    report["files"].append(path_mp4)
    log(f"[✓] 视频 → {path_mp4}  ({best[0]/1048576:.2f} MB)")

    if music and media.get("music"):
        mp3 = os.path.join(out_dir, base + ".mp3")
        good, detail = download_file(media["music"], mp3, expect_min=10240)
        log(f"    {'[✓]' if good else '[×]'} 音频  {detail}")
        if good:
            report["files"].append(mp3)

    report["status"] = "ok"
    return report


def cmd_check(sample: str | None = None) -> None:
    """通道健康自检：逐条报告可用性。

    自检要真实访问抖音，需要一个当前可见的作品作样本，所以不内置默认值。
    """
    sample = sample or os.environ.get("DOUYIN_SAMPLE")
    if not sample:
        log("用法: python douyin_fetch.py --check \"<任意抖音链接或作品 ID>\"")
        log("     也可设环境变量 DOUYIN_SAMPLE=<链接> 后直接 --check")
        log("说明: 自检会真实访问抖音，需要给一个当前可见的作品作样本。")
        return
    tgt = resolve_target(sample)
    log("=" * 62)
    log("通道自检")
    log("=" * 62)
    log(f"样本: {sample}")
    log(f"解析: aweme_id={tgt['aweme_id']} kind={tgt['kind_hint']} err={tgt['error']}")

    log("\n[1] SSR (iesdouyin _ROUTER_DATA)")
    item = channel_ssr(tgt["aweme_id"], tgt["kind_hint"])
    log(f"    结果: {'可用' if item else '不可用'}")

    log("\n[2] 公开解析 API")
    media = channel_api(tgt["aweme_id"], tgt["share_url"], tgt["resolved_url"])
    if media and media["kind"]:
        log(f"    结果: 可用  kind={media['kind']} 视频{len(media['videos'])}条 图片{len(media['images'])}张")
    else:
        log("    结果: 不可用")

    log("\n[3] 本地浏览器无头渲染")
    browser = find_browser()
    if not browser:
        log("    结果: 没找到 Chrome/Edge（DOUYIN_CHROME 可指定）")
    else:
        log(f"    浏览器: {browser}")
        media, reason = channel_chrome(tgt["aweme_id"], tgt["kind_hint"])
        if media and media["kind"]:
            log(f"    结果: 可用  kind={media['kind']} 视频{len(media['videos'])}条 图片{len(media['images'])}张")
        else:
            log(f"    结果: 不可用（{reason}）")

    log("\n[4] yt-dlp")
    import shutil
    has = shutil.which("yt-dlp") or "（用 python -m yt_dlp）"
    log(f"    结果: {has}")

    log("\n建议: [3] 是自建通道，通常可用；[2] 是第三方接口，失效时换接口或自建。")


def main(argv: list[str]) -> int:
    ensure_utf8_stdout()
    ap = argparse.ArgumentParser(
        description="抖音链接收割器：无水印视频 + 图文原图（多通道 fallback，纯标准库）")
    ap.add_argument("target", nargs="?", help="分享文案 / 短链 / 长链 / 作品ID")
    ap.add_argument("-o", "--out", default=os.getcwd(), help="输出目录（默认当前目录）")
    ap.add_argument("--music", action="store_true", help="视频额外保存背景音乐 mp3")
    ap.add_argument("--dry-run", action="store_true", help="只解析不下载")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果（给程序用）")
    ap.add_argument("--batch", metavar="FILE", help="每行一条链接/文案，批量处理")
    ap.add_argument("--cookies", metavar="FILE", help="cookies.txt，供 yt-dlp 通道使用")
    ap.add_argument("--no-ytdlp", action="store_true", help="禁用 yt-dlp 兜底")
    ap.add_argument("--no-chrome", action="store_true", help="禁用本地浏览器渲染通道")
    ap.add_argument("--check", action="store_true", help="通道健康自检")
    args = ap.parse_args(argv)

    if args.check:
        cmd_check(args.target)
        return 0

    if not args.target and not args.batch:
        ap.print_help()
        return 2

    reports = []
    if args.batch:
        with open(args.batch, "r", encoding="utf-8-sig", errors="ignore") as f:
            lines = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
        log(f"[i] 批量 {len(lines)} 条")
        for i, ln in enumerate(lines, 1):
            log(f"\n--- {i}/{len(lines)} ---")
            reports.append(fetch_one(ln, args.out, music=args.music, dry_run=args.dry_run,
                                     cookies=args.cookies, allow_ytdlp=not args.no_ytdlp,
                                     allow_chrome=not args.no_chrome))
            time.sleep(1.2)  # 别把公益接口打爆
    else:
        reports.append(fetch_one(args.target, args.out, music=args.music, dry_run=args.dry_run,
                                 cookies=args.cookies, allow_ytdlp=not args.no_ytdlp,
                                     allow_chrome=not args.no_chrome))

    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        log("\n" + "=" * 62)
        for r in reports:
            log(f"{r['status']:9s} {r.get('kind') or '-':5s} {r['aweme_id'] or '-':20s} "
                f"{len(r['files'])} 个文件  {r.get('error') or ''}")
    bad = [r for r in reports if r["status"] in ("failed", "partial")]
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
