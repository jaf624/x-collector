#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""国际涉华公开舆情聚合（GitHub Actions 无人值守，经 Jina 在美国节点读取公开网页）。

三路：
  1) sections  媒体栏目/首页 -> r.jina.ai(Markdown) 提取最新文章链接（每 6 小时，主力、最新）
  2) topics    s.jina.ai 议题新闻检索（每天 UTC0/12，近 INTEL_DAYS 天）
  3) watch     反华人物账号 / 活动事件 / 新路径手法 / 组织新群追踪（每天 UTC0/12，近 INTEL_WATCH_DAYS 天）
       - Reddit / change.org / 新闻报告站：r.jina.ai 取全文
       - Facebook/Instagram/X/YouTube/Telegram 等抓不到正文的壳：只存搜索快照线索，不烧 token、不编造正文
只读取公开网页 / 公开账号 / 公开请愿，不进入任何非公开社群，不参与、不组织任何活动。

质量层：长度 / 事实要素密度 / 结构 / 广告付费墙 / 标题党 / 近重复通稿 确定性打分。
输出两份：
  data/intel_feed.json   过基础门槛的全量（含社媒线索，带 quality_score / usable / body_from）
  data/intel_brief.json  仅 usable=true 的高信息密度稿，供大模型研判 / 写材料（即"过滤后送模型"那一层）
