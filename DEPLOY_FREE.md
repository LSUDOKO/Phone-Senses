# Deploying the pilot backend for ₹0

**What you set up:**
- **Render**'s free web service runs the backend: Docker, Singapore region, a free `https://…onrender.com`
  address.
- **Neon**'s free Postgres holds the data: Singapore, and the free plan doesn't expire.
- **cron-job.org** keeps the service awake, with **GitHub Actions** as a backup pinger.
- A **private** GitHub repository (`phone-senses-backups`) makes a weekly encrypted backup that only your
  private key can open. Backups never go to the public code repository.

You create every account yourself. This file never needs one created for you. Allow about 45 minutes. All
facts below were checked against the providers' docs in November 2026; re-check anything marked ⚠ if it's
been a while.

## The free-tier rules that matter (read once)

| Rule | What it means for us |
|---|---|
| Render free services **sleep after 15 minutes** without a request; waking takes **about 1 minute** | A Kin Verify answer or WhatsApp reply could take a minute. The keep-awake ping (step 5) prevents that. |
| **750 free instance hours per workspace per month**. One always-awake service uses about 720 to 744 | **Run only this one free service in the workspace.** If the hours run out, Render suspends all free services until the 1st. |
| Render "might restart a Free web service at any time", and the **disk is wiped** on restart | We keep nothing on disk: all data is in Neon. |
| **5 GB outbound bandwidth** a month. With no card on file, going over suspends the service until month end | The pilot uses a tiny fraction of this. Watch Render's usage page. |
| ⚠ **Keep-awake pinging is a grey area.** Render's Acceptable Use Policy doesn't mention it, but it forbids attempts to "bypass, circumvent, or defeat any access or usage restrictions", and Render may suspend accounts "for any reason" | Treat it as a pilot-only measure. If Render objects, stop pinging (the service still works, with cold starts) or move to paid (`MOVE_TO_PAID.md`). |
| Render **pre-deploy commands are paid-only** | Migrations run automatically when the container starts. |
| `plan: free` **must be explicit** in `render.yaml` | It is. Without it, Render creates a paid instance. |
| Neon free: **1 GB storage**, **100 compute-hours a month**, compute **sleeps after 5 minutes idle** and wakes in a few hundred ms | `/health` never touches the database, and the clean-up job runs hourly, so Neon sleeps most of the time. If compute hours run out, the database (and backups) stop until next month. |
| Neon free keeps only **6 hours** of restore history and has no scheduled backups | The weekly encrypted backup (step 6) is the real backup. |
| Neon has **no India region**; the closest is Singapore | Pilot data is stored in Singapore. The privacy policy draft says so. |
| GitHub scheduled workflows run **only from the default branch**, can be **delayed or dropped** at busy times, and **stop after 60 days** with no activity in public repos | cron-job.org is the main pinger, and the public keep-awake workflow is only a backup. The backup job lives in a private repo, so check its runs monthly. |
| In a public repo **anyone signed in to GitHub can download workflow artifacts** | That's why backups live in a **private** repository, and are still encrypted there. |

## Step 1. Neon: the database (about 5 minutes)

1. Sign up at <https://neon.com> (free plan, no card).
2. **Create project:**
   - name `phone-senses`
   - **Region: AWS Asia Pacific (Singapore)** (`aws-ap-southeast-1`); it can't be changed later
   - **Postgres version: 17**, which matches the backup workflow's default; if you choose another version,
     set the GitHub variable `PG_MAJOR` to it in step 6
3. On the project dashboard, click **Connect**. **Turn connection pooling OFF** to get the **direct**
   connection string, which has no `-pooler` in the host. It looks like
   `postgresql://user:password@ep-…ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require`.
   Copy it into your password manager as **"Phone Senses DATABASE_URL"**. The backend accepts it exactly as
   shown.

## Step 2. GitHub: the code Render deploys

Render deploys from a GitHub branch. This branch (`kinward-foundation`) is not pushed yet, and `main` doesn't
have the backend until the PR is approved and merged. Choose one:
- **(a) Recommended:** wait for the merge to `main`, then use `main` below.
- **(b) For a dry run now:** push the branch (`git push origin kinward-foundation`). It only creates a branch;
  nothing is merged. Then pick that branch in step 3.

## Step 3. Render: the backend (about 10 minutes, plus the first build)

1. Sign up at <https://render.com> with GitHub. You don't need to add a card. With no card, going over a
   free limit pauses the service instead of billing you.
