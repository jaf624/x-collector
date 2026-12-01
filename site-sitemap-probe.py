#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 runner 节点批量验证 site_index 各域名 sitemap 命中情况（本地出口不稳，判断必须在境外做）"""
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("ic", "intel_collect.py")
ic = importlib.util.module_from_spec(spec); spec.loader.exec_module(ic)
import concurrent.futures as cf

cfg = json.load(open("targets/intel_sources.json"))
hosts = [x["host"] for x in (cfg.get("site_index") or [])]


def t(h):
    try:
        got = ic.site_sitemap_urls(h, 7, cap=10)
        return h, len(got), (got[0][0][:110] if got else "")
    except Exception:
        return h, 0, ""


res = []
with cf.ThreadPoolExecutor(8) as ex:
    for h, n, u in ex.map(t, hosts):
        res.append({"host": h, "n": n, "sample": u})
        print(f"[sm] {h:28} n={n:3} {u[:80]}", flush=True)
ok = [r for r in res if r["n"] > 0]
print(f"[sm] 汇总 {len(hosts)} 站，命中 {len(ok)}，命中率 {len(ok)/max(1,len(hosts)):.2f}", flush=True)
json.dump({"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "probed": len(hosts), "hit": len(ok), "results": res},
          open("data/site_sitemap.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
