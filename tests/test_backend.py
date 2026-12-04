"""End-to-end tests of the backend through its HTTP API and the WhatsApp webhook, with the mock WhatsApp
transport and the dev OTP provider. Every number, name and message is synthetic."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient                                   # noqa: E402
from sqlalchemy import select, text                                         # noqa: E402

from backend import auth, flows, main, metrics                              # noqa: E402
from backend.config import ConfigError, Settings                            # noqa: E402
from backend.db import family, metadata, users, verifications               # noqa: E402
from backend.db import feedback as db_feedback, metrics_daily as db_metrics  # noqa: E402
from backend.otp import DevOtpProvider                                      # noqa: E402
from backend.whatsapp import MockTransport                                  # noqa: E402

SHOTS = Path(__file__).parent / "fixtures" / "screenshots"
ME, SON, STRANGER = "+919000000101", "+919000000102", "+917000000999"
SCAM = ("Dear Customer, your SBI account will be BLOCKED today. Update KYC immediately at "
        "http://sbi-kyc-update.top or call 7000000999.")
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract is not installed")


class Env:
    def __init__(self, tmp_path):
        url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/t.db"    # e.g. a throwaway Postgres
        if os.environ.get("TEST_DATABASE_URL"):
            from sqlalchemy import create_engine
            engine = create_engine(url)
            metadata.drop_all(engine)
            with engine.begin() as c:
                c.execute(text("DROP TABLE IF EXISTS alembic_version"))
        self.settings = Settings(server_key="k" * 40, database_url=url,
                                 whatsapp_app_secret="app-secret", whatsapp_verify_token="verify-me",
                                 whatsapp_bot_number="919000000000", android_app_hash="AbCdEfGhIjK")
        self.wa, self.sms = MockTransport(), DevOtpProvider()
        self.app = main.create_app(self.settings, self.wa, self.sms)
        self.http = TestClient(self.app)
        self.device: tuple[str, str] | None = None

    # the app
    def sign_in(self, phone=ME, consent=True, name="Mummy", lang="en"):
        code = self.http.post("/v1/auth/start", json={"phone": phone}).json()["dev_code"]
        out = self.http.post("/v1/auth/verify", json={"phone": phone, "code": code}).json()
        self.device = (out["device_id"], out["device_secret"])
        if consent:
            assert self.call("POST", "/v1/consent", {"agree": True, "name": name, "lang": lang}).status_code == 200
        return out

    def headers(self, method, path, body=b"", device=None, ts=None, nonce=None):
        device_id, secret = device or self.device
        ts, nonce = str(ts or int(time.time())), nonce or secrets.token_hex(16)
        return {"X-PS-Device": device_id, "X-PS-Timestamp": ts, "X-PS-Nonce": nonce,
                "X-PS-Signature": auth.sign(secret, method, path, ts, nonce, body), "Content-Type": "application/json"}

    def call(self, method, path, payload=None, raw: bytes | None = None, **kw):
        body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else b"")
        return self.http.request(method, path, content=body, headers=self.headers(method, path, body, **kw))

    # WhatsApp
    def whatsapp(self, sender, text=None, image=None, payload=None, msg_id=None):
        m = {"from": sender.lstrip("+"), "id": msg_id or f"wamid.{secrets.token_hex(6)}", "timestamp": str(int(time.time()))}
        if image is not None:
            self.wa.media["media-1"] = image
            m.update(type="image", image={"id": "media-1", "mime_type": "image/png"})
        elif payload is not None:
            m.update(type="button", button={"payload": payload, "text": "button"})
        else:
            m.update(type="text", text={"body": text})
        body = json.dumps({"object": "whatsapp_business_account",
                           "entry": [{"changes": [{"value": {"messages": [m]}}]}]}).encode()
        sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
        before = len(self.wa.outbox)
        r = self.http.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sig})
        assert r.status_code == 200
        return self.wa.outbox[before:]

    def db(self):
        return self.app.state.engine.begin()


@pytest.fixture()
def env(tmp_path):
    return Env(tmp_path)


def to(sent, number):
    return [m for m in sent if m["to"] == number]


# --- config fails closed ------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    dict(server_key="short"),
    dict(env="prod"),                                                   # dev OTP and mock WhatsApp in prod
    dict(env="prod", otp_provider="msg91"),                             # mock WhatsApp in prod
    dict(whatsapp_transport="cloud"),                                   # cloud without credentials
    dict(env="qa"),
    dict(retention_hours=0),
])
def test_unsafe_settings_refuse_to_start(bad):
    with pytest.raises(ConfigError):
        Settings(**{"server_key": "k" * 40, **bad}).checked()


def test_settings_from_env():
    s = Settings.from_env({"SERVER_KEY": "x" * 32, "RETENTION_HOURS": "48", "OCR_LANGS": "eng"})
    assert s.retention_hours == 48 and s.ocr_langs == "eng" and s.env == "dev"


# --- sign in and request signing ----------------------------------------------------------------

def test_sign_in_with_a_code_and_signed_requests(env, caplog):
    caplog.set_level(logging.DEBUG)
    start = env.http.post("/v1/auth/start", json={"phone": "90000 00101"}).json()
    code = start["dev_code"]
    phone, sms = env.sms.outbox[-1]
    assert phone == ME and code in sms and sms.endswith("AbCdEfGhIjK") and len(sms.encode()) <= 140
    wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
    assert env.http.post("/v1/auth/verify", json={"phone": ME, "code": wrong}).status_code == 401
    out = env.http.post("/v1/auth/verify", json={"phone": ME, "code": code}).json()
    assert out["consent_needed"] is True and len(out["device_secret"]) == 64
    env.device = (out["device_id"], out["device_secret"])
    assert env.call("GET", "/v1/consent").status_code == 200
    assert env.http.post("/v1/auth/verify", json={"phone": ME, "code": code}).status_code == 401   # used once
    assert code not in caplog.text and ME not in caplog.text                                       # never logged


def test_wrong_codes_lock_the_challenge(env):
    code = env.http.post("/v1/auth/start", json={"phone": ME}).json()["dev_code"]
    wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
    for _ in range(auth.OTP_ATTEMPTS):
        assert env.http.post("/v1/auth/verify", json={"phone": ME, "code": wrong}).status_code == 401
    assert env.http.post("/v1/auth/verify", json={"phone": ME, "code": code}).status_code == 401


def test_code_sends_are_rate_limited(env):
    for _ in range(auth.OTP_SENDS_PER_HOUR):
        assert env.http.post("/v1/auth/start", json={"phone": ME}).status_code == 200
    assert env.http.post("/v1/auth/start", json={"phone": ME}).status_code == 429
    assert env.http.post("/v1/auth/start", json={"phone": "12"}).status_code == 400


def _in_parallel(n, fn):
    import threading
    out, threads = [], [threading.Thread(target=lambda i=i: out.append(fn(i))) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return out


def test_parallel_guesses_still_get_only_five_tries(env, monkeypatch):
    """The attempt count was read, compared, then written back: guesses sent at the same moment all read
    "0 tries so far", so one burst could check far more than OTP_ATTEMPTS codes against a 6-digit code."""
    code = env.http.post("/v1/auth/start", json={"phone": ME}).json()["dev_code"]
    real = auth.code_hash
    monkeypatch.setattr(auth, "code_hash", lambda *a: (time.sleep(0.05), real(*a))[1])   # a slow server
    wrong = [f"{(int(code) + i) % 10 ** 6:06d}" for i in range(1, 21)]
    answers = _in_parallel(20, lambda i: TestClient(env.app).post(
        "/v1/auth/verify", json={"phone": ME, "code": wrong[i]}).json()["detail"])
    assert answers.count("wrong code") == auth.OTP_ATTEMPTS                  # the others were never compared
    assert env.http.post("/v1/auth/verify", json={"phone": ME, "code": code}).status_code == 401


def test_parallel_requests_send_at_most_five_codes_an_hour(env, monkeypatch):
    real = auth.new_otp
    monkeypatch.setattr(auth, "new_otp", lambda: (time.sleep(0.05), real())[1])
    _in_parallel(15, lambda i: TestClient(env.app).post("/v1/auth/start", json={"phone": ME}).status_code)
    assert len(env.sms.outbox) == auth.OTP_SENDS_PER_HOUR


def test_requests_fail_closed(env):
    env.sign_in()
    good = env.call("GET", "/v1/family")
    assert good.status_code == 200
    assert env.http.get("/v1/family").status_code == 401                                        # unsigned
    assert env.call("GET", "/v1/family", device=(env.device[0], "0" * 64)).status_code == 401    # wrong secret
    assert env.call("GET", "/v1/family", ts=int(time.time()) - 120).status_code == 401          # stale
    h = env.headers("GET", "/v1/family", nonce="same-nonce")
    assert env.http.get("/v1/family", headers=h).status_code == 200
    assert env.http.get("/v1/family", headers=h).status_code == 401                             # replay
    body = json.dumps({"text": "hello"}).encode()
    h = env.headers("POST", "/v1/check", body)
    assert env.http.post("/v1/check", content=b'{"text": "tampered"}', headers=h).status_code == 401
    assert env.call("GET", "/v1/family", device=("unknown-device", auth.device_secret("k" * 40, "unknown-device"))
                    ).status_code == 401                                                        # never signed in


# --- consent, Check anything --------------------------------------------------------------------

def test_server_processing_is_disclosed_before_first_use(env):
    env.sign_in(consent=False)
    r = env.call("POST", "/v1/check", {"text": SCAM})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "consent_required"
    assert "24 hours" in r.json()["detail"]["disclosure"] and "read on your phone" in r.json()["detail"]["disclosure"]
    assert "सर्वर" in env.call("GET", "/v1/consent?lang=hi").json()["disclosure"]
    env.call("POST", "/v1/consent", {"agree": True})
    assert env.call("POST", "/v1/check", {"text": SCAM}).json()["verdict"] == "danger"


def test_check_text(env):
    env.sign_in(lang="hi")
    out = env.call("POST", "/v1/check", {"text": SCAM}).json()
    assert out["verdict"] == "danger" and out["suggested_action"] == "do_not_pay" and out["confidence"] >= 0.7
    assert out["headline"] == "यह धोखाधड़ी लगती है।" and out["reasons"] and out["action"]
    assert env.call("POST", "/v1/check", {"text": "Dinner at 8?"}).json()["verdict"] == "safe"


@needs_tesseract
@pytest.mark.parametrize("name, verdict", [
    ("sms_kyc_scam.png", "danger"), ("wa_digital_arrest.png", "danger"),
    ("hi_bijli_scam.png", "caution"), ("safe_chat.png", "safe"),
])
def test_check_real_screenshots(env, name, verdict):
    env.sign_in()
    out = env.call("POST", "/v1/check/image", raw=(SHOTS / name).read_bytes()).json()
    assert out["verdict"] == verdict, out


def test_unreadable_images_are_unsure_not_safe(env):
    env.sign_in()
    for junk in (b"not an image", b"", b"\x89PNG\r\n\x1a\n" + b"\0" * 100):
        out = env.call("POST", "/v1/check/image", raw=junk).json()
        assert out["verdict"] == "unsure" and out["reasons"] == [
            "We couldn't read that picture. Try a clearer screenshot, or paste the text."]


# --- family invite with opt-in ------------------------------------------------------------------

def invite_son(env):
    out = env.call("POST", "/v1/family", {"name": "Raju", "phone": "9000000102"}).json()
    code = out["link"].rsplit("%20", 1)[1]
    return out, code


def test_family_invite_needs_the_members_opt_in(env):
    env.sign_in()
    out, code = invite_son(env)
    assert out["status"] == "invited" and out["link"].startswith("https://wa.me/919000000000?text=JOIN%20")
    assert out["link"] in out["share_text"] and "private messages" in out["share_text"]
    assert env.wa.outbox == []                                     # the bot never writes to the member first
    assert env.call("POST", "/v1/verify", {"member_id": out["id"]}).status_code == 400   # not opted in yet
    assert env.wa.outbox == []
    stranger = env.whatsapp(STRANGER, f"JOIN {code}")
    assert "different phone number" in stranger[0]["text"]
    joined = env.whatsapp(SON, f"join {code.lower()}")
    assert joined[0]["to"] == SON and "family for Mummy" in joined[0]["text"]
    assert env.call("GET", "/v1/family").json()["members"] == [
        {"id": out["id"], "name": "Raju", "phone": SON, "status": "active"}]
    assert env.call("POST", "/v1/family", {"name": "Raju again", "phone": SON}).json()["error"] == "error.already_family"
    assert env.call("POST", "/v1/family", {"name": "Me", "phone": ME}).json()["error"] == "error.self_invite"
    assert env.call("POST", "/v1/family", {"name": "X", "phone": "123"}).json()["error"] == "error.bad_phone"
    assert "won't send" in env.whatsapp(SON, "STOP")[0]["text"]
    assert env.call("GET", "/v1/family").json()["members"][0]["status"] == "stopped"
    assert env.call("POST", "/v1/verify", {"member_id": out["id"]}).status_code == 400   # opted out: nothing sent
    assert "isn't valid" in env.whatsapp(SON, f"JOIN {code}")[0]["text"]
    assert env.call("DELETE", f"/v1/family/{out['id']}").status_code == 200
    assert env.call("DELETE", f"/v1/family/{out['id']}").status_code == 404


# --- Kin Verify ---------------------------------------------------------------------------------

def joined_son(env):
    env.sign_in()
    out, code = invite_son(env)
    env.whatsapp(SON, f"JOIN {code}")
    return out["id"]


def test_kin_verify_colours(env):
    member = joined_son(env)
    start = env.call("POST", "/v1/verify", {"member_id": member}).json()
    assert start["colour"] == "amber" and start["headline"] == "Not confirmed yet. Don't send money until Raju confirms."
    sent = env.wa.outbox[-1]
    assert sent["to"] == SON and sent["type"] == "template" and sent["name"] == "kin_verify_request"
    assert sent["params"] == ["Mummy"] and sent["buttons"][1] == f"KV:{start['id']}:NO"
    assert "thank you" in env.whatsapp(SON, payload=sent["buttons"][1])[0]["text"].lower()
    red = env.call("GET", f"/v1/verify/{start['id']}").json()
    assert red["colour"] == "red" and red["headline"] == "Raju says this is NOT them. Do not pay."
    assert env.whatsapp(SON, payload=sent["buttons"][0])                    # a later yes does not undo a no
    assert env.call("GET", f"/v1/verify/{start['id']}").json()["state"] == "denied"

    again = env.call("POST", "/v1/verify", {"member_id": member}).json()
    yes = env.wa.outbox[-1]["buttons"][0]
    env.whatsapp(SON, payload=yes)
    assert env.call("GET", f"/v1/verify/{again['id']}").json()["colour"] == "green"
    forged = yes.rsplit(":", 1)[0] + ":ZZZZ"
    third = env.call("POST", "/v1/verify", {"member_id": member}).json()
    env.whatsapp(SON, payload=forged.replace(f"KV:{again['id']}:", f"KV:{third['id']}:"))
    assert env.call("GET", f"/v1/verify/{third['id']}").json()["colour"] == "amber"    # wrong code is not a yes
    assert env.whatsapp(STRANGER, payload=f"KV:{third['id']}:NO") and \
        env.call("GET", f"/v1/verify/{third['id']}").json()["colour"] == "amber"       # only the member's number


def test_kin_verify_silence_and_unclear_replies_stay_amber(env):
    member = joined_son(env)
    v = env.call("POST", "/v1/verify", {"member_id": member}).json()
    env.whatsapp(SON, "Yes it's me")                                         # no code: unclear
    unclear = env.call("GET", f"/v1/verify/{v['id']}").json()
    assert unclear["colour"] == "amber" and "not clearly" in unclear["hint"]
    with env.db() as c:
        c.execute(verifications.update().values(started_at=int(time.time()) - 31 * 60))
    expired = env.call("GET", f"/v1/verify/{v['id']}").json()
    assert expired["state"] == "expired" and expired["colour"] == "amber" and "scam" not in json.dumps(expired).lower()


def test_a_typed_no_never_turns_another_requesters_check_red(env):
    """The son is family for both Mummy and Papa, and both asked. A typed "No" carries no check code, so it
    can't say whose question it answers: both stay amber, flagged unclear, and the son is asked to tap a button."""
    dad = "+919000000103"
    mum_member = joined_son(env)
    mum_device = env.device
    env.sign_in(phone=dad, name="Papa")
    dad_member, code = invite_son(env)
    env.whatsapp(SON, f"JOIN {code}")
    v_mum = env.call("POST", "/v1/verify", {"member_id": mum_member}, device=mum_device).json()["id"]
    v_dad = env.call("POST", "/v1/verify", {"member_id": dad_member["id"]}).json()["id"]
    dad_yes = env.wa.outbox[-1]["buttons"][0]

    asked = env.whatsapp(SON, "No")
    mum = env.call("GET", f"/v1/verify/{v_mum}", device=mum_device).json()
    dad_card = env.call("GET", f"/v1/verify/{v_dad}").json()
    assert (mum["colour"], dad_card["colour"]) == ("amber", "amber")
    assert "not clearly" in mum["hint"] and "not clearly" in dad_card["hint"]
    assert "tap Yes or No" in to(asked, SON)[0]["text"] and not to(asked, ME) and not to(asked, dad)

    env.whatsapp(SON, f"yes {dad_yes.rsplit(':', 1)[1]}")                    # the code says which question
    assert env.call("GET", f"/v1/verify/{v_dad}").json()["colour"] == "green"
    assert env.call("GET", f"/v1/verify/{v_mum}", device=mum_device).json()["colour"] == "amber"
    env.whatsapp(SON, payload=f"KV:{v_mum}:NO")                                # a button names its check
    assert env.call("GET", f"/v1/verify/{v_mum}", device=mum_device).json()["colour"] == "red"
    assert env.call("GET", f"/v1/verify/{v_dad}").json()["colour"] == "green"


