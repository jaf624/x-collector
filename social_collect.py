# -*- coding: utf-8 -*-
"""② Bluesky + Reddit 采集器（境外节点跑，全部公开接口，不需账号）
   输出结构与 crawl_shard 一致：{shard, generated_at, stats, per_host, rows}
"""
import os
import json
import re
import urllib.parse
import urllib.request
import datetime
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (compatible; IntelHub/1.0)"
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(OUT_DIR, exist_ok=True)
NOW = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
ERRS = []


def get(url, timeout=20, headers=None):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")


# ---------------- Bluesky ----------------
BSKY_Q = ["中国 维权", "新疆 维吾尔", "香港 抗议", "台湾 选举", "中国 芯片 出口管制",
          "中国 稀土 供应链", "中国 内部 文件 爆料", "中国 抗议 声援",
          "China Uyghur", "China Hong Kong protest", "China chip export control",
          "China rare earth", "China leak document", "China dissent"]


def bsky_one(q):
    rows = []
    try:
        u = ("https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=%s&limit=30&sort=latest"
             % urllib.parse.quote(q))
        d = json.loads(get(u, 25))
    except Exception as e:
        print("BSKY FAIL", q, str(e)[:80]); ERRS.append("bsky|"+q+"|"+str(e)[:70])
        return rows
    for p in d.get("posts", []) or []:
        try:
            text = ((p.get("record") or {}).get("text") or "").strip()
            if len(text) < 30:
                continue
            hd = (p.get("author") or {}).get("handle") or ""
            rk = (p.get("uri") or "").rsplit("/", 1)[-1]
            rows.append({
                "title": text.replace("\n", " ")[:60],
                "url": "https://bsky.app/profile/%s/post/%s" % (hd, rk),
                "published": ((p.get("record") or {}).get("createdAt") or NOW)[:19].replace("T", " "),
                "summary": text[:160],
                "source": "Bluesky @%s" % hd,
                "host": "bsky.app",
                "image": "",
                "body": text[:1500],
                "body_len": len(text),
                "facts": [], "fact_n": 0,
                "topic_raw": q, "topic_n": 1,
            })
        except Exception:
            continue
    return rows


def collect_bsky():
    rows, seen = [], set()
    with ThreadPoolExecutor(max_workers=5) as ex:
        for part in ex.map(bsky_one, BSKY_Q):
            for r in part:
                if r["url"] not in seen:
                    seen.add(r["url"])
                    rows.append(r)
    return rows


# ---------------- Reddit ----------------
REDDIT_SUBS = ["China", "China_irl", "real_China_irl", "HongKong", "Taiwan",
               "geopolitics", "worldnews", "ChinaEconomics"]
JINA = os.environ.get("JINA_KEY", "").strip()


def reddit_one(sub):
    rows = []
    urls = ["https://www.reddit.com/r/%s/hot.json?limit=30" % sub]
    if JINA:
        urls.insert(0, "https://r.jina.ai/https://www.reddit.com/r/%s/hot.json?limit=30" % sub)
    d = None
    for u in urls:
        try:
            hd = {"x-respond-with": "json"}
            if JINA and "jina.ai" in u:
                hd["Authorization"] = "Bearer " + JINA
            txt = get(u, 25, hd)
            d = json.loads(txt[txt.find("{"):])
            break
        except Exception as e:
            print("REDDIT FAIL", sub, str(e)[:70]); ERRS.append("reddit|"+sub+"|"+str(e)[:70])
    if not d:
        return rows
    for c in ((d.get("data") or {}).get("children") or []):
        x = c.get("data") or {}
        if x.get("stickied") or not x.get("title"):
            continue
        txt = (x.get("selftext") or "").strip()
        rows.append({
            "title": x.get("title")[:120],
            "url": "https://www.reddit.com" + (x.get("permalink") or ""),
            "published": datetime.datetime.utcfromtimestamp(x.get("created_utc") or 0).strftime("%Y-%m-%d %H:%M"),
            "summary": txt[:160],
            "source": "Reddit r/%s" % sub,
            "host": "reddit.com",
            "image": "",
            "body": (txt or x.get("title") or "")[:1500],
            "body_len": len(txt),
            "facts": [], "fact_n": 0,
            "topic_raw": sub, "topic_n": 1,
        })
    return rows


def collect_reddit():
    rows, seen = [], set()
    with ThreadPoolExecutor(max_workers=4) as ex:
        for part in ex.map(reddit_one, REDDIT_SUBS):
            for r in part:
                if r["url"] not in seen:
                    seen.add(r["url"])
                    rows.append(r)
    return rows


def dump(name, rows):
    per = {}
    for r in rows:
        per[r["host"]] = per.get(r["host"], 0) + 1
    d = {"shard": name, "generated_at": NOW,
         "stats": {"src_ok": len(per), "rows": len(rows), "errs": ERRS[:10]},
         "per_host": per, "rows": rows}
    p = os.path.join(OUT_DIR, name)
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print("WROTE", p, "rows", len(rows))


if __name__ == "__main__":
    try:
        dump("bsky_0.json", collect_bsky())
    except Exception as e:
        print("BSKY TOTAL FAIL", str(e)[:120])
    try:
        dump("reddit_0.json", collect_reddit())
    except Exception as e:
        print("REDDIT TOTAL FAIL", str(e)[:120])
