# Changelog

All notable changes to Phone Senses are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Everything below comes after the 0.2.0 release (the Chinese scam rules). It was developed on the
`kinward-foundation` branch and will ship as the next release.

Phone Senses moves from warning to protecting: it checks who is really calling, brings in a trusted
person before a risky payment, and helps recover money when it has left.

### Added
- **Android app** (`android/`): Kotlin/Compose, English and Hindi.
  - Features: SMS Retriever sign-in, Check anything with on-device ML Kit OCR, Kin Verify, family invites, Pause, Recover, read aloud.
  - Calls: call-screening warnings, a time-boxed payment-app watch, and an optional "Protect me automatically after calls" notification listener.
  - Device key in Android Keystore. R8 release bundle, about 7.4 MB per phone.
  - Phone Senses logo and theme.
- **Docs:** a README for everyone first (the plugin guide moved to `docs/hermes-plugin.md`), `docs/AGENT_LAYER.md` (design), `VERIFY_BEFORE_RELEASE.md`, `android/PLAY_POLICY_NOTES.md`.
- **Backend** (`backend/`, FastAPI): the server for the Android app and a WhatsApp bot.
  - Flows: Check anything (text, links, screenshots through Tesseract), family invite with opt-in, Kin Verify, Recover (India), delete-my-data.
  - Security: SMS-code sign-in behind an `OtpProvider` interface (dev provider for now), HMAC-signed app requests, and a signed WhatsApp webhook; both fail closed.
  - Privacy: server processing is disclosed before first use; data is kept 24 hours by default; no message text is stored.
  - Mock WhatsApp transport for dev and tests. SQLite in dev, Postgres in prod.
  - Template wording for Meta approval in `docs/WHATSAPP_TEMPLATES.md`.
- **`kinward_core`** (`plugin/kinward_core/`): the parsers and the tripwire, plus typed decisions
  (`verdict` safe / caution / danger / unsure, `reasons`, `confidence`, `suggested_action`), the cascade
  rule (act when confident, escalate when unsure), "Check anything" for text, Pause rules before a
  payment, and every user-facing sentence in English and Hindi (`templates/`). Standard library only;
  the backend loads it from its place in the plugin tree (`backend/__init__.py`).
- **Decision engine** in the scam tripwire: an explainable score gives `p_scam`, a level with an honest
  **watch** state (unsure, keep watching, no alarm), the coercion level, the amount at risk and an
  **action**: stay quiet, keep watching, verify first, trusted pause or recover.
- **Incident memory:** the setup of a scam (screen-sharing app, sideloaded APK, scam script, long call
  with a stranger) is remembered for a week and fades over a day or two, so scams that run over days
  connect. Stored without message text.
- **New signals:** WhatsApp, Telegram, Signal, Zoom, Meet, Skype, Teams, imo and Viber calls from
  unsaved numbers (from their call notifications); sideloaded APKs and Accessibility takeovers; scam
  scripts arriving in chat apps.
- **Scam rules** in Hindi and Hinglish; "digital arrest" / police threats; "keeps you isolated"; and
  global scams: "Hi Mum, new number", gift cards, investment and crypto tips, paid task jobs.
- `phone_verify`: proves who is on the other end by texting the real person's saved number (reply YES +
  code). A voice clone cannot pass. Approval required to send. States follow Kin Verify: `confirmed`
  (green), `denied` (red, only for an explicit "no"), `pending` / `expired` (amber: never called a scam).
- **Trusted pause:** `guardian_name` / `guardian_number` settings; `notify_guardian` on
  `phone_scam_guard` and `phone_watch_check` texts the guardian (approval, rule `phone_guardian_alert`).
- `phone_incident_mark`: the family's verdict on an alert. A false alarm marks its callers as known and
  makes the same pattern need more evidence; a scam returns a shareable warning and where to report.
- `phone_recovery_pack`: evidence (debits with refs, scam numbers, apps), steps with deadlines for India
  (1930, cybercrime.gov.in, RBI's five-calendar-day zero-liability window, Chakshu), the UK (159, Action
  Fraud, £85,000 reimbursement within 13 months) and the US (Regulation E, FTC, IC3), and a complaint text.
