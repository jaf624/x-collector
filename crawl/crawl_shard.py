# -*- coding: utf-8 -*-
"""采集分片工人 v2：在 GitHub Actions（有外网）上跑。
  1) 拉源清单 → RSS/首页取条目
  2) 顺手抓正文（纯代码启发式，不用模型）→ 正文≥400 字的才算合格
  3) 每片最多抓 BODY_MAX 篇正文，避免单 job 超时
输出：out/crawl_<shard>.json
"""
import argparse
import datetime
import json
import os
import re
import time
import urllib.parse
import email.utils as eut
import xml.etree.ElementTree as ET

import requests

# REAL_UA 2026-12-17 爬虫标识被绝大多数站点拦，换完整浏览器请求头
UA = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.google.com/",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "cross-site",
    "Upgrade-Insecure-Requests": "1",
}
BODY_MIN = 400
BODY_MAX = 36
HOURS = 24

# ── 主题质心打分 ──────────────────────────────────────────────
# 模型由服务器 build_topic_model.py 训练后推到仓库 crawl/topic_model.json。
# 理论来源：《主题爬虫技术研究综述》主题判别 + 《基于质心向量的增量式主题爬行》
# 字符口径与训练时标定的 scales_char 完全一致，因此两侧分数可比。
_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        here = os.path.dirname(os.path.abspath(__file__))
        for p in ("crawl/topic_model.json",
                  os.path.join(here, "crawl", "topic_model.json"),
                  "topic_model.json",
                  os.path.join(here, "topic_model.json")):
            try:
                _MODEL = json.load(open(p, encoding="utf-8"))
                break
            except Exception:
                continue
        if _MODEL is None:
            _MODEL = {"terms": {}, "scales_char": {}, "host_scores": {}, "path_patterns": []}
    return _MODEL


def topic_score(body):
    """主题质心原始分（字符口径）。词表不可用时返回 0。"""
    terms = _model().get("terms") or {}
    if not terms or not body:
        return 0.0
    body = body[:8000]
    hit = 0.0
    for t, w in terms.items():
        c = body.count(t)
        if c:
            hit += w * c
    return round(hit / (len(body) ** 0.5), 3)


def topic_norm(score):
    """按训练分布 p10/p50/p90 换算成 0~1 相对位次"""
    sc = _model().get("scales_char") or {}
    p10 = sc.get("p10") or 0.5
    p50 = sc.get("p50") or 2.2
    p90 = sc.get("p90") or 9.0
    if score <= p10:
        return 0.0
    if score <= p50:
        return round((score - p10) / max(1e-6, p50 - p10) * 0.5, 3)
    if score <= p90:
        return round(0.5 + (score - p50) / max(1e-6, p90 - p50) * 0.4, 3)
    return round(min(1.0, 0.9 + (score - p90) / max(1e-6, p90) * 0.1), 3)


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


def host_quota(name, host):
    """自适应配额：按源历史达标率 + 线索率定每源条目上限。

    2026-12-28 修复：旧实现先用标题名匹配 host_scores，而那张表的键 99.7%
    是标题串、只有 7 个是域名，导致 1363 个源几乎全部走默认 60 条额度，
    新源一进来就灌满配额（hoodline 一轮 464 条、可用率 1.5%）。
    现在只认域名键，未测过的源给 12 条试探额度，抓不出自动降档。
    """
    hs = _model().get("host_scores") or {}
    h = (host or "").lower().replace("www.", "")
    info = hs.get(h)
    if not info:
        return 12                      # 新源试探额度，不占老大配额
    rate = info.get("ok_rate")
    if rate is None:
        return 12
    lead = info.get("lead_rate", 0) or 0
    if rate < 0.10:
        return 5                       # 基本停抓，只留观察位
    if rate < 0.25:
        return 15
    if rate < 0.50:
        return 30
    return 60 if lead > 0 else 45      # 达标但从不产线索的，压 15 条


