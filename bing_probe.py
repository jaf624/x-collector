#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bing_probe.py —— 验证 Bing 对议题检索 / site: 补采是否可用（必须在境外节点跑）

本地/中国区 bing.com 会跳 cn.bing.com 并忽略 site: 限定，只有境外 runner 的结果才可信。
两种用法都测：
  1) 普通关键词 -> RSS（看真实 URL、日期新鲜度）
  2) site:<host> -> RSS 与 HTML（看 site 限定是否生效、能否拿到真实文章链接）
"""
import json, re, time, urllib.parse
import xml.etree.ElementTree as ET
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
OUT = "data/bing_probe.json"


def bing_rss(q, count=20):
    u = "https://www.bing.com/search?" + urllib.parse.urlencode(
        {"q": q, "format": "rss", "count": str(count)})
    try:
        r = requests.get(u, headers=H, timeout=20)
        if r.status_code != 200:
            return {"http": r.status_code, "items": []}
        root = ET.fromstring(r.content)
        items = [{"t": (it.findtext("title") or "")[:90],
                  "l": (it.findtext("link") or ""),
                  "d": (it.findtext("pubDate") or "")[:30]}
                 for it in root.iter("item")]
        return {"http": r.status_code, "items": items}
    except Exception as e:
        return {"http": 0, "err": f"{type(e).__name__}:{str(e)[:60]}", "items": []}


def bing_html(q):
    u = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": q, "count": "30"})
    try:
        r = requests.get(u, headers=H, timeout=20)
        b = r.text
        links = []
        for blk in re.findall(r'class="b_algo"[\s\S]{0,1200}?</li>', b):
            for x in re.findall(r'href="(https?://[^"]+)"', blk):
                if "bing.com" not in x and "microsoft.com" not in x:
                    links.append(x)
        return {"http": r.status_code, "links": list(dict.fromkeys(links))[:10]}
    except Exception as e:
        return {"http": 0, "err": f"{type(e).__name__}:{str(e)[:60]}", "links": []}


def main():
    res = {"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "runs": []}

    # 1) 普通议题检索
    for q in ["China rare earth export control", "South China Sea coast guard collision"]:
        r = bing_rss(q)
        res["runs"].append({"kind": "rss_topic", "q": q, "http": r["http"],
                            "n": len(r["items"]), "items": r["items"][:5]})

    # 2) site: 限定（RSS 与 HTML 各一）
    for h in ["rand.org", "understandingwar.org", "carnegieendowment.org"]:
        r = bing_rss(f"site:{h}")
        res["runs"].append({"kind": "rss_site", "q": h, "http": r["http"],
                            "n": len(r["items"]), "items": r["items"][:5]})
        hh = bing_html(f"site:{h}")
        res["runs"].append({"kind": "html_site", "q": h, "http": hh["http"],
                            "n": len(hh["links"]), "links": hh["links"][:5]})

    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for r in res["runs"]:
        print(f"[{r['kind']}] {r['q'][:34]:36} http={r['http']} n={r['n']}")
        for it in (r.get("items") or [])[:2]:
            print("    ", (it.get("t") or "")[:60], "|", (it.get("l") or "")[:60])
        for l in (r.get("links") or [])[:2]:
            print("    ", l[:80])


if __name__ == "__main__":
    main()
