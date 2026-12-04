#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公开 Telegram 频道目录站可达性探测（境外节点跑，只读公开页，不登录）。"""
import re, json, urllib.request, urllib.parse
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
SITES = [
    "https://telegramchannels.me/channels",
    "https://telegramchannels.me/categories",
    "https://tlgrm.eu/channels",
    "https://lyzem.com/search?q=%E4%B8%AD%E6%96%87",
    "https://tgstat.com/ratings/channels",
    "https://combot.org/top/telegram/groups",
    "https://telemetr.io/en/channels",
]
R = re.compile(r't\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})')

def probe(u):
    try:
        req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
        with urllib.request.urlopen(req, timeout=20) as r:
            b = r.read()
            h = b.decode("utf-8", "ignore")
            return {"url": u, "status": r.status, "len": len(b), "links": len(set(R.findall(h)))}
    except Exception as e:
        return {"url": u, "status": getattr(e, "code", 0), "err": str(e)[:60]}

if __name__ == "__main__":
    out = [probe(u) for u in SITES]
    for o in out:
        print("[dir]", json.dumps(o, ensure_ascii=False), flush=True)
