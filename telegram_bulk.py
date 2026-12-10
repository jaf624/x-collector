#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Telegram 已发现 id 存量批量探活（境外节点，免登录、只读公开预览页）。

discovered_ids.json 里攒了上万个 t.me 用户名，绝大多数从未探过。本脚本按游标分片，
每轮探 N 个公开预览页，命中"中文+风险词+近期活跃"的写入候选池 pending_review，
由 telegram_promote 每日转正进 business_channels。

合规：只用 t.me/s/<name> 公开预览页，不登录、不加入、不用 API、不存正文、不下载媒体。
"""
import os, re, json, time, datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import telegram_collect as tc

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
IDF = os.path.join(DATA, "discovered_ids.json")
OUT = os.path.join(DATA, "tg_discovered.json")
CUR = os.path.join(DATA, "tg_bulk_cursor.json")
CFG = os.path.join(ROOT, "targets", "telegram.json")
CTX = tc.CTX
UA = tc.UA
ZH_RE = re.compile(r'[\u4e00-\u9fff]')
N = int(os.environ.get("TG_BULK_N", "300"))


def get(url, timeout=10):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "ignore")


def probe(name, cats):
    try:
        p = get("https://t.me/s/" + name)
    except Exception:
        return None
    if len(p) < 2000:
        return None
    # 2026-12-10 校准修正：整页中文占比含大量 HTML/CSS 噪声，已知有效频道中位数仅 3.2%，
    # 旧阈值 0.05 会误杀八成以上真中文频道。改为以「正文层中文占比」为主判据。
    zh = len(ZH_RE.findall(p)) / max(1, len(p))
    _t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", p)
    _t = re.sub(r"<[^>]+>", " ", _t)
    _t = re.sub(r"\s+", " ", _t)
    zh_text = len(ZH_RE.findall(_t)) / max(1, len(_t))
    if not (zh_text >= 0.20 or (zh_text >= 0.08 and len(_t) > 2000) or zh >= 0.03):
        return None
    hits = {}
    for c in cats:
        cnt = sum(1 for w in c["keywords"] if w and w in p)
        if cnt:
            hits[c["key"]] = cnt
    lv = len(re.findall('class="tgme_widget_message_date"', p))
    if lv < 2 or not hits:
        return None
    return {"name": name, "url": "https://t.me/s/" + name, "posts_in_page": lv,
            "cat_hits": hits, "zh_ratio": round(zh, 3), "zh_text": round(zh_text, 3),
            "score": sum(hits.values()) + lv}


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    cats = cfg["categories"]
    ids = json.load(open(IDF, encoding="utf-8"))
    try:
        cur = json.load(open(CUR, encoding="utf-8"))
    except Exception:
        cur = {"pos": 0, "rounds": 0, "hit": 0}
    pos = cur.get("pos", 0) % max(1, len(ids))
    batch = ids[pos:pos + N]
    if len(batch) < N:
        batch = batch + ids[:N - len(batch)]
    print("[bulk] 游标 %d/%d 本轮探 %d" % (pos, len(ids), len(batch)), flush=True)

    hits = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(probe, n, cats): n for n in batch}
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            if r:
                hits.append(r)
            if i % 100 == 0:
                print("[bulk] 已探 %d 命中 %d" % (i, len(hits)), flush=True)

    try:
        exist = json.load(open(OUT, encoding="utf-8"))
        if not isinstance(exist, list):
            exist = []
    except Exception:
        exist = []
    by = {x.get("name"): x for x in exist if isinstance(x, dict)}
    now = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    added = 0
    for r in sorted(hits, key=lambda x: x["score"], reverse=True):
        if r["name"] in by:
            continue
        r.update({"status": "pending_review", "discovered_at": now, "source": "bulk_probe"})
        exist.append(r)
        added += 1
    json.dump(exist, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"pos": (pos + len(batch)) % len(ids), "rounds": cur.get("rounds", 0) + 1,
               "hit": cur.get("hit", 0) + added}, open(CUR, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    cs = {}
    for r in hits:
        for k in r["cat_hits"]:
            cs[k] = cs.get(k, 0) + 1
    print("[bulk] 本轮命中 %d 新增候选 %d 候选池累计 %d" % (len(hits), added, len(exist)), flush=True)
    print("[bulk] 类别覆盖 %s" % json.dumps(cs, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
