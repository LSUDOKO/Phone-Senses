"""``/phone`` slash command: status, ring, money, bills, deliveries, scam guard, shield score, recovery,
brief and pairing help."""
from __future__ import annotations

import itertools
import json
from typing import Any

from . import tools

USAGE = ("Usage: /phone [status] | ring [seconds] | money [today|yesterday|week|month] | received [today|week] "
         "| bills [days] | deliveries | guard | shield | recover [days] | rules | receipts | brief | pair")

PAIR_HELP = """Pair Phone Senses with your Android phone:
1. Install Termux and Termux:API from F-Droid (Termux:Boot too, to start the helper after a reboot).
2. In Termux: pkg install -y git && git clone https://github.com/LSUDOKO/Phone-Senses && cd Phone-Senses
3. bash phone_helper/setup.sh
   It installs Python, Termux:API and openssl, prints ONE pairing line (ps1|https://...) and starts the
   helper over HTTPS. On Tailscale, run: bash phone_helper/setup.sh <phone's Tailscale IP>
4. In Hermes, open the Phone Senses settings and paste that whole line into helper_token. That is all:
   it carries the phone's address, the secret and the certificate to pin.
By hand instead: python phone_helper/helper.py --pair (prints the line), then
   termux-wake-lock && python phone_helper/helper.py --host 0.0.0.0
Then try: /phone   and   /phone shield"""


def _call(name: str, args: dict | None = None) -> dict:
    return json.loads(tools.HANDLERS[name](args or {}))


def _err(res: dict) -> str:
    msg = f"Phone Senses: {res.get('message') or res.get('error')}"
    return f"{msg}\nHint: {res['hint']}" if res.get("hint") else msg


def _money(res: dict, direction: str) -> str:
    if not res.get("ok"):
        return _err(res)
    total = res["total_debit_rs"] if direction == "debit" else res["total_credit_rs"]
    verb = "Spent" if direction == "debit" else "Received"
    lines = [f"{verb} Rs {total:,.2f} ({res['period']}, {res['transactions']} transactions)"]
    key = "category" if direction == "debit" else "counterparty"
    for g in res.get("groups", [])[:8]:
        lines.append(f"  {g[key]:<18} Rs {g['amount_rs']:>10,.2f}  ({g['count']})")
    for b in res.get("budgets", []) or []:
        lines.append(f"  budget {b['category']}: {b['pct_used']}% of Rs {b['monthly_limit_rs']:,.0f} used")
    return "\n".join(lines)


def _bills(res: dict) -> str:
    if not res.get("ok"):
        return _err(res)
    if not res["bills"]:
        return res.get("note") or "No bills due."
    lines = [f"Bills due: Rs {res['total_due_rs']:,.2f} in {res['count']} bill(s)"]
    for b in res["bills"]:
        left = b["days_left"]
        when = ("date unknown" if left is None else f"overdue by {-left} day(s)" if left < 0
                else "due today" if left == 0 else f"due {b['due_date']} (in {left} day(s))")
        lines.append(f"  {b['biller']:<24} Rs {b['amount_rs']:>10,.2f}  {when}")
    return "\n".join(lines)


def _deliveries(res: dict) -> str:
    if not res.get("ok"):
        return _err(res)
    if not res["deliveries"]:
        return res.get("note") or "No deliveries."
    lines = [f"Deliveries ({res['active']} on the way):"]
    for d in res["deliveries"]:
        extra = ", ".join(x for x in (d.get("item"), d.get("eta") and f"ETA {d['eta']}") if x)
        lines.append(f"  {d['merchant']}: {d['status'].replace('_', ' ')}" + (f" ({extra})" if extra else ""))
    return "\n".join(lines)


