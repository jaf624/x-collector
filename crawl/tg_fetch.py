#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tg_fetch.py — Telegram 公开频道消息抓取（群组线主通道）

背景：库里 route=telegram 的 4,731 条最新停在 2026-09-29，之后断流三个多月。
原因不是没频道，而是只做了"频道→外链"的扩散（tg_channel_expand.py），
没有把 t.me/s/<channel> 的**消息正文**抓成条目。

本脚本：读 tg_channels.json（channel -> 历史计数）→ 抓公开网页预览 → 解析每条消息
        （正文/时间/图片/是否转发）→ 输出 out/tg_msgs_0.json（rows 格式，供入库）。
用法：python3 crawl/tg_fetch.py [out.json] [--per 20]
"""
import json, os, re, sys, html as htmlmod, datetime, time
from concurrent.futures import ThreadPoolExecutor
import urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')
IMG_RE = re.compile(r"background-image:url\('([^']+)'\)")
POST_RE = re.compile(r'data-post="([^"]+)"')
# 原正则抓的是 "Forwarded from" 后面紧跟的文本，但真实页面那一段是
# <div class="tgme_widget_message_forwarded_from"><a href="https://t.me/xxx"><span>频道名</span></a>
# 结果 243 条转发全部抓成 "&nbsp;"，等于群内互推导流一直在吃空数据。
# 改为直接从 href 里取频道 username —— 这才是能拿去做候选池的字段。
FWD_RE = re.compile(r'forwarded_from.{0,600}?href="https?://t\.me/(?:s/)?([A-Za-z0-9_]{3,32})"', re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")

DROP_IMG = re.compile(r"(emoji|sticker|\.svg)", re.I)


def clean(t):
    t = re.sub(r"<br\s*/?>", "\n", t or "")
    t = TAG_RE.sub("", t)
    t = htmlmod.unescape(t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def han(s):
    return len(re.findall(r"[\u4e00-\u9fa5]", s or ""))


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "ignore")


def _parse(page, per):
    out = []
    for seg in page.split('tgme_widget_message_wrap')[1:]:
        m = POST_RE.search(seg)
        if not m:
            continue
        post = m.group(1)                      # channel/12345
        tm = TIME_RE.search(seg)
        tx = TEXT_RE.search(seg)
        body = clean(tx.group(1)) if tx else ""
        if len(body) < 40 and han(body) < 15:
            continue
        im = IMG_RE.search(seg)
        img = im.group(1) if im else ""
        if img and DROP_IMG.search(img):
            img = ""
        fw = FWD_RE.search(seg)
        title = re.sub(r"\s+", " ", body).strip()[:70]
        out.append((post, tm.group(1) if tm else "", body, img,
                    fw.group(1).strip() if fw else ""))
    return out[-per:] if per else out


def fetch(ch, per=20, pages=1, max_age=30):
    """t.me/s/<ch>?before=<msg_id> 可翻页取更早的消息。
    单轮只抓首页时，活跃度低的频道永远只出最新几条；翻 3 页能把单频道覆盖拉到 60 条量级。"""
    url = "https://t.me/s/%s" % ch
    seen, acc = set(), []
    try:
        for _ in range(max(1, pages)):
            page = _get(url)
            got = _parse(page, per)
            fresh = [g for g in got if g[0] not in seen]
            if not fresh:
                break
            for g in fresh:
                seen.add(g[0])
                acc.append(g)
            ids = []
            for g in got:
                tail = g[0].rsplit("/", 1)[-1]
                if tail.isdigit():
                    ids.append(int(tail))
            if not ids:
                break
            url = "https://t.me/s/%s?before=%d" % (ch, min(ids))
    except Exception as e:
        if not acc:
            return ch, [], type(e).__name__
    today = datetime.datetime.now(datetime.timezone.utc).date()
    rows, stale = [], 0
    for post, tm, body, img, fw in acc:
        # 翻页会翻到陈年旧稿（低频频道 3 页能翻到一年前），旧稿进库只堆量不提价值
        if max_age and tm[:10]:
            try:
                d = datetime.date(*map(int, tm[:10].split("-")))
                if (today - d).days > max_age:
                    stale += 1
                    continue
            except Exception:
                pass
        rows.append({
            "url": "https://t.me/%s" % post,
            "title": re.sub(r"\s+", " ", body).strip()[:70],
            "source": ch,
            "published": tm[:25],
            "content": body[:6000],
            "image_url": img, "image": img,
            "body": body[:6000], "body_len": len(body),
            "route": "telegram",
            "lang": "zh" if han(body) >= 10 else "",
            "forwarded_from": fw,
        })
    return ch, rows, ("ok" if not stale else "ok/%d天外丢弃%d" % (max_age, stale))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "out/tg_msgs_0.json")
    per, pages = 20, 1
    if "--per" in sys.argv:
        per = int(sys.argv[sys.argv.index("--per") + 1])
    if "--pages" in sys.argv:
        pages = int(sys.argv[sys.argv.index("--pages") + 1])
    max_age = 30
    if "--max-age" in sys.argv:
        max_age = int(sys.argv[sys.argv.index("--max-age") + 1])
    cf = json.load(open(os.path.join(ROOT, "tg_channels.json"), encoding="utf-8"))
    chans = list(cf.keys()) if isinstance(cf, dict) else cf
    print("频道清单 %d 个，每频道 %d 条 × %d 页，时效窗 %d 天" % (len(chans), per, pages, max_age))

    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(lambda c: fetch(c, per, pages, max_age), chans))

    rows, stats = [], {"chans": len(chans), "ok": 0, "fail": 0, "msgs": 0, "fwd": 0}
    fails = []
    for ch, rs, st in res:
        if st.startswith("ok"):
            stats["ok"] += 1
            rows += rs
            stats["fwd"] += sum(1 for r in rs if r.get("forwarded_from"))
        else:
            stats["fail"] += 1
            fails.append((ch, st))
    # 去重（同 url）
    seen, uniq = set(), []
    for r in rows:
        if r["url"] in seen:
            continue
        seen.add(r["url"])
        uniq.append(r)
    stats["msgs"] = len(uniq)
    stats["with_img"] = sum(1 for r in uniq if r.get("image_url"))

    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "stats": stats, "fails": fails, "rows": uniq},
              open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("频道 ok=%d fail=%d 消息 %d 条（含转发 %d，带图 %d）"
          % (stats["ok"], stats["fail"], stats["msgs"], stats["fwd"], stats["with_img"]))
    if fails:
        print("取不到:", ", ".join("%s(%s)" % (c, s) for c, s in fails[:12]))
    print("->", out)


if __name__ == "__main__":
    main()
