"""Phone helper: auth, replay protection, validation, rate limits, mock endpoints."""
from __future__ import annotations

import datetime
import json
import secrets
import time
import urllib.request

import pytest

SECRET = "ab" * 32


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def headers_for(helper, method, path, body=b"", secret=SECRET, ts=None, nonce=None):
    ts = str(int(ts if ts is not None else time.time()))
    nonce = nonce or secrets.token_hex(16)
    return {"X-PS-Timestamp": ts, "X-PS-Nonce": nonce,
            "X-PS-Signature": helper.sign(secret, method, path, ts, nonce, body)}


@pytest.fixture()
def app(helper):
    clock = Clock()
    a = helper.App(SECRET, helper.MockRunner(), mock=True, clock=clock, monotonic=Clock(0))
    a.clock = clock
    return a


def call(helper, app, method, path, body=None, **kw):
    raw = json.dumps(body).encode() if body is not None else b""
    hdrs = headers_for(helper, method, path, raw, ts=kw.pop("ts", app.clock.t), **kw)
    return app.handle(method, path, hdrs, raw)


def test_anonymous_ping_reveals_nothing(helper, app):
    assert app.handle("GET", "/v1/ping", {}, b"") == (200, {"ok": True})


def test_signed_ping_has_version(helper, app):
    status, payload = call(helper, app, "GET", "/v1/ping")
    assert status == 200 and payload["data"]["helper_version"] == helper.VERSION
    assert "sms/send" in payload["data"]["features"]


def test_unsigned_request_rejected(helper, app):
    status, payload = app.handle("GET", "/v1/status", {}, b"")
    assert status == 401 and payload["error"] == "unauthorized"


def test_bad_signature_rejected(helper, app):
    status, payload = call(helper, app, "GET", "/v1/status", secret="cd" * 32)
    assert status == 401 and payload["message"] == "bad signature"


def test_signature_covers_query_and_body(helper, app):
    raw = json.dumps({"seconds": 5}).encode()
    hdrs = headers_for(helper, "POST", "/v1/ring", raw, ts=app.clock.t)
    tampered = json.dumps({"seconds": 60}).encode()
    assert app.handle("POST", "/v1/ring", hdrs, tampered)[0] == 401
    hdrs = headers_for(helper, "GET", "/v1/sms?limit=1", ts=app.clock.t)
    assert app.handle("GET", "/v1/sms?limit=100", hdrs, b"")[0] == 401


def test_timestamp_skew_rejected(helper, app):
    status, payload = call(helper, app, "GET", "/v1/status", ts=app.clock.t - 61)
    assert status == 401 and "skew" in payload["message"]
    assert call(helper, app, "GET", "/v1/status", ts=app.clock.t - 59)[0] == 200


def test_nonce_replay_rejected(helper, app):
    hdrs = headers_for(helper, "GET", "/v1/status", ts=app.clock.t)
    assert app.handle("GET", "/v1/status", hdrs, b"")[0] == 200
    status, payload = app.handle("GET", "/v1/status", hdrs, b"")
    assert status == 401 and payload["message"] == "nonce reused"


@pytest.mark.parametrize("to", ["12345", "+91 abc", "9" * 16, "", "+91-9000;rm", None])
def test_invalid_phone_number(helper, app, to):
    status, payload = call(helper, app, "POST", "/v1/sms/send", {"to": to, "text": "hi"})
    assert status == 400 and payload["error"] == "bad_request"


def test_sms_text_too_long(helper, app):
    status, payload = call(helper, app, "POST", "/v1/sms/send", {"to": "+919000000101", "text": "x" * 481})
    assert status == 400 and "too long" in payload["message"]


def test_sms_send_uses_stdin_not_argv(helper, app):
    status, payload = call(helper, app, "POST", "/v1/sms/send", {"to": "+91 90000 00101", "text": "-h --oops"})
    assert status == 200 and payload["data"]["to"] == "+919000000101"
    argv, stdin = app.runner.calls[-1]
    assert argv == ["termux-sms-send", "-n", "+919000000101"] and stdin == "-h --oops"


