# -*- coding: utf-8 -*-
"""修正首轮实测链接0的源：改用RSS/正确pat；删除Jina完全无法渲染的路透细分（现有路透世界本就0）。"""
import json, io, re

P = "targets/intel_sources.json"
cfg = json.load(io.open(P, encoding="utf-8"))

# 删除 Jina 抓不到的路透细分（tokens=0，reuters 整站反爬；现有"路透社世界"已长期为0）
DROP = {"路透社商业能源", "路透社科技", "路透社市场大宗"}
before = len(cfg["sections"])
cfg["sections"] = [s for s in cfg["sections"] if s.get("name") not in DROP]

# 修正 url / pat（按首轮 Actions 日志：有内容但pat错→修pat；渲染失败→改RSS）
FIX = {
    "白宫-声明与简报": {
        "url": "https://www.whitehouse.gov/briefing-room/statements-releases/feed/",
        "pat": r"whitehouse\.gov/briefing-room/statements-releases/[0-9]{4}/[0-9]{2}/[^\s\)\]]+"},
    "美军印太司令部-新闻": {
        "url": "https://www.pacom.mil/news/",
        "pat": r"pacom\.mil/Media/News/[^\s\)\]]+"},
    "USNI海军学会新闻": {
        "url": "https://news.usni.org/feed",
        "pat": r"news\.usni\.org/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^\s\)\]]+"},
    "IEA国际能源署-新闻": {
        "url": "https://www.iea.org/news.rss",
        "pat": r"iea\.org/news/[^\s\)\]]+"},
    "IMF国际货币基金组织-新闻": {
        "url": "https://www.imf.org/en/News/RSS",
        "pat": r"imf\.org/en/News/Articles/[^\s\)\]]+"},
    "日本经产省METI-新闻": {
        "url": "https://www.meti.go.jp/english/press/index.html",
        "pat": r"meti\.go\.jp/english/press/[0-9]{4}/[^\s\)\]]+\.html"},
    "美工业与安全局BIS-新闻": {
        "url": "https://www.bis.gov/newsroom",
        "pat": r"bis\.gov/(?:newsroom|press-release|news|articles)[^\s\)\]]*"},
}
nfix = 0
for s in cfg["sections"]:
    if s.get("name") in FIX:
        s.update(FIX[s["name"]]); nfix += 1
    if s.get("pat"):
        re.compile(s["pat"])

json.dump(cfg, io.open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("删除 %d 个死源，修正 %d 个源，sections 现 %d 个" % (before - len(cfg["sections"]), nfix, len(cfg["sections"])))
