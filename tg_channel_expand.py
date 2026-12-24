#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Telegram 频道裂变：从频道名 → 抓公开网页预览 → 提取外链与转发关系。

为什么这条路成立（前面两次都失败的原因）：
- 从正文提取 t.me 失败：链接不在正文，在 items.url 字段（4,577 条全部命中）；
- 从正文提取外链失败：频道消息正文里的链接被剥掉了。
- 但 t.me/s/<channel> 是 Telegram 官方的**公开网页预览**，无需登录、无需 API，
  页面里既有消息正文的完整外链，也有「Forwarded from X」的转发来源标注。

所以这条线一次解决两件事：
1. 频道 → 频道（转发关系，即之前缺的 forward_from）；
2. 频道 → 外链域名（人在群里转的链接，质量远高于文章正文引用）。
"""
import concurrent.futures as cf
import json
import re
import sys
import urllib.parse

import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Accept-Language": "en,zh;q=0.9"}

DROP = re.compile(r"(t\.me|telegram|facebook|twitter|x\.com|instagram|youtube|youtu\.be|tiktok|"
                  r"reddit|discord|bsky|mastodon|whatsapp|linkedin|pinterest|"
                  r"google|gstatic|doubleclick|cloudflare|amazonaws|"
                  r"bit\.ly|tinyurl|goo\.gl|t\.co|is\.gd|ow\.ly)", re.I)

MSG_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
FWD_RE = re.compile(r'Forwarded from\s*<a[^>]*href="https://t\.me/([A-Za-z0-9_]+)"', re.I)
LINK_RE = re.compile(r'href="(https?://[^"]+)"', re.I)


def strip_tags(s):
    return re.sub(r"<[^>]+>", "", s)


def fetch_channel(ch):
    """抓频道公开预览页，返回 (外链域名集合, 转发来源频道集合, 消息数)"""
    url = f"https://t.me/s/{ch}"
    domains, fwds, n = set(), set(), 0
    try:
        r = requests.get(url, headers=UA, timeout=20)
        if r.status_code != 200:
            return None
        html = r.text
        if 'tgme_channel_info' not in html:
            return None
        n = html.count('class="tgme_widget_message_wrap')
        for m in FWD_RE.finditer(html):
            fwds.add(m.group(1).lower())
        for blk in MSG_RE.findall(html):
            for raw in LINK_RE.findall(blk):
                try:
                    h = urllib.parse.urlparse(raw).netloc.lower().replace("www.", "")
                except Exception:
                    continue
                if not h or "." not in h or DROP.search(h):
                    continue
                if h == "t.me":
                    continue
                domains.add(h)
        return domains, fwds, n
    except Exception:
        return None


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "tg_channels.json"
    out = sys.argv[2] if len(sys.argv) > 2 else "tg_expand_result.json"
    chans = json.load(open(src, encoding="utf-8"))
    if isinstance(chans, dict):
        chans = list(chans.keys())
    chans = [c.lower() for c in chans]
    print(f"待探频道 {len(chans)} 个", flush=True)

    dom_of, fwd_of, alive = {}, {}, {}
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for ch, res in zip(chans, ex.map(fetch_channel, chans)):
            if res is None:
                continue
            doms, fwds, n = res
            alive[ch] = n
            if doms:
                dom_of[ch] = sorted(doms)
            if fwds:
                fwd_of[ch] = sorted(fwds)
            print(f"  {ch[:32]:32s} 消息{n:3d} 外链域{len(doms):2d} 转发源{len(fwds):2d}", flush=True)

    # 同引统计：域名被几个不同频道引用
    cited = {}
    for ch, doms in dom_of.items():
        for d in doms:
            cited.setdefault(d, set()).add(ch)
    rows = sorted([{"host": d, "channels": len(v), "by": sorted(v)[:6]} for d, v in cited.items()],
                  key=lambda x: -x["channels"])

    # 转发关系里出现、但不在我方频道池的新频道
    known = set(chans)
    new_ch = {}
    for ch, fwds in fwd_of.items():
        for f in fwds:
            if f not in known:
                new_ch.setdefault(f, set()).add(ch)
    new_rows = sorted([{"channel": c, "forwarded_by": len(v), "by": sorted(v)[:6]}
                       for c, v in new_ch.items()], key=lambda x: -x["forwarded_by"])

    json.dump({"probed": len(chans), "alive": len(alive), "domains": rows,
               "new_channels": new_rows, "raw": {"domains": dom_of, "forwards": fwd_of}},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"\n存活频道 {len(alive)}/{len(chans)}  外部域名 {len(rows)}  新频道候选 {len(new_rows)}")
    print("\n=== 被 2 个以上频道共同引用 ===")
    for r in [x for x in rows if x["channels"] >= 2][:25]:
        print(f"  {r['host']:40s} 被 {r['channels']:2d} 个频道引用")
    print("\n=== 转发关系里发现的新频道（前20）===")
    for r in new_rows[:20]:
        print(f"  {r['channel']:34s} 被 {r['forwarded_by']:2d} 个已有频道转发")


if __name__ == "__main__":
    main()
