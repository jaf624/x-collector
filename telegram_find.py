#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Telegram 公开频道关键词搜索发现器（境外节点，免登录、只读公开预览页）。

不走第三方搜索引擎，直接用 t.me 公开搜索页 t.me/s/?q=<词> 取频道列表，命中率更高；
再逐个抓 t.me/s/<name> 首屏做探活+中文率+风险词命中+近7天发帖量，产出候选池
data/tg_discovered.json（status=pending_review）。

合规：不登录、不加入、不用 MTProto/Bot API、不碰非公开群组、不保存消息正文、不下载媒体；
只留频道级元数据（用户名/标题/描述/命中计数），纳入正式监测须人工审核后写 business_channels。
"""
import os, re, json, time, datetime, urllib.request, urllib.parse
import telegram_collect as tc

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
OUT = os.path.join(DATA, "tg_discovered.json")
IDF = os.path.join(DATA, "discovered_ids.json")
CFG = os.path.join(ROOT, "targets", "telegram.json")
CTX = tc.CTX
UA = tc.UA
BLOCK = getattr(tc, "BLOCK", set())

USER_RE = re.compile(r'(?:https?://)?t\.me/(?:s/)?([A-Za-z][A-Za-z0-9_]{3,31})')
ZH_RE = re.compile(r'[\u4e00-\u9fff]')
DEFAULT_TERMS = ["内部文件 流出", "会议纪要 泄露", "名单 曝光", "海外华人 群组",
                 "异见 组织", "维权 群", "翻墙 教程", "人事 变动", "舆情 动员"]


def get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "ignore")


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    terms = cfg.get("search_terms") or DEFAULT_TERMS
    try:
        seen_ids = set(json.load(open(IDF, encoding="utf-8")))
    except Exception:
        seen_ids = set()
    try:
        exist = json.load(open(OUT, encoding="utf-8"))
        if not isinstance(exist, list):
            exist = []
    except Exception:
        exist = []

    found = {}
    deadline = time.time() + 900
    for i, t in enumerate(terms, 1):
        if time.time() > deadline:
            print("[find] 到达时间预算，提前收尾", flush=True)
            break
        try:
            h = get("https://t.me/s/?q=" + urllib.parse.quote(t))
        except Exception as e:
            print("[find] term%d 搜索失败 %s" % (i, str(e)[:40]), flush=True)
            continue
        names = set()
        for m in USER_RE.finditer(h):
            n = m.group(1).lower()
            if n in BLOCK or n in seen_ids or n in found:
                continue
            names.add(n)
        print("[find] term%d 命中频道 %d" % (i, len(names)), flush=True)
        for n in list(names)[:12]:
            try:
                p = get("https://t.me/s/" + n)
            except Exception:
                continue
            if len(p) < 2000:
                continue
            zh = len(ZH_RE.findall(p)) / max(1, len(p))
            if zh < 0.03:
                continue
            hits = {}
            for c in cfg["categories"]:
                cnt = sum(1 for w in c["keywords"] if w and w in p)
                if cnt:
                    hits[c["key"]] = cnt
            lv = len(re.findall('class="tgme_widget_message_date"', p))
            if lv < 3 or not hits:
                continue
            found[n] = {"name": n, "url": "https://t.me/s/" + n, "posts_in_page": lv,
                        "cat_hits": hits, "zh_ratio": round(zh, 3),
                        "score": sum(hits.values()) + lv}
            time.sleep(0.4)

    old_by = {x.get("name"): x for x in exist if isinstance(x, dict)}
    new_rows = sorted(found.values(), key=lambda x: x["score"], reverse=True)[:120]
    now = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    added = 0
    for r in new_rows:
        if r["name"] in old_by:
            continue
        r.update({"status": "pending_review", "discovered_at": now, "source": "tme_search"})
        exist.append(r)
        added += 1
    json.dump(exist, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(sorted(seen_ids | {r["name"] for r in new_rows}), open(IDF, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    cat_sum = {}
    for r in new_rows:
        for k in r["cat_hits"]:
            cat_sum[k] = cat_sum.get(k, 0) + 1
    print("[find] 试搜 %d 词，新增候选 %d，候选池累计 %d" % (len(terms), added, len(exist)), flush=True)
    print("[find] 新增类别覆盖 %s" % json.dumps(cat_sum, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
