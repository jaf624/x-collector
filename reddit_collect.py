#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reddit 公开版块采集（改走 RSS：www.reddit.com/r/X/new/.rss，经匿名 r.jina.ai 取，绕 Actions 出口 403）。
合规：只读公开版块 RSS，不登录、不评论、不下载媒体；敏感类只留短线索。
产物并入 data/intel_feed.json，route=reddit。"""
import os, re, json, time, hashlib, datetime, urllib.request, urllib.parse
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")
MAX_FEED = int(os.environ.get("INTEL_MAX_FEED") or 2000)

SUBS = [
    "China", "China_irl", "Sino", "ChineseLanguage", "HongKong", "Taiwan", "Taiwanese",
    "Xinjiang", "Tibet", "geopolitics", "worldnews", "LessCredibleDefence",
    "CredibleDefense", "Chinesepolitics", "CCP", "china_news", "AsiaNews", "Chinabusiness",
    "CyberSecurity", "netsec",
]
CATS = {
    "政治": ("ccp", "communist", "protest", "dissident", "censor", "政治", "抗议"),
    "分裂": ("taiwan", "tibet", "xinjiang", "uyghur", "independence", "dalai", "台独", "藏独", "疆独"),
    "军事": ("military", "navy", "drill", "missile", "南海", "台海", "plaa"),
    "科技": ("chip", "semiconductor", "export control", "sanction", "ai ", "芯片"),
    "经济": ("economy", "trade", "tariff", "yuan", "stock", "经济"),
    "网络": ("hack", "ransomware", "breach", "cyber", "漏洞", "攻击"),
}
SENSITIVE = {"分裂", "军事"}
UA = "Mozilla/5.0 (compatible; intelhub-osint/1.0)"


def fetch_text(url, timeout=20):
    """匿名 r.jina.ai 优先（带 key 会 402），失败再直连。"""
    for u in ("https://r.jina.ai/" + url, url):
        try:
            r = urllib.request.Request(u, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(r, timeout=timeout) as f:
                t = f.read().decode("utf-8", "ignore")
            if "<entry" in t or "<item" in t:
                return t
        except Exception:
            continue
    return ""


def parse_rss(xml):
    out = []
    if not xml:
        return out
    i = xml.find("<")
    if i > 0:
        xml = xml[i:]
    try:
        root = ET.fromstring(xml)
    except Exception:
        return out
    for e in root.iter():
        if e.tag.split("}")[-1] not in ("entry", "item"):
            continue
        d = {}
        for c in e:
            k = c.tag.split("}")[-1]
            if k == "link":
                d.setdefault("link", c.get("href") or (c.text or ""))
            else:
                d[k] = (c.text or "").strip()
        out.append((d.get("title", ""), d.get("link", ""),
                    d.get("published") or d.get("updated") or d.get("pubDate", ""),
                    d.get("content") or d.get("summary") or d.get("description", "")))
    return out


def iso(ts):
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            d = datetime.datetime.strptime(ts.strip(), fmt)
            return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            continue
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


def main():
    feed = json.load(open(FEED, encoding="utf-8")) if os.path.exists(FEED) else []
    seen = {x.get("url") for x in feed}
    n_new = 0
    for sub in SUBS:
        xml = fetch_text("https://www.reddit.com/r/%s/new/.rss" % urllib.parse.quote(sub))
        rows = parse_rss(xml)
        if not rows:
            print("[rd] 版块无数据", sub, flush=True)
            time.sleep(2)
            continue
        got = 0
        for title, link, pub, body in rows:
            title = re.sub(r"\s+", " ", title or "").strip()
            if not title or not link:
                continue
            text = title + "\n" + re.sub(r"<[^>]+>", " ", body or "")
            blob = text.lower()
            cat, sens = "其他", False
            for c, kws in CATS.items():
                if any(k in blob for k in kws):
                    cat, sens = c, c in SENSITIVE
                    break
            if cat == "其他" or link in seen:
                continue
            item = {
                "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                "title": ("【线索】" if sens else "") + title[:80],
                "url": link, "source": "Reddit r/" + sub, "lang": "en",
                "cat": cat, "route": "reddit", "body_from": "lead" if sens else "full",
                "quality_score": 30 if sens else 36,
                "usable": not sens, "needs_deepdive": sens,
                "published": iso(pub), "date_inferred": False,
                "fetched_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "summary": re.sub(r"\s+", " ", text)[:240],
                "content": text[:1500] if not sens else text[:200],
            }
            feed.append(item); seen.add(link); n_new += 1; got += 1
        print("[rd] %s +%d" % (sub, got), flush=True)
        time.sleep(1.2)

    feed.sort(key=lambda x: str(x.get("published") or ""), reverse=True)
    feed = feed[:MAX_FEED]
    json.dump(feed, open(FEED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[rd] 新增 %d 条，feed 现有 %d 条" % (n_new, len(feed)))


if __name__ == "__main__":
    main()
