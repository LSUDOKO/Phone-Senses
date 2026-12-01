# Phone Senses

![Phone Senses: give Hermes your Android phone's senses](https://raw.githubusercontent.com/LSUDOKO/Phone-Senses/v0.1.0/plugin/assets/banner.png)

**Give Hermes Agent the senses of your own Android phone**: notifications, SMS, calls, battery,
location, bank and UPI money, bills, deliveries, scam warnings, a live scam tripwire that verifies callers,
brings in a trusted person and helps you recover, find my phone, and a gate for every agent in
Hermes: your plain-words rules, fingerprint countersign on the phone, a code vault and receipts.
It talks to Android directly through Termux:API (no screen tapping), on your own phone and SIM, and
**Hermes asks you before it sends, calls, takes a photo or reveals a code**.

Full documentation, setup guide and the demo film: <https://github.com/LSUDOKO/Phone-Senses/blob/main/docs/hermes-plugin.md> ·
website: <https://phone-senses.pages.dev>

## See it work (real Hermes sessions on a real phone)
Left: Hermes as it looked in the terminal. Right: the phone at the same moment.

![Morning brief](https://raw.githubusercontent.com/LSUDOKO/Phone-Senses/v0.1.0/site/media/feature-brief.gif)

![Scam tripwire: the phone warns out loud](https://raw.githubusercontent.com/LSUDOKO/Phone-Senses/v0.1.0/site/media/feature-tripwire.gif)

![Send an SMS: Hermes asks first, allowed once](https://raw.githubusercontent.com/LSUDOKO/Phone-Senses/v0.1.0/site/media/feature-sms-allow.gif)

More clips (money, UPI, scam check, OTP hidden, deny, watch rules, battery, find my phone) are in the
[main README](https://github.com/LSUDOKO/Phone-Senses#see-it-work).

## Install
1. **Phone:** install Termux and Termux:API from F-Droid, then in Termux: `pkg install -y git`, clone
   this repository and run `bash phone_helper/setup.sh` (add your Tailscale IP as an argument if you use
   it). It installs what it needs, prints **one pairing line** (`ps1|https://…`) and starts the helper
   over HTTPS.
2. **Hermes:** `hermes plugins install phone-senses`, then paste that whole line into the plugin
   setting `helper_token`. It carries the address, the secret and the certificate to pin.
3. Try `/phone`, `/phone shield` or ask "Anything important on my phone?"

No phone at hand? `python phone_helper/helper.py --mock` serves synthetic data on your laptop
(`--mock-scenario scam` plays a scam call in progress).

## Tools (32)
| Area | Tools |
|---|---|
| Read the phone | `phone_status`, `phone_notifications`, `phone_sms_list`, `phone_calls`, `phone_contacts`, `phone_location`, `phone_brief` |
| Act (asks first) | `phone_sms_send`, `phone_call`, `phone_photo`, `phone_otp_reveal`, `phone_clipboard` (reading) |
| Act (harmless) | `phone_ring`, `phone_speak`, `phone_clipboard` (setting) |
| Money from SMS | `phone_money_sync`, `phone_money_summary`, `phone_budget_set`, `phone_subscriptions`, `phone_bills` |
| Life admin | `phone_deliveries` |
| Safety | `phone_scam_check`, `phone_scam_guard` (scam tripwire), `phone_verify`, `phone_incident_mark`, `phone_recovery_pack`, `phone_shield_score` |
| Agent gate | `phone_rules`, `phone_receipts` (plus the hooks below) |
| Watch rules | `phone_watch_add`, `phone_watch_list`, `phone_watch_remove`, `phone_watch_check` (for Hermes cron) |

Also: hooks on `pre_tool_call` (approvals, your rules for every tool call, Countersign),
`post_tool_call` (receipts) and `transform_tool_result` (code vault), the `/phone` slash command and a
bundled skill.

## Safety and disclosures
- **Network:** the plugin talks only to the phone helper URL you configure (LAN or Tailscale). No
  third-party services, no telemetry.
- **On the phone:** the repository's own helper (standard-library Python) runs in Termux, executes
  fixed `termux-*` commands (never a shell) and serves an HMAC-SHA256 signed API with a nonce
  replay cache, a ±60 s clock window and rate limits, over HTTPS with a certificate the plugin pins
  (when openssl is installed). The pairing secret is never sent.
- **Reads** notifications, SMS, call log, contacts, location and battery on your phone. One-time
  codes are masked in every result by default.
- **Approvals:** `phone_sms_send`, `phone_call`, `phone_photo`, `phone_otp_reveal` and
  `phone_watch_remove` always go through Hermes's approval prompt, as do clipboard reads, identity-check
  SMS, guardian alerts and marking an alert as a false alarm; there is no auto-approve path, and
  unattended runs (cron, `-q`) are refused unless you answered *always*.
- **Stores** parsed transactions (amounts and merchants, never message text), budgets, watch rules,
  the tripwire's memory of scam signals (kinds, apps and caller numbers, never message text), alert
  verdicts and approved photos in the plugin's data directory.
- **Privacy mode:** turn off *Share message text* and SMS and notification text never reaches the model.
- **Every tool call:** the `pre_tool_call` hook reads every Hermes tool call's name and arguments to apply
  your rules (block or ask); the `transform_tool_result` hook masks one-time codes in other tools that read
  mail, messages or the web (never files, code or terminal output; can be turned off).
- **Background process:** only the helper you start on the phone; nothing runs on the Hermes host.

MIT licensed · built by Arpit Singh, Hamirpur, for the Hermes Agent Plugin Hackathon.
