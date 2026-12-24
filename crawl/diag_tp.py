# -*- coding: utf-8 -*-
"""专查 taipeitimes：完整 URL、页面里所有日期串、extract_published 取到哪个字段。"""
import os, json, re, datetime
import importlib.util
_HERE=os.path.dirname(os.path.abspath(__file__))
spec=importlib.util.spec_from_file_location("sc", os.path.join(_HERE,"sitemap_crawl.py"))
sc=importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
import requests
host="taipeitimes.com"
sites={s["host"].lower().replace("www.",""):s for s in json.load(open(os.path.join(_HERE,"sitemap_sites.json"),encoding="utf-8"))}
s=sites[host]
got=sc.collect_urls(s["sitemap"], 72)
print("pool:",len(got))
for dt,u in got[:4]:
    print("\nURL:",u)
    print("  lastmod:",dt)
    r=requests.get(u, headers=sc.UA, timeout=20)
    print("  code:",r.status_code,"len:",len(r.text))
    # 页面里所有像日期的串
    ds=set(re.findall(r"20\d{2}[-/]\d{2}[-/]\d{2}", r.text))
    print("  页面日期串:", sorted(ds)[:8])
    # 各类 meta
    for m in re.finditer(r'<meta[^>]+(?:published_time|datePublished|modified_time|article:published)[^>]*>', r.text, re.I):
        print("  META:", m.group(0)[:160])
    for m in re.finditer(r'"datePublished"\s*:\s*"([^"]+)"', r.text):
        print("  JSONLD datePublished:", m.group(1))
    print("  最终 extract_published:", sc.extract_published(r.text))
    print("  最终 extract_url_date:", sc.extract_url_date(u, r.headers.get("Last-Modified")))
