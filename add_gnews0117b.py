# -*- coding: utf-8 -*-
import json, io, sys, urllib.parse, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

P = 'targets/institute_sources.json'
srcs = json.load(open(P, encoding='utf-8'))

# (slug, 域名, 规范站名, 分类) —— 生成端域名兜底/中文名均已在册；GNEWS 聚合绕开 Jina 页面抓取
NEW = [
    ("rand",      "rand.org",              "兰德公司",           "thinktank"),
    ("carnegie",  "carnegieendowment.org", "卡内基国际和平研究院", "thinktank"),
    ("brookings", "brookings.edu",         "布鲁金斯学会",       "thinktank"),
    ("heritage",  "heritage.org",          "传统基金会",         "thinktank"),
    ("cnas",      "cnas.org",              "新美国安全中心",     "thinktank"),
    ("stimson",   "stimson.org",           "史汀生中心",         "thinktank"),
    ("rfi",       "rfi.fr",                "法国国际广播电台",   "hardnews"),
    ("dw",        "dw.com",                 "德国之声",           "hardnews"),
    ("zaobao",    "zaobao.com.sg",         "联合早报",           "hardnews"),
]

def gnews_url(dom):
    q = "site:%s (china OR chinese)" % dom
    return "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en" % urllib.parse.quote(q)

existing = {s.get('feed_url') for s in srcs}
added = 0
for slug, dom, name, cat in NEW:
    url = gnews_url(dom)
    if url in existing:
        print('跳过(已存在)', name); continue
    cats = ["thinktank", "hardnews"] if cat == "thinktank" else ["hardnews", "media"]
    srcs.append({
        "host": "news.google.com/" + slug,
        "base": url,
        "ref": url,
        "name": name + "（Google新闻聚合）",
        "cat": cat,
        "cats": cats,
        "folders": ["智库/境外主流·11-17接入"],
        "mode": "full",
        "region": "over",
        "bookmarks": 0,
        "feed_url": url,
        "kind": "path",
        "status": "active",
        "latest": None,
        "recent30": 0,
        "china_hits": 100,
        "added": "2026-11-17",
        "note": "GNEWS聚合,302解析原文",
        "grade": "C",
        "last_probe": None,
        "last_probe_status": None,
        "last_probe_items": None,
        "last_probe_age": None,
    })
    existing.add(url); added += 1
    print('新增', name, dom)

json.dump(srcs, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('完成，新增', added, '总条数', len(srcs))