2. **New → Blueprint** → connect the `Phone-Senses` repository → choose the branch from step 2.
3. Render reads `render.yaml` and shows one service, **phone-senses-api (Free, Singapore)**. **Check that it
   says Free.**
4. It asks for **DATABASE_URL**: paste the Neon direct string from step 1. Click **Apply**.
5. The first build takes a few minutes: it installs Tesseract and Python packages. It counts against the
   free 500 build-minutes per month.
6. When it shows **Live**, open `https://phone-senses-api.onrender.com/health` (your exact address is at the
   top of the service page). It should show `{"ok":true}`.
7. **Save SERVER_KEY now:** service → **Environment** → reveal `SERVER_KEY` → copy it to your password
   manager as **"Phone Senses SERVER_KEY"**. Every phone's signing key is derived from it. If it's lost or
   changed, every phone is signed out. Moving servers (`MOVE_TO_PAID.md`) needs the same value.
8. Check the migrations ran: **Logs** should show the app starting with no errors. Neon's **Tables** page
   should list `users`, `family`, `verifications`, `feedback`, `metrics_daily`, `alembic_version` and the
   others.

## Step 4. Pilot mode: invite codes (and what to switch on later)

The Blueprint starts **production in pilot mode**:
- **`SIGN_IN=invite`:** families sign in with single-use codes you create. There's no SMS, so no DLT is
  needed yet.
- **`WHATSAPP_TRANSPORT=off`:** until Meta approves the templates, the app's "My family" and "Is it really
  them?" answer "not switched on yet". Check a message, Pause, Recover and the call warnings all work.

**Create invite codes, from your own computer,** using the two values from your password manager:
```bash
export DATABASE_URL='<Neon direct string>' SERVER_KEY='<Render SERVER_KEY>'
uv run --group backend --group postgres python -m backend.invites create --count 1 --label "Sharma family"
uv run --group backend --group postgres python -m backend.invites list          # used / unused / expired, never the codes
uv run --group backend --group postgres python -m backend.invites revoke 7      # stop an unused code
```
- Each code is shown **once**, valid **72 hours** (`--hours` to change), **single use**.
- Give it to one organiser privately, then delete your copy of the message.
- A lost phone needs a new code.

**Later, in the service's Environment:**

