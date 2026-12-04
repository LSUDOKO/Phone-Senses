"""Phase 0 regression tests: one per reviewed bug, written against APIs that already existed at bcfb297,
so the same file can be run on that commit to show each bug reproducing. See SECURITY_FIXES.md."""
from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _signed(helper, method, path, secret, body=b""):
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    return {"X-PS-Timestamp": ts, "X-PS-Nonce": nonce, "X-PS-Signature": helper.sign(secret, method, path, ts, nonce, body)}


# --- 1. OTP oracle -----------------------------------------------------------------------------

def test_sms_search_cannot_confirm_a_hidden_otp(plugin):
    """The mock inbox holds '482913 is your OTP for login to DemoBank NetBanking...'."""
    ps, _ = plugin
    run = lambda **a: json.loads(ps.tools.HANDLERS["phone_sms_list"](a))   # noqa: E731
    assert run(query="482913 is your otp")["count"] == 0
    assert run(query="482913")["count"] == 0
    assert run(query="4829")["count"] == 0
    assert run(query="is your OTP for login")["count"] == 1          # ordinary words still find it


def test_watch_rule_cannot_confirm_a_hidden_otp(plugin):
    ps, _ = plugin
    ps.storage.set_cursor("watch_sms", "0")
    ps.tools.HANDLERS["phone_watch_add"]({"kind": "sms", "contains": "4829"})
    assert json.loads(ps.tools.HANDLERS["phone_watch_check"]({}))["match_count"] == 0


# --- 2. Time zone ------------------------------------------------------------------------------

PLUGIN_RUNNER = r"""
import importlib.util, json, sqlite3, sys, tempfile, os
root = sys.argv[1]
spec = importlib.util.spec_from_file_location("phone_senses", os.path.join(root, "plugin", "__init__.py"),
                                              submodule_search_locations=[os.path.join(root, "plugin")])
ps = importlib.util.module_from_spec(spec); sys.modules["phone_senses"] = ps; spec.loader.exec_module(ps)
db = os.path.join(tempfile.mkdtemp(), "t.db")
ps.storage.set_connector(lambda: sqlite3.connect(db))
ps.client.set_client(ps.client.PhoneClient(sys.argv[2], sys.argv[3]))
print(json.loads(ps.tools.HANDLERS["phone_scam_guard"]({}))["level"])
"""


