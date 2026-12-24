#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_feed_urls.py — 直给 URL 的 feed 探测（泄密/档案/官方文件/军备/高层）
与 probe_feeds.py（按 host 猜路径）互补：本脚本只测指定的完整 feed 地址。
输出 out/probe_feeds3.json
"""
import json, re, os, datetime
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CAND = [
 ("GOV.UK 公告atom", "https://www.gov.uk/government/announcements.atom", "leak"),
 ("GOV.UK 检索API", "https://www.gov.uk/api/search.json?filter_format=publication&order=-public_timestamp&count=30", "leak"),
 ("DocumentCloud 主页API", "https://www.documentcloud.org/api/documents.json?per_page=20", "leak"),
 ("OCCRP", "https://www.occrp.org/en/rss", "leak"),
 ("Public Intelligence", "https://publicintelligence.net/feed/", "leak"),
 ("调查报道局TBIJ", "https://www.thebureauinvestigates.com/feed/", "leak"),
 ("Reveal", "https://www.revealnews.org/feed/", "leak"),
 ("Finance Uncovered", "https://financeuncovered.org/feed/", "leak"),
 ("Property of the People", "https://propertyofthepeople.org/feed/", "leak"),
 ("Cryptome", "https://cryptome.org/cryptome.rss", "leak"),
 ("MuckRock 修正", "https://www.muckrock.com/feed/", "leak"),
 ("白宫新闻", "https://www.whitehouse.gov/news/feed/", "leader"),
 ("白宫行政令", "https://www.whitehouse.gov/presidential-actions/feed/", "leader"),
 ("克里姆林宫事件", "http://kremlin.ru/events/president/news.rss", "leader"),
 ("印度PIB", "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3", "leader"),
 ("台湾总统府", "https://www.president.gov.tw/RSS/1", "leader"),
 ("NATO rss", "https://www.nato.int/cps/en/natohq/rss.xml", "mil"),
 ("TWZ 战区", "https://www.twz.com/feed", "mil"),
 ("Defense World", "https://www.defenseworld.net/feed", "mil"),
 ("Bulgarian Military", "https://bulgarianmilitary.com/feed/", "mil"),
 ("Marine Corps Times", "https://www.marinecorpstimes.com/arc/outboundfeeds/rss/", "mil"),
 ("Navy Times", "https://www.navytimes.com/arc/outboundfeeds/rss/", "mil"),
 ("Air Force Times", "https://www.airforcetimes.com/arc/outboundfeeds/rss/", "mil"),
 ("Army Times", "https://www.armytimes.com/arc/outboundfeeds/rss/", "mil"),
 ("RUSI 修正", "https://rusi.org/rss/news", "mil"),
 ("ISW 修正", "https://www.understandingwar.org/feed", "mil"),
]

def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,application/json,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(500000)

def parse(raw):
    t = raw.decode("utf-8", "ignore")
    if t.lstrip()[:1] in "[{":
        try:
            d = json.loads(t)
            if isinstance(d, dict) and "documents" in d:
                docs = d["documents"]
                return len(docs), (docs[0].get("created_at") or "")[:10] if docs else "", "json"
        except Exception:
            pass
    n = len(re.findall(r"<(?:item|entry)[\s>]", t))
    ds = re.findall(r"<(?:pubDate|published|updated|dc:date)>([^<]{6,40})</(?:pubDate|published|updated|dc:date)>", t)
    return n, (sorted(ds)[-1][:25] if ds else ""), "xml"

def worker(c):
    name, url, cat = c
    try:
        st, raw = fetch(url)
        n, latest, kind = parse(raw)
        if n == 0 and b"<html" in raw[:3000].lower():
            return {"name": name, "url": url, "cat": cat, "status": "html_page", "entries": 0}
        return {"name": name, "url": url, "cat": cat, "status": "ok" if n else "empty",
                "entries": n, "latest": latest, "kind": kind}
    except urllib.error.HTTPError as e:
        return {"name": name, "url": url, "cat": cat, "status": f"http_{e.code}", "entries": 0}
    except Exception as e:
        return {"name": name, "url": url, "cat": cat, "status": "dead", "err": type(e).__name__, "entries": 0}

def main():
    with ThreadPoolExecutor(max_workers=12) as ex:
        res = list(ex.map(worker, CAND))
    ok = [r for r in res if r["status"] == "ok"]
    print(f"候选 {len(res)}  可用 {len(ok)}")
    for r in sorted(res, key=lambda x: (x["status"] != "ok", -x.get("entries", 0))):
        print(f"  {r['status']:12s} {r.get('entries',0):5d} {str(r.get('latest',''))[:19]:20s} {r['cat']:7s} {r['name']}")
    os.makedirs("out", exist_ok=True)
    json.dump({"ts": datetime.datetime.utcnow().isoformat(), "total": len(res), "ok": len(ok), "results": res},
              open("out/probe_feeds3.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("-> out/probe_feeds3.json")

if __name__ == "__main__":
    main()
