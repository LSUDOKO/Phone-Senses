"""Code vault: one-time codes never reach an agent, whichever tool read them.

``transform_tool_result`` lets a plugin rewrite any tool's result before the model sees it. Agents have
been shown to get past an approval step by reading the owner's emailed OTP, so this masks codes in the
results of tools that read mail, messages or the web (Gmail, IMAP, browsers, web_extract, Slack...).
Files, code and terminal output are left alone on purpose: a masked digit in source code would corrupt
files the agent writes back. Phone Senses' own tools mask their results already; ``phone_otp_reveal``
(approved, with a stated purpose) is the only way a code comes out.
"""
from __future__ import annotations

import logging
from typing import Any

from . import client, gate, storage
from .kinward_core.parsers import otp

log = logging.getLogger("phone_senses")

READS_CODES = {"email", "emails", "mail", "gmail", "inbox", "imap", "outlook", "message", "messages", "sms", "web",
               "browser", "browse", "fetch", "extract", "scrape", "crawl", "search", "notification", "notifications",
               "telegram", "whatsapp", "slack", "discord", "page", "url", "http", "thread", "threads", "chat"}


def covers(tool_name: str) -> bool:
    return not (tool_name or "").startswith("phone_") and bool(gate.tokens(tool_name) & READS_CODES)


def on_transform_tool_result(tool_name: str = "", result: Any = None, task_id: str = "", **kwargs: Any) -> str | None:
    try:
        if not isinstance(result, str) or not covers(tool_name):
            return None
        enabled = client.setting("vault_other_tools", True)
        if (enabled.strip().lower() in ("0", "false", "no", "off")) if isinstance(enabled, str) else not enabled:
            return None
        hidden = len(otp.find_otps(result))
        if not hidden:
            return None
        try:
            storage.add_receipt({"tool": tool_name, "decision": "code_hidden", "session": str(task_id or "")[:40],
                                 "what": f"{hidden} one-time code(s) hidden from {tool_name}"})
        except Exception:
            pass
        return otp.mask_text(result)
    except Exception as exc:   # a transform must never break the tool result
        log.warning("phone-senses: vault error on %s: %s", tool_name, type(exc).__name__)
        return None
