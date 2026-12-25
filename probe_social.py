# -*- coding: utf-8 -*-
"""非 Telegram 群组通道探测：一次测完所有候选，看哪些在 Actions 境外出口真能出数。

背景：群组线现在只有 93 个 Telegram 频道，已证实是封闭小圈层（全库抽 t.me 引用只得 7 个
且已全收），必须扩到别的平台。候选分三类：
  A 联邦化社区（Lemmy：公开 API、无需 key、涉华板块多）
  B 群组/版块（Reddit、Discord、Groups.io、Matrix 公共目录）
  C 短动态（Bluesky、Mastodon、HN）

顺带探 CIA Reading Room 在 archive.org 的集合标识（用户要求单开专用通道）。

产物: out/probe_social.json
"""
import json, os, sys, time, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Safari/537.36")
OUT = sys.argv[1] if len(sys.argv) > 1 else "out/probe_social.json"


def get(url, timeout=25, accept="application/json,*/*"):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return f.read(400000).decode("utf-8", "ignore")


def probe(name, fn):
    t0 = time.time()
    try:
        n, sample = fn()
        return {"name": name, "ok": n > 0, "rows": n, "sample": sample[:2],
                "ms": int((time.time() - t0) * 1000), "err": ""}
    except Exception as e:
        return {"name": name, "ok": False, "rows": 0, "sample": [],
                "ms": int((time.time() - t0) * 1000), "err": "%s:%s" % (type(e).__name__, str(e)[:70])}


# ---------- A 联邦化社区 Lemmy ----------
def lemmy(inst):
    def f():
        # 先按关键词搜帖，再取社区帖列表
        u = "%s/api/v3/search?q=china&type_=Posts&sort=New&limit=20" % inst
        d = json.loads(get(u))
        posts = d.get("posts") or []
        smp = []
        for p in posts[:2]:
            po = p.get("post") or {}
            smp.append({"title": (po.get("name") or "")[:70],
                        "url": po.get("ap_id") or po.get("url") or "",
                        "pub": (po.get("published") or "")[:19],
                        "body_len": len(po.get("body") or "")})
        return len(posts), smp
    return f


# ---------- B Reddit ----------
def reddit_json(sub):
    def f():
        u = "https://www.reddit.com/r/%s/new.json?limit=25" % sub
        d = json.loads(get(u))
        ch = ((d.get("data") or {}).get("children") or [])
        smp = [{"title": (c["data"].get("title") or "")[:70],
                "pub": c["data"].get("created_utc"),
                "selftext_len": len(c["data"].get("selftext") or "")} for c in ch[:2]]
        return len(ch), smp
    return f


def reddit_rss(sub):
    def f():
        u = "https://www.reddit.com/r/%s/new/.rss" % sub
        t = get(u, accept="application/rss+xml,*/*")
        n = t.count("<entry") + t.count("<item")
        return n, [{"len": len(t)}]
    return f


def reddit_jina(sub):
    def f():
        u = "https://r.jina.ai/https://www.reddit.com/r/%s/new/.rss" % sub
        t = get(u, accept="*/*")
        n = t.count("<entry") + t.count("<item")
        return n, [{"len": len(t), "head": t[:80]}]
    return f


# ---------- B Discord ----------
def discord_public():
    def f():
        # 公开服务器发现接口（无需登录的公开列表页）
        u = "https://discord.com/api/v9/discoverable-guilds?limit=20"
        d = json.loads(get(u))
        g = d.get("guilds") or []
        return len(g), [{"name": x.get("name", "")[:40]} for x in g[:2]]
    return f


def discord_topgg():
    def f():
        u = "https://discordbots.org/api/v1/tags"  # 仅探活
        d = json.loads(get(u))
        return len(d if isinstance(d, list) else []), [{"n": len(str(d))}]
    return f


# ---------- B Groups.io ----------
def groupsio(slug):
    def f():
        u = "https://groups.io/g/%s/feed/rss" % slug
        t = get(u, accept="application/rss+xml,*/*")
        n = t.count("<item")
        return n, [{"len": len(t)}]
    return f


