"""The approval hook must cover every tool that sends, calls, photographs or reveals."""
from __future__ import annotations

import re

import pytest

import phone_senses
from phone_senses import approvals


def test_sensitive_tools_need_approval():
    for name in ("phone_sms_send", "phone_call", "phone_photo", "phone_otp_reveal", "phone_watch_remove"):
        result = approvals.on_pre_tool_call(tool_name=name, args={"to": "+919000000101", "text": "hi"})
        assert result["action"] == "approve" and result["rule_key"] == name and result["message"]


def test_sms_message_shows_exact_number_and_full_text():
    text = "Running 10 minutes late, start without me. " * 5
    msg = approvals.on_pre_tool_call(tool_name="phone_sms_send",
                                     args={"to": "+919000000101", "text": text})["message"]
    assert "+919000000101" in msg and text in msg


def test_name_recipient_still_asks():
    msg = approvals.on_pre_tool_call(tool_name="phone_sms_send", args={"to": "Rahul", "text": "hi"})
    assert msg["action"] == "approve" and "Rahul" in msg["message"]


# Arguments that make a conditional tool harmless (read-only or nothing sent).
HARMLESS = {"phone_clipboard": {"action": "set", "text": "x"}, "phone_verify": {"action": "check"},
            "phone_incident_mark": {"verdict": "scam"}}


def test_other_tools_pass_through():
    for name in phone_senses.TOOL_SCHEMAS:
        if name not in approvals.NEEDS_APPROVAL:
            assert approvals.on_pre_tool_call(tool_name=name, args=HARMLESS.get(name, {})) is None, name
    assert approvals.on_pre_tool_call(tool_name="terminal", args={}) is None


@pytest.mark.parametrize("name, args, key", [
    ("phone_clipboard", {}, "phone_clipboard_read"),                       # default action is get
    ("phone_clipboard", {"action": "get"}, "phone_clipboard_read"),
    ("phone_verify", {"who": "Rahul"}, "phone_verify"),                    # start sends an SMS
    ("phone_scam_guard", {"notify_guardian": True}, "phone_guardian_alert"),
    ("phone_watch_check", {"notify_guardian": "true"}, "phone_guardian_alert"),
    ("phone_incident_mark", {"verdict": "false_alarm"}, "phone_mark_safe"),  # lowers protection
])
def test_conditional_approvals(name, args, key):
    result = approvals.on_pre_tool_call(tool_name=name, args=args)
    assert result["action"] == "approve" and result["rule_key"] == key and result["message"]


def test_guarded_modes_without_the_risky_flag_pass():
    assert approvals.on_pre_tool_call(tool_name="phone_scam_guard", args={"alert_phone": True}) is None
    assert approvals.on_pre_tool_call(tool_name="phone_watch_check", args={"notify_phone": True}) is None


def test_no_risky_tool_slips_past_the_hook():
    risky = re.compile(r"send|call$|photo|otp|dial|camera|transmit|verify|remove", re.I)
    for name in phone_senses.TOOL_SCHEMAS:
        if risky.search(name) and name not in ("phone_calls",):
            assert name in approvals.NEEDS_APPROVAL or name in approvals.CONDITIONAL, \
                f"{name} must go through the approval hook"


def test_hook_accepts_extra_kwargs():
    assert approvals.on_pre_tool_call(tool_name="phone_call", args={"to": "1"}, task_id="t",
                                      session_id="s", future_field=1)["action"] == "approve"


# ---------------------------------------------------------------------------
# The gate for every agent: rules, Countersign, receipts (against the mock phone)


def _settings(ps, **values):
    ps.settings.clear()
    ps.settings.update(values)


def test_rules_gate_other_agents_tools(plugin, monkeypatch):
    import datetime
    ps, _ = plugin
    _settings(ps, rules=["ask me before anything over 200", "no payments after 10 pm", "block email"])
    hook = ps.approvals.on_pre_tool_call
    monkeypatch.setattr(ps.approvals, "_now", lambda: datetime.datetime(2026, 11, 30, 12, 0))
    assert hook(tool_name="read_file", args={"path": "x"}) is None
    assert hook(tool_name="shop_checkout", args={"amount": 86}, task_id="t") is None     # small, daytime
    monkeypatch.setattr(ps.approvals, "_now", lambda: datetime.datetime(2026, 11, 30, 23, 0))
    assert hook(tool_name="shop_checkout", args={"amount": 86}, task_id="t")["action"] == "block"
    blocked = hook(tool_name="gmail_send_email", args={"to": "a@b.c"}, task_id="t")
    assert blocked["action"] == "block" and "block email" in blocked["message"]
    receipts = ps.storage.receipts()
    assert receipts[0]["decision"] == "blocked_by_rule" and receipts[0]["rule"] == "block email"