def test_whatsapp_requester_hears_the_answer(env):
    member = joined_son(env)
    env.whatsapp(ME, "hi")                                                    # Mummy also uses the bot
    env.whatsapp(ME, "AGREE")
    sent = env.whatsapp(ME, "VERIFY raju")
    assert "We've asked Raju" in to(sent, ME)[0]["text"] and to(sent, SON)[0]["name"] == "kin_verify_request"
    answer = env.whatsapp(SON, "NO")
    assert to(answer, ME)[0]["text"] == "Raju says this is NOT them. Do not pay."
    with env.db() as c:                                                       # a day later: only a template
        c.execute(users.update().where(users.c.phone == ME).values(wa_last_at=int(time.time()) - 25 * 3600))
    env.call("POST", "/v1/verify", {"member_id": member})
    late = to(env.whatsapp(SON, payload=env.wa.outbox[-1]["buttons"][0]), ME)
    assert late == [{"to": ME, "type": "template", "name": "verification_confirmed", "lang": "en",
                     "params": ["Raju"], "buttons": []}]


# --- Recover ------------------------------------------------------------------------------------

def test_recover_india(env):
    env.sign_in(consent=False)                     # recovery steps never need server processing
    out = env.call("GET", "/v1/recover?lang=hi").json()
    assert len(out["steps"]) == 6 and "1930" in out["steps"][0] and out["title"].startswith("अगर")
    env.whatsapp(STRANGER, "hi")
    env.whatsapp(STRANGER, "AGREE")
    msg = env.whatsapp(STRANGER, "RECOVER")[0]["text"]
    assert "1930" in msg and "https://cybercrime.gov.in" in msg and msg.count("\n") == 6


