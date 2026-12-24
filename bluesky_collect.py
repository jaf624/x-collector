#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bluesky 公开贴采集（无需登录、无 token，走 public.api.bsky.app）。
合规：只读公开搜索接口，不涉及私信、不加关注、不下载媒体；敏感类只留短线索。
产物并入 data/intel_feed.json，route=bluesky。"""
import os, re, json, time, html, hashlib, datetime, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")
API = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"

QUERIES = [
    "中国 抗议", "中国 维权", "中共", "台湾 独立", "香港 抗争", "新疆 维吾尔", "西藏 达赖",
    "南海 军演", "台海 冲突", "中国 芯片 出口管制", "中国 制裁", "海外华人 示威",
    "中国 泄密 内部文件", "中国 深度伪造", "中国 走私", "中国 洗钱 加密货币",
    "China protest", "China dissident", "Xinjiang Uyghur", "Tibet Dalai", "Taiwan strait",
    "CCP leak", "China sanctions chips", "Chinese diaspora rally",
]
CATS = {
    "政治": ("中共", "抗议", "维权", "dissident", "protest", "CCP"),
    "分裂": ("台湾", "西藏", "新疆", "达赖", "维吾尔", "独立", "Tibet", "Taiwan", "Xinjiang"),
    "军事": ("军演", "南海", "台海", "冲突", "military", "strait"),
    "科技": ("芯片", "出口管制", "制裁", "chip", "sanction"),
    "经济": ("洗钱", "走私", "加密货币", "sanction", "money"),
    "社会": ("示威", "rally", "罢工", "抗议"),
}
SENSITIVE = {"分裂", "军事"}


def get(url, timeout=25, jina_fallback=True):
    """直连优先；被墙(403/429)时走 r.jina.ai 境外代理取原始 JSON 文本。"""
    import os
    hdr = {"User-Agent": "Mozilla/5.0 (compatible; intelhub-osint/1.0)", "Accept": "application/json"}
    try:
        r = urllib.request.Request(url, headers=hdr)
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return json.loads(f.read().decode("utf-8", "ignore"))
    except Exception as e:
        if not jina_fallback:
            raise
        key = os.environ.get("JINA_KEY", "").strip()
        h2 = {"User-Agent": hdr["User-Agent"], "Accept": "text/plain"}
        if key:
            h2["Authorization"] = "Bearer " + key
        r2 = urllib.request.Request("https://r.jina.ai/" + url, headers=h2)
        with urllib.request.urlopen(r2, timeout=max(timeout, 45)) as f:
            txt = f.read().decode("utf-8", "ignore")
        i, j = txt.find("{"), txt.rfind("}")
        if i < 0 or j < i:
            raise RuntimeError("jina 无 JSON 载荷: %s" % str(e)[:60])
        return json.loads(txt[i:j + 1])


def cjk(t):
    return len(re.findall(r"[\u4e00-\u9fa5]", t)) / max(len(t), 1)


def main():
    feed = json.load(open(FEED, encoding="utf-8")) if os.path.exists(FEED) else []
    seen = {x.get("url") for x in feed}
    n_new = 0
    for q in QUERIES:
        url = API + "?" + urllib.parse.urlencode({"q": q, "limit": 50, "sort": "latest"})
        try:
            d = get(url)
        except Exception as e:
            print("[bsky] 查询失败", q, e, flush=True)
            time.sleep(2)
            continue
        for p in d.get("posts", []):
            rec = p.get("record") or {}
            text = (rec.get("text") or "").strip()
            if len(text) < 40:
                continue
            if cjk(text) < 0.15 and "china" not in text.lower():
                continue
            uri = p.get("uri") or ""
            rk = uri.rsplit("/", 1)[-1]
            handle = (p.get("author") or {}).get("handle") or ""
            link = "https://bsky.app/profile/%s/post/%s" % (handle, rk) if handle else uri
            if link in seen:
                continue
            cat, sens = "其他", False
            for c, kws in CATS.items():
                if any(k.lower() in text.lower() for k in kws):
                    cat = c
                    sens = c in SENSITIVE
                    break
            item = {
                "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                "title": ("【线索】" if sens else "") + re.sub(r"\s+", " ", text)[:40],
                "url": link, "source": "Bluesky @" + handle, "lang": "zh" if cjk(text) > 0.3 else "en",
                "cat": cat, "route": "bluesky", "body_from": "lead" if sens else "full",
                "quality_score": min(46, 20 + int(200 * cjk(text))) if not sens else 28,
                "usable": not sens, "needs_deepdive": sens,
                "published": (rec.get("createdAt") or "")[:19] or datetime.datetime.utcnow().isoformat(timespec="seconds"),
                "date_inferred": False,
                "fetched_at": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
                "summary": re.sub(r"\s+", " ", text)[:240],
                "content": text[:1500] if not sens else text[:200],
            }
            feed.append(item)
            seen.add(link)
            n_new += 1
        time.sleep(1.2)

    feed.sort(key=lambda x: str(x.get("published") or ""), reverse=True)
    feed = feed[:800]
    json.dump(feed, open(FEED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[bsky] 新增 %d 条，feed 现有 %d 条" % (n_new, len(feed)))


if __name__ == "__main__":
    main()
