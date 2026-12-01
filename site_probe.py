#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""site_probe.py —— 对 RSS 抓不动的源，验证 Google News site: 索引能否覆盖

背景：feed_recover 之后仍有一批源拿不到 feed（WAF 403 / 站点不提供 RSS / 境外也连不上），
Jina 通道已欠费(402)无法兜底。改用搜索引擎索引当"借道"通道：
    news.google.com/rss/search?q=site:<host>
能稳定拿到该站近 30 天的公开报道标题与链接，正文再走 body_backfill。

用法：python3 site_probe.py [--window 30] [--limit N]
输出：data/site_probe.json（逐站覆盖统计，不落正文，避免敏感内容外溢）
"""
import json, time, argparse, urllib.parse
import concurrent.futures as cf
import xml.etree.ElementTree as ET
import requests

FEEDREC = "data/feed_recover.json"
OUT = "data/site_probe.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
H = {"User-Agent": UA}


def gnews(q, timeout=15):
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    try:
        r = requests.get(u, headers=H, timeout=timeout)
        if r.status_code != 200 or not r.content:
            return None
        root = ET.fromstring(r.content)
        return list(root.iter("item"))
    except Exception:
        return None


def work(host, window):
    items = gnews(f"site:{host} when:{window}d")
    if items is None:
        return {"host": host, "ok": False, "n": 0, "recent": 0, "err": "fetch_fail"}
    recent = 0
    for it in items:
        pub = (it.findtext("pubDate") or "")
        # 简单判断：能解析出日期就算近期（when:Nd 已由搜索引擎过滤）
        if pub:
            recent += 1
    return {"host": host, "ok": True, "n": len(items), "recent": recent}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--candidates", default="", help="改探候选域名清单，如 data/site_candidates.json")
    a = ap.parse_args()

    if a.candidates:
        hosts = list(dict.fromkeys(json.load(open(a.candidates, encoding="utf-8"))["hosts"]))
        print(f"[candidates] {a.candidates} {len(hosts)} 个域名", flush=True)
    else:
        d = json.load(open(FEEDREC, encoding="utf-8"))
        hosts = list(dict.fromkeys(
            x["host"] for x in d["results"] if not x.get("new_feed")))
    if a.limit:
        hosts = hosts[: a.limit]
    print(f"待验证 {len(hosts)} 个站", flush=True)

    out, t0 = [], time.time()
    with cf.ThreadPoolExecutor(8) as ex:
        for i, r in enumerate(ex.map(lambda h: work(h, a.window), hosts), 1):
            out.append(r)
            if i % 15 == 0:
                print(f"  {i}/{len(hosts)} covered="
                      f"{sum(1 for q in out if q['n'])} t={time.time()-t0:.0f}s",
                      flush=True)

    cov = [r for r in out if r["n"] > 0]
    summary = {
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "window_days": a.window,
        "probed": len(out),
        "covered": len(cov),
        "cover_rate": round(len(cov) / max(1, len(out)), 3),
        "with_5plus": sum(1 for r in out if r["n"] >= 5),
        "results": out,
    }
    json.dump(summary, open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(json.dumps({k: summary[k] for k in
                      ("probed", "covered", "cover_rate", "with_5plus")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