# --- the bot ------------------------------------------------------------------------------------

def test_bot_discloses_first_and_checks_after(env):
    first = env.whatsapp(STRANGER, SCAM)
    assert len(first) == 1 and "AGREE" in first[0]["text"] and "🔴" not in first[0]["text"]   # not processed yet
    assert "Send me any message" in env.whatsapp(STRANGER, "agree")[0]["text"]
    scam = env.whatsapp(STRANGER, SCAM)[0]["text"]
    assert scam.startswith("🔴 This looks like a scam.")
    forwarded = env.whatsapp(STRANGER, "Verify your account now")[0]["text"]
    assert forwarded[0] in "🔴🟠🟡🟢"                                          # checked, not taken as a command
    assert env.whatsapp(STRANGER, "आपका खाता आज बंद हो जाएगा, तुरंत KYC अपडेट करें")[0]["text"].startswith("🟠")
    assert "hindi" not in env.whatsapp(STRANGER, "HINDI")[0]["text"].lower()
    assert env.whatsapp(STRANGER, "Dinner at 8?")[0]["text"].startswith("🟢 हमें")


@needs_tesseract
def test_bot_reads_a_screenshot(env):
    env.whatsapp(STRANGER, "hi")
    env.whatsapp(STRANGER, "AGREE")
    out = env.whatsapp(STRANGER, image=(SHOTS / "wa_digital_arrest.png").read_bytes())
    assert out[0]["text"].startswith("🔴")


