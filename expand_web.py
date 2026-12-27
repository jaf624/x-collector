#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web 源主题扩源器（零 key、零额度）

思路：与其逐个站猜 feed 路径，不如反过来问"谁报道过我关心的主题"。
GDelt DOC 2.0 免费公开、全球媒体覆盖、15 分钟更新，返回文章的 domain 字段，
天然就是"报道过该主题的站"。用主题词表扫一遍，得到几十到几百个全新域名，
再逐站探测 RSS，能解析出条目的才算真源。

产出 data/expand_web.json：{domain: {feed, hits, topics[], ok}}
运行环境必须是能出网的（GitHub Actions），本机 VM 只通 GitHub。
"""
import os, re, json, time, socket, datetime, urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
SRC = os.path.join(ROOT, "crawl", "sources.json")
OUT = os.path.join(DATA, "expand_web.json")
socket.setdefaulttimeout(25)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
SLEEP = 5.5           # GDelt 硬限速：1 次 / 5 秒
MAXREC = 250
WORKERS = 16

# 主题词表：全部为中性情报题材，不用带立场的表述
TOPICS = [
    ("export_control",   "export control"),
    ("rare_earth",       "rare earth"),
    ("critical_minerals","critical minerals"),
    ("semiconductor",    "semiconductor export"),
    ("chip_ban",         "chip ban"),
    ("sanctions",        "sanctions"),
    ("mil_exercise",     "military exercise"),
    ("defense_contract", "defense contract"),
    ("arms_transfer",    "arms sale"),
    ("cyber_espionage",  "cyber espionage"),
    ("infra_attack",     "critical infrastructure attack"),
    ("drone_war",        "drone strike"),
    ("hypersonic",       "hypersonic missile"),
    ("maritime",         "maritime security"),
    ("south_china_sea",  "South China Sea"),
    ("taiwan_strait",    "Taiwan Strait"),
    ("nuclear",          "nuclear program"),
    ("iaea",             "IAEA inspection"),
    ("intel_report",     "intelligence assessment"),
    ("coup",             "coup attempt"),
    ("protest",          "mass protest"),
    ("terror",           "terror plot"),
    ("migration",        "border crisis"),
    ("energy_security",  "energy security"),
    ("lng",              "LNG terminal"),
    ("grain",            "grain export"),
    ("supply_chain",     "supply chain"),
    ("chokepoint",       "shipping chokepoint"),
    ("belt_road",        "Belt and Road"),
    ("debt",             "sovereign debt"),
    ("currency",         "currency devaluation"),
    ("disinfo",          "disinformation campaign"),
    ("election",         "election interference"),
    ("data_leak",        "data breach"),
    ("ransomware",       "ransomware attack"),
    ("space_mil",        "military satellite"),
    ("hypersonic_test",  "missile test"),
    ("wargame",          "war game"),
    ("border_tension",   "border tension"),
    ("coup_belt",        "junta military"),
]

FEED_PATHS = ["/feed", "/feed/", "/rss", "/rss.xml", "/feed.xml", "/atom.xml",
              "/index.xml", "/rss/", "/feeds/posts/default", "/?feed=rss2"]


def http(url, timeout=20, limit=400000):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit).decode("utf-8", "ignore")


def gdelt(q):
    """返回该查询命中的域名列表"""
    params = urllib.parse.urlencode({
        "query": q, "mode": "artlist", "maxrecords": MAXREC,
        "format": "json", "timespan": "7d", "sort": "hybridrel",
    })
    url = "%s?%s" % (GDELT, params)
    for attempt in range(3):
        try:
            raw = http(url, timeout=45, limit=3000000)
            if not raw.strip().startswith("{"):
                time.sleep(SLEEP)
                continue
            d = json.loads(raw)
            arts = d.get("articles") or []
            doms = []
            for a in arts:
                d0 = (a.get("domain") or "").lower().strip()
                if not d0:
                    u = a.get("url") or ""
                    try:
                        d0 = urllib.parse.urlparse(u).netloc.lower()
                    except Exception:
                        d0 = ""
                d0 = d0.replace("www.", "").strip(".")
                if d0 and "." in d0:
                    doms.append(d0)
            return doms
        except Exception as e:
            if attempt == 2:
                print("  gdelt fail %s: %s" % (q[:30], e))
            time.sleep(SLEEP)
    return []



def news_rss(topic_q):
    """Google News + Bing News RSS 的 source 域名，返回 {domain}"""
    doms = set()
    q = urllib.parse.quote(topic_q)
    urls = [
        "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en" % q,
        "https://www.bing.com/news/search?q=%s&format=RSS" % q,
    ]
    for u in urls:
        try:
            body = http(u, timeout=25, limit=1500000)
        except Exception:
            continue
        # Google: <source url="https://site">；Bing: <link>https://site/...</link>
        for m in re.finditer(r'<source[^>]+url="(https?://[^"]+)"', body, re.I):
            d = urllib.parse.urlparse(m.group(1)).netloc.lower().replace("www.", "").strip(".")
            if d and "." in d:
                doms.add(d)
        for m in re.finditer(r"<link>(https?://[^<]+)</link>", body, re.I):
            d = urllib.parse.urlparse(m.group(1)).netloc.lower().replace("www.", "").strip(".")
            if d and "." in d and "bing.com" not in d and "google.com" not in d:
                doms.add(d)
    return doms


def looks_feed(x):
    head = x[:3000].lower()
    return ("<rss" in head or "<feed" in head or "<rdf" in head) and (
        "<item" in x.lower() or "<entry" in x.lower())


def discover_feed(domain):
    """返回 (feed_url, n_items) 或 (None, 0)"""
    cands = []
    # 1) 首页 <link rel=alternate>
    for scheme in ("https://", "http://"):
        try:
            html = http(scheme + domain, timeout=18, limit=300000)
            for m in re.finditer(r'<link[^>]+(?:type=["\']application/(?:rss|atom)\+xml["\'])[^>]*>', html, re.I):
                tag = m.group(0)
                h = re.search(r'href=["\']([^"\']+)', tag, re.I)
                if h:
                    u = urllib.parse.urljoin(scheme + domain, h.group(1))
                    if u not in cands:
                        cands.append(u)
            # 2) robots.txt 里的 sitemap 不当 feed，但记录是否可达
            break
        except Exception:
            continue
    for p in FEED_PATHS:
        u = "https://" + domain + p
        if u not in cands:
            cands.append(u)
    for u in cands[:10]:
        try:
            body = http(u, timeout=15, limit=400000)
        except Exception:
            continue
        if not looks_feed(body):
            continue
        n = len(re.findall(r"<item[\s>]", body, re.I)) + len(re.findall(r"<entry[\s>]", body, re.I))
        if n >= 2:
            return u, n
    return None, 0


def main():
    t0 = time.time()
    existing = set()
    try:
        for s in json.load(open(SRC, encoding="utf-8")):
            h = (s.get("host") or "").lower().replace("www.", "")
            if h:
                existing.add(h)
    except Exception as e:
        print("读 sources.json 失败:", e)
    print("已有域名 %d，开始 GDelt 主题扫描（%d 个主题）" % (len(existing), len(TOPICS)))

    dom_topics = {}
    per_topic = {}
    for i, (tag, q) in enumerate(TOPICS, 1):
        doms = gdelt(q) if os.environ.get("ENABLE_GDELT") == "1" else []
        same = news_rss(q)
        got = set(doms) | same
        per_topic[tag] = {"gdelt": len(doms), "news": len(same)}
        for d in got:
            dom_topics.setdefault(d, set()).add(tag)
        print("  [%02d/%d] %-18s gdelt %3d + news %3d = %4d 域名，累计 %5d"
              % (i, len(TOPICS), tag, len(doms), len(same), len(got), len(dom_topics)))
        time.sleep(2.0)

    # 过滤：已存在 / 明显非内容站
    DROP = ("facebook.com", "twitter.com", "x.com", "youtube.com", "instagram.com", "linkedin.com",
            "reddit.com", "t.me", "telegram.me", "tiktok.com", "pinterest.com", "threads.net",
            "google.com", "bing.com", "yahoo.com", "msn.com", "apple.com", "amazon.com",
            "archive.org", "wikipedia.org", "blogspot.com", "wordpress.com", "medium.com",
            "feedburner.com", "feedproxy.google.com", "rss.app", "feeds.feedburner.com")
    cand = {d: t for d, t in dom_topics.items()
            if d not in existing and not any(d == x or d.endswith("." + x) for x in DROP)}
    print("过滤后待探测域名 %d（已剔除库内 %d、平台/聚合 %d）"
          % (len(cand), len(dom_topics) - len(cand), len(dom_topics) - len(cand) - len(cand)))

    # 探测 RSS
    result = {}
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(discover_feed, d): d for d in cand}
        for f in as_completed(futs):
            d = futs[f]
            done += 1
            try:
                feed, n = f.result()
            except Exception:
                feed, n = None, 0
            if feed:
                result[d] = {"feed": feed, "items": n, "hits": len(cand[d]),
                             "topics": sorted(cand[d])}
            if done % 100 == 0:
                print("  探测 %d/%d，已确认源 %d" % (done, len(cand), len(result)))

    out = {
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "topics": {t: per_topic[t] for t, _ in TOPICS},
        "domains_seen": len(dom_topics),
        "domains_probed": len(cand),
        "feeds_found": len(result),
        "elapsed_sec": round(time.time() - t0, 1),
        "feeds": result,
    }
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n完成：扫到域名 %d，探测 %d，确认可解析 RSS 的新源 %d，耗时 %.0f 秒"
          % (len(dom_topics), len(cand), len(result), time.time() - t0))
    print("结果写入", OUT)


if __name__ == "__main__":
    main()
