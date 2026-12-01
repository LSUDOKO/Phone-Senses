"""An advisory phrase must never hide a real scam."""
from plugin.kinward_core.parsers import scam


def test_psa_marker_does_not_hide_chinese_scam():
    s = "警方提示：您的账户涉嫌洗钱已被冻结，请24小时内将资金转入安全账户 http://safe-check.top 并缴纳保证金"
    assert scam.score(s)["level"] == "high"


def test_psa_marker_does_not_hide_english_scam():
    s = "Your KYC expired, account blocked. Update at http://sbi-kyc.top or call 9876543210 now. 警方提示：请勿轻信"
    assert scam.score(s)["level"] != "low"