def test_bot_acts_once_per_message_and_survives_bad_input(env):
    assert len(env.whatsapp(STRANGER, "hi", msg_id="wamid.same")) == 1
    assert env.whatsapp(STRANGER, "hi", msg_id="wamid.same") == []             # WhatsApp retry: no second reply
    env.whatsapp(STRANGER, "AGREE")
    assert env.whatsapp(STRANGER, "HELLO THERE")[0]["text"].startswith("🟢")
    env.wa.media.clear()
    body = json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": STRANGER[1:], "id": "wamid.img", "timestamp": "1", "type": "image", "image": {"id": "gone"}},
        {"from": STRANGER[1:], "id": "wamid.sticker", "timestamp": "1", "type": "sticker"},
        {"id": "no-sender", "type": "text"}]}}]}]}).encode()
    sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
    before = len(env.wa.outbox)
    assert env.http.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sig}).status_code == 200
    replies = env.wa.outbox[before:]
    assert "couldn't read" in replies[0]["text"] and "Send me any message" in replies[1]["text"]


def test_bot_family_commands(env):
    env.whatsapp(ME, "hi")
    env.whatsapp(ME, "AGREE")
    out = env.whatsapp(ME, "FAMILY Raju 9000000102")[0]["text"]
    assert out.startswith("Forward the message below to Raju") and "wa.me/919000000000" in out
    assert "hasn't accepted" in env.whatsapp(ME, "VERIFY Raju")[0]["text"]
    code = out.rsplit("JOIN%20", 1)[1].split()[0]
    env.whatsapp(SON, f"JOIN {code}")
    assert "We've asked Raju" in to(env.whatsapp(ME, "verify RAJU"), ME)[0]["text"]
    assert "already" in env.whatsapp(ME, "FAMILY Raju 9000000102")[0]["text"]