"""
import os, re, json, ssl, socket, time, html, hashlib, datetime, urllib.request, urllib.parse, urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
FEED = os.path.join(DATA, "intel_feed.json")
BRIEF = os.path.join(DATA, "intel_brief.json")
SRC = os.path.join(ROOT, "targets", "intel_sources.json")
KEY = os.environ.get("JINA_KEY", "").strip()
DAYS = int(os.environ.get("INTEL_DAYS", "3"))
WATCH_DAYS = int(os.environ.get("INTEL_WATCH_DAYS", "7"))
MAX_ART = int(os.environ.get("INTEL_MAX_ART", "120"))
NUM = os.environ.get("INTEL_SEARCH_NUM", "3")
MAX_FEED = int(os.environ.get("INTEL_MAX_FEED", "800"))
MIN_BODY = int(os.environ.get("INTEL_MIN_BODY", "400"))
Q_MIN = int(os.environ.get("INTEL_QUALITY_MIN", "55"))
CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
# 全局 socket 兜底超时（2026-10-19）：防止个别连接在 DNS/SSL/读取阶段挂起，导致整轮 Actions 卡死数小时阻塞调度
# （urlopen 显式传入的 timeout 优先于此，仅对遗漏读取/线程池内请求兜底）
socket.setdefaulttimeout(30)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
# 第 4 路：收藏夹公开机构 RSS（智库/政府/国际媒体/NGO/OSINT），美国节点直连不烧 Jina
INST_SRC = os.path.join(ROOT, "targets", "institute_sources.json")
INST_DAYS = int(os.environ.get("INTEL_INST_DAYS", "7"))        # 机构周报/月报，窗口 7 天
INST_PER_FEED = int(os.environ.get("INTEL_INST_PER_FEED", "20"))  # 每源每轮最多评估条数
INST_MAX = int(os.environ.get("INTEL_INST_MAX", "200"))        # RSS 自带正文（免费）每轮入库上限
INST_DEEP = int(os.environ.get("INTEL_INST_DEEP", "40"))       # 摘要过短需 Jina 深抓的机构稿上限
INST_HN_DEEP = int(os.environ.get("INTEL_INST_HN_DEEP", "30"))  # 权威硬新闻直连源（USNI/防务/矿业/油价/日经等）独立深抓配额，提前跑不被台媒挤掉
MAX_LEAD = int(os.environ.get("INTEL_MAX_LEAD", "20"))         # L类线索源每轮深抓上限
INST_WORKERS = int(os.environ.get("INTEL_INST_WORKERS", "16"))
SEC_WORKERS = int(os.environ.get("INTEL_SECTION_WORKERS", "10"))
MAX_TRANSLATE = int(os.environ.get("INTEL_MAX_TRANSLATE", "25"))  # 每轮对英文硬料补译上限（Google gtx 海外节点）
# 硬新闻源（2026-10-14 扩源）：通讯社/官方公报/中文硬新闻——深读配额优先，确保新闻模式主粮来自可溯源硬新闻
HARD_NEWS_QUOTA = int(os.environ.get("INTEL_HARD_NEWS_QUOTA", "75"))
HARD_NEWS_DOMAINS = (
    "zaobao.com.sg", "cn.nikkei.com", "cn.yna.co.kr", "chinese.kyodonews.net", "cna.com.tw",
    "rfa.org", "abc.net.au", "rcinet.ca", "ftchinese.com", "cn.wsj.com", "chinese.aljazeera.net",
    "storm.mg", "hk01.com", "stheadline.com", "mingpao.com", "cnnews.chosun.com",
    "chinese.joins.com", "scmp.com", "worldjournal.com", "chinatimes.com", "udn.com",
    "malaysiakini.com", "dw.com", "rfi.fr", "reuters.com", "apnews.com", "afp.com",
    "bbc.com", "voachinese.com", "voanews.com", "theinitium.com", "cn.nytimes.com",
    "thediplomat.com", "thewirechina.com", "asiatimes.com", "straitstimes.com",
    "nhk.or.jp", "focustaiwan.tw", "en.yna.co.kr", "english.kyodonews.net", "bloomberg.com",
    "ft.com", "wsj.com", "politico.com", "whitehouse.gov", "state.gov", "commerce.gov",
    "defense.gov", "ustr.gov", "treasury.gov", "ec.europa.eu", "nato.int",
    "meti.go.jp", "mofa.go.jp",
    # 扩源·资源矿产/能源通道/多边/军事/日经英文专线（2026-10-14）
    "asia.nikkei.com", "nikkei.com", "bis.gov", "energy.gov", "wto.org",
    "usgs.gov", "mining.com", "oilprice.com", "iea.org", "usni.org",
    "defensenews.com", "pacom.mil", "imf.org",
    # 扩源·权威直连硬料替代通道（2026-10-19，补路透/AP直连停摆）：共同社/UPI/法24/日本时报/路透社
    "upi.com", "japantimes.co.jp", "france24.com", "reutersagency.com",
    # 扩源·2026-10-19 矿业/能源/军事/科技/智库/财经(海外探活持续更新，补齐海军/防务)
    "navalnews.com", "stripes.com", "breakingdefense.com",
    "miningweekly.com", "kitco.com", "thedrive.com", "naval-technology.com",
    "maritime-executive.com", "argusmedia.com", "theregister.com", "csis.org", "cnbc.com",
    # 扩源·高采用题材（2026-10-28，网络安全/科技/出口管制）
    "bleepingcomputer.com", "arstechnica.com", "federalregister.gov",
    # 扩源·美军各战区/军种一手 RSS + 印度官方（2026-11-12，权威硬新闻同 pacom.mil 放行）
    "centcom.mil", "southcom.mil", "navy.mil", "af.mil", "marines.mil",
    "spaceforce.mil", "northcom.mil", "spacecom.mil", "pib.gov.in")
def is_hardnews_url(u):
    u = (u or "").lower()
    return any(h in u for h in HARD_NEWS_DOMAINS)
# 机构 RSS 按源订阅（非主题检索），在中国相关之外还必须命中"国家安全/地缘战略"主题，
# 否则海外华文/综合媒体的民俗、体育、娱乐、生活、商业软新闻会因含"中国"二字混入。
TOPIC_RE = (
    r"国家安全|国安|情报|间谍|窃密|渗透|反渗透|反间谍|军事|国防|军方|解放军|导弹|战机|歼-|航母|军舰|"
    r"海军|空军|演训|军演|核武|核安全|核弹|核计划|核问题|核不扩散|核裁军|核设施|铀浓缩|"
    r"核谈判|核协议|核项目|拥核|核扩散|核材料|核监督|核武库|网络攻击|网络战|黑客|勒索病毒|数据泄露|数据安全|关键基础设施|"
    r"制裁|出口管制|实体清单|关税|贸易战|脱钩|断供|供应链|半导体|芯片|关键矿产|稀土|台海|台湾|赖清德|"
    r"香港|国安法|新疆|维吾尔|西藏|达赖|南海|仲裁|中共|共产党|极权|威权|抗议|集会|示威|颜色革命|"
    r"分裂|独立|颠覆|政变|军工|军售|北约|印太|第一岛链|认知作战|虚假信息|假消息|舆论战|统战|"
    r"海外警察站|跨境镇压|长臂管辖|人权|民主|自由|法轮功|民运|反共|流亡|二级制裁|投资审查|生物安全|"
    r"无人机|无人艇|卫星|太空|海底电缆|监听|监控|审查|防火墙|地缘|战略竞争|胁迫|灰色地带|混合战|"
    r"情报机构|安全机构|军事基地|防务|国防授权|对台军售|军援|安全协议|军工复合体|"
    r"罢工|工运|维权人士|被捕|拘留|监禁|强迫劳动|海上民兵|民兵船|债务陷阱|一带一路|"
    r"轰炸机|核潜艇|高超音速|军机|运输机|军舰过航|抵近侦察|"
    r"national security|espionage|\bspy\b|spies|spying|intelligence|military|\bpla\b|defen[cs]e|pentagon|"
    r"missile|warship|warplane|fighter jet|aircraft carrier|naval|navy|\bdrone\b|military exercise|"
    r"nuclear|cyber-?attack|ransomware|hacker|data breach|data leak|critical infrastructure|sanction|"
    r"export control|entity list|tariff|trade war|decoupl|supply chain|semiconductor|microchip|\bchip\b|"
    r"critical mineral|rare earth|taiwan|lai ching|hong kong|national security law|xinjiang|uyghur|"
    r"tibet|dalai|south china sea|\bccp\b|chinese communist|authoritarian|protest|rally|demonstration|"
    r"color revolution|secession|\bcoup\b|\bnato\b|aukus|\bquad\b|indo-pacific|first island|"
    r"disinformation|influence operation|united front|transnational repression|overseas police|"
    r"long-arm|human rights|democracy|falun|exile|secondary sanction|investment screening|biosecur|"
    r"autonomous weapon|\buav\b|\busv\b|satellite|submarine cable|surveillance|censorship|"
    r"great firewall|geopolit|strategic competition|coercion|gray zone|hybrid war|arms sale|military aid|"
    r"bomber|stealth|hypersonic|warhead|submarine|destroyer|frigate|\busaf\b|airlift|"
    r"prisoner|detain|dissident|jailed|forced labor|maritime militia|fishing militia|"
    r"debt trap|belt and road|\bbri\b|overseas lending|"
    # 资源矿产/能源通道/航运物流（2026-10-14 补，此前资源矿产/能源/多边连续0）
    r"critical materials?|lithium|cobalt|nickel|copper ore|graphite|gallium|germanium|"
    r"energy security|\boil\b|\bgas\b|\blng\b|natural gas|crude oil|pipeline|petroleum|"
    r"refin(?:ery|ing)|seaborne|shipping lane|sea lane|chokepoint|\bstrait\b|suez|panama|"
    r"canal blockade|\bports?\b|oil tanker|shadow fleet|energy corridor|"
    r"能源安全|石油|天然气|原油|油气|管道|能源通道|锂矿|钴矿|镍矿|铜矿|石墨|镓|锗|"
    r"关键材料|航运|海运|海峡|运河|港口|油轮|马六甲|红海|能源运输|海上通道"
)
# 软新闻/非情报内容（综合华文/宣传/生活站噪声）：标题命中即不收，除非标题同时含硬安全词
SOFT_TITLE_RE = (
    r"联赛|裁判|球赛|世界杯|英超|西甲|意甲|德甲|中超|澳超|NBA|CBA|比分|赛季|球员|球星|健身|瑜伽|"
    r"生肖|星座|运势|风水|算命|面相|手相|禁忌|忌讳|嫁娶|婚嫁|喜事|黄道|吉日|养生|长寿|食谱|菜谱|"
    r"美食|小吃|厨房|阳台|收纳|装修|旅游攻略|明星|艺人|演员|歌手|综艺|票房|真人秀|绯闻|八卦|网红|"
    r"带货|团购|网购|独角兽|房产|房价|婆媳|夫妻|情感|大跃进|文革|文化大革命|亩产|三年自然灾害|"
    r"饥荒|往事|秘闻|野史|红朝|帝王|皇帝|清朝|明朝|古代|考古|古墓|养生茶|广场舞|"
    r"九一三|林彪|红卫兵|知青|批斗|四人帮|毛泽东|反右|大饥荒|大字报|上山下乡|投名状|"
    r"golf|perfume|fragrance|celebrity|red carpet|weather|sanitation|ramadan|eid|diwali|"
    r"christmas tree|holiday season|recipe|restaurant review|fashion week|"
    r"efemérides|efemerides|aniversario|calendario|hoy en la historia|"
    r"cricket|wicket|innings|batsman|bowler|stumps|premier league|la liga|serie a|"
    r"长篇小说|小说连载|连载小说|言情|玄幻小说|武侠小说|"
    r"horoscope|zodiac|feng shui|recipe|kitchen|celebrity|hollywood|kardashian|soap opera|"
    r"\bnfl\b|\bnba\b|premier league|referee|box office|gossip"
)
# 硬安全词：标题含这些则豁免软新闻过滤（如"外交抵制奥运""台海军事"）
HARD_TITLE_RE = (
    r"台湾|台海|香港|新疆|西藏|南海|制裁|关税|导弹|战机|航母|核武|核安全|间谍|网络攻击|军售|军演|"
    r"演训|出口管制|实体清单|供应链|半导体|芯片|关键矿产|脱钩|认知作战|颜色革命|海上民兵|"
    r"taiwan|hong kong|xinjiang|tibet|south china sea|sanction|tariff|missile|fighter|carrier|"
    r"nuclear|espionage|\bspy\b|cyber-?attack|arms sale|military exercise|export control|"
    r"semiconductor|supply chain|decoupl|submarine|hypersonic|"
    r"中美|美中|中美关系|施压|较量|博弈|黎智英|反送中|占中|通缉|判刑|抓捕|引渡|流亡|反对派|"
    r"人权报告|宗教自由|政治犯|被捕|拘押|制裁名单|贸易谈判|台海局势|两岸"
)
# 标题级涉华词表（中性的国家/地区/机构/经济外交规范名与缩写，繁简 + 英文）
TITLE_CHINA_RE = (
    r"中国|中共|中方|中美|中俄|中英|中日|中欧|中非|驻华|对华|涉华|北京|台北|台海|台湾|香港|澳门|"
    r"新疆|西藏|習近平|习近平|王毅|华春莹|解放军|解放軍|两岸|兩岸|两会|兩會|金砖|金磚|上合|"
    r"华为|華為|中芯|腾讯|騰訊|抖音|字节|新华社|新華社|环球时报|環球時報|CGTN|工商银行|工商銀行|"
    r"中華|中华|大陸|大陆|華語|华语|漢語|中文|國安法|国安法|"
    r"china|chinese|beijing|xi jinping|\bccp\b|\bprc\b|taiwan|taipei|hong kong|macau|macao|"
    r"xinjiang|tibet|huawei|\btiktok\b|cgtn|xinhua|\bicbc\b|brics|\bsco\b|"
    r"shanghai cooperation|communist party|\bpla\b|sino-|renminbi|\byuan\b|hongkonger|"
    r"alibaba|tencent|bytedance|shein|pinduoduo|\bdidi\b"
)
# 印太军事围堵强关联（HARD_NEWS 行业稿专用，2026-10-21 修复检误杀）。
# 大量防务硬稿标题/正文前部不直接出现 China，但实为针对中国的印太盟友军事部署
# （澳 Ghost Shark 无人潜艇、美陆军 AUSA 印太无人机、五角大楼 force posture、韩美同盟、菲 EDCA 基地）。
# 放行条件：强军事部署词 与 印太定向词 同时命中；欧洲/中东/非洲纯动态即便提及韩制装备也排除。
INDO_HOT_RE = re.compile(
    r"indo-pacific|indopacific|south china sea|taiwan strait|first island|second island|"
    r"philippines|philippine|luzon|subic|\bedca\b|guam|okinawa|ryukyu|darwin|"
    r"aukus|taiwan(?!ese\s+food)|"
    r"印太|南海|台海|台湾海峡|第一岛链|第二岛链|菲律宾|关岛|冲绳|琉球|达尔文",
    re.I)
INDO_ALLY_RE = re.compile(
    r"japan|japanese|korea|korean|australia|australian|hawaii|hawaiian|\bquad\b|日本|韩国|澳大利亚|澳洲",
    re.I)
EURO_EX_RE = re.compile(
    r"norway|norwegian|ukraine|ukrainian|russia|russian|turkey|turkish|mediterranean|baltic|"
    r"poland|polish|romania|german|france|french|britain|british|\buk\b|europe|european|\bnato\b|"
    r"finland|sweden|denmark|netherlands|italy|italian|spain|israel|gaza|iran|middle east|"
    r"red sea|houthi|yemen|syria|africa|libya|arctic|"
    r"挪威|乌克兰|俄罗斯|俄方|土耳其|地中海|波罗的海|波兰|德国|法国|英国|欧洲|北约|中东|红海|非洲|北极",
    re.I)
MIL_POSTURE_RE = re.compile(
    r"force posture|deploy|deployment|deployed|troops?|garrison|\bbases?\b|"
    r"missile|submarine|warship|warplane|fighter|bomber|\bdrone\b|\buav\b|\busv\b|"
    r"military exercise|joint drill|joint exercise|buildup|build-up|littoral|patrol|reinforce|"
    r"deterr|posture|arsenal|defense spending|defence spending|procurement|alliance|"
    r"部署|增兵|导弹|潜艇|无人机|无人艇|军舰|战舰|战机|轰炸机|军事基地|演训|联合演习|巡航|威慑|防务开支|军购|同盟",
    re.I)


# 付费账户余额是否已耗尽（402 InsufficientBalance）。一旦确认，本run内全部走匿名免费层，
# 避免每次请求先撞402再重试，拖慢整轮采集。
_BALANCE_DEAD = False

# 主动限速（2026-11-02）：匿名免费层速率上限 20 次/分钟（响应头 x-ratelimit-limit: 20;w=60）。
# 撞限后再被动退避既慢又浪费请求，改为在发送前主动节流，留余量按 18 次/分钟（间隔≈3.4 秒）。
# 仅作用于走 http() 的 Jina 请求；feed_get/resolve_gnews 不经过 http，保持高速不受影响。
_RATE_INTERVAL = float(os.environ.get("INTEL_JINA_INTERVAL", "3.4"))  # 匿名两次请求最小间隔（秒）；0=关闭
_rate_lock = threading.Lock()
_last_jina_ts = [0.0]

def _rate_gate(anonymous):
    if not anonymous or _RATE_INTERVAL <= 0:
        return  # 付费层无 20/分钟限制，不节流
    with _rate_lock:
        now = time.monotonic()
        wait = _last_jina_ts[0] + _RATE_INTERVAL - now
        if wait > 0:
            time.sleep(wait)
        _last_jina_ts[0] = time.monotonic()

def _build_headers(accept, extra_headers, anonymous):
    h = {"Accept": accept, "User-Agent": UA}
    if not anonymous and KEY:
        h["Authorization"] = "Bearer " + KEY
    if extra_headers:
        h.update(extra_headers)
    return h

def _open_once(url, headers, timeout):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.status, r.read().decode("utf-8", "ignore"), dict(r.headers)

def http(url, accept, timeout=120, extra_headers=None):
    """Jina HTTP 封装。
    - 付费账户余额不足(402)：自动降级匿名免费层，并在本run内记住该状态；
    - 匿名层限流(429)：有限退避重试，避免直接丢料。
    成功返回 (status, body, headers)；其余错误照常向上抛出。"""
    global _BALANCE_DEAD
    anonymous = _BALANCE_DEAD or not KEY
    _rate_gate(anonymous)
    try:
        return _open_once(url, _build_headers(accept, extra_headers, anonymous), timeout)
    except urllib.error.HTTPError as e:
        if e.code == 402 and not anonymous:
            _BALANCE_DEAD = True
            print("[jina] 付费账户余额不足(402)，本轮降级匿名免费层: %s" % url[:70], flush=True)
            _rate_gate(True)
            try:
                return _open_once(url, _build_headers(accept, extra_headers, True), timeout)
            except urllib.error.HTTPError as e2:
                if e2.code == 429:
                    return _retry_429(url, accept, extra_headers, timeout)
                raise
        if e.code == 429:
            return _retry_429(url, accept, extra_headers, timeout)
        raise

def _retry_429(url, accept, extra_headers, timeout, tries=2):
    for i in range(tries):
        wait = 6 * (i + 1)
        print("[jina] 匿名层限流(429)，%d秒后重试(%d/%d): %s" % (wait, i + 1, tries, url[:60]), flush=True)
        time.sleep(wait)
        try:
            return _open_once(url, _build_headers(accept, extra_headers, True), timeout)
        except urllib.error.HTTPError as e3:
            if e3.code != 429:
                raise
    raise urllib.error.HTTPError(url, 429, "rate limited after retries", None, None)


def reader(target_url, accept="text/plain", browser_retry=True, force_engine=False):
    """Jina Reader 深抓。首次用默认引擎；若返回正文明显过短（JS壳/反爬只给摘要，
    如 OilPrice 等站常 <600 字被误判低质），自动用浏览器引擎重渲染重抓一次，取更长者。
    浏览器引擎慢且耗 token，仅在首抓过短（<1200 字符）时触发，避免拖慢全量。
    force_engine=True：该源被 WAF/Cloudflare 标记，首抓即走无头浏览器引擎。"""
    def _do(engine=False):
        eh = None
        if engine:
            eh = {"X-Engine": "browser", "X-Timeout": "60", "X-No-Cache": "true"}
        try:
            st, body, hdr = http("https://r.jina.ai/" + target_url, accept,
                                 timeout=75 if engine else 120, extra_headers=eh)
            return st, body, hdr.get("x-usage-tokens", "?")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "ignore")[:200], "?"
        except Exception as e:
            return None, "EXC " + repr(e)[:160], "?"
    st, body, tok = _do(force_engine)
    if browser_retry and st == 200 and body and not body.startswith("EXC") and len(body) < 1200:
        st2, body2, tok2 = _do(engine=True)
        if st2 == 200 and body2 and not body2.startswith("EXC") and len(body2) > len(body) + 200:
            print(f"  ↻ browser引擎重抓成功 {len(body)}→{len(body2)} {target_url[:60]}", flush=True)
            return st2, body2, tok2
    # 反爬 403/401：Cloudflare/WAF 挑战或机房 IP 被拦，默认引擎过不去，自动切无头浏览器引擎重抓一次
    if browser_retry and st in (403, 401) and not force_engine:
        print(f"  ↻ {st} 反爬，browser引擎重试 {target_url[:60]}", flush=True)
        st2, body2, tok2 = _do(engine=True)
        if st2 == 200 and body2 and not body2.startswith("EXC"):
            return st2, body2, tok2
    return st, body, tok


def gnews_search_free(query, after, num=None, resolve_cap=6):
    """免费议题检索：Google News RSS（零 token、不受 Jina 额度约束）。

    2026-12-01 新增：JINA_KEY 欠费(402)后 s.jina.ai 只能走 20RPM 匿名层，535 条议题每轮必超时。
    这里用 news.google.com/rss/search 免费拿标题+摘要，再逐条还原原文 URL（还原失败的丢弃，
    不留 news.google.com 死链）。返回结构与 s.jina.ai 的 data 项对齐，供现有循环直接消费。
    """
    num = num or NUM
    q = f"{query} after:{after}" if after else query
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    st, body = feed_get(u, timeout=18)
    if st != 200 or not body:
        return [], "?"
    try:
        its = parse_rss_items(body, u)[:num]
    except Exception:
        return [], "?"
    if not its:
        return [], "0"
    _cap = min(num, resolve_cap)

    def _one(it):
        real = resolve_gnews_url(it["link"]) or ""
        return real if real and "news.google.com" not in real else ""

    with ThreadPoolExecutor(max_workers=4) as _ex:
        reals = list(_ex.map(_one, its[:_cap]))
    out = []
    for it, real in zip(its[:_cap], reals):
        if not real:
            continue
        out.append({"url": real, "title": it["title"],
                    "description": (it["text"] or "")[:3000],
                    "content": (it["text"] or "")[:3000],
                    "date": str(it["date"] or ""), "publishedTime": ""})
    return out, "0(gnews)"


def search(query, after, num=NUM):
    """议题检索：默认走免费 GNews RSS；显式 INTEL_SEARCH_ENGINE=jina 或免费通道空结果时回退 Jina。"""
    _eng = os.environ.get("INTEL_SEARCH_ENGINE", "free").lower()
    if _eng != "jina":
        items, tok = gnews_search_free(query, after, num)
        if items:
            return items, tok
    q = urllib.parse.quote(f"{query} after:{after}")
    try:
        st, body, hdr = http(f"https://s.jina.ai/{q}?num={num}", "application/json", timeout=90)
        return json.loads(body).get("data", []) or [], hdr.get("x-usage-tokens", "?")
    except urllib.error.HTTPError as e:
        print(f"[search] HTTP {e.code} {query[:40]}", flush=True)
        return [], "?"
    except Exception as e:
        print(f"[search] fail {query[:40]} {str(e)[:100]}", flush=True)
        return [], "?"


def norm(base, u):
    """把 Markdown 里各种形态的链接归一为绝对 URL（补协议/根路径）。"""
    u = (u or "").strip()
    if u.startswith(("http://", "https://")):
        return u
    if u.startswith("//"):
        return "https:" + u
    if re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/|$)", u):
        if u.startswith("reuters.com/"):
            u = "www." + u
        return "https://" + u
    if u.startswith("/"):
        p = urllib.parse.urlparse(base)
        return f"{p.scheme}://{p.netloc}{u}"
    return urllib.parse.urljoin(base, u)


def host_of(u):
    try:
        return urllib.parse.urlparse(u).netloc.lower().replace("www.", "")
    except Exception:
        return ""


def in_any(u, domains):
    h = host_of(u)
    return any(d in h for d in domains)


# ---------- 日期 ----------
def pick_date(*texts):
    for t in texts:
        if not t:
            continue
        m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", t)
        if m:
            return _date(m.group(1), m.group(2), m.group(3))
        m = re.search(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", t)
        if m:
            return _date(m.group(1), m.group(2), m.group(3))
        m = re.search(r"(20\d{2})(\d{2})(\d{2})", t)
        if m:
            return _date(m.group(1), m.group(2), m.group(3))
    return None


def _date(y, mo, d):
    try:
        return datetime.date(int(y), int(mo), int(d))
    except Exception:
        return None


def fresh(dt, days=DAYS):
    if dt is None:
        return False
    delta = (datetime.datetime.utcnow().date() - dt).days
    return -1 <= delta <= days


# ---------- 正文清洗 ----------
_MENU = re.compile(r"^\s*\*?\*?\s*\[.{0,32}\]\(https?://[^)]*\)\s*$")
_NOISE = ("Powered by", "Print Options", "无障碍", "跳转到", "下一页", "上一页",
          "Google Translate", "translate.google", "此图片内容敏感", "点击显示", "Markdown Content",
          "URL Source:", "请稍等", "player-spinner")


def clean_article(md):
    mt = re.search(r"^Title:\s*(.+)$", md, re.M)
    mp = re.search(r"^Published Time:\s*(.+)$", md, re.M)
    title = mt.group(1).strip() if mt else ""
    pub = mp.group(1).strip() if mp else ""
    body = md.split("Markdown Content:", 1)[-1]
    lines = []
    for ln in body.splitlines():
        s = ln.strip()
        if not s:
            lines.append("")
            continue
        if s.startswith("!["):
            continue
        if _MENU.match(s) and len(s) < 80:
            continue
        if any(k in s for k in _NOISE):
            continue
        lines.append(ln.rstrip())
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return title, pub, text[:12000]


# ---------- 质量层（确定性打分，不调用大模型、零额外 token） ----------
_ORG_ZH = re.compile(r"(部|委|局|署|院|府|军|党|盟|会|组织|协会|基金会|大学|研究所|使馆|外交部|国防部|国会|议会|"
                     r"联盟|阵线|运动|政府|警方|官员|部长|总统|主席|领导人|法院|检察|国安|情报)")
_ORG_EN = re.compile(r"(?i)(ministry|department|congress|parliament|senate|council|committee|government|"
                     r"officials?|minister|president|secretary|pentagon|state dept|ngo|coalition|alliance|"
                     r"activists?|protesters?|dissident|police|court|agency|nato|embassy|regulator|lawmaker)")
_MARKET = re.compile(r"(?i)(buy now|click to buy|subscribe now|sign up now|shop now|free trial|立即下单|"
                     r"马上购买|关注领取|加微信|扫码进群|联系客服|包邮|优惠券)")


def _trigrams(s):
    s = re.sub(r"\s+", "", s)[:320]
    return set(s[i:i + 3] for i in range(len(s) - 2))


def is_duplicate(text, existing):
    t = _trigrams(text)
    if len(t) < 24:
        return False
    for g in existing:
        union = len(t | g)
        if union and len(t & g) / union >= 0.55:
            return True
    return False


def quality_score(text, junk_re, paywall_re, ad_re):
    """返回 (0-100 分, 是否硬付费墙, 原因列表)。事实要素越密、结构越完整越高；广告/付费墙/标题党扣分。"""
    n = len(text)
    score, why = 0, []
    # 1) 长度 0-30
    score += 30 if n >= 1800 else 22 if n >= 1000 else 14 if n >= 600 else 6
    # 2) 事实要素 0-35：数字 / 引语 / 机构专有词
    score += min(len(re.findall(r"\d", text)) // 3, 12)
    score += min(len(re.findall(r"[“\"「『]", text)) * 4, 10)
    score += min((len(_ORG_ZH.findall(text)) + len(_ORG_EN.findall(text))) * 2, 13)
    # 3) 结构 0-15
    paras = [p for p in text.split("\n") if len(p.strip()) > 20]
    sents = len(re.findall(r"[。！？.!?]", text))
    if len(paras) >= 5:
        score += 8
    if sents >= 12:
        score += 7
    # 4) 广告 / 付费墙 / 营销（扣分 / 硬标记）
    if paywall_re.search(text):
        score -= 30; why.append("paywall")
    score -= min(len(ad_re.findall(text)) * 8, 24)
    score -= min(len(junk_re.findall(text)) * 2, 8)
    # 5) 标题党 / 情绪密度
    if n > 0:
        emo = text.count("!") + text.count("！") + text.count("?") + text.count("？")
        if emo / max(n / 100, 1) > 6:
            score -= 8; why.append("clickbait")
    if _MARKET.search(text):
        score -= 15; why.append("marketing")
    return max(0, min(100, score)), ("paywall" in why), why


def load_json(path):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:
            return []
    return []


def feed_get(url, timeout=12):
    """直连公开 RSS/Atom（不走 Jina，零 token）。wp-json 源按 JSON 协商。"""
    ua_hdr = {
        "User-Agent": UA,
        "Accept": ("application/json, */*" if "wp-json" in (url or "")
                   else "application/rss+xml, application/atom+xml, application/xml, */*")}
    try:
        req = urllib.request.Request(url, headers=ua_hdr)
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.status, r.read(2_000_000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return None, ""


def plain_get(url, timeout=12, accept="text/html,application/xhtml+xml,*/*"):
    """零 Jina 直连（不过限速闸门）。用于栏目页 HTML 抽取，绕开匿名层 20RPM 瓶颈。"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                                   "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"})
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            return r.status, r.read(1_500_000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return None, ""


class _ParaExtractor(HTMLParser):
    """轻量正文提取：跳过脚本/导航/页脚等，按块级标签切分，收集候选段落。"""
    _SKIP = ("script", "style", "nav", "footer", "header", "aside", "form", "noscript")
    _BLOCK = ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "article", "section")

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.parts, self.cur = [], []

    def _flush(self):
        t = "".join(self.cur).strip()
        if t:
            self.parts.append(t)
        self.cur = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self.skip += 1
        if tag in self._BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in self._SKIP and self.skip:
            self.skip -= 1
        if tag in self._BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self.cur.append(data)


