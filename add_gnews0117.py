# -*- coding: utf-8 -*-
import json, io, sys, urllib.parse, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

P = 'targets/institute_sources.json'
srcs = json.load(open(P, encoding='utf-8'))

# (slug, 域名, 规范站名) —— 生成端中文名+域名兜底双保险均已在册
NEW = [
    ("cnn",        "cnn.com",            "CNN"),
    ("time",       "time.com",           "时代周刊"),
    ("newsweek",   "newsweek.com",       "新闻周刊"),
    ("fortune",    "fortune.com",        "财富"),
    ("wapo",       "washingtonpost.com", "华盛顿邮报"),
    ("politico",   "politico.com",       "Politico"),
    ("axios",      "axios.com",          "Axios"),
]

def gnews_url(dom):
    q = "site:%s (china OR chinese)" % dom
    return "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en" % urllib.parse.quote(q)

existing = {s.get('feed_url') for s in srcs}
added = 0
for slug, dom, name in NEW:
    url = gnews_url(dom)
    if url in existing:
        print('跳过(已存在)', name); continue
    srcs.append({
        "host": "news.google.com/" + slug,
        "base": url,
        "ref": url,
        "name": name + "（Google新闻聚合）",
        "cat": "hardnews",
        "cats": ["hardnews", "media"],
        "folders": ["权威硬新闻·11-16接入"],
        "mode": "full",
        "region": "over",
        "bookmarks": 0,
        "feed_url": url,
        "kind": "path",
        "status": "active",
        "latest": None,
        "recent30": 0,
        "china_hits": 100,
        "added": "2026-11-16",
        "note": "GNEWS聚合,302解析原文",
        "grade": "C",
        "last_probe": None,
        "last_probe_status": None,
        "last_probe_items": None,
        "last_probe_age": None,
    })
    existing.add(url); added += 1
    print('新增', name, dom)

json.dump(srcs, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print('完成，新增', added, '总条数', len(srcs))
