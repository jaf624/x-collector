# -*- coding: utf-8 -*-
"""2026-12-10 三类主线扩容：群组 / 泄露文件 / 群内动态
1) 新增「群内动态」分类（行动信号：日程、报名、集合、募捐、声援、旁听等）
2) 三类关键词扩量
3) 发现查询与搜索词扩量（让 discover 自动找新频道）
4) 把已发现候选里属三类的近期活跃频道转正进 business_channels
只改配置，不动采集代码；改动前备份。
"""
import json, shutil, datetime

P = "targets/telegram.json"
shutil.copy(P, P + ".bak_1210_expand")
cfg = json.load(open(P, encoding="utf-8"))
log = {}

# ---------- 1. 新增群内动态分类（插在 leak 之后，保证日程类先判为动态） ----------
cats = cfg["categories"]
ACT = {
    "key": "activity",
    "name": "群内动态",
    "sensitive": False,
    "keywords": [
        "日程", "日程表", "排期", "时间表", "流程表", "议程", "安排表", "预告", "预告片",
        "报名", "接龙", "报名表", "在线报名", "表单", "问卷", "名额", "截止", "满员",
        "集合", "集合点", "集合时间", "集合地点", "出发", "包车", "大巴", "拼车", "交通",
        "场地", "地点", "地址", "楼层", "门口", "路线", "地图",
        "募捐", "筹款", "捐款", "募款", "赞助", "经费", "账户", "收款", "转账", "打款", "月捐",
        "声援", "联署", "联名", "请愿", "签名", "递交", "递信", "记者会", "发布会",
        "旁听", "旁听席", "开庭", "庭审", "上诉", "保释", "判刑", "出庭",
        "集会", "游行", "静坐", "烛光", "晚会", "讲座", "分享会", "座谈会", "沙龙", "工作坊",
        "agenda", "schedule", "timetable", "calendar", "sign up", "signup", "registration",
        "rally", "protest", "march", "sit-in", "vigil", "donation", "fundraiser", "fundraising",
        "petition", "solidarity", "court hearing", "trial", "bail", "venue", "meetup",
    ],
}
if not any(c["key"] == "activity" for c in cats):
    i = next((k for k, c in enumerate(cats) if c["key"] == "leak"), 0)
    cats.insert(i + 1, ACT)
    log["new_category"] = "activity(群内动态)"

# ---------- 2. 三类关键词扩量 ----------
EXT = {
    "leak": ["爆料", "投稿", "举报", "吹哨", "匿名信", "网盘", "下载链接", "压缩包", "解压密码",
             "拖库", "数据库", "后台", "备份", "原始文件", "扫描件", "内部群", "会议录音",
             "dump", "database dump", "leaked files", "internal memo", "source code leak"],
    "group": ["群公告", "群规", "群主", "管理员", "拉群", "加群", "入群", "二维码", "分群",
              "地区群", "城市群", "备份群", "转群", "禁言", "踢人", "实名", "马甲", "小号"],
    "mobilization": ["动员", "串联", "联动", "同步行动", "全球同步", "统一行动", "分工", "指挥部",
                     "召集人", "骨干", "志愿者", "义工", "外联", "宣传组", "后勤组"],
    "activity": [],
}
for c in cats:
    k = c["key"]
    if k in EXT and EXT[k]:
        add = [w for w in EXT[k] if w not in c["keywords"]]
        c["keywords"].extend(add)
        log.setdefault("kw_added", {})[k] = len(add)

# ---------- 3. 发现查询与搜索词扩量 ----------
DQ = [
    "telegram t.me channel whistleblower leak internal documents China government company files",
    "telegram t.me channel leaked database dump China corporate customer records",
    "telegram t.me channel investigative leak archive offshore corruption documents",
    "telegram t.me channel protest schedule rally calendar Hong Kong Taiwan Chinese diaspora",
    "telegram t.me channel donation fundraiser legal aid court support Hong Kong activists",
    "telegram t.me channel Chinese city local group assembly notice registration form",
    "telegram t.me channel Chinese workers rights strike notice factory collective action",
    "telegram t.me channel China students overseas petition solidarity signature campaign",
    "telegram t.me channel 中文 爆料 内部 文件 群",
    "telegram t.me channel 中文 日程 报名 集会 群",
]
add_q = [q for q in DQ if q not in cfg["discover_queries"]]
cfg["discover_queries"].extend(add_q)
log["discover_queries_added"] = len(add_q)

ST = ["日程表 转发", "报名 接龙 群", "募捐 筹款 群", "声援 联署 群", "开庭 旁听 群",
      "集合 时间 地点 群", "包车 名额 群", "爆料 投稿 渠道", "内部文件 下载", "数据库 打包"]
add_s = [q for q in ST if q not in cfg["search_terms"]]
cfg["search_terms"].extend(add_s)
log["search_terms_added"] = len(add_s)

# ---------- 4. 候选转正（三类、近期活跃、分数达标） ----------
try:
    disc = json.load(open("data/tg_discovered.json", encoding="utf-8"))
except Exception:
    disc = []
have = {c["name"] if isinstance(c, dict) else c for c in cfg["business_channels"]}
have |= {c["name"] if isinstance(c, dict) else c for c in cfg.get("watch_channels", [])}
have |= {c.get("name") for c in cfg.get("archived_channels", [])}
KEY = {"leak", "group", "mobilization", "activity"}
cand = [x for x in disc
        if x.get("name") and x["name"] not in have
        and x.get("status") == "pending_review"
        and (x.get("recent7") or 0) >= 1
        and (x.get("score") or 0) >= 22
        and (KEY & set((x.get("cat_hits") or {}).keys()))]
cand.sort(key=lambda x: (x.get("recent7") or 0, x.get("score") or 0), reverse=True)
promoted = []
for x in cand[:12]:
    cfg["business_channels"].append({"name": x["name"], "alias": (x.get("title") or x["name"])[:30]})
    x["status"] = "promoted"
    promoted.append(x["name"])
log["promoted"] = len(promoted)

json.dump(cfg, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(disc, open("data/tg_discovered.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
log["counts"] = {"categories": len(cfg["categories"]),
                 "business_channels": len(cfg["business_channels"]),
                 "watch_channels": len(cfg["watch_channels"]),
                 "discover_queries": len(cfg["discover_queries"]),
                 "search_terms": len(cfg["search_terms"])}
print(json.dumps(log, ensure_ascii=False, indent=1))