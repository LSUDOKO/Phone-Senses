"""The MCP server, driven over stdio the way Claude Code drives it, against the mock helper."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "mcp_server" / "server.py"
TOOL_COUNT = sum(1 for line in (SERVER.parents[1] / "plugin" / "plugin.yaml").read_text().splitlines()
                 if line.startswith("  - phone_"))       # every tool the plugin declares


class Client:
    def __init__(self, url: str, secret: str, data: Path, elicit: bool):
        env = {**os.environ, "PHONE_SENSES_URL": url, "PHONE_SENSES_TOKEN": secret, "PHONE_SENSES_DATA": str(data)}
        self.p = subprocess.Popen([sys.executable, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, env=env)
        self.n = 0
        caps = {"elicitation": {}} if elicit else {}
        self.init = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": caps,
                                                "clientInfo": {"name": "test", "version": "0"}})
        self.write({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def write(self, msg: dict) -> None:
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()

    def readmsg(self) -> dict:
        return json.loads(self.p.stdout.readline())

    def request(self, method: str, params: dict | None = None, answer=None) -> dict:
        self.n += 1
        self.write({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        msg = self.readmsg()
        if msg.get("method") == "elicitation/create":   # the server asks the user first
            self.elicited = msg["params"]["message"]
            self.write({"jsonrpc": "2.0", "id": msg["id"], "result": answer})
            msg = self.readmsg()
        assert msg["id"] == self.n
        return msg

    def call(self, name: str, args: dict, answer=None) -> dict:
        return self.request("tools/call", {"name": name, "arguments": args}, answer)["result"]

    def close(self) -> None:
        self.p.stdin.close()
        self.p.wait(timeout=5)


def _client(mock_server, tmp_path, elicit=False) -> Client:
    url, secret, _ = mock_server
    return Client(url, secret, tmp_path, elicit)


def test_lists_every_tool_with_annotations(mock_server, tmp_path):
    c = _client(mock_server, tmp_path)
    try:
        assert c.init["result"]["serverInfo"]["name"] == "phone-senses"
        tools = {t["name"]: t for t in c.request("tools/list")["result"]["tools"]}
        assert len(tools) == TOOL_COUNT
        assert tools["phone_sms_send"]["annotations"]["destructiveHint"] is True
        assert tools["phone_status"]["annotations"]["readOnlyHint"] is True
        assert tools["phone_sms_list"]["inputSchema"]["type"] == "object"
    finally:
        c.close()


def test_reads_the_phone(mock_server, tmp_path):
    c = _client(mock_server, tmp_path)
    try:
        status = json.loads(c.call("phone_status", {})["content"][0]["text"])
        assert status["ok"] is True and "battery_percent" in status
        money = c.call("phone_money_summary", {"period": "week"})
        assert money["isError"] is False
    finally:
        c.close()


def test_send_waits_for_approval_and_denial_sends_nothing(mock_server, tmp_path):
    _, _, app = mock_server
    c = _client(mock_server, tmp_path, elicit=True)
    try:
        args = {"to": "+919000000001", "text": "on my way"}
        denied = c.call("phone_sms_send", args, answer={"action": "decline"})
        assert denied["isError"] is True and "+919000000001" in c.elicited
        assert not any("termux-sms-send" in argv[0] for argv, _ in app.runner.calls)
        allowed = c.call("phone_sms_send", args, answer={"action": "accept", "content": {"allow": True}})
        assert json.loads(allowed["content"][0]["text"])["ok"] is True
        assert any("termux-sms-send" in argv[0] for argv, _ in app.runner.calls)
    finally:
        c.close()


def test_unknown_method_is_an_error(mock_server, tmp_path):
    c = _client(mock_server, tmp_path)
    try:
        assert c.request("resources/list")["error"]["code"] == -32601
    finally:
        c.close()


# --- remote mode (--http) ------------------------------------------------------

import socket
import time
import urllib.error
import urllib.request


class Remote:
    def __init__(self, mock_server, tmp_path, *flags: str):
        url, secret, _ = mock_server
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        keyfile = tmp_path / "mcp-key"
        env = {**os.environ, "PHONE_SENSES_URL": url, "PHONE_SENSES_TOKEN": secret, "PHONE_SENSES_DATA": str(tmp_path)}
        self.p = subprocess.Popen([sys.executable, str(SERVER), "--http", "--port", str(self.port),
                                   "--key-file", str(keyfile), *flags],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        for _ in range(100):
            if keyfile.exists() and keyfile.read_text().strip():
                try:
                    socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                    break
                except OSError:
                    pass
            time.sleep(0.05)
        self.key = keyfile.read_text().strip()

    def post(self, path: str, msg: dict, headers: dict | None = None) -> tuple[int, dict | None]:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(msg).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read()
                return r.status, json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            return e.code, None

    def rpc(self, method: str, params: dict | None = None) -> dict:
        return self.post(f"/mcp/{self.key}", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})[1]

    def close(self) -> None:
        self.p.terminate()
        self.p.wait(timeout=5)


def test_remote_needs_the_key(mock_server, tmp_path):
    r = Remote(mock_server, tmp_path)
    try:
        msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        assert r.post("/mcp/wrong", msg)[0] == 401
        assert r.post("/mcp", msg)[0] == 401
        assert r.post("/mcp", msg, {"Authorization": f"Bearer {r.key}"})[0] == 200
        assert r.post(f"/mcp/{r.key}", {"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    finally:
        r.close()


def test_remote_reads_but_hides_actions_by_default(mock_server, tmp_path):
    _, _, app = mock_server
    r = Remote(mock_server, tmp_path)
    try:
        assert r.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {"elicitation": {}}})["result"]
        names = {t["name"] for t in r.rpc("tools/list")["result"]["tools"]}
        assert "phone_status" in names and not names & {"phone_sms_send", "phone_call", "phone_photo", "phone_otp_reveal"}
        status = r.rpc("tools/call", {"name": "phone_status", "arguments": {}})["result"]
        assert json.loads(status["content"][0]["text"])["ok"] is True
        sent = r.rpc("tools/call", {"name": "phone_sms_send", "arguments": {"to": "+919000000001", "text": "hi"}})
        assert sent["result"]["isError"] is True
        assert not any("termux-sms-send" in argv[0] for argv, _ in app.runner.calls)
    finally:
        r.close()


def test_remote_allow_actions_lists_them(mock_server, tmp_path):
    r = Remote(mock_server, tmp_path, "--allow-actions")
    try:
        names = {t["name"] for t in r.rpc("tools/list")["result"]["tools"]}
        assert "phone_sms_send" in names and len(names) == TOOL_COUNT
    finally:
        r.close()


def test_tools_that_ask_only_for_some_arguments_still_ask(mock_server, tmp_path):
    """phone_verify sends an identity-check SMS, and a guardian alert texts the guardian: they must ask first over
    MCP too, not only the always-asking tools."""
    url, secret, app = mock_server
    c = _client(mock_server, tmp_path, elicit=True)
    try:
        tools = {t["name"]: t for t in c.request("tools/list")["result"]["tools"]}
        for name in ("phone_verify", "phone_clipboard", "phone_incident_mark", "phone_scam_guard"):
            assert tools[name]["annotations"]["destructiveHint"] is True, name
            # clients skip their prompt for read-only tools and ignore destructiveHint on them
            assert tools[name]["annotations"]["readOnlyHint"] is False, name
        before = len(app.runner.calls)
        out = c.call("phone_verify", {"who": "Mom"}, answer={"action": "decline"})
        assert out["isError"] is True and "Mom" in c.elicited
        assert not any("termux-sms-send" in argv[0] for argv, _ in app.runner.calls[before:])
        c.elicited = None
        c.call("phone_verify", {"action": "check"})                          # reading the answer doesn't ask
        assert c.elicited is None
    finally:
        c.close()


def test_remote_without_actions_refuses_conditional_actions(mock_server, tmp_path):
    url, secret, app = mock_server
    r = Remote(mock_server, tmp_path)
    try:
        assert r.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})["result"]
        out = r.rpc("tools/call", {"name": "phone_verify", "arguments": {"who": "Mom"}})["result"]
        assert out["isError"] is True and json.loads(out["content"][0]["text"])["error"] == "disabled"
        clip = r.rpc("tools/call", {"name": "phone_clipboard", "arguments": {"action": "get"}})["result"]
        assert clip["isError"] is True
        assert not any("termux-sms-send" in argv[0] for argv, _ in app.runner.calls)
    finally:
        r.close()