def test_webhook_fails_closed(env, tmp_path):
    body = b'{"entry": []}'
    assert env.http.post("/webhook/whatsapp", content=body).status_code == 401
    assert env.http.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}
                         ).status_code == 401
    sig = "sha256=" + hmac.new(b"app-secret", b"not json", hashlib.sha256).hexdigest()
    assert env.http.post("/webhook/whatsapp", content=b"not json", headers={"X-Hub-Signature-256": sig}).status_code == 400
    ok = env.http.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                   "hub.challenge": "1234"})
    assert ok.text == "1234"
    assert env.http.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope",
                                                     "hub.challenge": "1"}).status_code == 403
    unset = main.create_app(Settings(server_key="k" * 40, database_url=f"sqlite:///{tmp_path}/u.db"))
    client = TestClient(unset)
    assert client.post("/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256="}).status_code == 401
    assert client.get("/webhook/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "",
                                                   "hub.challenge": "1"}).status_code == 403


# --- privacy: delete my data, retention, nothing stored -----------------------------------------

def test_delete_my_data(env):
    member = joined_son(env)
    env.call("POST", "/v1/verify", {"member_id": member})
    assert env.call("DELETE", "/v1/me").json() == {"ok": True, "deleted": True}
    assert env.call("GET", "/v1/family").status_code == 401                    # the device is gone too
    with env.db() as c:
        for table in metadata.sorted_tables:
            if table.name not in ("seen_messages", "metrics_daily"):    # anonymous counts are kept
                assert c.execute(select(table)).first() is None, table.name


def test_member_can_delete_their_data(env):
    joined_son(env)
    assert "deleted" in env.whatsapp(SON, "DELETE")[0]["text"]
    assert env.call("GET", "/v1/family").json()["members"] == []


def test_short_lived_data_is_purged(env):
    member = joined_son(env)
    env.call("POST", "/v1/verify", {"member_id": member})
    with env.db() as c:
        c.execute(verifications.update().values(started_at=int(time.time()) - 25 * 3600))
    with TestClient(env.app) as running:                                      # starting the app purges
        assert running.get("/health").status_code == 200
    with env.db() as c:
        assert c.execute(select(verifications)).first() is None
        assert c.execute(select(family)).first() is not None                  # the family list stays


def test_no_message_text_is_ever_stored(env):
    env.whatsapp(STRANGER, SCAM)
    env.whatsapp(STRANGER, "AGREE")
    env.whatsapp(STRANGER, SCAM)
    env.sign_in()
    env.call("POST", "/v1/check", {"text": SCAM})
    with env.db() as c:
        dump = json.dumps([[list(map(str, row)) for row in c.execute(select(t))] for t in metadata.sorted_tables])
        assert "BLOCKED" not in dump and "sbi-kyc" not in dump
        assert c.execute(text("select count(*) from users")).scalar() == 2


def test_lang_detection_and_phones():
    assert flows.lang_of("आपका खाता") == "hi" and flows.lang_of("hello", "hi") == "hi"
    assert flows.norm_phone("+91 90000-00101") == flows.norm_phone("9000000101") == flows.norm_phone("919000000101") == ME
    assert flows.norm_phone("+44 7700 900123") == "+447700900123"
    for bad in ("", "123", "+0123456789", "abc"):
        with pytest.raises(flows.FlowError):
            flows.norm_phone(bad)
    assert users.c.phone is not None


