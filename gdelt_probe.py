#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gdelt_probe.py —— 验证 GDELT DOC 2.0 API 能否替代 GNews 做议题检索与站点补采

GDELT 免费、返回真实原文 URL（无跳转链）、支持 domain: 限定与 timespan 时间窗，
理论上可同时替代 news.google.com/rss（resolve 全失败）和 Bing（site: 时灵时不灵）。
同时顺带测 Yahoo News RSS / Mojeek RSS。
"""
import json, time, urllib.parse
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
OUT = "data/gdelt_probe.json"
API = "https://api.gdeltproject.org/api/v2/doc/doc"


def gdelt(query, timespan="3d", maxrec=20, mode="artlist"):
    p = {"query": query, "mode": mode, "format": "json",
         "maxrecords": str(maxrec), "timespan": timespan, "sort": "datedesc"}
    u = API + "?" + urllib.parse.urlencode(p)
    try:
        r = requests.get(u, headers=H, timeout=25)
        if r.status_code != 200:
            return {"http": r.status_code, "n": 0, "arts": [], "raw": r.text[:100]}
        d = r.json()
        arts = d.get("articles", []) or []
        return {"http": 200, "n": len(arts), "arts": [
            {"d": a.get("seendate"), "dom": a.get("domain"), "lang": a.get("language"),
             "t": (a.get("title") or "")[:90], "u": a.get("url")} for a in arts[:8]]}
    except Exception as e:
        return {"http": 0, "err": f"{type(e).__name__}:{str(e)[:60]}", "n": 0, "arts": []}


def main():
    res = {"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "runs": []}
    cases = [
        ("kw", 'China "rare earth" export control'),
        ("kw_zh", '"稀土" 出口管制'),
        ("domain", "domain:rand.org"),
        ("domain_isk", "domain:understandingwar.org"),
        ("domain_arab", "domain:alarabiya.net"),
        ("domain_naval", "domain:navalnews.com"),
        ("src_country", 'sourcecountry:IL "Hezbollah"'),
    ]
    for tag, q in cases:
        r = gdelt(q)
        res["runs"].append({"tag": tag, "q": q, **r})
        print(f"[gdelt:{tag}] {q[:40]:42} http={r['http']} n={r['n']} {r.get('raw','')}")
        for a in r.get("arts", [])[:3]:
            print(f"    {a['d']} {a['dom'][:22]:24} {a['t'][:46]} | {a['u'][:60]}")
        time.sleep(5)

    # RSS 兜底候选
    for name, u in [("yahoo", "https://news.search.yahoo.com/rss?" + urllib.parse.urlencode(
                        {"p": "China rare earth export control"})),
                    ("mojeek", "https://www.mojeek.com/search?" + urllib.parse.urlencode(
                        {"q": "China rare earth export control", "fmt": "rss"}))]:
        try:
            r = requests.get(u, headers=H, timeout=25)
            body = r.text
            res["runs"].append({"tag": name, "http": r.status_code,
                                "n": body.count("<item>"), "head": body[:200]})
            print(f"[{name}] http={r.status_code} items={body.count('<item>')}")
        except Exception as e:
            print(f"[{name}] ERR {type(e).__name__}")

    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
