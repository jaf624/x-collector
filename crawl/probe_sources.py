# -*- coding: utf-8 -*-
"""源探测：判定一个域能否作为采集源（sitemap / feed / 正文可取）。
用法: python3 probe_sources.py <out.json>
"""
import sys, json, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

GOV = """whitehouse.gov state.gov defense.gov commerce.gov bis.gov treasury.gov energy.gov dhs.gov
cisa.gov justice.gov trade.gov usitc.gov fas.usda.gov ofac.treasury.gov
gov.uk mod.gov.uk fcdo.gov.uk dsit.gov.uk
ec.europa.eu eeas.europa.eu consilium.europa.eu ecb.europa.eu
nato.int un.org iaea.org wto.org imf.org worldbank.org oecd.org bis.org fatf-gafi.org unctad.org unodc.org interpol.int
mod.go.jp mofa.go.jp meti.go.jp mnd.go.kr mofa.go.kr
mea.gov.in mod.gov.in dfat.gov.au defence.gov.au forces.gc.ca
auswaertiges-amt.de bmwk.de bmvg.de bundesregierung.de
diplomatie.gouv.fr defense.gouv.fr government.nl defensie.nl
mfa.gov.sg mindef.gov.sg dfa.gov.ph mfa.gov.vn kemlu.go.id mfa.gov.tr gov.pl""".split()

MIL = """defensenews.com breakingdefense.com warontherocks.com navalnews.com usni.org twz.com
airandspaceforces.com military.com janes.com army.mil navy.mil af.mil defenseone.com
c4isrnet.com defensedaily.com aviationweek.com""".split()

THINK = """csis.org rand.org brookings.edu carnegieendowment.org carnegieeurope.eu atlanticcouncil.org
cnas.org stimson.org wilsoncenter.org cset.georgetown.edu merics.org rhg.com ecfr.eu
chathamhouse.org iiss.org sipri.org rusi.org clingendael.org bruegel.org piie.com cfr.org
fpri.org hudson.org heritage.org aei.org gmfus.org newamerica.org lowyinstitute.org
aspistrategist.org.au eastasiaforum.org thediplomat.com foreignaffairs.com foreignpolicy.com
lawfaremedia.org justsecurity.org""".split()

ENERGY = """iea.org eia.gov opec.org argusmedia.com mining.com spglobal.com fastmarkets.com
benchmarkminerals.com oilprice.com rigzone.com upstreamonline.com rivieramm.com
tradewindsnews.com hellenicshippingnews.com gcaptain.com""".split()

CYBER = """therecord.media cyberscoop.com bleepingcomputer.com krebsonsecurity.com schneier.com
darkreading.com thehackernews.com securityweek.com""".split()

MEDIA = """reuters.com apnews.com bloomberg.com ft.com wsj.com economist.com axios.com politico.com
politico.eu thehill.com asia.nikkei.com scmp.com japantimes.co.jp koreatimes.co.kr
koreaherald.com straitstimes.com channelnewsasia.com thehindu.com taipeitimes.com
focustaiwan.tw""".split()

SEEDS = [(h, "gov") for h in GOV] + [(h, "mil") for h in MIL] + [(h, "thinktank") for h in THINK] \
      + [(h, "energy") for h in ENERGY] + [(h, "cyber") for h in CYBER] + [(h, "media") for h in MEDIA]

SESS = requests.Session(); SESS.headers.update(UA)

def get(u, timeout=12):
    try:
        r = SESS.get(u, timeout=timeout, allow_redirects=True)
        return r
    except Exception:
        return None

def find_sitemap(host):
    """返回 (sitemap_url, url_count)"""
    cands = []
    rb = get(f"https://{host}/robots.txt", 10)
    if rb is not None and rb.status_code == 200:
        for m in re.finditer(r"(?im)^\s*sitemap:\s*(\S+)", rb.text):
            cands.append(m.group(1).strip())
    for p in ("/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml", "/sitemap1.xml", "/news-sitemap.xml"):
        cands.append(f"https://{host}{p}")
    seen = set()
    for u in cands:
        if u in seen: continue
        seen.add(u)
        r = get(u, 12)
        if r is None or r.status_code != 200: continue
        t = r.text or ""
        if "<urlset" in t:
            n = t.count("<loc>")
            if n: return u, n
        elif "<sitemapindex" in t:
            subs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", t)
            total = 0
            for su in subs[:3]:
                r2 = get(su, 12)
                if r2 is not None and r2.status_code == 200:
                    total += (r2.text or "").count("<loc>")
            if total: return u, total * max(1, len(subs) // max(1, min(3, len(subs))))
    return None, 0

def find_feed(host):
    for p in ("/feed", "/rss", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml", "/feeds/all.rss", "/news/feed"):
        r = get(f"https://{host}{p}", 10)
        if r is None or r.status_code != 200: continue
        t = (r.text or "")[:3000]
        if "<rss" in t or "<feed" in t or "<rdf:RDF" in t:
            n = t.count("<item>") or t.count("<entry>")
            return f"https://{host}{p}", n
    return None, 0

def probe(item):
    host, cat = item
    rec = {"host": host, "cat": cat, "sitemap": None, "sitemap_n": 0,
           "feed": None, "feed_n": 0, "home_ok": False, "final_host": host}
    r = get(f"https://{host}/", 12)
    if r is not None and r.status_code < 400:
        rec["home_ok"] = True
        rec["final_host"] = urlparse(r.url).netloc.lower().replace("www.", "")
    else:
        r2 = get(f"http://{host}/", 12)
        if r2 is not None and r2.status_code < 400:
            rec["home_ok"] = True
            rec["final_host"] = urlparse(r2.url).netloc.lower().replace("www.", "")
    if not rec["home_ok"]:
        rec["verdict"] = "dead"
        return rec
    try:
        sm, smn = find_sitemap(rec["final_host"])
        rec["sitemap"], rec["sitemap_n"] = sm, smn
    except Exception:
        pass
    try:
        fd, fdn = find_feed(rec["final_host"])
        rec["feed"], rec["feed_n"] = fd, fdn
    except Exception:
        pass
    rec["verdict"] = "sitemap" if rec["sitemap_n"] >= 200 else ("feed" if rec["feed"] else "weak")
    return rec

def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "probe_sources.json"
    res = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=24) as ex:
        futs = {ex.submit(probe, it): it for it in SEEDS}
        for f in as_completed(futs):
            try:
                res.append(f.result())
            except Exception as e:
                h, c = futs[f]
                res.append({"host": h, "cat": c, "verdict": "error", "err": str(e)[:80]})
    res.sort(key=lambda x: -(x.get("sitemap_n") or 0))
    from collections import Counter
    v = Counter(r.get("verdict") for r in res)
    json.dump({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "elapsed_s": round(time.time() - t0, 1),
               "total": len(res), "verdicts": dict(v), "rows": res},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("探测完成", len(res), dict(v), f"{time.time()-t0:.0f}s -> {out}")

if __name__ == "__main__":
    main()
