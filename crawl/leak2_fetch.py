# -*- coding: utf-8 -*-
"""泄露/档案线第二批源：接开放 API，不靠 RSS。

现有 10 站里真正出数的只有 4 站（DDoSecrets/BlackVault/ICIJ/NSArchive），
剩下 Cryptome 403、PublicIntelligence 域名失效、NSAEBB 正则未命中。
本脚本补两个「无 key、公开、体量巨大」的接口型源：

1. DocumentCloud  —— 调查报道与政府文件库，几十万份文档，带机构/日期/原文链接
2. Internet Archive —— FOIA 政府档案集合，全站可检索，identifier 稳定

用法: leak2_fetch.py <输出路径> [--per 20]
"""
import json, os, sys, time, urllib.parse, urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TERMS = ["china", "chinese", "taiwan", "hong kong", "xinjiang", "uyghur", "tibet",
         "pla", "espionage", "sanctions", "semiconductor", "cyber attack", "leak",
         "classified documents", "intelligence"]
STOP = {"home", "about", "contact", "search", "login", "help", "privacy", "terms"}


def get(url, timeout=45):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json,*/*"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return f.read().decode("utf-8", "ignore")


def doccloud(per=10):
    """DocumentCloud 搜索。老的 search.json 端点若失效，自动退到带 /api/ 前缀的新端点。"""
    out, seen = [], set()
    bases = ["https://api.documentcloud.org/api/documents/search.json?q={q}&per_page={n}",
             "https://api.documentcloud.org/api/documents/search/?q={q}&per_page={n}",
             "https://www.documentcloud.org/api/documents/search.json?q={q}&per_page={n}"]
    base = None
    for b in bases:
        try:
            d = json.loads(get(b.format(q="china", n=2)))
            if d.get("results") is not None:
                base = b
                break
        except Exception:
            continue
    if not base:
        return out, "all-endpoints-fail"
    for q in TERMS[:8]:
        try:
            d = json.loads(get(base.format(q=urllib.parse.quote(q), n=per)))
        except Exception:
            continue
        for x in d.get("results") or []:
            url = x.get("canonical_url") or ("https://www.documentcloud.org/documents/%s" % x.get("id"))
            if url in seen:
                continue
            seen.add(url)
            desc = (x.get("description") or "").strip()
            out.append({
                "url": url,
                "title": (x.get("title") or "").strip()[:160],
                "source": "DocumentCloud",
                "published": (x.get("created_at") or "")[:19],
                "content": desc,
                "summary": desc[:200],
                "image_url": "",
                "route": "leak",
                "lang": "en",
                "org": x.get("organization") or "",
                "pages": x.get("page_count") or 0,
            })
        time.sleep(0.4)
    return out, "ok"


def archive_org(per=10):
    """Internet Archive：FOIA 政府档案 + 泄密相关集合。"""
    out, seen = [], set()
    colls = ["foia", "the-intercept", "documents", "government-documents"]
    for coll in colls:
        for q in ["china", "taiwan", "xinjiang", "espionage"]:
            query = "collection:%s AND %s" % (coll, q)
            u = ("https://archive.org/advancedsearch.php?q=%s"
                 "&fl%%5B%%5D=identifier&fl%%5B%%5D=title&fl%%5B%%5D=date"
                 "&fl%%5B%%5D=description&fl%%5B%%5D=mediatype&rows=%d&page=1&output=json"
                 % (urllib.parse.quote(query), per))
            try:
                d = json.loads(get(u))
            except Exception:
                continue
            for x in (d.get("response") or {}).get("docs") or []:
                ident = x.get("identifier")
                if not ident or ident in seen:
                    continue
                seen.add(ident)
                desc = (x.get("description") or "")
                if isinstance(desc, list):
                    desc = " ".join(str(i) for i in desc)
                out.append({
                    "url": "https://archive.org/details/%s" % ident,
                    "title": (x.get("title") or ident).strip()[:160],
                    "source": "InternetArchive",
                    "published": (x.get("date") or "")[:19],
                    "content": desc.strip()[:4000],
                    "summary": desc.strip()[:200],
                    "image_url": "https://archive.org/services/img/%s" % ident,
                    "route": "leak",
                    "lang": "en",
                    "collection": coll,
                })
            time.sleep(0.3)
    return out, "ok"


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/leak2_msgs_0.json"
    per = 10
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    rows, fails, stats = [], [], {}
    for name, fn in (("DocumentCloud", doccloud), ("InternetArchive", archive_org)):
        try:
            rs, st = fn(per)
        except Exception as e:
            rs, st = [], "ERR:%s" % str(e)[:60]
        stats[name] = "%s/%d" % (st, len(rs))
        if rs:
            rows += rs
        else:
            fails.append((name, st))
        print("%-16s %s rows=%d" % (name, st, len(rs)))
    # 去重 + 过滤
    seen, uniq = set(), []
    for r in rows:
        t = r["title"].lower()
        if not r["title"] or t in STOP or len(t) < 8:
            continue
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        if not r.get("content"):
            r["content"] = r["title"]
        uniq.append(r)
    os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
    json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "stats": {"raw": len(rows), "uniq": len(uniq), "sources": stats},
               "fails": fails, "rows": uniq},
              open(outp, "w", encoding="utf-8"), ensure_ascii=False)
    print("合计 raw=%d 去重后=%d -> %s" % (len(rows), len(uniq), outp))


if __name__ == "__main__":
    main()