| To switch on | Set |
|---|---|
| **Google sign-in** (optional) | `SIGN_IN=invite,google` and `GOOGLE_CLIENT_IDS=<the web client ID>`. Create the OAuth client in Google Cloud Console (an "Android" client with the app's package and signing-certificate SHA-1, plus a "Web application" client whose ID goes here). Build the app with `-Pphonesenses.googleWebClientId=<the same web client ID>`. |
| **WhatsApp** (family invites, Kin Verify, the bot) | `WHATSAPP_TRANSPORT=cloud`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_BOT_NUMBER` (digits only). In Meta's dashboard set the webhook to `https://<your-service>.onrender.com/webhook/whatsapp` with the same verify token. This needs approved templates and a payment method with Meta; see `docs/WHATSAPP_COSTS.md`. |
| **SMS sign-in** (after DLT) | Add `sms` to `SIGN_IN`, `OTP_PROVIDER=<provider>` (its adapter in `backend/otp.py` isn't built yet), and `ANDROID_APP_HASH` for the **Play-signed** app. |

In `ENV=prod` the backend **refuses to start** if a switched-on feature is missing a value or still uses a test
stand-in. That's deliberate.

The Android release build gets the address at build time:
`./gradlew :app:bundleRelease -Pphonesenses.backendUrl=https://<your-service>.onrender.com`.

## Step 5. Keep it awake (about 5 minutes)

1. **cron-job.org (primary):** sign up at <https://cron-job.org> (free) → **Create cronjob**:
   - URL: `https://<your-service>.onrender.com/health`
   - Schedule: **every 10 minutes**
   - Notifications: **on failure**

   Its timeout is 30 seconds, shorter than a 1-minute cold start, so the first ping after a restart can fail.
   That's normal. More than 25 failures in a row disables the job, so look at it weekly.

   ⚠ Ping `/health`, **never `/robots.txt`**: Render answers `/robots.txt` itself without waking the service.
2. **GitHub Actions (backup pinger, after the merge to `main`):** repository → **Settings → Secrets and
   variables → Actions → Variables** → **New variable** `BACKEND_URL` =
   `https://<your-service>.onrender.com`. The `keep-awake` workflow then pings at :07, :17, … every hour.

## Step 6. Weekly encrypted backups, in a separate PRIVATE repository (about 15 minutes)

Backups never touch the public code repository. They live in a **private** repository that only you can see.
The workflow there fetches the backup tool from the public code (which has no secrets), dumps the database,
encrypts the dump to your public key, and stores it as a private artifact.

1. **Make the key pair, on your own computer:**
   ```bash
   uv run --group backup python -m backend.backup keygen --key-out ~/phone-senses-backup.key
   ```
   It prints the **public** key (`age1…`). The **private** key is in `~/phone-senses-backup.key`. Put a copy in
   your password manager and keep it **offline**. Without it, backups can't be opened. Never put it on
   GitHub, Render or Neon.
2. **Create the private repository:** GitHub → **New repository** → name `phone-senses-backups` →
   **Private** → create.
3. **Add the workflow:** copy `deploy/backups-repo/.github/workflows/backup.yml` (and its `README.md`) from
   this repository into the new one, keeping the same paths. You can use GitHub's **Add file → Create new
   file** and paste.
4. **In `phone-senses-backups` → Settings → Secrets and variables → Actions:**
   - Secrets:
     - `BACKUP_DATABASE_URL` = the Neon **direct** string from step 1
     - `BACKUP_AGE_RECIPIENT` = the public key `age1…`
   - Variables:
     - `PG_MAJOR` = `17` (or your Neon Postgres version)
     - `CODE_REF` = `main`, or `kinward-foundation` until the merge
5. **Actions → backup → Run workflow** once. It should finish green with an artifact
   `phone-senses-backup-N`, kept 90 days (`RETENTION_DAYS`, up to 400). After that it runs every Monday at
   03:07 IST.
   - **Cost:** private repositories on GitHub Free include a monthly Actions allowance (about $12 of compute,
     roughly 2,000 Linux minutes) and **500 MB** of artifact storage. One run takes a few minutes, and a
     pilot backup is a few MB.
   - The "disabled after 60 days without activity" rule is documented for **public** repositories.
6. **Try a restore once,** into a scratch Neon branch or a local Postgres, never into the live database:
   ```bash
   # download the artifact from the workflow run, unzip it, then:
   uv run --group backend --group backup --group postgres python -m backend.backup restore \
       --url "postgresql://…scratch-database…" --key ~/phone-senses-backup.key phone-senses-YYYYMMDD-HHMMSS.dump.age
   ```
   Then count rows in `users` and `family` and compare them with the live database. Tick it in
   `VERIFY_BEFORE_RELEASE.md`. The same procedure is tested automatically in `tests/test_backup.py`.

   The files are standard **age** files, so `age -d -i ~/phone-senses-backup.key FILE | pg_restore …` works too.

You can also back up by hand from your own computer, with `pg_dump` 17+ installed:
`DATABASE_URL=… BACKUP_AGE_RECIPIENT=age1… uv run --group backup python -m backend.backup dump --out backups`.

## Step 7. Check, then once a week

- [ ] `https://<your-service>.onrender.com/health` → `{"ok":true}`. In `ENV=staging`, `/docs` returns 404.
- [ ] The pilot metrics, read from your computer:
  `DATABASE_URL=<Neon direct string> SERVER_KEY=<…> uv run --group backend --group postgres python -m backend.metrics`
- [ ] Weekly checks:
  - Render: usage (instance hours, bandwidth) and the last restart.
  - Neon: compute hours used and storage.
  - cron-job.org: job still enabled, no long failure streaks.
  - GitHub: the last backup run succeeded.

## If something goes wrong

| Symptom | Likely cause | Fix |
|---|---|---|
| The service shows **Suspended** | Free hours or bandwidth used up, or a Render decision | Wait for the 1st, or move to paid (`MOVE_TO_PAID.md`) |
| Logs say `ConfigError` | `ENV=prod` with a test value or a missing secret | Set the variables from step 4 |
| Logs show database connection errors | Neon compute hours exhausted, or the pooled (`-pooler`) string was used | Neon dashboard → usage; use the direct string |
| Every phone is signed out | `SERVER_KEY` changed | Put back the value from your password manager |
| The backup run fails at `pg_dump` | Client older than Neon's Postgres | Set `PG_MAJOR` to Neon's version |