def _ts(s):
    """把 RSS/网页里的发布时间解析成时间戳，解析不出来返回 0（当新料处理）"""
    if not s:
        return 0
    s = s.strip()[:32]
    try:
        return eut.parsedate_to_datetime(s).timestamp()
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d",
                "%Y年%m月%d日", "%d %b %Y", "%a, %d %b %Y %H:%M:%S"):
        try:
            import datetime as _d
            return _d.datetime.strptime(s[:len(fmt) * 2], fmt).timestamp()
        except Exception:
            continue
    import re as _re
    m = _re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        import datetime as _d
        try:
            return _d.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).timestamp()
        except Exception:
            return 0
    return 0


def parse_feed(text):
    out = []
    try:
        root = ET.fromstring(text)
    except Exception:
        return out
    for it in root.iter():
        if it.tag.split("}")[-1].lower() not in ("item", "entry"):
            continue
        title = link = date = desc = ""
        for ch in it:
            t = ch.tag.split("}")[-1].lower()
            if t == "title":
                title = (ch.text or "").strip()
            elif t == "link":
                link = (ch.text or ch.attrib.get("href") or "").strip()
            elif t in ("pubdate", "published", "updated", "date"):
                date = (ch.text or "").strip()[:32]
            elif t in ("description", "summary", "content"):
                desc = re.sub(r"<[^>]+>", "", (ch.text or ""))[:600]
        if title and link.startswith("http"):
            out.append({"title": title, "url": link, "published": date, "summary": desc})
    return out


def parse_html(base, text):
    out = []
    host = urllib.parse.urlparse(base).netloc
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', text, re.S | re.I):
        href, label = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if not (12 <= len(label) <= 90):
            continue
        u = urllib.parse.urljoin(base, href)
        if urllib.parse.urlparse(u).netloc != host:
            continue
        if re.search(r"[#?]|/tag/|/category/|/page/|/author/", u):
            continue
        out.append({"title": label, "url": u, "published": "", "summary": ""})
    return out[:50]


_DROP = re.compile(r"<(script|style|nav|header|footer|aside|form|iframe)[^>]*>.*?</\1>", re.S | re.I)
_NOISE = re.compile(r"(责任编辑|版权所有|Copyright|cookie|Cookie|隐私政策|免费登录|账号登录|注册账号|免费注册|注册登录|扫一扫|扫码|下载APP|关注我们|点击订阅)")


_NAV_LINE = re.compile(r"(访问主要内容|管理我的许可证|回到首页|网站导航|隐私政策|Cookie|点击订阅|账号登录|注册账号|免费注册|分享到|相关新闻|同一主题|其他新闻|推荐阅读|点击查看|广告|Advertisement|Privacy|Terms of use|Copyright|版权所有|关于我们|联系我们)")
_COLWORD = re.compile(r"(时事|科技|文化|管理|国际|中国|亚洲|欧洲|美洲|非洲|观点|视频|图集|专题|专栏)")


def scrub_body(body):
    """采集端正文清洗：按句切分，逐句丢导航/栏目/残片，压缩空白（与 qc_body.scrub_page 同口径）"""
    raw = re.split(r"(?<=[。！？；])", str(body or ""))
    out = []
    for line in raw:
        x = line.strip()
        if not x:
            continue
        if x.startswith("[Image") or x.startswith("[](") or x.startswith("[访问"):
            continue
        if _NAV_LINE.search(x):
            continue
        if len(x) <= 12 and _COLWORD.search(x):
            continue
        if len(x) <= 4 and not re.search(r"[，。！？；：、]", x):
            continue
        out.append(x)
    t = " ".join(out)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"([，。！？；：])\1+", r"\1", t)
    return t.strip()


_NAV_WORDS = ("newsletter", "signup", "subscribe", "/special/", "/tag", "/topics",
              "/author", "/about", "/contact", "/privacy", "/terms", "/rss", "/feed", "login",
              "/video", "/podcast", "/epaper", "/advert", "/help", "/faq", "/careers")
_ART_HINT = ("/story", "/news/", "/article", "/archives/", "/detail", "/content/", "/a/20")


