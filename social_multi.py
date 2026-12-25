# -*- coding: utf-8 -*-
"""非 Telegram 群组线：Lemmy 联邦社区 + Bluesky + HN（实测可用通道）。

为什么做这个：群组线原来只有 93 个 Telegram 频道，已证实是封闭小圈层（全库抽 t.me 引用
只得 7 个且已全收），必须扩到别的平台。Actions 境外出口实测（probe_social）：
  Lemmy 四个实例全通（lemmy.ml / lemmygrad.ml / hexbear.net / lemmy.world）
  Bluesky 换 api.bsky.app 通（public.api.bsky.app 会 403）
  Reddit 四种取法全死（json 403 Blocked / rss 404 / jina 403）—— 不再尝试
  Discord 发现接口 401（需登录）—— 不再尝试

产物 out/social_msgs_0.json，rows 带 route：
  lemmy    群组型（联邦社区，帖子+评论，最接近"群内动态"）
  bsky     短动态
  hn       技术圈涉华讨论

用法: social_multi.py <输出路径> [--per 20]
"""
import json, os, sys, time, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Safari/537.36")

LEMMY = ["https://lemmy.ml", "https://lemmygrad.ml", "https://hexbear.net", "https://lemmy.world",
         "https://beehaw.org", "https://sh.itjust.works", "https://lemmy.ca", "https://fedia.io",
         "https://lemmy.dbzer0.com"]
LEMMY_Q = ["china", "chinese", "taiwan", "hong kong", "xinjiang", "uyghur", "tibet", "ccp",
           "pla", "sino", "huawei", "semiconductor china"]
BSKY_Q = ["china", "chinese taiwan", "hong kong", "xinjiang", "uyghur", "tibet",
          "china chip", "pla navy", "china leaked"]
HN_Q = ["china", "chinese", "taiwan", "huawei", "uyghur", "semiconductor"]


def get(url, timeout=25):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read().decode("utf-8", "ignore"))


def strip_md(t):
    import re
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t or "")
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def do_lemmy(per=25):
    rows = []
    for inst in LEMMY:
        for q in LEMMY_Q:
            u = "%s/api/v3/search?q=%s&type_=Posts&sort=New&limit=%d" % (
                inst, urllib.parse.quote(q), per)
            try:
                d = get(u)
            except Exception:
                continue
            for p in d.get("posts") or []:
                po = p.get("post") or {}
                body = strip_md(po.get("body") or "")
                title = (po.get("name") or "").strip()
                if not title:
                    continue
                rows.append({
                    "url": po.get("ap_id") or po.get("url") or "",
                    "title": title[:160],
                    "source": "Lemmy@%s" % inst.split("//")[1],
                    "published": (po.get("published") or "")[:19],
                    "content": body[:4000] or title,
                    "summary": body[:200],
                    "image_url": po.get("thumbnail_url") or "",
                    "route": "lemmy",
                    "lang": "en",
                    "community": ((p.get("community") or {}).get("name") or ""),
                    "score": po.get("score") or 0,
                    "comments": po.get("comments") or 0,
                    "term": q,
                })
            time.sleep(0.25)
    return rows


def do_bsky(per=25):
    rows = []
    for q in BSKY_Q:
        u = ("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=%s&limit=%d&sort=latest"
             % (urllib.parse.quote(q), per))
        try:
            d = get(u)
        except Exception:
            continue
        for p in d.get("posts") or []:
            rec = p.get("record") or {}
            text = strip_md(rec.get("text") or "")
            if len(text) < 40:
                continue
            uri = p.get("uri") or ""
            handle = (((p.get("author") or {}).get("handle")) or "")
            rkey = uri.rsplit("/", 1)[-1] if uri else ""
            rows.append({
                "url": ("https://bsky.app/profile/%s/post/%s" % (handle, rkey)) if handle and rkey else uri,
                "title": text[:110],
                "source": "Bluesky@%s" % handle,
                "published": (rec.get("createdAt") or "")[:19],
                "content": text[:4000],
                "summary": text[:200],
                "image_url": "",
                "route": "bsky",
                "lang": "en",
                "term": q,
            })
        time.sleep(0.25)
    return rows


def do_hn(per=30):
    rows = []
    for q in HN_Q:
        u = ("https://hn.algolia.com/api/v1/search_by_date?query=%s&tags=story&hitsPerPage=%d"
             % (urllib.parse.quote(q), per))
        try:
            d = get(u)
        except Exception:
            continue
        for h in d.get("hits") or []:
            title = (h.get("title") or "").strip()
            if not title:
                continue
            txt = strip_md(h.get("story_text") or "")
            rows.append({
                "url": h.get("url") or ("https://news.ycombinator.com/item?id=%s" % h.get("objectID")),
                "title": title[:160],
                "source": "HackerNews",
                "published": (h.get("created_at") or "")[:19],
                "content": (txt or title)[:4000],
                "summary": txt[:200],
                "image_url": "",
                "route": "hn",
                "lang": "en",
                "points": h.get("points") or 0,
                "comments": h.get("num_comments") or 0,
                "term": q,
            })
        time.sleep(0.2)
    return rows


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/social_msgs_0.json"
    per = 15
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    all_rows, stats, fails = [], {}, []
    for name, fn in (("lemmy", do_lemmy), ("bsky", do_bsky), ("hn", do_hn)):
        try:
            rs = fn(per * 2 if name != "hn" else per)
        except Exception as e:
            rs = []
            fails.append((name, str(e)[:60]))
        stats[name] = len(rs)
        all_rows += rs
        print("%-6s %d 条" % (name, len(rs)))
    # 去重（同 url）+ 过滤
    seen, uniq = set(), []
    for r in all_rows:
        if not r["url"] or r["url"] in seen:
            continue
        seen.add(r["url"])
        if len(r["title"]) < 8:
            continue
        uniq.append(r)
    os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
    json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "stats": {"by_route": stats, "raw": len(all_rows), "uniq": len(uniq)},
               "fails": fails, "rows": uniq},
              open(outp, "w", encoding="utf-8"), ensure_ascii=False)
    print("合计 raw=%d 去重=%d -> %s" % (len(all_rows), len(uniq), outp))


if __name__ == "__main__":
    main()
