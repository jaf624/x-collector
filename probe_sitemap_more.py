# -*- coding: utf-8 -*-
"""sitemap 扩站：从候选清单里探出可用 sitemap，把站点池从 68 扩到 150+。

对每个候选 host：
  1. 取 robots.txt 找 Sitemap: 行（可能有多个）
  2. 没有就试 /sitemap.xml、/sitemap_index.xml
  3. 是 sitemapindex → 展开前 6 个子 sitemap，累加 <loc> 数
  4. 是 urlset → 直接数 <loc>，取最新 <lastmod>
  5. 只要至少 200 条 URL 就算可用

用法: python3 probe_sitemap_more.py <输出路径> [--limit N]
"""
import datetime
import gzip
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# 候选池：智库 / 政府 / 军事 / 媒体 / 科技 / 能源 / 开源情报
CAND = [
    # ---- 智库 ----
    ("csis.org", "thinktank"), ("rand.org", "thinktank"), ("carnegieendowment.org", "thinktank"),
    ("atlanticcouncil.org", "thinktank"), ("heritage.org", "thinktank"), ("hudson.org", "thinktank"),
    ("ecfr.eu", "thinktank"), ("chathamhouse.org", "thinktank"), ("iiss.org", "thinktank"),
    ("lowyinstitute.org", "thinktank"), ("aspistrategist.org.au", "thinktank"),
    ("orfonline.org", "thinktank"), ("cepa.org", "thinktank"), ("fpri.org", "thinktank"),
    ("gmfus.org", "thinktank"), ("newamerica.org", "thinktank"), ("cnas.org", "thinktank"),
    ("jamestown.org", "thinktank"), ("fas.org", "thinktank"), ("nti.org", "thinktank"),
    ("usip.org", "thinktank"), ("crisisgroup.org", "thinktank"), ("smallarmssurvey.org", "thinktank"),
    ("merics.org", "thinktank"), ("thinkchina.sg", "thinktank"), ("asiasociety.org", "thinktank"),
    ("eastasiaforum.org", "thinktank"), ("thediplomat.com", "media"), ("foreignpolicy.com", "media"),
    ("foreignaffairs.com", "media"), ("warontherocks.com", "thinktank"),
    # ---- 政府 / 官方 ----
    ("www.state.gov", "gov"), ("www.defense.gov", "gov"), ("www.whitehouse.gov", "gov"),
    ("www.congress.gov", "gov"), ("www.nato.int", "gov"), ("www.dfat.gov.au", "gov"),
    ("www.mofa.go.jp", "gov"), ("www.mfa.gov.sg", "gov"), ("www.mea.gov.in", "gov"),
    ("dfa.gov.ph", "gov"), ("www.mofa.gov.vn", "gov"), ("www.justice.gov", "gov"),
    ("www.treasury.gov", "gov"), ("www.commerce.gov", "gov"), ("www.fbi.gov", "gov"),
    ("www.cia.gov", "gov"), ("www.dni.gov", "gov"), ("www.dhs.gov", "gov"),
    ("www.cisa.gov", "gov"), ("www.nsa.gov", "gov"), ("www.gchq.gov.uk", "gov"),
    ("www.icij.org", "media"), ("www.uscirf.gov", "gov"),
    # ---- 军事 / 防务 ----
    ("www.defensenews.com", "mil"), ("breakingdefense.com", "mil"), ("www.thedefensepost.com", "mil"),
    ("www.military.com", "mil"), ("www.twz.com", "mil"), ("www.navalnews.com", "mil"),
    ("www.defenseone.com", "mil"), ("www.c4isrnet.com", "mil"), ("www.airforcetimes.com", "mil"),
    ("www.armytimes.com", "mil"), ("www.navytimes.com", "mil"), ("www.marinecorpstimes.com", "mil"),
    ("www.janes.com", "mil"), ("www.army-technology.com", "mil"), ("www.naval-technology.com", "mil"),
    ("www.airforce-technology.com", "mil"), ("www.19fortyfive.com", "mil"),
    ("www.militarytimes.com", "mil"), ("www.defenceconnect.com.au", "mil"),
    ("www.japantimes.co.jp", "media"), ("www3.nhk.or.jp", "media"),
    # ---- 主流媒体 ----
    ("www.reuters.com", "media"), ("apnews.com", "media"), ("www.bloomberg.com", "media"),
    ("www.ft.com", "media"), ("www.wsj.com", "media"), ("www.scmp.com", "media"),
    ("www.politico.com", "media"), ("www.axios.com", "media"), ("thehill.com", "media"),
    ("www.nbcnews.com", "media"), ("www.npr.org", "media"), ("edition.cnn.com", "media"),
    ("www.bbc.com", "media"), ("www.theguardian.com", "media"), ("www.dw.com", "media"),
    ("www.france24.com", "media"), ("www.rfi.fr", "media"), ("www.asahi.com", "media"),
    ("mainichi.jp", "media"), ("www.yomiuri.co.jp", "media"), ("www.nikkei.com", "media"),
    ("www.koreaherald.com", "media"), ("www.koreatimes.co.kr", "media"), ("en.yna.co.kr", "media"),
    ("www.channelnewsasia.com", "media"), ("www.todayonline.com", "media"),
    ("www.thehindu.com", "media"), ("indianexpress.com", "media"),
    ("www.hindustantimes.com", "media"), ("timesofindia.indiatimes.com", "media"),
    ("udn.com", "media"), ("www.chinatimes.com", "media"), ("www.setn.com", "media"),
    ("www.benarnews.org", "media"), ("www.voanews.com", "media"),
    ("www.irrawaddy.com", "media"), ("www.bangkokpost.com", "media"),
    ("www.straitstimes.com", "media"), ("www.malaymail.com", "media"),
    # ---- 科技 / 网络 ----
    ("thehackernews.com", "osint"), ("therecord.media", "osint"), ("cyberscoop.com", "osint"),
    ("krebsonsecurity.com", "osint"), ("www.bleepingcomputer.com", "osint"),
    ("www.theregister.com", "media"), ("arstechnica.com", "media"), ("techcrunch.com", "media"),
    ("semiengineering.com", "media"), ("www.eetimes.com", "media"), ("www.tomshardware.com", "media"),
    ("www.lightreading.com", "media"), ("www.fiercewireless.com", "media"),
    # ---- 能源 / 供应链 ----
    ("oilprice.com", "energy"), ("www.argusmedia.com", "energy"), ("www.spglobal.com", "energy"),
    ("www.supplychaindive.com", "energy"), ("www.freightwaves.com", "energy"),
    ("www.worldoil.com", "energy"), ("www.rigzone.com", "energy"),
    # ---- 开源情报 / 冲突监测 ----
    ("www.bellingcat.com", "osint"), ("informnapalm.org", "osint"),
    ("www.acleddata.com", "osint"), ("ucdp.uu.se", "osint"),
    ("www.conflictarm.com", "osint"),
]