def _fix_date(it):
    """发布时间兜底：列表页常只有“4分钟前”或干脆没有，URL 里的 yyyymmdd 也能还原"""
    pub = (it.get("published") or "").strip()
    if pub and re.search(r"\d{4}", pub):
        return pub
    u = it.get("url") or ""
    m = re.search(r"(20\d{2})[-_/]?(\d{2})[-_/]?(\d{2})", u)
    if m:
        y, mo, d = m.group(1), m.group(2), m.group(3)
        if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
            return "%s-%s-%s" % (y, mo, d)
    if pub:
        mm = re.search(r"(\d+)\s*(分钟|分|小时|天)前", pub)
        if mm:
            import datetime as _dt
            n = int(mm.group(1))
            delta = {"分钟": 60, "分": 60, "小时": 3600, "天": 86400}[mm.group(2)] * n
            return (_dt.datetime.now() - _dt.timedelta(seconds=delta)).strftime("%Y-%m-%d %H:%M:%S")
    return pub


def _url_score(u):
    """文章页打分：栏目/导航页判负，带日期或长数字ID的详情页判正"""
    if not u or not u.startswith("http"):
        return -9
    x = u.lower()
    sc = 0
    if any(w in x for w in _NAV_WORDS):
        sc -= 6
    if any(w in x for w in _ART_HINT):
        sc += 3
    tail = x.split("?")[0].rstrip("/").split("/")[-1]
    if re.search(r"\d{6,}", tail):
        sc += 3
    elif re.search(r"\d{4}", tail):
        sc += 2
    if tail.endswith((".html", ".htm", ".shtml")):
        sc += 1
    if len([p for p in x.split("/")[3:] if p]) <= 1:
        sc -= 4
    if tail.count("-") >= 2 and len(tail) >= 16:
        sc += 2          # slug 型英文详情页（mining.com/web/xxx-yyy-zzz/）
    # URL 结构相关度：与已成功入库的栏目路径段重合则加分
    # （《基于语义相关度主题爬虫的语料采集方法》用 URL 结构预测正文相关性）
    for pat in (_model().get("path_patterns") or [])[:80]:
        if pat in x:
            sc += 2
            break
    return sc


def _json_body(t):
    """从 __NEXT_DATA__ / JSON-LD 里取 articleBody（新式站点正文不在 <p> 里）"""
    cands = []
    for m in re.finditer(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S):
        cands.append(m.group(1))
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', t, re.S):
        cands.append(m.group(1))
    best = ""
    for raw in cands:
        try:
            obj = json.loads(raw.strip())
        except Exception:
            continue
        stack = [obj]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                for k, v in o.items():
                    if isinstance(v, str):
                        if k.lower() in ("articlebody", "body", "content", "description") and len(v) > len(best):
                            best = v
                    elif isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(o, list):
                stack.extend(o)
    best = re.sub(r"<[^>]+>", " ", best or "")
    return re.sub(r"\s+", " ", best).strip()


def _ov(title, body, n=2):
    """标题 n-gram 在正文中的覆盖率（容忍标点/格式差异）"""
    tt = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", title or "")
    bb = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", body or "")
    if len(tt) < n * 2 or not bb:
        return 1.0
    grams = [tt[i:i + n] for i in range(len(tt) - n + 1)]
    return sum(1 for g in grams if g in bb) / float(len(grams))


def _body_ok(it, body):
    """正文合格：中文按汉字数+标题重合；英文按字母数+标题重合"""
    han = len(re.findall(r"[\u4e00-\u9fa5]", body))
    lat = len(re.findall(r"[A-Za-z]", body))
    title = it.get("title") or ""
    ov = _ov(title, body)
    if han >= BODY_MIN and han >= lat:
        return ov >= 0.55 or len(re.sub(r"[^\u4e00-\u9fa5]", "", title)) < 8
    if lat >= 900 and lat > han:
        return ov >= 0.35
    return False


def extract_body(html_text):
    """纯代码抽正文：去脚本，取连续 <p>，兜底整页文本，最后统一 scrub_body 清渣"""
    _jb = _json_body(html_text)
    if len(re.findall(r"[\u4e00-\u9fa5]", _jb)) >= BODY_MIN:
        return scrub_body(_jb)[:12000]
    t = _DROP.sub(" ", html_text)
    ps = re.findall(r"<p[^>]*>(.*?)</p>", t, re.S | re.I)
    cand = []
    for p in ps:
        s = re.sub(r"<[^>]+>", "", p)
        s = re.sub(r"&nbsp;|&amp;|&lt;|&gt;|&quot;", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) >= 25 and not _NOISE.search(s):
            cand.append(s)
    body = scrub_body("".join(cand))
    if len(body) < BODY_MIN:  # p 不够，整页文本先 scrub 再比较，防止导航块并句污染
        s = re.sub(r"<[^>]+>", " ", t)
        s = re.sub(r"\s+", " ", s).strip()
        s = scrub_body(s)
        body = s if len(s) > len(body) else body
    return body


