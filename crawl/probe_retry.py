# -*- coding: utf-8 -*-
"""二次探测：对首轮 dead 的站加大超时、多 UA、多入口重试。"""
import sys, os, json, time
from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
_HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ps", os.path.join(_HERE, "probe_sources.py"))
ps = importlib.util.module_from_spec(spec); spec.loader.exec_module(ps)

UAS = [
 "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
 "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
 "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
]

def try_home(host):
    for ua in UAS:
        ps.SESS.headers.update({"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"})
        for scheme in ("https", "http"):
            for h in (host, "www." + host) if not host.startswith("www.") else (host,):
                try:
                    r = ps.SESS.get(f"{scheme}://{h}/", timeout=25, allow_redirects=True)
                    if r.status_code < 400 and len(r.text) > 500:
                        from urllib.parse import urlparse
                        return True, urlparse(r.url).netloc.lower().replace("www.", ""), r.status_code
                except Exception:
                    continue
    return False, None, None

def retry(item):
    host, cat = item
    ok, fh, code = try_home(host)
    rec = {"host": host, "cat": cat, "home_ok": ok, "final_host": fh or host, "code": code,
           "sitemap": None, "sitemap_n": 0, "feed": None, "feed_n": 0}
    if not ok:
        rec["verdict"] = "dead"; return rec
    try:
        rec["sitemap"], rec["sitemap_n"] = ps.find_sitemap(fh)
    except Exception: pass
    try:
        rec["feed"], rec["feed_n"] = ps.find_feed(fh)
    except Exception: pass
    rec["verdict"] = "sitemap" if rec["sitemap_n"] >= 200 else ("feed" if rec["feed"] else "weak")
    return rec

def main():
    src = json.load(open(sys.argv[1], encoding="utf-8"))
    dead = [(r["host"], r["cat"]) for r in src["rows"] if r.get("verdict") == "dead"]
    print("待重试:", len(dead))
    res = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(retry, it): it for it in dead}
        for f in as_completed(futs):
            try: res.append(f.result())
            except Exception as e:
                h, c = futs[f]; res.append({"host": h, "cat": c, "verdict": "error"})
    from collections import Counter
    v = Counter(r["verdict"] for r in res)
    res.sort(key=lambda x: -(x.get("sitemap_n") or 0))
    out = sys.argv[2]
    json.dump({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "elapsed_s": round(time.time()-t0,1),
               "total": len(res), "verdicts": dict(v), "rows": res},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("重试完成", dict(v), f"{time.time()-t0:.0f}s")

if __name__ == "__main__":
    main()