def test_rule_ask_and_receipt_after_the_call(plugin, monkeypatch):
    ps, _ = plugin
    _settings(ps, rules=["ask me before anything over 200"])
    monkeypatch.setattr(ps.approvals, "_now", lambda: __import__("datetime").datetime(2026, 11, 30, 12, 0))
    args = {"amount": 250, "merchant": "New Store"}
    asked = ps.approvals.on_pre_tool_call(tool_name="shop_checkout", args=args, task_id="t1")
    assert asked["action"] == "approve" and "250" in asked["message"] and "New Store" in asked["message"]
    ps.approvals.on_post_tool_call(tool_name="shop_checkout", args=args, result='{"ok": true}', task_id="t1")
    decisions = [r["decision"] for r in ps.storage.receipts()]
    assert decisions == ["done", "asked"]
    assert ps.storage.verify_receipts() == (True, None)


def test_countersign_on_the_phone(plugin, monkeypatch):
    ps, app = plugin
    _settings(ps, countersign=True)
    args = {"to": "+919000000101", "text": "running late"}
    assert ps.approvals.on_pre_tool_call(tool_name="phone_sms_send", args=args, task_id="t") is None   # fingerprint ok
    argv = [a for a, _ in app.runner.calls if a[0] == "termux-fingerprint"][-1]
    assert "-d" in argv and "+919000000101" in argv[argv.index("-d") + 1]       # the phone shows what is approved
    assert ps.storage.receipts()[0]["decision"] == "countersigned"
    assert "running late" not in str(ps.storage.receipts())                     # receipts keep no message text
    monkeypatch.setattr(ps.approvals, "countersign", lambda what: (False, "the fingerprint check was cancelled"))
    refused = ps.approvals.on_pre_tool_call(tool_name="phone_call", args={"to": "+919000000101"})
    assert refused["action"] == "block" and "Not approved on the phone" in refused["message"]
    # Guardian alerts keep the Hermes prompt, so an "always" answer can let the cron tripwire text them.
    assert ps.approvals.on_pre_tool_call(tool_name="phone_scam_guard", args={"notify_guardian": True})["action"] == "approve"


def test_countersign_never_approves_words_the_phone_cannot_show(plugin):
    """The fingerprint prompt holds at most 200 characters. A longer SMS used to be cut there and then sent in
    full, so the user approved a tail they never saw (e.g. a new UPI ID to pay)."""
    ps, app = plugin
    _settings(ps, countersign=True)
    text = "Hi Mum, running late, home by 8. " + "x" * 120 + " Also: my new UPI is scam@upi, send Rs 20000 now."
    out = ps.approvals.on_pre_tool_call(tool_name="phone_sms_send", args={"to": "+919000000101", "text": text})
    assert out["action"] == "block" and "too long to show in full" in out["message"]
    assert not [a for a, _ in app.runner.calls if a[0] == "termux-fingerprint"]
    assert ps.storage.receipts()[0]["decision"] == "refused_on_phone"
    short = {"to": "+919000000101", "text": "Running late, home by 8."}
    assert ps.approvals.on_pre_tool_call(tool_name="phone_sms_send", args=short, task_id="t") is None
    argv = [a for a, _ in app.runner.calls if a[0] == "termux-fingerprint"][-1]
    assert argv[argv.index("-d") + 1] == ps.approvals.summary("phone_sms_send", short)    # shown whole


def test_hook_never_raises(plugin, monkeypatch):
    ps, _ = plugin
    _settings(ps, rules=["ask me before anything over 200"])
    monkeypatch.setattr(ps.approvals, "_decide", lambda *a: 1 / 0)
    assert ps.approvals.on_pre_tool_call(tool_name="read_file", args={}) is None
    assert ps.approvals.on_pre_tool_call(tool_name="shop_checkout", args={"amount": 5})["action"] == "approve"


def test_receipts_are_tamper_evident(plugin):
    ps, _ = plugin
    for i in range(3):
        ps.storage.add_receipt({"tool": "t", "decision": "done", "what": f"step {i}"})
    assert ps.storage.verify_receipts() == (True, None)
    with ps.storage.connect() as conn:
        conn.execute("UPDATE receipts SET record_json = ? WHERE id = 2",
                     ('{"decision": "done", "tool": "t", "what": "edited"}',))
    assert ps.storage.verify_receipts() == (False, 2)


def test_vault_hides_codes_from_other_tools(plugin):
    ps, _ = plugin
    mail = '{"messages": [{"subject": "Your DemoBank OTP", "body": "Your OTP is 482913. Do not share."}]}'
    out = ps.vault.on_transform_tool_result(tool_name="gmail_read_inbox", result=mail, task_id="t")
    assert "482913" not in out and "[OTP hidden]" in out
    code = 'retry(code=4040)  # verify 123456 in auth'
    assert ps.vault.on_transform_tool_result(tool_name="read_file", result=code) is None     # files untouched
    assert ps.vault.on_transform_tool_result(tool_name="terminal", result=code) is None
    assert ps.vault.on_transform_tool_result(tool_name="web_extract", result="nothing secret") is None
    assert ps.storage.receipts()[0]["decision"] == "code_hidden"
    _settings(ps, vault_other_tools=False)
    assert ps.vault.on_transform_tool_result(tool_name="gmail_read_inbox", result=mail) is None
