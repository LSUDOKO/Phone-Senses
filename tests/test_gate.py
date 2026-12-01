"""Your rules for every agent: plain-words parsing and matching (pure)."""
from __future__ import annotations

import datetime as dt

import pytest

from phone_senses import gate

NOON = dt.datetime(2026, 11, 30, 12, 0)
NIGHT = dt.datetime(2026, 11, 30, 23, 30)
EARLY = dt.datetime(2026, 12, 1, 6, 0)


@pytest.mark.parametrize("text, expect", [
    ("ask me before anything over 200", {"action": "ask", "category": "money", "over": 200.0}),
    ("Ask before payments over Rs 5,000.", {"action": "ask", "category": "money", "over": 5000.0}),
    ("no payments after 10 pm", {"action": "block", "category": "money", "window": (1320, 420)}),
    ("no new payees between 22:00 and 07:00", {"action": "block", "new_payee": True, "window": (1320, 420)}),
    ("no payments at night", {"action": "block", "window": (1320, 420)}),
    ("ask before messages", {"action": "ask", "category": "messages"}),
    ("ask before logins", {"action": "ask", "category": "identity"}),
    ("block email", {"action": "block", "keyword": "email"}),
    ("never let agents send email", {"action": "block", "keyword": "email"}),
])
def test_parse(text, expect):
    rule = gate.parse_rule(text)
    assert rule == {**rule, **expect}


@pytest.mark.parametrize("text", ["please be careful", "ask before anything", "no payments after 25:00", ""])
def test_not_understood(text):
    assert gate.parse_rule(text) is None


def test_categories_from_tool_names():
    assert gate.categories("shop_checkout") == {"money"}
    assert gate.categories("gmail_send_email") == {"messages"}
    assert gate.categories("phone_otp_reveal") == {"identity"}
    assert gate.categories("gmail_search") == set()           # reading mail is not sending it
    assert gate.categories("phone_sms_list") == set()
    assert gate.categories("read_file") == set() and gate.categories("terminal") == set()


def test_amounts_and_payees():
    assert gate.amounts({"amount": 86, "items": [{"price": "120.50"}], "note": "about $1,200 total"}) == [86.0, 120.5, 1200.0]
    assert gate.amounts({"monthly_limit_rs": 5000, "count": 3}) == []
    assert gate.payee({"merchant": "Brand New Store", "amount": 5}) == "Brand New Store"


def test_evaluate():
    rules, _ = gate.parse_rules(["ask me before anything over 200", "no payments after 10 pm",
                                 "no new payees at night", "block email"])
    assert gate.evaluate(rules, "shop_checkout", {"amount": 86}, NOON) is None
    ask = gate.evaluate(rules, "shop_checkout", {"total": "$250"}, NOON)
    assert ask["action"] == "ask" and "250" in ask["reason"]
    assert gate.evaluate(rules, "shop_checkout", {"amount": 5}, NIGHT)["action"] == "block"      # block beats ask
    assert gate.evaluate(rules, "shop_checkout", {"amount": 5}, EARLY)["action"] == "block"      # still night
    assert gate.evaluate(rules, "gmail_send_email", {}, NOON)["action"] == "block"
    assert gate.evaluate(rules, "read_file", {"amount": 9999}, NIGHT) is None
    payees, _ = gate.parse_rules(["no new payees"])
    assert gate.evaluate(payees, "upi_pay", {"payee": "Anita S"}, NOON, {"anita s"}) is None
    assert gate.evaluate(payees, "upi_pay", {"payee": "Unknown Shop"}, NOON, {"anita s"})["action"] == "block"
