#!/usr/bin/env python3
"""Read a public share link without login (Xiaohongshu/Bilibili/YouTube/Douyin/WeChat...).

Our own thin wrapper (stdlib only): fetch the public URL once, parse
OpenGraph/meta/title and visible text, detect login walls honestly.
Douyin links take a dedicated branch: the official iesdouyin share page
with a mobile UA embeds window._ROUTER_DATA JSON (desc/author/stats/cover/
watermarked play_addr) — no login, no cookies, no signature. We never
strip the watermark (playwm stays playwm) and never mint a ttwid.
WeChat Official Account articles (mp.weixin.qq.com/s/...) are read
directly: full text lives in the js_content div. Moments posts have no
public URL and Channels (weixin.qq.com/sph/...) preview pages are empty
JS shells — both reported unreadable, never bypassed.
No cookies, no session reuse, no retry loops, no risk-control bypass.
Design inspired by studying Agent-Reach (MIT, github.com/Panniantong/Agent-Reach)
channel layout; no code copied — their Xiaohongshu channel requires OpenCLI
plus a logged-in dedicated browser, which we deliberately do not implement.
"""
import datetime
import gzip
import html
import json
import re
import sys
import urllib.request
import urllib.error

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")
# Douyin's share page is built for mobile sharing; desktop UA gets
# redirected to the empty www.douyin.com shell. Mobile UA is required.
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
             "Mobile/15E148 Safari/604.1")
WALL = re.compile(r"登录|登入|注册|验证码|安全验证|log\s*in|sign\s*in|"
                  r"just a moment|access denied|请先登录|扫码登录", re.I)


