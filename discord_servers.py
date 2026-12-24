#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discord 公开服务器发现（不含消息抓取）。
说明：Discord 消息正文需 Bot Token 或用户授权才能读取，无凭据只能做公开服务器目录发现，
因此本脚本只产出服务器清单（名称/邀请链接/主题标签），不写入情报 feed，不伪造成正文。
合规：只访问公开服务器目录页，不加入服务器、不读取任何频道消息。"""
import os, re, json, time, urllib.request, urllib.parse, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "discord_servers.json")
JINA = os.environ.get("JINA_KEY", "").strip()

TAGS = ["china", "chinese", "taiwan", "hong-kong", "geopolitics", "osint", "cybersecurity", "news"]
PAT = re.compile(r'href="/server/(\d+)"[^>]*>([^<]{2,60})<', re.I)


def fetch(u, timeout=25):
    hdr = {"User-Agent": "Mozilla/5.0 (compatible; intelhub-osint/1.0)"}
    if JINA:
        u = "https://r.jina.ai/" + u
        hdr["Authorization"] = "Bearer " + JINA
    r = urllib.request.Request(u, headers=hdr)
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return f.read().decode("utf-8", "ignore")


def main():
    old = []
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        pass
    have = {(x.get("invite") or x.get("id")) for x in old}
    new = []
    for t in TAGS:
        url = "https://disboard.org/servers/tag/" + urllib.parse.quote(t)
        try:
            h = fetch(url)
        except Exception as e:
            print("[discord] 目录失败", t, e, flush=True)
            time.sleep(2)
            continue
        for sid, name in PAT.findall(h)[:60]:
            if sid in have:
                continue
            new.append({"id": sid, "name": re.sub(r"\s+", " ", name).strip(),
                        "invite": "https://disboard.org/server/" + sid, "tag": t,
                        "seen_at": datetime.date.today().isoformat(),
                        "note": "需授权Bot Token方可读取频道消息"})
            have.add(sid)
        time.sleep(2)
    out = (old + new)[-2000:]
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[discord] 新增服务器 %d 个，累计 %d（仅清单，不含消息）" % (len(new), len(out)))


if __name__ == "__main__":
    main()
