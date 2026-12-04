"""Score SMS for scam risk with simple, explainable weighted rules.

Score 0-100. ``>= 60`` is high, ``30-59`` medium, otherwise low. Every hit adds a reason so the
user can see *why* a message was flagged. Rules target the common Indian SMS scams (fake KYC /
account blocking, electricity disconnection, lottery prizes, parcel re-delivery fees, refund
apps, look-alike links, "digital arrest" threats), in English, Hindi and Hinglish, plus scams seen
in every market: "Hi Mum, new number", gift cards, investment tips and paid "task" jobs.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import scam_cn

CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")   # Chinese characters

I = re.IGNORECASE
# Links with a scheme or www., known shorteners, and bare domains ("sbikyc-update.xyz"), which phones turn into
# links too. Bare domains need a TLD from this list, so "Rs.500", "e.g." or "photo.jpg" never count.
BARE_TLDS = ("com|in|net|org|info|xyz|top|site|club|online|live|icu|buzz|shop|click|link|rest|co|ly|cc|tk|ml|ga|cf|"
             "app|io|me|vip|win|bid|loan|work|support|help|cloud")
URL = re.compile(r"\b((?:https?://|www\.)[^\s]+|(?:bit\.ly|tinyurl\.com|goo\.gl|t\.ly|cutt\.ly|is\.gd|rb\.gy|"
                 r"shorturl\.at|tiny\.cc|ow\.ly)/[^\s]*)|(?<![@\w.-])((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+"
                 rf"(?:{BARE_TLDS})(?![\w-])(?:/[^\s]*)?)", I)
SHORTENERS = ("bit.ly", "tinyurl.com", "goo.gl", "t.ly", "cutt.ly", "is.gd", "rb.gy", "shorturl.at",
              "tiny.cc", "ow.ly")
BRANDS = ("sbi", "hdfc", "icici", "axis", "kotak", "paytm", "phonepe", "gpay", "indiapost", "amazon",
          "flipkart", "bescom", "electricity", "income-tax", "incometax", "npci", "uidai", "aadhaar", "kyc")
OFFICIAL = ("onlinesbi.sbi", "sbi.co.in", "hdfcbank.com", "icicibank.com", "axisbank.com", "kotak.com",
            "paytm.com", "phonepe.com", "indiapost.gov.in", "amazon.in", "amazon.com", "flipkart.com",
            "incometax.gov.in", "npci.org.in", "uidai.gov.in")
RISKY_TLDS = (".xyz", ".top", ".site", ".club", ".online", ".info", ".live", ".icu", ".buzz", ".shop",
              ".click", ".link", ".rest", ".co", ".ly", ".cc", ".tk", ".ml", ".ga", ".cf")

RULES: list[tuple[str, int, re.Pattern]] = [
    ("urgency", 25, re.compile(r"\b(blocked|suspended|deactivated|disconnected|will\s+be\s+(?:closed|"
                               r"blocked|suspended|disconnected)|immediately|urgent(?:ly)?|within\s+24\s+h(?:ou)?rs?|"
                               r"tonight|expires?\s+today|last\s+warning|final\s+notice)\b", I)),
    ("kyc / identity update", 30, re.compile(r"\b(kyc|pan\s*card|aadha?ar)\b.{0,40}\b(update|verify|"
                                             r"verification|expired?|pending|link)\b|\bupdate\s+(?:your\s+)?(kyc|pan)\b", I)),
    ("electricity disconnection", 30, re.compile(r"\belectricity\b.{0,80}\b(disconnect|cut|bill\s+not\s+"
                                                 r"(?:paid|updated))", I | re.S)),
    ("prize / lottery", 35, re.compile(r"\b(congratulations|you\s+(?:have\s+)?won|lucky\s+draw|lottery|"
                                       r"jackpot|kbc|prize|winner|claim\s+your)\b", I)),
    ("parcel / delivery fee", 20, re.compile(r"\b(parcel|package|shipment|courier)\b.{0,80}\b(not\s+be\s+"
                                             r"delivered|could\s+not|undelivered|re-?delivery|held|address)", I | re.S)),
    ("refund bait", 20, re.compile(r"\b(refund|cashback\s+of|tax\s+refund)\b.{0,60}\b(claim|click|install|"
                                   r"get|link)\b|\bto\s+get\s+your\s+refund\b", I | re.S)),
    ("asks to install an app", 35, re.compile(r"\.apk\b|\b(install|download)\s+(?:this|the|our)?\s*app\b|"
                                              r"\b(anydesk|teamviewer|quicksupport|rustdesk)\b", I)),
    # Receiving money never needs a PIN: a PIN only ever sends money (UPI "collect" and QR tricks).
    ("asks for UPI PIN to receive money", 60, re.compile(
        r"\b(?:enter|type|put|use)\b.{0,15}\bpin\b.{0,40}\b(?:receive|get|claim)\b.{0,40}"
        r"(?:\b(?:rs\.?|inr|money|cashback|refund|amount|payment)\b|₹)|"
        r"(?:\b(?:receive|get|claim)\b.{0,60}(?:\b(?:rs\.?|inr|money|cashback|refund|amount|payment)\b|₹)"
        r".{0,60}\b(?:enter|type|put)\b.{0,15}\bpin\b)|"
        r"\bscan\b.{0,40}\bqr\b.{0,60}\b(?:receive|refund|cashback)\b", I | re.S)),
    ("asks for OTP / PIN", 30, re.compile(r"\b(share|send|tell|forward)\b.{0,20}\b(otp|pin|cvv|password)\b", I)),
    ("police / authority threat", 35, re.compile(
        r"\b(digital\s+arrest|arrest\s+warrant|money\s+laundering|narcotics|drugs?\s+(?:found|in\s+(?:your|the)\s+"
        r"(?:parcel|package))|(?:contains?|containing|with)\s+(?:illegal\s+)?(?:drugs?|fake\s+passports?)|"
        r"(?:parcel|package|courier)\b.{0,60}\b(?:illegal|seized|case\s+(?:has\s+been\s+)?registered)|(?:cbi|ncb|customs|cyber\s*(?:crime|cell)|police|enforcement\s+directorate|trai|"
        r"income\s+tax)\b.{0,60}\b(?:case|complaint|warrant|arrest|fir|investigation|disconnect(?:ed)?|"
        r"suspend(?:ed)?|legal\s+action))", I | re.S)),
    ("keeps you isolated / secret", 30, re.compile(
        r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|share\s+this\s+with)\s+(?:anyone|anybody|your\s+family|family)|"
        r"\bstay\s+on\s+(?:the\s+)?(?:video\s+)?call\b|\b(?:keep|is)\s+(?:this\s+)?(?:strictly\s+)?confidential\b|"
        r"किसी\s+को\s+(?:मत|न)\s+बताएं|\bkisi\s+ko\s+(?:mat|na)\s+batana\b", I)),
    ("family 'new number' message", 30, re.compile(
        r"\b(?:hi|hey|hello)\s+(?:mum|mom|mummy|mama|dad|papa|mummi)\b.{0,80}\b(?:new\s+number|lost\s+my\s+phone|"
        r"broke\s+my\s+phone|phone\s+(?:is\s+)?(?:broken|lost))|\bthis\s+is\s+my\s+new\s+number\b", I | re.S)),
    ("asks for gift cards", 30, re.compile(r"\b(gift\s*cards?|google\s+play\s+cards?|itunes\s+cards?|steam\s+cards?)\b"
                                           r".{0,60}\b(buy|send|pay|code|scratch|photo)\b", I | re.S)),
    ("investment / crypto tip", 30, re.compile(
        r"\b(guaranteed\s+(?:returns?|profit)|double\s+your\s+money|\d+\s*%\s+(?:daily|weekly)\s+(?:returns?|profit)|"
        r"(?:crypto|bitcoin|usdt|forex|ipo|stock)\b.{0,60}\b(?:vip\s+group|tips?\s+group|sure\s*shot|guaranteed))", I | re.S)),
    ("paid 'task' job offer", 30, re.compile(
        r"\b(part[\s-]?time\s+job|work\s+from\s+home|earn\s+(?:rs\.?\s*|₹|\$|£)?\s*[\d,]+\s*(?:per|a|/)\s*(?:day|hour))\b.{0,80}"
        r"\b(like|review|rate|subscribe|task|whatsapp|telegram)\b", I | re.S)),
    # Hindi (Devanagari has no \b around words) and Hinglish.
    ("Hindi: account / KYC threat", 30, re.compile(
        r"(?:खाता|अकाउंट|सिम|केवाईसी|KYC).{0,40}(?:बंद|ब्लॉक|निलंबित|अपडेट\s*करें)|"
        r"\b(?:account|khata|sim)\s+(?:band|block|bandh)\s+ho\s+(?:jayega|jaega|jayegi|gaya)\b", I | re.S)),
    ("Hindi: electricity cut threat", 30, re.compile(
        r"बिजली.{0,60}(?:कट|काट|बंद)|\bbijli\b.{0,40}\b(?:ka+t\w*|cut|band)\b", I | re.S)),
    ("Hindi: asks for OTP", 30, re.compile(
        r"(?:ओटीपी|OTP|पिन|कोड).{0,20}(?:बताएं|बताइए|बताओ|शेयर\s*करें|भेजें|भेजो)|"
        r"\b(?:otp|pin|code)\s+(?:batao|bata\s+do|bataiye|share\s+karo|share\s+kijiye|bhejo|bhej\s+do)\b", I | re.S)),
    ("Hindi: prize / lottery", 35, re.compile(r"(?:बधाई|आपने).{0,40}(?:जीता|जीते|इनाम|लॉटरी)|लॉटरी|\b(?:inaam|lottery\s+lagi)\b", I | re.S)),
]
CALL_NUMBER = re.compile(r"\b(?:call|contact|whatsapp|dial)\b[^0-9+]{0,25}(\+?\d[\d\s-]{8,14}\d)", I)
PAY_WITH_LINK = re.compile(r"\b(pay|fee|charges?|penalty)\b", I)
DO_NOT_SHARE = re.compile(r"\b(do\s+not|don't|never)\s+share\b", I)
# The advice ("No PIN is needed to receive money"), in one sentence, so "Never share your PIN. Enter UPI PIN to
# receive Rs 5000" still counts.
NO_PIN_NEEDED = re.compile(r"\b(?:no|never\s+(?:needs?|requires?)\s+(?:a\s+|your\s+)?)\s*(?:upi\s+)?pin\b"
                           r"[^.!?\n]{0,25}\breceiv|\breceiv\w*[^.!?\n]{0,25}\b(?:never|no|not|doesn'?t)\b[^.!?\n]{0,20}"
                           r"\bpin\b", I)


def _domain(url: str) -> str:
    if not re.match(r"https?://", url, I):
        url = "http://" + url
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def score(body: str) -> dict:
    """Return {"score": 0-100, "level": "low|medium|high", "reasons": [...]} for one message."""
    text = body or ""
    total, reasons = 0, []
    for name, weight, rx in RULES:
        m = rx.search(text)
        if not m:
            continue
        if name == "asks for OTP / PIN" and DO_NOT_SHARE.search(text):
            continue
        if name == "asks for UPI PIN to receive money" and NO_PIN_NEEDED.search(text):
            continue
        total += weight
        reasons.append(f"{name}: '{m.group(0)[:40].strip()}'")

    urls = [u.rstrip(".,)") for u in (a or b for a, b in URL.findall(text))]
    domains = [d for d in (_domain(u) for u in urls) if d]
    flagged_domain = False
    for d in domains:
        if any(d == s or d.endswith("." + s) for s in SHORTENERS):
            total += 25
            reasons.append(f"link shortener: {d}")
            break
    for d in domains:
        if any(d == o or d.endswith("." + o) for o in OFFICIAL + SHORTENERS):
            continue
        brand = next((b for b in BRANDS if b in d), None)
        if brand or d.endswith(RISKY_TLDS):
            total += 30
            reasons.append(f"look-alike or risky link: {d}" if brand else f"risky link domain: {d}")
            flagged_domain = True
            break
    if urls and not flagged_domain and any(u.lower().startswith("http://") for u in urls):
        total += 10
        reasons.append("unencrypted http link")
    if urls and PAY_WITH_LINK.search(text):
        total += 20
        reasons.append("asks for payment through a link")

    m = CALL_NUMBER.search(text)
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        if not digits.startswith(("1800", "1860")) and total >= 20:   # toll-free bank lines are normal
            total += 20
            reasons.append(f"asks you to call a personal number: {m.group(1).strip()}")

    # Chinese scam texts share almost no vocabulary with the rules above
    # (impersonating police, "safe account", screen sharing, WeChat deposits),
    # so they are scored by a second, additive rule set. It runs only when the text has Chinese characters:
    # its link and app-name rules (risky TLDs, AnyDesk/TeamViewer) would otherwise score English and Hindi texts a
    # second time for what the rules above already counted.
    if CJK.search(text):
        cn = scam_cn.score(text)
        # An advisory zeroes only the Chinese subtotal (scam_cn does that itself).
        # Never clamp the base score here: appending a "police notice" phrase to an
        # English scam must not hide it.
        if cn["advisory"]:
            reasons.append("advisory: official anti-fraud notice")
        total += cn["score"]
        reasons.extend(cn["reasons"])

    total = min(total, 100)
    level = "high" if total >= 60 else "medium" if total >= 30 else "low"
    return {"score": total, "level": level, "reasons": reasons}