def direct_fetch(url, timeout=20):
    """免费原文直读（不经过 Jina、零 token）：直接拉原文 HTML，用段落密度提取正文。
    真实可溯源；对 JS 渲染/反爬站点可能失败，返回 (0,"") 由调用方回退 Jina。"""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*"})
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
            raw = r.read(3_000_000).decode("utf-8", "ignore")
        p = _ParaExtractor(); p.feed(raw); p._flush()
        good = []
        for x in p.parts:
            x = re.sub(r"\s+", " ", x).strip()
            if len(x) >= 40 or (len(x) >= 25 and ("." in x or "。" in x or "," in x)):
                good.append(x)
        text = "\n".join(good).strip()
        return (200, text) if len(text) >= 120 else (0, "")
    except Exception:
        return (0, "")


# ==== sitemap 通道（2026-12-01）====
# 动因：Jina 付费额度耗尽(402)后，GNews 的 articles 跳转链已无法还原（resolve 全失败），
# Bing site: 只在部分站生效、Mojeek 403、Yahoo 500、GDELT 共享 IP 429 限速，
# 搜索类通道全部不可用。改为直接读站点自带的 news-sitemap/sitemap：
# 返回真实原文 URL + publication_date/lastmod，免费无限、无需跳转还原，403 反爬站也常不挡 sitemap。
# 区域/国别源准入词表（site_index 专用）：政军经动向 + 涉华词，替代过严的主题安全化门。
# 2026-12-01 实测：68 条 sitemap/首页候选里，拉美社会新闻（球赛/地震/车祸）与纯地方消息
# 过不了 topic.search，但也把"政变/军演/制裁/矿产/选举"这类真材料一起拦掉了（最终仅 1 条入库）。
SITE_TOPIC_RE = re.compile(
    r"coup|junta|martial law|military exercise|drill|troops|deploy|missile|warship|naval|"
    r"air strike|ceasefire|militant|insurgent|terror|attack|border|incursion|clash|conflict|"
    r"sanction|embargo|tariff|export control|rare earth|mineral|lithium|cobalt|copper|nickel|"
    r"oil|gas pipeline|refinery|port|strait|blockade|election|referendum|protest|opposition|"
    r"parliament|impeach|corruption|surveillance|censorship|cyberattack|ransomware|espionage|"
    r"spy|intelligence|semiconductor|chip|satellite|nuclear|uranium|arms sale|defense|"
    r"procurement|NATO|BRICS|SCO|ASEAN|Belt and Road|infrastructure|debt|IMF|currency|"
    r"central bank|inflation|strike|union|migrant|refugee|"
    r"政变|军演|军售|导弹|军舰|冲突|制裁|关税|出口管制|稀土|矿产|锂|钴|铜|镍|石油|天然气|"
    r"管道|炼厂|港口|海峡|封锁|选举|公投|抗议|反对派|议会|弹劾|腐败|监控|审查|网络攻击|"
    r"间谍|情报|芯片|半导体|卫星|核|铀|采购|北约|金砖|上合|东盟|一带一路|债务|货币|央行|"
    r"通胀|边境|恐袭|武装|中国|中共|中国|china|chinese|北京|华为|台海|新疆|西藏|香港", re.I)

_SM_PATHS = ("/news-sitemap.xml", "/sitemap.xml", "/sitemap-news.xml",
             "/sitemap_index.xml", "/wp-sitemap.xml", "/wp-sitemap-posts-post-1.xml",
             "/arc/outboundfeeds/sitemap-index.xml", "/sitemap/news.xml", "/news/sitemap.xml",
             "/sitemap-index.xml", "/post-sitemap.xml", "/sitemap.xml.gz")
# 注：robots.txt 自声明 sitemap 优先（见 _sm_from_robots），路径字典只作兜底；
# /arc/outboundfeeds/ 覆盖 Arc XP 平台的美国主流媒体，/wp-sitemap.xml 覆盖新版 WordPress。
_SM_SKIP_RE = re.compile(
    r"/(tag|tags|category|categories|author|authors|page|pages|search|topic|topics|label|"
    r"labels|archive|archives|about|contact|privacy|terms|feed|rss|shop|cart|login|"
    r"centers|center|programs|programmes|projects|staff|people|team|events|careers|"
    r"subscribe|newsletter|podcast|video|videos|gallery|index\.html?)(/|$)|\.(jpg|png|pdf|mp4|zip)$", re.I)


def _sm_is_article(u):
    """判断 sitemap 里的 URL 是不是文章页：带年月路径、或长标题 slug、或纯数字文章 ID。"""
    p = urllib.parse.urlparse(u).path
    if re.search(r"/(19|20)\d{2}[/_-](\d{1,2})?[/_-]?", p):
        return True
    seg = [x for x in p.split("/") if x]
    last = seg[-1] if seg else ""
    last = re.sub(r"\.(html?|php|shtml|aspx)$", "", last)
    if len(seg) >= 3 and len(last) >= 26:
        return True
    if re.search(r"\d{5,}", last):
        return True
    return False


def _sm_parse(body, cut, cap=60):
    """从 sitemap XML 抽 (url, date) 列表：优先 news:publication_date，回退 lastmod。"""
    out, seen_ = [], set()
    for blk in re.findall(r"<url>[\s\S]{0,1500}?</url>", body):
        m = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", blk)
        if not m:
            continue
        u = m.group(1).strip().replace("&amp;", "&")
        dm = re.search(r"<(?:[a-z]+:)?(?:publication_date|lastmod)>\s*([0-9T:\-+Z ]+)", blk)
        ds = dm.group(1).strip()[:10] if dm else ""
        if not ds:                      # sitemap 没写日期时从 URL 的 /YYYY/MM/ 反推（旧稿直接剔掉）
            ym = re.search(r"/(19|20)(\d{2})[/_-](\d{1,2})(?:[/_-]|$)", u)
            if ym:
                ds = "%s%s-%02d-01" % (ym.group(1), ym.group(2), int(ym.group(3)))
        if ds and ds < cut:
            continue
        if not ds:
            continue
        # URL 自带年月比 lastmod 旧很多的（如 /2024/02/）一律剔除：那是站点的历史归档页。
        _ym = re.search(r"/(19|20)(\d{2})[/_-](\d{1,2})(?:[/_-]|$)", u)
        if _ym and ("%s%s-%02d" % (_ym.group(1), _ym.group(2), int(_ym.group(3)))) < cut[:7]:
            continue
        if _SM_SKIP_RE.search(u) or len(u) < 30 or u.count("/") < 3:
            continue
        if not _sm_is_article(u):
            continue
        if u in seen_:
            continue
        seen_.add(u)
        out.append((u, ds))
    out.sort(key=lambda x: x[1], reverse=True)
    return out[:cap]


def site_home_links(host, cap=24):
    """sitemap 拿不到时的兜底：抓站点首页 HTML，用锚文本当标题抽文章链接（同域、排除栏目页）。"""
    st, body = plain_get("https://" + host + "/", timeout=12)
    if st != 200 or len(body) < 2000:
        return []
    host_re = re.compile(r"(?:https?://)?(?:www\.)?%s/" % re.escape(host), re.I)
    out, seen_ = [], set()
    for m in re.finditer(r'<a\s[^>]*href="([^"#]+)"[^>]*>([\s\S]{0,220}?)</a>', body):
        u = m.group(1).strip()
        txt = re.sub(r"<[^>]+>", " ", m.group(2))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt.startswith(("http", "/")) or len(txt) < 18:
            continue
        if u.startswith("/"):
            u = "https://" + host + u
        if not host_re.search(u) or _SM_SKIP_RE.search(u) or not _sm_is_article(u):
            continue
        if u in seen_:
            continue
        seen_.add(u)
        out.append((u, txt[:120]))
        if len(out) >= cap:
            break
    return out


def _sm_from_robots(host):
    """从 robots.txt 读站点自己声明的 sitemap 地址——比猜路径准得多，且 robots 几乎不被反爬挡。"""
    st, rb = plain_get("https://" + host + "/robots.txt", timeout=6,
                       accept="text/plain,*/*")
    if st != 200 or not rb:
        return []
    urls = re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)", rb)
    urls = [u if u.startswith("http") else "https://" + host + u for u in urls]
    urls.sort(key=lambda u: 0 if re.search(r"news|post|article", u, re.I) else 1)
    return urls[:3]