_ORG_SUFFIX = "部|局|委员会|办公室|司令部|研究所|研究院|实验室|基金会|公司|集团|银行|中心|大学|学院|协会|联盟|议会|法院|使馆|总部|委|署|院"
_ORG_RE = re.compile(u"([\u4e00-\u9fa5]{2,10}(?:%s))" % _ORG_SUFFIX)
# 机构名前缀里的动词/连接词噪声（“据悉美财政部”→ 去掉“据悉”）
_LEAD = re.compile(u"^(?:据[^\\s,，。]{0,4}?称?|据悉|报道称|报道|消息称|分析称|评论称|宣称|声称|表示|宣布|指出|认为|显示|称|说|另据|此外|同时|目前|近日|日前|昨天|昨日|今天|当日|其中|以及|并且|但是|然而|因为|所以|如果|已经|正式|首次|再次|拟|将|被|由|向|对|从|在|与|和|及|该|其|此|这|本|我国|该国)")
_AMT_RE = re.compile(u"(\\d+(?:\\.\\d+)?\\s*(?:亿|万|千)?\\s*(?:美元|欧元|日元|英镑|卢布|人民币|元|吨|架|艘|枚|桶|加仑|人|名|%|％))")
_CODE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,6}(?:-\d{2,6})+")
_GENERIC = re.compile(u"^(有关|相关|其他|其余|各|某|部分|多个|一些|上述|以上|当地|这家|那家|任何|全部|所有|多家|数家)")
  # 前缀噪声：逐个剥掉开头的动词/连接词，直到剥不动
_LEADCH = u"据称悉讯闻表宣指认显说评此该其也将被由向对从在与和及的了是乃即另仍再已正共各"
def _clean_org(s):
    while s and s[0] in _LEADCH:
        s = s[1:]
    return s


_EN_ORG_RE = re.compile(
    r"((?:[A-Z][A-Za-z&.'\-]*\s+){1,6}"
    r"(?:Inc|Ltd|LLC|Corp|Corporation|Company|Group|Holdings|Bank|Ministry|Agency|"
    r"Committee|University|Institute|Foundation|Forces?|Army|Navy|Police|Court|Union|"
    r"Bureau|Department|Authority|Council|Commission|Association|Party|Technologies|"
    r"Systems|Energy|Resources|Petrochemicals|Industries|Capital|Partners))\b")
_EN_AMT_RE = re.compile(
    r"(\d[\d,.]*\s*(?:million|billion|trillion|thousand|USD|EUR|GBP|JPY|CNY|RMB|"
    r"records|files|documents|emails|accounts|users|people|servers|GB|TB|MB|"
    r"tonnes|tons|dollars|passwords|cards)\b)", re.I)


def extract_facts(text):
    """纯代码抽硬事实：机构主体 / 金额数量 / 代号型号。宁可少，不许编。"""
    t = text or ""
    orgs, amts, codes = [], [], []
    for m in _ORG_RE.finditer(t):
        s = _clean_org(_LEAD.sub("", m.group(1)))
        s = s.lstrip(u"的了是在和与及对向从被由该其此这那")
        if 3 <= len(s) <= 14 and not _GENERIC.search(s[:4]):
            orgs.append(s)
    for m in _AMT_RE.finditer(t):
        v = m.group(1).replace(" ", "")
        if re.search(u"\\d", v):
            amts.append(v)
    for m in _CODE_RE.finditer(t):
        codes.append(m.group(0))
    # 英文实体：泄露文件、外媒原文多为英文，原判据只有中文后缀会导致整类判 0 事实
    for m in _EN_ORG_RE.finditer(t):
        v = m.group(1).strip(" ,.;:()")
        if 6 <= len(v) <= 56:
            orgs.append(v)
    for m in _EN_AMT_RE.finditer(t):
        v = m.group(1).strip()
        if re.search(r"\d", v):
            amts.append(v)
    _o = [x for x in dict.fromkeys(orgs) if re.search(r"[\u4e00-\u9fa5]", str(x))]
    _oe = [x for x in dict.fromkeys(orgs) if not re.search(r"[\u4e00-\u9fa5]", str(x))]
    return {
        "orgs": (_o[:3] + _oe[:3])[:6],
        "amts": list(dict.fromkeys(amts))[:3],
        "codes": list(dict.fromkeys(codes))[:3],
    }