def test_cloud_transport_builds_meta_payloads(monkeypatch):
    from backend.whatsapp import CloudTransport
    calls = []
    t = CloudTransport("token", "12345", "v21.0")
    monkeypatch.setattr(t, "_request", lambda url, body=None: calls.append((url, body)) or b'{"url": "https://x/m"}')
    t.send_text("+919000000102", "hello")
    t.send_template("+919000000102", "kin_verify_request", "hi", ["Mummy"], ["KV:1:YES:ACDE", "KV:1:NO"])
    t.fetch_media("m1")
    assert calls[0] == ("https://graph.facebook.com/v21.0/12345/messages", {
        "messaging_product": "whatsapp", "to": "919000000102", "type": "text",
        "text": {"body": "hello", "preview_url": False}})
    tpl = calls[1][1]["template"]
    assert tpl["name"] == "kin_verify_request" and tpl["language"] == {"code": "hi"}
    assert tpl["components"][0] == {"type": "body", "parameters": [{"type": "text", "text": "Mummy"}]}
    assert tpl["components"][2] == {"type": "button", "sub_type": "quick_reply", "index": "1",
                                    "parameters": [{"type": "payload", "payload": "KV:1:NO"}]}
    assert [c[0] for c in calls[2:]] == ["https://graph.facebook.com/v21.0/m1", "https://x/m"]


def test_access_logs_drop_query_strings():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', (
        "127.0.0.1:1", "GET", "/webhook/whatsapp?hub.verify_token=secret&hub.challenge=1", "1.1", 200), None)
    assert main.NoQueryStrings().filter(record) and "secret" not in record.getMessage()
    assert logging.getLogger("uvicorn.access").filters


def test_dev_outbox_exists_only_in_dev_with_the_mock(env, tmp_path):
    env.sign_in()
    invite_son(env)
    assert env.http.get("/dev/whatsapp/outbox").json() == {"messages": []}
    cloud = Settings(server_key="k" * 40, database_url=f"sqlite:///{tmp_path}/c.db", whatsapp_transport="cloud",
                     whatsapp_token="t", whatsapp_phone_number_id="1", whatsapp_app_secret="s", whatsapp_verify_token="v")
    assert TestClient(main.create_app(cloud)).get("/dev/whatsapp/outbox").status_code == 404


# --- pilot: feedback, status, metrics, staging ---------------------------------------------------

def test_feedback_is_short_lived_and_counted(env):
    env.sign_in()
    res = env.call("POST", "/v1/check", {"text": SCAM}).json()
    assert res["reason_codes"] and "look_alike_or_risky_link" in res["reason_codes"]
    assert env.call("POST", "/v1/feedback", {"verdict": "danger", "right": False, "reason_codes": res["reason_codes"],
                                             "note": "It was really my bank"}).json() == {"ok": True}
    assert env.call("POST", "/v1/feedback", {"verdict": "maybe", "right": True}).status_code == 400
    assert env.call("POST", "/v1/feedback", {"verdict": "safe", "right": True, "note": "x" * 501}).status_code == 422
    with env.db() as c:
        row = c.execute(select(db_feedback)).mappings().one()
        assert row["note"] == "It was really my bank" and "BLOCKED" not in json.dumps(dict(row))
        c.execute(db_feedback.update().values(created_at=int(time.time()) - 25 * 3600))
    env.app.state.purge_now()
    with env.db() as c:
        assert c.execute(select(db_feedback)).first() is None                  # gone after RETENTION_HOURS
        out = metrics.report(c)
    assert out["false_alarms_reported"] == 1 and out["scams_flagged"] == 1
    assert out["reasons_marked_wrong"]["look_alike_or_risky_link"] == 1
    assert out["feedback"] == {"danger:wrong": 1}


def test_metrics_count_without_content(env):
    member = joined_son(env)
    env.call("POST", "/v1/check", {"text": "Dinner at 8?"})
    env.whatsapp(STRANGER, "hi"); env.whatsapp(STRANGER, "AGREE"); env.whatsapp(STRANGER, SCAM)
    env.call("POST", "/v1/verify", {"member_id": member})
    env.whatsapp(SON, payload=env.wa.outbox[-1]["buttons"][1])                   # denied
    env.call("POST", "/v1/verify", {"member_id": member})                         # never answered
    with env.db() as c:
        c.execute(verifications.update().where(verifications.c.state == "pending")
                  .values(started_at=int(time.time()) - 25 * 3600))
    env.app.state.purge_now()
    assert env.call("POST", "/v1/status", {"auto_protect": True, "call_warnings": True}).json() == {"ok": True}
    with env.db() as c:
        out = metrics.report(c)
        dump = json.dumps([[list(map(str, r)) for r in c.execute(select(t))] for t in (db_metrics,)])
    assert out["checks"]["safe"] == 1 and out["checks"]["danger"] == 1
    assert out["checks_by_channel"] == {"app": 1, "bot": 1}
    assert out["kin_verify"] == {"started": 2, "confirmed": 0, "denied": 1, "no_answer": 1}
    assert out["people"]["auto_protect_on"] == 1 and out["people"]["payment_warnings_on"] == 0
    assert out["people"]["active_last_7_days"] >= 1
    assert "+91" not in dump and "BLOCKED" not in dump and "Raju" not in dump   # counters carry no content


def test_retention_definition(env):
    env.sign_in()
    now = int(time.time())
    with env.db() as c:
        c.execute(users.update().values(created_at=now - 40 * 86400, last_active_at=now - 35 * 86400))   # 5 days only
        out = metrics.report(c, now=now)
    assert out["retention_7d"] == {"eligible": 1, "retained": 0, "rate": 0.0}
    with env.db() as c:
        c.execute(users.update().values(last_active_at=now))
        out = metrics.report(c, now=now)
    assert out["retention_7d"]["retained"] == 1 and out["retention_30d"]["retained"] == 1


