#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""feed_recover.py —— 对 probe 失败的信源做多路复活探测

病因分四类（见 institute_sources.json 的 last_probe_status）：
  404   feed 路径失效     -> RSS 自动发现 + 路径字典 + WordPress REST API
  403   反爬/WAF          -> 伪装头部 + Referer + Jina reader 代理
  -1    连不上/超时        -> 记录出口问题，交由境外 runner 重探（本脚本标记出网失败）
  401/402 付费墙          -> 改走 sitemap 标题索引

输出：data/feed_recover.json（逐源结论），并把新 feed_url 回写 targets/institute_sources.json（--apply 时）
用法：python3 feed_recover.py --limit 20        # 抽样
      python3 feed_recover.py --all            # 全量（404/403/-1/401/402/405）
      python3 feed_recover.py --all --apply    # 全量并回写配置
"""
import sys, os, json, re, time, argparse
import concurrent.futures as cf
from urllib.parse import urlparse, urljoin
import requests

TARGETS = "targets/institute_sources.json"
OUT = "data/feed_recover.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
}

# 常见 feed / 索引路径（按命中概率排序，命中即停）
PATHS = [
    "/feed", "/feed/", "/rss", "/rss.xml", "/feed.xml", "/atom.xml",
    "/index.xml", "/?feed=rss2", "/feeds/posts/default", "/rss/",
    "/wp-json/wp/v2/posts?per_page=20",
    # 兜底：站点索引（不是完整内容源，但能拿到最新条目 URL 当线索）
    "/sitemap.xml", "/news-sitemap.xml", "/sitemap_index.xml",
]

JINA_BASE = "https://r.jina.ai/"
JINA_KEY = os.environ.get("JINA_KEY", "")


def jina_get(url, timeout=30):
    """走 Jina reader 代理，绕 WAF/地域封锁。返回 (status, ct, body, err)。"""
    h = {"User-Agent": UA}
    if JINA_KEY:
        h["Authorization"] = f"Bearer {JINA_KEY}"
    try:
        r = requests.get(JINA_BASE + url, headers=h, timeout=timeout,
                         allow_redirects=True)
        return r.status_code, r.headers.get("content-type", ""), r.text, ""
    except Exception as e:
        return 0, "", "", f"{type(e).__name__}:{str(e)[:70]}"

LINK_RE = re.compile(
    r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', re.I)
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
ITEM_RE = re.compile(r"<item[ >]|<entry[ >]|\"id\":\d+", re.I)


def get(url, timeout=12, referer=None):
    h = dict(HEADERS)
    if referer:
        h["Referer"] = referer
    try:
        r = requests.get(url, headers=h, timeout=timeout, allow_redirects=True)
        return r.status_code, r.headers.get("content-type", ""), r.text, ""
    except Exception as e:
        return 0, "", "", f"{type(e).__name__}:{str(e)[:70]}"


def looks_feed(status, ct, body):
    if status != 200:
        return False
    head = body[:4000]
    if ("xml" in ct) or ("json" in ct):
        return bool(ITEM_RE.search(head)) or body.lstrip().startswith(("[", "{"))
    # 有些站 content-type 写错，但仍返回 xml
    if head.lstrip().startswith("<?xml") and ITEM_RE.search(body[:20000]):
        return True
    return False


def discover_links(base, body):
    """从首页 HTML 抽 alternate feed 链接"""
    cands = []
    for tag in LINK_RE.findall(body):
        m = HREF_RE.search(tag)
        if m:
            cands.append(urljoin(base, m.group(1)))
    return cands[:4]


def work(x):
    host = x["host"]
    base = x.get("base") or f"https://{host}/"
    old = x.get("feed_url")
    res = {"host": host, "old_status": x.get("last_probe_status"),
           "old_feed": old, "tries": [], "jina_tries": [],
           "new_feed": None, "kind": None, "note": ""}

    # 1) 先拿首页，判出口是否可达 + 抽 alternate 链接
    st, ct, body, err = get(base)
    res["tries"].append({"u": base, "s": st, "err": err})
    if st == 0:
        res["kind"] = "outbound_fail"
        res["note"] = err
        return res
    cands = discover_links(base, body) if st == 200 else []

    # 2) 原 feed 若是路径失效，先按字典补
    for p in PATHS:
        cands.append(urljoin(base, p))
    cands = list(dict.fromkeys(cands))[:16]

    for u in cands:
        st2, ct2, b2, err2 = get(u, referer=base)
        ok = looks_feed(st2, ct2, b2)
        res["tries"].append({"u": u, "s": st2, "ok": ok, "n": len(b2 or "")})
        if ok:
            kind = "json_api" if "json" in ct2 else ("sitemap" if "sitemap" in u else "feed")
            res["new_feed"] = u
            res["kind"] = kind
            return res
        if st2 == 403:
            res["kind"] = "blocked_403"
        elif st2 == 0 and not res["kind"]:
            res["kind"] = res["kind"] or "partial_timeout"

    # 3) 直连全灭：走 Jina 代理再试（绕 WAF / 地域封锁）
    if res["kind"] in ("blocked_403", "outbound_fail", "partial_timeout"):
        jtries = [old] if old else []
        jtries += [urljoin(base, p) for p in ("/feed", "/rss.xml")]
        jtries = [u for u in dict.fromkeys(jtries) if u][:3]
        for u in jtries:
            st3, ct3, b3, err3 = jina_get(u)
            body_ok = st3 == 200 and len(b3 or "") > 300
            res["jina_tries"].append({
                "u": u, "s": st3, "len": len(b3 or ""),
                "head": (b3 or "")[:160].replace("\n", " "),
                "xmlish": bool(("<item" in (b3 or "")) or ("<entry" in (b3 or ""))),
            })
            if body_ok and res["jina_tries"][-1]["xmlish"]:
                res["new_feed"] = "jina:" + u
                res["kind"] = "jina_feed"
                return res
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="", help="只处理这些状态码，逗号分隔，如 404,403")
    a = ap.parse_args()

    srcs = json.load(open(TARGETS, encoding="utf-8"))
    bad = {"404", "403", "401", "402", "405", "-1", "429", "500", "410", "301", "307", "421"}
    todo = [x for x in srcs if str(x.get("last_probe_status")) in bad]
    if a.only:
        codes = set(a.only.split(","))
        todo = [x for x in todo if str(x.get("last_probe_status")) in codes]
    if a.limit:
        todo = todo[: a.limit]
    print(f"待探 {len(todo)} 个源", flush=True)

    out = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(24) as ex:
        for i, r in enumerate(ex.map(work, todo), 1):
            out.append(r)
            if i % 20 == 0:
                print(f"  {i}/{len(todo)}  elapsed={time.time()-t0:.0f}s "
                      f"复活={sum(1 for q in out if q['new_feed'])}", flush=True)

    fixed = [r for r in out if r["new_feed"]]
    print(json.dumps({
        "probed": len(out),
        "recovered": len(fixed),
        "by_kind": {k: sum(1 for r in out if r["kind"] == k) for k in
                    {r["kind"] for r in out if r["kind"]}},
        "secs": round(time.time() - t0, 1),
    }, ensure_ascii=False))

    json.dump({"probed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "results": out}, open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    fixed = [r for r in fixed if not str(r["new_feed"]).startswith("jina:")]
    print("feed_fixed(可用直连)", len(fixed))
    if a.apply and fixed:
        m = {r["host"]: r for r in fixed}
        for x in srcs:
            r = m.get(x["host"])
            if r:
                x["feed_url"] = r["new_feed"]
                x["last_probe_status"] = 200
                x["status"] = "active"
                x["recovered_at"] = time.strftime("%Y-%m-%d")
        json.dump(srcs, open(TARGETS, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        print(f"已回写 {len(m)} 个源到 {TARGETS}")


if __name__ == "__main__":
    main()
