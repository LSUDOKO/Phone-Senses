"""kinward_core on its own: loaded as the top-level ``kinward_core`` package (as the backend will), not
through the plugin. Every message below is synthetic."""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import string
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[1] / "plugin" / "kinward_core"


def _load_core():
    if "kinward_core" not in sys.modules:
        spec = importlib.util.spec_from_file_location("kinward_core", CORE / "__init__.py",
                                                      submodule_search_locations=[str(CORE)])
        sys.modules["kinward_core"] = module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules["kinward_core"]


kc = _load_core()
from kinward_core import decision, pause, say, templates, tripwire, verify   # noqa: E402
from kinward_core.decision import Decision                                  # noqa: E402
from kinward_core.parsers import scam                                       # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


# --- package hygiene ---------------------------------------------------------------------------

def test_core_imports_only_itself_and_the_standard_library():
    for path in CORE.rglob("*.py"):
        depth = len(path.relative_to(CORE).parts)          # 1 = kinward_core/x.py, 2 = kinward_core/parsers/x.py
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                assert node.level <= depth - (path.name == "__init__.py" and depth == 1), (path, node.lineno)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]
                for name in names:
                    assert name.split(".")[0] in sys.stdlib_module_names | {"__future__"}, (path, name)


def test_templates_complete_in_every_language():
    en = templates("en")
    for lang in kc.LANGS:
        t = templates(lang)
        assert set(t) == set(en), lang
        for key, text in t.items():
            fields = {f for _, f, _, _ in string.Formatter().parse(text) if f}
            assert fields == {f for _, f, _, _ in string.Formatter().parse(en[key]) if f}, (lang, key)
    assert say("verify.denied", "hi", name="Raju").startswith("Raju")
    assert say("verdict.safe", "ta") == en["verdict.safe"]          # unknown language: English


def test_every_reason_and_action_the_engine_can_return_has_words():
    codes = {decision.reason_code(name) for name, _, _ in scam.RULES}
    codes |= {"link_shortener", "look_alike_or_risky_link", "risky_link_domain", "unencrypted_http_link",
              "asks_for_payment_through_a_link", "asks_you_to_call_a_personal_number", "collect_request",
              "has_otp", "has_link", "has_number", "empty", "new_payee", "unusual_amount", "night_time",
              "urgent_language", "fresh_collect_request", *tripwire.WEIGHTS}
    for lang in kc.LANGS:
        for code in codes:
            assert say(f"reason.{code}", lang)
        for v in decision.VERDICTS:
            assert say(f"verdict.{v}", lang)
        for a in decision.ACTIONS:
            assert say(f"action.{a}", lang)


# --- decisions and the cascade -----------------------------------------------------------------

def test_decision_is_typed():
    d = Decision("danger", ("urgency",), 0.8, "do_not_pay")
    assert d.to_dict() == {"verdict": "danger", "reasons": ["urgency"], "confidence": 0.8,
                           "suggested_action": "do_not_pay"}
    for bad in (dict(verdict="maybe"), dict(verdict="safe", confidence=1.5), dict(verdict="safe", suggested_action="x")):
        with pytest.raises(ValueError):
            Decision(**bad)


