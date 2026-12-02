#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 runner 节点批量验证 site_index 各域名 sitemap 命中情况（本地出口不稳，判断必须在境外做）"""
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("ic", "intel_collect.py")
ic = importlib.util.module_from_spec(spec); spec.loader.exec_module(ic)
import concurrent.futures as cf

cfg = json.load(open("targets/intel_sources.json"))
all_hosts = [x["host"] for x in (cfg.get("site_index") or [])]
# 增量探测：存在 data/probe_queue.json 时只探队列里的域名，结果合并进原 site_sitemap.json
# （2026-12-02 扩源到 400+ 站后全量一轮会撞 20 分钟超时，改按批次增量探）
import os
QUEUE = "data/probe_queue.json"
old_res = {}
if os.path.exists("data/site_sitemap.json"):
    try:
        old = json.load(open("data/site_sitemap.json", encoding="utf-8"))
        old_res = {r["host"]: r for r in old.get("results", [])}   # 全量旧结果，合并时保留
    except Exception:
        old_res = {}
if os.path.exists(QUEUE):
    hosts = [h for h in json.load(open(QUEUE, encoding="utf-8")) if h in set(all_hosts)]
    print(f"[sm] 增量模式：队列 {len(hosts)} 站", flush=True)
else:
    hosts = all_hosts


def t(h):
    try:
        got = ic.site_sitemap_urls(h, 7, cap=10)
        return h, len(got), (got[0][0][:110] if got else "")
    except Exception:
        return h, 0, ""


res = []  # 本轮新探结果
todo = [h for h in hosts if h not in old_res]   # 已探过的沿用旧值，不重复耗预算
with cf.ThreadPoolExecutor(12) as ex:
    for h, n, u in ex.map(t, todo):
        res.append({"host": h, "n": n, "sample": u})
        print(f"[sm] {h:28} n={n:3} {u[:80]}", flush=True)
# 合并：旧结果全量打底，本轮新探覆盖同 host，并剔除已不在 site_index 的域名
merged = {h: r for h, r in old_res.items() if h in set(all_hosts)}
for r in res:
    merged[r["host"]] = r
ok = [r for r in merged.values() if r["n"] > 0]
print(f"[sm] 汇总 {len(merged)} 站，命中 {len(ok)}，命中率 {len(ok)/max(1,len(merged)):.2f}", flush=True)
json.dump({"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "probed": len(merged), "hit": len(ok), "results": list(merged.values())},
          open("data/site_sitemap.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
