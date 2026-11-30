"""Recovery: when money has left, build the evidence pack and the steps, with their deadlines.

Pure functions over stored transactions (amounts, refs and payees, never SMS text) and the
tripwire's incident memory. The rules below are the official ones as of 2026; the pack tells the
user to act at once, because recovery depends on reporting fast.
"""
from __future__ import annotations

from typing import Callable

RECOVERY_SCAM = ("Nobody can recover your money for a fee. Anyone who calls offering that is running a "
                 "second scam.")

STEPS = {
    "IN": [
        "Call 1930 (National Cyber Crime Helpline) now: money is far more often frozen when it is reported "
        "within hours.",
        "Call your bank on the number printed on your card or in its official app, and block UPI, cards and "
        "net banking.",
        "Report at https://cybercrime.gov.in with the details below, and keep the complaint number.",
        "Report to your bank and to 1930 or cybercrime.gov.in by {deadline}. Under RBI's rules, fraud caused by a "
        "third party (not by you) carries zero liability when reported within five calendar days, and banks must "
        "resolve the complaint within 45 days. If you shared an OTP or PIN, report anyway: losses after you "
        "report are the bank's.",
        "Report the scam number and messages on Sanchar Saathi (Chakshu): https://sancharsaathi.gov.in",
        RECOVERY_SCAM,
    ],
    "UK": [
        "Call your bank now on the number on your card, or call 159 to reach your bank's fraud team.",
        "Report to Action Fraud: https://www.actionfraud.police.uk (in Scotland, call Police Scotland on 101).",
        "If you were tricked into sending a bank transfer, ask your bank for reimbursement: the rules cover up to "
        "£85,000, and you can claim up to 13 months after the last payment.",
        "Forward scam texts to 7726 (free).",
        RECOVERY_SCAM,
    ],
    "US": [
        "Call your bank or card issuer now: freeze the account and dispute the transactions.",
        "Debit card or bank transfer: report within 2 business days to limit your loss to $50 under federal "
        "rules, and no later than 60 days after your statement. Credit card: dispute in writing within 60 days "
        "of the statement.",
        "Report at https://reportfraud.ftc.gov and, for online fraud, https://www.ic3.gov",
        "If your identity was used, go to https://www.identitytheft.gov",
        "Forward scam texts to 7726 (SPAM).",
        RECOVERY_SCAM,
    ],
}
GENERIC = [
    "Call your bank now on the number on your card or in its official app, and block your cards and transfers.",
    "Report the fraud to the police or your country's fraud reporting service, and keep the reference number.",
    RECOVERY_SCAM,
]
REPORT = {
    "IN": "Report the number at https://sancharsaathi.gov.in (Chakshu) and the scam at https://cybercrime.gov.in.",
    "UK": "Forward scam texts to 7726 and report at https://www.actionfraud.police.uk.",
    "US": "Forward scam texts to 7726 and report at https://reportfraud.ftc.gov.",
}


def report_steps(country: str) -> str:
    return REPORT.get(country, "Report it to your country's fraud reporting service.")


def build(debits: list[dict], events: list[dict], country: str,
          fmt_time: Callable[[int | None], str | None]) -> dict:
    """debits: stored transactions (ts, amount_paise, counterparty, ref, account_last4, bank, channel).
    events: tripwire memory [{"kind", "ts", "detail"}]. When the memory shows when the scam began (the
    first stranger call, screen-sharing or sideloaded app), only debits from then on go in the pack, so
    the morning's coffee is not reported as fraud."""
    contact = [e["ts"] for e in events if e["kind"] in ("unknown_call", "unknown_ring", "remote_access", "risky_app")]
    started = min(contact) if contact else None
    everyday = [t for t in debits if started is not None and t["ts"] < started - 600]
    debits = sorted((t for t in debits if t not in everyday), key=lambda t: t["ts"])
    total = sum(t["amount_paise"] for t in debits) / 100
    numbers = sorted({str(e["detail"].get("number")) for e in events
                      if e["kind"] in ("unknown_call", "unknown_ring") and e["detail"].get("number")})
    apps = sorted({str(e["detail"].get("app")) for e in events
                   if e["kind"] in ("remote_access", "risky_app") and e["detail"].get("app")})
    tx = [{"time": fmt_time(t["ts"]), "amount_rs": round(t["amount_paise"] / 100, 2), "to": t.get("counterparty"),
           "channel": t.get("channel"), "ref": t.get("ref"), "account_last4": t.get("account_last4"),
           "bank": t.get("bank")} for t in debits[-25:]]
    deadline = (fmt_time(debits[0]["ts"] + 5 * 86400) or "")[:10] if debits else "five days after the debit"
    steps = [s.format(deadline=deadline) for s in STEPS.get(country, GENERIC)]

    lines = ["I want to report a fraud."]
    if tx:
        accounts = sorted({f"{t['bank'] or 'bank'} account ending {t['account_last4']}" for t in tx if t["account_last4"]})
        lines.append(f"Between {tx[0]['time']} and {tx[-1]['time']}, Rs {total:,.2f} left "
                     f"{'my ' + ', '.join(accounts) if accounts else 'my account'} because of a scam. Transactions:")
        lines += [f"- {t['time']}: Rs {t['amount_rs']:,.2f} to {t['to'] or 'unknown payee'} via {t['channel']}"
                  + (f" (ref {t['ref']})" if t["ref"] else "") for t in tx]
    else:
        lines.append("Money left my account because of a scam. Transactions: (add them from your bank statement).")
    if numbers:
        lines.append("The fraudsters contacted me from: " + ", ".join(numbers) + ".")
    if apps:
        lines.append("They had me install or use: " + ", ".join(apps) + ".")
    lines.append("Please freeze the receiving accounts and help me recover the money.")

    out = {"country": country, "scam_started": fmt_time(started), "total_debited_rs": round(total, 2),
           "debits": tx, "suspect_numbers": numbers, "apps_involved": apps, "steps": steps,
           "complaint_text": "\n".join(lines)}
    if everyday:
        out["left_out"] = f"{len(everyday)} earlier debit(s) from before the scam began are not in the pack."
    elif started is None and tx:
        out["check"] = "The start of the scam is not known: remove any payment above that was not part of it."
    if not tx:
        out["note"] = ("No debits found in the stored bank and UPI SMS for this period. Add the transactions from "
                       "your bank statement to the complaint.")
    elif country != "IN":
        out["note"] = "Amounts are read from Indian bank SMS formats; check them against your bank statement."
    return out
