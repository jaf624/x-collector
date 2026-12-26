#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sitemap_crawl.py — 对没有 RSS 的站，用 sitemap 直接抓最近文章

思路：sitemap 给的是文章 URL 池（带 lastmod），按 lastmod 筛出最近 N 小时的新文章，
直接抓正文，绕开 feed 层。产出格式与 crawl_shard.py 完全一致，可直接进 crawl_ingest。

用法：
  python3 sitemap_crawl.py --hours 24 --per-site 30 --out out/sitemap_0.json [--hosts a,b]
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
import html as html_mod
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 正文抓取并发度。串行时 163 个站 × 每站十几篇在 45 分钟里跑不完，
# 实测 8 线程能把单轮从"几百条"推到"两三千条"。
PER_WORKERS = int(os.environ.get("SITEMAP_WORKERS") or 8)
# 子 sitemap 并发数（跟正文抓取分开调：这两个瓶颈不同）
SUB_WORKERS = int(os.environ.get("SITEMAP_SUB_WORKERS", "6"))


def fetch_page(u, timeout=12):
    """抓一篇文章页，返回 {ok, text, lastmod}。异常一律返回 ok=False，不抛出。"""
    try:
        r = requests.get(u, headers=UA, timeout=timeout)
        if r.status_code != 200:
            return {"ok": False, "text": "", "lastmod": None}
        if "text/html" not in r.headers.get("Content-Type", "html"):
            return {"ok": False, "text": "", "lastmod": None}
        return {"ok": True, "text": r.text, "lastmod": r.headers.get("Last-Modified")}
    except Exception:
        return {"ok": False, "text": "", "lastmod": None}