_SLUG = re.compile(r'^(?:story|article|news|[a-z]{3,})\d{5,}', re.I)


def repair_title(t, body):
    """TITLE_REPAIR 列表页锚文本是 slug（如 story20261217 10166299）时，用正文首行做标题。"""
    t = (t or '').strip()
    if t and not _SLUG.match(t) and len(t) >= 10 and zh_ratio(t) >= 0.35:
        return t
    for ln in (body or '').split('\n')[:12]:
        ln = ln.strip()
        if 10 <= len(ln) <= 42 and zh_ratio(ln) >= 0.6:
            return ln
    return t


def title_in_body(title, body):
    """标题相关性硬校验：标题的汉字二元组至少 2 个出现在正文里，防串台/防样板页冒充"""
    zh = re.findall(u"[\u4e00-\u9fa5]{2,}", title or "")
    grams = set()
    for seg in zh:
        for i in range(len(seg) - 1):
            grams.add(seg[i:i + 2])
    if len(grams) < 3:
        return True  # 短标题不判
    hit = sum(1 for g in grams if g in body)
    return hit >= 2


def zh_ratio(t):
    t2 = re.sub(r"\s", "", t or "")
    return len(re.findall(u"[\u4e00-\u9fa5]", t2)) / float(max(1, len(t2)))


_TR_CACHE = {}
_TR_CACHE_PATH = "/tmp/intelhub_tr_cache.json"


def _tr_load():
    global _TR_CACHE
    try:
        import json as _j
        if os.path.exists(_TR_CACHE_PATH):
            _TR_CACHE = _j.load(open(_TR_CACHE_PATH, encoding="utf-8"))
    except Exception:
        _TR_CACHE = {}


