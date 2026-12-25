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
# 集合候选：哪个出数多用哪个（首次运行自动判定并缓存）
COLLS = ["cia-readingroom", "central-intelligence-agency"]
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "cia_coll.txt")


def get(url, timeout=40, binary=False):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        b = f.read(600000)
    return b if binary else b.decode("utf-8", "ignore")


def search(coll, term, per, page=1):
    q = "collection:%s AND %s" % (coll, term)
    u = ("https://archive.org/advancedsearch.php?q=%s"
         "&fl%%5B%%5D=identifier&fl%%5B%%5D=title&fl%%5B%%5D=date"
         "&fl%%5B%%5D=description&fl%%5B%%5D=mediatype"
         "&rows=%d&page=%d&output=json" % (urllib.parse.quote(q), per, page))
    d = json.loads(get(u))
    return (d.get("response") or {}).get("docs") or []


def pick_coll(per=5):
    """自动判定：集合名不对时 numFound 会是 0，用出数的那个并缓存。"""
    best, best_n = None, -1
    for c in COLLS:
        try:
            n = len(search(c, "china", per))
        except Exception:
            n = -1
        print("  集合试探 %-32s -> %d" % (c, n))
        if n > best_n:
            best, best_n = c, n
    if best:
        try:
            os.makedirs(os.path.dirname(CACHE), exist_ok=True)
            open(CACHE, "w").write(best)
        except Exception:
            pass
    return best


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
    per = 20
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    full = "--full" in sys.argv and sys.argv[sys.argv.index("--full") + 1] == "1"

    coll = None
    try:
        coll = open(CACHE).read().strip()
    except Exception:
        pass
    if not coll:
        coll = pick_coll()
    print("CIA 通道使用集合: %s，每词 %d 条" % (coll, per))

    rows, seen, stats = [], set(), {}
    for term in TERMS:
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
            if full:
                t, s2 = ocr_text(ident)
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
                         "full_ocr": bool(full)},
               "fails": [], "rows": rows},
              open(outp, "w", encoding="utf-8"), ensure_ascii=False)
    print("合计 %d 条 -> %s" % (len(rows), outp))
    for k, v in stats.items():
        print("   %-24s %s" % (k, v))


if __name__ == "__main__":
    main()
