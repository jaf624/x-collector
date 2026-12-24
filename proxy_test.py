# -*- coding: utf-8 -*-
import urllib.request, urllib.parse, json, time
UA="Mozilla/5.0 (compatible; intelhub-osint/1.0)"
targets={
 "bsky":"https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?q=China&limit=5&sort=latest",
 "reddit":"https://www.reddit.com/r/China/new.json?limit=5",
 "reddit_rss":"https://www.reddit.com/r/China/new/.rss",
 "redlib1":"https://redlib.catsarch.com/r/China/new.json?limit=5",
 "redlib2":"https://safereddit.com/r/China/new.json?limit=5",
}
proxies={
 "direct":"{u}",
 "codetabs":"https://api.codetabs.com/v1/proxy?quest={q}",
 "allorigins":"https://api.allorigins.win/raw?url={q}",
 "jina":"https://r.jina.ai/{u}",
}
for tname,turl in targets.items():
    for pname,pt in proxies.items():
        if pname=="jina" and tname.startswith("redlib"): continue
        u=pt.replace("{u}",turl).replace("{q}",urllib.parse.quote(turl,safe=""))
        t0=time.time()
        try:
            r=urllib.request.Request(u,headers={"User-Agent":UA,"Accept":"*/*"})
            with urllib.request.urlopen(r,timeout=12) as f:
                raw=f.read(3000).decode("utf-8","ignore")
            ok=('"post"' in raw or '"data"' in raw or "<feed" in raw or '"children"' in raw)
            print("[%s|%s] %d %.1fs ok=%s %r"%(tname,pname,len(raw),time.time()-t0,ok,raw[:60]))
        except Exception as e:
            print("[%s|%s] FAIL %.1fs %s"%(tname,pname,time.time()-t0,str(e)[:70]))
