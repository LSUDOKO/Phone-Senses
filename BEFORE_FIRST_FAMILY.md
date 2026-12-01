# Before the first family installs Phone Senses: your checklist

Everything **you** have to do, in order. Claude's steps are marked 🤖. Times are hands-on time; waiting time is
shown separately. Start the **Hindi review (step 4)** and **Google Play account (step 8)** on day one: they wait
on other people.

| # | Step | Your time | Waiting | Details |
|---|---|---|---|---|
| **Decide** | | | | |
| 1 | Agree the pilot's success targets before anything starts (`PILOT_PLAN.md`, "What counts as success") | 20 min | | Write down the final numbers and don't move them later. |
| 2 | Choose Kin Verify for the first wave: **(a)** none yet (WhatsApp off: Check, Pause, Recover and call warnings only), **(b)** 🤖 build the free in-app push version (needs a free Firebase project; about 2–3 days of work), or **(c)** WhatsApp (about ₹12 a month and a card with Meta; template approval) | 10 min | | `docs/WHATSAPP_COSTS.md`. My suggestion: (b). |
| **Code to `main`** | | | | |
| 3 | Install the Hermes CLI and tell me. 🤖 I run `hermes plugins doctor` and `validate` and fix whatever they find. You review the PR description and approve; the PRs are merged into `main` in order | 15 min install, 20 min review | Hermes install | Install steps were in the earlier report. Nothing is merged without your OK. |
| **People (start now)** | | | | |
| 4 | Find a **Hindi native speaker** and send them the files to review: `plugin/kinward_core/templates/hi.json`, the `hi` part of `android/.../Strings.kt`, `site/privacy.html` (Hindi), `docs/pilot/SETUP_GUIDE.hi.md`, and the Hindi in `docs/WHATSAPP_TEMPLATES.md`. 🤖 I apply their changes | 15 min to brief | 2–5 days for them | What to look for is in `VERIFY_BEFORE_RELEASE.md`, section 2. |
| 5 | Write the **participant information sheet and consent form** (pilot + optional story consent), in English and Hindi | 1.5 h | | Contents are listed in `PILOT_PLAN.md`. 🤖 I can draft them if you want. |
| **Free hosting** (`DEPLOY_FREE.md`) | | | | |
| 6a | **Neon:** sign up, create the project (Singapore, Postgres 17), copy the **direct** connection string into your password manager | 10 min | | Step 1. |
| 6b | **Render:** sign up, New → Blueprint from `main`, paste the Neon string, wait for "Live", open `/health`, **save `SERVER_KEY` in your password manager** | 20 min | ~10 min first build | Steps 2–3. Check it says **Free**. |
| 6c | **cron-job.org:** sign up, create the 10-minute ping to `/health` | 10 min | | Step 5. |
| 6d | **Backups:** make the age key pair on your computer, create the **private** repo `phone-senses-backups`, copy the workflow in, add the two secrets, run it once | 25 min | | Step 6. Keep the private key offline. |
| 6e | **Restore drill:** download that backup, restore it into a scratch database, compare the row counts | 30 min | | Step 6.6. Tick it in `VERIFY_BEFORE_RELEASE.md`. |
| 6f | Create one invite code for yourself (`python -m backend.invites create --label "owner test"`) | 5 min | | Step 4. |
| **Privacy policy** | | | | |
| 7 | Fill in the yellow blanks in `site/privacy.html` (operator name and address, contact email, grievance officer). Ideally have a lawyer read it. Then 🤖 I publish it to the website, with your OK, so Play gets a public URL | 30 min, plus lawyer time | Lawyer: days | Also decides "adults only" (18+). |
| **Google Play** | | | | |
| 8 | **Play Console developer account** (one-time US$25 fee, the only unavoidable cost; check the current amount) and identity verification | 30 min | ⚠ Verification can take several days | Use the account that will own the app long-term. |
| 9 | 🤖 I build the release App Bundle with your Render address. You create the app in Play Console, turn on **Play App Signing**, upload the bundle to **Internal testing**, and add yourself as a tester | 45 min | Internal testing is usually available within hours | Keep the upload key in your password manager. |
| 10 | Fill in the Play forms: **Data Safety** (answer the DECIDE rows in `android/PLAY_DATA_SAFETY.md`), **privacy policy URL**, **content rating**, **target audience 18+**, the **foreground service (specialUse)** declaration (wording in `android/PLAY_POLICY_NOTES.md`), and **App access** (give reviewers a fresh invite code) | 1.5 h | | Needed before testers beyond yourself, and later for production. |
| **Real phones** (`VERIFY_BEFORE_RELEASE.md`, section 3) | | | | |
| 11 | Install from Play internal testing on **one low-cost and one recent phone**. Then, on each: sign in with an invite code; check a WhatsApp message through Share; check a Hindi screenshot; take a real call from an unsaved number (it must ring normally); open PhonePe or Google Pay during a watch window; with "Protect me automatically" on, take a **WhatsApp call from an unsaved number**; read-aloud in Hindi; leave it on for a day and check battery use | 3–4 h | | Note anything odd. 🤖 I fix it. |
| 12 | **Secure-hardware check:** 🤖 I give you a debug build. Run the Keystore test once per phone and read the `device key security level` line | 20 min | | Expect `tee` or `strongbox`. |
| 13 | Confirm the 9 **bank and wallet package names** on their Play Store pages (`VERIFY_BEFORE_RELEASE.md`, section 4). 🤖 I update the code | 20 min | | |
| **The first family** | | | | |
| 14 | **Dry run with your own family member,** start to finish with the printed setup guide, timing it | 45 min | | Should take under 15 minutes. Fix the guide where you got stuck. |
| 15 | Print the setup guide (English and Hindi) with your **pilot contact** filled in. Create one invite code per family (`--label "<family>"`). Have each family sign the consent form | 30 min | | Give each code privately; it's single use and valid for 72 hours. |
| 16 | **First family installs.** Day-3 check-in call; read `python -m backend.metrics` weekly | ongoing | | `PILOT_PLAN.md` has the check-in script. |

**Total hands-on time:** about **11 to 13 hours** spread over 1–2 weeks. Most of the elapsed time is waiting:
Play account verification, the Hindi reviewer, and the lawyer, if you use one.

**Not needed for the first family** (in pilot mode):
- SMS/DLT;
- a Meta business account (unless you chose 2c);
- a custom domain;
- paid hosting.