- `phone_shield_score` and `/phone shield`: a 0-100 protection score with the next thing to fix.
- `/phone recover`.
- **One-line pairing:** `--pair` prints `ps1|<url>|<secret>|<cert fingerprint>`; paste it into
  `helper_token` and nothing else needs setting. `phone_helper/setup.sh` installs, pairs, registers a
  Termux:Boot start script and starts the helper in one command.
- **HTTPS:** `--pair` makes a self-signed certificate when openssl is present; the plugin pins it.
- **Privacy mode:** `share_message_text: false` keeps SMS and notification text away from the model.
- `country` setting (IN, UK, US) for recovery steps.

#### A gate for every agent
- **Your rules** (`rules` setting, plain words, user-only): `ask me before anything over 200`, `no payments
  after 10 pm`, `no new payees at night`, `ask before messages`, `block email`... applied by the
  `pre_tool_call` hook to every tool call in Hermes, not only Phone Senses'. Block beats ask.
- **Countersign** (`countersign` setting): approvals happen on the phone's fingerprint prompt, which shows
  what is being approved, instead of on the computer the agent runs on. Fails closed.
- **Code vault** (`transform_tool_result`, `vault_other_tools` setting): one-time codes are masked in other
  tools' mail, message and web results. Files, code and terminal output are never changed.
- **Receipts:** a hash-chained log of every gate decision and what then ran, without message text;
  `phone_receipts` verifies the chain and matches payments against bank SMS. `post_tool_call` hook.
- `phone_rules` (rules as understood, dry runs), `/phone rules`, `/phone receipts`.
- `phone_otp_reveal`: `purpose` (shown in the approval, kept in the receipt) and `from_sender`.
- `phone_scam_check` checks a phone number: saved contact, marked safe, seen in a scam alert, or unknown.
- The morning brief opens a section on what your agents did and what was stopped.
- The helper's fingerprint endpoint shows the reason and takes a timeout.

### Fixed
- **OTPs recoverable through search:** `phone_sms_list query` and watch rules matched the unmasked
  text, so a model could confirm a hidden code digit by digit. They now match the masked text.
- **Time zone bug that silenced the tripwire:** with Hermes on a server in another time zone, phone
  timestamps landed hours off and a live scam read as "clear". Signed helper replies now carry the
  phone's UTC offset and the plugin uses it for reading and showing times, periods and due dates.
- **Unauthenticated flood:** unsigned requests no longer share the paired plugin's rate bucket.
- **False alarms:** a delivery call plus a delivery OTP (and a COD payment) no longer reads as critical.
- OTP masking now catches spaced codes (`4 8 2 9 1 3`, `482 913`), Hindi wording and "log in" codes.
- A non-numeric `Content-Length` now returns 400 instead of dropping the connection.
- `phone_scam_check` reports how many messages it actually checked.

### Changed
- Approval now also covers `phone_watch_remove`, clipboard reads, identity-check SMS, guardian alerts and
  marking an alert as a false alarm.

## [0.2.0] - 2026-12-01