def _sm_handle(body, cut, cap, budget=None):
    """处理一个 sitemap 响应：sitemapindex 取子 sitemap，普通 sitemap 直接解析。"""
    if "sitemapindex" in body[:3000]:
        allsub = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)
        subs = [x for x in allsub if re.search(r"(news|post|article|report|20\d{2})", x, re.I)][:4]
        if not subs:
            subs = allsub[-2:]
        for su in subs[:4]:
            if budget and budget(): return []
            st2, b2 = plain_get(su, timeout=9, accept="application/xml,text/xml,*/*")
            if st2 == 200 and b2 and "<loc>" in b2[:20000]:
                got = _sm_parse(b2, cut, cap)
                if got: return got
        return []
    return _sm_parse(body, cut, cap)


def site_sitemap_urls(host, days=None, cap=40):
    """读站点 sitemap 拿最新原文链接。返回 [(url, 'YYYY-MM-DD')]，按日期新→旧。
    2026-12-02 起先读 robots.txt 取站点自声明 sitemap（命中率由 20% 提升的主要手段），再回退路径字典。"""
    days = days or INST_DAYS
    cut = (datetime.datetime.utcnow().date() - datetime.timedelta(days=days)).isoformat()
    _t0 = time.time()
    _bud = lambda: (time.time() - _t0) > 20
    for su in _sm_from_robots(host):
        if _bud(): return []
        st, body = plain_get(su, timeout=7, accept="application/xml,text/xml,*/*")
        if st == 200 and body and "<loc>" in body[:20000]:
            got = _sm_handle(body, cut, cap, _bud)
            if got: return got
    for p in _SM_PATHS:
        if _bud(): break
        st, body = plain_get("https://" + host + p, timeout=7,
                             accept="application/xml,text/xml,*/*")
        if st != 200 or not body or "<loc>" not in body[:20000]:
            continue
        got = _sm_handle(body, cut, cap, _bud)
        if got: return got
    return []


def site_home_links(host, cap=24):
    """sitemap 拿不到时的兜底：抓站点首页 HTML，用锚文本当标题抽文章链接（同域、排除栏目页）。"""
    st, body = plain_get("https://" + host + "/", timeout=12)
    if st != 200 or len(body) < 2000:
        return []
    host_re = re.compile(r"(?:https?://)?(?:www\.)?%s/" % re.escape(host), re.I)
    out, seen_ = [], set()
    for m in re.finditer(r'<a\s[^>]*href="([^"#]+)"[^>]*>([\s\S]{0,220}?)</a>', body):
        u = m.group(1).strip()
        txt = re.sub(r"<[^>]+>", " ", m.group(2))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt.startswith(("http", "/")) or len(txt) < 18:
            continue
        if u.startswith("/"):
            u = "https://" + host + u
        if not host_re.search(u) or _SM_SKIP_RE.search(u) or not _sm_is_article(u):
            continue
        if u in seen_:
            continue
        seen_.add(u)
        out.append((u, txt[:120]))
        if len(out) >= cap:
            break
    return out


def site_sitemap_urls(host, days=None, cap=40):
    """读站点 sitemap 拿最新原文链接。返回 [(url, 'YYYY-MM-DD')]，按日期新→旧。"""
    days = days or INST_DAYS
    cut = (datetime.datetime.utcnow().date() - datetime.timedelta(days=days)).isoformat()
    _t0 = time.time()
    for p in _SM_PATHS:
        if time.time() - _t0 > 18:      # 单站总预算 18s（10 条候选路径 × 12s 超时会拖垮整轮）
            break
        st, body = plain_get("https://" + host + p, timeout=12,
                             accept="application/xml,text/xml,*/*")
        if st != 200 or not body or "<loc>" not in body[:20000]:
            continue
        if "sitemapindex" in body[:3000]:
            _allsub = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)
            subs = [x for x in _allsub
                    if re.search(r"(news|post|article|report|20\d{2})", x, re.I)][:4]
            if not subs:
                subs = _allsub[-2:]
            for su in subs:
                if time.time() - _t0 > 26:      # 子 sitemap 最多再试到 26s 总预算
                    break
                st2, b2 = plain_get(su, timeout=12,
                                    accept="application/xml,text/xml,*/*")
                if st2 == 200 and b2 and "<loc>" in b2[:20000]:
                    got = _sm_parse(b2, cut, cap)
                    if got:
                        return got
            continue
        got = _sm_parse(body, cut, cap)
        if got:
            return got
    return []


class _GNR(urllib.request.HTTPRedirectHandler):
    """拦截 Google News 跳转，直接取 Location 真实原文 URL（不跟随）。"""
    def __init__(self):
        self.loc = None
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.loc = newurl
        return None


