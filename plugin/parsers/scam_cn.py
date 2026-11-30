"""Chinese-language scam rules, layered on top of :mod:`scam`.

The base scorer targets English / Indian SMS scams (KYC, UPI, electricity
disconnection). Chinese scam texts use a different vocabulary and are heavily
pattern-based: impersonating police, "transfer to a safe account", "add me on
WeChat, pay a deposit", screen sharing, etc. A real Chinese scam sample scored
``0`` with the base rules, so this module adds a second, additive rule set.

Contract
--------
``score(text)`` returns the same shape as :func:`scam.score` plus an extra
``advisory`` flag::

    {"score": 0-100, "level": "low|medium|high", "reasons": [...], "advisory": bool}

Design notes
------------
* **Additive only.** Callers add this score to the base score; this module never
  lowers a verdict on its own (an official-domain hit subtracts, but only from
  its own subtotal).
* **Trusted domains subtract.** Carrier/bank/government domains (189.cn,
  10086.cn, icbc.com.cn, ...) are what real billing and balance SMS use; a link
  pointing there must not look like a phishing link.
* **Combinations beat single words.** "转账" alone is not a scam; "转账" plus a
  link is.
* **Public-service announcements are not scams.** Anti-fraud advisories from the
  police quote the scam scripts verbatim ("they pretend your parcel was lost...").
  ``advisory`` marks those so the caller can clamp the final score.
"""
from __future__ import annotations

import re

I = re.IGNORECASE

# Official carriers / banks / government / logistics. A link hosted here is
# normal in real notifications.
TRUSTED = (
    "189.cn", "10086.cn", "10010.com", "10000.com", "chinaunicom.com",
    "icbc.com.cn", "ccb.com", "abchina.com", "boc.cn", "cmbchina.com",
    "bankcomm.com", "psbc.com", "spdb.com.cn", "cib.com.cn",
    "alipay.com", "taobao.com", "tmall.com", "jd.com", "pinduoduo.com",
    "sf-express.com", "kuaidi100.com", "cainiao.com", "ems.com.cn",
    "12306.cn", "gov.cn", "amap.com", "didiglobal.com", "meituan.com",
    "weixin.qq.com", "qq.com", "tencent.com", "bytedance.com",
)
RISKY_TLD = (".top", ".xyz", ".icu", ".buzz", ".click", ".link", ".live",
             ".online", ".shop", ".site", ".club", ".vip", ".cc", ".tk", ".ml")
SHORTENERS = ("bit.ly", "t.cn", "dwz.cn", "url.cn", "suo.im", "sourl.cn")

URL = re.compile(r"(?:https?://|www\.)[^\s，。；、）)】]+", I)

#: (label, weight, pattern)
RULES: list[tuple[str, int, re.Pattern]] = [
    # Impersonating police / prosecutors — the highest-risk category.
    ("impersonating police", 40, re.compile(r"(公安|检察院|法院|经侦|刑侦|网警|警官|司法)机关?.{0,30}(涉案|立案|传唤|拘捕|通缉)")),
    ("criminal accusation", 35, re.compile(r"(涉嫌|卷入).{0,20}(洗钱|诈骗|犯罪|非法|案件)")),
    ("safe account", 40, re.compile(r"(安全账户|资金审查|清查账户|转入指定账户|验资账户)")),
    # Account-threat language.
    ("account threat", 30, re.compile(r"(账户|账号|卡片).{0,12}(冻结|封停|异常|涉嫌|停用|注销|限制使用)")),
    ("deadline threat", 18, re.compile(r"(24|48|2)\s*小时内.{0,20}(冻结|停用|注销|处理|否则)")),
    # Money demands.
    ("transfer demand", 30, re.compile(r"(转账|汇款|打款|转至|转入).{0,15}(账户|卡号|指定)")),
    ("deposit / fee", 35, re.compile(r"(保证金|押金|垫付|解冻费|手续费|验资)")),
    ("asks for OTP", 35, re.compile(r"(提供|告知|发送|报出|输入).{0,12}(验证码|动态码|短信码|校验码)")),
    ("asks for password", 35, re.compile(r"(提供|告知|输入|发送).{0,12}(密码|支付密码|登录密码)")),
    # Moving the victim to a private channel.
    ("add on WeChat", 28, re.compile(r"(加|添加|联系).{0,6}(微信|V信|vx|VX|QQ|qq|企业微信|钉钉).{0,12}(客服|办理|理赔|退款|领取|咨询)?")),
    ("scan QR to claim", 15, re.compile(r"(扫码|扫描二维码).{0,15}(领取|退款|赔付|办理|进群)")),
    # Known scam genres.
    ("task / rebate scam", 35, re.compile(r"(刷单|刷信誉|做任务|点赞返利|日赚|日入|轻松赚|返佣金|高额返利)")),
    ("loan bait", 28, re.compile(r"(无抵押|秒批|秒到|低息|征信修复|无视征信|包过).{0,10}(贷款|额度|下款)")),
    ("investment bait", 32, re.compile(r"(稳赚|包赚|内幕|导师带|跟着老师|荐股|必涨|翻倍收益)")),
    ("fake support refund", 25, re.compile(r"(客服|商家).{0,15}(退款|理赔|退货|补偿|赔付)")),
    ("parcel compensation", 22, re.compile(r"(快递|包裹|物流).{0,20}(丢件|丢失|损坏|理赔|赔付|异常)")),
    ("prize bait", 30, re.compile(r"(恭喜|幸运|抽中|中奖|获奖|免费领取|0元领).{0,15}(奖|红包|礼品|手机|iphone|话费)")),
    ("points expiry bait", 14, re.compile(r"积分.{0,15}(到期|过期|清零|兑换)")),
    ("job bait", 20, re.compile(r"(兼职|招募|招聘).{0,20}(日结|在家|手机操作|无需经验|宝妈|学生)")),
    ("fake boss / relative", 32, re.compile(r"(我是|我是你)?(张总|李总|王总|老板|领导|主任|老同学|表哥|姐).{0,25}(转账|借钱|急用|不方便接电话|先帮我)")),
    ("transfer amount", 30, re.compile(r"转\s*[0-9一二三四五六七八九十百千万]+\s*[万元块]?.{0,12}(账户|卡号|卡上|微信|支付宝)")),
    ("intimidation", 20, re.compile(r"(否则|逾期|后果自负|追究|起诉你|上门|曝光)")),
    # Technical hooks.
    ("install an app", 30, re.compile(r"(下载|安装).{0,10}(App|APP|软件|客户端|\.apk)")),
    ("screen sharing", 40, re.compile(r"(屏幕共享|共享屏幕|远程协助|远程控制|向日葵|ToDesk|TeamViewer|AnyDesk)", I)),
]