@pytest.mark.parametrize("text, verdict, action", [
    ("Dear customer your SBI account will be blocked today. Update KYC now at http://sbi-kyc.top/u", "danger", "do_not_pay"),
    ("This is CBI. A case of money laundering is registered on your Aadhaar. Stay on the video call and "
     "do not tell anyone.", "danger", "do_not_pay"),
    ("आपका बिजली कनेक्शन आज रात काट दिया जाएगा। तुरंत 9876543210 पर कॉल करें", "caution", "be_careful"),
    ("Ramesh has requested Rs 4,999 from you on PhonePe. Approve the request", "caution", "be_careful"),
    ("482913 is your OTP for login. Do not share it.", "caution", "be_careful"),
    ("Your parcel is arriving tomorrow. Track it here: https://example.org/t/1", "unsure", "ask_family"),
    ("Call me back on 98765 43210 when free", "unsure", "ask_family"),
    ("Dinner at 8? Bring the kids.", "safe", "nothing_to_do"),
    ("   ", "unsure", "ask_family"),
    # Common Indian scams that used to come back green ("safe")
    ("Enter UPI PIN to receive Rs 5000 cashback in your account", "danger", "do_not_pay"),
    ("To receive your refund of Rs 2000, scan the QR code and enter your UPI PIN", "danger", "do_not_pay"),
    ("Never share your PIN. Enter UPI PIN to receive Rs 5000 cashback now", "danger", "do_not_pay"),
    ("Visit sbikyc-update.xyz to keep using netbanking", "caution", "be_careful"),          # a link without http
    ("Your PAN is not linked, netbanking access stopped. Link now at hdfc-pan.in", "caution", "be_careful"),
    ("Your FedEx parcel from Mumbai contains drugs. A case has been registered. Press 1 to speak to the officer.",
     "caution", "be_careful"),
    ("Aaj raat aapki bijli kaat di jayegi, turant bill bharein", "caution", "be_careful"),
    # ...and ordinary messages that must stay green
    ("Received Rs 500 from Raju via UPI. No PIN needed to receive money.", "safe", "nothing_to_do"),
    ("Meeting at 10.30 a.m. e.g. bring photo.jpg and report.pdf", "safe", "nothing_to_do"),
    ("Mail me at raju.sharma@gmail.com", "safe", "nothing_to_do"),
    ("Bijli aa gayi hai, ab theek hai", "safe", "nothing_to_do"),
])
def test_check_text(text, verdict, action):
    d = decision.check_text(text)
    assert (d.verdict, d.suggested_action) == (verdict, action), d
    out = decision.explain(d, "hi")
    assert out["headline"] and out["action"] and len(out["reasons"]) == len(d.reasons)


def test_danger_confidence_grows_with_the_evidence():
    # No link here: since the Chinese rule set (scam_cn) also scores risky links, a .top link alone reaches 100.
    weak = decision.check_text("Your account will be blocked today. Update KYC now, call 9876543210")
    strong = decision.check_text("URGENT: your SBI account will be blocked today. Update KYC at http://sbi-kyc.top. "
                                 "Share the OTP with our officer on 9876543210. Do not tell anyone.")
    assert weak.verdict == strong.verdict == "danger" and 0.7 <= weak.confidence < strong.confidence <= 0.95


def test_cascade_acts_when_confident_and_escalates_when_unsure():
    calls = []

    def server():
        calls.append("server")
        return Decision("danger", ("risky_link_domain",), 0.9, "do_not_pay")

    sure = Decision("safe", (), 0.7, "nothing_to_do")
    assert decision.cascade([sure, server]) is sure and calls == []                 # confident: stop here
    unsure = Decision("unsure", ("has_link",), 0.4, "ask_family")
    assert decision.cascade([unsure, server]).verdict == "danger" and calls == ["server"]
    weak = Decision("danger", ("urgency",), 0.5, "do_not_pay")
    out = decision.cascade([unsure, weak, None, lambda: None])                       # nobody sure: ask family
    assert out == Decision("unsure", ("has_link", "urgency"), 0.5, "ask_family")


def test_from_tripwire():
    now = 1_796_000_000
    quiet = decision.from_tripwire(tripwire.assess([], now))
    assert quiet.verdict == "safe" and quiet.suggested_action == "nothing_to_do" and quiet.confidence == 0.95
    events = [{"kind": "unknown_call", "ts": now - 600, "detail": {"number": "+917000000999", "seconds": 400}},
              {"kind": "remote_access", "ts": now - 500, "detail": {"app": "AnyDesk"}},
              {"kind": "otp", "ts": now - 60, "detail": {"purpose": "account"}}]
    scam_now = decision.from_tripwire(tripwire.assess(events, now, context={"guardian": "Asha"}))
    assert scam_now.verdict == "danger" and scam_now.suggested_action == "pause_and_call_family"
    assert set(scam_now.reasons) == {"unknown_call", "remote_access", "otp"} and scam_now.confidence > 0.9
    sideload = decision.from_tripwire(tripwire.assess([{"kind": "risky_app", "ts": now - 60, "detail": {}}], now))
    assert (sideload.verdict, sideload.suggested_action) == ("unsure", "keep_watching")


