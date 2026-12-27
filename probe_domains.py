#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""站群 RSS 探测：给定域名清单，逐站找可解析的 feed。

用于政府/机构/军方站群扩源——这些站不发搜索，但多数有 RSS 或 sitemap。
输入 data/probe_targets.json [{domain, org, type}]，输出 data/probe_result.json
"""
import os, re, json, time, socket, datetime, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
IN = os.path.join(DATA, "probe_targets.json")
OUT = os.path.join(DATA, "probe_result.json")
socket.setdefaulttimeout(20)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"}
FEED_PATHS = ["/feed", "/feed/", "/rss", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml",
              "/news/feed", "/press/feed", "/rss/", "/feeds/posts/default", "/?feed=rss2",
              "/news/rss", "/media/rss", "/en/feed", "/newsroom/feed"]
WORKERS = 14

def http(url, timeout=15, limit=300000):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit).decode("utf-8", "ignore")

def looks_feed(x):
    h = x[:3000].lower()
    return ("<rss" in h or "<feed" in h or "<rdf" in h) and ("<item" in x.lower() or "<entry" in x.lower())

def probe(domain):
    cands = []
    for scheme in ("https://", "http://"):
        try:
            html = http(scheme + domain, timeout=14, limit=250000)
            for m in re.finditer(r'<link[^>]+application/(?:rss|atom)\+xml[^>]*>', html, re.I):
                h = re.search(r'href=["\']([^"\']+)', m.group(0), re.I)
                if h:
                    u = urllib.parse.urljoin(scheme + domain, h.group(1))
                    if u not in cands: cands.append(u)
            break
        except Exception:
            continue
    for p in FEED_PATHS:
        u = "https://" + domain + p
        if u not in cands: cands.append(u)
    for u in cands[:8]:
        try:
            body = http(u, timeout=12)
        except Exception:
            continue
        if not looks_feed(body): continue
        n = len(re.findall(r"<item[\s>]", body, re.I)) + len(re.findall(r"<entry[\s>]", body, re.I))
        if n >= 2:
            return u, n
    return None, 0

def main():
    t0 = time.time()
    tg = json.load(open(IN, encoding="utf-8"))
    print("待探测域名", len(tg))
    out = {}
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(probe, x["domain"]): x for x in tg}
        for f in as_completed(futs):
            x = futs[f]; done += 1
            try: feed, n = f.result()
            except Exception: feed, n = None, 0
            if feed:
                out[x["domain"]] = {"feed": feed, "items": n, "org": x.get("org", ""), "type": x.get("type", "")}
            if done % 150 == 0:
                print("  %d/%d 已确认 %d" % (done, len(tg), len(out)))
    res = {"generated_at": datetime.datetime.utcnow().isoformat() + "Z", "probed": len(tg),
           "feeds_found": len(out), "elapsed_sec": round(time.time()-t0,1), "feeds": out}
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("完成：探测 %d，确认 RSS %d，耗时 %.0f 秒" % (len(tg), len(out), time.time()-t0))

if __name__ == "__main__":
    main()
