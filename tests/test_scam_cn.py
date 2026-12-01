"""Chinese scam scoring: recalls the common Chinese scams, ignores normal SMS.

The base scorer is English/India oriented; a real Chinese message such as
"your parcel was lost, add WeChat … and pay a deposit" scored 0 before
``scam_cn`` existed. These cases pin the Chinese behaviour and, just as
importantly, pin the false positives we do *not* want (bank balances, pickup
codes, one-time passwords).
"""
from __future__ import annotations

import pytest

from phone_senses.kinward_core.parsers import scam, scam_cn

SCAMS = [
    ("impersonating police",
     "我是XX市公安局民警，你涉嫌洗钱，请将资金转入安全账户配合调查"),
    ("fake support refund",
     "【淘宝客服】您购买的商品有质量问题，可退款299元，加微信 tb-refund88 办理"),
    ("parcel compensation + deposit",
     "您的快递丢失，添加微信 kf88213 办理三倍赔付，需先支付保证金"),
    ("task / rebate scam",
     "宝妈在家做任务，日赚300，加微信 abc123 咨询"),
    ("loan bait",
     "无抵押秒批贷款，额度最高50万，点击 http://dk-vip.top 申请"),
    ("investment bait",
     "跟着老师操作稳赚，内幕消息必涨，加QQ 88xxxxx 进群"),
    ("prize bait",
     "恭喜您抽中一等奖iPhone 16，点击 http://h5-prize.icu 填写收货地址并支付邮费"),
    ("points expiry bait",
     "【积分商城】您的2917积分即将清零，点击 http://jf-189.top 立即兑换话费"),
    ("fake boss",
     "我是张总，现在开会不方便接电话，先帮我转2万到一个账户应急"),
    ("screen sharing",
     "请下载向日葵并共享屏幕，否则账户将被冻结"),
    ("ETC suspended",
     "【ETC服务中心】您的ETC已失效，请点击 http://etc-verify.cc 认证，否则无法上高速"),
    ("health insurance",
     "【医保局】您的医保卡涉嫌违规使用将被停用，请点击 http://yb-check.xyz 核实"),
]

LEGIT = [
    ("bank balance",
     "【工商银行】您尾号1234账户11月30日10:22收入1,000.00元，余额5,000.00元"),
    ("credit card due",
     "【招商银行】您信用卡本期应还3,200元，最后还款日12月15日"),
    ("carrier balance",
     "【中国移动】您已成功充值50元，当前余额58.6元"),
    ("parcel locker",
     "【丰巢】您的包裹已放入3号柜，取件码880123，请24小时内取件"),
    ("one-time password",
     "【京东】验证码 8421，5分钟内有效，请勿泄露给他人"),
    ("carrier points",
     "【中国电信】您的积分账户971分将于2026年12月31日到期，点击( http://a.189.cn/qNMNqa ) 兑换"),
    ("property notice",
     "【阳光小区物业】12月1日8-12时停水检修，请提前储水"),
    ("anti-fraud advisory",
     "北京市反诈中心提示您：不法分子冒充电商客服，谎称订单异常、退款理赔、快递丢失赔偿。"
     "请您牢记，陌生电话短信要警惕，不明软件不下载，密码及验证码勿透露。"),
]


@pytest.mark.parametrize("label, body", SCAMS)
def test_chinese_scam_is_high(label, body):
    result = scam.score(body)
    assert result["level"] == "high", f"{label}: {result}"
    assert result["score"] >= 60


@pytest.mark.parametrize("label, body", LEGIT)
def test_chinese_legit_is_low(label, body):
    result = scam.score(body)
    assert result["level"] == "low", f"{label}: {result}"


def test_advisory_flag_marks_public_service_announcement():
    advisory = (
        "北京市反诈中心提示您：不法分子冒充电商客服，谎称订单异常、退款理赔、快递丢失赔偿。"
        "请您牢记，不明软件不下载，密码及验证码勿透露。"
    )
    assert scam_cn.score(advisory)["advisory"] is True
    # A genuine demand is not an advisory, even if it mentions the police.
    demand = "我是公安局民警，你涉嫌洗钱，请将资金转入安全账户配合调查"
    assert scam_cn.score(demand)["advisory"] is False


def test_official_domain_is_not_flagged():
    """A carrier link must not be treated like a look-alike domain."""
    result = scam_cn.score("积分到期，点击 https://a.189.cn/qNMNqa 兑换")
    assert "official domain (-25)" in " ".join(result["reasons"])


def test_negated_action_is_not_a_demand():
    """'Never share your code' must not be read as 'share your code'."""
    result = scam_cn.score("警方提醒：不要向陌生人提供验证码")
    assert result["score"] == 0


def test_english_text_is_untouched_by_chinese_rules():
    result = scam_cn.score("Your parcel could not be delivered, pay Rs.25 at http://x.top")
    # The Chinese layer has nothing to say; the base scorer handles English.
    assert result["score"] == 0 or result["level"] == "low"
