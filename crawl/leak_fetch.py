#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""leak_fetch.py — 泄密/档案站列表页抓取（泄露文件线主通道）

为什么不用 feed：Wikileaks、DDoSecrets、DocumentCloud、Public Intelligence
都验证过没有可用 RSS（404/403/HTML 页），feed 线接不进来。
改为直接解析列表页，取条目链接与标题，再回抓正文。

输出 out/leak_msgs_0.json（rows 格式，供入库）
用法：python3 crawl/leak_fetch.py [out.json] [--per 12]
"""
import json, os, re, sys, html as htmlmod, datetime
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# (名称, 列表页, 条目链接正则, 基址)
SITES = [
    ("DDoSecrets", "https://ddosecrets.org/", r'href="(/[a-z0-9\-_/]{3,80})"', "https://ddosecrets.org"),
    ("WikiLeaks", "https://wikileaks.org/-Leaks-.html",
     r'href="(https://wikileaks\.org/[^"]*?/news/[^"]+)"', "https://wikileaks.org"),
    ("PublicIntelligence", "https://publicintelligence.net/",
     r'href="(https://publicintelligence\.net/[a-z0-9\-]{6,80}/)"', "https://publicintelligence.net"),
    ("Cryptome", "https://cryptome.org/", r'href="([a-z0-9\-_]{4,40}\.htm)"', "https://cryptome.org"),
    ("ICIJ", "https://www.icij.org/investigations/",
     r'href="(https://www\.icij\.org/investigations/[a-z0-9\-]{4,60}/)"', "https://www.icij.org"),
]

TAG_RE = re.compile(r"<[^>]+>")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
OGIMG_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I)
DATE_RE = re.compile(r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)', re.I)
BODY_MIN = 300


def get(u, timeout=20):
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(250000).decode("utf-8", "ignore")


def clean(t):
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t or "", flags=re.S | re.I)
    t = TAG_RE.sub(" ", t)
    t = htmlmod.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def body_of(page):
    m = re.search(r"<article[^>]*>(.*?)</article>", page, re.S | re.I)
    seg = m.group(1) if m else page
    return clean(seg)[:6000]


def one_site(args):
    name, lst, pat, base, per = args
    rows, err = [], ""
    try:
        page = get(lst)
    except Exception as e:
        return name, [], "%s:%s" % (type(e).__name__, str(e)[:30])
    urls, seen = [], set()
    for m in re.finditer(pat, page):
        u = m.group(1)
        if u.startswith("/"):
            u = base + u
        if u in seen or u.rstrip("/") == lst.rstrip("/"):
            continue
        seen.add(u)
        urls.append(u)
    urls = urls[:per]

    def grab(u):
        try:
            p = get(u, 15)
            t = TITLE_RE.search(p)
            title = clean(t.group(1)) if t else ""
            b = body_of(p)
            if len(b) < BODY_MIN:
                return None
            im = OGIMG_RE.search(p)
            dt = DATE_RE.search(p)
            return {"url": u, "title": (title or b[:60])[:120], "source": name,
                    "published": (dt.group(1)[:25] if dt else ""),
                    "content": b, "image_url": (im.group(1) if im else ""),
                    "route": "leak", "lang": "en"}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = [r for r in ex.map(grab, urls) if r]
    return name, rows, err


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "out/leak_msgs_0.json")
    per = 12
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    args = [(n, l, p, b, per) for (n, l, p, b) in SITES]
    with ThreadPoolExecutor(max_workers=5) as ex:
        res = list(ex.map(one_site, args))

    rows, detail = [], {}
    for name, rs, err in res:
        detail[name] = {"ok": len(rs), "err": err}
        rows += rs
    seen, uniq = set(), []
    for r in rows:
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        uniq.append(r)

    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "stats": {"sites": len(SITES), "rows": len(uniq),
                         "with_img": sum(1 for r in uniq if r.get("image_url"))},
               "detail": detail, "rows": uniq},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("站点 %d 个，条目 %d 条（带图 %d）"
          % (len(SITES), len(uniq), sum(1 for r in uniq if r.get("image_url"))))
    for k, v in detail.items():
        print("  %-20s ok=%-3d %s" % (k, v["ok"], v["err"]))
    print("->", out)


if __name__ == "__main__":
    main()
