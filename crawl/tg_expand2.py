#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tg_expand2.py — 群组线频道扩容（搜索引擎 + 目录站 + 现网互引 → 探测 → 候选池）

v1 的教训：
  1. subs 解析用 tgme_page_extra（那是 t.me/<ch> 页的），t.me/s/<ch> 用的是
     tgme_channel_info_counter，导致 subs 恒 0，205 个候选全部"不达标"。
  2. combot 榜单是全球热门，抓回来一堆俄语博彩/加密币频道，与中文时政/社会议题无关。
     → 改为按中文议题词用 bing site:t.me 定向挖。

关键词取"社会风险—涉军涉密—涉政舆情"三条线，都是公开议题词，不涉及敏感表述。

输出 out/tg_candidates.json（只产候选，转正由人工审核 tg_channels.json）
用法：python3 crawl/tg_expand2.py [--min-subs 300] [--max-age 45]
"""
import json, os, re, sys, datetime, html as htmlmod, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 三条线：社会风险 / 涉军涉密 / 涉政舆情
KW = [
    # 社会风险
    "征地拆迁 维权", "劳动纠纷 讨薪", "村镇银行 挤兑", "烂尾楼 业主",
    "退役军人 事务", "信访 积案", "校园 事件 通报", "医疗 纠纷 通报",
    "食品安全 通报", "安全生产 事故 通报", "自然灾害 应急", "群体事件 通报",
    # 涉军涉密
    "解放军 演训", "台海 局势", "南海 动态", "军工 装备",
    "涉密 文件 泄露", "保密 管理 通报", "反间谍 安全", "境外 势力 渗透",
    # 涉政舆情
    "反腐 通报 纪委", "干部 任命 公示", "网络舆情 监测", "舆论 引导",
    "政策 解读 部委", "外事 会见 使馆",
]

DIRS = [
    "https://combot.org/top/telegram/channels",
]

CH_RE = re.compile(r"(?:t\.me/(?:s/)?)([A-Za-z][A-Za-z0-9_]{4,31})")
BAD = {"joinchat", "share", "s", "addstickers", "proxy", "socks", "iv", "telegram", "durov",
       "join", "setlanguage", "addtheme", "contact", "blog", "faq", "apps"}
INFO_TITLE = re.compile(r'tgme_channel_info_header_title[^>]*>\s*(?:<[^>]+>\s*)*([^<]{1,80})')
OG_TITLE = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']{0,80})')
COUNTER = re.compile(r'counter_value[^>]*>\s*([\d\s\.,]+[KM]?)\s*<[^>]*>\s*(?:</span>\s*)?'
                     r'(?:<span[^>]*counter_type[^>]*>)?\s*(subscribers|members|подписчик)', re.I)
TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')


def get(u, timeout=25, referer=""):
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
         "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(u, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(500000).decode("utf-8", "ignore")


def han(s):
    return len(re.findall(r"[\u4e00-\u9fa5]", s or ""))


def parse_num(s):
    s = (s or "").replace(" ", "").replace(",", "").replace(".", "")
    m = re.match(r"^(\d+)([KM]?)$", s, re.I)
    if not m:
        return 0
    n = int(m.group(1))
    u = (m.group(2) or "").upper()
    return n * (1000 if u == "K" else 1000000 if u == "M" else 1)


def search(kw):
    """搜索引擎定向挖频道。bing 在 Actions 出口返回零结果（反爬），
    改用 duckduckgo html 端点（服务端渲染）与 lyzem（Telegram 公开搜索）双通道。"""
    q = urllib.parse.quote(kw)
    got = []
    # 通道一：DuckDuckGo html 版
    for url in ("https://html.duckduckgo.com/html/?q=site%%3At.me+%s" % q,
                "https://lite.duckduckgo.com/lite/?q=site%%3At.me+%s" % q):
        try:
            page = get(url, 25, "https://duckduckgo.com/")
        except Exception:
            continue
        for m in CH_RE.finditer(page):
            c = m.group(1).lower()
            if c not in BAD:
                got.append(c)
        if got:
            break
    # 通道二：lyzem 频道搜索
    try:
        page = get("https://lyzem.com/search?q=%s&type=channels" % q, 25, "https://lyzem.com/")
        for m in CH_RE.finditer(page):
            c = m.group(1).lower()
            if c not in BAD:
                got.append(c)
    except Exception:
        pass
    return kw, list(dict.fromkeys(got))


def harvest_dir(src):
    try:
        page = get(src, 25)
    except Exception as e:
        return src, [], "%s" % type(e).__name__
    got = [m.group(1).lower() for m in CH_RE.finditer(page)]
    return src, [c for c in got if c not in BAD], "ok"


def probe(ch, min_subs=300, max_age=45):
    try:
        page = get("https://t.me/s/" + ch, 20, "https://t.me/")
    except Exception as e:
        return {"ch": ch, "ok": False, "err": type(e).__name__}
    if "tgme_widget_message" not in page:
        return {"ch": ch, "ok": False, "err": "no_messages"}
    t = INFO_TITLE.search(page) or OG_TITLE.search(page)
    title = htmlmod.unescape(re.sub(r"\s+", " ", t.group(1)).strip()) if t else ""
    subs = 0
    for m in COUNTER.finditer(page):
        subs = max(subs, parse_num(m.group(1)))
    times = TIME_RE.findall(page)
    last = times[-1][:10] if times else ""
    age = 999
    if last:
        try:
            age = (datetime.date.today() - datetime.date(*map(int, last.split("-")))).days
        except Exception:
            pass
    bodies = re.findall(r'tgme_widget_message_text[^>]*>(.*?)</div>', page, re.S)
    sample = re.sub(r"<[^>]+>", " ", " ".join(bodies[:15]))
    hr = han(sample) / float(max(1, len(re.sub(r"\s", "", sample))))
    return {"ch": ch, "ok": True, "title": title[:60], "subs": subs,
            "last": last, "age": age, "zh": round(hr, 2),
            "msgs": page.count("tgme_widget_message_wrap"),
            "pass": subs >= min_subs and age <= max_age and hr >= 0.3}


def main():
    min_subs, max_age = 300, 45
    if "--min-subs" in sys.argv:
        min_subs = int(sys.argv[sys.argv.index("--min-subs") + 1])
    if "--max-age" in sys.argv:
        max_age = int(sys.argv[sys.argv.index("--max-age") + 1])

    known = json.load(open(os.path.join(ROOT, "tg_channels.json"), encoding="utf-8"))
    known = set(k.lower() for k in (known.keys() if isinstance(known, dict) else known))

    cands, srcstat = [], {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for kw, got in ex.map(search, KW):
            srcstat["bing:" + kw] = len(got)
            cands += got
            print("  bing %-18s n=%d" % (kw, len(got)))
    with ThreadPoolExecutor(max_workers=3) as ex:
        for src, got, st in ex.map(harvest_dir, DIRS):
            srcstat[src] = {"n": len(got), "st": st}
            cands += got
            print("  dir  %-45s %s n=%d" % (src, st, len(got)))

    for f in ("out/tg_msgs_0.json", "out/tg_msgs_1.json"):
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        try:
            rows = json.load(open(p, encoding="utf-8")).get("rows", [])
        except Exception:
            continue
        n0 = len(cands)
        for r in rows:
            for m in re.findall(r"t\.me/([A-Za-z][A-Za-z0-9_]{4,31})", (r.get("content") or "")):
                cands.append(m.lower())
        print("  互引 %s +%d" % (f, len(cands) - n0))

    pool = [c for c in dict.fromkeys(cands) if c not in known and c not in BAD]
    print("候选去重后 %d 个（已排除已知 %d 个）" % (len(pool), len(known)))
    pool = pool[:1200]

    with ThreadPoolExecutor(max_workers=12) as ex:
        res = list(ex.map(lambda c: probe(c, min_subs, max_age), pool))
    ok = [r for r in res if r.get("ok")]
    passed = [r for r in ok if r.get("pass")]
    passed.sort(key=lambda r: (-r["subs"]))
    print("探测 %d：可访问 %d，达标 %d（订阅>=%d 且 %d 天内发过 且中文>=30%%）"
          % (len(pool), len(ok), len(passed), min_subs, max_age))

    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    out = os.path.join(ROOT, "out/tg_candidates.json")
    json.dump({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "src": srcstat, "probed": len(pool), "reachable": len(ok),
               "passed": passed, "rejected": [r for r in ok if not r.get("pass")][:300]},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)
    for r in passed[:40]:
        print("   + %-26s subs=%-7d zh=%.2f last=%s  %s" % (r["ch"], r["subs"], r["zh"], r["last"], r["title"]))
    print("->", out)


if __name__ == "__main__":
    main()
