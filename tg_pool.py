#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Telegram 候选池重建：从真实 t.me 链接与公开目录/搜索站取用户名，按正文层中文占比探活。

背景（2026-12-10 取证）：原 data/discovered_ids.json 10469 条里 10447 条是定长 19 位小写字母数字串，
不是合法用户名，t.me/s/<id> 一律返回同一张 19863 字节的无效页 —— 这才是批量探活连续三轮零命中的真因，
不是门槛问题。本脚本重建池子：①从自有 feed 里的真实 t.me 链接提取；②combot/tlgrm 目录；
③lyzem 站内搜索；全部用统一探活判据（正文层中文占比），只输出聚合计数。

合规：只读 t.me/s 公开预览页，不登录、不加入、不调 API、不存正文、不下载媒体。
"""
import os, re, json, glob, collections, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import telegram_collect as tc

ROOT = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(ROOT, "data")
CFG = os.path.join(ROOT, "targets", "telegram.json")
OUT = os.path.join(DATA, "tg_discovered.json"); POOL = os.path.join(DATA, "discovered_ids.json")
STAT = os.path.join(DATA, "tg_pool_stats.json")
ZH = re.compile(r'[\u4e00-\u9fff]')
USER_RE = re.compile(r't\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})')
AT_RE = re.compile(r'(?<![\w/])@([A-Za-z][A-Za-z0-9_]{4,31})')
BLK = {"telegram", "share", "joinchat", "addstickers", "login", "proxy", "socks", "settings",
       "premium", "username", "durov", "auth", "stickers", "invoice", "wallet", "buy", "stars",
       "android", "ios", "desktop", "web", "blog", "press", "tos", "privacy", "apps", "dl",
       "support", "contact", "faq", "api", "bots", "channels", "groups", "s", "c", "iv"}
TERMS = ["内部文件", "会议纪要", "名单", "海外华人", "维权", "接龙", "日程表", "报名", "招募",
         "募捐", "筹款", "声援", "联署", "旁听", "开庭", "群公告", "内部邮件", "压缩包",
         "举报", "吹哨", "投稿", "集会", "游行", "请愿", "签名", "讲座", "分享会", "包车"]


def get(u, timeout=15):
    req = urllib.request.Request(u, headers={"User-Agent": tc.UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=tc.CTX).read().decode("utf-8", "ignore")


def harvest():
    """返回 {name: 来源标记}"""
    out = {}
    for f in glob.glob(os.path.join(DATA, "*.json")):
        if "discovered" in os.path.basename(f) or "stats" in os.path.basename(f):
            continue
        try:
            txt = open(f, encoding="utf-8").read()
        except Exception:
            continue
        for n in USER_RE.findall(txt) + AT_RE.findall(txt):
            l = n.lower()
            if l not in BLK and not re.fullmatch(r"[a-z0-9]{17,20}", l):
                out.setdefault(l, "own_feed")
    print("[pool] 自有 feed 提取 %d" % len(out), flush=True)
    for p in range(1, 21):
        try:
            h = get("https://combot.org/top/telegram/groups?page=%d" % p)
        except Exception:
            break
        for n in USER_RE.findall(h):
            l = n.lower()
            if l not in BLK:
                out.setdefault(l, "combot")
    print("[pool] 加 combot 目录 %d" % len(out), flush=True)
    for p in range(1, 9):
        try:
            h = get("https://tlgrm.eu/channels?page=%d" % p)
        except Exception:
            break
        for n in USER_RE.findall(h):
            l = n.lower()
            if l not in BLK:
                out.setdefault(l, "tlgrm")
    print("[pool] 加 tlgrm 目录 %d" % len(out), flush=True)
    for t in TERMS:
        try:
            h = get("https://lyzem.com/search?q=" + urllib.parse.quote(t))
        except Exception:
            continue
        for n in USER_RE.findall(h):
            l = n.lower()
            if l not in BLK:
                out.setdefault(l, "lyzem")
    print("[pool] 加 lyzem 检索 %d" % len(out), flush=True)
    return out


def probe(name, cats):
    try:
        p = get("https://t.me/s/" + name, 12)
    except Exception:
        return None
    if len(p) < 2000:
        return None
    t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", p)
    t = re.sub(r"<[^>]+>", " ", t); t = re.sub(r"\s+", " ", t)
    zt = len(ZH.findall(t)) / max(1, len(t))
    zh = len(ZH.findall(p)) / max(1, len(p))
    if not (zt >= 0.20 or (zt >= 0.08 and len(t) > 2000) or zh >= 0.03):
        return None
    hits = {}
    for c in cats:
        n = sum(1 for w in c.get("keywords", []) if w and w in p)
        if n:
            hits[c["key"]] = n
    lv = len(re.findall('class="tgme_widget_message_date"', p))
    if lv < 2 or not hits:
        return None
    return {"name": name, "url": "https://t.me/s/" + name, "posts_in_page": lv, "cat_hits": hits,
            "zh_ratio": round(zh, 4), "zh_text": round(zt, 4), "score": sum(hits.values()) + lv}


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    cats = cfg["categories"]
    known = {x["name"].lower() for x in cfg.get("business_channels", [])}
    src = harvest()
    cand = [n for n in src if n not in known]
    print("[pool] 去名册后待探 %d" % len(cand), flush=True)

    res = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for i, r in enumerate(ex.map(lambda n: probe(n, cats), cand), 1):
            if r:
                r["source"] = src.get(r["name"], "")
                res.append(r)
            if i % 200 == 0:
                print("[pool] 已探 %d 命中 %d" % (i, len(res)), flush=True)
    print("[pool] 探活命中 %d/%d" % (len(res), len(cand)), flush=True)

    try:
        exist = json.load(open(OUT, encoding="utf-8"))
        if not isinstance(exist, list):
            exist = []
    except Exception:
        exist = []
    by = {x.get("name"): x for x in exist if isinstance(x, dict)}
    added = 0
    import datetime
    now = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    for r in sorted(res, key=lambda x: x["score"], reverse=True):
        if r["name"] in by:
            by[r["name"]].update({k: v for k, v in r.items() if k != "name"})
            continue
        r.update({"status": "pending_review", "discovered_at": now, "source": "pool_" + (r.get("source") or "")})
        exist.append(r); added += 1
    json.dump(exist, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # 重建干净池：本次真实提取到的用户名（去掉定长垃圾串）全部保留，供 bulk 继续扫
    clean = sorted({n for n in src if not re.fullmatch(r"[a-z0-9]{17,20}", n)})
    old = []
    try:
        old = json.load(open(POOL, encoding="utf-8"))
    except Exception:
        pass
    if old:
        bak = os.path.join(DATA, "discovered_ids_junk_20261210.json")
        if not os.path.exists(bak):
            json.dump(old, open(bak, "w", encoding="utf-8"))
    json.dump(clean, open(POOL, "w", encoding="utf-8"))
    cs = collections.Counter()
    for r in res:
        for k in r["cat_hits"]:
            cs[k] += 1
    json.dump({"pool": len(clean), "probed": len(cand), "hit": len(res), "added": added,
               "cat_cov": dict(cs)}, open(STAT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[pool] 池子重建为 %d 条（旧垃圾池已备份）新增候选 %d，待复核总数 %d"
          % (len(clean), added, sum(1 for x in exist if x.get("status") == "pending_review")), flush=True)


if __name__ == "__main__":
    main()
