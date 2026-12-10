#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Telegram 公开频道"审核转正/归档"脚本（可本地运行，也可由 Actions 每周运行）。

使用者已书面授权按客观阈值代为审核，所有决定写入配置与日志、全程留痕。
两级监测（合规红线不变：只抓 t.me/s 公开网页，不登录、不加入、不下载媒体）：
  - 一级 business_channels：原有锁定频道 + score>=45 或 recent3>=5（高分或活跃）；
  - 二级 watch_channels：score>=30 且最近45天内有更新（其余合格、低频观察）；
  - 归档 archived_channels：最近更新早于本年度1月1日（长期停更），
    或近7天/近3天零更新且 score<30（信号弱、留档备查）；
  - 其余维持 pending_review，不做处理。
"""
import os, re, json, datetime, urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
CFG = os.path.join(ROOT, "targets", "telegram.json")
DISC = os.path.join(DATA, "tg_discovered.json")
LOG = os.path.join(DATA, "tg_promotions.json")

TIER1_SCORE = 35
TIER1_RECENT3 = 3
TIER2_SCORE = 26
FRESH_DAYS = 45
DEAD_CUTOFF = "2026-01-01"
LIVE_R7 = 3   # 活跃兜底：近7天>=5帖
LIVE_CATS = {"leak", "group", "politics", "mobilization", "espionage", "overseas", "activity"}
WATCH_CAP = 20  # 二级观察总量上限，避免拖慢每轮采集


BLOCK_FILE = os.path.join(DATA, "tg_block.json")


def _load_block():
    try:
        d = json.load(open(BLOCK_FILE, encoding="utf-8"))
        return set(d) if isinstance(d, list) else set()
    except Exception:
        return set()


def is_junk(x, junk_markers):
    """影视/网盘/资源号一票否决：靠活跃度混进业务名册会把采集带偏。"""
    blob = " ".join(str(x.get(k) or "") for k in ("name", "alias", "title", "desc")).lower()
    return sum(1 for w in junk_markers if w and w.lower() in blob) >= 2


PROBE_TRY, PROBE_TODAY = 3, datetime.date.today()


def _probe(name, cats):
    """抓 t.me/s 公开页刷新候选的活跃度（失败返回 None，绝不覆盖旧值）。"""
    url = "https://t.me/s/" + name
    for _ in range(PROBE_TRY):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
                                                       "Accept-Language": "zh-CN,zh;q=0.9"})
            body = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "ignore")
            break
        except Exception:
            body = ""
    if len(body) < 1500:
        return None
    dates = re.findall(r'datetime="(20\d\d-\d\d-\d\d)T', body)
    posts = len(re.findall(r'data-post="', body))
    if not posts:
        return None
    latest = max(dates) if dates else ""
    c7 = (PROBE_TODAY - datetime.timedelta(days=7)).isoformat()
    c3 = (PROBE_TODAY - datetime.timedelta(days=3)).isoformat()
    hits = {}
    for c in cats:
        n = sum(1 for w in c.get("keywords", []) if w and w in body)
        if n:
            hits[c["key"]] = n
    title = ""
    tm = re.search(r'<div class="tgme_page_title"[^>]*><span[^>]*>(.*?)</span>', body, re.S)
    if tm:
        title = re.sub(r"<[^>]+>", "", tm.group(1)).strip()[:60]
    return {"latest": latest, "recent7": sum(1 for d in dates if d >= c7),
            "recent3": sum(1 for d in dates if d >= c3), "posts_in_page": posts,
            "cat_hits": hits, "title": title}


def refresh_pool(pool, cats):
    ok = 0
    for x in pool:
        r = _probe(x.get("name", ""), cats)
        if not r:
            continue
        x.update({k: v for k, v in r.items() if v})
        x["probed_at"] = PROBE_TODAY.isoformat()
        ok += 1
    print(f"[promote] 探活刷新 {ok}/{len(pool)}", flush=True)


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    pool = json.load(open(DISC, encoding="utf-8")) if os.path.exists(DISC) else []
    refresh_pool(pool, cfg.get("categories", []))

    # 采集窗口/页数/单频上限一律以 targets/telegram.json 为准，本脚本不回写覆盖
    _junk_all = [w.lower() for w in cfg.get("junk_markers", [])]
    _blk0 = _load_block()
    locked = [dict(c) for c in cfg.get("business_channels", [])]
    _clean = [c for c in locked if not is_junk(c, _junk_all) and c.get("name") not in _blk0]
    _dropped = [c["name"] for c in locked if c not in _clean]
    if _dropped:
        _blk0.update(_dropped)
        print("[promote] 剔除名册内影视/网盘类 %d" % len(_dropped), flush=True)
    locked = _clean
    locked_names = {c["name"] for c in locked}
    cfg["business_channels"] = locked
    cfg["watch_channels"] = []
    arc = cfg.setdefault("archived_channels", [])
    arc_names = {c["name"] for c in arc}

    today = datetime.date.today()
    fresh_cut = (today - datetime.timedelta(days=FRESH_DAYS)).isoformat()
    now = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

    blocked = _load_block()
    junk_markers = [w.lower() for w in cfg.get("junk_markers", [])]
    t1, t2, archived = [], [], []
    for x in pool:
        name, score = x.get("name", ""), x.get("score", 0)
        if name in blocked:
            continue
        if is_junk(x, junk_markers):
            blocked.add(name)
            archived.append(name)
            continue
        latest = x.get("latest", "")
        r7, r3 = x.get("recent7", 0), x.get("recent3", 0)
        alias = x.get("title", "") or name
        if name in locked_names:
            continue

        if latest and latest < DEAD_CUTOFF:
            reason, action = "频道长期停更，留档备查", "archive"
        elif r7 == 0 and r3 == 0 and score < TIER2_SCORE:
            reason, action = "近期无更新、信号弱，留档备查", "archive"
        elif latest and latest >= fresh_cut and (score >= TIER1_SCORE or r3 >= TIER1_RECENT3):
            reason, action = "高分或活跃，转正一级监测", "tier1"
        elif latest and latest >= fresh_cut and score >= TIER2_SCORE:
            reason, action = "分数达标，列入二级观察", "tier2"
        elif latest and latest >= fresh_cut and r7 >= LIVE_R7 and (set(x.get("cat_hits") or {}) & LIVE_CATS):
            reason, action = "近7天活跃且命中重点品类，列入二级观察", "tier2"
        else:
            continue

        if action == "archive":
            if name not in arc_names:
                arc.append({"name": name, "alias": alias,
                            "reason": reason, "archived_at": today.isoformat()})
                arc_names.add(name)
            archived.append(name)
        elif action == "tier1":
            cfg["business_channels"].append({"name": name, "alias": alias})
            locked_names.add(name); t1.append(name)
        else:
            cfg["watch_channels"].append({"name": name, "alias": alias})
            t2.append(name)

    if len(cfg["watch_channels"]) > WATCH_CAP:
        _by_n = {x.get("name"): x for x in pool}
        cfg["watch_channels"] = sorted(
            cfg["watch_channels"], key=lambda c: -(_by_n.get(c["name"], {}).get("recent7") or 0)
        )[:WATCH_CAP]
        _keep = {c["name"] for c in cfg["watch_channels"]}
        t2 = [n for n in t2 if n in _keep]
    json.dump(cfg, open(CFG, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump(pool, open(DISC, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if blocked:
        json.dump(sorted(blocked), open(BLOCK_FILE, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

    log = []
    if os.path.exists(LOG):
        log = json.load(open(LOG, encoding="utf-8"))
    log.append({"ran_at": now, "tier1": t1, "tier2": t2, "archived": archived,
                "business_total": len(cfg["business_channels"]),
                "watch_total": len(cfg["watch_channels"]),
                "archived_total": len(arc)})
    json.dump(log, open(LOG, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    print("[promote] 一级+ %d：%s" % (len(t1), t1))
    print("[promote] 二级+ %d：%s" % (len(t2), t2))
    print("[promote] 归档 %d：%s" % (len(archived), archived))
    print("[promote] business=%d watch=%d archived=%d"
          % (len(cfg["business_channels"]), len(cfg["watch_channels"]), len(arc)))
    print("TG_PROMOTE_DONE")


if __name__ == "__main__":
    main()
