#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""互推导流发现器：从已采集的 Telegram 公开消息里提取 t.me 链接与 @提及，反推未被监测的频道。
合规：只处理已入库的公开预览文本，不访问私群、不登录；结果仅写入候选池，高置信者进 watch_channels。"""
import os, re, json, datetime, collections

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")
DISC = os.path.join(DATA, "tg_discovered.json")
CFG = os.path.join(ROOT, "targets", "telegram.json")

RESERVED = {"telegram", "s", "share", "joinchat", "addstickers", "addtheme", "addemoji", "login",
            "proxy", "socks", "settings", "premium", "username", "iv", "contact", "setlanguage",
            "durov", "telegramtips", "tg", "channel", "c", "addlist", "boost", "invoice"}
PAT_LINK = re.compile(r"t(?:elegram)?\.(?:me|dog)/(?:s/)?([A-Za-z][A-Za-z0-9_]{4,31})")
PAT_AT = re.compile(r"(?<![A-Za-z0-9_@])@([A-Za-z][A-Za-z0-9_]{4,31})")
CHINA = ("中国", "中共", "中方", "北京", "台湾", "香港", "新疆", "西藏", "南海", "台海",
         "华人", "华侨", "china", "chinese", "ccp", "prc", "beijing", "taiwan", "hongkong")


def load(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def save(p, obj):
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    feed = load(FEED, [])
    cfg = load(CFG, {})
    disc = load(DISC, [])

    known = set()
    for key in ("business_channels", "watch_channels", "archived_channels"):
        for c in cfg.get(key) or []:
            n = c.get("name") if isinstance(c, dict) else c
            if n:
                known.add(str(n).lower())

    cnt = collections.Counter()
    ctx = collections.defaultdict(list)
    for x in feed:
        if x.get("route") != "telegram":
            continue
        text = (x.get("summary") or "") + " " + (x.get("content") or "")
        if not text.strip():
            continue
        src = (x.get("source") or "")
        for m in PAT_LINK.finditer(text):
            u = m.group(1)
            if u.lower() in RESERVED or u.lower() in known:
                continue
            cnt[u] += 1
            if len(ctx[u]) < 3:
                ctx[u].append(re.sub(r"\s+", " ", text)[:120])
        for m in PAT_AT.finditer(text):
            u = m.group(1)
            if u.lower() in RESERVED or u.lower() in known:
                continue
            cnt[u] += 1
            if len(ctx[u]) < 3:
                ctx[u].append(re.sub(r"\s+", " ", text)[:120])

    # 合并进候选池
    by_name = {d.get("name"): d for d in disc if isinstance(d, dict)}
    today = datetime.date.today().isoformat()
    added = 0
    for u, n in cnt.most_common(400):
        blob = " ".join(ctx[u]).lower()
        china = sum(1 for k in CHINA if k in blob)
        score = min(50.0, 8.0 * n + 4.0 * china)
        if u in by_name:
            old = by_name[u]
            if float(old.get("score") or 0) < score and old.get("status") == "pending_review":
                old["score"] = score
                old["derive_hits"] = n
            continue
        item = {"name": u, "url": "https://t.me/" + u, "preview": "https://t.me/s/" + u,
                "title": "", "desc": (ctx[u][0] if ctx[u] else "")[:160],
                "china_hits": china, "cat_hits": {"misc": n},
                "score": score, "status": "pending_review", "src": "derive",
                "derive_hits": n, "discovered_at": today}
        disc.append(item)
        by_name[u] = item
        added += 1

    save(DISC, disc)

    # 高置信直接进二级观察池（不进一级业务池，避免污染）
    hi = [d for d in disc if d.get("src") == "derive" and d.get("status") == "pending_review"
          and float(d.get("score") or 0) >= 16 and int(d.get("derive_hits") or 0) >= 2]
    watch = cfg.get("watch_channels") or []
    wn = {c.get("name") if isinstance(c, dict) else c for c in watch}
    cap = int(cfg.get("watch_cap_total", 120) or 120)
    promo = []
    for d in hi:
        if len(watch) >= cap:
            break
        if d["name"] in wn:
            continue
        watch.append({"name": d["name"], "alias": d.get("desc", "")[:30], "cat": "derive",
                      "score": d.get("score"), "src": "derive_20261224"})
        d["status"] = "watch"
        promo.append(d["name"])
    cfg["watch_channels"] = watch
    if "watch_cap_total" not in cfg:
        cfg["watch_cap_total"] = cap
    save(CFG, cfg)

    print("[derive] 扫描消息 %d 条，提取候选 %d 个，新增 %d，转二级观察 %d" % (len(feed), len(cnt), added, len(promo)))
    for d in disc[-min(8, len(disc)):]:
        if d.get("src") == "derive":
            print("   ", d["name"], d.get("score"), "hits", d.get("derive_hits"))


if __name__ == "__main__":
    main()
