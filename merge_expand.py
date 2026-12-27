#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把三路扩源结果合并进 crawl/sources.json。

三路来源：
  data/expand_web.json    GDelt 主题反查 + RSS 探测（主题相关媒体源，质量最高）
  data/probe_result.json  政府/机构站群探测（信誉分 0.8 系）
  data/awesome_keep.json  GitHub 公开源目录（已剔无关类目）

规则：
  1) 按 host 去重，已在 sources.json 的一律跳过；
  2) 只收能解析出 >=2 条条目的真 feed；
  3) 打 cats/folders 标签，便于后续配额按档分配；
  4) 新源 mode=full、status=ok，交由采集侧首轮试抓，抓不出再降档。
用法：
  python3 merge_expand.py            # 预演，只打印
  python3 merge_expand.py --apply    # 真正写入
"""
import os, json, sys, argparse, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
SRC = os.path.join(ROOT, "crawl", "sources.json")

TOPIC_CAT = {
    "export_control": "econ", "rare_earth": "econ", "critical_minerals": "econ",
    "semiconductor": "tech", "currency": "econ", "supply_chain": "econ",
    "sanctions": "econ", "energy_security": "energy", "food_security": "food",
    "mil_exercise": "mil", "defense_contract": "mil", "arms_transfer": "mil",
    "hypersonic": "mil", "space_mil": "mil", "drone_war": "mil",
    "cyber_espionage": "cyber", "infra_attack": "cyber", "data_leak": "cyber",
    "intel_report": "osint", "disinfo": "cognitive",
    "maritime": "geo", "strait": "geo", "south_china_sea": "geo", "border": "geo",
    "belt_road": "geo", "nuclear": "mil", "instability": "osint",
    "terror": "security", "migration": "security", "election": "osint",
}


def load(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    src = json.load(open(SRC, encoding="utf-8"))
    exist = {(s.get("host") or "").lower().replace("www.", "") for s in src}
    print("现有源 %d 条 / %d 个域名" % (len(src), len(exist)))

    new = []
    # ---- 1) GDelt 主题源
    ew = load(os.path.join(DATA, "expand_web.json")) or {}
    for h, v in (ew.get("feeds") or {}).items():
        if h in exist or v.get("items", 0) < 2:
            continue
        cats = sorted({TOPIC_CAT.get(t, "osint") for t in v.get("topics", [])})
        new.append({
            "host": h, "base": "https://%s/" % h, "ref": "https://%s/" % h,
            "name": h, "cat": cats[0] if cats else "osint",
            "cats": cats + ["rss", "media"],
            "folders": ["GDelt主题扩源", "hits=%d" % v.get("hits", 0)] + v.get("topics", [])[:4],
            "mode": "full", "region": "over", "bookmarks": 0,
            "feed_url": v["feed"], "kind": "rss", "status": "ok",
            "latest": None, "recent30": 0, "china_hits": 0, "src": "gdelt",
        })
        exist.add(h)
    print("  GDelt 主题源新增 %d" % len(new))

    # ---- 2) 政府/机构站群（只收与国防/外交/经贸/安全/司法/能源/科技政策相关的）
    n0 = len(new)
    pr = load(os.path.join(DATA, "probe_result.json")) or {}
    ORG_KEEP = ("commerce", "state", "treasury", "defense", "homeland", "justice", "energy",
                "executive office", "global media", "publishing", "archives",
                "national intelligence", "trade", "securities", "agriculture",
                "health and human", "transportation", "federal reserve", "nuclear")
    ORG_DROP = ("appalachian", "denali", "appraisal", "americorps", "civil rights",
                "small business", "council", "commission on", "foundation", "museum",
                "library", "fitness", "mymoney", "therealcost")
    DOM_DROP = ("gop.gov", "democraticleader.gov", "democraticwhip.gov", "gopleader.gov",
                "majorityleader.gov", "minoritywhip.gov", "bidenwhitehouse.gov",
                "trumpaccounts.gov", "clintonlibrary.gov", "nixonlibrary.gov",
                "obamalibrary.gov", "eisenhowerlibrary.gov", "400yaahc.gov",
                "section508.gov", "fai.gov", "jobs.gov", "acquisition.gov")
    n_gov_skip = 0
    for h, v in (pr.get("feeds") or {}).items():
        if h in exist or v.get("items", 0) < 2:
            continue
        org = (v.get("org") or "").lower()
        if h in DOM_DROP or any(k in org for k in ORG_DROP) or not any(k in org for k in ORG_KEEP):
            n_gov_skip += 1
            continue
        new.append({
            "host": h, "base": "https://%s/" % h, "ref": "https://%s/" % h,
            "name": v.get("org") or h, "cat": "gov", "cats": ["gov", "institute", "rss"],
            "folders": ["政府站群探测", v.get("type", "")],
            "mode": "full", "region": "us", "bookmarks": 0,
            "feed_url": v["feed"], "kind": "rss", "status": "ok",
            "latest": None, "recent30": 0, "china_hits": 0, "src": "probe",
        })
        exist.add(h)
    print("  政府站群新增 %d（低价值站跳过 %d）" % (len(new) - n0, n_gov_skip))

    # ---- 3) GitHub 公开目录（已剔无关类目）
    n0 = len(new)
    aw = load(os.path.join(DATA, "awesome_keep.json")) or {}
    for h, v in aw.items():
        if h in exist:
            continue
        new.append({
            "host": h, "base": "https://%s/" % h, "ref": "https://%s/" % h,
            "name": (v.get("name") or h)[:40], "cat": "media", "cats": ["media", "rss"],
            "folders": ["公开RSS目录", str(v.get("cat", ""))],
            "mode": "full", "region": "over", "bookmarks": 0,
            "feed_url": v["feed"], "kind": "rss", "status": "need_probe",
            "latest": None, "recent30": 0, "china_hits": 0, "src": "awesome",
        })
        exist.add(h)
    print("  公开目录新增 %d" % (len(new) - n0))

    print("\n合计新增 %d 个源，%d -> %d" % (len(new), len(src), len(src) + len(new)))
    if not a.apply:
        print("（预演，未写入。加 --apply 生效）")
        return
    if new:
        src.extend(new)
        json.dump(src, open(SRC, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        log = os.path.join(DATA, "merge_expand_log.json")
        json.dump({"applied_at": datetime.datetime.utcnow().isoformat() + "Z",
                   "added": len(new), "total": len(src),
                   "by_src": {k: sum(1 for x in new if x.get("src") == k)
                              for k in ("gdelt", "probe", "awesome")}},
                  open(log, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("已写入 %s，现共 %d 条" % (SRC, len(src)))


if __name__ == "__main__":
    main()