def test_sensitive_rate_limit(helper, app):
    for _ in range(5):
        assert call(helper, app, "POST", "/v1/sms/send", {"to": "+919000000101", "text": "hi"})[0] == 200
    status, payload = call(helper, app, "POST", "/v1/sms/send", {"to": "+919000000101", "text": "hi"})
    assert status == 429 and payload["error"] == "rate_limited"


def test_general_rate_limit(helper, app):
    results = [call(helper, app, "GET", "/v1/status")[0] for _ in range(11)]
    assert results[:10] == [200] * 10 and results[10] == 429


def test_bad_enum_and_int(helper, app):
    assert call(helper, app, "GET", "/v1/sms?box=spam")[0] == 400
    assert call(helper, app, "GET", "/v1/sms?limit=0")[0] == 400
    assert call(helper, app, "GET", "/v1/location?provider=satellite")[0] == 400
    assert call(helper, app, "POST", "/v1/ring", {"seconds": 61})[0] == 400


def test_unknown_endpoint(helper, app):
    assert call(helper, app, "GET", "/v1/shell")[0] == 404


def test_mock_shapes(helper, app):
    st = call(helper, app, "GET", "/v1/status")[1]["data"]
    assert st["battery"]["percentage"] == 76 and st["wifi"]["ssid"]
    sms = call(helper, app, "GET", "/v1/sms?limit=5&box=inbox")[1]["data"]
    assert len(sms) == 5 and {"number", "received", "body", "threadid"} <= set(sms[0])
    assert sms[-1]["received"] >= sms[0]["received"]   # newest last, like Termux:API
    assert all(m["type"] == "inbox" for m in sms)
    notes = call(helper, app, "GET", "/v1/notifications")[1]["data"]
    assert {"packageName", "title", "content", "when"} <= set(notes[0])
    assert not notes[0]["when"].startswith("@")
    loc = call(helper, app, "GET", "/v1/location")[1]["data"]
    assert "latitude" in loc
    photo = call(helper, app, "POST", "/v1/photo", {"camera": "front"})[1]["data"]
    assert photo["mime"] == "image/jpeg" and photo["bytes"] > 100


def test_ring_restores_volume(helper):
    commands = __import__("commands")
    runner = helper.MockRunner()
    commands.ring(runner, {"seconds": 10}, start_thread=False)
    sets = [argv for argv, _ in runner.calls if argv[0] == "termux-volume" and len(argv) == 3]
    assert ["termux-volume", "music", "15"] in sets
    assert sets[-4:] == [["termux-volume", s, v] for s, v in
                         (("music", "4"), ("alarm", "9"), ("notification", "6"), ("ring", "6"))]
    assert runner.calls[-5][0] == ["termux-torch", "off"]


def test_ir_validation(helper, app):
    assert call(helper, app, "POST", "/v1/ir", {"freq": 38000, "pattern": [9000, 4500, 560]})[0] == 200
    assert call(helper, app, "POST", "/v1/ir", {"freq": 38000, "pattern": ["1;ls"]})[0] == 400


def test_pair_writes_private_secret(helper, tmp_path):
    path = tmp_path / "ps" / "secret"
    secret = helper.pair(path)
    assert len(secret) == 64 and helper.load_secret(path) == secret
    assert (path.stat().st_mode & 0o777) == 0o600


def test_http_round_trip(helper, mock_server):
    url, secret, _ = mock_server
    path = "/v1/status"
    req = urllib.request.Request(url + path, headers=headers_for(helper, "GET", path, secret=secret))
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert json.loads(resp.read())["data"]["battery"]["percentage"] == 76


def test_sms_list_argv_supports_old_and_new_termux(helper, app):
    assert call(helper, app, "GET", "/v1/sms?limit=3&box=all&from=%2B919000000104")[0] == 200
    argv = [a for a, _ in app.runner.calls if a[0] == "termux-sms-list"][-1]
    assert argv == ["termux-sms-list", "-d", "-n", "-l", "3", "-o", "0", "-t", "all", "-f", "+919000000104"]