def fetch(url, ua=UA, limit=2_000_000):
    # No Cookie header, no cookie jar: server Set-Cookie is dropped.
    req = urllib.request.Request(url, headers={"User-Agent": ua,
                                                "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read(limit)
        if r.headers.get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        return r.status, r.geturl(), body.decode("utf-8", "replace")


def meta(page, prop):
    m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\']'
                  rf'[^>]+content=["\']([^"\']*)["\']', page, re.I)
    if not m:
        m = re.search(rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+'
                      rf'(?:property|name)=["\']{re.escape(prop)}["\']', page, re.I)
    return html.unescape(m.group(1)).strip() if m else ""


def visible_text(page):
    page = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", page)
    text = re.sub(r"(?s)<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


DOUYIN_ID = re.compile(r"(?:iesdouyin\.com/share/video|douyin\.com/video)/(\d+)")


def _find_aweme(node):
    """Recursively find the aweme dict (has desc + author/statistics)."""
    if isinstance(node, dict):
        if "desc" in node and ("author" in node or "statistics" in node):
            return node
        for v in node.values():
            found = _find_aweme(v)
            if found:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _find_aweme(v)
            if found:
                return found
    return None


def _first_url(d):
    urls = (d or {}).get("url_list") or []
    return urls[0] if urls else ""


def parse_douyin_page(page, aweme_id, final_url):
    m = re.search(r"window\._ROUTER_DATA\s*=\s*", page)
    if not m:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(page[m.end():].lstrip())
    except (ValueError, IndexError):
        return None
    item = _find_aweme(data)
    if not item:
        return None
    author = item.get("author") or {}
    stats = item.get("statistics") or {}
    video = item.get("video") or {}
    created = item.get("create_time")
    return {
        "ok": True,
        "platform": "douyin",
        "aweme_id": str(item.get("aweme_id") or aweme_id),
        "final_url": final_url,
        "description": item.get("desc", ""),
        "author": author.get("nickname", ""),
        "author_unique_id": author.get("unique_id", ""),
        "create_time": created,
        "create_time_iso": (datetime.datetime.fromtimestamp(
            created, datetime.timezone.utc).isoformat()
            if isinstance(created, (int, float)) else ""),
        "stats": {
            "digg": stats.get("digg_count"),
            "comment": stats.get("comment_count"),
            "share": stats.get("share_count"),
            "collect": stats.get("collect_count"),
        },
        "cover_url": _first_url(video.get("cover") or video.get("origin_cover")),
        # Watermarked play address as served; never rewritten to play.
        "play_url_watermarked": _first_url(video.get("play_addr")),
        "completeness": "share-page _ROUTER_DATA; no comment bodies, "
                        "no subtitles/transcript",
    }


def read_douyin(url):
    """Douyin branch. Returns (result_dict, exit_code). One fetch, no retry."""
    m = DOUYIN_ID.search(url)
    try:
        if m:  # known id -> official share page, mobile UA
            aweme_id = m.group(1)
            share = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
            status, final, page = fetch(share, ua=MOBILE_UA)
        elif "v.douyin.com" in url:  # short link -> follow redirect once
            status, final, page = fetch(url, ua=MOBILE_UA)
            m = DOUYIN_ID.search(final)
            if not m:  # expired short links bounce to the homepage
                return ({"ok": False, "platform": "douyin", "url": url,
                         "final_url": final,
                         "error": "short link did not resolve to a video "
                                  "(expired?); not retried"}, 1)
            aweme_id = m.group(1)
        else:
            return None  # not a Douyin video link; generic branch handles it
    except urllib.error.HTTPError as e:
        return ({"ok": False, "platform": "douyin", "http_status": e.code,
                 "error": f"HTTP {e.code}", "url": url}, 1)
    except Exception as e:
        return ({"ok": False, "platform": "douyin",
                 "error": str(e), "url": url}, 1)
    # Strip share-tracking query params from the reported URL.
    result = parse_douyin_page(page, aweme_id, final.split("?")[0])
    if not result:
        return ({"ok": False, "platform": "douyin", "http_status": status,
                 "final_url": final, "url": url,
                 "error": "no _ROUTER_DATA aweme in share page "
                          "(empty shell or structure changed); not retried"}, 1)
    result["http_status"] = status
    return result, 0


def _tag_text(page, element_id):
    m = re.search(rf'id=["\']{element_id}["\'][^>]*>(.*?)</', page, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def read_wechat_mp(url):
    """WeChat Official Account article branch. One fetch, no retry.

    Full text is server-rendered in the js_content div; images sit in
    data-src (mmbiz.qpic.cn, no hotlink protection). Publish time is a
    script variable (ori_create_time/create_time); the visible
    publish_time element is an empty JS-filled shell. Read/like/comment
    counts and article history need a logged-in session — not fetched.
    Temporary signed links (src/timestamp/signature) expire, and some
    IPs get an 环境异常 verification page: report honestly, never bypass.
    """
    try:
        # Article pages run several MB of obfuscated JS around the body.
        status, final, page = fetch(url, limit=10_000_000)
    except urllib.error.HTTPError as e:
        return ({"ok": False, "platform": "wechat_mp", "http_status": e.code,
                 "error": f"HTTP {e.code}", "url": url}, 1)
    except Exception as e:
        return ({"ok": False, "platform": "wechat_mp",
                 "error": str(e), "url": url}, 1)
    if "wappoc_appmsgcaptcha" in page or "环境异常" in page:
        return ({"ok": False, "platform": "wechat_mp", "http_status": status,
                 "final_url": final, "url": url,
                 "error": "环境异常 verification page; stopped, not bypassed"}, 1)
    start = page.find('id="js_content"')
    if start < 0:
        return ({"ok": False, "platform": "wechat_mp", "http_status": status,
                 "final_url": final, "url": url,
                 "error": "no js_content in page (deleted/expired link or "
                          "structure changed); not retried"}, 1)
    end = len(page)
    for marker in ("rich_media_area_extra", "rich_media_tool", "js_pc_qr_code"):
        pos = page.find(marker, start)
        if 0 <= pos < end:
            end = pos
    content = page[page.find(">", start) + 1:end]
    text = visible_text(content)
    if len(text) < 20:
        return ({"ok": False, "platform": "wechat_mp", "http_status": status,
                 "final_url": final, "url": url,
                 "error": "js_content present but body empty; not retried"}, 1)
    images = [html.unescape(u) for u in
              re.findall(r'data-src=["\']([^"\']+)["\']', content)]
    created = None
    m = re.search(r"(?:ori_create_time|create_time)\s*[:=]\s*['\"]?(\d{10})",
                  page)
    if m:
        created = int(m.group(1))
    result = {
        "ok": True,
        "platform": "wechat_mp",
        "http_status": status,
        "final_url": final,
        "title": meta(page, "og:title") or _tag_text(page, "activity-name"),
        "account": _tag_text(page, "js_name"),
        "summary": meta(page, "og:description"),
        "create_time": created,
        "create_time_iso": (datetime.datetime.fromtimestamp(
            created, datetime.timezone.utc).isoformat() if created else ""),
        "text": text,
        "images": images,
        "completeness": "full article body from js_content; no read/like/"
                        "comment counts, no article history",
    }
    return result, 0


def main():
    if len(sys.argv) != 2:
        print(json.dumps({"ok": False, "error": "usage: read_public.py <public-url>"}))
        return 2
    url = sys.argv[1]
    if "weixin.qq.com/sph/" in url or "channels.weixin.qq.com" in url:
        # Channels preview page is an empty JS shell; data loads via a
        # credentialed internal API. Confirm type only, fetch nothing.
        print(json.dumps(
            {"ok": False, "platform": "wechat_channels", "url": url,
             "error": "视频号链接，免登录读不到内容（预览页为空壳）；"
                      "请用户保存/录屏或复制文案"},
            ensure_ascii=False, indent=2))
        return 1
    if "mp.weixin.qq.com" in url:
        result, code = read_wechat_mp(url)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    if "douyin.com" in url:
        douyin = read_douyin(url)
        if douyin is not None:
            result, code = douyin
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return code
    try:
        status, final, page = fetch(url)
    except urllib.error.HTTPError as e:
        print(json.dumps({"ok": False, "http_status": e.code,
                          "error": f"HTTP {e.code}", "url": url}, ensure_ascii=False))
        return 1
    except Exception as e:  # network/DNS/timeout — report, never retry-loop
        print(json.dumps({"ok": False, "error": str(e), "url": url}, ensure_ascii=False))
        return 1
    title_m = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    title = html.unescape(title_m.group(1)).strip() if title_m else ""
    text = visible_text(page)
    og_title, og_desc = meta(page, "og:title"), meta(page, "og:description")
    desc = meta(page, "description")
    wall = bool(WALL.search(title)) or (len(text) < 300 and bool(WALL.search(text)))
    result = {
        "ok": bool(og_title or og_desc or len(text) > 300) and not wall,
        "http_status": status,
        "final_url": final,
        "title": og_title or title,
        "description": og_desc or desc,
        "text_excerpt": text[:1500],
        "login_wall_suspected": wall,
        "completeness": "unverified — public page shell/meta only, not full post body",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