def test_delete_my_data_removes_feedback_and_status(env):
    env.sign_in()
    env.call("POST", "/v1/feedback", {"verdict": "safe", "right": True, "note": "fine"})
    env.call("POST", "/v1/status", {"auto_protect": True})
    env.call("DELETE", "/v1/me")
    with env.db() as c:
        assert c.execute(select(db_feedback)).first() is None and c.execute(select(users)).first() is None
        assert metrics.report(c)["feedback"] == {"safe:right": 1}                  # anonymous counts remain


def test_staging_hides_codes_and_uses_private_files(tmp_path):
    otp_file, wa_file = tmp_path / "sms.jsonl", tmp_path / "wa.jsonl"
    s = Settings(env="staging", server_key="k" * 40, database_url=f"sqlite:///{tmp_path}/s.db", otp_provider="file",
                 otp_file=str(otp_file), whatsapp_mock_file=str(wa_file), whatsapp_app_secret="app-secret",
                 android_app_hash="AbCdEfGhIjK")
    client = TestClient(main.create_app(s))
    out = client.post("/v1/auth/start", json={"phone": ME}).json()
    assert "dev_code" not in out                                               # never in a response outside dev
    line = json.loads(otp_file.read_text().splitlines()[-1])
    assert line["to"] == ME and line["text"].endswith("AbCdEfGhIjK")
    assert oct(otp_file.stat().st_mode & 0o777) == "0o600"
    assert client.get("/docs").status_code == 404 and client.get("/dev/whatsapp/outbox").status_code == 404
    with pytest.raises(ConfigError):
        Settings(env="prod", server_key="k" * 40, otp_provider="file", otp_file="x").checked()
    with pytest.raises(ConfigError):
        Settings(env="staging", server_key="k" * 40, otp_provider="file").checked()


def test_migrations_build_exactly_the_models(tmp_path):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from backend import db as bdb
    url = f"sqlite:///{tmp_path}/m.db"
    engine = bdb.connect(url)
    bdb.connect(url)                                                          # a second start is a no-op
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), metadata) == []
        head = c.execute(text("select version_num from alembic_version")).scalar()
    from alembic.script import ScriptDirectory
    from alembic.config import Config
    cfg = Config(); cfg.set_main_option("script_location", str(bdb.MIGRATIONS))
    assert head == ScriptDirectory.from_config(cfg).get_current_head()


def test_plain_postgres_urls_are_accepted_and_purge_interval_is_bounded():
    from backend.db import sqlalchemy_url
    assert sqlalchemy_url("postgresql://u:p@ep-x.ap-southeast-1.aws.neon.tech/db?sslmode=require") == \
        "postgresql+psycopg://u:p@ep-x.ap-southeast-1.aws.neon.tech/db?sslmode=require"
    assert sqlalchemy_url("postgres://u@h/db") == "postgresql+psycopg://u@h/db"
    assert sqlalchemy_url("sqlite:///x.db") == "sqlite:///x.db"
    assert Settings(server_key="k" * 40).purge_interval_minutes == 60
    with pytest.raises(ConfigError):
        Settings(server_key="k" * 40, purge_interval_minutes=1).checked()


# --- pilot sign-in: invite codes, optional Google, production in pilot mode ---------------------

def pilot_settings(tmp_path, **kw):
    base = dict(env="prod", server_key="k" * 40, database_url=f"sqlite:///{tmp_path}/pilot.db", sign_in="invite",
                otp_provider="none", whatsapp_transport="off")
    return Settings(**{**base, **kw})


def test_production_starts_in_pilot_mode_and_fails_closed_otherwise(tmp_path):
    app = main.create_app(pilot_settings(tmp_path))                          # no SMS provider, no WhatsApp yet
    client = TestClient(app)
    assert client.get("/v1/auth/methods").json() == {"methods": ["invite"]}
    assert client.post("/v1/auth/start", json={"phone": ME}).status_code == 404   # SMS sign-in is off
    assert client.post("/webhook/whatsapp", content=b"{}").status_code == 503
    for bad in (dict(sign_in="sms", otp_provider="dev"), dict(sign_in="sms", otp_provider="none"),
                dict(sign_in="google"), dict(sign_in="magic"), dict(sign_in=""), dict(whatsapp_transport="mock")):
        with pytest.raises(ConfigError):
            pilot_settings(tmp_path, **bad).checked()