@pytest.fixture()
def ist_phone(tmp_path):
    """The mock helper in a separate process on India time, playing a scam call in progress."""
    secret = secrets.token_hex(32)
    (tmp_path / "secret").write_text(secret)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(ROOT / "phone_helper" / "helper.py"), "--mock", "--mock-scenario",
                             "scam", "--port", str(port), "--secret-file", str(tmp_path / "secret")],
                            env={**os.environ, "TZ": "Asia/Kolkata"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/v1/ping", timeout=1).read()
            break
        except OSError:
            time.sleep(0.05)
    try:
        yield url, secret
    finally:
        proc.terminate()
        proc.wait(5)


@pytest.mark.parametrize("hermes_tz", ["UTC", "America/New_York"])
def test_scam_in_progress_is_seen_whatever_the_hermes_time_zone(ist_phone, hermes_tz):
    url, secret = ist_phone
    out = subprocess.run([sys.executable, "-c", PLUGIN_RUNNER, str(ROOT), url, secret],
                         env={**os.environ, "TZ": hermes_tz}, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().splitlines()[-1] == "critical", out.stderr[-500:]


# --- 3. Rate limit before auth -----------------------------------------------------------------

def test_unsigned_flood_cannot_lock_out_the_paired_client(helper):
    secret = "ab" * 32
    app = helper.App(secret, helper.MockRunner(), mock=True)
    for _ in range(50):
        app.handle("GET", "/v1/ping", {}, b"")
        app.handle("GET", "/v1/status", {"X-PS-Timestamp": "1", "X-PS-Nonce": "n", "X-PS-Signature": "x"}, b"")
    status, _ = app.handle("GET", "/v1/status", _signed(helper, "GET", "/v1/status", secret), b"")
    assert status == 200


# --- 4. Money parser drops real debits that mention "OTP" --------------------------------------

DEBITS = [   # synthetic, in the formats Indian banks and UPI apps use
    ("AX-HDFCBK", "Sent Rs.500.00 From HDFC Bank A/C *1234 To RAMESH On 30/11/26 Ref 512345678901 Not You? "
                  "Call 18002586161/SMS BLOCK UPI to 7308080808", 50000),
    ("VM-SBIUPI", "Dear UPI user A/C X1234 debited by 500.0 on date 30Nov26 trf to RAMESH Refno 512345678901. "
                  "If not u? call 1800111109. -SBI", 50000),
    ("JD-ICICIT", "INR 1,250.00 spent using ICICI Bank Card XX1234 on 30-Nov-26 on AMAZON. Avl Limit: INR 50,000. "
                  "If not you, call 1800 2662/SMS BLOCK 1234 to 9215676766", 125000),
    ("AX-AXISBK", "INR 500.00 debited A/c no. XX1234 30-11-26 UPI/P2A/512345678901/RAMESH. Never share OTP/PIN "
                  "with anyone. Not you? SMS BLOCKUPI to 919951860002", 50000),
    ("VK-KOTAKB", "Sent Rs.2000.00 from Kotak Bank AC X1234 to shop@okaxis on 30-11-26. UPI Ref 512345678901. "
                  "Bank never asks for OTP. Not you, https://kotak.com/fraud", 200000),
    ("JM-PAYTMB", "Rs.349.00 paid to SWIGGY from Paytm UPI. UPI Ref 512345678901. Do not share your OTP or UPI PIN "
                  "with anyone.", 34900),
]
NOT_DEBITS = [
    ("AX-HDFCBK", "123456 is the OTP for txn of Rs 500.00 at AMAZON on HDFC Bank card XX1234. Valid 5 mins. Do not share."),
    ("VM-SBIOTP", "OTP for your UPI transaction of Rs 2,000.00 is 482913. Never share it with anyone. -SBI"),
    ("AD-ICICIB", "Your one time password for payment of INR 999 is 715204. Do not share it."),
]


@pytest.mark.parametrize("sender, body, paise", DEBITS)
def test_debit_alerts_that_mention_otp_are_kept(sender, body, paise):
    from phone_senses.kinward_core.parsers import money
    tx = money.parse(sender, 1_796_000_000, body)
    assert tx is not None and tx.amount_paise == paise and tx.direction == "debit"


@pytest.mark.parametrize("sender, body", NOT_DEBITS)
def test_otp_messages_are_still_not_transactions(sender, body):
    from phone_senses.kinward_core.parsers import money
    assert money.parse(sender, 1_796_000_000, body) is None


# --- 5. OTP detection: misses and false hits ---------------------------------------------------

@pytest.mark.parametrize("text", [
    "Your OTP is 4 8 2 9 1 3",
    "Your code: 482 913",
    "Use 482913 to log in to your account",
    "आपका ओटीपी 482913 है",
    "আপনার ওটিপি 482913",
    "உங்கள் ஓடிபி 482913",
])
def test_otps_that_must_be_hidden(text):
    from phone_senses.kinward_core.parsers import otp
    assert "[OTP hidden]" in otp.mask_text(text), text


@pytest.mark.parametrize("text", [
    "OTP for txn of Rs 500 on card ending 4321 is 482913. Do not share.",
    "Your verification code is 715204 for A/c no. 1234 at HDFC.",
    "Deliver to: 12 MG Road, Bengaluru, PIN code 560001. Verify address.",
    "Your pincode 560001 is serviceable. Verify on app.",
    "Your login code expires on 30 Nov 2026.",
    "Rs.1250 debited on 08/11/26, code 482913",
])
def test_numbers_that_are_not_otps_stay_visible(text):
    from phone_senses.kinward_core.parsers import otp
    masked = otp.mask_text(text)
    for keep in ("4321", "1234", "560001", "2026", "1250", "08/11/26"):
        if keep in text:
            assert keep in masked, (text, masked)


@pytest.mark.xfail(strict=True, reason="known limit: a keyword more than 60 characters away is not linked to the code")
def test_known_limit_far_keyword():
    from phone_senses.kinward_core.parsers import otp
    assert "[OTP hidden]" in otp.mask_text("482913 " + "x" * 70 + " is your verification code")


# --- 6. Other findings -------------------------------------------------------------------------

def test_nonce_cache_covers_every_request_the_clock_window_allows(helper):
    """A request stays valid for up to 2 x MAX_SKEW_S; the cache must outlast every signed request in that time."""
    auth = helper.Auth("s" * 64)
    path = "/v1/status"
    first = _signed(helper, "GET", path, "s" * 64)
    assert auth.check("GET", path, first, b"") is None
    burst = int(helper.GENERAL_RATE[0] / helper.GENERAL_RATE[1] * 2 * helper.MAX_SKEW_S) + 50
    for _ in range(burst):
        auth.check("GET", path, _signed(helper, "GET", path, "s" * 64), b"")
    assert auth.check("GET", path, first, b"") == "nonce reused"


def test_slow_clients_cannot_hold_a_helper_thread_forever(helper):
    app = helper.App("s" * 64, helper.MockRunner(), mock=True)
    timeout = helper.make_handler(app).timeout
    assert timeout is not None and timeout <= 30


def test_pin_code_without_address_context_is_masked():
    """'PIN code' alone is ambiguous: mask it. Address words or 'pincode' keep postal codes visible."""
    from phone_senses.kinward_core.parsers import otp
    assert "482913" not in otp.mask_text("Your PIN code: 482913")
    assert "560001" in otp.mask_text("Deliver to: 12 MG Road, Bengaluru, PIN code 560001. Verify address.")
    assert "560001" in otp.mask_text("Your pincode 560001 is serviceable. Verify on app.")


def test_receipt_chain_survives_parallel_writers(tmp_path):
    """Two writers at once must not fork the hash chain."""
    import sqlite3
    import threading
    from phone_senses import storage
    db = tmp_path / "r.db"
    storage.set_connector(lambda: sqlite3.connect(db, timeout=10))
    try:
        threads = [threading.Thread(target=lambda: [storage.add_receipt({"n": i}) for i in range(20)]) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        rows = sqlite3.connect(db).execute("SELECT prev_hash, hash FROM receipts ORDER BY id").fetchall()
        assert len(rows) == 80
        assert all(rows[i][0] == rows[i - 1][1] for i in range(1, len(rows)))
    finally:
        storage.set_connector(None)


# --- OTP split across a notification's title and text ------------------------------------------

def _split_otp_notification(app, title="Your DemoBank login OTP", content="482913"):
    real = app.runner.run

    def run(argv, timeout=15, stdin=None):
        if argv[0] == "termux-notification-list":
            when = time.strftime("%Y-%m-%d %H:%M:%S")
            return json.dumps([{"id": 1, "packageName": "com.example.bank", "title": title, "content": content,
                                "when": when}])
        return real(argv, timeout, stdin)
    app.runner.run = run


def test_an_otp_split_between_title_and_text_is_masked(plugin):
    """phone_otp_reveal reads title + text as one message and finds the code there, so the un-gated
    readers must mask it the same way, or the code reaches the agent with no approval."""
    ps, app = plugin
    _split_otp_notification(app)
    raw = ps.tools.HANDLERS["phone_notifications"]({})
    assert "482913" not in raw and "[OTP hidden]" in raw
    ps.tools.HANDLERS["phone_watch_add"]({"kind": "notification", "app": "bank"})
    assert "482913" not in ps.tools.HANDLERS["phone_watch_check"]({})
    assert "482913" not in ps.tools.HANDLERS["phone_brief"]({})
    ps.settings["allow_otp_reveal"] = True
    assert json.loads(ps.tools.HANDLERS["phone_otp_reveal"]({"purpose": "login"}))["code"] == "482913"


def test_notification_fields_keep_their_own_words(plugin):
    ps, app = plugin
    _split_otp_notification(app, title="Mummy", content="Reached home. Order 123456 delivered on 12/11")
    n = json.loads(ps.tools.HANDLERS["phone_notifications"]({}))["notifications"][0]
    assert (n["title"], n["text"]) == ("Mummy", "Reached home. Order 123456 delivered on 12/11")
