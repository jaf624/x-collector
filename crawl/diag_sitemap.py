# -*- coding: utf-8 -*-
"""诊断：为什么某些新站的 sitemap 抓不到货。逐层看 URL 池/时间窗/正文/日期。"""
import sys, os, json, time
import importlib.util
_HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sc", os.path.join(_HERE, "sitemap_crawl.py"))
sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
import requests

TARGETS = sys.argv[1].split(",") if len(sys.argv) > 1 else []

sites = {s["host"]: s for s in json.load(open(os.path.join(_HERE, "sitemap_sites.json"), encoding="utf-8"))}
out = []
for host in TARGETS:
    s = sites.get(host)
    if not s:
        out.append({"host": host, "err": "not in list"}); continue
    rec = {"host": host, "cat": s.get("cat"), "sitemap": s.get("sitemap")}
    t0 = time.time()
    try:
        all_urls = sc.collect_urls(s["sitemap"], 72 * 10)   # 放宽到 30 天看池子
        rec["urls_30d"] = len(all_urls)
        rec["sample"] = [(str(d)[:19], u[:110]) for d, u in all_urls[:4]]
    except Exception as e:
        rec["err_collect"] = str(e)[:120]; out.append(rec); continue
    try:
        w = sc.collect_urls(s["sitemap"], 72)
        rec["urls_72h"] = len(w)
    except Exception as e:
        rec["urls_72h"] = f"err:{str(e)[:60]}"
    # 抽第一条能抓的看正文和日期
    probe = (all_urls or [])[:6]
    ok = 0; det = []
    for dt, u in probe:
        try:
            r = requests.get(u, headers=sc.UA, timeout=15)
            if r.status_code != 200:
                det.append({"u": u[-50:], "code": r.status_code}); continue
            body = sc.strip_boiler(sc.extract_body(r.text))
            pub = sc.extract_published(r.text) or sc.extract_url_date(u, r.headers.get("Last-Modified"))
            det.append({"u": u[-46:], "len": len(body), "pub": str(pub)[:19] if pub else None,
                        "title": (sc.extract_title(r.text) or "")[:34]})
            if len(body) >= 400 and pub: ok += 1
        except Exception as e:
            det.append({"u": u[-40:], "err": str(e)[:40]})
        if len(det) >= 3: break
    rec["usable_of_3"] = ok
    rec["detail"] = det
    rec["sec"] = round(time.time() - t0, 1)
    out.append(rec)

print(json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "rows": out},
                 ensure_ascii=False, indent=1))
