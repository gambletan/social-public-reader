#!/usr/bin/env python3
"""Read a public Xiaohongshu/Douyin share link without login.

Our own thin wrapper (stdlib only): fetch the public URL once, parse
OpenGraph/meta/title and visible text, detect login walls honestly.
No cookies, no session reuse, no retry loops, no risk-control bypass.
Design inspired by studying Agent-Reach (MIT, github.com/Panniantong/Agent-Reach)
channel layout; no code copied — their Xiaohongshu channel requires OpenCLI
plus a logged-in dedicated browser, which we deliberately do not implement.
"""
import gzip
import html
import json
import re
import sys
import urllib.request
import urllib.error

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")
WALL = re.compile(r"登录|登入|注册|验证码|安全验证|log\s*in|sign\s*in|"
                  r"just a moment|access denied|请先登录|扫码登录", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read(2_000_000)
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


def main():
    if len(sys.argv) != 2:
        print(json.dumps({"ok": False, "error": "usage: read_public.py <public-url>"}))
        return 2
    url = sys.argv[1]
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
