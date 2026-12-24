# -*- coding: utf-8 -*-
"""看 sitemap 原始形态：状态码/类型/gz/是否 index/子项数/前几条 loc。"""
import sys, os, json, gzip, io
import requests
UA={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"}
sites={ (s["host"] or "").lower().replace("www.",""): s for s in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"sitemap_sites.json"),encoding="utf-8"))}
out=[]
for host in sys.argv[1].split(","):
    s=sites.get(host.strip().lower().replace("www.",""))
    if not s: out.append({"host":host,"err":"not found"}); continue
    u=s["sitemap"]; rec={"host":host,"url":u}
    try:
        r=requests.get(u,headers=UA,timeout=20)
        rec["code"]=r.status_code
        rec["ctype"]=r.headers.get("Content-Type")
        raw=r.content
        rec["bytes"]=len(raw)
        txt=None
        if raw[:2]==b"\x1f\x8b":
            try: txt=gzip.decompress(raw).decode("utf-8","ignore"); rec["gzip"]=True
            except Exception as e: rec["gz_err"]=str(e)[:60]
        if txt is None: txt=r.text
        rec["head"]=txt[:180].replace("\n"," ")
        low=txt[:5000].lower()
        rec["is_index"]="<sitemapindex" in low
        rec["is_urlset"]="<urlset" in low
        import re
        locs=re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", txt)
        rec["loc_count"]=len(locs)
        rec["locs"]=locs[:5]
        if rec["is_index"] and locs:
            r2=requests.get(locs[0],headers=UA,timeout=20)
            rec["child_code"]=r2.status_code
            rec["child_bytes"]=len(r2.content)
            t2=r2.text
            rec["child_head"]=t2[:150].replace("\n"," ")
            rec["child_locs"]=re.findall(r"<loc>\s*([^<\s]+)\s*</loc>",t2)[:3]
            rec["child_has_lastmod"]="<lastmod>" in t2
    except Exception as e:
        rec["err"]=str(e)[:100]
    out.append(rec)
print(json.dumps(out,ensure_ascii=False,indent=1))