# --- Kin Verify ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text, event", [
    ("YES ACDE", "yes"), ("yes acde", "yes"), ("Haan ji ACDE", "yes"), ("हाँ ACDE", "yes"), ("Yes, it's me. ACDE!", "yes"),
    ("NO", "no"), ("No.", "no"), ("no it's not me", "no"), ("Not me", "no"), ("It's not me!", "no"),
    ("nahi", "no"), ("नहीं", "no"), ("मैं नहीं हूँ", "no"),
    ("Yes it's me", "unclear"),            # no code: could be a reply to anything
    ("ACDE", "unclear"),
    ("No worries, it's me ACDE", "unclear"),   # a denial has no reason to carry the code
    ("I have no idea what this is", "unclear"),
    ("Yes no", "unclear"), ("", "unclear"), ("call me", "unclear"),
    ("No no", "no"), ("Nahi.", "no"), ("It wasn't me", "no"), ("Main nahi hoon", "no"), ("Maine nahi bheja", "no"),
    ("मैंने नहीं भेजा", "no"),
    # friendly replies that start with a no-word but confirm: never red
    ("No problem, it's me", "unclear"), ("Nahi yaar, main hi hoon", "unclear"), ("No worries Ma, it's me only", "unclear"),
    ("Main nahi aa paunga aaj, par message maine hi bheja tha", "unclear"), ("No problem Ma 🙂", "unclear"),
])
def test_read_reply_is_strict(text, event):
    assert verify.read_reply(text, "ACDE") == event


def test_state_machine():
    s = verify.step
    assert s("pending", "yes") == "confirmed" and s("pending", "no") == "denied" and s("pending", "timeout") == "expired"
    assert s("expired", "yes") == "confirmed" and s("expired", "no") == "denied"     # late replies count
    assert s("confirmed", "no") == "denied" and s("confirmed", "timeout") == "confirmed"
    assert all(s("denied", e) == "denied" for e in ("yes", "no", "timeout", "unclear"))
    assert s("pending", "unclear") == "pending"


def test_only_an_explicit_no_is_red():
    t0, code, rp = 1_796_000_000, "ACDE", verify.replay
    assert rp([], code, t0, t0 + 60) == {"state": "pending", "colour": "amber", "unclear_reply": False}
    assert rp([], code, t0, t0 + verify.TTL_S + 1)["state"] == "expired"                    # silence: amber
    assert rp([(t0 + 30, "who is this?")], code, t0, t0 + 3600)["colour"] == "amber"
    assert rp([(t0 + 30, "who is this?")], code, t0, t0 + 60)["unclear_reply"] is True
    assert rp([(t0 + 30, "YES ACDE")], code, t0, t0 + 3600)["colour"] == "green"
    assert rp([(t0 + 30, "NO")], code, t0, t0 + 60)["colour"] == "red"
    assert rp([(t0 + 2400, "NO")], code, t0, t0 + 3000)["state"] == "denied"                # late but explicit
    assert rp([(t0 + 30, "YES ACDE"), (t0 + 90, "no, not me")], code, t0, t0 + 120)["state"] == "denied"
    assert rp([(t0 + 30, "NO"), (t0 + 90, "YES ACDE")], code, t0, t0 + 120)["state"] == "denied"
    assert rp([(t0 - 3600, "NO")], code, t0, t0 + 60)["state"] == "pending"                 # an old message
    assert rp([(t0 + 30, "YES ACDE"), (t0 + 90, "No problem Ma 🙂")], code, t0, t0 + 120)["colour"] == "green"


