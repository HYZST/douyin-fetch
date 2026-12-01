#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
离线自测：不联网，用 fixture 验证字段归一（视频 / 图集 / 供应商变体）。

    python tests/test_offline.py
"""
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import douyin_fetch as D  # noqa: E402

PASS, FAIL = 0, 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [✓] {name}")
    else:
        FAIL += 1
        print(f"  [×] {name}  {extra}")


# ---------------------------------------------------------------- fixtures
VIDEO_PAYLOAD = {
    "code": 0,
    "msg": "解析成功",
    "data": {
        "jx": {"url": "https://v.douyin.com/ZJWTwHYrUiM/",
               "item_id": "7713395060531908837", "type": "视频"},
        "author": {"name": "dam", "uid": "38414226820"},
        "stat": {"like": 133725, "aweme_id": "7713395060531908837"},
        "item": {
            "title": "好解压#听歌10000分钟",
            "cover": "https://p95-zjwztc-sign.douyinpic.com/tos-cn-p-0015c000-ce/cover~tplv-dy-360p.jpeg?x-expires=1",
            "muisic": "https://lf26-music-east.douyinstatic.com/obj/ies-music-hj/7713395062580480768.mp3",
            "url": "https://n98-v-ncdnon.douyinvod.com/b1623/video/tos/cn/tos-cn-ve/oEIHMLYeeN.mp4?a=1128&br=1323",
            "quality": "720p", "duration": 61.372, "size": 10394503,
        },
    },
}

NOTE_PAYLOAD = {
    "code": 0,
    "msg": "解析成功",
    "data": {
        "type": "image",
        "author": {"nickname": "图文作者"},
        "item": {
            "title": "三张图的图文笔记",
            "muisic": "https://lf26-music-east.douyinstatic.com/obj/ies-music-hj/note.mp3",
            "images": [
                {"url_list": [
                    "https://p3-sign.douyinpic.com/tos-cn-i/x1~tplv-dy-water.webp?x-expires=1",
                    "https://p3-sign.douyinpic.com/tos-cn-i/x1.jpeg?x-expires=2",
                ]},
                {"url_list": ["https://p3-sign.douyinpic.com/tos-cn-i/x2.jpeg?x-expires=2"]},
                {"url": "https://p6-sign.douyinpic.com/tos-cn-i/x3.jpg?x-expires=3"},
            ],
        },
    },
}

# 供应商变体：外层包 aweme_detail，视频在 play_addr，图集字段叫 pic_list
VARIANT_PAYLOAD = {
    "status_code": 0,
    "aweme_detail": {
        "aweme_id": "7400000000000000001",
        "desc": "变体样本",
        "author": {"nickname": "变体作者"},
        "video": {
            "play_addr": {
                "url_list": [
                    "https://v95-aw-cold.douyinvod.com/aaa/video/tos/cn/tos-cn-ve/a.mp4?a=1128",
                    "https://v95-aw-cold.douyinvod.com/aaa/video/tos/cn/tos-cn-ve/b.mp4?a=1128",
                ]
            },
            "duration": 12345,
        },
        "pic_list": [
            ["https://p3-sign.douyinpic.com/tos-cn-i/p1.jpeg?x-expires=9"],
            ["https://p3-sign.douyinpic.com/tos-cn-i/p2.jpeg?x-expires=9"],
        ],
    },
}

SSR_ROUTER_DATA = {
    "loaderData": {
        "video_(id)/page": {
            "videoInfoRes": {
                "item_list": [{
                    "aweme_id": "7713395060531908837",
                    "desc": "SSR 里的作品",
                    "author": {"nickname": "dam"},
                    "video": {
                        "play_addr": {
                            "uri": "v0d00fg10000d9hd4fvog65hpvajlnp0",
                            "url_list": ["https://v3-web.douyinvod.com/ssr/video.mp4?a=1"],
                        }
                    },
                }]
            }
        }
    }
}


def main():
    print("== 1. 链接识别 ==")
    cases = [
        ("7.43 复制打开抖音，看看【dam的作品】好解压#听歌10000分钟 "
         "https://v.douyin.com/ZJWTwHYrUiM/ oQx:/ U@y.tE 09/17", "v.douyin.com/ZJWTwHYrUiM"),
        ("https://www.douyin.com/note/7431266008815910153", "7431266008815910153"),
        ("https://www.douyin.com/video/7713395060531908837", "7713395060531908837"),
        ("7713395060531908837", "7713395060531908837"),
    ]
    for text, want in cases:
        got = D.extract_url(text) or D.extract_id(text) or ""
        check(f"提取 {want}", want in got, f"got={got}")

    # 长链直接出 ID + 类型（不联网）
    t = D.resolve_target("https://www.douyin.com/note/7431266008815910153")
    check("note 长链识别为图文", t["aweme_id"] == "7431266008815910153" and t["kind_hint"] == "note", str(t))
    t = D.resolve_target("https://www.douyin.com/video/7713395060531908837")
    check("video 长链识别为视频", t["kind_hint"] == "video", str(t))

    print("\n== 2. 视频 payload ==")
    m = D.parse_payload(VIDEO_PAYLOAD)
    check("kind=video", m["kind"] == "video")
    check("作者=dam", m["author"] == "dam", m["author"])
    check("标题含『好解压』", "好解压" in m["title"], m["title"])
    check("拿到 douyinvod 直链", any("douyinvod" in u for u in m["videos"]), str(m["videos"])[:120])
    check("拿到背景音乐", bool(m["music"]), m["music"])
    check("封面不算进 videos", not any("cover" in u for u in m["videos"]))
    check("duration 解析", abs((m["duration"] or 0) - 61.372) < 0.01, str(m["duration"]))

    print("\n== 3. 图集 payload ==")
    m = D.parse_payload(NOTE_PAYLOAD)
    check("kind=image", m["kind"] == "image")
    check("3 张图", len(m["images"]) == 3, str(m["images"]))
    check("第1张优选 jpeg 而非 webp", m["images"][0].endswith("x1.jpeg?x-expires=2"), m["images"][0])
    check("顺序正确", "x1" in m["images"][0] and "x2" in m["images"][1] and "x3" in m["images"][2])
    check("不把视频当图集", not m["videos"])
    check("作者=nickname 回退", m["author"] == "图文作者", m["author"])

    print("\n== 4. 供应商变体（aweme_detail / play_addr / pic_list）==")
    m = D.parse_payload(VARIANT_PAYLOAD)
    check("kind=image（pic_list 优先）", m["kind"] == "image", str(m["kind"]))
    check("pic_list 展平 2 张", len(m["images"]) == 2, str(m["images"]))
    check("aweme_id 提取", m["aweme_id"] == "7400000000000000001", m["aweme_id"])
    v = D.parse_payload({"aweme_detail": {k: x for k, x in VARIANT_PAYLOAD["aweme_detail"].items()
                                         if k != "pic_list"}})
    check("无 pic_list 时识别为视频", v["kind"] == "video", str(v["kind"]))
    check("play_addr 两条直链", len(v["videos"]) == 2, str(v["videos"]))

    print("\n== 5. SSR _ROUTER_DATA → item ==")
    item = D._dig_item(SSR_ROUTER_DATA)
    check("挖到 item_list[0]", isinstance(item, dict) and item.get("desc") == "SSR 里的作品", str(item)[:80])
    m = D.parse_payload({"item": item})
    check("SSR item 也能归一", m["kind"] == "video" and m["videos"], str(m))

    print("\n== 6. 命名与后缀 ==")
    b = D.build_basename("dam", "好解压#听歌10000分钟", "7713395060531908837")
    check("文件名含作者/标题/ID", "dam" in b and "7713395060531908837" in b, b)
    check("去掉非法字符", not any(c in b for c in '\\/:*?"<>|'), b)
    check("jpeg 后缀识别", D.probe_ext("https://x.douyinpic.com/a/b.jpeg?x=1") == ".jpeg")
    check("mp4 后缀识别", D.probe_ext("https://x.douyinvod.com/a/b.mp4?x=1") == ".mp4")
    check("magic mp4", D.sniff_magic(b"\x00\x00\x00 ftypisom") == "mp4")
    check("magic jpeg", D.sniff_magic(b"\xff\xd8\xff\xe0") == "jpeg")

    print("\n== 7. 错误输入不崩 ==")
    r = D.resolve_target("这不是链接")
    check("无链接时报错不抛异常", r["aweme_id"] is None and bool(r["error"]), str(r))
    m = D.parse_payload({"code": -404, "msg": "源异常"})
    check("空壳 payload 不误判", m["kind"] is None, str(m["kind"]))


    print("\n== 8. 浏览器通道分支（注入假 DOM，不联网）==")
    AID = "7713395060531908837"

    def fake_dom(aweme_id, kind, videos=(), images=()):
        body = ["<html><head>"]
        body.append(f'<link rel="canonical" href="https://www.douyin.com/{kind}/{aweme_id}" data-rh="true">')
        body.append("</head><body>")
        body.append("x" * 3000)
        for u in videos:
            body.append(f'\\"src\\":\\"{u}\\"')
        for u in images:
            body.append(f'<img src="{u}">')
        body.append("</body></html>")
        return "".join(body)

    real_render, real_find = D.render_dom, D.find_browser
    try:
        D.find_browser = lambda: "C:/fake/chrome.exe"

        # 8a 视频页：多条直链按 br 降序
        vdom = fake_dom(AID, "video", videos=[
            "https://v1.douyinvod.com/a/video/tos/cn/a.mp4?a=1&br=800",
            "https://v2.douyinvod.com/b/video/tos/cn/b.mp4?a=1&br=2705",
        ])
        D.render_dom = lambda url, browser, **kw: vdom
        media, _ = D.channel_chrome(AID, "video")
        check("chrome 视频分支命中", bool(media) and media["kind"] == "video", str(media)[:80])
        check("按 br 降序取最高码率", bool(media) and "br=2705" in media["videos"][0], str(media["videos"])[:100] if media else "")

        # 8b 图文页：图片去重 + 过滤头像
        ndom = fake_dom(AID, "note", images=[
            "https://p3.douyinpic.com/tos-cn-i/p1~tplv-dy-a:640:480.webp?x-expires=1",
            "https://p3.douyinpic.com/tos-cn-i/p1~tplv-dy-b:1080:1440.webp?x-expires=2",
            "https://p3.douyinpic.com/tos-cn-i/p2.jpeg?x-expires=3",
            "https://p3.douyinpic.com/aweme/100x100/aweme-avatar/tos-cn-avt-x.jpeg?x-expires=4",
        ])
        D.render_dom = lambda url, browser, **kw: ndom
        media, _ = D.channel_chrome(AID, "note")
        check("chrome 图文分支命中", bool(media) and media["kind"] == "image", str(media)[:80])
        check("同图去重后 2 张", bool(media) and len(media["images"]) == 2, str(len(media["images"])) if media else "")
        check("过滤头像", bool(media) and not any("avatar" in u for u in media["images"]))
        check("大尺寸优先", bool(media) and "1080:1440" in media["images"][0], str(media["images"][0])[:80] if media else "")

        # 8c 推荐流页（无 canonical）：必须拒绝，绝不把别人的东西当成果
        D.render_dom = lambda url, browser, **kw: ("x" * 3000) + '<link rel="canonical" href="https://www.douyin.com/jingxuan">'
        media, reason = D.channel_chrome(AID, "video")
        check("无身份锚点必须拒绝", media is None, str(media)[:80])
        check("给出回落诊断", "静默回落" in reason, reason)

        # 8d 有 canonical 但没有任何媒体：也要拒绝
        D.render_dom = lambda url, browser, **kw: fake_dom(AID, "video")
        media, reason = D.channel_chrome(AID, "video")
        check("有身份无媒体时拒绝", media is None, str(media)[:80])
    finally:
        D.render_dom, D.find_browser = real_render, real_find

    print("\n" + "=" * 46)
    print(f"通过 {PASS} / 失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
