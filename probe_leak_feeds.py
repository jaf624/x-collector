# -*- coding: utf-8 -*-
"""一次性探针：验证调查报道/泄露文件类站点 RSS 可达性与条目数。
只做 HEAD/GET 与 <item> 计数，不抓正文、不存内容。结果写 data/leak_feeds_probe.json
"""
import json, os, re, ssl, urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

CAND = [
    ("OCCRP", "https://www.occrp.org/en/feed"),
    ("OCCRP-rs", "https://www.occrp.org/en/rss"),
    ("ICIJ", "https://www.icij.org/feed/"),
    ("Bellingcat", "https://www.bellingcat.com/feed/"),
    ("GIJN", "https://gijn.org/feed/"),
    ("FinanceUncovered", "https://www.financeuncovered.org/rss/"),
    ("FinanceUncovered-feed", "https://www.financeuncovered.org/feed"),
    ("FollowTheMoney", "https://www.ftm.eu/rss"),
    ("PaperTrail", "https://www.papertrailmedia.org/rss"),
    ("PaperTrail-feed", "https://www.papertrailmedia.org/feed"),
    ("EIC", "https://eic.network/feed"),
    ("GeckoProject", "https://thegeckoproject.org/feed"),
    ("GeckoProject-rss", "https://thegeckoproject.org/rss/"),
    ("DDoSecrets", "https://www.ddosecrets.com/rss"),
    ("TransparencyIntl", "https://www.transparency.org/en/rss"),
    ("TaxJusticeNetwork", "https://taxjustice.net/feed/"),
    ("Mongabay", "https://news.mongabay.com/feed/"),
    ("OrganizedCrimeIndex", "https://globalinitiative.net/feed/"),
    ("OCCRP-aleph", "https://aleph.occrp.org/"),
    ("Sentry", "https://thesentry.org/feed/"),
]


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                              "Accept": "application/rss+xml,application/xml,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.status, r.read(400000).decode("utf-8", "ignore")


res = {"probed_at": __import__("datetime").datetime.utcnow().isoformat() + "Z", "feeds": {}}
for name, url in CAND:
    rec = {"url": url}
    try:
        st, body = get(url)
        items = re.findall(r"<item[\s\S]*?</item>", body)
        ents = re.findall(r"<entry[\s\S]*?</entry>", body)
        rec["status"] = st
        rec["items"] = len(items) or len(ents)
        t = re.search(r"<title>(.*?)</title>", body)
        rec["title"] = (t.group(1).strip()[:60] if t else "")
        d = re.findall(r"<pubDate>(.*?)</pubDate>", body)[:1] or re.findall(r"<updated>(.*?)</updated>", body)[:1]
        rec["latest"] = d[0][:30] if d else ""
    except Exception as e:
        rec["err"] = repr(e)[:120]
    res["feeds"][name] = rec
    print(name, rec.get("status"), rec.get("items"), rec.get("err", ""), flush=True)

os.makedirs("data", exist_ok=True)
json.dump(res, open("data/leak_feeds_probe.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("LEAK_PROBE_DONE")