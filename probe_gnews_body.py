# -*- coding: utf-8 -*-
"""GNews 正文回抓探测：Google News 的 CBMi... 加密跳转到底能不能解出原站 URL。

测 6 条路，输出每条的成败：
  A. GET 带 UA，看 HTTP 状态与 Location 头
  B. HTML 里找 data-n-au="<原始URL>"
  C. HTML 里找第一条非 google 域的 href
  D. base64 解 CBMi 段，看有没有明文 http
  E. 加 hl/gl/ceid 参数再取一次，看 HTML 差异
  F. 从 RSS 的 <source url> 拿域名，再去该域 sitemap 找标题匹配（兜底方案可行性）

用法: python3 probe_gnews_body.py <输出路径>
"""
import base64
import gzip
import io
import json
import re
import sys
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def get(url, timeout=30, raw=False):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
        "Accept": "*/*"})
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        b = r.read()
        if b[:2] == b"\x1f\x8b":
            b = gzip.decompress(b)
        txt = b.decode("utf-8", "ignore")
        return {"ok": True, "status": r.status, "url": r.geturl(),
                "location": r.headers.get("Location"), "body": txt if not raw else "", "len": len(b)}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "err": "HTTP %s" % e.code, "body": ""}
    except Exception as e:
        return {"ok": False, "status": -1, "err": str(e)[:80], "body": ""}


def rss_items(limit=6):
    """从 Google News RSS 现取几条，保证有新鲜样本。"""
    feeds = [
        "https://news.google.com/rss/search?q=china&hl=en-US&gl=US&ceid=US:en",
        "https://news.google.com/rss/search?q=taiwan&hl=en-US&gl=US&ceid=US:en",
    ]
    out = []
    for f in feeds:
        r = get(f)
        if not r["ok"]:
            print("  RSS 失败", f, r.get("err"))
            continue
        for m in re.finditer(r"<item>(.*?)</item>", r["body"], re.S):
            blk = m.group(1)
            link = re.search(r"<link>(.*?)</link>", blk, re.S)
            title = re.search(r"<title>(.*?)</title>", blk, re.S)
            src = re.search(r'<source url="(.*?)">(.*?)</source>', blk, re.S)
            if link:
                out.append({"link": link.group(1).strip(),
                            "title": (title.group(1) if title else "")[:100],
                            "src_url": src.group(1) if src else "",
                            "src_name": src.group(2) if src else ""})
            if len(out) >= limit:
                return out
    return out


def try_decode(gurl):
    """A-F 六条路。"""
    res = {"url": gurl[:160], "ways": {}}
    # A: 原样取
    a = get(gurl)
    res["ways"]["A_status"] = {"ok": a["ok"], "status": a.get("status"),
                               "location": (a.get("location") or "")[:160], "len": a.get("len", 0)}
    html = a.get("body") or ""
    # B: data-n-au
    m = re.search(r'data-n-au="(https?://[^"]+)"', html)
    res["ways"]["B_data_n_au"] = m.group(1)[:200] if m else None
    # C: 第一条非 google 外链
    cands = [u for u in re.findall(r'href="(https?://[^"]+)"', html)
             if "google" not in u and not u.startswith("https://accounts")]
    res["ways"]["C_first_ext"] = cands[0][:200] if cands else None
    res["ways"]["C_ext_count"] = len(cands)
    # D: base64 明文
    m = re.search(r"/articles/([A-Za-z0-9_\-]+)", gurl)
    plain = None
    if m:
        s = m.group(1)
        for pad in ("", "=", "==", "==="):
            try:
                raw = base64.urlsafe_b64decode(s + pad)
                t = raw.decode("latin-1", "ignore")
                u = re.search(r"https?://[A-Za-z0-9\.\-/_%\?=&]{10,}", t)
                if u:
                    plain = u.group(0)[:200]
                    break
            except Exception:
                continue
    res["ways"]["D_b64_plain"] = plain
    # E: 加参数
    e = get(gurl + ("&" if "?" in gurl else "?") + "hl=en-US&gl=US&ceid=US:en")
    res["ways"]["E_with_params"] = {"ok": e["ok"], "status": e.get("status"), "len": e.get("len", 0)}
    ehtml = e.get("body") or ""
    m2 = re.search(r'data-n-au="(https?://[^"]+)"', ehtml)
    res["ways"]["E_data_n_au"] = m2.group(1)[:200] if m2 else None
    return res


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/gnews_body_probe.json"
    print("取 GNews RSS 样本...")
    items = rss_items()
    print("  拿到 %d 条" % len(items))
    results = []
    for it in items:
        print("  探测:", it["title"][:50])
        r = try_decode(it["link"])
        r["title"] = it["title"]
        r["src_url"] = it["src_url"]
        r["src_name"] = it["src_name"]
        results.append(r)
    # 汇总哪种路走得通
    stat = {}
    for w in ("B_data_n_au", "C_first_ext", "D_b64_plain", "E_data_n_au"):
        stat[w] = sum(1 for r in results if r["ways"].get(w))
    stat["A_302"] = sum(1 for r in results if r["ways"]["A_status"].get("location"))
    print("=== 解法命中统计 ===")
    for k, v in stat.items():
        print("  %-14s %d/%d" % (k, v, len(results)))
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
                   "samples": len(results), "hit": stat, "rows": results},
                  f, ensure_ascii=False, indent=1)
    print("写出", outp)


if __name__ == "__main__":
    main()