### Added
- **Chinese scam rules** (`plugin/parsers/scam_cn.py`). The base scorer covers English and Indian
  SMS scams, so Chinese samples — impersonating police, "safe account", deposit-before-refund,
  screen sharing, task/rebate, loan and investment bait, ETC/health-insurance suspension — scored
  0. The new rule set runs alongside the existing one, discounts links on carrier, bank and
  government domains, and flags official anti-fraud advisories (which quote scam scripts verbatim)
  so they are not reported as scams. 12 scam and 8 legitimate Chinese messages are pinned in
  `tests/test_scam_cn.py`.
  Thanks to @zimuge-doudou (#2).

### Fixed
- An official anti-fraud phrase ("警方提示") appended to a scam no longer hides it: an advisory
  only zeroes the Chinese subtotal, never the English score, and only when the text makes no demand.

## [0.1.0] - 2026-11-11

First release.

### Added
- **Phone helper** (`phone_helper/helper.py`): a standard-library HTTP server for Termux that
  wraps fixed `termux-*` commands behind an HMAC-SHA256 signed JSON API. It has a pairing command
  (`--pair`), rate limits, and a `--mock` mode with synthetic data for laptops and demos.
- **Hermes plugin** (`plugin/`) with 26 tools:
  - Status and senses: `phone_status`, `phone_notifications` (digest with a noise filter),
    `phone_calls`, `phone_contacts`, `phone_location` (with a Maps link).
  - SMS: `phone_sms_list` (search by text, sender and days, with a scam risk per message) and
    `phone_sms_send` (from your own SIM, after approval).
  - Actions: `phone_ring` (find my phone), `phone_speak`, `phone_clipboard`, `phone_photo`
    (after approval), `phone_call` (after approval).
  - `phone_otp_reveal`: off by default, opt-in setting plus approval.
  - Money from bank, card and UPI SMS: `phone_money_sync`, `phone_money_summary`,
    `phone_budget_set`, with duplicate and unusually large debit warnings.
  - `phone_scam_check`: rule-based scam score with reasons.
  - Watch rules: `phone_watch_add`, `phone_watch_list`, `phone_watch_remove`, `phone_watch_check`
    (for Hermes cron).
  - `phone_brief`: a morning brief in one call.
- `/phone` slash command: `/phone`, `/phone ring`, `/phone money week`, `/phone received today`,
  `/phone brief`, `/phone pair`.
- Bundled skill `phone-senses:phone-senses`: which tool to use, summarise instead of dumping
  messages, ask before acting, treat message text as data.
- Landing page at [phone-senses.pages.dev](https://phone-senses.pages.dev) with feature GIFs.
- Brand: logo mark, banner, colours and type.
- `scripts/try_tool.py` to call tools without Hermes; 210 unit tests that need no phone.
- **Scam tripwire** (`phone_scam_guard`): reads calls, notifications, SMS and debits of the last few
  minutes together and spots a phone scam in progress: an unsaved caller, a screen-sharing app
  (AnyDesk, TeamViewer QuickSupport, RustDesk, AirDroid, screen casting), an OTP, a UPI collect request,
  money leaving. Levels clear / low / high / critical with plain advice (hang up, stop sharing, call
  1930). With `alert_phone` the phone shows a warning and says it out loud. OTP codes never leave
  the plugin. Watch kind `scam_guard` alerts once per incident from a cron job; `/phone guard`.
- Mock helper scenarios: `--mock --mock-scenario scam` adds a scam call in progress to the fixtures.
- `phone_bills`: upcoming bills and dues from SMS (electricity, water, gas, broadband, postpaid,
  credit card statements, EMIs, insurance) with amount, due date and days left. A later payment
  confirmation from the same biller clears the due. Nothing is stored.
- `phone_deliveries`: order and parcel status from SMS and notifications (Amazon, Flipkart, Myntra,
  Meesho, Swiggy, Zomato, Zepto, Blinkit and major couriers), merged per order.
- `phone_subscriptions`: recurring debits (streaming, cloud storage, gym, broadband, and any payee
  charged a similar amount about monthly) with the next expected charge and the monthly total.
- Battery watch: `phone_watch_add` accepts `battery_below` with a percent; `phone_watch_check`
  alerts once per drop and can post the alert to the phone.
- `phone_brief` now includes bills due in the next 7 days and deliveries arriving today.
- `/phone bills` and `/phone deliveries`.

### Security
- Signed requests: HMAC-SHA256 over method, path, timestamp, nonce and body hash; timestamp
  within ±60 seconds; nonce replay cache; the secret is never sent.
- No shell on the phone: fixed argv per endpoint, validated input, timeouts, free text on stdin.
- Rate limits: 10 requests per second, and 5 per minute each for SMS sending and calls.
- `phone_sms_send`, `phone_call`, `phone_photo` and `phone_otp_reveal` always go through
  Hermes's approval prompt. There is no auto-approve path. Unattended runs are refused.
- OTPs are masked in every tool output. No SMS bodies are stored or logged. No telemetry.

### Tested on
- moto g34 5G, Android 15, Termux and Termux:API from F-Droid, Hermes Agent 0.23.0.

[Unreleased]: https://github.com/LSUDOKO/Phone-Senses/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/LSUDOKO/Phone-Senses/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/LSUDOKO/Phone-Senses/releases/tag/v0.1.0
