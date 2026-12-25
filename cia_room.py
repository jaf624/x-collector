# -*- coding: utf-8 -*-
"""CIA Reading Room 专用通道（用户指定：体量比通用 FOIA 检索大一个量级）。

通用 IA 检索是 `collection:foia AND china`，捞到的是各个机构的杂项；
CIA 阅档室是独立集合，是 CIA 解密档案的正式归集处——总统每日简报、国家情报评估（NIE）、
涉华情报优先问题清单、政策协调司卷宗都在里面，一手性最强。

做法：集合内按涉华关键词轮换检索 → 取 identifier → 回抓 OCR 全文（_djvu.txt）前若干字。
产物 out/cia_msgs_0.json，route=leak（与泄露线同一条入库链）。

用法: cia_room.py <输出路径> [--per 20] [--full 0|1]
"""
import json, os, re, sys, time, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Safari/537.36")
TERMS = ["china", "chinese", "chicom", "pla", "taiwan", "hong kong", "xinjiang", "tibet",
         "mao tse-tung", "cultural revolution", "korean war", "sino-soviet",
         "quemoy", "offshore islands", "people's republic of china"]


def load_terms():
    """手工词表 + 自繁殖词表（term_forge.py 从已入库档案标题抽出的新词）合并去重。
    裂变闭环：抓到的 167 条档案 -> 抽出 FBIS/USSR/ARMY/Hainan/SAM site 等新词
    -> 下一轮检索面扩大数倍。"""
    out, seen = [], set()
    for t in TERMS:
        k = t.lower()
        if k not in seen:
            seen.add(k); out.append(t)
    for p in ("terms_cia.json", "data/terms_cia.json", "crawl/terms_cia.json"):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for t in (d.get("en") or []):
            t = (t or "").strip()
            if t and t.lower() not in seen:
                seen.add(t.lower()); out.append(t)
        print("  词表合并 %s -> 共 %d 词" % (p, len(out)))
        break
    return out
# 集合候选：哪个出数多用哪个（首次运行自动判定并缓存）
COLLS = ["cia-readingroom", "central-intelligence-agency"]
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "cia_coll.txt")


def get(url, timeout=40, binary=False):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        # 600KB 太小：多词命中多的查询返回体更大，被截断后 JSON 解析报
        # "Unterminated string"（实测 chinese/pla/mao tse-tung/cultural revolution 四个词因此全丢）
        b = f.read(4000000)
    return b if binary else b.decode("utf-8", "ignore")


# 实测（Actions 境外出口）：collection:cia-readingroom / central-intelligence-agency 均 0 命中；
# 正确检索式是 title 字段精确匹配，numFound = 1,047,706（一百零四万份解密文档）
SEARCH_Q = 'title:("CIA Reading Room") AND %s'


def search(coll, term, per, page=1):
    q = SEARCH_Q % term if coll in (None, "", "title") else "collection:%s AND %s" % (coll, term)
    u = ("https://archive.org/advancedsearch.php?q=%s"
         "&fl%%5B%%5D=identifier&fl%%5B%%5D=title&fl%%5B%%5D=date"
         "&fl%%5B%%5D=description&fl%%5B%%5D=mediatype"
         "&rows=%d&page=%d&output=json" % (urllib.parse.quote(q), per, page))
    d = json.loads(get(u))
    return (d.get("response") or {}).get("docs") or []


def pick_coll(per=5):
    """实测结论：用 title 精确检索，返回的 identifier 形如 cia-readingroom-document-<hash>。"""
    return "title"


def ocr_text(ident, limit=3000):
    """archive.org 的 OCR 全文：<id>_djvu.txt。取不到就退回描述。"""
    for nm in ("%s_djvu.txt" % ident, "%s_ocr.txt" % ident):
        try:
            t = get("https://archive.org/download/%s/%s" % (ident, urllib.parse.quote(nm)),
                    timeout=35)
            t = re.sub(r"\s+", " ", t).strip()
            if len(t) > 150:
                return t[:limit], "ocr"
        except Exception:
            continue
    return "", ""


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/cia_msgs_0.json"
    per = 40
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    full = "--full" in sys.argv and sys.argv[sys.argv.index("--full") + 1] == "1"
    # OCR 逐条抓很慢（每条一次 download 请求），限量做：先出条目，正文够用的不抓全文
    ocr_max = 40
    if "--ocr-max" in sys.argv:
        ocr_max = int(sys.argv[sys.argv.index("--ocr-max") + 1])
    ocr_used = 0

    coll = pick_coll()
    print("CIA 通道检索式: %s，每词 %d 条" % (SEARCH_Q % "<term>", per))

    terms = load_terms()
    print("CIA 检索词 %d 个（手工 %d + 自繁殖）" % (len(terms), len(TERMS)))
    rows, seen, stats = [], set(), {}
    for term in terms:
        try:
            docs = search(coll, term, per)
        except Exception as e:
            stats[term] = "ERR:%s" % str(e)[:40]
            continue
        got = 0
        for d in docs:
            ident = d.get("identifier")
            if not ident or ident in seen:
                continue
            seen.add(ident)
            title = (d.get("title") or ident).strip()[:180]
            desc = d.get("description") or ""
            if isinstance(desc, list):
                desc = " ".join(str(x) for x in desc)
            desc = re.sub(r"<[^>]+>", " ", str(desc))
            desc = re.sub(r"\s+", " ", desc).strip()
            body, src = desc, "desc"
            if full and ocr_used < ocr_max and len(desc) < 1200:
                t, s2 = ocr_text(ident)
                ocr_used += 1
                if len(t) > len(desc):
                    body, src = t, s2 or "ocr"
            rows.append({
                "url": "https://archive.org/details/%s" % ident,
                "title": title,
                "source": "CIAReadingRoom",
                "published": (d.get("date") or "")[:19],
                "content": body[:4000],
                "summary": body[:200],
                "image_url": "https://archive.org/services/img/%s" % ident,
                "route": "leak",
                "lang": "en",
                "collection": coll,
                "term": term,
                "body_src": src,
            })
            got += 1
        stats[term] = got
        time.sleep(0.3)

    os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
    json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "stats": {"collection": coll, "terms": stats, "rows": len(rows),
                         "full_ocr": bool(full), "ocr_used": ocr_used},
               "fails": [], "rows": rows},
              open(outp, "w", encoding="utf-8"), ensure_ascii=False)
    print("合计 %d 条 -> %s" % (len(rows), outp))
    for k, v in stats.items():
        print("   %-24s %s" % (k, v))


if __name__ == "__main__":
    main()