def handle(raw_args: str = "", **kwargs: Any) -> str:
    """Entry point for ``/phone <args>``. Always returns text; never raises."""
    try:
        parts = (raw_args or "").strip().split()
        cmd = parts[0].lower() if parts else "status"
        rest = parts[1:]
        if cmd in ("status", ""):
            res = _call("phone_status")
            if not res.get("ok"):
                return _err(res)
            charge = "charging" if res.get("charging") else "not charging"
            mock = " [mock phone]" if res.get("mock") else ""
            return (f"Phone{mock}: battery {res.get('battery_percent')}% ({charge}), "
                    f"{res.get('temperature_c')}°C, Wi-Fi {res.get('wifi') or 'off'}, "
                    f"helper {res.get('helper_version')}")
        if cmd == "ring":
            seconds = int(rest[0]) if rest and rest[0].isdigit() else 20
            res = _call("phone_ring", {"seconds": seconds})
            return f"Ringing your phone for {res['seconds']} s." if res.get("ok") else _err(res)
        if cmd in ("money", "spent", "received"):
            period = rest[0].lower() if rest else ("today" if cmd == "received" else "week")
            direction = "credit" if cmd == "received" else "debit"
            group = "counterparty" if direction == "credit" else "category"
            return _money(_call("phone_money_summary", {"period": period, "direction": direction,
                                                        "group_by": group}), direction)
        if cmd == "bills":
            days = int(rest[0]) if rest and rest[0].isdigit() else 30
            return _bills(_call("phone_bills", {"days_ahead": days}))
        if cmd == "deliveries":
            return _deliveries(_call("phone_deliveries"))
        if cmd == "guard":
            res = _call("phone_scam_guard", {"alert_phone": True})
            if not res.get("ok"):
                return _err(res)
            if not res["alert"]:
                return f"Scam guard: {res['level']}. No scam pattern in the last {res['window_minutes']} minutes."
            steps = " → ".join(what for what, _ in itertools.groupby(e["what"] for e in res["timeline"]))
            return (f"⚠ Scam guard: {res['level'].upper()}\n{steps}\n- " + "\n- ".join(res["advice"])
                    + ("\n(The phone was warned out loud.)" if res.get("phone_alerted") else ""))
        if cmd == "shield":
            res = _call("phone_shield_score")
            if not res.get("ok"):
                return _err(res)
            lines = [f"Shield score: {res['score']}/100 ({res['passed']} of {res['total']} protections on)"]
            lines += [f"  {'✓' if c['ok'] else '✗'} {c['check']}" for c in res["checks"]]
            return "\n".join(lines + [f"Next: {res['next_step']}"])
        if cmd == "rules":
            res = _call("phone_rules")
            lines = [f"Your rules ({'Countersign on the phone' if res.get('countersign') else 'approved in Hermes'}, "
                     f"code vault {'on' if res.get('code_vault') else 'off'}):"]
            lines += [f"  {r['action'].upper():<5} {r['rule']}" for r in res.get("rules", [])] or ["  (none yet)"]
            lines += [f"  ? not understood: {t}" for t in res.get("not_understood", [])]
            return "\n".join(lines + ["Edit them in Settings > Plugins > Phone Senses > rules."])
        if cmd == "receipts":
            res = _call("phone_receipts", {"days": 7, "limit": 15})
            if not res.get("ok"):
                return _err(res)
            head = "Receipts (last 7 days), chain " + ("intact" if res["chain_intact"] else
                                                     f"BROKEN at #{res.get('first_broken_id')}")
            lines = [f"  {r['time']}  {r['decision']:<17} {r['what']}" + (" (bank SMS confirms)" if r.get("bank_confirmed")
                                                                        else "") for r in res["receipts"]]
            return "\n".join([head] + (lines or ["  (nothing yet)"]))
        if cmd == "recover":
            days = int(rest[0]) if rest and rest[0].isdigit() else 3
            res = _call("phone_recovery_pack", {"days": days})
            if not res.get("ok"):
                return _err(res)
            lines = [f"Recovery ({res['country']}): Rs {res['total_debited_rs']:,.2f} debited in the last {days} day(s)"]
            lines += [f"{i}. {step}" for i, step in enumerate(res["steps"], 1)]
            return "\n".join(lines + ["", "Complaint text:", res["complaint_text"]])
        if cmd == "brief":
            res = _call("phone_brief")
            if not res.get("ok"):
                return _err(res)
            res.pop("ok", None)
            return "Phone brief:\n" + json.dumps(res, ensure_ascii=False, indent=1)
        if cmd == "pair":
            return PAIR_HELP
        return USAGE
    except Exception as exc:   # a slash command must never crash the session
        return f"Phone Senses: /phone failed ({type(exc).__name__}). {USAGE}"
