#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成单文件情报门户 HTML（自包含、无外部依赖、手机友好）。
数据来自 out/*.json，逻辑与 degrade_build.py 一致，但只渲染每类前 N 条，控制体积。"""
import json, os, re, html, datetime, urllib.parse
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
for _cand in ("out", "raw", os.path.join("degrade", "raw")):
    if os.path.isdir(os.path.join(ROOT, _cand)):
        RAW = os.path.join(ROOT, _cand)
        break
else:
    raise SystemExit("找不到采集产物目录（out/ 或 raw/），拒绝生成空页面")
NOW = datetime.datetime.now(datetime.timezone.utc)
BJ = NOW.astimezone(datetime.timezone(datetime.timedelta(hours=8)))

ROUTE_GROUP = {"cia": "历史解密档案", "leak": "泄露文件与内部资料", "leak2": "泄露文件与内部资料",
               "tg": "群组与社媒动态", "lemmy": "群组与社媒动态", "bsky": "群组与社媒动态",
               "hn": "群组与社媒动态", "sitemap": "公开源", "rss": "公开源"}

CN_HINT = re.compile(r"中国|北京|中共|解放军|台海|台湾|南海|香港|新疆|西藏|习近平|Chinese|China|Beijing|Taiwan|Xinjiang|Hong Kong|PLA\b|CCP", re.I)
MIL_HINT = re.compile(r"军事|军演|导弹|航母|战机|北约|国防|武器|核潜艇|military|missile|carrier|NATO|warfare|defen[cs]e|troop|drone|submarine", re.I)
ECON_HINT = re.compile(r"制裁|出口管制|关税|芯片|半导体|供应链|稀土|能源|sanction|export control|tariff|semiconductor|chip|supply chain|rare earth", re.I)
INTEL_HINT = re.compile(r"间谍|情报|渗透|策反|泄密|espionage|intelligence|spy|covert|leak", re.I)

GOOD_SUFFIX = (".gov", ".mil", ".int", ".gov.uk", ".gov.sg", ".go.jp")
THINKTANK = ("cfr.org", "rand.org", "sipri.org", "brookings.edu", "csis.org", "carnegieendowment.org",
             "chathamhouse.org", "iiss.org", "swp-berlin.org", "iss.europa.eu")
BAD_TITLE = re.compile(r"^(home|index|404|not found|page not found|access denied|just a moment|about|contact|"
                       r"subscribe|newsletter|privacy|terms|events?|podcasts?|search results|topics?\b)", re.I)
NAV_TITLE = re.compile(r"(\bprofile\b|\bstaff\b|\bauthor\b|\bexperts?\b|关于我们|联系我们|人员简介|列表页)\s*$", re.I)
BAD_URL = re.compile(r"/(jobs?|careers?|about|team|staff|people|authors?|profile|contact|subscribe|newsletter|"
                     r"events?|podcasts?)(/|$|\?)", re.I)
NEWSLETTER = re.compile(r"^(the (evening|morning|weekend|daily)|.*(roundup|briefing|daily brief|newsletter))", re.I)
JOB_TITLE = re.compile(r"(analyst|engineer|manager|director|intern|fellows?|officer)\s*\||\bis (seeking|hiring)\b|\bjob\b", re.I)
ROUNDUP = re.compile(r"(year in review|top (choices|stories|reads|picks)|best of \d{4}|readers.? (top|choice)|home ?page|homepage)", re.I)


def norm_title(t):
    t = (t or "").lower()
    t = re.sub(r"\s*[-|–—]\s*[^-|–—]{2,40}$", "", t)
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
        out.append({"url": (r.get("url") or "").strip(), "title": (r.get("title") or "").strip(),
                    "source": r.get("source") or r.get("host") or "", "published": r.get("published") or "",
                    "body": body, "body_len": r.get("body_len") or len(body),
                    "image": r.get("image") or r.get("image_url") or "",
                    "topic_n": r.get("topic_n"), "route": r.get("route") or route, "chan": route})
    return out


def build():
    items = []
    for fn, rt in [("cia_msgs_0.json", "cia"), ("leak_msgs_0.json", "leak"), ("leak2_msgs_0.json", "leak2"),
                   ("tg_msgs_0.json", "tg"), ("social_msgs_0.json", "lemmy")]:
        items += load(fn, rt)
    for i in range(8):
        items += load(f"crawl_{i}.json", "rss")
    items += load("sitemap_0.json", "sitemap")

    raw_n = len(items)
    if raw_n == 0:
        raise SystemExit("错误：%s 下没读到任何采集产物，检查路径" % RAW)
    seen_url, seen_t, kept = set(), set(), []
    drop = Counter()
    for x in items:
        if not x["url"] or not x["title"]:
            drop["无 url/title"] += 1; continue
        if x["url"] in seen_url:
            drop["url 重复"] += 1; continue
        tk = norm_title(x["title"])
        if (len(tk) < 8 or BAD_TITLE.match(x["title"]) or NAV_TITLE.search(x["title"])
                or BAD_URL.search(urllib.parse.urlparse(x["url"]).path)
                or NEWSLETTER.match(x["title"]) or JOB_TITLE.search(x["title"]) or ROUNDUP.search(x["title"])):
            drop["导航/招聘/简报页"] += 1; continue
        floor = 40 if ROUTE_GROUP.get(x["chan"]) == "群组与社媒动态" else 120
        if x["body_len"] < floor:
            drop[f"正文<{floor}"] += 1; continue
        if tk in seen_t:
            drop["标题重复"] += 1; continue
        seen_url.add(x["url"]); seen_t.add(tk); kept.append(x)

    for x in kept:
        blob = x["title"] + " " + x["body"][:1500]
        grp = ROUTE_GROUP.get(x["chan"], "公开源")
        sub = []
        if CN_HINT.search(x["title"]) or len(CN_HINT.findall(x["body"][:3000])) >= 3: sub.append("涉华")
        if INTEL_HINT.search(blob): sub.append("情报安全")
        if MIL_HINT.search(blob): sub.append("军事")
        if ECON_HINT.search(blob): sub.append("经贸科技")
        if grp == "公开源":
            grp = ("军事与军备" if "军事" in sub else "经贸科技与制裁" if "经贸科技" in sub
                   else "涉华动向与地缘" if "涉华" in sub else "其他公开源")
        if x["chan"] == "cia":
            grp = "历史解密档案"
            m = re.search(r"\b(19[4-9]\d|20[0-2]\d)\b", x["title"])
            x["era"] = m.group(1) if m else ""
        x["group"] = grp; x["subs"] = sub
        s = (float(x["topic_n"]) if isinstance(x["topic_n"], (int, float)) else 0.45) * 0.45
        if "涉华" in sub: s += 0.12
        if "情报安全" in sub: s += 0.08
        if "军事" in sub or "经贸科技" in sub: s += 0.06
        host = urllib.parse.urlparse(x["url"]).netloc
        if host.endswith(GOOD_SUFFIX) or any(t in host for t in THINKTANK): s += 0.10
        if x["body_len"] >= 1500: s += 0.04
        x["score"] = round(min(0.95, s), 3)

    noise = [x for x in kept if x["group"] == "其他公开源" and not ({"涉华", "情报安全"} & set(x["subs"]))]
    nu = {x["url"] for x in noise}
    kept = [x for x in kept if x["url"] not in nu]
    kept.sort(key=lambda z: -z["score"])

    groups = defaultdict(list)
    for x in kept:
        groups[x["group"]].append(x)

    ORDER = ["涉华动向与地缘", "军事与军备", "经贸科技与制裁", "群组与社媒动态",
             "泄露文件与内部资料", "其他公开源", "历史解密档案"]
    PER_CAP = 45

    # 各通道新鲜度
    chan_stat = []
    for fn, label in [("sitemap_0.json", "公开源 sitemap"), ("social_msgs_0.json", "群组社媒"),
                      ("tg_msgs_0.json", "Telegram"), ("cia_msgs_0.json", "CIA 解密"),
                      ("leak_msgs_0.json", "泄密站")]:
        p = os.path.join(RAW, fn)
        if os.path.exists(p):
            try:
                d = json.load(open(p, encoding="utf-8"))
                chan_stat.append((label, (d.get("ts") or "")[:16], len(d.get("rows") or [])))
            except Exception:
                pass

    def esc(s):
        return html.escape(str(s or ""))

    P = []
    P.append(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>情报门户（离线镜像）{BJ:%m-%d %H:%M}</title>
<style>
:root{{--bg:#0f1115;--card:#171a21;--line:#242833;--txt:#e6e8ee;--dim:#8b93a7;--acc:#4c8dff;--warn:#ff6b6b}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--txt);font:15px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:820px;margin:0 auto;padding:14px 14px 60px}}
h1{{font-size:19px;margin:6px 0 2px}}
.sub{{color:var(--dim);font-size:12.5px;margin-bottom:14px}}
.chips{{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 14px}}
.chip{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:5px 9px;font-size:12px;color:var(--dim)}}
.chip b{{color:var(--txt)}}
.alert{{background:#2a1518;border:1px solid #4a2226;color:#ffb4b4;border-radius:10px;padding:10px 12px;font-size:13px;margin-bottom:16px}}
.nav{{display:flex;gap:6px;overflow-x:auto;padding-bottom:10px;margin-bottom:6px;-webkit-overflow-scrolling:touch}}
.nav a{{flex:0 0 auto;background:var(--card);border:1px solid var(--line);color:var(--txt);text-decoration:none;
border-radius:20px;padding:5px 12px;font-size:12.5px}}
h2{{font-size:15.5px;margin:22px 0 10px;padding-left:9px;border-left:3px solid var(--acc)}}
h2 span{{color:var(--dim);font-size:12px;font-weight:400;margin-left:6px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 13px;margin-bottom:9px}}
.t{{font-size:14.5px;font-weight:600;line-height:1.45;margin-bottom:5px}}
.m{{font-size:11.5px;color:var(--dim);margin-bottom:6px;display:flex;flex-wrap:wrap;gap:8px}}
.m .sc{{color:#6ee7a8}}
.s{{font-size:13px;color:#b9c0d0;line-height:1.6}}
.a{{display:inline-block;margin-top:7px;font-size:12px;color:var(--acc);text-decoration:none;word-break:break-all}}
.foot{{color:var(--dim);font-size:11.5px;margin-top:26px;line-height:1.7;border-top:1px solid var(--line);padding-top:12px}}
</style></head><body><div class="wrap">
<h1>情报门户（离线镜像）</h1>
<div class="sub">生成于 {BJ:%Y-%m-%d %H:%M} 北京时间 · 数据取自采集仓库产物 · 原门户 8.163.52.214 离线期间的替代入口</div>
<div class="alert">原服务器自 12-25 05:20 起全球不可达（43 小时+）。本页为只读镜像，不依赖那台机器；采集一直在跑，数据没丢。</div>
<div class="chips">""")
    P.append(f'<div class="chip">原始 <b>{raw_n:,}</b> 条</div>')
    P.append(f'<div class="chip">可用 <b>{len(kept):,}</b> 条</div>')
    P.append(f'<div class="chip">效率 <b>{len(kept)/max(raw_n,1)*100:.0f}%</b></div>')
    for label, ts, n in chan_stat:
        P.append(f'<div class="chip">{esc(label)} <b>{n}</b> · {esc(ts[5:])}</div>')
    P.append('</div><div class="nav">')
    for g in ORDER:
        if groups.get(g):
            P.append(f'<a href="#{esc(g)}">{esc(g)} {len(groups[g])}</a>')
    P.append('</div>')

    for g in ORDER:
        rows = groups.get(g, [])
        if not rows:
            continue
        P.append(f'<h2 id="{esc(g)}">{esc(g)}<span>{len(rows)} 条，展示前 {min(len(rows),PER_CAP)}</span></h2>')
        for x in rows[:PER_CAP]:
            title = re.sub(r"\s+", " ", x["title"])[:130]
            src = x["source"] or urllib.parse.urlparse(x["url"]).netloc
            pub = (x["published"] or "")[:10]
            tag = "/".join(x["subs"]) or "—"
            era = f' · 年代 {x["era"]}' if x.get("era") else ""
            summary = re.sub(r"\s+", " ", x["body"])[:180]
            img = x.get("image") or ""
            P.append('<div class="card">')
            P.append(f'<div class="t">{esc(title)}</div>')
            P.append(f'<div class="m"><span class="sc">{x["score"]}</span><span>{esc(src)}</span>'
                     f'<span>{esc(pub)}</span><span>{esc(tag)}{esc(era)}</span>'
                     f'<span>{x["body_len"]} 字</span></div>')
            P.append(f'<div class="s">{esc(summary)}…</div>')
            P.append(f'<a class="a" href="{esc(x["url"])}" target="_blank" rel="noopener">原文 →</a>')
            P.append('</div>')

    P.append(f"""<div class="foot">
淘汰明细：{"、".join(f"{k} {v}" for k, v in drop.most_common())}<br>
另剔除 {len(noise)} 条与涉华/情报/军事/经贸全无关的杂讯。<br>
本页由采集仓库自动生成，每天随素材单一同刷新。分类为通道+关键词粗分，正式口径以恢复后的原门户为准。
</div></div></body></html>""")

    outdir = os.path.join(ROOT, "portal")
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, "index.html")
    open(out, "w", encoding="utf-8").write("\n".join(P))
    print("raw=%d kept=%d -> %s (%.1f KB)" % (raw_n, len(kept), out, os.path.getsize(out) / 1024))
    for g in ORDER:
        print("  %s: %d" % (g, len(groups.get(g, []))))


if __name__ == "__main__":
    build()
