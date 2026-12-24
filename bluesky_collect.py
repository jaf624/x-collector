#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""去中心化社交采集（Bluesky API 与 Actions 出口被 403，改走 Mastodon 实例 hashtag RSS）。
合规：只读公开 hashtag 时间线 RSS，不登录、不加关注、不下载媒体；敏感类只留短线索。
产物并入 data/intel_feed.json，route=mastodon。"""
import os, re, json, time, hashlib, datetime, urllib.request, urllib.parse
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")
MAX_FEED = int(os.environ.get("INTEL_MAX_FEED") or 2000)

INSTANCES = ["mastodon.social", "mstdn.social", "mas.to", "mastodon.online", "mstdn.jp", "fosstodon.org"]
TAGS = ["China", "CCP", "Taiwan", "HongKong", "Xinjiang", "Tibet", "Uyghur", "Chinese"]
CATS = {
    "政治": ("中共", "抗议", "维权", "dissident", "protest", "ccp", "censor"),
    "分裂": ("台湾", "西藏", "新疆", "达赖", "维吾尔", "独立", "tibet", "taiwan", "xinjiang", "uyghur"),
    "军事": ("军演", "南海", "台海", "冲突", "military", "strait", "navy"),
    "科技": ("芯片", "出口管制", "制裁", "chip", "sanction", "semiconductor"),
    "经济": ("洗钱", "走私", "加密货币", "tariff", "economy"),
    "社会": ("示威", "rally", "罢工", "protest"),
}
SENSITIVE = {"分裂", "军事"}
CN_HINT = ("china", "chinese", "ccp", "中共", "中国", "中华", "台湾", "taiwan", "香港", "hong kong",
           "新疆", "xinjiang", "西藏", "tibet", "维吾尔", "uyghur", "南海", "台海", "华人", "diaspora",
           "xi jinping", "beijing", "shanghai", "华为", "huawei")
UA = "Mozilla/5.0 (compatible; intelhub-osint/1.0)"


def fetch_text(url, timeout=20):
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
            return datetime.datetime.strptime(ts.strip(), fmt).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        except Exception:
            continue
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


def cjk(t):
    return len(re.findall(r"[\u4e00-\u9fa5]", t)) / max(len(t), 1)


def main():
    feed = json.load(open(FEED, encoding="utf-8")) if os.path.exists(FEED) else []
    seen = {x.get("url") for x in feed}
    n_new = 0
    for inst in INSTANCES:
        for tag in TAGS:
            rows = parse_rss(fetch_text("https://%s/tags/%s.rss" % (inst, tag)))
            got = 0
            for title, link, pub, body in rows:
                text = re.sub(r"<[^>]+>", " ", body or "")
                text = re.sub(r"\s+", " ", text).strip()
                if len(text) < 40 or not link or link in seen:
                    continue
                cat, sens = "其他", False
                for c, kws in CATS.items():
                    if any(k.lower() in text.lower() for k in kws):
                        cat, sens = c, c in SENSITIVE
                        break
                if not any(k in text.lower() for k in CN_HINT):
                    continue
                if cat == "其他" and len(text) < 80:
                    continue
                item = {
                    "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                    "title": ("【线索】" if sens else "") + (text[:40] or title[:40]).replace("&nbsp;", " "),
                    "url": link, "source": "Mastodon@%s #%s" % (inst, tag),
                    "lang": "zh" if cjk(text) > 0.3 else "en",
                    "cat": cat, "route": "mastodon", "body_from": "lead" if sens else "full",
                    "quality_score": 28 if sens else min(44, 20 + int(120 * cjk(text))),
                    "usable": not sens, "needs_deepdive": sens,
                    "published": iso(pub) if pub else datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S"),
                    "date_inferred": False,
                    "fetched_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "summary": text[:240],
                    "content": text[:1500] if not sens else text[:200],
                }
                feed.append(item); seen.add(link); n_new += 1; got += 1
            print("[masto] %s #%s +%d" % (inst, tag, got), flush=True)
            time.sleep(0.8)

    feed.sort(key=lambda x: str(x.get("published") or ""), reverse=True)
    feed = feed[:MAX_FEED]
    json.dump(feed, open(FEED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[masto] 新增 %d 条，feed 现有 %d 条" % (n_new, len(feed)))


if __name__ == "__main__":
    main()