def resolve_gnews_url(u, timeout=12):
    """Google News RSS 文章链接（news.google.com/rss/articles/...）经 302 跳到原文。
    海外节点直接取 Location；若落到中间页则从 HTML 提取首个外部原文链接。失败返回原 URL。"""
    if not u or "news.google.com" not in u:
        return u
    try:
        h = _GNR()
        op = urllib.request.build_opener(h)
        req = urllib.request.Request(u, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
        try:
            r = op.open(req, timeout=timeout)
            final = r.geturl()
            body = r.read(200000).decode("utf-8", "ignore")
            r.close()
            if "news.google.com" not in final:
                return final
        except urllib.error.HTTPError as e:
            if h.loc and "news.google.com" not in h.loc:
                return h.loc
            body = e.read(200000).decode("utf-8", "ignore") if hasattr(e, "read") else ""
        except Exception:
            body = ""
        # 中间页兜底：提取外部原文链接（排除 google/gstatic 自有域）
        for m in re.findall(r'https?://[^\s"\'<>\\]+', body or ""):
            mm = re.match(r'https?://([^/]+)', m)
            if mm and not ("google." in mm.group(1) or "gstatic" in mm.group(1) or "googlenews" in mm.group(1)):
                return m.rstrip("\\")
        return u
    except Exception:
        return u


# ---- 英文硬新闻机器翻译（Google 免费端点，仅海外节点；逐字翻译不杜撰，供国内据中文事实成稿）----
# 两个不同主机端点，任一被限流即降级到另一个，规避共享 runner IP 的 429
GTX_ENDPOINTS = [
    ("chrome", "https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=auto&tl=%s&q=%s"),
    ("gtx", "https://translate.googleapis.com/translate_a/single?client=gtx&dt=t&sl=auto&tl=%s&q=%s"),
]


def _tx_parse(kind, data):
    try:
        if kind == "chrome":
            # /t + dict-chrome-ex 不同版本返回：
            #   [{"translatedText": "译文", "detectedSourceLanguage": "en"}]
            #   [["译文", "en"]]  或 ["译文", "en"]
            if isinstance(data, list) and data:
                row = data[0]
                if isinstance(row, dict):
                    return row.get("translatedText", "") or ""
                if isinstance(row, list) and row:
                    return str(row[0]) if row[0] else ""
                if isinstance(row, str):
                    return row
            if isinstance(data, dict):
                return data.get("translatedText", "") or ""
        else:
            # /single + gtx 返回 [[["译文", "原文", ...], ...], ...]
            return "".join(s[0] for s in (data[0] or []) if s and s[0])
    except Exception:
        return ""
    return ""


def _tx_call(ch, dst, timeout=15):
    """对单个分段依次尝试两个端点，全部失败返回空串。"""
    q = urllib.parse.quote(ch)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36"}
    for kind, tpl in GTX_ENDPOINTS:
        try:
            req = urllib.request.Request(tpl % (dst, q), headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                data = json.loads(r.read().decode("utf-8", "ignore"))
            seg = _tx_parse(kind, data)
            if seg:
                return seg
            if kind == "chrome":
                print("    [tx chrome EMPTY raw=%s]" % (json.dumps(data, ensure_ascii=False)[:160]), flush=True)
        except urllib.error.HTTPError as e:
            print("    [tx %s HTTP %s]" % (kind, e.code), flush=True)
            continue
        except Exception as e:
            print("    [tx %s ERR %s]" % (kind, repr(e)[:50]), flush=True)
            continue
    return ""


def _mymemory(ch, dst="zh-CN", timeout=15):
    """非 Google 兜底：MyMemory 免费翻译（限流策略与 Google 不同，规避 Actions 共享 IP 被 Google 429）。
    单次建议 ≤480 字符，按句切块逐译后拼接。"""
    tl = "zh-CN" if dst.startswith("zh") else dst
    pieces, buf = [], ""
    for sent in re.split(r"(?<=[.!?])\s+", ch):
        if len(buf) + len(sent) <= 480:
            buf += sent + " "
        else:
            if buf:
                pieces.append(buf)
            buf = sent[:480]
    if buf:
        pieces.append(buf)
    out = []
    for p in pieces[:6]:
        try:
            u = "https://api.mymemory.translated.net/get?langpair=en|%s&q=%s" % (tl, urllib.parse.quote(p))
            req = urllib.request.Request(u, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            if d.get("responseStatus") == 200:
                s = (d.get("responseData", {}) or {}).get("translatedText", "")
                if s and not s.upper().startswith("MYMEMORY WARNING"):
                    out.append(s)
        except Exception as e:
            print("    [tx mm ERR %s]" % repr(e)[:40], flush=True)
        time.sleep(0.3)
    return "".join(out).strip()


def gtx_translate(text, dst="zh-CN", timeout=15):
    """英文→中文分段翻译，返回中文译文；任一失败重试，整体失败返回空串，绝不阻断主流程。"""
    text = (text or "").strip()
    if not text:
        return ""
    chunks, buf = [], ""
    for para in re.split(r"(\n+)", text):
        if len(buf) + len(para) <= 1500:
            buf += para
        else:
            if buf:
                chunks.append(buf)
            if len(para) <= 1500:
                buf = para
            else:
                buf = ""
                for st in re.split(r"(?<=[.!?。！？])\s+", para):
                    if len(buf) + len(st) <= 1500:
                        buf += st + " "
                    else:
                        if buf:
                            chunks.append(buf)
                        buf = st[:1500]
    if buf:
        chunks.append(buf)
    out = []
    for ch in chunks[:6]:
        seg = ""
        for attempt in range(2):  # 先双 Google 端点；仍失败则 MyMemory 兜底
            seg = _tx_call(ch, dst, timeout)
            if seg:
                break
            seg = _mymemory(ch, dst, timeout)
            if seg:
                print("    [tx MyMemory 兜底成功]", flush=True)
                break
            time.sleep(1.5 * (attempt + 1))
        if seg:
            out.append(seg)
        time.sleep(0.35)
    return "\n".join(out).strip()


def _lc(tag):
    return (tag or "").split("}")[-1].lower()


def _child(el, name):
    for c in el:
        if _lc(c.tag) == name:
            return c
    return None


def _all_text(el):
    if el is None:
        return ""
    parts = []
    for c in el.iter():  # 首个即 el 自身，取 text/tail 即可，勿重复计入 el.text
        parts.append(c.text or ""); parts.append(c.tail or "")
    s = "".join(parts)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def rss_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        return parsedate_to_datetime(s).date()
    except Exception:
        pass
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except Exception:
        m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m:
            try:
                return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except Exception:
                return None
    return None


def parse_json_posts(body, feed_url):
    """WordPress REST（/wp-json/wp/v2/posts）转统一条目结构。

    2026-12-01 新增：feed_recover 把 8 个无 RSS 的智库恢复成 wp-json 接口源，
    采集端必须能消化 JSON，否则等于假活。
    """
    try:
        arr = json.loads(body)
    except Exception:
        return []
    if not isinstance(arr, list):
        return []
    out = []
    for p in arr:
        if not isinstance(p, dict):
            continue
        t = p.get("title")
        t = t.get("rendered") if isinstance(t, dict) else (t or "")
        t = html.unescape(re.sub(r"<[^>]+>", "", str(t))).strip()
        link = p.get("link") or ""
        d = rss_date(str(p.get("date") or p.get("date_gmt") or ""))
        txt = ""
        for k in ("content", "excerpt"):
            v = p.get(k)
            v = v.get("rendered") if isinstance(v, dict) else (v or "")
            v = html.unescape(re.sub(r"<[^>]+>", " ", str(v)))
            v = re.sub(r"\s+", " ", v).strip()
            if len(v) > len(txt):
                txt = v
        out.append({"title": t[:200], "link": link, "date": d, "text": txt})
    return out


def parse_rss_items(body, feed_url):
    """解析 RSS2.0 / Atom / RDF 条目，正文取 content:encoded/content/summary/description 中最长者。"""
    root = ET.fromstring(body)
    out = []
    for e in (x for x in root.iter() if _lc(x.tag) in ("item", "entry")):
        title = _all_text(_child(e, "title"))
        link = ""
        for c in e:
            if _lc(c.tag) != "link":
                continue
            href = c.get("href")
            if href and (not c.get("rel") or c.get("rel") == "alternate"):
                link = href; break
            if not href and (c.text or "").strip():
                link = c.text.strip(); break
        if link:
            link = urllib.parse.urljoin(feed_url, link)
        dnode = None
        for nm in ("pubdate", "published", "updated", "date", "issued", "created"):
            c = _child(e, nm)
            if c is not None and (c.text or "").strip():
                dnode = c; break
        d = rss_date(dnode.text if dnode is not None else "")
        text = ""
        for nm in ("encoded", "content", "summary", "description", "subtitle"):
            tx = _all_text(_child(e, nm))
            if len(tx) > len(text):
                text = tx
        title = html.unescape(title or "").strip()
        text = html.unescape(text or "")
        out.append({"title": title[:200], "link": link, "date": d, "text": text})
    return out


def lang_of(text):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    lat = len(re.findall(r"[A-Za-z]", text or ""))
    return "zh" if cjk >= max(8, lat * 0.08) else "en"


_SOFT_TITLE = re.compile(SOFT_TITLE_RE, re.I)
_HARD_TITLE = re.compile(HARD_TITLE_RE, re.I)
_LINK = re.compile(r"\]\(https?://|https?://")


# 2026-12-02 三类料不进研判事实池（实测本轮混入）：
#  A 转载自媒体稿：标题以"（图）/（视频）/（组图）"结尾，多为境外中文站二次加工，只可作动向线索；
#  B 境内社会负面：讨薪/堵门/维权等，属国内舆情不属"境外对我风险"，不采；
#  C 成人/低俗内容。
# 评论/专栏稿：观点非事实，只可作动向引述，不进事实料池（实测境外中文站大量"分析：…""某某：…"专栏混入）
OPINION_RE = re.compile(r"^\s*(分析|评论|社论|专栏|观点|时评|来论|投书|读者来函|專欄|社論|評論"
                        r"|Analysis|Commentary|Opinion|Column)\s*[：:]", re.I)
# 纯日期/栏目标题（列表页残留）
DATE_TITLE_RE = re.compile(r"^\s*([A-Z][a-z]+ \d{1,2},\s*\d{4}|\d{4}年\d{1,2}月\d{1,2}日)\s*$")
REPOST_TAG_RE = re.compile(r"(（图）|（组图）|\(图\)|\(组图\)|（视频）|\(视频\)|【图】|[（(]图[)）])\s*$")
DOMESTIC_NEG_RE = re.compile(r"讨薪|堵门|维权|罢工|上访|强拆|拉横幅|跳楼讨|欠薪|集体辞职")
ADULT_RE = re.compile(r"(?i)(sex|porn|nude|escort|性爱|色情|裸照|脱衣|嫖|卖淫|情色|一夜情)")


def soft_news(title):
    """体育/民俗/娱乐/历史揭秘/生活商业软新闻：命中软词且标题无硬安全词，判为非情报内容。"""
    t = title or ""
    return bool(_SOFT_TITLE.search(t)) and not _HARD_TITLE.search(t)


def clean_src_name(n):
    """清洗被文章标题污染的书签来源名：去 URL，竖线取站名段，冒号取站名前缀。"""
    n = html.unescape(str(n or ""))
    n = re.sub(r"https?://\S+", "", n).strip(" |–—:：\t-")
    if "|" in n:
        head, tail = n.split("|", 1)[0].strip(), n.split("|", 1)[1].strip()
        if tail and len(tail) <= 14 and not re.search(r"[的？?，,]|\s", tail):
            n = tail
        else:
            n = head
    if (":" in n or "：" in n) and len(re.split(r"[:：]", n, 1)[0].strip()) >= 4:
        n = re.split(r"[:：]", n, 1)[0].strip()
    return n[:40].strip()


def link_noise(text):
    """聚合/导航/列表页：仅看正文开头——开头即密集链接菜单（分站/投稿/捐款/推荐）才判噪声；
    正经文章开头是正文段落，相关阅读链接多在文末，不应误伤。"""
    head = (text or "")[:700]
    if not head:
        return False
    n = len(_LINK.findall(head))
    return n >= 8 and len(head) / max(1, n) < 70



def run_rss_probe():
    """权威源 RSS 通道探活（随主采集在海外节点跑，结果随 data 提交）。只记录真实可达状态，不编造 feed_url。"""
    import ssl as _ssl, datetime as _dt, urllib.parse as _up
    _ctx = _ssl.create_default_context(); _ctx.check_hostname=False; _ctx.verify_mode=_ssl.CERT_NONE
    _ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    def _gnews(site, kw="china OR chinese"):
        q = _up.quote("site:%s (%s)" % (site, kw))
        return "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en" % q
    _cands = {
        "GNEWS-路透": _gnews("reuters.com"),
        "GNEWS-AP": _gnews("apnews.com"),
        "GNEWS-AFP": _gnews("france24.com"),
        "GNEWS-彭博": _gnews("bloomberg.com"),
        "GNEWS-日经": _gnews("asia.nikkei.com"),
        "GNEWS-金融时报": _gnews("ft.com"),
        "GNEWS-华尔街日报": _gnews("wsj.com"),
        "GNEWS-纽约时报": _gnews("nytimes.com"),
        "GNEWS-经济学人": _gnews("economist.com"),
        "GNEWS-路透-China": "https://news.google.com/rss/search?q=%s&hl=en-US&gl=US&ceid=US:en" % _up.quote("reuters.com china technology OR rare earth OR tariff OR military"),
        "AP直接feed": "https://apnews.com/feed",
        "共同社英文": "https://english.kyodonews.net/rss/news.xml",
        "共同社中文": "https://chinese.kyodonews.net/rss/all.xml",
        "日经中文": "https://cn.nikkei.com/rss/rss.xml",
        "BBC中文": "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml",
        "美国国务院": "https://www.state.gov/feed/",
        "美国国防部": "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?max=20&ContentType=1",
        "商务部新闻": "https://www.commerce.gov/news/press-releases/rss.xml",
        "USTR新闻": "https://ustr.gov/feeds/press-releases.xml",
        "能源部FE": "https://www.energy.gov/fe/newsroom/rss.xml",
        "NATO": "https://www.nato.int/webservices/rss/news.xml",
        "欧盟presscorner": "https://ec.europa.eu/commission/presscorner/api/rss?language=en",
        "日本外务省": "https://www.mofa.go.jp/rss/english.xml",
        "日本经产省": "https://www.meti.go.jp/rss/whatsnew_e.xml",
        "USNI": "https://news.usni.org/feed",
        "DefenseNews": "https://www.defensenews.com/arc/outboundfeeds/rss/category/global/?outputType=xml",
        "Mining": "https://www.mining.com/feed/",
        "OilPrice": "https://oilprice.com/rss/main",
        "IMF": "https://www.imf.org/en/News/RSS?language=eng",
        "USGS": "https://www.usgs.gov/news/rss.xml",
        "IEA": "https://www.iea.org/news.xml",
        "WTO": "https://www.wto.org/library/rss/latestnews_e.xml",
        # 10-19 新增权威直连源探活
        "UPI": "https://www.upi.com/rss/feeds/worldnews/",
        "France24英文": "https://www.france24.com/en/rss",
        "JapanTimes": "https://www.japantimes.co.jp/feed/topstories/",
        "ReutersAgency": "https://www.reutersagency.com/feed/?best-topics=top-news&post_type=best",
        # 10-19 失效 feed 修正候选（海外实测）
        "共同社英文all": "https://english.kyodonews.net/rss/all.xml",
        "共同社英文ap": "https://english.kyodonews.net/rss/asia-pacific.xml",
        "UPI-topnews": "https://www.upi.com/rss/feeds/topnews/",
        "StarsStripes": "https://www.stripes.com/rss.xml",
        "BreakingDefense": "https://breakingdefense.com/feed/",
        "MiningWeekly": "https://www.miningweekly.com/rss/news",
    }
    out = []
    for _name, _u in _cands.items():
        rec = {"name": _name, "url": _u}
        try:
            req = urllib.request.Request(_u, headers={"User-Agent": _ua, "Accept": "application/rss+xml,application/xml,atom+xml,*/*"})
            with urllib.request.urlopen(req, timeout=20, context=_ctx) as r:
                body = r.read(2000000).decode("utf-8", "ignore")
                items = len(re.findall(r"<item[ >]", body)) + len(re.findall(r"<entry[ >]", body))
                _tm = re.search(r"<item[\s\S]*?<title>(.*?)</title>", body) or re.search(r"<entry[\s\S]*?<title[^>]*>(.*?)</title>", body)
                rec.update(status=r.status, items=items, is_feed=items > 0,
                           sample=re.sub(r"\s+", " ", (_tm.group(1) if _tm else ""))[:120] if items else "")
                # GNEWS 深度诊断：用正式 parse_rss_items + 日期解析 + 302 原文解析，定位为何机构采集0条
                if _name.startswith("GNEWS") and items:
                    try:
                        _its = parse_rss_items(body, _u)[:5]
                        _diag = []
                        for _it in _its:
                            _real = resolve_gnews_url(_it["link"])
                            _diag.append({"title": _it["title"][:60], "date": str(_it["date"]),
                                          "link": _it["link"][:70], "real": _real[:90],
                                          "resolved": ("news.google.com" not in _real)})
                        rec["diag"] = _diag
                    except Exception as _e:
                        rec["diag_err"] = repr(_e)[:120]
        except urllib.error.HTTPError as e:
            rec.update(status=e.code, items=0, is_feed=False)
        except Exception as e:
            rec.update(status=-1, items=0, is_feed=False, err=str(e)[:80])
        out.append(rec)
    try:
        json.dump({"probed_at": _dt.datetime.utcnow().isoformat() + "Z", "results": out},
                  open(os.path.join(DATA, "rss_probe.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as e:
        print("[probe] 写文件失败 %s" % repr(e)[:80], flush=True)
    _ok = [r["name"] for r in out if r["is_feed"]]
    print("[probe] FEED_OK %d/%d: %s" % (len(_ok), len(out), ", ".join(_ok)), flush=True)



def main():
    if not KEY:
        print("[intel] 未配置 JINA_KEY，跳过"); return
    os.makedirs(DATA, exist_ok=True)
    cfg = json.load(open(SRC, encoding="utf-8"))
    sections, topics = cfg["sections"], cfg["search_categories"]
    watches = cfg.get("watch_categories", [])
    block_global = tuple(cfg.get("block_global", []))
    social = cfg.get("social_domains", [])
    shell = cfg.get("shell_social", [])
    news_block = tuple(list(block_global) + social)  # 新闻路不混社媒
    rel = re.compile(cfg.get("relevance_re", "."))
    junk_re = re.compile("|".join(re.escape(x) for x in cfg.get("junk_markers", [])))
    paywall_re = re.compile("|".join(cfg.get("paywall_markers", [])))
    ad_re = re.compile("|".join(cfg.get("ad_markers", [])))
    after_news = (datetime.datetime.utcnow().date() - datetime.timedelta(days=DAYS)).isoformat()
    after_watch = (datetime.datetime.utcnow().date() - datetime.timedelta(days=WATCH_DAYS)).isoformat()
    hour = datetime.datetime.utcnow().hour
    force = bool(os.environ.get("INTEL_FORCE_SEARCH"))
    rss_only = bool(os.environ.get("INTEL_RSS_ONLY"))  # 轻量模式：只跑机构RSS，跳过section/search/watch
    do_search = (hour in (0, 12) or force) and not rss_only   # 议题新闻每天 2 轮
    do_watch = (hour == 0 or force) and not rss_only          # 反华人物/活动/路径/组织体量大，每天 1 轮控成本

    feed = load_json(FEED)
    topic = re.compile(TOPIC_RE, re.I)
    # 机构源清单：以 status=active 为准，被降级/停用的高噪声源连同其存量条目一并净化
    inst_meta = load_json(INST_SRC) if os.path.exists(INST_SRC) else []
    all_inst_hosts, active_inst_hosts, relax_inst_hosts = set(), set(), set()
    for _s in inst_meta:
        all_inst_hosts.add(_s.get("host", ""))
        if _s.get("status") == "active" and _s.get("feed_url") and "sitemap" not in _s["feed_url"]:
            active_inst_hosts.add(_s.get("host", ""))
            # 智库/政府/OSINT 专业机构无条件放宽（战略/军事稿有前瞻价值）；
            # 大众媒体/NGO 须近30篇≥15篇涉华（过半）才算涉华专项源；任何源≥20篇亦视为专项
            _cat, _hits = _s.get("cat"), (_s.get("china_hits") or 0)
            if _cat in ("thinktank", "gov", "osint") or _hits >= 20 \
                    or (_cat in ("media", "ngo", "rss") and _hits >= 15):
                relax_inst_hosts.add(_s.get("host", ""))

    _title_china = re.compile(TITLE_CHINA_RE, re.I)

    def _china_ok(host, title, text_head, text_wide):
        """涉华相关性：标题或导语(前800字)命中涉华词表。统一用词形特异、带词边界的词表，
        不使用偏宽的搜索正则，避免 pla 误匹配 plan、coup 误匹配 couples 等子串问题。"""
        return bool(_title_china.search((title or "") + " " + (text_head or "")))

    def _host_in(h, hosts):
        h = (h or "").lower().replace("www.", "")
        return any(h and (h == x or h.endswith("." + x) or x.endswith("." + h)) for x in hosts)

    def on_topic(x):
        # 机构路旧稿：来源已停用，或不涉国家安全/地缘主题（生活、民俗、体育、娱乐软新闻）则剔除
        if x.get("route") != "institute":
            return True
        h = host_of(x.get("url", ""))
        if _host_in(h, all_inst_hosts) and not _host_in(h, active_inst_hosts):
            return False
        ti, co = x.get("title") or "", x.get("content") or ""
        if soft_news(ti):
            return False
        if not _china_ok(h, ti, co[:800], co[:1500]):  # 标题涉华，或导语(前800字)确涉华
            return False
        return bool(topic.search(ti + " " + co[:1500]))

    _n0 = len(feed)
    feed = [x for x in feed if on_topic(x)]
    if _n0 != len(feed):
        print(f"[inst] 净化非国安主题/已停用源旧稿 {_n0 - len(feed)} 条", flush=True)
    # 旧版条目迁移：按当前质量标准补字段并重新打分，够格的一并进入 brief
    for x in feed:
        if "body_from" not in x:
            sc, hard, _ = quality_score(x.get("content", ""), junk_re, paywall_re, ad_re)
            x.update({"body_from": "full", "route": x.get("route", "news"),
                      "needs_deepdive": False, "quality_score": sc,
                      "usable": (not hard and sc >= Q_MIN)})
    seen = {x["url"] for x in feed}
    existing_sets = [_trigrams(x.get("content", "")) for x in feed]
    candidates = {}
    host_name = {}   # host -> 本轮 RSS 规范站名，用于统一更正存量条目的来源名
    counts = {"section": 0, "topic": 0, "watch_full": 0, "watch_snippet": 0}

    def add(url, source, lang, cat, via, route, block, body_from="full",
            snippet=None, hint_date=None, hint_title="", lead=None):
        if not url or url in seen or url in candidates:
            return
        if any(b in url.lower() for b in block):
            return
        candidates[url] = {"url": url, "source": source, "lang": lang, "cat": cat, "via": via,
                           "route": route, "body_from": body_from, "snippet": snippet,
                           "hint_date": hint_date, "hint_title": hint_title, "lead": lead}
        counts["watch_snippet" if body_from == "snippet"
               else "watch_full" if route == "watch" else via] = \
            counts.get("watch_snippet" if body_from == "snippet"
                       else "watch_full" if route == "watch" else via, 0) + 1

    # 1) 栏目/首页轮询（每 6 小时）：线程池并发抓栏目页（http 层全局节流限速），主线程统一登记候选
    def fetch_sec(sec):
        # 2026-12-01 直连优先：HTML 抽 a[href] 用 pat 过滤，零 Jina 请求；
        # Jina 付费额度耗尽后匿名层只有 20RPM，354 个栏目全走 Jina 必然撞 60 分钟超时。
        _pat = re.compile(sec["pat"]) if sec.get("pat") else None
        _links, _anchors = [], {}
        try:
            _st, _hb = plain_get(sec["url"])
            if _st == 200 and _hb:
                for _m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>([^<]{4,200})', _hb):
                    _u = norm(sec["url"], _m.group(1).strip())
                    _t = html.unescape(re.sub(r"<[^>]+>", "", _m.group(2))).strip()
                    if not _u or not _u.startswith("http"):
                        continue
                    if _pat and not _pat.search(_u):
                        continue
                    if _u not in _anchors:
                        _links.append(_u); _anchors[_u] = _t
                if len(_links) >= 3:
                    return sec, _links[:200], _anchors, 0, ""
        except Exception:
            pass
        # 直连抽不到链接：退回 Jina Markdown
        st, body, tok = reader(sec["url"], force_engine=(sec.get("engine") == "browser"))
        if st != 200:
            return sec, [], {}, tok, f"HTTP {st}"
        # 锚文本：Jina 渲染的 Markdown 形如 [标题](https://host/path)，取出用于按标题涉华预筛深读，
        # 避免官方源固定配额被最新的非涉华文章占满。
        anchors = {}
        for _m in re.finditer(r"\[([^\[\]]{6,200})\]\((https?://[^\s\)\]]+)\)", body):
            _t = _m.group(1).strip()
            _u = norm(sec["url"], _m.group(2).strip())
            if _u and _u not in anchors and not _t.startswith("http"):
                anchors[_u] = _t
        links = []
        for u in re.findall(sec["pat"], body):
            u = norm(sec["url"], u)
            if u not in links:
                links.append(u)
        return sec, links, anchors, tok, ""

    SEC_CAP = int(os.environ.get("INTEL_SECTION_CAP", "40"))
    _secs = sections if not rss_only else []
    with ThreadPoolExecutor(max_workers=SEC_WORKERS) as ex:
        for fu in as_completed([ex.submit(fetch_sec, s) for s in _secs]):
            sec, links, anchors, tok, err = fu.result()
            if err:
                print(f"[section] {sec['name']} {err}", flush=True); continue
            kept = 0
            for u in links:
                if kept >= SEC_CAP:
                    break
                d = pick_date(u)
                if d is None or fresh(d, DAYS):
                    add(u, sec["name"], sec.get("lang", "?"), sec["cat"], "section", "news", news_block,
                        hint_date=d, hint_title=anchors.get(u, ""), lead=sec.get("lead"))
                    kept += 1
            print(f"[section] {sec['name']}: 链接{len(links)} 候选{kept} tokens={tok}", flush=True)

    # 1b) 用户指定的具体文章 URL：直接列候选，不经首页发现（仍过相关性/质量/时效规则）
    pinned = cfg.get("pinned_urls", [])
    for p in pinned:
        u = p["url"]
        if u in candidates:                      # 与栏目发现撞车：升级为 pinned，享优先/放宽
            candidates[u]["via"] = "pinned"
        else:
            add(u, p.get("name", "pinned"), p.get("lang", "?"),
                p.get("cat", "中国议题"), "pinned", "news", news_block)
    if pinned:
        print(f"[pinned] 指定文章 {len(pinned)} 条已列候选", flush=True)

    # 2)+3) 议题检索 + watch 追踪（每天 UTC0/12；手动 dispatch 强制）
    # 3.5) 收藏夹公开机构 RSS（智库/政府/国际媒体/NGO/OSINT）：美国节点直连、零 Jina，每轮都跑
    inst_n = 0
    if os.path.exists(INST_SRC):
        inst_srcs = [s for s in load_json(INST_SRC)
                     if s.get("status") == "active" and s.get("feed_url")
                     and "sitemap" not in s["feed_url"]]
        # A/B/C 分级过滤（2026-11-03）：
        # A级源：每30分钟一采（核心硬料，时效就是生命线）
        # B级源：每90分钟一采（优质行业垂直，质量稳定但不需要太频）
        # C级源：每180分钟一采（扩量发现，量大但噪音大）
        # 自动按当天半小时序号判断：A=所有轮次，B=每3轮一次，C=每6轮一次
        _now = datetime.datetime.utcnow()
        _hh_idx = _now.hour * 2 + (1 if _now.minute >= 30 else 0)  # 当天第几个半小时
        _grades_env = os.environ.get("INST_GRADES", "").strip().upper()
        if _grades_env:
            _allowed_grades = set(g for g in _grades_env if g in "ABC")
        else:
            _allowed_grades = {"A"}
            if _hh_idx % 3 == 0:   # 每3轮=90分钟，加B级
                _allowed_grades.add("B")
            if _hh_idx % 6 == 0:   # 每6轮=180分钟，加C级
                _allowed_grades.add("C")
        inst_srcs = [s for s in inst_srcs if s.get("grade", "C") in _allowed_grades]
        print(f"[inst] 分级过滤：本轮跑 {''.join(sorted(_allowed_grades))} 级源（半小时序号={_hh_idx}），共{len(inst_srcs)}个", flush=True)
        inst_srcs.sort(key=lambda s: -int(s.get("china_hits") or 0))
        uniq, seen_feed = [], set()
        for s in inst_srcs:
            if s["feed_url"] in seen_feed:
                continue
            seen_feed.add(s["feed_url"]); uniq.append(s)
        inst_cut = datetime.datetime.utcnow().date() - datetime.timedelta(days=INST_DAYS)
        _diag0 = []  # 2026-10-19 权威源 0 条诊断：记录 (名称,HTTP状态,解析条数,是否新增)

        def fetch_src(s):
            st, body = feed_get(s["feed_url"])
            items, ftitle = [], ""
            if st == 200 and body and not body.startswith("EXC"):
                try:
                    if "wp-json" in s["feed_url"] or body.lstrip()[:1] in ("[", "{"):
                        items = parse_json_posts(body, s["feed_url"])
                        ftitle = s.get("name", "")[:48]
                    else:
                        items = parse_rss_items(body, s["feed_url"])
                        root = ET.fromstring(body)
                        for ch in root:
                            if _lc(ch.tag) in ("channel", "feed"):
                                t = _child(ch, "title")
                                if t is not None:
                                    ftitle = _all_text(t)[:48]
                                break
                except Exception:
                    items = []
            # 诊断：权威源（china_hits>=5 或10-19新增）HTTP失败/解析0条要留痕，便于修 feed
            try:
                _h = int(s.get("china_hits") or 0)
                if _h >= 5 or str(s.get("added", "")).startswith(("2026-10-19", "2026-12-02")):
                    _diag0.append((str(s.get("name", ""))[:24], st, len(items),
                                   str(s.get("added", ""))[:10]))
            except Exception:
                pass
            # Google News 聚合源：把跳转链接解析成真实原文 URL（识别为路透/AP等硬新闻域并直读原文）
            if "news.google.com/rss" in s.get("feed_url", "") and items:
                ftitle = s.get("name", "")[:48]   # Google News channel title 不可用，用配置的规范站名
                def _res(it):
                    it["link"] = resolve_gnews_url(it["link"]) or it["link"]
                    return it
                with ThreadPoolExecutor(max_workers=12) as _gx:
                    list(_gx.map(_res, items[:INST_PER_FEED]))
            return s, items, ftitle

        host_name = {}
        with ThreadPoolExecutor(max_workers=INST_WORKERS) as ex:
            for s, items, ftitle in (fu.result() for fu in as_completed([ex.submit(fetch_src, x) for x in uniq])):
                k = 0
                for it in items[:INST_PER_FEED]:
                    u = it["link"]
                    if not u or u in seen or u in candidates:
                        continue
                    if it["date"] and it["date"] < inst_cut:
                        continue
                    is_lead_src = bool(s.get("lead"))   # L类线索源：本身即目标，豁免前置相关性过滤
                    if not is_lead_src and (soft_news(it["title"]) or link_noise(it["text"])):
                        continue
                    blob = it["title"] + " " + it["text"][:1500]  # 主题判定可看更宽
                    # 2026-10-19 权威硬新闻直连源（USNI/防务/矿业/油价/日经等）豁免前置涉华词：
                    # 行业硬稿（稀土/矿产/防务/油价）标题与短摘要常不直接出现 China，须放行到深抓、
                    # 看全文再判涉华（深抓后第1090行复检仍会把关）；仍要求 topic 安全化命中。
                    _is_hn_pre = is_hardnews_url(u)
                    if not is_lead_src and (
                            not topic.search(blob)
                            or any(b in u.lower() for b in block_global)
                            or (not _is_hn_pre and not _china_ok(s["host"], it["title"], it["text"][:800], it["text"][:1500]))):
                        continue
                    src_name = clean_src_name(ftitle or s.get("name")) or s["host"]
                    src_name = re.sub(r"\s*[–—-]\s*$", "", src_name).strip()
                    host_name[s["host"]] = src_name
                    cand = {"url": u, "source": src_name,
                            "lang": lang_of(blob), "cat": s.get("cat", "institute"),
                            "grade": s.get("grade"),
                            "via": "institute", "route": "institute",
                            "lead": s.get("lead"),
                            "hint_date": it["date"], "hint_title": it["title"]}
                    if s.get("mode") == "titles_only":
                        snip = (it["title"] + "\n\n" + it["text"][:600]).strip()
                        if len(snip) < 60:
                            continue
                        cand.update({"body_from": "snippet", "snippet": snip})
                    elif len(it["text"]) >= MIN_BODY:
                        cand.update({"body_from": "feed", "snippet": None, "content": it["text"]})
                    else:
                        cand.update({"body_from": "full", "snippet": None})
                    candidates[u] = cand; k += 1; inst_n += 1
                if k:
                    print(f"[inst] {str(s.get('name', ''))[:22]}: +{k}", flush=True)
        print(f"[inst] 机构 RSS 本轮候选 {inst_n}（活跃源 {len(uniq)}）", flush=True)
        # 2026-10-19 权威源 0 条诊断（HTTP 失败/解析失败），定位新增直连 feed 为何采不到
        for _nm, _st, _ni, _add in _diag0:
            _isnew = _add == "2026-12-02"
            if _isnew:
                # 新增源逐条留痕：区分「feed 死」「feed 活但窗口内无新文」「解析 0 条」三种情况
                print("[inst-new] %s HTTP=%s 解析=%s %s" % (_nm, _st, _ni, _add), flush=True)
            elif _st != 200 or _ni == 0:
                print("[inst-diag] 权威源0条 %s HTTP=%s 解析=%s %s" % (_nm, _st, _ni, _add), flush=True)

    # 3.6) site_index：RSS/JSON 都抓不动的站，改读站点自带 sitemap 补采（2026-12-01 二次改造）
    # 一轮实测：GNews 的 articles 跳转链已无法还原真实 URL（6 站 items 132 条、resolve 后 0 条），
    # Bing site: 仅部分站生效、Mojeek 403、Yahoo 500、GDELT 共享 IP 429，搜索类通道全废。
    # sitemap（news-sitemap/sitemap/sitemap_index）直接给真实原文 URL + publication_date，
    # 免费无限、无需跳转还原，403 反爬站也常不挡 sitemap。
    site_n = 0
    _si = cfg.get("site_index") or []
    if _si and not rss_only and (hour in (0, 12) or force):
        _now2 = datetime.datetime.utcnow()
        _slot = _now2.hour * 2 + (1 if _now2.minute >= 30 else 0)
        _k = int(os.environ.get("INTEL_SITE_INDEX_N", "48"))
        # 2026-12-02 只从 sitemap 实测命中过的站里抽（data/site_sitemap.json 由 probe 写入）：
        # 248 站里预计一半拿不到 sitemap，全量盲抽等于每轮浪费一半名额。命中池过小则回退全量。
        _pool = _si
        try:
            _smd = json.load(open("data/site_sitemap.json", encoding="utf-8"))
            _ok = {r["host"].replace("www.", "") for r in _smd.get("results", []) if r.get("n", 0) > 0}
            _hit = [x for x in _si if x["host"].replace("www.", "") in _ok]
            if len(_hit) >= max(24, _k):
                _pool = _hit
        except Exception:
            pass
        _pick = [_pool[(_slot * min(_k, len(_pool)) + i) % len(_pool)] for i in range(min(_k, len(_pool)))]

        def _fetch_site(ent):
            _h = ent["host"].replace("www.", "")
            got = site_sitemap_urls(_h, INST_DAYS, cap=30)
            if got:
                return ent, [(u, d, "") for u, d in got], "sitemap"
            hl = site_home_links(_h, cap=24)
            return ent, [(u, "", t) for u, t in hl], "home"

        with ThreadPoolExecutor(max_workers=6) as _sx:
            for ent, got, _how in _sx.map(_fetch_site, _pick):
                k = 0
                for real, ds, _tt in got:
                    if real in seen or real in candidates:
                        continue
                    _slug = urllib.parse.unquote(real.rsplit("/", 1)[-1]).replace("-", " ").replace("_", " ")
                    _slug = re.sub(r"\s+", " ", re.sub(r"\.(html|htm|php|shtml|aspx)$", "", _slug)).strip()
                    if len(_slug) < 6 or soft_news(_slug) or link_noise(_slug):
                        continue
                    if re.match(r"^story\s*\d{6,}", _slug, re.I) or re.match(r"^\d{6,}$", _slug):
                        continue        # "story20261202 10062164" 型纯编号锚文本，无新闻价值
                    _d = datetime.date(*map(int, ds.split("-"))) if ds else None
                    candidates[real] = {"url": real, "source": ent.get("name") or ent["host"],
                                        "lang": "en", "cat": ent.get("cat", "institute"),
                                        "grade": ent.get("grade"),
                                        "via": "site_index", "route": "institute",
                                        "lead": None, "hint_date": _d,
                                        "hint_title": (_tt or _slug[:120]).strip(),
                                        "body_from": "full", "snippet": None, "content": None}
                    k += 1; site_n += 1
                    if k >= INST_PER_FEED:
                        break
                print(f"[site] {ent['host'][:26]}: {_how}={len(got)} 采纳+{k}", flush=True)
        print(f"[site] 本轮站点索引补采 {site_n}（抽到 {len(_pick)}/{len(_si)} 个域名）", flush=True)

    # 议题/动向池内归类共用的停用词表（do_search/do_watch 任一为真都要用到，故置于块外）
    _stop = set("the and for with from that this than then into over after about its has have are was "
                "were not but all any can will would could should more most new news says said report "
                "reports according amid china chinese be by in on to of a an is it as at or".split())
    if do_search:
        # 2026-12-01 通道改造：GNews 的 articles 跳转链已无法还原真实 URL（resolve 全失败，183 条采纳 0），
        # Bing site: 部分失效、Mojeek 403、Yahoo 500、GDELT 共享 IP 429 限速，搜索类通道全部停用。
        # 议题检索改为对已抓栏目/机构条目做池内议题归类：零网络、零失败，专题补量交给 sitemap 通道。
        _cats = {}
        for tp in topics:
            _cats.setdefault(tp["cat"], []).append(tp["q"])
        for _cat, _qs in _cats.items():
            kws = []
            for q in _qs:
                for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", q):
                    lw = w.lower()
                    if lw not in _stop and lw not in kws:
                        kws.append(lw)
            kws = kws[:36]
            n = 0
            for c in candidates.values():
                if c.get("topic_cat"):
                    continue
                blob = ((c.get("hint_title") or "") + " " + (c.get("snippet") or ""))[:600].lower()
                if len(blob) < 10:
                    continue
                if sum(1 for w in kws if w in blob) >= 2:
                    c["topic_cat"] = _cat
                    c["hit"] = c.get("hit") or "topic"
                    # 议题命中不再只当标签：把泛分类改挂到议题域，命中条目进深抓优先池（见 4) 段）
                    if c.get("cat") in ("media", "institute", "gov", "ngo", "news", "osint", "thinktank"):
                        c["cat"] = _cat
                    n += 1
            print(f"[topic] {_cat}: 归类{n}（关键词{len(kws)}，池{len(candidates)}条）", flush=True)
        print("[topic] 本轮议题改为池内归类（零网络；搜索通道已停用，不再空跑 Jina/GNews）", flush=True)
    else:
        print(f"[topic] UTC {hour} 点本轮不跑议题归类（每天 UTC 0/12）", flush=True)

    if do_watch:
        # 2026-12-01 同 topic：反华动向追踪原依赖搜索发现 L 类线索，搜索通道停用后改为
        # 对池内条目做动向归类（零网络），并对命中社媒壳域的条目自动打 lead 标签。
        _lead_doms = {"eventbrite.com": "L1", "meetup.com": "L1", "reddit.com": "L1",
                      "change.org": "L1", "gofundme.com": "L3", "disboard.org": "L3",
                      "tgstat.com": "L3", "bluelight.org": "L2", "mitbbs.com": "L3",
                      "6parkbbs.com": "L3", "wenxuecity.com": "L3", "rumble.com": "L4",
                      "bitchute.com": "L4", "archive.ph": "L3", "archive.today": "L3",
                      "patreon.com": "L3", "ko-fi.com": "L3", "buymeacoffee.com": "L3",
                      "discords.com": "L3", "top.gg": "L3", "boards.4chan.org": "L4"}
        for wc in watches:
            kws = []
            for q in wc["queries"]:
                for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", q):
                    lw = w.lower()
                    if lw not in _stop and lw not in kws:
                        kws.append(lw)
            kws = kws[:30]
            wn = 0
            for c in candidates.values():
                if c.get("watch_cat"):
                    continue
                blob = ((c.get("hint_title") or "") + " " + (c.get("snippet") or ""))[:600].lower()
                h = host_of(c.get("url", ""))
                lead = None
                for dom, lc in _lead_doms.items():
                    if h == dom or h.endswith("." + dom):
                        lead = lc
                        break
                if lead:
                    c["lead"] = c.get("lead") or lead
                    c["watch_cat"] = wc["cat"]
                    wn += 1
                    continue
                if len(blob) < 10:
                    continue
                if sum(1 for w in kws if w in blob) >= 2:
                    c["watch_cat"] = wc["cat"]
                    c["hit"] = c.get("hit") or "watch"
                    wn += 1
            print(f"[watch] {wc['cat']}: 归类{wn}（关键词{len(kws)}）", flush=True)
    else:
        print(f"[watch] UTC {hour} 点本轮不跑反华动向归类（每天 UTC 0 一次）", flush=True)

    # 4) 正文 / 快照 + 质量过滤（按日期新->旧，限量控成本）
    cand = list(candidates.values())
    cand.sort(key=lambda x: x["hint_date"] or datetime.date(2000, 1, 1), reverse=True)
    snip_cand = [c for c in cand if c["body_from"] == "snippet"]             # 线索快照：零 token，全保留
    feed_cand = [c for c in cand if c["body_from"] == "feed"][:INST_MAX]     # 机构 RSS 自带全文：零 token
    pinned_cand = [c for c in cand if c.get("via") == "pinned"]             # 用户指定：不限量、优先抓
    news_pool = [c for c in cand if c["body_from"] == "full"
                 and c["route"] != "institute" and c.get("via") != "pinned"
                 and not c.get("lead")]
    # 硬新闻源按日期占固定深读配额，其余给原有新闻源；硬新闻不足则由其他源补足。
    # 每个硬新闻源每轮限额，避免单一高产台媒（本地软新闻）占满配额，让30个名额覆盖约10个源。
    hn_per = int(os.environ.get("INTEL_HARD_NEWS_PER_SRC", "6"))
    hn_pool = [c for c in news_pool if is_hardnews_url(c.get("url"))]
    _title_cn = re.compile(TITLE_CHINA_RE, re.I)
    # 按源分组：每源固定名额内，锚文本标题命中涉华的优先，再按日期补满，避免官方源首页最新几篇
    # 非涉华稿占满配额、漏掉排在后面的涉华法案/政策。
    _by_host = {}
    for c in hn_pool:           # news_pool 已按日期降序
        _by_host.setdefault(host_of(c.get("url")), []).append(c)
    hn_limited = []
    for _h, _lst in _by_host.items():
        # 稳定排序：同条件保持原日期降序，仅把涉华标题整体提前
        _lst = sorted(_lst, key=lambda c: (0 if _title_cn.search(c.get("hint_title") or "") else 1,))
        hn_limited.extend(_lst[:hn_per])
    hn_limited.sort(key=lambda x: x["hint_date"] or datetime.date(2000, 1, 1), reverse=True)
    _hn_seen = {_h: min(len(_lst), hn_per) for _h, _lst in _by_host.items()}
    other_pool = [c for c in news_pool if not is_hardnews_url(c.get("url"))]
    deep_other = (hn_limited[:HARD_NEWS_QUOTA] + other_pool)[:MAX_ART]
    if hn_pool:
        print("[deepdive] 硬新闻优先：硬新闻候选%d 覆盖%d源，取%d，总深读上限%d（每源%d）" % (
            len(hn_pool), len(_hn_seen), min(len(hn_limited), HARD_NEWS_QUOTA),
            MAX_ART, hn_per), flush=True)
    lead_deep = [c for c in cand if c.get("lead") and c["body_from"] == "full"][:MAX_LEAD]
    _inst_full_all = [c for c in cand if c["body_from"] == "full"
                      and c["route"] == "institute" and not c.get("lead")]
    # 权威硬新闻直连源（路透/日经/USNI/防务/矿业/油价等 HARD_NEWS_DOMAINS）独立配额并提前深抓，
    # 抢在 Actions 时长/Jina 配额耗尽前、且不被台媒等 other_pool 挤掉（2026-10-19 硬料增产）
    _inst_hn = [c for c in _inst_full_all if is_hardnews_url(c.get("url"))][:INST_HN_DEEP]
    _inst_hn_urls = {c["url"] for c in _inst_hn}
    deep_inst = [c for c in _inst_full_all if c["url"] not in _inst_hn_urls][:INST_DEEP]
    # 2026-12-02 议题/反华动向命中的条目单列优先池：这类料正是写稿的主来源，
    # 不能只当标签躺在池子里等配额（原来只在 [topic] 打 topic_cat，从未进深抓）。
    hit_cap = int(os.environ.get("INTEL_HIT_DEEP", "24"))
    hit_cand = [c for c in cand if c.get("hit") and c["body_from"] == "full"
                and not c.get("lead") and c["route"] != "institute"][:hit_cap]
    if hit_cand:
        print("[deepdive] 议题/动向命中 %d 条优先深抓（cap=%d）" % (len(hit_cand), hit_cap), flush=True)
    deep_cand = (pinned_cand + lead_deep + hit_cand + _inst_hn + deep_other + deep_inst)
    # 需 Jina 深抓：指定/线索/议题命中/权威硬新闻优先
    if _inst_hn:
        print("[deepdive] 权威硬新闻直连源优先深抓 %d 篇（USNI/防务/矿业/油价/日经等）" % len(_inst_hn), flush=True)
    today = datetime.datetime.utcnow().date()
    f = {"fetch_fail": 0, "not_fresh": 0, "too_short": 0, "not_rel": 0, "duplicate": 0,
         "paywall": 0, "low_quality": 0, "usable": 0, "snippet_lead": 0}
    full_total = 0
    added = 0
    for c in snip_cand + feed_cand + deep_cand:
        is_snip = c["body_from"] == "snippet"
        is_feed = c["body_from"] == "feed"
        if c["route"] == "institute":
            window = INST_DAYS
        elif c["route"] == "watch":
            window = WATCH_DAYS
        else:
            window = DAYS
        md = ""
        if is_snip:
            title, pub, text, tok = c["hint_title"], "", c["snippet"], "0(snippet)"
        elif is_feed:
            title, pub, text, tok = c["hint_title"], "", c.get("content", ""), "0(feed)"
        else:
            full_total += 1
            _df, _dt = direct_fetch(c["url"])          # 先免费原文直读（零 token、可溯源）
            if _df == 200 and _dt:
                st, md, tok = 200, _dt, "0(direct)"
                title, pub, text = c["hint_title"], "", _dt
            else:
                st, md, tok = reader(c["url"])          # 直读失败再回退 Jina
                if st != 200 or not md or md.startswith("EXC"):
                    f["fetch_fail"] += 1; print(f"  x 抓取失败 HTTP{st} {c['url'][:64]}", flush=True); continue
                title, pub, text = clean_article(md)
        # 机构稿：深抓/清洗后标题与正文可能变化（面包屑混入等），用最终内容做软新闻+主题复检
        # 注：此处不用 link_noise——Jina 全文开头普遍带面包屑/分享链接，会误伤正规报道
        # lead 豁免机构复检：GoFundMe/Meetup 等 L 类源本身即目标源，不套涉华相关性
        if c["route"] == "institute" and not is_snip and not c.get("lead"):
            # 权威硬新闻源行业稿（force posture/印太部署类长文）涉华与印太词可能在正文很后位置，
            # 权威域名正文质量高，复检直接看全文（clean_article 已截到12000）；非硬新闻仍限前800/1500。
            _hit = c.get("hit")
            _hn_check = is_hardnews_url(c["url"])
            _w_head = text if _hn_check else text[:800]
            _w_topic = text if _hn_check else text[:1500]
            _combo = (title or "") + " " + _w_topic
            if _hit or c.get("via") == "site_index":
                # 2026-12-02 议题/动向命中 = 相关性已成立，不再套涉华复检（涉华词稀少的区域稿会全被扔）；
                # site_index 区域源同理。两者只留软新闻（八卦/生活/娱乐）与区域政军经词表硬门。
                _bad_soft = soft_news(title)
                _bad_topic = (not _hit) and not SITE_TOPIC_RE.search(_combo)
                if _bad_soft or _bad_topic:
                    f["not_rel"] += 1
                    _why = "soft" if _bad_soft else "region"
                    print(f"  x 命中复检未过[{_why}] 正文{len(text)}字 {(title or c['url'])[:42]}", flush=True)
                    continue
            elif _hn_check:
                # 硬新闻行业稿：除明确涉华词外，放行"印太军事围堵"强关联（印太热点/盟友 × 军事部署词），
                # 欧洲/中东/非洲纯动态仍排除；主题安全化词（topic）仍必须命中。
                _china = bool(_china_ok(host_of(c["url"]), title, _w_head, _w_topic))
                _geo = bool(INDO_HOT_RE.search(_combo)
                            or (INDO_ALLY_RE.search(_combo) and not EURO_EX_RE.search(_combo)))
                _indo = _geo and bool(MIL_POSTURE_RE.search(_combo))
                _ontop = bool(topic.search(_combo))
                if not (_china or _indo) or not _ontop:
                    f["not_rel"] += 1
                    _why = "topic" if not _ontop else "china"
                    print(f"  x 机构复检未过[{_why}] 正文{len(text)}字 {(title or c['url'])[:42]}", flush=True)
                    continue
            elif soft_news(title) \
                    or not _china_ok(host_of(c["url"]), title, _w_head, _w_topic) \
                    or not topic.search(title + " " + _w_topic):
                f["not_rel"] += 1
                print(f"  x 机构复检未过 {(title or c['url'])[:46]}", flush=True)
                continue
        if is_feed:
            d = c["hint_date"]
        else:
            d = c["hint_date"] or (None if is_snip else pick_date(pub, c["url"], md[:4000]))
        inferred = False
        if not fresh(d, window):
            if c.get("via") == "pinned" or c.get("lead"):
                d, inferred = today, True  # 指定/线索文章：时效放宽按当天计
            elif d is None and len(text) >= (120 if is_snip else MIN_BODY):
                d, inferred = today, True  # 栏目/搜索已限窗口，无精确日期按当天计并标记
            else:
                f["not_fresh"] += 1; continue
        min_len = 120 if is_snip else MIN_BODY
        if len(text) < min_len and not c.get("lead"):   # 隐蔽线索豁免短文（社群帖/筹款页本身短）
            f["too_short"] += 1; print(f"  x 过短({len(text)}) {c['url'][:64]}", flush=True); continue
        is_pin = c.get("via") == "pinned"
        is_lead = bool(c.get("lead"))
        bypass = is_pin or is_lead
        if not bypass:
            # 硬新闻印太军事稿：rel 涉华词表之外，同样放行"印太军事围堵"强关联（窗口放宽到前8000）
            _rel_hit = bool(rel.search(title + " " + text[:800]))
            if not _rel_hit and is_hardnews_url(c["url"]):
                _rc = (title or "") + " " + text
                _rgeo = bool(INDO_HOT_RE.search(_rc)
                             or (INDO_ALLY_RE.search(_rc) and not EURO_EX_RE.search(_rc)))
                _rel_hit = _rgeo and bool(MIL_POSTURE_RE.search(_rc))
            if not _rel_hit:
                f["not_rel"] += 1
                print(f"  x 不相关 {(title or c['url'])[:48]}", flush=True); continue
        if not (title or "").strip():
            # 标题抽取失败时用 slug 回填，避免"（无标题）"进池（官方公报等一手文件不能整条丢弃）
            _sl = re.sub(r"[\-_]+", " ", urllib.parse.unquote(c["url"].rsplit("/", 1)[-1]))
            _sl = re.sub(r"\.(html?|php|shtml|aspx|xml)$", "", _sl).strip()
            title = (c.get("hint_title") or _sl or "")[:120]
        if is_snip:
            score, hard, why = 45, False, ["social_snippet"]
        else:
            if not bypass and is_duplicate(text, existing_sets):
                f["duplicate"] += 1
                print(f"  x 重复通稿 {(title or c['url'])[:48]}", flush=True); continue
            score, hard, why = quality_score(text, junk_re, paywall_re, ad_re)
            if hard and not bypass:
                f["paywall"] += 1; print(f"  x 付费墙 {c['url'][:64]}", flush=True); continue
        if DATE_TITLE_RE.match(title or ""):
            f["low_quality"] += 1; print(f"  x 纯日期标题 {(c['url'])[:52]}", flush=True); continue
        if OPINION_RE.search(title or ""):
            c["lead"] = c.get("lead") or "L3"      # 观点稿留档作动向引述
            f["not_rel"] += 1; print(f"  x 评论稿不入事实池 {(title or '')[:38]}", flush=True); continue
        if ADULT_RE.search(title or "") or DOMESTIC_NEG_RE.search(title or ""):
            f["not_rel"] += 1
            print(f"  x 低俗/境内舆情不采 {(title or c['url'])[:42]}", flush=True); continue
        if c.get("grade") == "A" and not is_snip:
            score = min(95, score + 4)      # 智库/官方/行业权威源加权：同等篇幅优先成稿
        usable = (not is_snip) and score >= Q_MIN
        if usable and REPOST_TAG_RE.search(title or ""):
            # 转载自媒体稿：留档作动向线索，不进事实料池（避免被当成事实来源引用）
            c["lead"] = c.get("lead") or "L3"
            usable = False
        if not usable and not is_snip and not bypass:
            f["low_quality"] += 1
            print(f"  x 低质({score}分,{','.join(why)}) {(title or c['url'])[:42]}", flush=True); continue
        if is_pin and not usable:
            print(f"  [pinned-keep] 指定保留(存档) {(title or c['url'])[:42]} score={score}", flush=True)
        if is_lead and not usable:
            print(f"  [lead-keep] 隐蔽线索存档 {c['lead']} {(title or c['url'])[:40]} score={score}", flush=True)
        if is_snip:
            f["snippet_lead"] += 1
        if usable:
            f["usable"] += 1
        _lead = c.get("lead")
        lead_lbl = _lead if isinstance(_lead, str) and _lead.strip() else "隐蔽线索"
        _raw_title = html.unescape((title or c["hint_title"] or "(无标题)").strip())[:200]
        _raw_summary = re.sub(r"\s+", " ", text)[:240]
        # 英文硬新闻：海外节点用 Google gtx 逐字翻译标题/摘要/正文，供国内成稿据中文事实；
        # 仅对高分可用、非中文、硬新闻/机构源执行（限量零成本）；原文附在正文末尾，url+截图可溯源。
        zh_title = zh_summary = zh_content = ""
        if usable and lang_of(_raw_title + " " + text[:300]) == "en" and \
                (is_hardnews_url(c["url"]) or c["route"] == "institute"):
            try:
                zh_title = gtx_translate(_raw_title)
                zh_summary = gtx_translate(re.sub(r"\s+", " ", text)[:600])
                zh_content = gtx_translate(text[:3500])
                if zh_title:
                    print(f"  · [译中] {zh_title[:40]}", flush=True)
            except Exception:
                zh_title = zh_summary = zh_content = ""
        item = {
            "id": hashlib.sha1(c["url"].encode()).hexdigest()[:16],
            "title": _raw_title,
            "zh_title": zh_title,
            "url": c["url"], "source": c["source"], "lang": c["lang"], "cat": c["cat"],
            "route": c["route"], "body_from": c["body_from"],
            "quality_score": score, "usable": usable,
            "needs_deepdive": is_snip,
            "published": d.isoformat(), "date_inferred": inferred,
            "fetched_at": datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "summary": (zh_summary or _raw_summary),
            "content": (zh_content + "\n\n【原文 English Original】\n" + text) if zh_content else text,
            "machine_translated": bool(zh_content),
            "lead_tag": lead_lbl,
        }
        feed.insert(0, item); seen.add(c["url"]); added += 1
        existing_sets.append(_trigrams(text))
        tag = "线索" if is_snip else ("可用" if usable else "存档")
        if is_lead: tag = "隐蔽·" + lead_lbl
        print(f"  +[{tag}|{score}分|{c['cat']}] {item['title'][:42]} ({item['published']}"
              f"{'?' if inferred else ''}) {len(text)}字 tok={tok}", flush=True)
        if not is_snip and not is_feed:
            time.sleep(0.4)  # 仅 Jina 深抓限速；RSS 自带正文与线索不耗 token

    # 用本轮 RSS 规范站名统一更正机构条目的来源（消除历史书签文章标题污染）；
    # 本轮未采到新条目的源，用机构清单中的规范名兜底正名存量
    inst_fallback = {s.get("host"): clean_src_name(s.get("name"))
                     for s in (inst_meta or []) if s.get("host")}
    if host_name or inst_fallback:
        def _rename(x):
            if x.get("route") == "institute":
                if x.get("title"):  # 顺带解码存量标题中的 HTML 实体（幂等）
                    x["title"] = html.unescape(x["title"])
                h = host_of(x.get("url", ""))
                nm = host_name.get(h)
                if not nm:
                    for ih, v in host_name.items():
                        if v and (h == ih or h.endswith("." + ih) or ih.endswith("." + h)):
                            nm = v; break
                if not nm:
                    nm = inst_fallback.get(h)
                if nm:
                    x["source"] = nm
            return x
        feed = [_rename(x) for x in feed]

    feed.sort(key=lambda x: x.get("published", ""), reverse=True)
    # 英文硬新闻统一补译回溯：feed 已按时间降序，对仍为英文、未补译的可用硬新闻/机构稿
    # 逐篇补中文（Google gtx，海外节点）；存量一次性补齐，之后按 machine_translated/中文 summary 跳过。
    _tx_n = 0
    for x in feed:
        if _tx_n >= MAX_TRANSLATE:
            break
        try:
            if not x.get("usable") or x.get("machine_translated"):
                continue
            _t = x.get("title", "") or ""
            _body = x.get("content", "") or ""
            if len(re.findall(r"[\u4e00-\u9fff]", _t + _body[:300])) >= 8:
                continue  # 已是中文稿
            if not (is_hardnews_url(x.get("url", "")) or x.get("route") == "institute"):
                continue
            # 只补硬安全/关键矿产/能源通道/军事/科技主题，跳过体育生活等软新闻，配额留给真硬料
            if soft_news(_t) or not topic.search(_t + " " + _body[:2000]):
                continue
            _zh_t = gtx_translate(_t)
            _zh_s = gtx_translate(re.sub(r"\s+", " ", _body)[:600])
            _zh_c = gtx_translate(_body[:3500])
            if _zh_t:
                x["zh_title"] = _zh_t
            if _zh_s:
                x["summary"] = _zh_s
            if _zh_c:
                x["content"] = _zh_c + "\n\n【原文 English Original】\n" + _body
                x["machine_translated"] = True
                _tx_n += 1
                print(f"  · [译中] {_zh_t[:42]}", flush=True)
        except Exception:
            continue
    if _tx_n:
        print(f"[intel] 英文硬新闻补译中文 {_tx_n} 篇", flush=True)
    lead_items = [x for x in feed if x.get("lead_tag")]  # 隐蔽线索不受 MAX_FEED 截断
    # 封顶时优先保住带正文的直连条目，gnews 索引只作为填充位，避免 usable 被整体挤空
    _rest = [x for x in feed if x.get("route") != "gnews_topic"]
    _gn = [x for x in feed if x.get("route") == "gnews_topic"]
    if len(_rest) > MAX_FEED:
        _rest = _rest[:MAX_FEED]
    _gn_room = max(0, MAX_FEED - len(_rest))
    feed = _rest + (_gn[:_gn_room] if _gn_room else [])
    have_ids = {x["id"] for x in feed}
    for x in lead_items:
        if x["id"] not in have_ids:
            feed.insert(0, x); have_ids.add(x["id"])
    json.dump(feed, open(FEED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    brief = sorted([x for x in feed if x.get("usable")],
                   key=lambda x: (x.get("quality_score", 0), x.get("published", "")), reverse=True)
    json.dump(brief, open(BRIEF, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    dropped = sum(f[k] for k in ("fetch_fail", "not_fresh", "too_short", "not_rel", "duplicate", "paywall", "low_quality"))
    print(f"\n[intel] 候选构成: {counts}", flush=True)
    print(f"[intel] 全文深抓 {full_total} 篇，丢弃 {dropped}（{f}），社媒线索 {f['snippet_lead']}，"
          f"可直接研判 usable {f['usable']} 篇", flush=True)
    if full_total:
        print(f"[intel] 全文口径滤除率 {dropped}/{full_total} = {round(100*dropped/full_total)}%；"
              f"供模型研判仅取 intel_brief.json（{len(brief)} 篇）", flush=True)
    print(f"[intel] 本轮新增 {added}，feed 累计 {len(feed)}，brief 累计 {len(brief)}", flush=True)
    run_rss_probe()
    print("INTEL_DONE")


if __name__ == "__main__":
    main()
