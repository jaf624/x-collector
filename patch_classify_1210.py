# -*- coding: utf-8 -*-
"""2026-12-10 服务端分类扩容：让三类线索在入库侧就能被打标命中。
1) c8「行动线索活动」补群内动态关键词（日程/报名/募捐/声援/旁听）
2) 新增 c19「泄露文件与内部资料」（weight 5，进 primary_order 前排）
改前备份。
"""
import json, shutil

P = "targets/classify_config_v2.json"
shutil.copy(P, P + ".bak_1210_expand")
cfg = json.load(open(P, encoding="utf-8"))
cats = cfg["categories"]

C8_ADD = ["日程表", "日程安排", "排期", "时间表", "预告", "报名", "接龙", "报名表", "名额",
          "集合点", "集合时间", "包车", "大巴", "募捐", "筹款", "捐款", "收款账户", "声援",
          "联署", "联名", "请愿", "签名", "旁听", "开庭", "出庭", "递信", "记者会", "集会",
          "游行", "静坐", "烛光", "schedule", "sign up", "registration", "rally", "protest",
          "donation", "fundraiser", "petition", "solidarity", "court hearing"]
c8 = cats["c8"]
add8 = [w for w in C8_ADD if w not in c8["core"] + c8.get("ext", [])]
c8["core"].extend(add8)

C19 = {
    "name": "泄露文件与内部资料",
    "weight": 5,
    "core": ["泄露", "内部文件", "流出", "曝光文件", "爆料", "吹哨", "举报材料", "未公开文件",
             "会议纪要", "内部邮件", "内部通知", "内部资料", "银行对账单", "报关单", "合同文本",
             "原始文件", "数据库泄露", "拖库", "leaked documents", "internal memo", "leak",
             "whistleblower", "database dump", "leaked files", "offshore documents"],
    "ext": ["网盘", "下载链接", "压缩包", "解压密码", "名单", "花名册", "转账记录", "截图",
            "扫描件", "匿名信", "内部群", "会议录音", "source code", "tax filing", "shell company",
            "beneficial owner", "confidential", "classified"],
}
if "c19" not in cats:
    cats["c19"] = C19
po = cfg["primary_order"]
if "c19" not in po:
    po.insert(1, "c19")

json.dump(cfg, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("c8 core", len(c8["core"]), "新增", len(add8))
print("c19 已建", "c19" in cats, "primary_order", cfg["primary_order"])