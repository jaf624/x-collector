#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_12h.py — 爬虫全量巡查（每 12 小时）

四步闭环：巡检 → 列提纲 → 自纠（只修硬错误）→ 回头看（对比上一轮是否复发）
产出：
  out/audit_report.json   本轮全量指标 + 问题清单 + 自纠动作
  out/audit_issues.json   错题集（id/首次/复发次数/状态）
  错题集.md               人读版错题集

用法：python3 crawl/audit_12h.py [--fix]
"""
import argparse, json, os, re, sys, time, datetime, random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.error

_here = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_here) if os.path.basename(_here) == "crawl" else _here
OUT = os.path.join(ROOT, "out")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# ── 阈值（经验值，随轮次迭代；改动要写进错题集说明原因） ──
TH = {
    "stale_hours": 18,        # 产出文件超过这么久没更新 = 断流
    "min_items": 200,         # 单轮产出下限
    "dup_ratio_max": 0.15,    # 标题重复率上限
    "img_ratio_min": 0.90,    # 配图率下限
    "topic_avg_min": 0.45,    # 主题相关度均值下限
    "nodate_ratio_max": 0.02, # 无日期占比上限
    "dead_feed_max": 6,       # 抽样中死源上限
    "pool_fill_min": 0.80,    # URL 池/配额 下限（低于说明池子不够）
    "short_ratio_max": 0.40,  # 正文过短丢弃占比上限
}

def jload(p, d=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d

def age_hours(iso):
    try:
        t = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if not t.tzinfo:
            t = t.replace(tzinfo=datetime.timezone.utc)
        return (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 3600
    except Exception:
        return 999.0

# ───────────────── 巡检 ─────────────────
def check_sitemap():
    d = jload(os.path.join(OUT, "sitemap_0.json"), {})
    sites = jload(os.path.join(ROOT, "crawl/sitemap_sites.json"), [])
    rows, st = d.get("rows") or [], d.get("stats") or {}
    gen = d.get("generated_at") or ""
    issues, info = [], {}
    info["gen"] = gen
    info["age_h"] = round(age_hours(gen), 1)
    info["items"] = len(rows)
    info["sites_cfg"] = len(sites)
    for k in ("urls", "body_ok", "drop_short", "img_ok", "dup_title", "stale"):
        info[k] = st.get(k)
    info["topic_avg"] = st.get("topic_avg")

    if info["age_h"] > TH["stale_hours"]:
        issues.append(("P0", "SITEMAP_STALE", f"sitemap 产出 {info['age_h']}h 未更新（阈值 {TH['stale_hours']}h）"))
    if len(rows) < TH["min_items"]:
        issues.append(("P0", "SITEMAP_LOW", f"单轮产出 {len(rows)} 条，低于下限 {TH['min_items']}"))

    dup = (st.get("dup_title") or 0) / max(1, len(rows) + (st.get("dup_title") or 0))
    info["dup_ratio"] = round(dup, 4)
    if dup > TH["dup_ratio_max"]:
        issues.append(("P0", "DUP_EXPLODE", f"标题重复率 {dup:.1%} 超上限 {TH['dup_ratio_max']:.0%}"))

    if rows:
        img = sum(1 for r in rows if r.get("image_url"))
        info["img_ratio"] = round(img / len(rows), 4)
        if info["img_ratio"] < TH["img_ratio_min"]:
            issues.append(("P1", "IMG_LOW", f"配图率 {info['img_ratio']:.1%} 低于 {TH['img_ratio_min']:.0%}"))
        ta = st.get("topic_avg") or 0
        if ta < TH["topic_avg_min"]:
            issues.append(("P1", "TOPIC_LOW", f"主题均值 {ta} 低于 {TH['topic_avg_min']}"))
        if (st.get("topic_low") or 0) > 0:
            issues.append(("P1", "TOPIC_ZERO", f"有 {st.get('topic_low')} 条主题分为 0"))

    quota = sum(int(s.get("per_site") or 0) for s in sites)
    urls = st.get("urls") or 0
    info["quota"] = quota
    info["pool_fill"] = round(urls / max(1, quota), 3)
    if quota and urls / quota < TH["pool_fill_min"]:
        issues.append(("P2", "POOL_THIN", f"URL 池 {urls} 仅达配额 {quota} 的 {urls/quota:.0%}"))

    short_r = (st.get("drop_short") or 0) / max(1, (st.get("body_ok") or 0) + (st.get("drop_short") or 0))
    info["short_ratio"] = round(short_r, 4)
    if short_r > TH["short_ratio_max"]:
        issues.append(("P2", "SHORT_HIGH", f"正文过短丢弃 {short_r:.0%} 超 {TH['short_ratio_max']:.0%}"))

    got = Counter((r.get("source") or "") for r in rows)
    zero = [s.get("host") for s in sites if got.get(s.get("host"), 0) == 0]
    info["sites_zero"] = zero
    if len(zero) > len(sites) * 0.25:
        issues.append(("P2", "SITE_ZERO",
                       f"{len(zero)}/{len(sites)} 站本轮零产出（需区分窗口内无稿 / 解析坏）："
                       + ",".join(zero[:10])))
    return issues, info

def check_feed():
    """全量探活所有 active feed 源。
    区分"真死"（404/410/200 但无 item）与"疑似出口受限"（403/451/连接类），
    后者不触发 P1，避免国内网络或 Action 出口差异导致误杀。"""
    src = jload(os.path.join(ROOT, "crawl/sources.json"), [])
    feeds = [s for s in src if (s.get("status") == "active")
             and str(s.get("kind") or "") in ("rss", "atom")
             and (s.get("feed_url") or "").startswith("http")]
    issues, info = [], {}
    info["feeds_active"] = len(feeds)

    def probe(s):
        u = s["feed_url"]
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA,
                                                     "Accept": "application/rss+xml,application/xml,text/xml,*/*"})
            with urllib.request.urlopen(req, timeout=15) as r:
                t = r.read(30000).decode("utf-8", "ignore")
            n = len(re.findall(r"<(?:item|entry)[\s>]", t))
            if n == 0:
                return (s.get("host"), "empty", "200 但无条目")
            return (s.get("host"), "ok", n)
        except urllib.error.HTTPError as e:
            kind = "dead" if e.code in (404, 410) else "suspect"
            return (s.get("host"), kind, f"HTTP {e.code}")
        except Exception as e:
            return (s.get("host"), "suspect", type(e).__name__)

    with ThreadPoolExecutor(max_workers=16) as ex:
        res = list(ex.map(probe, feeds))

    dead = [(h, why) for h, k, why in res if k == "dead"]
    sus = [(h, why) for h, k, why in res if k == "suspect"]
    info.update(probe_n=len(res), ok=sum(1 for _, k, _ in res if k == "ok"),
                dead_n=len(dead), suspect_n=len(sus),
                dead=dead[:40], suspect=sus[:40])
    if dead:
        issues.append(("P1", "FEED_DEAD",
                       f"{len(dead)}/{len(res)} 个活跃 feed 真死（404/410/空）："
                       + ",".join(f"{h}({w})" for h, w in dead[:8])))
    if len(sus) > len(res) * 0.25:
        issues.append(("P2", "FEED_SUSPECT",
                       f"{len(sus)}/{len(res)} 个源疑似出口受限（403/451/连接类），需换出口复核"))
    return issues, info

def check_ingest():
    """入库侧近似指标（真实 db 侧由服务器 backfill_catlead.py 兜底）"""
    d = jload(os.path.join(OUT, "sitemap_0.json"), {})
    rows = d.get("rows") or []
    issues, info = [], {}
    nodate = sum(1 for r in rows if not (r.get("published") or "").strip())
    info["nodate"] = nodate
    if rows and nodate / len(rows) > TH["nodate_ratio_max"]:
        issues.append(("P1", "NODATE_HIGH", f"无日期 {nodate}/{len(rows)} 超 {TH['nodate_ratio_max']:.0%}"))
    return issues, info

# ───────────────── 自纠（只修硬错误） ─────────────────
def autofix(report, fix_dead):
    """安全动作：只登记候选，不改 sources.json / 站点配置。
    真正改动必须下一轮人工确认（避免误杀 + 避免改配置把产出打崩，历史上踩过 --hours 0 的坑）。"""
    acts = []
    for item in report["issues"]:
        if item["code"] == "FEED_DEAD" and fix_dead:
            acts.append({"action": "mark_dead_candidate",
                         "target": item.get("detail", ""),
                         "note": "写 out/dead_sources.json 候选；连续两轮复现才改 sources.json 的 status"})
    return acts

# ───────────────── 错题集 ─────────────────
def upsert_issues(report):
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, "audit_issues.json")
    db = jload(p, {"issues": []}) or {"issues": []}
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds") + "Z"
    idx = {(x["code"], x.get("scope", "")): x for x in db["issues"]}
    for it in report["issues"]:
        key = (it["code"], "")
        if key in idx:
            x = idx[key]
            if x.get("status") == "fixed":
                x["status"] = "recurred"      # 上轮说修好了又冒出来 = 复发
            x["recur"] = x.get("recur", 0) + 1
            x["last_seen"] = now
            x["detail"] = it["detail"]
        else:
            x = {"code": it["code"], "level": it["level"], "detail": it["detail"],
                 "first_seen": now, "last_seen": now, "recur": 0, "status": "open",
                 "fix": "", "verified_at": ""}
            db["issues"].append(x)
    # 本轮没出现、且上轮是 open 的 → 视为已修，等下一轮复查确认
    seen = {i["code"] for i in report["issues"]}
    for x in db["issues"]:
        if x["code"] not in seen and x.get("status") == "open":
            x["status"] = "fixed"
            x["verified_at"] = now
    json.dump(db, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return db

def write_md(report, db):
    L = ["# 爬虫错题集（自动维护，每 12 小时）", "",
         f"最近巡检：{report['ts']}", "",
         "| 编号 | 级别 | 问题 | 首次 | 复发次数 | 状态 |",
         "|---|---|---|---|---|---|"]
    for x in sorted(db["issues"], key=lambda i: (i["status"] != "open", -i.get("recur", 0)))[:40]:
        L.append(f"| {x['code']} | {x['level']} | {x['detail'][:60]} | {x['first_seen'][:10]} | {x.get('recur',0)} | {x['status']} |")
    L += ["", "## 本轮提纲", ""] + [f"- [{i['level']}] {i['code']}：{i['detail']}" for i in report["issues"]]
    open(os.path.join(ROOT, "错题集.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()

    prev = jload(os.path.join(OUT, "audit_report.json"), {}) or {}
    s_iss, s_info = check_sitemap()
    f_iss, f_info = check_feed()
    i_iss, i_info = check_ingest()

    issues = [{"level": l, "code": c, "detail": d} for (l, c, d) in s_iss + i_iss]
    for (lv, code, det) in f_iss:
        issues.append({"level": lv, "code": code, "detail": det})

    report = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds") + "Z",
              "sitemap": s_info, "feed": f_info, "ingest": i_info,
              "issues": issues, "score": 100}

    # 打分：P0 每项 -25，P1 -8，P2 -3
    for it in issues:
        report["score"] -= {"P0": 25, "P1": 8, "P2": 3}.get(it["level"], 2)
    report["score"] = max(0, report["score"])

    # 回头看：上一轮的问题这轮还在吗
    prev_codes = {i["code"] for i in (prev.get("issues") or [])}
    now_codes = {i["code"] for i in issues}
    report["review"] = {
        "prev_ts": prev.get("ts"),
        "prev_score": prev.get("score"),
        "carried_over": sorted(prev_codes & now_codes),   # 没修好
        "fixed_since_prev": sorted(prev_codes - now_codes),
        "new": sorted(now_codes - prev_codes),
    }

    report["fix_actions"] = autofix(report, a.fix)
    db = upsert_issues(report)
    write_md(report, db)

    os.makedirs(OUT, exist_ok=True)
    json.dump(report, open(os.path.join(OUT, "audit_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if a.fix:
        json.dump({"ts": report["ts"], "dead": f_info.get("dead", []),
                   "suspect": f_info.get("suspect", [])},
                  open(os.path.join(OUT, "dead_sources.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)

    print(f"评分 {report['score']}/100  问题 {len(issues)} 项  "
          f"(P0 {sum(1 for i in issues if i['level']=='P0')} / "
          f"P1 {sum(1 for i in issues if i['level']=='P1')} / "
          f"P2 {sum(1 for i in issues if i['level']=='P2')})")
    for i in issues:
        print(f"  [{i['level']}] {i['code']}: {i['detail']}")
    print("上轮复盘:", json.dumps(report["review"], ensure_ascii=False))

if __name__ == "__main__":
    main()
