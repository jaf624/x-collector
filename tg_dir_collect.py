#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公开 Telegram 目录/搜索站扩量器（境外节点，免登录，只读公开页）。

探活实测可用源：combot.org（全球 top groups 目录，单页 100+ 频道）、lyzem.com（Telegram 站内搜索）。
tgstat / telemetr / telegramchannels.me 均 403，不用。

流程：目录页/搜索页取 t.me 用户名 → 逐个抓 t.me/s/<name> 公开预览页探活
（中文率≥5% + 命中 leak/group/politics/mobilization 等类别 + 近页发帖≥3）
→ 写 data/tg_discovered.json（status=pending_review，source=dir）。

合规：不登录、不加入、不用 MTProto/Bot API、不存消息正文、不下载媒体；纳入监测须人工审核转正。
"""
import os, re, json, time, datetime, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
import telegram_collect as tc

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "tg_discovered.json")
CFG = os.path.join(ROOT, "targets", "telegram.json")
CTX = tc.CTX
UA = tc.UA
ZH_RE = re.compile(r'[\u4e00-\u9fff]')
USER_RE = re.compile(r't\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})')
BLK = {"telegram", "s", "share", "joinchat", "addstickers", "login", "proxy", "socks", "settings",
       "premium", "username", "durov", "auth", "stickers", "invoice", "wallet", "buy", "stars",
       "android", "ios", "desktop", "web", "blog", "press", "tos", "privacy", "apps", "dl"}
LYZEM_TERMS = ["内部文件", "会议纪要", "爆料", "名单", "海外华人", "异见", "维权", "接龙",
               "日程表", "报名", "招募", "募捐", "筹款", "声援", "联署", "旁听", "开庭",
               "群公告", "拉群", "二维码", "内部邮件", "压缩包", "举报", "吹哨", "投稿",
               "集会", "游行", "请愿", "签名", "讲座", "分享会", "交通", "包车"]


def get(u, timeout=15):
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "ignore")


def harvest(max_pages=14):
    names = set()
    for p in range(1, max_pages + 1):
        try:
            h = get("https://combot.org/top/telegram/groups?page=%d" % p)
            names.update(n.lower() for n in USER_RE.findall(h) if n.lower() not in BLK)
        except Exception:
            break
    print("[dir] combot 目录累计 %d" % len(names), flush=True)
    for t in LYZEM_TERMS:
        try:
            h = get("https://lyzem.com/search?q=" + urllib.parse.quote(t))
            names.update(n.lower() for n in USER_RE.findall(h) if n.lower() not in BLK)
        except Exception:
            continue
    print("[dir] 加 lyzem 搜索后累计 %d" % len(names), flush=True)
    return names


def probe(name, cats):
    try:
        p = get("https://t.me/s/" + name, 12)
    except Exception:
        return None
    if len(p) < 2000:
        return None
    # 2026-12-10：整页中文占比阈值 0.05 误杀真中文频道（已知有效频道中位数 3.2%），改正文层判据
    zh = len(ZH_RE.findall(p)) / max(1, len(p))
    _t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", p)
    _t = re.sub(r"<[^>]+>", " ", _t); _t = re.sub(r"\s+", " ", _t)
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
    return {"name": name, "url": "https://t.me/s/" + name, "posts_in_page": lv, "cat_hits": hits,
            "zh_ratio": round(zh, 3), "score": sum(hits.values()) + lv}


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    cats = cfg["categories"]
    cand = harvest()
    cand = [c for c in cand if c not in (cfg.get("biz_names") or set())][:600]
    print("[dir] 待探 %d" % len(cand), flush=True)
    hits, t0 = [], time.time()
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(probe, n, cats): n for n in cand}
        for i, f in enumerate(as_completed(futs), 1):
            if time.time() - t0 > 780:
                break
            r = f.result()
            if r:
                hits.append(r)
            if i % 100 == 0:
                print("[dir] 已探 %d 命中 %d" % (i, len(hits)), flush=True)
    try:
        exist = json.load(open(OUT, encoding="utf-8"))
        if not isinstance(exist, list):
            exist = []
    except Exception:
        exist = []
    dn = {x.get("name") for x in exist if isinstance(x, dict)}
    now = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    added = 0
    for r in sorted(hits, key=lambda x: x["score"], reverse=True)[:150]:
        if r["name"] in dn:
            continue
        r.update({"status": "pending_review", "discovered_at": now, "source": "dir"})
        exist.append(r)
        dn.add(r["name"])
        added += 1
    json.dump(exist, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    cs = {}
    for r in hits:
        for k in r["cat_hits"]:
            cs[k] = cs.get(k, 0) + 1
    print("[dir] 命中 %d 新增候选 %d 池累计 %d" % (len(hits), added, len(exist)), flush=True)
    print("[dir] 类别覆盖 %s" % json.dumps(cs, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