def _tr_save():
    try:
        import json as _j
        _j.dump(_TR_CACHE, open(_TR_CACHE_PATH, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass


def _tr_google(chunk):
    r = requests.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": "zh-CN", "dt": "t", "q": chunk},
        headers=UA, timeout=4)
    data = r.json()
    return "".join(x[0] for x in data[0] if x and x[0])


def _tr_mymemory(chunk):
    # MyMemory 免费额度按字符计，单请求上限 500 字符，超出静默截断
    r = requests.get("https://api.mymemory.translated.net/get",
                     params={"q": chunk[:480], "langpair": "en|zh-CN"},
                     headers=UA, timeout=12)
    d = r.json()
    if d.get("responseStatus") == 200:
        t = (d.get("responseData") or {}).get("translatedText") or ""
        if t and "MYMEMORY WARNING" not in t.upper():
            return t
    return ""


def translate_zh(text, cap=1600):
    """英文原文机翻成中文。Google 不通时走 MyMemory，两路都失败就返回空（上层保留原文）。"""
    text = (text or "")[:cap]
    if not text.strip():
        return ""
    if not _TR_CACHE:
        _tr_load()
    key = text[:200]
    if key in _TR_CACHE:
        return _TR_CACHE[key]
    out = []
    budget = cap
    for i in range(0, len(text), 450):
        chunk = text[i:i + 450]
        got = ""
        try:
            got = _tr_google(chunk)
        except Exception:
            got = ""
        if not got:
            try:
                got = _tr_mymemory(chunk)
            except Exception:
                got = ""
        if not got:
            return ""  # 翻不出来就不产出伪中文
        out.append(got)
        budget -= len(chunk)
        if budget <= 0:
            break
    res = "".join(out)
    if res:
        _TR_CACHE[key] = res
        if len(_TR_CACHE) > 3000:
            _TR_CACHE.clear()
        _tr_save()
    return res



_IMG_BAD = re.compile(r"(logo|icon|avatar|sprite|placeholder|blank|spacer|1x1|pixel|emoji|qrcode|qr[-_]|erweima|badge|button|loading|default|watermark|share[-_]?(img|pic)|/static/.*download|mc\.yandex|google-analytics|googletagmanager|doubleclick|/watch/|counter|beacon|analytics|stat\.)", re.I)
_IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
_IMG_ATTR = re.compile(r"(src|data-src|data-original|data-lazy-src|data-actualsrc|srcset|data-srcset)\s*=\s*[\"']([^\"']+)[\"']", re.I)


def _img_ok_url(u):
    """图片 URL 质量校验：排除站标、二维码、占位图、跟踪像素、矢量图。"""
    if not u or not str(u).startswith("http"):
        return ""
    if _IMG_BAD.search(u):
        return ""
    if re.search(r"\.(svg|gif)$", u, re.I):
        return ""
    return u


def _best_from_srcset(v):
    best, bw = "", 0
    for part in (v or "").split(","):
        seg = part.strip().split()
        if not seg:
            continue
        u = seg[0]
        w = 1
        if len(seg) > 1:
            m = re.match(r"(\d+)([wx])", seg[1])
            if m:
                w = int(m.group(1))
        if w >= bw:
            bw, best = w, u
    return best


def _pick_img(html, base_url):
    """og:image 缺失或不合格时，从正文 img 标签挑一张最像新闻配图的。"""
    if not html:
        return ""
    cands = []
    for tag in _IMG_TAG.findall(html)[:100]:
        d = {}
        for k, v in _IMG_ATTR.findall(tag):
            d[k.lower()] = v
        u = d.get("src") or d.get("data-src") or d.get("data-original") or d.get("data-lazy-src") or d.get("data-actualsrc") or ""
        ss = d.get("srcset") or d.get("data-srcset") or ""
        if ss:
            u2 = _best_from_srcset(ss)
            if u2 and (not u or u.startswith("data:")):
                u = u2
        if not u or u.startswith("data:"):
            continue
        # 小尺寸图（图标、按钮）排除
        try:
            w = int(re.search(r"width\s*=\s*[\"']?(\d+)", tag).group(1))
            h = int(re.search(r"height\s*=\s*[\"']?(\d+)", tag).group(1))
            if w and h and (w < 180 or h < 100):
                continue
        except Exception:
            pass
        u = urllib.parse.urljoin(base_url, u)
        if _img_ok_url(u):
            cands.append(u)
    if cands:
        return cands[0]
    m = re.search(r'"image"\s*:\s*(?:\{\s*"url"\s*:\s*)?"(https?://[^"]+\.(?:jpg|jpeg|png|webp))"', html or "", re.I)
    return _img_ok_url(m.group(1)) if m else ""


def get(url, timeout=20, jina=False):
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        # 编码纠正：响应头无 charset 时 requests 默认 ISO-8859-1，中文页面会整页乱码
        if (r.encoding or "").lower() in ("iso-8859-1", "ascii"):
            m = re.search(rb'charset=["\']?([\w-]+)', r.content[:3000], re.I)
            r.encoding = (m.group(1).decode("ascii", "ignore") if m else (r.apparent_encoding or "utf-8"))
        if r.status_code < 400:
            # RENDER_ON_THIN 200 但只有 JS 壳（正文抽不出）时，改真实浏览器渲染
            if len(r.text) < 4500 and not os.environ.get('INTELHUB_NO_RENDER'):
                try:
                    import fetch_layer
                    _ok, _txt, _how = fetch_layer.render(url)
                    if _ok and len(_txt) > len(r.text):
                        return _txt
                except Exception:
                    pass
            return r.text
        code = r.status_code
    except Exception:
        code = 0
    # jina 出口 2026-12 起不通，改真实浏览器渲染兜底
    try:
        if os.environ.get('INTELHUB_NO_RENDER'): raise RuntimeError('render off')
        import fetch_layer
        ok, txt, _how = fetch_layer.render(url)
        if ok and txt:
            return txt
    except Exception:
        pass
    raise RuntimeError("HTTP %s" % code)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shard", type=int, required=True)
    ap.add_argument("--sample", type=int, default=0, help="每轮源抽样数，0=全量")
    ap.add_argument("--total", type=int, default=8)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--body-max", type=int, default=BODY_MAX)
    ap.add_argument("--hours", type=int, default=HOURS, help="只收这么多小时内发布的（0=不限）")
    ap.add_argument("--sources", default="")
    ap.add_argument("--sources-url", default="")
    ap.add_argument("--out", default="out/crawl.json")
    a = ap.parse_args()

    srcs = json.loads(get(a.sources_url)) if a.sources_url else json.load(open(a.sources, encoding="utf-8"))
    # ROTATE_SEED: 每 30 分钟窗口打散一次源顺序，避免固定切分导致后段源长期饿死
    try:
        import random as _rnd
        _seed = int(time.time() // 1800)
        _rnd.Random(_seed).shuffle(srcs)
    except Exception:
        pass
    if a.sample and a.sample < len(srcs):
        srcs = srcs[:a.sample]
    mine = [s for i, s in enumerate(srcs) if i % a.total == a.shard][:a.n]

    rows = []
    stats = {"src_tried": 0, "src_ok": 0, "items": 0, "body_tried": 0, "body_ok": 0}
    per_host = {}

    def _ph(host, key, n=1):
        h = (host or "?")[:80]
        d = per_host.setdefault(h, {"src_tried": 0, "src_ok": 0, "body_ok": 0,
                                    "drop_short": 0, "drop_nofact": 0, "drop_offtopic": 0, "fail": 0})
        d[key] = d.get(key, 0) + n
    for s in mine:
        payload = (s.get("feed_url") or s.get("base") or s.get("ref") or "").strip()
        if not payload.startswith("http"):
            continue
        stats["src_tried"] += 1
        _ph(s.get("host"), "src_tried")
        try:
            txt = get(payload, jina=(str(s.get("status") or "") == "need_jina"))
            items = parse_feed(txt) or parse_html(payload, txt)
            if not items:
                continue
            stats["src_ok"] += 1
            _ph(s.get("host"), "src_ok")
            _cap = host_quota(s.get("name"), s.get("host"))
            for it in items[:_cap]:
                it["source"] = (s.get("name") or s.get("host") or "")[:60]
                it["published"] = _fix_date(it)
                it["host"] = (s.get("host") or "")[:80]
                rows.append(it)
        except Exception as e:
            print("SKIP %s %s" % (payload[:60], str(e)[:50]))

    # 新鲜度过滤：只要最近 hours 小时内的；解析不出时间的保留（当作新料）
    if a.hours:
        cutoff = time.time() - a.hours * 3600
        rows = [r for r in rows if _ts(r.get("published")) == 0 or _ts(r.get("published")) >= cutoff]
    stats["fresh"] = len(rows)
    # 新的排前面，先给最新的抓正文
    # 栏目页/导航页剔除：否则抽到的“正文”全是订阅引导与栏目列表
    rows = [r for r in rows if _url_score(r.get("url") or "") >= 0]
    stats["after_urlq"] = len(rows)
    rows.sort(key=lambda r: (-_ts(r.get("published")), -_url_score(r.get("url") or "")))
    picked = rows[:a.body_max]
    for it in picked:
        stats["body_tried"] += 1
        try:
            html_text = get(it["url"], timeout=15, jina=True)
            body = extract_body(html_text)
            han = len(re.findall(r"[\u4e00-\u9fa5]", body))
            lat = len(re.findall(r"[A-Za-z]", body))
            _img = ""
            for _pat in (r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
                         r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
                         r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']'):
                _m = re.search(_pat, html_text, re.I)
                if _m and _m.group(1).startswith("http"):
                    _img = _m.group(1)
                    break
            _img = _img_ok_url(_img)
            if not _img:
                try:
                    _img = _pick_img(html_text, it["url"])
                except Exception:
                    _img = ""
            if _body_ok(it, body):
                it["image"] = _img
                if _img:
                    stats["img_ok"] = stats.get("img_ok", 0) + 1
                it["body"] = body[:8000]
                it["body_len"] = max(han, lat)
                stats["body_ok"] += 1
                _ph(it.get("host"), "body_ok")
            else:
                it["body"] = ""
                it["body_len"] = 0
                it["title_only"] = 1
        except Exception as e:
            it["body"] = ""
            it["body_len"] = 0
            it["title_only"] = 1
            _ph(it.get("host"), "fail")
            print("BODY-SKIP %s %s" % (it["url"][:60], str(e)[:40]))
        # 英文/外文原文：就地机翻成中文，翻不出来就不回传（中文研判写不出英文料的深度）
        if (it.get("body_len") or 0) >= BODY_MIN and len(re.findall(r"[\u4e00-\u9fa5]", it.get("body") or "")) >= BODY_MIN and zh_ratio(it.get("body") or "") < 0.5:
            tr = translate_zh(it.get("body") or "")
            if tr and zh_ratio(tr) >= 0.5:
                it["body_orig"] = it["body"][:1200]
                it["body"] = tr
                it["body_len"] = len(tr)
                it["translated"] = 1
            else:
                it["body"] = ""
                it["body_len"] = 0
                it["title_only"] = 1
        time.sleep(0.3)

    # 有正文的排前面，方便服务器先吃好的
    picked.sort(key=lambda x: -int(x.get("body_len") or 0))
    keep = []
    for x in picked:
        if (x.get("body_len") or 0) < BODY_MIN:
            stats["drop_short"] = stats.get("drop_short", 0) + 1
            _ph(x.get("host"), "drop_short")
            continue
        # TITLE_REPAIR 先修 slug 标题，再做串台校验
        if _SLUG.match((x.get("title") or '').strip()):
            x["title"] = repair_title(x.get("title"), x.get("body"))
        # ① 串台/样板门：标题必须真的在正文里出现
        if not title_in_body(x.get("title", ""), x.get("body", "")):
            stats["drop_offtopic"] = stats.get("drop_offtopic", 0) + 1
            _ph(x.get("host"), "drop_offtopic")
            continue
        # ② 硬事实：机构 / 金额 / 代号 至少一项
        f = extract_facts(x.get("body", ""))
        x["facts"] = f
        x["fact_n"] = len(f["orgs"]) + len(f["amts"]) + len(f["codes"])
        if x["fact_n"] == 0:
            stats["drop_nofact"] = stats.get("drop_nofact", 0) + 1
            _ph(x.get("host"), "drop_nofact")
            continue
        # 主题质心分：只做排序与标记，不设硬门（避免繁体源与短稿被误杀）
        x["topic_raw"] = topic_score(x.get("body", ""))
        _tn_en = trust_score(x.get("body", ""), str(x.get("name") or x.get("source") or ""), str(x.get("host") or ""))
        if _tn_en is not None:
            x["topic_n"] = _tn_en
            stats["en_trust"] = stats.get("en_trust", 0) + 1
        else:
            x["topic_n"] = topic_norm(x["topic_raw"])
        keep.append(x)
    # 跨索引页去重：同一篇文章常被 recent/external/edited 同时列出
    _seen, _uniq = set(), []
    for x in keep:
        u = (x.get("url") or "").split("?")[0].rstrip("/").lower()
        if not u or u in _seen:
            continue
        _seen.add(u)
        _uniq.append(x)
    stats["dedup_removed"] = len(keep) - len(_uniq)
    keep = _uniq
    # 事实多的排前面：服务器按顺序吃，先消化证据最足的
    keep.sort(key=lambda x: (-x.get("fact_n", 0), -x.get("topic_n", 0), -int(x.get("body_len") or 0)))
    stats["items"] = len(keep)
    _tv = sorted([x.get("topic_n", 0) for x in keep]) or [0]
    stats["topic_avg"] = round(sum(_tv) / len(_tv), 3)
    stats["topic_med"] = round(_tv[len(_tv) // 2], 3)
    stats["topic_low"] = sum(1 for v in _tv if v < 0.1)
    stats["fact_ok"] = sum(1 for x in keep if x.get("fact_n", 0) >= 2)
    out = {"shard": a.shard, "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "stats": stats, "per_host": per_host, "rows": keep}
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