def test_verify_cards_follow_the_colour_rules():
    t0 = 1_796_000_000
    red = verify.card(verify.replay([(t0, "NO")], "ACDE", t0, t0), "Raju")
    assert red == {"state": "denied", "colour": "red", "headline": "Raju says this is NOT them. Do not pay.", "hint": None}
    amber = verify.card(verify.replay([], "ACDE", t0, t0 + 7200), "Raju")
    assert amber["headline"] == "Not confirmed yet. Don't send money until Raju confirms."
    assert "doesn't mean anything is wrong" in amber["hint"]
    for lang in kc.LANGS:     # no amber text, in any language, calls anyone a scammer
        for key in ("verify.pending", "verify.expired", "verify.expired_hint", "verify.unclear_hint"):
            text = say(key, lang, name="Raju").lower()
            assert "scam" not in text and "धोखा" not in text and "fraud" not in text
    unclear = verify.card(verify.replay([(t0, "Yes it's me")], "ACDE", t0, t0), "Raju", "hi")
    assert unclear["colour"] == "amber" and unclear["hint"].startswith("Raju")


# --- Pause rules --------------------------------------------------------------------------------

def _at(hour):
    return dt.datetime(2026, 11, 30, hour, 15, tzinfo=IST)


def test_an_ordinary_payment_does_not_pause():
    d = pause.check_payment(30_000, "milkman@upi", _at(9), known_payees=["MilkMan@UPI "],
                            past_amounts_paise=[30_000, 25_000, 40_000])
    assert d == Decision("safe", (), 0.7, "nothing_to_do")


@pytest.mark.parametrize("kwargs, reasons", [
    (dict(payee="new@upi"), ("new_payee",)),
    (dict(payee=None), ("new_payee",)),
    (dict(amount=500_000), ("unusual_amount",)),
    (dict(hour=23), ("night_time",)),
    (dict(hour=5), ("night_time",)),
    (dict(texts=["Your account will be blocked today, act immediately"]), ("urgent_language",)),
    (dict(texts=["CBI: a money laundering case is registered against you"]), ("urgent_language",)),
    (dict(collect_ago=300), ("fresh_collect_request",)),
    (dict(payee="x@upi", amount=2_000_000, hour=1), ("new_payee", "unusual_amount", "night_time")),
])
def test_pause_reasons(kwargs, reasons):
    now = _at(kwargs.get("hour", 14))
    collect = int(now.timestamp()) - kwargs["collect_ago"] if "collect_ago" in kwargs else None
    d = pause.check_payment(kwargs.get("amount", 30_000), kwargs.get("payee", "milkman@upi"), now,
                            known_payees=["milkman@upi"], past_amounts_paise=[30_000, 25_000, 40_000],
                            recent_texts=kwargs.get("texts", ["see you at 5"]), collect_request_at=collect)
    assert d.reasons == reasons and d.suggested_action == "pause"
    assert d.verdict == ("danger" if len(reasons) > 1 else "caution")


def test_unusual_amount_thresholds():
    assert pause._unusual(1_000_000, []) and not pause._unusual(999_999, [])            # no history: Rs 10,000
    assert not pause._unusual(150_000, [10_000, 10_000, 10_000])                       # under the Rs 2,000 floor
    assert pause._unusual(200_000, [10_000, 10_000, 10_000])
    assert not pause._unusual(200_000, [100_000, 100_000, 100_000])                    # under 3 x median


def test_stale_collect_requests_and_naive_times():
    now = _at(14)
    old = pause.check_payment(30_000, "milkman@upi", now, known_payees=["milkman@upi"], past_amounts_paise=[30_000] * 3,
                              collect_request_at=int(now.timestamp()) - pause.FRESH_COLLECT_S - 1)
    assert old.verdict == "safe"
    with pytest.raises(ValueError):
        pause.check_payment(1, "a", dt.datetime(2026, 11, 30, 14))


def test_chinese_scam_rules_are_explained_without_alarming_notes():
    """scam_cn (from main) adds its own reasons; they get a general sentence, and score-lowering notes never show."""
    d = decision.check_text("您好，我是公安局民警，您的账户涉嫌洗钱，请立即将资金转入安全账户配合调查，否则将冻结。")
    assert d.verdict == "danger"
    for lang in kc.LANGS:
        words = decision.explain(d, lang)
        assert words["reasons"] and say("reason.other", lang) in words["reasons"]
    safe = decision.check_text("【中国银行】提醒您：公检法机关不会通过电话要求转账至安全账户，谨防诈骗。")
    assert not ({"official_domain_25", "advisory", "public_service_advisory_not_a_scam"} & set(safe.reasons))
