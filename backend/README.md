# Phone Senses backend

This is the server behind the Android app and the WhatsApp bot. It is built with FastAPI and runs on SQLite in dev and Postgres in prod. Its decisions come from `kinward_core` (`plugin/kinward_core/`), the same engine the Hermes plugin uses.

## Run it (dev)

```bash
cp .env.example .env              # set SERVER_KEY; the rest has dev defaults
set -a; . ./.env; set +a
uv run --extra backend uvicorn backend.main:app --reload --port 8000
```

- In dev, sign-in codes are returned to the app as `dev_code`, because the emulator gets no SMS.
- WhatsApp messages go to an in-memory mock.
- The server refuses to start in `ENV=prod` with either of those, or with a missing or short `SERVER_KEY`.

Tests (with screenshot OCR when Tesseract with `eng` and `hin` data is installed):

```bash
uv run --extra backend --extra dev python -m pytest
```

## Before real users: Indian SMS needs DLT registration

Every SMS sent in India must come from an entity, sender ID and exact message template registered on a
TRAI DLT platform (Jio, Airtel, Vi, BSNL, …). No provider will deliver an unregistered code SMS.

1. Register the business and a sender ID on a DLT portal.
2. Register this template. Its text is in `backend/otp.py` (`sms_text`), and it ends with the app's
   SMS Retriever hash:
   ```
   {#var#} is your Phone Senses code. Don't share it with anyone.
   {#var#}
   ```
3. Add the provider (MSG91 or Firebase) in `otp.make_provider`, behind the `OtpProvider` interface. Then set
   `OTP_PROVIDER` and `ANDROID_APP_HASH`.

WhatsApp templates need Meta's approval too: see `docs/WHATSAPP_TEMPLATES.md`.

## Pilot sign-in: invite codes (and optional Google)

SMS needs DLT registration and a paid provider, so the free pilot signs people in with **single-use invite
codes**. The owner creates them (`python -m backend.invites create --count 5 --label "Sharma family"`) and gives
each to one organiser, who types it on the parent's phone. **Google sign-in** is optional (`SIGN_IN=invite,google`).
**SMS codes** stay behind the `OtpProvider` interface for later (`SIGN_IN` including `sms`).

`ENV=prod` starts in this mode, with `SIGN_IN=invite`, `OTP_PROVIDER=none` and `WHATSAPP_TRANSPORT=off`. While
WhatsApp is off, family invites and Kin Verify answer with a clear "not switched on yet" message, and the
webhook returns 503.

**Why this is safe:**

| Concern | Answer |
|---|---|
| Guessing a code | 12 characters from 21 unambiguous ones: 21^12, about 2^52.7. Failed attempts are throttled: 10 per client and 200 overall per 15 minutes. At that rate a guess has no realistic chance before the code expires. |
| A stolen database | Codes are stored only as HMAC-SHA256 keyed with `SERVER_KEY`, so the table alone can't be used to test guesses offline. |
| Reusing a code | Single use. Claiming is one conditional `UPDATE … WHERE used_at IS NULL`, and if a parallel request won the race, the new account is rolled back. Used, expired and unknown codes all get the same 401, so an attacker can't tell them apart. |
| A leaked code | It only creates a **new, empty** account. It can't open anyone's data, because codes are never linked to an existing account. The owner can revoke unused codes (`invites revoke ID`). |
| Pretending to be someone's phone number | Invite and Google accounts have **no phone number** (`users.phone` is NULL). They can never merge with an identity that WhatsApp verified, which is how the bot recognises people. Family members still prove their own number by sending JOIN from it. |
| Google tokens | The RS256 signature is checked against Google's published keys, with audience = our web client ID, issuer = Google, and expiry. Only Google's stable account id (`sub`) is kept, never the email address. |
| After sign-in | Exactly as before: a per-device HMAC secret derived from `SERVER_KEY`, signed requests, a nonce cache, and consent before first use. Because there's no phone number, the name the family uses is required at consent: Kin Verify shows it. |
| Known limits | Throttling is in memory, per process (Render free runs one). A lost phone means a new invite code; the old account stays until the owner deletes it or it's left unused. |

## What it does

| Flow | App API (signed) | WhatsApp bot |
|---|---|---|
| Sign in | `POST /v1/auth/start`, `POST /v1/auth/verify` (SMS code; returns a device id and secret) | Writing to the bot is the sign-in |
| Disclosure before first use | `GET/POST /v1/consent` (checks return 403 until agreed) | The first message gets the disclosure and is not processed until `AGREE` |
| Check anything | `POST /v1/check` (text or link), `POST /v1/check/image` (raw PNG, JPEG or WebP) | Any text or screenshot |
| Family invite and opt-in | `GET/POST /v1/family`, `DELETE /v1/family/{id}` | `FAMILY <name> <number>`, then the member sends `JOIN <code>` |
| Kin Verify | `POST /v1/verify`, `GET /v1/verify/{id}` | `VERIFY <name>`; the member taps Yes or No |
| Recover (India) | `GET /v1/recover?lang=hi` | `RECOVER` / `HELP` / `मदद` |
| Delete my data | `DELETE /v1/me` | `DELETE` (works for family members too); `STOP` to opt out |

**Signing.** Each app request carries `X-PS-Device`, `X-PS-Timestamp`, `X-PS-Nonce` and `X-PS-Signature`:
`HMAC-SHA256(device_secret, METHOD\npath?query\ntimestamp\nnonce\nsha256(body))`, the same scheme as the
phone helper. Each request must also be within 60 s of server time and use a new nonce. Anything else
gets 401.

The WhatsApp webhook needs a valid `X-Hub-Signature-256`, made with `WHATSAPP_APP_SECRET`. If the secret
isn't set, every webhook call is refused.

## Privacy (DPDP Act)

- **Kept until you delete it:**
  - Each user's number, optional name and language.
  - Device ids. Secrets are derived from `SERVER_KEY` and not stored.
  - The family list.
- **Kept for `RETENTION_HOURS` (default 24):**
  - Kin Verify checks: who was asked, the state, and the check code.
  - Webhook message ids, used to drop duplicate deliveries.

  A timed purge runs every 10 minutes, even with no traffic.
- **Never stored or logged:**
  - Message text, screenshots, check results.
  - Sign-in codes. Only a keyed hash is stored, for 5 minutes.
  - Secrets. Access logs drop query strings, because Meta's webhook handshake puts the verify token in one.
- **Family members only ever get Kin Verify questions,** never the user's messages or checks.
- **Screenshots go through Tesseract in memory** and are never written to disk. The Android app reads
  screenshots on the phone (ML Kit) and sends only the text.

## Known limits

- **One process only:** the replay-nonce cache lives in memory. Move it to the database or Redis before
  running several workers.
- **No migrations yet** (`create_all`). Add Alembic before the first schema change in prod.
- **Postgres:** the backend tests pass on PostgreSQL 16.2. That run used a throwaway local server from
  `pgserver`; production has not been tested yet. To repeat it, point the tests at an empty database:
  `TEST_DATABASE_URL=postgresql+psycopg://… uv run --extra backend --extra postgres --extra dev python -m pytest tests/test_backend.py`
  (the tests drop and recreate the tables).
