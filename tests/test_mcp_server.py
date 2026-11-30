"""The MCP server, driven over stdio the way Claude Code drives it, against the mock helper."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "mcp_server" / "server.py"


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
        assert len(tools) == 26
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