def test_mock_relative_dates_in_bodies(helper, app, tmp_path):
    (tmp_path / "x.json").write_text('["{{date+7d}}", "{{date-3d|%d %b %Y}}"]', encoding="utf-8")
    runner = helper.MockRunner(tmp_path)
    week, back = json.loads(runner._fixture("x"))
    assert week == (runner.started + datetime.timedelta(days=7)).strftime("%d-%m-%y")
    assert back == (runner.started - datetime.timedelta(days=3)).strftime("%d %b %Y")
    sms = call(helper, app, "GET", "/v1/sms?limit=100&box=all")[1]["data"]
    assert "{{" not in json.dumps(sms) and "@" not in "".join(m["received"] for m in sms)


def test_unsigned_flood_does_not_starve_the_paired_plugin(helper, app):
    """A stranger on the Wi-Fi hammering the helper must not block find-my-phone or scam alerts."""
    anon = [app.handle("GET", "/v1/ping", {}, b"")[0] for _ in range(15)]
    forged = [app.handle("GET", "/v1/status", {"X-PS-Timestamp": "1", "X-PS-Nonce": "n",
                                               "X-PS-Signature": "bad"}, b"")[0] for _ in range(5)]
    assert anon[:10] == [200] * 10 and anon[10:] == [429] * 5 and forged == [429] * 5
    assert call(helper, app, "GET", "/v1/status")[0] == 200


def test_signed_replies_carry_the_phone_utc_offset(helper, app):
    status, payload = call(helper, app, "GET", "/v1/status")
    assert status == 200 and payload["tz_offset_s"] == time.localtime().tm_gmtoff
    assert "tz_offset_s" not in app.handle("GET", "/v1/ping", {}, b"")[1]   # strangers learn nothing


def test_bad_content_length_is_rejected(helper, mock_server):
    import http.client
    url, _, _ = mock_server
    host, port = url.split("//")[1].split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=5)
    conn.putrequest("POST", "/v1/sms/send")
    conn.putheader("Content-Length", "abc")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 400 and json.loads(resp.read())["error"] == "bad_request"


def test_pairing_code(helper):
    code = helper.pairing_code("100.64.1.2", 8765, "s" * 64, "ab" * 32)
    assert code == f"ps1|https://100.64.1.2:8765|{'s' * 64}|{'ab' * 32}"
    assert helper.pairing_code("10.0.0.5", 8765, "x", None) == "ps1|http://10.0.0.5:8765|x|-"
    assert helper.pairing_code("0.0.0.0", 1, "x", None).startswith("ps1|http://")   # resolves a real address


@pytest.mark.skipif(not __import__("shutil").which("openssl"), reason="needs the openssl command")
def test_https_with_a_pinned_certificate(helper, tmp_path):
    """End to end: the helper's certificate, the pairing code's fingerprint and the plugin's pinning."""
    import ssl
    import threading
    from http.server import ThreadingHTTPServer

    from phone_senses.client import PhoneClient, PhoneError, parse_pairing

    secret_file = tmp_path / "secret"
    secret = helper.pair(secret_file)
    fp = helper.make_cert(secret_file)
    cert, key = helper.cert_paths(secret_file)
    assert fp == helper.fingerprint(cert) and oct(key.stat().st_mode)[-3:] == "600"
    app = helper.App(secret, helper.MockRunner(), mock=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), helper.make_handler(app))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        code = helper.pairing_code("127.0.0.1", server.server_address[1], secret, fp)
        got_secret, url, got_fp = parse_pairing(code)
        assert PhoneClient(url, got_secret, fingerprint=got_fp).get("/v1/status")["battery"]["percentage"] == 76
        with pytest.raises(PhoneError) as exc:   # a different certificate (a man in the middle) is refused
            PhoneClient(url, got_secret, fingerprint="0" * 64).get("/v1/status")
        assert exc.value.code == "unauthorized"
    finally:
        server.shutdown()
        server.server_close()