UA = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.google.com/",
}
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
LASTMOD_RE = re.compile(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", re.I)
ENTRY_RE = re.compile(r"<url>(.*?)</url>", re.I | re.S)

# ── URL 过滤：sitemap 里混着音视频页、图片库、多语种镜像，直接抓会全是重复和噪声 ──
# 归档/列表页：tag、category、region、author、archives、分页 —— 不是文章，别占配额
# 注意 archives 只能匹配"结尾的归档页"，不能匹配 /News/world/archives/2026/12/24/xxx 这类正文路径
ARCHIVE_RE = re.compile(r"/(?:tag|tags|category|categories|region|regions|topic|topics|"
                        r"author|authors)/|/page/\d+|/archives?/?$|/publications/dd/?$", re.I)

BAD_PATH = re.compile(
    r"/multimedia/(audio|video|photos?)/|/(audio|video|podcast)s?/|/gallery/|"
    r"\.(pdf|jpg|jpeg|png|gif|zip|mp3|mp4)$", re.I)
# 非目标语言镜像（同内容的多语种版本，只保留主语言/英文）
BAD_LANG = re.compile(r"_(es|fr|de|it|pt|nl|pl|ru|ar|tr|ja|ko|zh)(\.|$|/)", re.I)
# 路径首段就是语言码的镜像站（/fr/... /es/...）
LANG_SEG = re.compile(r"^/(fr|es|de|it|pt|nl|pl|ru|ar|tr|ja|ko|zh|en/fr|en/es)(/|$)", re.I)
# 更像文章页的路径
GOOD_HINT = re.compile(r"/(news|article|articles|press|story|stories|blog|analysis|"
                       r"statement|statements|speech|speeches|report|reports|update)/", re.I)
# 栏目页/首页特征（标题级别兜底）
NAV_TITLE = re.compile(r"^(home|homepage|ambassador'?s corner|news|press room|"
                       r"statements?|speeches?|media|events?|about us|contact)\W*$", re.I)


_UDATE = [
    re.compile(r"/(20\d{2})/(\d{1,2})/(\d{1,2})/"),
    re.compile(r"/(20\d{2})(\d{2})(\d{2})[-_/]"),
    re.compile(r"(20\d{2})-(\d{2})-(\d{2})"),
    re.compile(r"_(20\d{2})_(\d{1,2})_(\d{1,2})"),
]
_UYM = re.compile(r"/(20\d{2})/(\d{2})/")


def extract_url_date(u, last_modified=None):
    """页面无发布时间元标签时，从 URL 结构取日期。
    精确到日的模式直接用；只有年月的（/2026/12/xxx），用 Last-Modified 的日补齐，
    补齐失败则取该月 1 日（宁可判旧，不把旧稿当新稿）。"""
    for p in _UDATE:
        m = p.search(u or "")
        if m:
            try:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                if 2015 <= y <= 2027 and 1 <= mo <= 12 and 1 <= d <= 31:
                    return datetime.datetime(y, mo, d, tzinfo=datetime.timezone.utc)
            except Exception:
                continue
    m = _UYM.search(u or "")
    if m:
        try:
            y, mo = int(m.group(1)), int(m.group(2))
            if 2015 <= y <= 2027 and 1 <= mo <= 12:
                day = 1
                if last_modified:
                    try:
                        lm = datetime.datetime.strptime(last_modified[:16].strip(),
                                                        "%a, %d %b %Y").date()
                        if lm.year == y and lm.month == mo:
                            day = lm.day
                    except Exception:
                        pass
                return datetime.datetime(y, mo, day, tzinfo=datetime.timezone.utc)
        except Exception:
            pass
    return None


def extract_published(html):
    """从页面里取真实发布时间。sitemap 的 lastmod 大量被站点整体刷新，不可信。"""
    pats = (
        r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+name=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+itemprop=["\']datePublished["\'][^>]+content=["\']([^"\']+)',
        r'"datePublished"\s*:\s*"([^"]+)"',
        r'<time[^>]+datetime=["\']([^"\']+)',
    )
    for p in pats:
        m = re.search(p, html, re.I)
        if m:
            dt = parse_dt(m.group(1))
            if dt:
                return dt
    return None



# ===== 英文稿源级信誉分 =====
# 中文词表对英文正文命中恒为 0，topic_n 必然沉底；英文改按源信誉给分。
# 口径：gov/国际组织/智库/军事/一手行业源 = 0.8，普通媒体 = 0.4，
# 再按实据密度（数字、机构缩写）最多 +0.15，保留区分度而不引入新成本。
_TRUST_HIGH = (
    ".gov", "gov.uk", "whitehouse", "state.gov", "europa.eu", "nato.int",
    "un.org", "nist.gov", "bis.org", "treasury.gov", "defense.gov",
    "crisisgroup", "sipri", "rand.org", "usip", "swp-berlin", "iss.europa",
    "carnegie", "brookings", "csis", "chathamhouse", "iiss", "cfr.org",
    "ecfr", "rusi", "stimson", "cnas", "cigionline", "merics",
    "defenseone", "defensenews", "theaviationist", "militaryleak", "hartpunkt",
    "janes", "warzone", "twz.com",
    "lloydslist", "tradewinds", "upstreamonline", "gcaptain", "rivieramm",
    "semiengineering", "theinformation", "spectrum.ieee", "nature.com",
    "woodmac", "policy.trade.ec.europa.eu",
)
_NUM_RE = re.compile(r"\d[\d,.]*")
_CAP_RE = re.compile(r"\b[A-Z]{2,6}\b")


def is_english(body):
    b = (body or "")[:3000]
    if not b:
        return False
    ascii_a = sum(1 for ch in b if ch.isascii() and ch.isalpha())
    cjk = sum(1 for ch in b if "\u4e00" <= ch <= "\u9fff")
    return ascii_a > 0.5 * len(b) and cjk < 0.02 * len(b)


def trust_score(body, source="", host=""):
    """英文稿按源信誉打 0~1；非英文返回 None 交由中文词表处理"""
    if not is_english(body):
        return None
    key = ((source or "") + " " + (host or "")).lower()
    base = 0.8 if any(t in key for t in _TRUST_HIGH) else 0.4
    b = (body or "")[:4000]
    dens = (len(_NUM_RE.findall(b)) + 0.5 * len(_CAP_RE.findall(b))) / max(1.0, len(b) / 1000.0)
    return round(min(1.0, base + min(0.15, dens * 0.015)), 3)



# ===== 英文稿源级信誉分 =====
# 中文词表对英文正文命中恒为 0，topic_n 必然沉底；英文改按源信誉给分。
# 口径：gov/国际组织/智库/军事/一手行业源 = 0.8，普通媒体 = 0.4，
# 再按实据密度（数字、机构缩写）最多 +0.15，保留区分度而不引入新成本。
_TRUST_HIGH = (
    ".gov", "gov.uk", "whitehouse", "state.gov", "europa.eu", "nato.int",
    "un.org", "nist.gov", "bis.org", "treasury.gov", "defense.gov",
    "crisisgroup", "sipri", "rand.org", "usip", "swp-berlin", "iss.europa",
    "carnegie", "brookings", "csis", "chathamhouse", "iiss", "cfr.org",
    "ecfr", "rusi", "stimson", "cnas", "cigionline", "merics",
    "defenseone", "defensenews", "theaviationist", "militaryleak", "hartpunkt",
    "janes", "warzone", "twz.com",
    "lloydslist", "tradewinds", "upstreamonline", "gcaptain", "rivieramm",
    "semiengineering", "theinformation", "spectrum.ieee", "nature.com",
    "woodmac", "policy.trade.ec.europa.eu",
)
_NUM_RE = re.compile(r"\d[\d,.]*")
_CAP_RE = re.compile(r"\b[A-Z]{2,6}\b")


def is_english(body):
    b = (body or "")[:3000]
    if not b:
        return False
    ascii_a = sum(1 for ch in b if ch.isascii() and ch.isalpha())
    cjk = sum(1 for ch in b if "\u4e00" <= ch <= "\u9fff")
    return ascii_a > 0.5 * len(b) and cjk < 0.02 * len(b)


def trust_score(body, source="", host=""):
    """英文稿按源信誉打 0~1；非英文返回 None 交由中文词表处理"""
    if not is_english(body):
        return None
    key = ((source or "") + " " + (host or "")).lower()
    base = 0.8 if any(t in key for t in _TRUST_HIGH) else 0.4
    b = (body or "")[:4000]
    dens = (len(_NUM_RE.findall(b)) + 0.5 * len(_CAP_RE.findall(b))) / max(1.0, len(b) / 1000.0)
    return round(min(1.0, base + min(0.15, dens * 0.015)), 3)



# ===== 英文主题质心（train_en_model.py 训练产出）=====
# 与中文模型分开标定：英文按词、中文按字符。英文稿最终分 = 0.6*词表分 + 0.4*源信誉分，
# 既保留区分度（西语生活稿被判 0），又避免一手源因词表偏窄而沉底。
_EN_MODEL = None
_EN_TOK = re.compile(r"[a-z][a-z'\-]{2,}")


def _en_model():
    global _EN_MODEL
    if _EN_MODEL is None:
        _EN_MODEL = {}
        for f in ("crawl/topic_model_en.json", "topic_model_en.json"):
            try:
                _EN_MODEL = json.load(open(f, encoding="utf-8"))
                break
            except Exception:
                continue
    return _EN_MODEL


def en_topic_norm(body):
    """英文词表分（0~1）；无词表或无正文返回 None"""
    m = _en_model()
    terms = m.get("terms") or {}
    sc = m.get("scales_word") or {}
    if not terms or not body:
        return None
    toks = _EN_TOK.findall(body[:9000].lower())
    if len(toks) < 80:
        return None
    from collections import Counter
    c = Counter(toks)
    hit = sum(w * c.get(t, 0) for t, w in terms.items())
    r = hit / (len(toks) ** 0.5)
    p10, p50, p90 = sc.get("p10"), sc.get("p50"), sc.get("p90")
    if not (p10 and p50 and p90):
        return None
    if r <= p10:
        return 0.0
    if r <= p50:
        return round((r - p10) / max(1e-6, p50 - p10) * 0.5, 3)
    if r <= p90:
        return round(0.5 + (r - p50) / max(1e-6, p90 - p50) * 0.4, 3)
    return round(min(1.0, 0.9 + (r - p90) / max(1e-6, p90) * 0.1), 3)



# ===== 主题种子词典 =====
# 英文词表是"新闻通用词"（trump/president/state 权重高），导致白宫礼仪稿与政策稿同分。
# 种子词典只收国安情报的核心关切，命中才加分，把礼仪稿压下去、把真政策抬上来。
_SEED = [
 # 关键矿产与出口管制
 "rare earth", "critical mineral", "export control", "entity list", "export licence",
 "export license", "dual-use", "gallium", "germanium", "graphite", "antimony",
 "tungsten", "cobalt", "lithium", "nickel", "uranium", "bauxite", "potash",
 # 芯片与算力
 "semiconductor", "lithography", "wafer", "fab ", "chip export", "advanced chip",
 "ai chip", "compute export", "hbm",
 # 贸易与制裁手段
 "sanction", "tariff", "anti-dumping", "countervailing", "safeguard measure",
 "import restriction", "trade remedy", "section 232", "section 301", "export ban",
 "asset freeze", "secondary sanction", "swift exclusion",
 # 军事与部署
 "missile", "warhead", "hypersonic", "ballistic", "air defense", "radar",
 "carrier strike", "submarine", "destroyer", "frigate", "deployment", "mobilization",
 "live-fire", "joint exercise", "arms transfer", "proliferation", "nuclear test",
 "space launch", "reconnaissance satellite", "drone strike", "uav",
 # 网络与间谍
 "cyber attack", "cyber espionage", "ransomware", "zero-day", "backdoor",
 "supply chain attack", "critical infrastructure", "data breach", "apt ",
 # 地缘与海上
 "south china sea", "taiwan strait", "strait of hormuz", "red sea", "bab el-mandeb",
 "xinjiang", "tibet", "hong kong", "nine-dash", "exclusive economic zone",
 "chokepoint", "tanker seizure", "freedom of navigation",
 # 能源与航运链
 "lng", "pipeline", "refinery", "oil tanker", "port congestion", "grain corridor",
 "strategic petroleum reserve", "grid security",
 # 非传统安全
 "coup", "insurgency", "militant", "terrorist", "hostage", "border clash",
 "ethnic unrest", "mass protest", "martial law",
]
_SEED_PAT = [(t, re.compile(r"\b" + re.escape(t.strip()) + r"", re.I)) for t in _SEED]


def theme_bonus(body):
    """主题种子命中：每命中 1 个 +0.06，最多 +0.3"""
    if not body:
        return 0.0, 0
    b = body[:12000]
    hit = 0
    for _t, pat in _SEED_PAT:
        if pat.search(b):
            hit += 1
    return round(min(0.3, hit * 0.06), 3), hit



# ===== 正文模板清洗 =====
# cookie 声明、订阅横幅、导航面包屑会污染三件事：主题打分（cookie 词拿高权重）、
# 事实密度（模板里的年份数字被当实据）、摘要（开头是 cookie 提示）。
_COOKIE_RE = re.compile(r"(we use (some )?(essential )?cookies|we use cookies|"
                        r"this (site|website) uses cookies|by continuing to use|"
                        r"cookie (policy|settings|preferences)|accept all cookies|"
                        r"manage (your )?cookie|we’d like to set|we'd like to set)", re.I)
_NAV_RE = re.compile(r"(skip to (main )?content|^home\s*[>»]|breadcrumb|you are here|"
                     r"share (this|on)|follow us|sign up (for|to)|subscribe to our|"
                     r"newsletter|download (the )?app|back to top|all rights reserved|"
                     r"©\s*\d{4}|copyright \d{4})", re.I)


def strip_boiler(text, floor=400):
    """跳过开头的 cookie/导航段，再逐句剔除模板"""
    if not text:
        return ""
    head = text[:1600]
    if _COOKIE_RE.search(head) or _NAV_RE.search(head):
        sents = re.split(r"(?<=[.!?])\s+", text)
        i = 0
        while i < min(len(sents), 14):
            s0 = sents[i].strip()
            if _COOKIE_RE.search(s0) or _NAV_RE.search(s0) or len(s0) < 90:
                i += 1
                continue
            break
        text = " ".join(sents[i:])
    keep = []
    for p0 in re.split(r"\n+|(?<=[.!?])\s{2,}", text):
        p0 = p0.strip()
        if not p0:
            continue
        if (_COOKIE_RE.search(p0) or _NAV_RE.search(p0)) and len(p0) < 900:
            continue
        if len(p0) < 80 and (p0.count("|") + p0.count(">") + p0.count("»")) >= 2:
            continue
        keep.append(p0)
    return re.sub(r"\s{2,}", " ", " ".join(keep)).strip()



def is_chinese(body):
    b = (body or "")[:3000]
    if not b:
        return False
    kana = sum(1 for ch in b if "\u3040" <= ch <= "\u30ff")
    if kana > 0.03 * len(b):        # 有假名就是日语，不能按中文词表处理
        return False
    cjk = sum(1 for ch in b if "\u4e00" <= ch <= "\u9fff")
    return cjk > 0.08 * len(b)


def is_latin(body):
    """拉丁字母语言（英/西/德/法/葡），与中文、韩日区分"""
    b = (body or "")[:3000]
    if not b:
        return False
    a = sum(1 for ch in b if ch.isascii() and ch.isalpha())
    return a > 0.4 * len(b)


def load_topic():
    """复用 crawl_shard 的主题打分，拿不到就退化为 0"""
    for f in ("crawl/topic_model.json", "topic_model.json"):
        if os.path.exists(f):
            try:
                m = json.load(open(f, encoding="utf-8"))
                terms = m.get("terms") or {}

                def score(body):
                    if not terms or not body:
                        return 0.0
                    body = body[:8000]
                    s = 0.0
                    for t, w in terms.items():
                        s += w * body.count(t)
                    return s / (len(body) ** 0.5 + 1e-9)
                return score, m.get("scales_char", {})
            except Exception:
                pass
    return (lambda b: 0.0), {}


def norm_score(raw, sc):
    p10, p50, p90 = sc.get("p10"), sc.get("p50"), sc.get("p90")
    if not (p10 and p50 and p90):
        return 0.0
    if raw <= p10:
        return max(0.0, raw / p10 * 0.3) if p10 else 0.0
    if raw <= p50:
        return 0.3 + (raw - p10) / (p50 - p10) * 0.3
    if raw <= p90:
        return 0.6 + (raw - p50) / (p90 - p50) * 0.3
    return min(1.0, 0.9 + (raw - p90) / (p90 * 4) * 0.1)


def parse_dt(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s.replace("Z", "+0000") if fmt.endswith("%z") else s, fmt)
        except Exception:
            continue
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def _fetch_xml(u, timeout=20, tries=3):
    """sitemap 抓取带重试：政府站/大站偶发超时，一次失败整站归零。"""
    for i in range(tries):
        try:
            r = requests.get(u, headers=UA, timeout=timeout)
            if r.status_code == 200:
                return r
        except Exception:
            pass
        time.sleep(1 + i)
    return None


def collect_urls(sitemap, hours, cap=3000):
    """从一个 sitemap（可能是 index）里收集最近 hours 小时的 URL"""
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
    urls = []
    r = _fetch_xml(sitemap)
    if r is None:
        return urls
    txt = r.text

    if "<sitemapindex" in txt[:3000].lower():
        # 子 sitemap 不是"前几个最新"：WordPress 的 post-sitemap5 比 post-sitemap 新，
        # Drupal 的 ?page=87 比 ?page=1 新。必须按每个子项自带的 lastmod 排序取最新的。
        blocks = re.findall(r"<sitemap\b[^>]*>(.*?)</sitemap>", txt, re.S | re.I)
        kids = []
        for b in blocks:
            ml = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", b, re.I)
            if not ml:
                continue
            mm = re.search(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", b, re.I)
            kids.append((parse_dt(mm.group(1)) if mm else None,
                         html_mod.unescape(ml.group(1).strip())))
        if kids:
            def _k(x):
                d = x[0]
                if d is None:
                    return datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)
                return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)
            kids.sort(key=_k, reverse=True)
            children = [u for _, u in kids][:12]
        else:
            # index 里完全不写 lastmod（Drupal Simple XML Sitemap）时，排序无从下手。
            # 这类站编号越大越新（?page=87 比 ?page=1 新），取末尾而不是开头。
            _all = [html_mod.unescape(u) for u in LOC_RE.findall(txt)]
            children = _all[-12:] if len(_all) > 12 else _all
        # 子 sitemap 并发拉取：串行时一站最多 12 个子 sitemap、每个 2–5 秒，
        # 163 站累计能把整轮拖到 40 分钟以上，贴着 45 分钟超时线。
        curls = [urljoin(sitemap, c) for c in children]
        with ThreadPoolExecutor(max_workers=min(SUB_WORKERS, len(curls) or 1)) as _ex:
            cdocs = list(_ex.map(_fetch_xml, curls))
        for child, rc in zip(curls, cdocs):
            if rc is None:
                continue
            for block in ENTRY_RE.findall(rc.text):
                m = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", block, re.I)
                if not m:
                    continue
                lm = re.search(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", block, re.I)
                dt = parse_dt(lm.group(1)) if lm else None
                if dt is None:
                    # 政府站/智库站大量 sitemap 条目没有 lastmod，过去一律丢弃，
                    # 导致 cfr/brookings/sipri 这类站整站零产出。改用 URL 里的日期结构推。
                    dt = extract_url_date(m.group(1).strip())
                if dt is None:
                    continue
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                if dt >= cutoff:
                    urls.append((dt, urljoin(child, m.group(1).strip())))
                if len(urls) >= cap:
                    break
            if len(urls) >= cap:
                break
    else:
        for block in ENTRY_RE.findall(txt):
            m = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", block, re.I)
            if not m:
                continue
            lm = re.search(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", block, re.I)
            # 无 lastmod：不再一律丢弃（会把整类政府站挡在外面），改从 URL 日期结构推；
            # URL 里也没有日期才丢 —— 宁可漏，不能把 2018 年的旧稿当新稿。
            dt = parse_dt(lm.group(1)) if lm else None
            if dt is None:
                dt = extract_url_date(m.group(1).strip())
            if dt is None:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            if dt >= cutoff:
                urls.append((dt, urljoin(sitemap, m.group(1).strip())))
            if len(urls) >= cap:
                break

    # lastmod 被整站刷新的站（所有条目同一时刻，如 taipeitimes 全是 22:23:08）：
    # 排序失效会拿到最老的稿，回落到 URL 里自带的归档日期重新排序。
    if len(urls) >= 20:
        try:
            lms = [d for d, _ in urls]
            if (max(lms) - min(lms)).total_seconds() < 3600:
                fixed = []
                for d, u in urls:
                    ud = extract_url_date(u)
                    fixed.append((ud if ud is not None else d, u))
                urls = fixed
        except Exception:
            pass

    urls.sort(reverse=True)
    # 过掉音视频页/图库/多语种镜像
    urls = [(dt, u) for dt, u in urls
            if not BAD_PATH.search(u)
            and not ARCHIVE_RE.search(urlparse(u).path)
            and not BAD_LANG.search(urlparse(u).path)
            and not LANG_SEG.search(urlparse(u).path)]
    return urls


def extract_title(html):
    for pat in (r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
                r'<title[^>]*>(.*?)</title>'):
        m = re.search(pat, html, re.I | re.S)
        if m:
            t = re.sub(r"\s+", " ", m.group(1)).strip()
            if t:
                return t[:200]
    return ""


def extract_image(html, page_url):
    for pat in (r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)'):
        m = re.search(pat, html, re.I)
        if m:
            return urljoin(page_url, m.group(1))
    return ""


def extract_body(html):
    h = re.sub(r"(?is)<(script|style|nav|footer|header|aside|form)[^>]*>.*?</\1>", " ", html)
    blocks = re.findall(r"(?is)<p[^>]*>(.*?)</p>", h)
    txt = " ".join(re.sub(r"(?s)<[^>]+>", " ", b) for b in blocks)
    txt = re.sub(r"&nbsp;|&#160;", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--per-site", type=int, default=30)
    ap.add_argument("--body-min", type=int, default=400)
    ap.add_argument("--out", default="out/sitemap.json")
    ap.add_argument("--hosts", default="")
    ap.add_argument("--sitemap-list", default="sitemap_ok.json")
    a = ap.parse_args()

    score, scales = load_topic()
    all_sm = json.load(open(a.sitemap_list, encoding="utf-8"))
    if a.hosts:
        want = {x.strip().lower() for x in a.hosts.split(",") if x.strip()}
        targets = [x for x in all_sm if x["host"].lower() in want]
    else:
        targets = all_sm

    rows, stats = [], {"sites": 0, "urls": 0, "body_ok": 0, "drop_short": 0,
                       "img_ok": 0, "topic_avg": 0.0, "dup_title": 0}
    topics = []
    seen_title = set()
    for s in targets:
        host = s["host"]
        # --per-site 0 = 用清单里每站自己的配额（大站给多、新站先给少）
        per = a.per_site or int(s.get("per_site") or 10)
        # --hours 0 = 用清单里每站自己的时间窗：媒体 72h、政府 168h、智库 720h。
        # 政府站一周发几篇，统一 72h 会整站空转。
        hrs = a.hours or int(s.get("hours") or 72)
        got = collect_urls(s["sitemap"], hrs)[: max(per * 2, 4)]
        stats["sites"] += 1
        stats["urls"] += len(got)
        # 并发预取本站候选页（原来串行 requests，站点一多整轮跑不完）
        pages = [{"ok": False, "text": "", "lastmod": None}] * len(got)
        if got:
            with ThreadPoolExecutor(max_workers=min(PER_WORKERS, len(got))) as ex:
                pages = list(ex.map(lambda du: fetch_page(du[1]), got))
        got_n = 0
        for (dt, u), pg in zip(got, pages):
            if got_n >= per:
                break
            try:
                if not pg["ok"]:
                    continue
                body = strip_boiler(extract_body(pg["text"]))
                if len(body) < a.body_min:
                    stats["drop_short"] += 1
                    continue
                title = extract_title(pg["text"])
                if not title or NAV_TITLE.match(title):
                    continue
                # 真实发布时间，四级取值，按可信度从高到低：
                # ① 页面 published_time  ② URL 日期（meta 与它相差过大时以 URL 为准）
                # ③ Last-Modified  ④ sitemap 的 lastmod（本身就是文章更新时间）
                real_dt = extract_published(pg["text"])
                url_dt = extract_url_date(u, pg["lastmod"])
                if real_dt is not None and url_dt is not None:
                    # taipeitimes 这类站页面 meta 是模板残留（永远 11-05），URL 才是真实归档日
                    if abs((real_dt - url_dt).days) > 3:
                        real_dt = url_dt
                        stats["date_url_over_meta"] = stats.get("date_url_over_meta", 0) + 1
                elif real_dt is None:
                    real_dt = url_dt
                    if real_dt is not None:
                        stats["date_from_url"] = stats.get("date_from_url", 0) + 1
                if real_dt is None:
                    # csis 这类站：URL 无日期、页面无 meta，但 sitemap 的 lastmod 就在手上
                    real_dt = dt
                    if real_dt is not None:
                        stats["date_from_lastmod"] = stats.get("date_from_lastmod", 0) + 1
                if real_dt is None:
                    stats["no_date"] = stats.get("no_date", 0) + 1
                    continue
                if real_dt.tzinfo is None:
                    real_dt = real_dt.replace(tzinfo=datetime.timezone.utc)
                if real_dt < datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hrs):
                    stats["stale"] = stats.get("stale", 0) + 1
                    continue
                dt = real_dt
                # 同站同标题只留一条（一份声明的 audio/video/photos 三版）
                tk = (host, re.sub(r"\W+", "", title.lower())[:80])
                if tk in seen_title:
                    stats["dup_title"] += 1
                    continue
                seen_title.add(tk)
                img = extract_image(pg["text"], u)
                if img:
                    stats["img_ok"] += 1
                raw = score(body)
                tn = trust_score(body, host, host)
                # 韩语、日语、阿拉伯语等第三种语言：没有可用词表，不能判 0。
                # 按源信誉给底分，宁可粗也不能让整批稿沉底。
                if tn is None and not is_chinese(body):
                    base = 0.8 if any(t in (host or "").lower() for t in _TRUST_HIGH) else 0.4
                    tb3, _th3 = theme_bonus(body)
                    n = round(min(1.0, base + tb3), 3)
                    stats["other_lang"] = stats.get("other_lang", 0) + 1
                elif tn is not None:
                    en = en_topic_norm(body)
                    tb, th = theme_bonus(body)
                    if th:
                        stats["theme_hit"] = stats.get("theme_hit", 0) + 1
                    if en is None:
                        n = round(min(1.0, tn + tb), 3)
                        stats["en_trust_only"] = stats.get("en_trust_only", 0) + 1
                    else:
                        n = round(min(1.0, 0.6 * en + 0.4 * tn + tb), 3)
                        stats["en_blend"] = stats.get("en_blend", 0) + 1
                    stats["en_trust"] = stats.get("en_trust", 0) + 1
                else:
                    n = round(norm_score(raw, scales), 4)
                topics.append(n)
                rows.append({
                    "url": u, "title": title, "source": host, "host": host,
                    "published": dt.isoformat(), "fetched_at":
                        datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "body_len": len(body), "content": body[:6000],
                    "image_url": img, "topic_raw": round(raw, 4), "topic_n": n,
                    "via": "sitemap",
                })
                stats["body_ok"] += 1
                got_n += 1
            except Exception:
                continue
        print(f"  {host:32s} 取 {len(got):3d} url → 正文 {got_n}", flush=True)

    if topics:
        topics.sort()
        stats["topic_avg"] = round(sum(topics) / len(topics), 4)
        stats["topic_med"] = topics[len(topics) // 2]
        stats["topic_low"] = sum(1 for x in topics if x < 0.1)
    stats["items"] = len(rows)

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    json.dump({"shard": "sitemap", "ts": now_iso, "generated_at": now_iso,
               "stats": stats, "rows": rows}, open(a.out, "w", encoding="utf-8"),
              ensure_ascii=False)
    print(f"\n完成：{stats['sites']} 站 / {stats['urls']} URL / 正文 {stats['body_ok']} 条 / 出 {stats['items']} 条")
    print(f"stats: {stats}")


if __name__ == "__main__":
    main()
