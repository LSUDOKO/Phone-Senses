# Moving from the free pilot to a paid India-region server

This moves the backend and its data from Render + Neon (Singapore) to one paid server in India, in **under an
hour of hands-on work**, using the same Docker image and the encrypted-backup tooling you already use. Do it
when demand justifies the cost (see `PILOT_PLAN.md`).

## Decide first (outside the hour)

| Choice | Notes |
|---|---|
| **The server** | Any small VM in India with Docker: for example DigitalOcean (Bangalore), AWS Lightsail (Mumbai) or Google Cloud (Mumbai). Re-check prices when you decide; the cheapest sizes were about $4 to $6 a month in Nov 2026. 1 GB RAM is plenty for the pilot. |
| **The database** | Postgres on the same server in Docker (cheapest; you then own the backups, which the weekly workflow already handles), or the provider's managed Postgres in the same region (costs more, includes backups). |
| **A domain** | Needed for HTTPS on your own server: about $8 to $10 a year. **Get it before the move.** With the domain the app uses, a future move is only a DNS change. |
| **The app's address** | The address is built into the app at build time. Today it's `https://<service>.onrender.com`, so moving to a new address needs **an app update** (step 6). If you set up a custom domain on Render first (⚠ not verified that the free plan includes custom domains; check Render's docs), point the app at the domain and later moves need no app update at all. |

## Before the day

- [ ] Your password manager has **`SERVER_KEY`**, the **Neon direct `DATABASE_URL`**, and the **backup private
      key**. The new server **must use the same `SERVER_KEY`**, or every phone is signed out.
- [ ] A recent backup restored successfully somewhere (`DEPLOY_FREE.md` step 6). That's your rollback.
- [ ] The release app built for the new address (step 6), uploaded to the internal-testing track but **not yet
      rolled out**.
- [ ] Families told about a short maintenance window: "Phone Senses may not answer for about 30 minutes on
      <date>". Choose a quiet time, for example 14:00 IST on a weekday.

## The hour

**1. Prepare the server (about 15 minutes).** On the new VM (Ubuntu), install Docker and get the code:
```bash
curl -fsSL https://get.docker.com | sudo sh
git clone https://github.com/LSUDOKO/Phone-Senses.git && cd Phone-Senses
sudo docker build -f backend/Dockerfile -t phone-senses .
```
If you chose Postgres on the server:
```bash
sudo docker network create ps
sudo docker run -d --name db --network ps --restart unless-stopped -v pgdata:/var/lib/postgresql/data \
  -e POSTGRES_PASSWORD='<a long random password>' -e POSTGRES_DB=phonesenses postgres:17
```
The major version must be at least Neon's.

**2. Freeze writes on the old service (1 minute).** Render → phone-senses-api → **Suspend**. Requests fail from
now on, and no new data is written.

**3. Copy the data (about 5 minutes).** Either:
- **Restore from a fresh encrypted backup:** `phone-senses-backups` → Actions → backup → Run workflow,
  download it, and copy the `.age` file and your key to the server for this step only.
- **Copy directly, without the encrypt step:**

```bash
sudo docker run --rm --network ps -e SRC='<Neon direct URL>' postgres:17 sh -c \
  'pg_dump --format=custom --no-owner --no-privileges "$SRC" | pg_restore --no-owner --no-privileges \
   --exit-on-error -d "postgresql://postgres:<password>@db/phonesenses"'
```
Check that the counts match:
`psql … -c "select count(*) from users; select count(*) from family; select version_num from alembic_version;"`
on both sides.

**4. Start the backend (about 5 minutes).** Use the same environment variables as on Render (copy them from
Render → Environment), with only `DATABASE_URL` changed:
```bash
sudo docker run -d --name api --network ps --restart unless-stopped -p 127.0.0.1:10000:10000 \
  -e ENV=prod -e SERVER_KEY='<same as Render>' -e DATABASE_URL='postgresql://postgres:<password>@db/phonesenses' \
  -e RETENTION_HOURS=24 -e PURGE_INTERVAL_MINUTES=10 \
  -e OTP_PROVIDER=… -e ANDROID_APP_HASH=… -e WHATSAPP_TRANSPORT=cloud -e WHATSAPP_TOKEN=… \
  -e WHATSAPP_PHONE_NUMBER_ID=… -e WHATSAPP_APP_SECRET=… -e WHATSAPP_VERIFY_TOKEN=… -e WHATSAPP_BOT_NUMBER=… \
  phone-senses
```
Migrations run on start. On your own server you can purge every 10 minutes again: there's no free compute
budget to protect.

**5. HTTPS with your domain (about 10 minutes).** Point the domain's A record at the server, then run Caddy,
which gets and renews the certificate:
```bash
sudo docker run -d --name caddy --network host --restart unless-stopped -v caddy:/data caddy:2 \
  caddy reverse-proxy --from api.<your-domain> --to 127.0.0.1:10000
```
`https://api.<your-domain>/health` should show `{"ok":true}`.

**6. Point everything at the new address (about 10 minutes).**
- **WhatsApp:** Meta dashboard → webhook URL → `https://api.<your-domain>/webhook/whatsapp`.
- **The app:** roll out the build made with `-Pphonesenses.backendUrl=https://api.<your-domain>`. Internal
  testers get it from Play.
- **Keep-awake:** turn off the cron-job.org job and delete the `BACKEND_URL` GitHub variable. A paid server
  doesn't sleep.
- **Backups:** in the private `phone-senses-backups` repo, update the `BACKUP_DATABASE_URL` secret. A
  database on the server must be reachable from GitHub for the workflow, so instead run
  `python -m backend.backup dump` from cron **on the server** and copy the encrypted file off it, for example
  `rclone` to your own Drive or a commit to the private repo. Never keep only one copy on the same server.

**7. Check (about 5 minutes).** On a test phone:
- sign in;
- check a message;
- Kin Verify with a family member;
- `python -m backend.metrics` shows the pilot's history continuing.

## After the move

- [ ] Update the privacy policy: data is now stored **in India** (server provider and city). Tell families
      before or when it applies (`site/privacy.html` → "Who else handles your data").
- [ ] Keep Render suspended and the Neon project for **two weeks**, as a rollback. Then make a final encrypted
      backup and delete both.
- [ ] Update `DEPLOY_FREE.md` or replace it with your server's runbook.

## Rolling back

Within those two weeks: resume Render (it still points at Neon), restore any data written since the move from
the new server into Neon (step 3 in reverse), point WhatsApp and the app back, and the pilot carries on.