def test_invite_code_signs_in_once_and_is_stored_only_as_a_hash(tmp_path):
    from backend import invites
    from backend.db import invite_codes
    app = main.create_app(pilot_settings(tmp_path))
    client = TestClient(app)
    with app.state.engine.begin() as c:
        code, spare, stale = invites.create(c, "k" * 40, 3, 72, "Sharma family")
        c.execute(invite_codes.update().where(invite_codes.c.id == 3).values(expires_at=int(time.time()) - 1))
        dump = json.dumps([list(map(str, r)) for r in c.execute(select(invite_codes))])
    assert re.fullmatch(r"[ACDEFHJKMNPQRTWXY3479]{4}(-[ACDEFHJKMNPQRTWXY3479]{4}){2}", code)
    for c_ in (code, spare, stale):
        assert c_ not in dump and c_.replace("-", "") not in dump                # never stored in the clear
    typed = code.replace("-", " ").lower()                                    # dashes, spaces and case don't matter
    out = client.post("/v1/auth/invite", json={"code": typed}).json()
    assert out["consent_needed"] is True and out["name_needed"] is True
    assert client.post("/v1/auth/invite", json={"code": code}).status_code == 401   # single use
    assert client.post("/v1/auth/invite", json={"code": stale}).status_code == 401  # expired
    assert client.post("/v1/auth/invite", json={"code": "ACDE-FHJK-MNPQ"}).status_code == 401
    device = (out["device_id"], out["device_secret"])

    def call(method, path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        ts, nonce = str(int(time.time())), secrets.token_hex(16)
        return client.request(method, path, content=body, headers={
            "X-PS-Device": device[0], "X-PS-Timestamp": ts, "X-PS-Nonce": nonce, "Content-Type": "application/json",
            "X-PS-Signature": auth.sign(device[1], method, path, ts, nonce, body)})

    r = call("POST", "/v1/consent", {"agree": True, "lang": "hi"})            # no phone: the name is required
    assert r.status_code == 400 and r.json()["error"] == "error.name_required" and "नाम" in r.json()["message"]
    assert call("POST", "/v1/consent", {"agree": True, "lang": "en", "name": "Mummy"}).json()["agreed"] is True
    assert call("POST", "/v1/check", {"text": SCAM}).json()["verdict"] == "danger"
    r = call("POST", "/v1/family", {"name": "Raju", "phone": SON})              # WhatsApp off: explained, not broken
    assert r.status_code == 400 and r.json()["error"] == "family.unavailable"
    with app.state.engine.begin() as c:
        assert c.execute(select(users.c.phone, users.c.name)).all() == [(None, "Mummy")]
        assert [r["state"] for r in invites.listing(c)] == ["used", "unused", "expired"]
        assert invites.revoke(c, 2) and not invites.revoke(c, 1)               # unused can be revoked, used can't
    assert client.post("/v1/auth/invite", json={"code": spare}).status_code == 401
    assert call("DELETE", "/v1/me").json()["deleted"] is True
    with app.state.engine.begin() as c:
        assert c.execute(select(users)).first() is None


def test_invite_attempts_are_throttled(tmp_path):
    from backend import invites
    app = main.create_app(pilot_settings(tmp_path))
    client = TestClient(app)
    with app.state.engine.begin() as c:
        (code,) = invites.create(c, "k" * 40, 1, 72, None)
    for _ in range(10):
        assert client.post("/v1/auth/invite", json={"code": "AAAA-AAAA-AAAA"}).status_code == 401
    assert client.post("/v1/auth/invite", json={"code": code}).status_code == 429   # even a good code waits
    t = auth.Throttle(per_client=2, overall=3, window_s=60)
    t.fail("a", now=0); t.fail("a", now=1)
    assert t.blocked("a", now=2) and not t.blocked("b", now=2)
    t.fail("b", now=3)
    assert t.blocked("c", now=4)                                               # the overall ceiling
    assert not t.blocked("a", now=70) and not t.blocked("c", now=70)           # the window slides


def test_invite_accounts_never_merge_with_a_whatsapp_identity(env):
    code = env.http.post("/dev/invites").json()["code"]
    out = env.http.post("/v1/auth/invite", json={"code": code}).json()
    env.device = (out["device_id"], out["device_secret"])
    env.call("POST", "/v1/consent", {"agree": True, "name": "Mummy"})
    env.whatsapp(ME, "hi")                                                     # someone on WhatsApp as +91 90000 00101
    with env.db() as c:
        rows = {tuple(r) for r in c.execute(select(users.c.phone, users.c.name))}
    assert rows == {(None, "Mummy"), (ME, None)}                               # two separate people


class FakeJWKS:
    def __init__(self, public_key):
        self.public_key = public_key

    def get_signing_key_from_jwt(self, token):
        return type("Key", (), {"key": self.public_key})()


def test_google_sign_in_checks_the_token_and_keeps_only_the_account_id(tmp_path):
    jwt = pytest.importorskip("jwt")
    from cryptography.hazmat.primitives.asymmetric import rsa
    google_key, other_key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
    verifier = auth.GoogleVerifier(["web-client.apps.googleusercontent.com"], jwks_client=FakeJWKS(google_key.public_key()))
    now = int(time.time())

    def token(key=google_key, **claims):
        base = {"iss": "https://accounts.google.com", "aud": "web-client.apps.googleusercontent.com", "sub": "1234567890",
                "iat": now, "exp": now + 600, "email": "someone@example.com"}
        return jwt.encode({**base, **claims}, key, algorithm="RS256")

    assert verifier(token()) == "1234567890"
    assert verifier(token(iss="accounts.google.com")) == "1234567890"
    for bad in (token(aud="someone-else"), token(iss="https://evil.example"), token(exp=now - 3600, iat=now - 7200),
                token(key=other_key), "not.a.token"):
        assert verifier(bad) is None

    app = main.create_app(pilot_settings(tmp_path, sign_in="invite,google",
                                         google_client_ids="web-client.apps.googleusercontent.com"),
                          google_verifier=verifier)
    client = TestClient(app)
    assert client.get("/v1/auth/methods").json() == {"methods": ["google", "invite"]}
    first = client.post("/v1/auth/google", json={"id_token": token()}).json()
    second = client.post("/v1/auth/google", json={"id_token": token()}).json()   # a second phone, same account
    assert first["device_id"] != second["device_id"]
    assert client.post("/v1/auth/google", json={"id_token": token(aud="x" * 10)}).status_code == 401
    with app.state.engine.begin() as c:
        rows = c.execute(select(users)).mappings().all()
    assert len(rows) == 1 and rows[0]["google_sub"] == "1234567890" and rows[0]["phone"] is None
    assert "someone@example.com" not in json.dumps([dict(r) for r in rows], default=str)   # no email kept