def fetch(url, timeout=12, maxbytes=2_000_000):
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "application/xml,text/xml,*/*",
            "Accept-Language": "en-US,en;q=0.9"})
        r = urllib.request.urlopen(req, timeout=timeout)
        b = r.read(maxbytes)
        if b[:2] == b"\x1f\x8b":
            b = gzip.decompress(b)
        return r.status, b.decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return -1, ""


def smaps_from_robots(host):
    st, txt = fetch("https://%s/robots.txt" % host, timeout=8, maxbytes=200_000)
    if st != 200:
        return []
    return [m.group(1).strip() for m in re.finditer(r"(?im)^\s*Sitemap:\s*(\S+)", txt)][:4]


def probe_one(host):
    urls = smaps_from_robots(host)
    for p in ("/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml", "/news-sitemap.xml"):
        urls.append("https://%s%s" % (host, p))
    best = None
    for sm in urls:
        st, body = fetch(sm)
        if st != 200 or "<" not in body:
            continue
        is_index = "<sitemapindex" in body
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)
        if not locs:
            continue
        n = 0
        latest = ""
        if is_index:
            for sub in locs[:4]:
                st2, b2 = fetch(sub, timeout=12)
                if st2 != 200:
                    continue
                n += len(re.findall(r"<loc>", b2))
                for lm in re.findall(r"<lastmod>\s*([0-9T:\-\+\.Z]+)", b2)[-3:]:
                    if lm > latest:
                        latest = lm
        else:
            n = len(locs)
            lms = re.findall(r"<lastmod>\s*([0-9T:\-\+\.Z]+)", body)
            latest = max(lms) if lms else ""
        if best is None or n > best["urls"]:
            best = {"sitemap": sm, "urls": n, "latest": latest[:10], "is_index": is_index}
    return best


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/sitemap_more.json"
    limit = 999
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    ok, bad = [], []
    cand = CAND[:limit]
    print("并发探测 %d 个 host（12 线程）..." % len(cand))
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(probe_one, h): (h, ct) for h, ct in cand}
        for fu in as_completed(futs):
            host, cat = futs[fu]
            try:
                b = fu.result()
            except Exception:
                b = None
            if b and b["urls"] >= 200:
                b.update(host=host, cat=cat)
                ok.append(b)
                print("  OK  %-32s %8d  %s" % (host, b["urls"], b["latest"]))
            else:
                bad.append({"host": host, "urls": (b or {}).get("urls", 0)})
                print("  --  %-32s %s" % (host, (b or {}).get("urls", 0)))
    print("=== 可用 %d / 探测 %d，URL 池 %d ===" %
          (len(ok), len(CAND[:limit]), sum(x["urls"] for x in ok)))
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                   "probed": len(CAND[:limit]), "usable": len(ok),
                   "url_pool": sum(x["urls"] for x in ok),
                   "sites": ok, "failed": bad}, f, ensure_ascii=False, indent=1)
    print("写出", outp)


if __name__ == "__main__":
    main()