#: (label, weight, (pattern_a, pattern_b)) — score only when both appear.
COMBO = [
    ("link + money demand", 25, (re.compile(r"(转账|汇款|保证金|手续费|解冻|验证码)"),
                                 URL)),
    ("link + account threat", 22, (re.compile(r"(冻结|封停|异常|注销|停用)"),
                                   URL)),
    ("support role + refund", 18, (re.compile(r"(客服|工作人员|专员)"),
                                   re.compile(r"(退款|理赔|赔付|退货|补偿)"))),
]

WARNING_WORDS = re.compile(r"(提醒您|提示您|谨防|防范|警惕|切勿|不要|请勿|勿轻信|勿点|都是诈骗|牢记|谨记|提高警惕|如有疑问)")
PSA_MARKERS = re.compile(r"(反诈中心|警方提示|公安局提示|防骗|谨防诈骗|反诈骗)")
NEGATION = re.compile(r"(不要|切勿|请勿|勿|别|不)[^。；]{0,10}")
DEMAND = re.compile(r"(转账|汇款|打款|保证金|押金|提供验证码|加微信|添加微信|下载|点击.{0,6}链接)")


def _domain(url: str) -> str:
    m = re.match(r"(?:https?://)?([^/:?#]+)", url, I)
    return (m.group(1) if m else "").lower()


def score(body: str) -> dict:
    """Score one Chinese message. See the module docstring for the contract."""
    text = body or ""
    total = 0
    reasons: list[str] = []

    for name, weight, rx in RULES:
        m = rx.search(text)
        if not m:
            continue
        # "Never share your OTP" is advice, not a request.
        if name in ("asks for OTP", "asks for password") and re.search(
                r"(不要|切勿|请勿|别)[^。；]{0,10}(提供|告知|泄露|发送|透露)", text):
            continue
        total += weight
        reasons.append(f"{name}: '{m.group(0)[:30].strip()}'")

    urls = [u.rstrip(".,，。)）") for u in URL.findall(text)]
    domains = [d for d in (_domain(u) for u in urls) if d]
    if domains:
        if any(d.endswith(RISKY_TLD) for d in domains):
            total += 25
            reasons.append(f"risky link domain: {[d for d in domains if d.endswith(RISKY_TLD)][0]}")
        elif any(d in SHORTENERS or d.endswith(tuple("." + s for s in SHORTENERS)) for d in domains):
            total += 20
            reasons.append("link shortener")
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", domains[0]):
            total += 30
            reasons.append("raw IP link")

    for name, weight, (a, b) in COMBO:
        if a.search(text) and b.search(text):
            total += weight
            reasons.append(f"combination: {name}")

    if any(any(d == t or d.endswith("." + t) for t in TRUSTED) for d in domains):
        total = max(0, total - 25)
        reasons.append("official domain (-25)")

    # Anti-fraud public-service announcements quote the scam scripts verbatim.
    # Treat as advisory when the text is warnings without an actual demand.
    warned = len(WARNING_WORDS.findall(text))
    denied = NEGATION.sub("", text)          # drop the actions that were negated
    demand = bool(DEMAND.search(denied))
    advisory = bool(not demand and (warned >= 2 or (PSA_MARKERS.search(text) and warned >= 1)))
    if advisory:
        total = 0
        reasons.append("public-service advisory (not a scam)")

    total = min(total, 100)
    level = "high" if total >= 60 else "medium" if total >= 30 else "low"
    return {"score": total, "level": level, "reasons": reasons, "advisory": advisory}
