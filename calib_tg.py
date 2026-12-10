# -*- coding: utf-8 -*-
"""探活门槛校准：拿已知能出料的频道，量出真实的"中文字符占比"分布。
目的：验证 telegram_bulk / promote 里 zh>=0.05 的门槛是否误杀了真中文频道。
输出 data/tg_calib.json，只打印统计量，不打印频道名。
"""
import json, os, re, statistics as st, urllib.request
import telegram_collect as tc

CTX, UA = tc.CTX, tc.UA
ZH = re.compile(r"[\u4e00-\u9fff]")
CFG = "targets/telegram.json"


def get(u, timeout=15):
    req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return urllib.request.urlopen(req, timeout=timeout, context=CTX).read().decode("utf-8", "ignore")


def main():
    cfg = json.load(open(CFG, encoding="utf-8"))
    names = []
    for c in cfg.get("business_channels", []):
        names.append(c["name"] if isinstance(c, dict) else c)
    for c in cfg.get("watch_channels", []):
        names.append(c["name"] if isinstance(c, dict) else c)
    names = list(dict.fromkeys(names))

    rows = []
    for n in names:
        rec = {"n": n}
        try:
            p = get("https://t.me/s/" + n)
            rec["bytes"] = len(p)
            rec["zh"] = round(len(ZH.findall(p)) / max(1, len(p)), 4)
            rec["posts"] = len(re.findall('class="tgme_widget_message_date"', p))
            # 正文可见字符占比（去掉标签后）
            txt = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", p)
            txt = re.sub(r"<[^>]+>", " ", txt)
            txt = re.sub(r"\s+", " ", txt)
            rec["text_len"] = len(txt)
            rec["zh_text"] = round(len(ZH.findall(txt)) / max(1, len(txt)), 4)
        except Exception as e:
            rec["err"] = repr(e)[:60]
        rows.append(rec)

    ok = [r for r in rows if r.get("zh") is not None]
    zh = sorted(r["zh"] for r in ok)
    zt = sorted(r["zh_text"] for r in ok if r.get("zh_text") is not None)
    posts = [r.get("posts", 0) for r in ok]

    def q(a, p):
        if not a:
            return 0
        k = min(len(a) - 1, max(0, int(round((len(a) - 1) * p))))
        return a[k]

    res = {
        "channels": len(rows), "probed_ok": len(ok),
        "zh_p10": q(zh, .1), "zh_p25": q(zh, .25), "zh_p50": q(zh, .5), "zh_p75": q(zh, .75),
        "zh_min": zh[0] if zh else 0, "zh_max": zh[-1] if zh else 0,
        "zh_text_p10": q(zt, .1), "zh_text_p50": q(zt, .5),
        "posts_p10": q(posts, .1), "posts_p50": q(posts, .5),
        "below_005": sum(1 for x in zh if x < 0.05),
        "below_003": sum(1 for x in zh if x < 0.03),
        "below_002": sum(1 for x in zh if x < 0.02),
        "detail": rows,
    }
    os.makedirs("data", exist_ok=True)
    json.dump(res, open("data/tg_calib.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[calib] 探测频道", res["channels"], "成功", res["probed_ok"], flush=True)
    print("[calib] 中文占比分位 p10=%.4f p25=%.4f p50=%.4f p75=%.4f min=%.4f max=%.4f" % (
        res["zh_p10"], res["zh_p25"], res["zh_p50"], res["zh_p75"], res["zh_min"], res["zh_max"]), flush=True)
    print("[calib] 正文层中文占比 p10=%.4f p50=%.4f" % (res["zh_text_p10"], res["zh_text_p50"]), flush=True)
    print("[calib] 低于0.05的频道数 %d / %d；低于0.03 %d；低于0.02 %d" % (
        res["below_005"], res["probed_ok"], res["below_003"], res["below_002"]), flush=True)
    print("[calib] 页内帖子数 p10=%d p50=%d" % (res["posts_p10"], res["posts_p50"]), flush=True)
    print("CALIB_DONE", flush=True)


if __name__ == "__main__":
    main()