#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tg_expand2.py — 群组线频道扩容（目录站 + 现网互引 → 探测验证 → 候选池）

现状：tg_channels.json 只有 83 个频道，且集中在少数几个老频道。
本脚本从公开目录站与已抓消息正文里抽 t.me 频道名，逐个探测
https://t.me/s/<ch> 是否可访问、订阅数、最新发帖时间，输出候选池供人工转正。

输出 out/tg_candidates.json
用法：python3 crawl/tg_expand2.py [--min-subs 300] [--max-age 45]
"""
import json, os, re, sys, datetime, html as htmlmod
from concurrent.futures import ThreadPoolExecutor
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 目录站 / 榜单（境外出口可达）
DIRS = [
    "https://tlgrm.eu/channels",
    "https://tlgrm.eu/channels?lang=zh",
    "https://combot.org/top/telegram/groups",
    "https://combot.org/top/telegram/channels",
    "https://telegramchannels.me/channels",
    "https://telegramchannels.me/channels?category=news",
]

CH_RE = re.compile(r"(?:t\.me/(?:s/)?|tlgrm\.eu/channels/@|telegramchannels\.me/channels/)([A-Za-z][A-Za-z0-9_]{4,31})")
SUBS_RE = re.compile(r'tgme_page_extra[^>]*>([^<]+)<')
TITLE_RE = re.compile(r'tgme_page_title[^>]*>\s*(?:<[^>]+>\s*)*([^<]{2,80})<')
TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')
BAD = {"joinchat", "share", "s", "addstickers", "proxy", "socks", "iv", "telegram", "durov"}


def get(u, timeout=25):
    req = urllib.request.Request(u, headers={"User-Agent": UA,
                                             "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                                             "Referer": "https://t.me/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(400000).decode("utf-8", "ignore")


def harvest(src):
    try:
        page = get(src)
    except Exception as e:
        return src, [], "%s:%s" % (type(e).__name__, str(e)[:40])
    got = []
    for m in CH_RE.finditer(page):
        c = m.group(1).lower()
        if c not in BAD:
            got.append(c)
    return src, got, "ok"


def probe(ch, min_subs=300, max_age=45):
    try:
        page = get("https://t.me/s/" + ch, 20)
    except Exception as e:
        return {"ch": ch, "ok": False, "err": type(e).__name__}
    if "tgme_widget_message" not in page:
        return {"ch": ch, "ok": False, "err": "no_messages"}
    t = TITLE_RE.search(page)
    title = htmlmod.unescape(re.sub(r"\s+", " ", t.group(1)).strip()) if t else ""
    subs = 0
    s = SUBS_RE.search(page)
    if s:
        digits = re.sub(r"[^\d]", "", s.group(1))
        subs = int(digits) if digits else 0
    times = TIME_RE.findall(page)
    last = times[-1][:10] if times else ""
    age = 999
    if last:
        try:
            age = (datetime.date.today() - datetime.date(*map(int, last.split("-")))).days
        except Exception:
            pass
    return {"ch": ch, "ok": True, "title": title[:60], "subs": subs,
            "last": last, "age": age, "msgs": page.count("tgme_widget_message_wrap"),
            "pass": subs >= min_subs and age <= max_age}


def main():
    min_subs, max_age = 300, 45
    if "--min-subs" in sys.argv:
        min_subs = int(sys.argv[sys.argv.index("--min-subs") + 1])
    if "--max-age" in sys.argv:
        max_age = int(sys.argv[sys.argv.index("--max-age") + 1])

    known = json.load(open(os.path.join(ROOT, "tg_channels.json"), encoding="utf-8"))
    known = set(k.lower() for k in (known.keys() if isinstance(known, dict) else known))

    with ThreadPoolExecutor(max_workers=5) as ex:
        dirs = list(ex.map(harvest, DIRS))
    cands, srcstat = [], {}
    for src, got, st in dirs:
        srcstat[src] = {"n": len(got), "st": st}
        cands += got
        print("  %-55s %s n=%d" % (src, st, len(got)))

    # 现网消息正文里的互相引用
    for f in ("out/tg_msgs_0.json", "out/tg_msgs_1.json"):
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        try:
            rows = json.load(open(p, encoding="utf-8")).get("rows", [])
        except Exception:
            continue
        for r in rows:
            for m in re.findall(r"t\.me/([A-Za-z][A-Za-z0-9_]{4,31})", (r.get("content") or "")):
                cands.append(m.lower())

    pool = [c for c in dict.fromkeys(cands) if c not in known and c not in BAD]
    print("候选去重后 %d 个（已排除已知 %d 个）" % (len(pool), len(known)))
    pool = pool[:900]

    with ThreadPoolExecutor(max_workers=12) as ex:
        res = list(ex.map(lambda c: probe(c, min_subs, max_age), pool))
    ok = [r for r in res if r.get("ok")]
    passed = [r for r in ok if r.get("pass")]
    passed.sort(key=lambda r: -r["subs"])
    print("探测 %d：可访问 %d，达标 %d（订阅>=%d 且 %d 天内发过）"
          % (len(pool), len(ok), len(passed), min_subs, max_age))

    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    out = os.path.join(ROOT, "out/tg_candidates.json")
    json.dump({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "dir_sources": srcstat, "probed": len(pool), "reachable": len(ok),
               "passed": passed, "rejected": [r for r in ok if not r.get("pass")][:200]},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)
    for r in passed[:30]:
        print("   + %-28s subs=%-7d last=%s  %s" % (r["ch"], r["subs"], r["last"], r["title"]))
    print("->", out)


if __name__ == "__main__":
    main()
