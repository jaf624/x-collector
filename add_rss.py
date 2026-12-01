# -*- coding: utf-8 -*-
"""把 rss_probe 验证可用的资源矿产/能源/日经/军事 RSS 直连源加入 institute_sources.json。
仅加入此前缺失的 host；SCMP/外交学者/USNI 已存在，跳过。"""
import json, io, datetime

P = "targets/institute_sources.json"
d = json.load(io.open(P, encoding="utf-8"))
is_list = isinstance(d, list)
srcs = d if is_list else d.get("sources", [])

today = datetime.date.today().isoformat()
NEW = [
    ("www.mining.com", "https://www.mining.com/", "Mining.com 全球矿业资讯",
     "https://www.mining.com/feed/", 4),
    ("oilprice.com", "https://oilprice.com/", "OilPrice 国际能源资讯",
     "https://oilprice.com/rss/main", 2),
    ("asia.nikkei.com", "https://asia.nikkei.com/", "日经亚洲（Nikkei Asia）",
     "https://asia.nikkei.com/rss/feed/nar", 4),
    ("www.defensenews.com", "https://www.defensenews.com/", "Defense News 防务新闻",
     "https://www.defensenews.com/arc/outboundfeeds/rss/", 1),
]
UPGRADE = {  # 已存在但 need_jina/无feed 的，升级为 active RSS
    "breakingdefense.com": ("https://breakingdefense.com/feed/", "Breaking Defense 国防行业分析"),
}

existing = {str(s.get("host") or "").lower().replace("www.", "") for s in srcs}
added = []
for host, base, name, feed, hits in NEW:
    key = host.lower().replace("www.", "")
    if key in existing:
        print("跳过(已存在):", host); continue
    srcs.append({
        "host": host, "base": base, "ref": base, "name": name, "cat": "media",
        "cats": ["media", "rss"], "folders": ["定期提供"], "mode": "full", "region": "over",
        "bookmarks": 0, "feed_url": feed, "kind": "rss", "status": "active",
        "latest": today, "recent30": 0, "china_hits": hits,
    })
    existing.add(key); added.append(host)

upgraded = []
for s in srcs:
    h = str(s.get("host") or "").lower().replace("www.", "")
    if h in UPGRADE and s.get("status") != "active":
        feed, name = UPGRADE[h]
        s["feed_url"] = feed; s["status"] = "active"; s["kind"] = "rss"; s["mode"] = "full"
        if not s.get("name"):
            s["name"] = name
        upgraded.append(h)

if is_list:
    out = srcs
else:
    d["sources"] = srcs; out = d
json.dump(out, io.open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("新增 %d 个 RSS 源：%s" % (len(added), added))
print("升级 %d 个为 active：%s" % (len(upgraded), upgraded))
act = [s for s in srcs if s.get("status") == "active" and s.get("feed_url")]
print("active 且有 feed_url 的源总数：", len(act))
