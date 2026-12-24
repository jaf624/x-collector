import xml.etree.ElementTree as ET
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reddit 公开版块采集（无 token，走公开 .json 接口）。补 Discord 无法免登录取正文的缺口。
合规：只读公开版块列表与该版公开帖，不登录、不评论、不下载媒体；敏感类只留短线索。
产物并入 data/intel_feed.json，route=reddit。"""
import os, re, json, time, hashlib, datetime, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")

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


def fetch_text(url, timeout=20):
    """匿名 r.jina.ai 取原文（不带 key，带 key 会 402）；失败回直连。"""
    ua = "Mozilla/5.0 (compatible; intelhub-osint/1.0)"
    for u in ("https://r.jina.ai/" + url, url):
        try:
            r = urllib.request.Request(u, headers={"User-Agent": ua, "Accept": "*/*"})
            with urllib.request.urlopen(r, timeout=timeout) as f:
                t = f.read().decode("utf-8", "ignore")
            if "<entry" in t or "<item" in t or '"children"' in t:
                return t
        except Exception:
            continue
    return ""


def parse_rss(xml):
    """通用 RSS/Atom 解析 -> [(title, link, published, summary)]"""
    out = []
    if not xml:
        return out
    try:
        root = ET.fromstring(xml)
    except Exception:
        return out
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for e in root.iter():
        tag = e.tag.split("}")[-1]
        if tag not in ("entry", "item"):
            continue
        d = {}
        for c in e:
            k = c.tag.split("}")[-1]
            if k == "link":
                d.setdefault("link", c.get("href") or (c.text or ""))
            else:
                d[k] = (c.text or "").strip()
        out.append((d.get("title", ""), d.get("link", ""), d.get("published") or d.get("updated") or d.get("pubDate", ""), d.get("summary") or d.get("content") or d.get("description", "")))
    return out


def get(url, timeout=25, jina_fallback=True):
    """直连 -> 免费公共反代(codetabs/allorigins/corsproxy) -> jina。任一返回合法 JSON 即止。"""
    import os
    ua="Mozilla/5.0 (compatible; intelhub-osint/1.0)"
    cands=[url,
           "https://api.codetabs.com/v1/proxy?quest=" + urllib.parse.quote(url, safe=""),
           "https://api.allorigins.win/raw?url=" + urllib.parse.quote(url, safe=""),
           "https://corsproxy.io/?" + urllib.parse.quote(url, safe="")]
    key=os.environ.get("JINA_KEY","").strip()
    errs=[]
    for i,u in enumerate(cands):
        try:
            h={"User-Agent":ua,"Accept":"application/json"}
            r=urllib.request.Request(u,headers=h)
            with urllib.request.urlopen(r,timeout=max(timeout,40)) as f:
                raw=f.read().decode("utf-8","ignore")
            a,b=raw.find("{"),raw.rfind("}")
            if a<0 or b<a: raise RuntimeError("no json")
            return json.loads(raw[a:b+1])
        except Exception as e:
            errs.append("%s:%s"%(i,str(e)[:40]))
    if jina_fallback and key:
        try:
            r=urllib.request.Request("https://r.jina.ai/"+url,headers={"User-Agent":ua,"Accept":"text/plain","Authorization":"Bearer "+key})
            with urllib.request.urlopen(r,timeout=45) as f: raw=f.read().decode("utf-8","ignore")
            a,b=raw.find("{"),raw.rfind("}")
            if a>=0 and b>a: return json.loads(raw[a:b+1])
        except Exception as e: errs.append("jina:%s"%str(e)[:40])
    raise RuntimeError("全部通道失败 "+" | ".join(errs))


def main():
    feed = json.load(open(FEED, encoding="utf-8")) if os.path.exists(FEED) else []
    seen = {x.get("url") for x in feed}
    n_new = 0
    for sub in SUBS:
        url = "https://www.reddit.com/r/%s/new.json?limit=60" % urllib.parse.quote(sub)
        try:
            d = get(url)
        except Exception as e:
            print("[rd] 版块失败", sub, e, flush=True)
            time.sleep(3)
            continue
        for ch in (d.get("data") or {}).get("children", []):
            p = ch.get("data") or {}
            title = (p.get("title") or "").strip()
            body = (p.get("selftext") or "").strip()
            if not title or p.get("over_18"):
                continue
            text = title + "\n" + body
            blob = text.lower()
            cat, sens = "其他", False
            for c, kws in CATS.items():
                if any(k in blob for k in kws):
                    cat = c
                    sens = c in SENSITIVE
                    break
            if cat == "其他":
                continue
            link = "https://www.reddit.com" + (p.get("permalink") or "")
            if not p.get("permalink") or link in seen:
                continue
            ts = datetime.datetime.utcfromtimestamp(int(p.get("created_utc") or 0)).isoformat(timespec="seconds")
            item = {
                "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                "title": ("【线索】" if sens else "") + re.sub(r"\s+", " ", title)[:80],
                "url": link, "source": "Reddit r/" + sub, "lang": "en",
                "cat": cat, "route": "reddit", "body_from": "lead" if sens else "full",
                "quality_score": min(48, 24 + min(int((p.get("score") or 0) / 40), 20)) if not sens else 30,
                "usable": not sens, "needs_deepdive": sens,
                "published": ts, "date_inferred": False,
                "fetched_at": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
                "summary": re.sub(r"\s+", " ", text)[:240],
                "content": text[:1500] if not sens else text[:200],
            }
            feed.append(item)
            seen.add(link)
            n_new += 1
        time.sleep(2.5)

    feed.sort(key=lambda x: str(x.get("published") or ""), reverse=True)
    feed = feed[:800]
    json.dump(feed, open(FEED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[rd] 新增 %d 条，feed 现有 %d 条" % (n_new, len(feed)))


if __name__ == "__main__":
    main()
