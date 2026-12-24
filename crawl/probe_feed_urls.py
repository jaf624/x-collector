#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""probe_feed_urls.py — 直给 URL 的 feed 探测（泄密/档案/官方文件/军备/高层）
与 probe_feeds.py（按 host 猜路径）互补：本脚本只测指定的完整 feed 地址。
输出 out/probe_feeds2.json
"""
import json, re, os, datetime
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CAND = [
 # 泄密 / 档案 / 内部文件
 ("维基解密", "https://wikileaks.org/feed/", "leak"),
 ("DDoSecrets", "https://ddosecrets.org/feed.xml", "leak"),
 ("DocumentCloud", "https://api.documentcloud.org/api/documents.json?per_page=25&order=created_at", "leak"),
 ("ICIJ", "https://www.icij.org/feed/", "leak"),
 ("MuckRock", "https://www.muckrock.com/news/feed/", "leak"),
 ("FBI Vault", "https://vault.fbi.gov/RSS/New%20Files", "leak"),
 ("CIA FOIA", "https://www.cia.gov/readingroom/rss.xml", "leak"),
 ("DOJ 新闻", "https://www.justice.gov/news/rss", "leak"),
 ("GOV.UK 发布", "https://www.gov.uk/government/publications.atom", "leak"),
 ("GOV.UK 新闻", "https://www.gov.uk/search/news-and-communications.atom", "leak"),
 ("The Intercept", "https://theintercept.com/feed/?rss", "leak"),
 ("Bellingcat", "https://www.bellingcat.com/feed/", "leak"),
 ("ProPublica", "https://www.propublica.org/feeds/propublica/main", "leak"),
 ("Europol", "https://www.europol.europa.eu/cms/api/rss/news", "leak"),
 # 高层动向
 ("白宫", "https://www.whitehouse.gov/feed/", "leader"),
 ("克里姆林宫", "http://en.kremlin.ru/rss", "leader"),
 ("欧盟委员会", "https://ec.europa.eu/commission/presscorner/api/rss?language=en", "leader"),
 ("欧洲理事会", "https://www.consilium.europa.eu/en/rss/", "leader"),
 ("Politico欧洲", "https://www.politico.eu/feed/", "leader"),
 ("韩联社英文", "https://en.yna.co.kr/RSS/news.xml", "leader"),
 ("NHK英文", "https://www3.nhk.or.jp/nhkworld/en/news/rss/all.xml", "leader"),
 # 军备 / 军演
 ("NATO", "https://www.nato.int/cps/en/natohq/news_rss.htm", "mil"),
 ("美陆军", "https://www.army.mil/rss/", "mil"),
 ("美海军", "https://www.navy.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=1060&max=25", "mil"),
 ("美空军", "https://www.af.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=16&max=25", "mil"),
 ("美陆战队", "https://www.marines.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=44&max=25", "mil"),
 ("美太空军", "https://www.spaceforce.mil/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=20&max=25", "mil"),
 ("USNI News", "https://news.usni.org/feed", "mil"),
 ("Defense News", "https://www.defensenews.com/arc/outboundfeeds/rss/?outputType=xml", "mil"),
 ("Military Times", "https://www.militarytimes.com/arc/outboundfeeds/rss/", "mil"),
 ("Breaking Defense", "https://breakingdefense.com/feed/", "mil"),
 ("Naval News", "https://www.navalnews.com/feed/", "mil"),
 ("Army Technology", "https://www.army-technology.com/feed/", "mil"),
 ("Naval Technology", "https://www.naval-technology.com/feed/", "mil"),
 ("Airforce Technology", "https://www.airforce-technology.com/feed/", "mil"),
 ("War on the Rocks", "https://warontherocks.com/feed/", "mil"),
 ("RUSI", "https://rusi.org/rss/all", "mil"),
 ("SIPRI", "https://www.sipri.org/rss/news", "mil"),
 ("ISW", "https://www.understandingwar.org/backlinks/rss.xml", "mil"),
 ("Defense One", "https://www.defenseone.com/rss/all/", "mil"),
 ("19FortyFive", "https://www.19fortyfive.com/feed/", "mil"),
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
              open("out/probe_feeds2.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("-> out/probe_feeds2.json")

if __name__ == "__main__":
    main()
