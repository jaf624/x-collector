# -*- coding: utf-8 -*-
"""sitemap 扩站 第二批：140 -> 160+ 的补齐候选。

复用 probe_sitemap_more.py 的探测逻辑（robots/sitemap/子 sitemap）。
用法: python3 probe_sitemap_b2.py <输出路径>
"""
import datetime
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from probe_sitemap_more import probe_one

CAND2 = [
    # 智库 / 战略研究
    ("www.stimson.org", "thinktank"), ("cftni.org", "thinktank"),
    ("defensepriorities.org", "thinktank"), ("www.nbr.org", "thinktank"),
    ("csbaonline.org", "thinktank"), ("www.bruegel.org", "thinktank"),
    ("www.carnegiecouncil.org", "thinktank"), ("www.iss.europa.eu", "thinktank"),
    ("www.clingendael.org", "thinktank"), ("www.swp-berlin.org", "thinktank"),
    # 情报 / 安全专业媒体
    ("intelnews.org", "osint"), ("thecipherbrief.com", "osint"),
    ("www.defense-aerospace.com", "mil"), ("www.airandspaceforces.com", "mil"),
    ("www.militaryaerospace.com", "mil"), ("www.defensemirror.com", "mil"),
    # 网络安全
    ("www.thecyberwire.com", "osint"), ("www.securityweek.com", "osint"),
    ("www.darkreading.com", "osint"), ("www.cybereason.com", "osint"),
    # 欧洲 / 俄语区英文
    ("www.euractiv.com", "media"), ("www.politico.eu", "media"),
    ("meduza.io", "media"), ("www.themoscowtimes.com", "media"),
    ("kyivindependent.com", "media"),
    # 南亚 / 东南亚
    ("theprint.in", "media"), ("scroll.in", "media"), ("www.rappler.com", "media"),
    ("www.nationthailand.com", "media"), ("vietnamnews.vn", "media"),
    # 台港
    ("www.taiwannews.com.tw", "media"), ("focustaiwan.tw", "media"),
    ("www.hk01.com", "media"),
    # 中东
    ("www.middleeasteye.net", "media"), ("www.al-monitor.com", "media"),
    # 供应链 / 航运
    ("www.joc.com", "energy"), ("www.supplychainbrain.com", "energy"),
    ("www.hellenicshippingnews.com", "energy"),
    # 芯片 / 科技产业
    ("www.techinsights.com", "media"), ("www.digitimes.com", "media"),
    ("www.eenewseurope.com", "media"),
]


def main():
    outp = sys.argv[1] if len(sys.argv) > 1 else "out/sitemap_more2.json"
    ok, bad = [], []
    print("并发探测 %d 个候选站（10 线程）..." % len(CAND2))
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(probe_one, h): (h, ct) for h, ct in CAND2}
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
    print("=== 可用 %d / %d，URL 池 %d ===" % (len(ok), len(CAND2), sum(x["urls"] for x in ok)))
    with open(outp, "w", encoding="utf-8") as f:
        json.dump({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                   "probed": len(CAND2), "usable": len(ok),
                   "url_pool": sum(x["urls"] for x in ok),
                   "sites": ok, "failed": bad}, f, ensure_ascii=False, indent=1)
    print("写出", outp)


if __name__ == "__main__":
    main()
