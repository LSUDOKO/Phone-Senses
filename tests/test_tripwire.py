"""Scam tripwire: correlation levels (pure) and the full tool against the mock 'scam' scenario."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from http.server import ThreadingHTTPServer

import pytest

import phone_senses
from phone_senses.kinward_core import tripwire

NOW = 1_800_000_000


def ev(kind: str, minutes_ago: float, **detail) -> dict:
    return {"kind": kind, "ts": int(NOW - minutes_ago * 60), "detail": detail}


@pytest.mark.parametrize("events, level", [
    ([], "clear"),
    ([ev("otp", 2)], "low"),                                        # an OTP on its own is normal
    ([ev("unknown_ring", 5)], "low"),
    ([ev("unknown_call", 10), ev("otp", 3)], "high"),               # stranger talks, then a code arrives
    ([ev("unknown_call", 10), ev("scam_text", 12)], "high"),
    ([ev("remote_access", 4)], "high"),                             # screen sharing alone is a warning
    ([ev("remote_access", 6), ev("otp", 2)], "critical"),           # screen shared while a code arrives
    ([ev("remote_access", 6), ev("collect_request", 1)], "critical"),
    ([ev("unknown_call", 15), ev("otp", 8), ev("debit", 2)], "critical"),
    ([ev("unknown_call", 50), ev("otp", 3)], "low"),                # call is outside the 30 min window
    ([ev("debit", 2)], "low"),                                      # an ordinary payment
])
def test_levels(events, level):
    assert tripwire.assess(events, NOW, 30)["level"] == level


def test_advice_matches_signals():
    r = tripwire.assess([ev("unknown_call", 12), ev("remote_access", 9), ev("collect_request", 2)], NOW, 30)
    text = " ".join(r["advice"])
    assert r["alert"] and "hang up" in text and "screen sharing" in text and "UPI PIN sends money" in text
    assert "1930" in text and "cybercrime.gov.in" in text
    assert [e["kind"] for e in r["timeline"]] == ["unknown_call", "remote_access", "collect_request"]
    assert "1930" not in " ".join(tripwire.assess([ev("remote_access", 3)], NOW, 30)["advice"])


def test_call_event_rules():
    base = {"number": "+917000000999", "ts": NOW}
    assert tripwire.call_event({**base, "name": "Mom", "type": "incoming", "duration": "05:00"}) is None
    assert tripwire.call_event({**base, "type": "incoming", "duration": "04:10"})["kind"] == "unknown_call"
    assert tripwire.call_event({**base, "type": "incoming", "duration": "00:12"})["kind"] == "unknown_ring"
    assert tripwire.call_event({**base, "type": "missed", "duration": "00:00"})["kind"] == "unknown_ring"
    intl = tripwire.call_event({**base, "number": "+447700900123", "type": "incoming", "duration": "1:00"})
    assert intl["detail"]["international"] is True


def test_notification_and_sms_events():
    remote = tripwire.notification_events({"package": "com.anydesk.anydeskandroid", "app": "AnyDesk",
                                           "title": "AnyDesk", "text": "Session active", "ts": NOW})
    assert remote[0]["kind"] == "remote_access"
    cast = tripwire.notification_events({"package": "com.android.systemui", "app": "Systemui",
                                         "title": "Started casting", "text": "your screen", "ts": NOW})
    assert cast and cast[0]["kind"] == "remote_access"
    chat = tripwire.notification_events({"package": "com.whatsapp", "app": "WhatsApp", "title": "Rahul",
                                         "text": "install anydesk na, I'll fix your laptop", "ts": NOW})
    assert chat == []   # a friend's chat message is not a remote session
    sms = tripwire.sms_events({"from": "VM-DEMOBK", "ts": NOW,
                               "_full_body": "731904 is the OTP to reset your UPI PIN. Do not share it."})
    assert [e["kind"] for e in sms] == ["otp"] and "731904" not in json.dumps(sms)
    collect = tripwire.sms_events({"from": "AX-DEMOBK", "ts": NOW,
                                   "_full_body": "SUPPORT DESK has requested Rs 4,999 from you on UPI. Approve the request in your app."})
    assert "collect_request" in [e["kind"] for e in collect]


def test_spoken_warning_is_short_and_safe():
    crit = tripwire.assess([ev("remote_access", 6), ev("otp", 2)], NOW, 30)
    text = tripwire.spoken_warning(crit)
    assert "scam" in text and "1 9 3 0" in text and len(text) < 300
    assert "Hang up" in tripwire.spoken_warning(tripwire.assess([ev("unknown_call", 9), ev("otp", 2)], NOW, 30))


# ---------------------------------------------------------------------------
# End to end against the mock helper with the "scam" scenario


@pytest.fixture()
def scam_plugin(helper, tmp_path):
    secret = secrets.token_hex(32)
    runner = helper.MockRunner(scenario="scam")
    app = helper.App(secret, runner, mock=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), helper.make_handler(app))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    ps = phone_senses
    ps.client.set_client(ps.client.PhoneClient(f"http://127.0.0.1:{server.server_address[1]}", secret, timeout=5))
    ps.storage.set_connector(lambda: sqlite3.connect(tmp_path / "data.db"))
    try:
        yield ps, runner
    finally:
        ps.client.set_client(None)
        ps.storage.set_connector(None)
        server.shutdown()
        server.server_close()


def call(ps, name, **args):
    return json.loads(ps.tools.HANDLERS[name](args))


def test_unknown_scenario_rejected(helper):
    with pytest.raises(ValueError):
        helper.MockRunner(scenario="nope")


def test_scam_guard_finds_the_scam_in_progress(scam_plugin):
    ps, runner = scam_plugin
    r = call(ps, "phone_scam_guard")
    assert r["ok"] and r["level"] == "critical" and r["alert"]
    kinds = [e["kind"] for e in r["timeline"] if not e.get("earlier")]   # older days are remembered too
    assert kinds == ["scam_text", "unknown_call", "remote_access", "remote_access", "otp", "debit"]
    assert r["timeline"][-1]["amount_rs"] == 24999.0
    assert "731904" not in json.dumps(r)            # the OTP never reaches the model
    assert "incident" not in r and "phone_alerted" not in r
    assert not [c for c, _ in runner.calls if c[0] in ("termux-tts-speak", "termux-notification")]


def test_scam_guard_alerts_the_phone(scam_plugin):
    ps, runner = scam_plugin
    r = call(ps, "phone_scam_guard", alert_phone=True)
    assert r["phone_alerted"] == ["notification", "spoken"]
    spoken = [stdin for c, stdin in runner.calls if c[0] == "termux-tts-speak"]
    assert spoken and "scam" in spoken[0] and "731904" not in spoken[0]


def test_scam_guard_window(scam_plugin):
    ps, _ = scam_plugin
    # Only the debit is that recent; without memory it looks like an ordinary payment...
    assert call(ps, "phone_scam_guard", minutes=5, history_days=0)["level"] == "low"
    # ...but the screen-sharing session and the long stranger call from minutes before are remembered.
    r = call(ps, "phone_scam_guard", minutes=5)
    assert r["level"] == "critical" and r["action"] == "recover"
    assert {e["kind"] for e in r["timeline"] if e.get("earlier")} >= {"remote_access", "unknown_call"}
    assert call(ps, "phone_scam_guard", minutes=1000)["window_minutes"] == 180   # clamped to the maximum


def test_scam_guard_watch_rule_alerts_once(scam_plugin):
    ps, runner = scam_plugin
    added = call(ps, "phone_watch_add", kind="scam_guard")
    assert added["ok"] and "scam" in added["rule"]
    first = call(ps, "phone_watch_check", notify_phone=True)
    guard = [m for m in first["matches"] if m["source"] == "scam_guard"]
    assert len(guard) == 1 and guard[0]["level"] == "critical" and guard[0]["phone_alerted"]
    assert first["checked"]["scam_guard"] == "critical"
    again = call(ps, "phone_watch_check", notify_phone=True)
    assert not [m for m in again["matches"] if m["source"] == "scam_guard"]     # same incident: no repeat
    assert len([c for c, _ in runner.calls if c[0] == "termux-tts-speak"]) == 1


def test_scam_guard_quiet_on_an_ordinary_day(plugin):
    ps, _ = plugin
    r = call(ps, "phone_scam_guard")
    assert r["ok"] and not r["alert"] and r["level"] in ("clear", "low")


def test_phone_guard_command(scam_plugin):
    ps, runner = scam_plugin
    text = ps.commands.handle("guard")
    assert text.startswith("⚠ Scam guard: CRITICAL") and "1930" in text and "warned out loud" in text
    assert "731904" not in text


def test_phone_guard_command_quiet(plugin):
    ps, _ = plugin
    assert ps.commands.handle("guard").startswith("Scam guard: ")


def test_own_alert_never_counts_as_a_signal(scam_plugin, monkeypatch):
    ps, _ = scam_plugin
    own = [{"packageName": "com.termux", "title": "Phone Senses: possible scam in progress",
            "content": "Stop screen sharing and uninstall the remote-access app now.", "when": None}]
    import time as _t
    own[0]["when"] = _t.strftime("%Y-%m-%d %H:%M:%S")
    monkeypatch.setattr(ps.tools, "fetch_notifications", lambda: own)
    monkeypatch.setattr(ps.tools, "fetch_sms", lambda *a, **k: [])
    monkeypatch.setattr(ps.client.PhoneClient, "get", lambda self, path, params=None, **kw: [])
    r = call(ps, "phone_scam_guard")
    assert r["level"] == "clear" and "remote_access" not in r["signals"]


# ---------------------------------------------------------------------------
# Decision engine: memory, false alarms, family verdicts, new channels


def test_delivery_call_and_delivery_otp_is_not_an_alarm():
    """The false alarm from everyday life: the courier calls, a delivery OTP arrives, COD is paid by UPI."""
    events = [ev("unknown_call", 10, seconds=45), ev("otp", 6, purpose="delivery"), ev("debit", 2, amount_paise=49900)]
    calm = tripwire.assess(events, NOW, 30, context={"delivery_expected": True})
    assert not calm["alert"] and calm["action"] in ("stay_quiet", "keep_watching")
    # The same stranger call followed by a *bank* OTP and a debit is still a scam pattern.
    assert tripwire.assess([ev("unknown_call", 10), ev("otp", 6), ev("debit", 2)], NOW, 30)["level"] == "critical"


def test_scam_setup_is_remembered_for_days():
    events = [ev("remote_access", 60 * 20), ev("otp", 2)]          # AnyDesk yesterday, an OTP now
    assert tripwire.assess(events, NOW, 30)["alert"]
    assert not tripwire.assess(events, NOW, 30, history_days=0)["alert"]
    old = tripwire.assess([ev("remote_access", 60 * 24 * 8), ev("otp", 2)], NOW, 30)   # beyond the 7 days
    assert old["level"] == "low"


def test_unsure_is_its_own_state():
    r = tripwire.assess([ev("risky_app", 3, what="sideloaded app")], NOW, 30)
    assert r["level"] == "watch" and r["unsure"] and not r["alert"] and r["action"] == "keep_watching"
    assert 0.3 <= r["p_scam"] < 0.6 and r["advice"]


def test_family_false_alarm_verdicts_recalibrate():
    events = [ev("unknown_call", 10), ev("otp", 3)]
    first = tripwire.assess(events, NOW, 30)
    assert first["level"] == "high"
    labels = [{"signature": first["signature"], "verdict": "false_alarm"}]
    assert not tripwire.assess(events, NOW, 30, labels=labels)["alert"]
    assert tripwire.assess(events, NOW, 30, labels=[{"signature": "x", "verdict": "false_alarm"}])["alert"]


def test_actions_follow_the_stakes():
    big = [ev("unknown_call", 10), ev("collect_request", 2, amount_paise=5_000_000)]
    assert tripwire.assess(big, NOW, 30, context={"guardian": "Priya"})["action"] == "trusted_pause"
    assert tripwire.assess(big, NOW, 30)["action"] == "verify_first"
    paused = tripwire.assess(big, NOW, 30, context={"guardian": "Priya"})
    assert "Priya" in " ".join(paused["advice"]) and paused["amount_at_risk_paise"] == 5_000_000
    gone = tripwire.assess([ev("remote_access", 9), ev("otp", 5), ev("debit", 1, amount_paise=100)], NOW, 30)
    assert gone["action"] == "recover" and gone["coercion"] == "likely"


def test_whatsapp_calls_count_like_sim_calls():
    def note(title, text, pkg="com.whatsapp"):
        return {"package": pkg, "app": "WhatsApp", "title": title, "text": text, "ts": NOW}
    ongoing = tripwire.notification_events(note("+91 70000 00999", "Ongoing video call"))
    assert ongoing[0]["kind"] == "unknown_call" and ongoing[0]["detail"]["video"] is True
    assert tripwire.is_strong(ongoing[0])                        # remembered for days
    assert tripwire.notification_events(note("+917000000999", "Missed voice call"))[0]["kind"] == "unknown_ring"
    assert tripwire.notification_events(note("Mom", "Ongoing voice call")) == []       # a saved contact
    assert tripwire.notification_events(note("+917000000999", "Ongoing voice call"), trusted={"7000000999"}) == []


def test_apks_accessibility_and_digital_arrest_scripts():
    apk = tripwire.notification_events({"package": "com.whatsapp", "app": "WhatsApp", "title": "Electricity Office",
                                        "text": "📄 Smart_Meter_Update.apk", "ts": NOW})
    assert [e["kind"] for e in apk] == ["risky_app"]
    acc = tripwire.notification_events({"package": "com.android.settings", "app": "Settings", "title": "Support App",
                                        "text": "Support App can see and control your screen", "ts": NOW})
    assert acc[0]["kind"] == "risky_app" and acc[0]["detail"]["what"] == "accessibility"
    arrest = tripwire.notification_events({
        "package": "com.whatsapp", "app": "WhatsApp", "title": "Mumbai Cyber Crime",
        "text": "CBI has registered a money laundering case on your Aadhaar. Stay on the video call. Do not tell anyone.",
        "ts": NOW})
    assert [e["kind"] for e in arrest] == ["scam_text"]
    assert arrest[0]["detail"]["why"][0] == "police / authority threat"   # rule names only, no message text
    r = tripwire.assess([{**arrest[0], "ts": NOW - 300}, ev("unknown_call", 4, video=True)], NOW, 30)
    assert r["alert"] and "digital arrest" in " ".join(r["advice"])
    sms = tripwire.sms_events({"from": "+919000000001", "ts": NOW,
                               "_full_body": "Install this to update KYC: http://kyc-help.site/app.apk"})
    assert "risky_app" in [e["kind"] for e in sms]
    delivery = tripwire.sms_events({"from": "AX-AMAZON", "ts": NOW,
                                    "_full_body": "Share OTP 4821 with the delivery agent to receive your order."})
    assert delivery[0]["detail"]["purpose"] == "delivery"


def test_guardian_gets_a_trusted_pause_text(scam_plugin):
    ps, runner = scam_plugin
    settings = {"guardian_number": "+919000000104", "guardian_name": "Mom"}

    class Ctx:
        def get_config(self, key, default=None):
            return settings.get(key, default)

    ps.client.configure(Ctx())
    try:
        r = call(ps, "phone_scam_guard", notify_guardian=True)
        assert r["guardian_alerted"] == {"sent": True, "to": "Mom"}
        sms = runner.sent_sms[-1]
        assert sms["to"] == "+919000000104" and "731904" not in sms["text"] and "1930" in sms["text"]
        assert "Mom" in " ".join(r["advice"]) or r["action"] == "recover"
    finally:
        ps.client.configure(None)


def test_mark_false_alarm_and_scam(scam_plugin):
    ps, _ = scam_plugin
    assert call(ps, "phone_incident_mark", verdict="scam")["ok"] is False      # nothing to mark yet
    assert call(ps, "phone_scam_guard")["alert"]
    scam_mark = call(ps, "phone_incident_mark", verdict="scam")
    assert "share_text" in scam_mark and "sancharsaathi" in scam_mark["report"]
    safe = call(ps, "phone_incident_mark", verdict="false_alarm")
    assert safe["trusted_numbers"] == 1 and "7000000999" in ps.storage.trusted_numbers()
    again = call(ps, "phone_scam_guard")
    assert "unknown_call" not in again["signals"]                      # that caller now counts as known


def test_recovery_pack_after_the_scam(scam_plugin):
    ps, _ = scam_plugin
    call(ps, "phone_scam_guard")                                       # fills the incident memory
    pack = call(ps, "phone_recovery_pack", days=1)
    assert pack["ok"] and pack["country"] == "IN" and pack["total_debited_rs"] >= 24999.0
    assert any(d["ref"] == "598877665544" for d in pack["debits"])
    assert not [d for d in pack["debits"] if d["to"] == "ZOMATO LTD"]   # the morning's food order is not fraud
    assert pack["scam_started"] and "left_out" in pack
    assert "+917000000999" in pack["suspect_numbers"] and "AnyDesk" in pack["apps_involved"]
    assert "1930" in pack["steps"][0] and "five calendar days" in " ".join(pack["steps"])
    assert "Rs 24,999.00" in pack["complaint_text"] and "731904" not in json.dumps(pack)
    uk = call(ps, "phone_recovery_pack", days=1, country="GB")
    assert uk["country"] == "UK" and "Action Fraud" in " ".join(uk["steps"]) and "£85,000" in " ".join(uk["steps"])
    assert ps.commands.handle("recover 1").startswith("Recovery (IN)")
    assert "Scam-style message → Scam-style message" not in ps.commands.handle("guard")
