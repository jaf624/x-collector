#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""diag_leak.py — 一次性诊断：4 个没通的档案站真实结构 + 2 个新搜索通道可用性

目的不是抓数据，是把"为什么 404/403"和"新搜索通道通不通"一次性问清楚，
避免一轮一轮盲改。
"""
import re, sys
import urllib.request, urllib.parse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def get(u, t=25, ref=""):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
         "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
    if ref:
        h["Referer"] = ref
    with urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=t) as r:
        return r.read(400000).decode("utf-8", "ignore")


SITES = [
    ("NSArchive", ["https://nsarchive.gwu.edu/", "https://nsarchive.gwu.edu/briefing-book",
                   "https://nsarchive.gwu.edu/documents", "https://nsarchive2.gwu.edu/"]),
    ("PublicIntelligence", ["https://publicintelligence.net/"]),
    ("Cryptome", ["https://cryptome.org/", "http://cryptome.org/", "https://cryptome.org/2012/"]),
    ("DataBreaches", ["https://www.databreaches.net/", "https://databreaches.net/"]),
]
NAV = re.compile(r"/(about|contact|donate|privacy|terms|login|search|tag|category|author|feed|rss)", re.I)


def main():
    print("=" * 20, "档案站结构", "=" * 20)
    for name, urls in SITES:
        print("\n### %s" % name)
        for u in urls:
            try:
                page = get(u, 20, u)
            except Exception as e:
                print("  %-52s %s: %s" % (u, type(e).__name__, str(e)[:60]))
                continue
            print("  %-52s OK len=%d" % (u, len(page)))
            hrefs = []
            for m in re.finditer(r'href="([^"#]{8,120})"', page):
                h = m.group(1)
                if NAV.search(h) or re.search(r"\.(css|js|png|jpe?g|svg|ico|pdf|xml)", h, re.I):
                    continue
                if h not in hrefs:
                    hrefs.append(h)
            for h in hrefs[:14]:
                print("      ", h[:110])

    print("\n" + "=" * 20, "新搜索通道", "=" * 20)
    for kw in ["台海 局势", "涉密 文件"]:
        q = urllib.parse.quote(kw)
        for label, url in [
            ("mojeek", "https://www.mojeek.com/search?q=site%%3At.me+%s" % q),
            ("yandex", "https://yandex.com/search/?text=site%%3At.me+%s" % q),
            ("marginalia", "https://search.marginalia.nu/search?query=site%%3At.me+%s" % q),
        ]:
            try:
                page = get(url, 20, "https://" + label.split("-")[0] + ".com/")
            except Exception as e:
                print("  %-10s %-12s %s" % (label, kw, type(e).__name__))
                continue
            hits = set(re.findall(r"t\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{4,31})", page))
            print("  %-10s %-12s len=%-7d 频道命中=%d %s"
                  % (label, kw, len(page), len(hits), list(hits)[:6]))


if __name__ == "__main__":
    main()
