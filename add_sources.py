# -*- coding: utf-8 -*-
"""一次性：向 targets/intel_sources.json 增补高质量硬新闻源（资源矿产/能源通道/多边/出口管制/军事/中国专线）。
仅追加，不改动现有源；所有 pat 用非捕获组，确保 re.findall 返回完整字符串。"""
import json, re, io, sys

P = "targets/intel_sources.json"
cfg = json.load(io.open(P, encoding="utf-8"))
have = {s.get("name") for s in cfg["sections"]}

NEW = [
    # —— 路透细分（/world/ 已覆盖中国与国际；补商业能源、科技、市场/大宗商品）——
    {"name": "路透社商业能源", "url": "https://www.reuters.com/business/energy/", "lang": "en",
     "cat": "资源能源", "pat": r"reuters\.com/business/[^\s\)\]]+\d{4}-\d{2}-\d{2}"},
    {"name": "路透社科技", "url": "https://www.reuters.com/technology/", "lang": "en",
     "cat": "经贸科技", "pat": r"reuters\.com/technology/[^\s\)\]]+\d{4}-\d{2}-\d{2}"},
    {"name": "路透社市场大宗", "url": "https://www.reuters.com/markets/commodities/", "lang": "en",
     "cat": "资源能源", "pat": r"reuters\.com/markets/[^\s\)\]]+\d{4}-\d{2}-\d{2}"},
    # —— 日经中国/商业专线 ——
    {"name": "日经亚洲-中国", "url": "https://asia.nikkei.com/Spotlight/China", "lang": "en",
     "cat": "亚太媒体", "pat": r"asia\.nikkei\.com/[^\s\)\]]+"},
    {"name": "日经亚洲-商业", "url": "https://asia.nikkei.com/Business", "lang": "en",
     "cat": "亚太媒体", "pat": r"asia\.nikkei\.com/[^\s\)\]]+"},
    # —— 官方公报：贸易/出口管制/能源/财政/外交/总统 ——
    {"name": "美贸易代表办公室-新闻稿", "url": "https://ustr.gov/about-us/policy-offices/press-office/press-releases",
     "lang": "en", "cat": "官方公报", "pat": r"ustr\.gov/[^\s\)\]]*press-release[^\s\)\]]*"},
    {"name": "美工业与安全局BIS-新闻", "url": "https://www.bis.gov/newsroom",
     "lang": "en", "cat": "官方公报", "pat": r"bis\.gov/[^\s\)\]]*press-release[^\s\)\]]*"},
    {"name": "美国能源部-新闻", "url": "https://www.energy.gov/newsroom",
     "lang": "en", "cat": "官方公报", "pat": r"energy\.gov/[a-z0-9\-]+/[a-z0-9\-]+/[a-z0-9\-]+"},
    {"name": "美国国务院-新闻稿", "url": "https://www.state.gov/press-releases/",
     "lang": "en", "cat": "官方公报", "pat": r"state\.gov/press-releases/[^\s\)\]]+"},
    {"name": "美国财政部-新闻稿", "url": "https://home.treasury.gov/news/press-releases",
     "lang": "en", "cat": "官方公报", "pat": r"home\.treasury\.gov/news/press-releases/[^\s\)\]]+"},
    {"name": "白宫-声明与简报", "url": "https://www.whitehouse.gov/briefing-room/statements-releases/",
     "lang": "en", "cat": "官方公报",
     "pat": r"whitehouse\.gov/briefing-room/(?:statements-releases|press-briefings|presidential-actions)/[0-9]{4}/[0-9]{2}/[^\s\)\]]+"},
    {"name": "WTO-新闻", "url": "https://www.wto.org/english/news_e/news_e.htm",
     "lang": "en", "cat": "多边机制",
     "pat": r"wto\.org/english/news_e/(?:news|press|sp|statements_e)[^\s\)\]]*\.htm"},
    {"name": "欧盟贸易总署-新闻", "url": "https://policy.trade.ec.europa.eu/news_en",
     "lang": "en", "cat": "官方公报", "pat": r"policy\.trade\.ec\.europa\.eu/[^\s\)\]]+"},
    {"name": "日本经产省METI-新闻", "url": "https://www.meti.go.jp/english/press/index.html",
     "lang": "en", "cat": "官方公报", "pat": r"meti\.go\.jp/english/press/[^\s\)\]]+\.html"},
    # —— 关键矿产 / 能源专业源（抗 Cloudflare，走栏目/feed，Jina 海外渲染）——
    {"name": "USGS美国地质调查局-新闻", "url": "https://www.usgs.gov/news",
     "lang": "en", "cat": "资源能源", "pat": r"usgs\.gov/news/[a-z0-9\-]+/[a-z0-9\-]+"},
    {"name": "Mining.com矿业资讯", "url": "https://www.mining.com/feed/",
     "lang": "en", "cat": "资源能源", "pat": r"mining\.com/[a-z0-9\-/]*\d{4,}/?"},
    {"name": "IEA国际能源署-新闻", "url": "https://www.iea.org/news",
     "lang": "en", "cat": "资源能源", "pat": r"iea\.org/news/[^\s\)\]]+"},
    {"name": "OilPrice能源资讯", "url": "https://oilprice.com/Latest-Energy-News/World-News/",
     "lang": "en", "cat": "资源能源", "pat": r"oilprice\.com/[^\s\)\]]+\.html"},
    # —— 军事 / 印太 ——
    {"name": "USNI海军学会新闻", "url": "https://news.usni.org/",
     "lang": "en", "cat": "国防动态", "pat": r"news\.usni\.org/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^\s\)\]]+"},
    {"name": "Defense News防务新闻", "url": "https://www.defensenews.com/",
     "lang": "en", "cat": "国防动态", "pat": r"defensenews\.com/[a-z\-]+/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^\s\)\]]+"},
    {"name": "美军印太司令部-新闻", "url": "https://www.pacom.mil/news/",
     "lang": "en", "cat": "国防动态", "pat": r"pacom\.mil/News/[^\s\)\]]+"},
    # —— 多边金融 ——
    {"name": "IMF国际货币基金组织-新闻", "url": "https://www.imf.org/en/News/Articles",
     "lang": "en", "cat": "多边机制", "pat": r"imf\.org/en/News/Articles/[^\s\)\]]+"},
]

added = 0
for s in NEW:
    if s["name"] in have:
        continue
    # 校验正则可编译
    re.compile(s["pat"])
    cfg["sections"].append(s)
    added += 1

json.dump(cfg, io.open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("新增 %d 个源，sections 总数 %d" % (added, len(cfg["sections"])))
# 全部 pat 再编译一遍
bad = 0
for s in cfg["sections"]:
    if s.get("pat"):
        try:
            re.compile(s["pat"])
        except Exception as e:
            bad += 1
            print("pat 错误:", s["name"], e)
print("pat 校验:", "全部通过" if bad == 0 else "%d 个错误" % bad)
