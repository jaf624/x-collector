#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bulk 探活失败归因诊断：只输出计数与状态码分布，不打印任何正文/标题。"""
import os, re, json, collections
from concurrent.futures import ThreadPoolExecutor
import telegram_collect as tc
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
ZH = re.compile(r'[\u4e00-\u9fff]')
ids = json.load(open(os.path.join(ROOT, "data", "discovered_ids.json"), encoding="utf-8"))
cur = json.load(open(os.path.join(ROOT, "data", "tg_bulk_cursor.json"), encoding="utf-8"))
pos = cur.get("pos", 0) % len(ids)
sample = ids[max(0, pos - 400):max(0, pos - 400) + 200] or ids[:200]


def one(n):
    try:
        req = urllib.request.Request("https://t.me/s/" + n,
                                     headers={"User-Agent": tc.UA, "Accept-Language": "zh-CN"})
        r = urllib.request.urlopen(req, timeout=12, context=tc.CTX)
        code = r.getcode()
        body = r.read().decode("utf-8", "ignore")
    except Exception as e:
        return ("EXC:" + type(e).__name__, 0, 0.0, 0.0, 0, len(n))
    t = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", body)
    t = re.sub(r"<[^>]+>", " ", t); t = re.sub(r"\s+", " ", t)
    zt = len(ZH.findall(t)) / max(1, len(t))
    zh = len(ZH.findall(body)) / max(1, len(body))
    lv = len(re.findall('class="tgme_widget_message_date"', body))
    reason = "ok_short" if len(body) < 2000 else ("zh_fail" if not (zt >= .20 or (zt >= .08 and len(t) > 2000) or zh >= .03) else ("lv_fail" if lv < 2 else "pass_pre"))
    return (reason, len(body), round(zh, 4), round(zt, 4), lv, len(n))


with ThreadPoolExecutor(max_workers=8) as ex:
    res = list(ex.map(one, sample))
c = collections.Counter(r[0] for r in res)
print("[diag] 样本", len(sample), "归因", json.dumps(dict(c), ensure_ascii=False))
nm = [r[5] for r in res]
print("[diag] 用户名长度分布", json.dumps(dict(collections.Counter(nm)), ensure_ascii=False))
ok = [r for r in res if r[1] > 0]
if ok:
    ln = sorted(r[1] for r in ok)
    print("[diag] 页面字节 p10/p50/p90", ln[len(ln)//10], ln[len(ln)//2], ln[len(ln)*9//10])
    print("[diag] posts>0 占比", round(sum(1 for r in res if r[4] > 0) / len(res), 3))
