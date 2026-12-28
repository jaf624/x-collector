#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按域名重建 host_scores，让自适应配额真正生效。

背景：旧 topic_model.json 的 host_scores 有 2206 个键，其中只有 7 个是域名形态，
其余是"标题串"（如"ABC中文 - ABC News"）。而 host_quota() 用域名去查，
几乎必然 miss，于是 1363 个源全部退回默认 60 条额度——扩源越多，灌水越多。

本脚本从服务器库按域名聚合近 N 天的产出，生成域名键的评分，合并进模型：
  输入 data/host_agg.json  {domain: {n, ok, ok_rate, lead, lead_rate}}
  输出 crawl/topic_model.json 的 host_scores（域名键）+ data/host_scores_dom.json

用法：python3 update_host_scores.py [--days 30] [--min-n 5] [--apply]
"""
import os, json, argparse, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
MODEL = os.path.join(ROOT, "crawl", "topic_model.json")
AGG = os.path.join(DATA, "host_agg.json")
OUT_DOM = os.path.join(DATA, "host_scores_dom.json")


def tier(rate, lead):
    if rate is None:
        return "-"
    if rate < 0.10:
        return "D"
    if rate < 0.25:
        return "C"
    if rate < 0.50:
        return "B"
    return "A" if lead > 0 else "B"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-n", type=int, default=5)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    agg = json.load(open(AGG, encoding="utf-8"))
    dom_scores = {}
    for h, v in agg.items():
        if v.get("n", 0) < a.min_n:
            continue
        dom_scores[h] = {
            "n": v["n"], "ok_rate": v["ok_rate"],
            "lead_rate": v.get("lead_rate", 0),
            "score": v["ok_rate"], "yield": v["ok"],
            "tier": tier(v["ok_rate"], v.get("lead_rate", 0)),
        }
    import collections
    dist = collections.Counter(x["tier"] for x in dom_scores.values())
    print("域名评分 %d 条，分档 %s" % (len(dom_scores), dict(dist)))

    model = json.load(open(MODEL, encoding="utf-8"))
    old = model.get("host_scores") or {}
    import re
    dom_re = re.compile(r"^[a-z0-9][a-z0-9.\-]{2,60}\.[a-z]{2,10}$")
    kept = {k: v for k, v in old.items() if dom_re.match(k.lower())}
    # 域名键以新算的为准，旧域名键只补新算没有的
    for k, v in kept.items():
        dom_scores.setdefault(k.lower(), v)
    model["host_scores"] = dom_scores
    model["host_scores_updated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    json.dump(dom_scores, open(OUT_DOM, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("合并后域名键 %d 条（原脏键 %d 已丢弃）" % (len(dom_scores), len(old) - len(kept)))
    if a.apply:
        json.dump(model, open(MODEL, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("已写回", MODEL)
    else:
        print("（预演，加 --apply 生效）")


if __name__ == "__main__":
    main()