# ---------- B Matrix 公共房间 ----------
def matrix_rooms():
    def f():
        u = "https://matrix.org/_matrix/client/v3/publicRooms?limit=30&include_all_networks=true"
        d = json.loads(get(u))
        rooms = (((d.get("chunk") or d.get("rooms")) or []))
        names = [x.get("name") or x.get("canonical_alias") or "" for x in rooms]
        cn = [n for n in names if any(k in n.lower() for k in ("china", "chinese", "hk", "taiwan", "uyghur"))]
        return len(rooms), [{"n": len(rooms), "cn_like": cn[:5]}]
    return f


# ---------- C Bluesky ----------
def bsky_search():
    def f():
        u = ("https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"
             "?q=china&limit=25&sort=latest")
        d = json.loads(get(u))
        posts = d.get("posts") or []
        return len(posts), [{"text": (p.get("record") or {}).get("text", "")[:60]} for p in posts[:2]]
    return f


def bsky_public_api_alt():
    def f():
        u = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=china&limit=10"
        d = json.loads(get(u))
        return len(d.get("posts") or []), [{"ok": 1}]
    return f


# ---------- C HN ----------
def hn():
    def f():
        u = "https://hn.algolia.com/api/v1/search_by_date?query=china&tags=story&hitsPerPage=30"
        d = json.loads(get(u))
        hits = d.get("hits") or []
        return len(hits), [{"title": (x.get("title") or "")[:60]} for x in hits[:2]]
    return f


# ---------- CIA Reading Room 集合探测 ----------
def ia_collection(coll):
    def f():
        q = "collection:%s" % coll
        u = ("https://archive.org/advancedsearch.php?q=%s&fl%%5B%%5D=identifier&fl%%5B%%5D=title"
             "&fl%%5B%%5D=date&rows=10&page=1&output=json" % urllib.parse.quote(q))
        d = json.loads(get(u))
        r = d.get("response") or {}
        docs = r.get("docs") or []
        return r.get("numFound", 0), [{"id": x.get("identifier", "")[:50],
                                       "title": (x.get("title") or "")[:60],
                                       "date": x.get("date", "")} for x in docs[:2]]
    return f


def ia_q(query):
    def f():
        u = ("https://archive.org/advancedsearch.php?q=%s&fl%%5B%%5D=identifier&fl%%5B%%5D=title"
             "&fl%%5B%%5D=date&rows=10&page=1&output=json" % urllib.parse.quote(query))
        d = json.loads(get(u))
        r = d.get("response") or {}
        docs = r.get("docs") or []
        return r.get("numFound", 0), [{"id": x.get("identifier", "")[:50],
                                       "title": (x.get("title") or "")[:60]} for x in docs[:2]]
    return f


TESTS = [
    # A Lemmy 联邦
    ("lemmy.ml", lemmy("https://lemmy.ml")),
    ("lemmygrad.ml", lemmy("https://lemmygrad.ml")),
    ("hexbear.net", lemmy("https://hexbear.net")),
    ("lemmy.world", lemmy("https://lemmy.world")),
    # B Reddit 三种取法
    ("reddit_json_China_irl", reddit_json("China_irl")),
    ("reddit_json_real_China_irl", reddit_json("real_China_irl")),
    ("reddit_rss_China_irl", reddit_rss("China_irl")),
    ("reddit_jina_rss", reddit_jina("China_irl")),
    # B Discord / Matrix / Groups.io
    ("discord_discoverable", discord_public()),
    ("matrix_publicRooms", matrix_rooms()),
    ("groupsio_chinaroom", groupsio("ChinaNews")),
    # C 短动态
    ("bsky_public_search", bsky_search()),
    ("bsky_api_alt", bsky_public_api_alt()),
    ("hn_algolia", hn()),
    # CIA Reading Room
    ("ia_coll_cia-readingroom", ia_collection("cia-readingroom")),
    ("ia_coll_central-intelligence-agency", ia_collection("central-intelligence-agency")),
    ("ia_title_cia_readingroom", ia_q('title:("CIA Reading Room")')),
    ("ia_coll_foia", ia_collection("foia")),
]


def main():
    res = []
    for name, fn in TESTS:
        r = probe(name, fn)
        res.append(r)
        flag = "OK " if r["ok"] else "-- "
        print("%s%-32s rows=%-6s %4dms %s %s" % (flag, name, r["rows"], r["ms"],
                                                 str(r["sample"])[:80], r["err"][:50]))
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "probes": res},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("\n可用通道 %d / %d" % (sum(1 for r in res if r["ok"]), len(res)))


if __name__ == "__main__":
    main()
