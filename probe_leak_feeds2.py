# -*- coding: utf-8 -*-
"""第二批探针：泄露文件/调查报道类站点 RSS（补第一批 20 家里的缺口）。"""
import json, os, re, ssl, urllib.request, datetime

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE

CAND = [
    ("TheExamination", "https://www.theexamination.org/feed"),
    ("SourceMaterial", "https://source-material.org/feed"),
    ("GlobalWitness", "https://www.globalwitness.org/en/rss/"),
    ("WNNews", "https://whistleblowernetworknews.com/feed/"),
    ("POGO", "https://www.pogo.org/feed"),
    ("MuckRock", "https://www.muckrock.com/news/feeds/latest/"),
    ("TwReporter", "https://www.twreporter.org/a/rss"),
    ("NewsMarket", "https://www.newsmarket.com.tw/feed/"),
    ("TheNewsLens", "https://www.thenewslens.com/rss"),
    ("OCCRP-daily", "https://www.occrp.org/en/daily/rss"),
    ("FTM-rssxml", "https://www.ftm.eu/rss.xml"),
    ("PaperTrail-rssxml", "https://www.papertrailmedia.org/rss.xml"),
    ("Gecko-rssxml", "https://thegeckoproject.org/rss.xml"),
    ("EIC-rss", "https://eic.network/rss"),
    ("FU-rssxml", "https://www.financeuncovered.org/rss.xml"),
    ("TI-news", "https://www.transparency.org/en/rss/news"),
    ("OpenSecrets", "https://www.opensecrets.org/rss"),
    ("AlJazeeraInvest", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("ICIJ-invest", "https://www.icij.org/investigations/feed/"),
    ("OCCRP-partners", "https://www.occrp.org/en/partners/feed"),
]


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
        "Accept": "application/rss+xml,application/xml,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.status, r.read(400000).decode("utf-8", "ignore")


res = {"probed_at": datetime.datetime.utcnow().isoformat() + "Z", "feeds": {}}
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
json.dump(res, open("data/leak_feeds_probe2.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("LEAK_PROBE2_DONE")