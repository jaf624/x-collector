#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从自有语料正文里提取 Telegram 账号线索并探活（境外节点执行）。

思路：境外群组的帖子几乎都会带上"加入/关注/转发到"的 t.me 链接或 @账号，
所以已抓到的中文群组本身就是一张活的关系网。比爬公开目录更准，
因为提链的通常是同一圈层（港援/维权/爆料/内部资料分发）。

输入：data/telegram_feed.json、intel_brief.json、intel_feed.json、x_feed.json、gh_feed.json
输出：data/tg_discovered.json（status=pending_review，source=link）

合规：只读公开预览页，不登录不加入，不存正文，不下载媒体。
"""
import os, re, json, time, datetime, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
import telegram_collect as tc

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "tg_discovered.json")
CFG = os.path.join(ROOT, "targets", "telegram.json")
SRC = ["telegram_feed.json", "intel_brief.json", "intel_feed.json", "gh_feed.json", "x_feed.json"]
CTX, UA = tc.CTX, tc.UA
ZH_RE = re.compile(r'[\u4e00-\u9fff]')
# t.me/xxx、t.me/s/xxx、t.me/+hash 群邀请、@xxx
PAT = re.compile(r't\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})|(?<![\w.])@([A-Za-z][A-Za-z0-9_]{4,31})')
BLK = {"telegram", "share", "joinchat", "addstickers", "login", "proxy", "socks", "settings",
       "premium", "username", "durov", "auth", "stickers", "invoice", "wallet", "buy", "stars",
       "android", "ios", "desktop", "web", "blog", "press", "tos", "privacy", "apps", "dl",
       "channel", "group", "bot", "contact", "support", "help", "news"}
MAX_PROBE = 260


def get(u, timeout=12):
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "ignore")


def harvest():
    names, per = {}, {}
    for fn in SRC:
        p = os.path.join(DATA, fn)
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, list):
            continue
        n0 = 0
        for it in d:
            if not isinstance(it, dict):
                continue
            blob = " ".join(str(it.get(k) or "") for k in ("lead", "summary", "content", "title", "note"))
            for a, b in PAT.findall(blob):
                nm = (a or b).lower()
                if nm in BLK or len(nm) < 4:
                    continue
                if nm not in names:
                    names[nm] = fn
                    n0 += 1
        per[fn] = n0
    print("[link] 语料提链 %s 合计 %d" % (json.dumps(per), len(names)), flush=True)
    return names


def probe(name, cats):
    try:
        p = get("https://t.me/s/" + name)
    except Exception:
        return None
    if len(p) < 1500:
        return None
    zh = len(ZH_RE.findall(p)) / max(1, len(p))
    hits = {}
    for c in cats:
        cnt = sum(1 for w in c["keywords"] if w and w in p)
        if cnt:
            hits[c["key"]] = cnt
    lv = len(re.findall('class="tgme_widget_message_date"', p))
    # 提链来的候选放宽容忍：中文过 3% 且有类别信号或有近期帖即可
    if not hits or lv < 2:
        return None
    if zh < 0.03 and lv < 6:
        return None
    return {"name": name, "url": "https://t.me/s/" + name, "posts_in_page": lv, "cat_hits": hits,
            "zh_ratio": round(zh, 3), "score": sum(hits.values()) + lv}


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    cats = cfg["categories"]
    known = set(cfg.get("biz_names") or [])
    names = harvest()
    cand = [n for n in names if n not in known][:MAX_PROBE]
    print("[link] 待探 %d" % len(cand), flush=True)
    hits, t0 = [], time.time()
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(probe, n, cats): n for n in cand}
        for i, f in enumerate(as_completed(futs), 1):
            if time.time() - t0 > 720:
                break
            r = f.result()
            if r:
                hits.append(r)
            if i % 60 == 0:
                print("[link] 已探 %d 命中 %d" % (i, len(hits)), flush=True)
    try:
        exist = json.load(open(OUT, encoding="utf-8"))
        if not isinstance(exist, list):
            exist = []
    except Exception:
        exist = []
    dn = {x.get("name") for x in exist if isinstance(x, dict)}
    now = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    srcmap = names
    added = 0
    for r in sorted(hits, key=lambda x: x["score"], reverse=True):
        if r["name"] in dn:
            continue
        r.update({"status": "pending_review", "discovered_at": now, "source": "link",
                  "from_file": srcmap.get(r["name"], "")})
        exist.append(r)
        dn.add(r["name"])
        added += 1
    json.dump(exist, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    cs = {}
    for r in hits:
        for k in r["cat_hits"]:
            cs[k] = cs.get(k, 0) + 1
    print("[link] 命中 %d 新增候选 %d 池累计 %d" % (len(hits), added, len(exist)), flush=True)
    print("[link] 类别覆盖 %s" % json.dumps(cs, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
