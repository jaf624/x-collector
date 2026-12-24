# -*- coding: utf-8 -*-
"""模拟主循环，逐条打印某站每个 URL 的命运，定位零产出原因。"""
import sys, os, json, datetime
import importlib.util
_HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sc", os.path.join(_HERE, "sitemap_crawl.py"))
sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
import requests

host = sys.argv[1]
sites = {s["host"].lower().replace("www.",""): s for s in json.load(open(os.path.join(_HERE,"sitemap_sites.json"),encoding="utf-8"))}
s = sites.get(host.lower().replace("www.",""))
if not s:
    print(json.dumps({"err":"not found","host":host})); sys.exit(0)
hrs = int(s.get("hours") or 72); per = int(s.get("per_site") or 8)
now = datetime.datetime.now(datetime.timezone.utc)
out = {"host": host, "hours": hrs, "per_site": per, "cutoff": str(now-datetime.timedelta(hours=hrs))[:19], "rows": []}
got = sc.collect_urls(s["sitemap"], hrs)
out["url_pool"] = len(got)
seen_title = set()
for dt, u in got[:per*3]:
    rec = {"url": u[-60:], "lastmod": str(dt)[:19]}
    try:
        r = requests.get(u, headers=sc.UA, timeout=15)
        rec["code"] = r.status_code
        if r.status_code != 200:
            rec["drop"]="not200"; out["rows"].append(rec); continue
        ct = r.headers.get("Content-Type","html")
        rec["ctype"]=ct[:30]
        if "text/html" not in ct:
            rec["drop"]="not_html"; out["rows"].append(rec); continue
        body = sc.strip_boiler(sc.extract_body(r.text))
        rec["len"]=len(body)
        if len(body) < 400:
            rec["drop"]="short"; out["rows"].append(rec); continue
        title = sc.extract_title(r.text)
        rec["title"]=(title or "")[:40]
        if not title or sc.NAV_TITLE.match(title):
            rec["drop"]="nav_title"; out["rows"].append(rec); continue
        real = sc.extract_published(r.text)
        rec["pub_meta"]=str(real)[:19] if real else None
        url_dt = sc.extract_url_date(u, r.headers.get("Last-Modified"))
        rec["pub_url"]=str(url_dt)[:19] if url_dt else None
        if real is not None and url_dt is not None:
            rec["diff_days"]=abs((real-url_dt).days)
            if rec["diff_days"] > 3:
                real = url_dt; rec["use"]="url_date"
        elif real is None:
            real = url_dt
            if real is not None: rec["use"]="url_date"
        if real is None and dt is not None:
            real = dt; rec["use"]="sitemap_lastmod"
        if real is None:
            rec["drop"]="no_date"; out["rows"].append(rec); continue
        if real.tzinfo is None: real = real.replace(tzinfo=datetime.timezone.utc)
        rec["stale"] = bool(real < now - datetime.timedelta(hours=hrs))
        if rec["stale"]:
            rec["drop"]="stale"; out["rows"].append(rec); continue
        if title in seen_title:
            rec["drop"]="dup_title"; out["rows"].append(rec); continue
        seen_title.add(title)
        rec["drop"]=None; rec["KEEP"]=True
        out["rows"].append(rec)
    except Exception as e:
        rec["err"]=str(e)[:60]; out["rows"].append(rec)
out["kept"]=sum(1 for x in out["rows"] if x.get("KEEP"))
from collections import Counter
out["drops"]=dict(Counter(x.get("drop") for x in out["rows"] if x.get("drop")))
print(json.dumps(out, ensure_ascii=False, indent=1))
