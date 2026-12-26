#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务器不可用时的降级选题链：直接吃 GitHub 仓库 out/*.json，本地归一、去重、分类、打分、出选题单。
不依赖 intel.db / 门户 / 服务器任何组件。"""
import json, os, re, sys, glob, datetime, urllib.parse
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(ROOT, "out")
NOW = datetime.datetime.now(datetime.timezone.utc)

# 通道 → 大类
ROUTE_GROUP = {
    "cia": "泄露文件与内部资料",
    "leak": "泄露文件与内部资料",
    "leak2": "泄露文件与内部资料",
    "tg": "群组与社媒动态",
    "lemmy": "群组与社媒动态",
    "bsky": "群组与社媒动态",
    "hn": "群组与社媒动态",
    "sitemap": "公开源",
    "rss": "公开源",
}

CN_HINT = re.compile(r"中国|北京|中共|解放军|台海|台湾|南海|香港|新疆|西藏|习近平|Chinese|China|Beijing|Taiwan|Xinjiang|Hong Kong|PLA\b|CCP", re.I)
MIL_HINT = re.compile(r"军事|军演|导弹|航母|战机|北约|国防|武器|核潜艇|military|missile|carrier|NATO|warfare|defen[cs]e|troop|drone|submarine", re.I)
ECON_HINT = re.compile(r"制裁|出口管制|关税|芯片|半导体|供应链|稀土|能源|sanction|export control|tariff|semiconductor|chip|supply chain|rare earth", re.I)
INTEL_HINT = re.compile(r"间谍|情报|渗透|策反|泄密|间谍活动|espionage|intelligence|spy|covert|leak", re.I)

GOOD_SUFFIX = (".gov", ".mil", ".int", ".gov.uk", ".gov.sg", ".go.jp")
THINKTANK = ("cfr.org", "rand.org", "sipri.org", "brookings.edu", "csis.org", "carnegieendowment.org",
             "chathamhouse.org", "iiss.org", "swp-berlin.org", "iss.europa.eu", "the diplomat")

BAD_TITLE = re.compile(r"^(home|index|404|not found|page not found|access denied|just a moment|"
                       r"about|contact|subscribe|newsletter|privacy|terms|events?|podcasts?|"
                       r"search results|topics?\b)", re.I)
NAV_TITLE = re.compile(r"(\bprofile\b|\bstaff\b|\bauthor\b|\bexperts?\b|"
                       r"关于我们|联系我们|人员简介|列表页)\s*$", re.I)
BAD_URL = re.compile(r"/(jobs?|careers?|about|team|staff|people|authors?|profile|contact|"
                     r"subscribe|newsletter|events?|podcasts?)(/|$|\?)", re.I)
NEWSLETTER = re.compile(r"^(the (evening|morning|weekend|daily)|.*(roundup|briefing|"
                        r"daily brief|newsletter|morning brief|evening brief))", re.I)
JOB_TITLE = re.compile(r"(analyst|engineer|manager|director|intern|fellows?|officer)\s*\||"
                       r"\bis (seeking|hiring)\b|\bwe are hiring\b|\bjob\b", re.I)
ROUNDUP = re.compile(r"(year in review|top (choices|stories|reads|picks)|best of \d{4}|"
                     r"readers.? (top|choice)|home ?page|homepage)", re.I)


def norm_title(t):
    t = (t or "").lower()
    t = re.sub(r"\s*[-|–—]\s*[^-|–—]{2,40}$", "", t)  # 去尾部站点名
    return re.sub(r"\W+", "", t)[:80]


def load(fn, route):
    p = os.path.join(RAW, fn)
    if not os.path.exists(p):
        return []
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return []
    out = []
    for r in d.get("rows") or []:
        body = r.get("body") or r.get("content") or r.get("summary") or ""
        out.append({
            "url": (r.get("url") or "").strip(),
            "title": (r.get("title") or "").strip(),
            "source": r.get("source") or r.get("host") or "",
            "published": r.get("published") or "",
            "body": body,
            "body_len": r.get("body_len") or len(body),
            "image": r.get("image") or r.get("image_url") or "",
            "topic_n": r.get("topic_n"),
            "route": r.get("route") or route,
            "chan": route,
        })
    return out


def main():
    items = []
    items += load("cia_msgs_0.json", "cia")
    items += load("leak_msgs_0.json", "leak")
    items += load("leak2_msgs_0.json", "leak2")
    items += load("tg_msgs_0.json", "tg")
    items += load("social_msgs_0.json", "lemmy")
    for i in range(8):
        items += load(f"crawl_{i}.json", "rss")
    items += load("sitemap_0.json", "sitemap")

    raw_n = len(items)

    # 去重 + 质量门
    seen_url, seen_t, kept = set(), set(), []
    drop = Counter()
    for x in items:
        if not x["url"] or not x["title"]:
            drop["无 url/title"] += 1
            continue
        if x["url"] in seen_url:
            drop["url 重复"] += 1
            continue
        tk = norm_title(x["title"])
        if (len(tk) < 8 or BAD_TITLE.match(x["title"]) or NAV_TITLE.search(x["title"])
                or BAD_URL.search(urllib.parse.urlparse(x["url"]).path)
                or NEWSLETTER.match(x["title"]) or JOB_TITLE.search(x["title"])
                or ROUNDUP.search(x["title"])
                # 标题就是首页/机构名本身（Hudson Institute 这类）
                or re.sub(r"\W+", "", x["title"].lower()) in
                   re.sub(r"\W+", "", urllib.parse.urlparse(x["url"]).netloc.replace("www.", "").lower())):
            drop["标题无效/导航/招聘/简报页"] += 1
            continue
        # 短动态门槛：群组类 40 字，公开源 120 字
        floor = 40 if ROUTE_GROUP.get(x["chan"]) == "群组与社媒动态" else 120
        if x["body_len"] < floor:
            drop[f"正文<{floor}"] += 1
            continue
        if tk in seen_t:
            drop["标题重复"] += 1
            continue
        seen_url.add(x["url"])
        seen_t.add(tk)
        kept.append(x)

    # 分类 + 打分
    for x in kept:
        blob = (x["title"] + " " + x["body"][:1500])
        grp = ROUTE_GROUP.get(x["chan"], "公开源")
        sub = []
        # 涉华不能再靠"正文出现过一次 China"就判——Krebs 一篇讲 AI 攻击的文章会被误标涉华。
        # 改为标题命中，或正文涉华词出现 3 次以上。
        if CN_HINT.search(x["title"]) or len(CN_HINT.findall(x["body"][:3000])) >= 3:
            sub.append("涉华")
        if INTEL_HINT.search(blob):
            sub.append("情报安全")
        if MIL_HINT.search(blob):
            sub.append("军事")
        if ECON_HINT.search(blob):
            sub.append("经贸科技")
        if grp == "公开源":
            if "军事" in sub:
                grp = "军事与军备"
            elif "经贸科技" in sub:
                grp = "经贸科技与制裁"
            elif "涉华" in sub:
                grp = "涉华动向与地缘"
            else:
                grp = "其他公开源"
        if x["chan"] == "cia":
            grp = "历史解密档案（CIA Reading Room）"
            m = re.search(r"\b(19[4-9]\d|20[0-2]\d)\b", x["title"])
            x["era"] = m.group(1) if m else "年代未标"
        x["group"] = grp
        x["subs"] = sub

        # 权重压低，避免全部顶格 1.0 失去区分度（上一版就吃了这个亏）
        s = (float(x["topic_n"]) if isinstance(x["topic_n"], (int, float)) else 0.45) * 0.45
        if "涉华" in sub:
            s += 0.12
        if "情报安全" in sub:
            s += 0.08
        if "军事" in sub or "经贸科技" in sub:
            s += 0.06
        host = urllib.parse.urlparse(x["url"]).netloc
        if host.endswith(GOOD_SUFFIX) or any(t in host for t in THINKTANK):
            s += 0.10
        if x["body_len"] >= 1500:
            s += 0.04
        x["score"] = round(min(0.95, s), 3)

    kept.sort(key=lambda z: -z["score"])

    noise = [x for x in kept if x["group"] == "其他公开源"
             and not ({"涉华", "情报安全"} & set(x["subs"]))]
    noise_urls = {x["url"] for x in noise}
    kept = [x for x in kept if x["url"] not in noise_urls]

    groups = defaultdict(list)
    for x in kept:
        groups[x["group"]].append(x)

    order = ["涉华动向与地缘", "军事与军备", "经贸科技与制裁",
             "群组与社媒动态", "泄露文件与内部资料", "其他公开源",
             "历史解密档案（CIA Reading Room）"]

    L = []
    L.append("# 情报素材降级选题单（服务器离线版）\n")
    L.append(f"生成时间：{NOW.astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')}（北京时间）\n")
    L.append(f"数据来源：GitHub 仓库 `jaf624/x-collector` 的 out/ 采集产物（采集在 Actions 上一直正常跑，不依赖那台机器）\n")
    L.append("## 一、总量核账\n")
    L.append(f"- 原始条目 **{raw_n:,}** 条")
    L.append(f"- 去重与质量门后 **{len(kept):,}** 条（有效率 {len(kept)/raw_n*100:.0f}%）")
    L.append("- 淘汰明细：" + "、".join(f"{k} {v}" for k, v in drop.most_common()))
    L.append(f"- 另剔除 **{len(noise)}** 条与涉华/情报/军事/经贸全都无关的杂讯（不进选题单，只计数）")
    L.append("")
    L.append("| 分类 | 条数 |")
    L.append("|---|---|")
    for g in order:
        L.append(f"| {g} | {len(groups.get(g, []))} |")
    L.append("")
    L.append("## 二、可用选题（按可信度与相关性排序）\n")

    for g in order:
        rows = groups.get(g, [])
        if not rows:
            continue
        L.append(f"### {g}（{len(rows)} 条）\n")
        for x in rows[:14]:
            t = re.sub(r"\s+", " ", x["title"])[:110]
            src = x["source"] or urllib.parse.urlparse(x["url"]).netloc
            pub = (x["published"] or "")[:10]
            tag = "/".join(x["subs"]) or "—"
            summary = re.sub(r"\s+", " ", x["body"])[:150]
            L.append(f"**[{x['score']}] {t}**")
            era = f" · 档案年代 {x['era']}" if x.get("era") else ""
            L.append(f"　　{src} · {pub} · {tag}{era} · 正文 {x['body_len']} 字")
            L.append(f"　　{summary}…")
            L.append(f"　　{x['url']}\n")

    L.append("## 三、说明\n")
    L.append("- 这份单子走的是**降级链路**：绕开挂掉的情报服务器，直接从 GitHub 采集产物出素材，服务器修好后可以停用。")
    L.append("- 分类用的是通道 + 关键词粗分，比服务器上那套 19 类要粗，正式入库仍以服务器版为准。")
    L.append("- 打分 = 主题相关度（质心分）+ 涉华加权 + 情报/军事/经贸加权 + 来源信誉 + 正文厚度，满分 1.0。")

    os.makedirs(os.path.join(ROOT, "brief"), exist_ok=True)
    stamp = NOW.astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y%m%d")
    out = os.path.join(ROOT, "brief", f"选题单_{stamp}.md")
    open(out, "w", encoding="utf-8").write("\n".join(L))

    print(f"raw={raw_n} kept={len(kept)}")
    for g in order:
        print(f"  {g}: {len(groups.get(g, []))}")
    print("written", out)
    print("TOP10:")
    for x in kept[:10]:
        print(f"  {x['score']} [{x['group']}] {x['title'][:80]}")


if __name__ == "__main__":
    main()
