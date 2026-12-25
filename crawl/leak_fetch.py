#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""leak_fetch.py — 泄密/解密档案站列表页抓取（泄露文件线主通道）

为什么不用 feed：Wikileaks、DDoSecrets、DocumentCloud、Public Intelligence
都验证过没有可用 RSS（404/403/HTML 页），feed 线接不进来。
改为直接解析列表页，取条目链接与标题，再回抓正文。

v2（本轮）：
  1. 加导航噪声黑名单 —— v1 把 ddosecrets.org/about 之类抓成条目（18 条里一半是导航页）
  2. 加 Referer/Origin 头 —— Cryptome 对裸 UA 返 403
  3. 站点从 5 个扩到 10 个，补国安向：GWU 国安档案、The Black Vault、DataBreaches、
     CIA CREST 阅览室、MuckRock 新闻、Offshore Leaks
  4. og:image 缺失时回落到正文首图

输出 out/leak_msgs_0.json（rows 格式，供入库）
用法：python3 crawl/leak_fetch.py [out.json] [--per 12]
"""
import json, os, re, sys, html as htmlmod, datetime
from concurrent.futures import ThreadPoolExecutor
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

SITES = [
    # name, 列表页（多个=翻页取更多新增）, 条目正则, 基址
    ("DDoSecrets", ["https://ddosecrets.org/", "https://ddosecrets.org/datasets/all"],
     r'href="(/(?!static|about|contact|donate|faq|search)[a-z0-9][a-z0-9\-_/]{4,90})"', "https://ddosecrets.org"),
    ("WikiLeaks", ["https://wikileaks.org/-Leaks-.html", "https://wikileaks.org/"],
     r'href="(https?://wikileaks\.org/(?!static|sites)[^"]{6,120}\.html)"', "https://wikileaks.org"),
    ("PublicIntelligence", ["https://publicintelligence.net/", "https://publicintelligence.net/page/2/"],
     r'href="(https://publicintelligence\.net/[a-z0-9\-]{6,80}/)"', "https://publicintelligence.net"),
    ("Cryptome", ["http://cryptome.org/", "https://cryptome.org/"],
     r'href="((?!https?:)[a-z0-9\-_]{4,40}\.htm)"', "http://cryptome.org/"),
    ("ICIJ", ["https://www.icij.org/investigations/", "https://www.icij.org/investigations/page/2/"],
     r'href="(https://www\.icij\.org/investigations/[a-z0-9\-]{4,60}/)"', "https://www.icij.org"),
    # NSArchive 正确栏目是 /postings/*（诊断实测 /briefing-book 已 404）；
    # nsarchive2 老站 NSAEBB 是几千份解密简报书索引，价值最高
    ("NSArchive", ["https://nsarchive.gwu.edu/postings/briefing-books",
                   "https://nsarchive.gwu.edu/postings/all"],
     r'href="(/(?:briefing-book|postings)/[a-z0-9\-]{8,90})"', "https://nsarchive.gwu.edu"),
    # 真实链接是绝对 URL：.../NSAEBB/NSAEBB601-描述slug/，共 544 份，取 href 全串
    ("NSAEBB", ["https://nsarchive2.gwu.edu/NSAEBB/index.html"],
     r'href="([^"]*/NSAEBB\d{3}-[A-Za-z0-9\-]{4,120}/?)"', "https://nsarchive2.gwu.edu"),
    ("BlackVault", ["https://www.theblackvault.com/documentarchive/",
                    "https://www.theblackvault.com/documentarchive/page/2/"],
     r'href="(https://www\.theblackvault\.com/[a-z0-9\-/]{10,110})"', "https://www.theblackvault.com"),
    ("DataBreaches", ["https://www.databreaches.net/", "https://www.databreaches.net/page/2/"],
     r'href="(https://www\.databreaches\.net/archives/\d{4,8})"', "https://www.databreaches.net"),
    ("OffshoreLeaks", ["https://offshoreleaks.icij.org/"],
     r'href="(/[a-z0-9\-/]{6,90})"', "https://offshoreleaks.icij.org"),
]

# 导航/功能页黑名单（路径段命中即丢）
NAV = re.compile(
    r"(^|/)(about|about-us|contact|contacts|donate|donation|privacy|terms|legal|login|signin|sign-in|"
    r"register|account|search|subscribe|newsletter|rss|feed|feeds|tag|tags|category|categories|author|"
    r"authors|page|pages|help|faq|jobs|careers|team|staff|press|media-kit|advertise|cookie|cookies|"
    r"sitemap|index|home|404|wp-|assets|static|images|img|css|js|fonts|uploads|cdn|api|user|users|"
    r"profile|settings|download|donate-now|join|shop|store|cart|checkout|events|calendar|podcast|"
    r"video|videos|photos|gallery|topics|series|projects|resources|services|support|feedback|"
    r"accessibility|disclaimer|imprint|sitemap\.xml|robots\.txt|manifest|favicon)(/|\.|$)", re.I)

SKIP_EXT = re.compile(r"\.(css|js|png|jpe?g|gif|svg|ico|pdf|zip|mp4|mp3|xml|json|woff2?|ttf)$", re.I)
TAG_RE = re.compile(r"<[^>]+>")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
OGIMG_RE = re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I)
DATE_RE = re.compile(r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)', re.I)
FIRSTIMG_RE = re.compile(r'<img[^>]+src=["\'](https?://[^"\']+\.(?:jpe?g|png|webp))["\']', re.I)
BODY_MIN = 300


def get(u, timeout=20, referer=""):
    h = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
         "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}
    if referer:
        h["Referer"] = referer
        h["Origin"] = referer.rstrip("/")
    req = urllib.request.Request(u, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(300000).decode("utf-8", "ignore")


def clean(t):
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", t or "", flags=re.S | re.I)
    t = TAG_RE.sub(" ", t)
    t = htmlmod.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def body_of(page):
    """优先取 <p> 段落聚合：档案站没有 article 语义标签，整页 clean 会把导航/
    页脚/JSON-LD 一起带进来（v1 抓到 6000 字全是导航）。"""
    ps = re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)
    ps = [clean(p) for p in ps]
    ps = [p for p in ps if len(p) >= 60 and not BOILER.search(p)]
    if sum(len(p) for p in ps) >= BODY_MIN:
        return "\n".join(ps)[:6000]
    m = re.search(r"<article[^>]*>(.*?)</article>", page, re.S | re.I)
    seg = m.group(1) if m else page
    return clean(seg)[:6000]


# 标题垃圾：JSON-LD 片段、分类页、纯站名
BAD_TITLE = re.compile(r'(\{\s*"|"\s*:|description|schema|window\.|var\s|All Categories|^Home\b|'
                       r'donate|category index|case files home|'
                       r'^wiki\s*leaks?\s*[-–]|what is wikileaks|^partners$|all (recently )?published|'
                       r'document archive$|/postings/(all|news|briefing-books|sourcebooks|special-exhibits|blog)$|^(Index|Contents|Table of Contents|'
                       r'Search|Archive|Contact|About|News)s?$)', re.I)
# 站点名后缀：条目标题末尾的 " - 站点名" 去掉，避免污染标题
SITE_SUFFIX = re.compile(r'\s+[-–|]\s+(The Black Vault|Distributed Denial of Secrets|'
                         r'WikiLeaks|ICIJ|Public Intelligence|Offshore Leaks|'
                         r'(The )?National Security Archive|nsarchive\.gwu\.edu)\s*$', re.I)
# 正文样板段（搜索提示、cookie、订阅引导）
BOILER = re.compile(r'(press enter to search|cookie|we use cookies|subscribe|sign up for|'
                    r'newsletter|accept all|privacy policy|follow us on)', re.I)


def one_site(args):
    name, lists, pat, base, per = args
    err = ""
    page = ""
    for lst in lists:                      # 多列表页 = 翻页，提高单轮新增
        try:
            page += get(lst, 25, base)
        except Exception as e:
            err = "%s:%s" % (type(e).__name__, str(e)[:30])
    if not page:
        return name, [], err, 0
    urls, seen, navdrop = [], set(), 0
    for m in re.finditer(pat, page):
        u = m.group(1)
        if u.startswith("/"):
            u = base + u
        if not u.startswith("http") or SKIP_EXT.search(u):
            continue
        path = re.sub(r"^https?://[^/]+", "", u)
        if NAV.search(path) or NAV.search(path.rsplit("/", 1)[-1]):
            navdrop += 1
            continue
        if u in seen or len(path) < 6:
            continue
        seen.add(u)
        urls.append(u)
    # 索引型站点（一份索引挂几百份文档）单独给高配额，否则一轮只取到十几份
    cap = {"NSAEBB": 30, "NSArchive": 24, "DDoSecrets": 20}.get(name, per)
    urls = urls[:cap]

    def grab(u):
        try:
            p = get(u, 15, lists[0])
            t = TITLE_RE.search(p)
            title = clean(t.group(1)) if t else ""
            title = SITE_SUFFIX.sub("", title).strip()
            if not title or BAD_TITLE.search(title):
                return None
            b = body_of(p)
            if len(b) < BODY_MIN:
                return None
            im = OGIMG_RE.search(p) or FIRSTIMG_RE.search(p)
            dt = DATE_RE.search(p)
            return {"url": u, "title": (title or b[:60])[:120], "source": name,
                    "published": (dt.group(1)[:25] if dt else ""),
                    "content": b, "image_url": (im.group(1) if im else ""),
                    "image": (im.group(1) if im else ""), "body": b, "body_len": len(b),
                    "route": "leak", "lang": "en"}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = [r for r in ex.map(grab, urls) if r]
    return name, rows, err, navdrop


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "out/leak_msgs_0.json")
    per = 12
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    args = [(n, l, p, b, per) for (n, l, p, b) in SITES]
    with ThreadPoolExecutor(max_workers=5) as ex:
        res = list(ex.map(one_site, args))

    rows, detail = [], {}
    for name, rs, err, nav in res:
        detail[name] = {"ok": len(rs), "navdrop": nav, "err": err}
        rows += rs
    seen, uniq = set(), []
    for r in rows:
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        uniq.append(r)

    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "stats": {"sites": len(SITES), "rows": len(uniq),
                         "with_img": sum(1 for r in uniq if r.get("image_url")),
                         "with_date": sum(1 for r in uniq if r.get("published"))},
               "detail": detail, "rows": uniq},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("站点 %d 个，条目 %d 条（带图 %d，带日期 %d）"
          % (len(SITES), len(uniq),
             sum(1 for r in uniq if r.get("image_url")),
             sum(1 for r in uniq if r.get("published"))))
    for k, v in detail.items():
        print("  %-20s ok=%-3d navdrop=%-3d %s" % (k, v["ok"], v["navdrop"], v["err"]))
    print("->", out)


if __name__ == "__main__":
    main()
