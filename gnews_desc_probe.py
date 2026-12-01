#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gnews_desc_probe.py —— 看 Google News RSS 的 description 里有没有原文链接；顺测 GDELT 退避

若 <description> 内含 <a href="原文URL">，则无需 resolve 跳转链即可直取真实地址，
议题通道可零成本复活。GDELT 用 20s 间隔单发，看 429 是否能退避成功。
"""
import json, re, time, urllib.parse
import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
OUT = "data/gnews_desc_probe.json"


def main():
    res = {"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    # 1) GNews RSS description 结构
    q = "China rare earth export control after:2026-11-28"
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    try:
        r = requests.get(u, headers=H, timeout=25)
        body = r.text
        its = re.findall(r"<item>[\s\S]*?</item>", body)
        res["gnews"] = {"http": r.status_code, "items": len(its)}
        samples = []
        for it in its[:6]:
            desc = re.search(r"<description>([\s\S]*?)</description>", it)
            link = re.search(r"<link>([\s\S]*?)</link>", it)
            src = re.search(r'<source url="([^"]*)"', it)
            d = desc.group(1) if desc else ""
            # 只统计，不落敏感正文
            hrefs = re.findall(r'href="(https?://[^"]+)"', d)
            samples.append({"has_href": bool(hrefs),
                            "href_host": (re.search(r"https?://([^/]+)", hrefs[0]).group(1) if hrefs else ""),
                            "src_host": (src.group(1) if src else ""),
                            "link_kind": ("gnews" if "news.google.com" in (link.group(1) if link else "") else "direct")})
        res["gnews"]["samples"] = samples
        print("[gnews]", json.dumps(res["gnews"], ensure_ascii=False))
    except Exception as e:
        res["gnews"] = {"err": f"{type(e).__name__}:{str(e)[:60]}"}
        print("[gnews] ERR", res["gnews"])

    # 2) GDELT 退避单发
    time.sleep(20)
    p = {"query": "domain:rand.org", "mode": "artlist", "format": "json",
         "maxrecords": "10", "timespan": "7d", "sort": "datedesc"}
    try:
        r = requests.get("https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(p),
                         headers=H, timeout=25)
        txt = r.text
        n = txt.count('"url"')
        res["gdelt"] = {"http": r.status_code, "n": n, "head": txt[:120]}
        print("[gdelt]", r.status_code, "n=", n, txt[:100])
    except Exception as e:
        res["gdelt"] = {"err": f"{type(e).__name__}"}
        print("[gdelt] ERR", e)

    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
