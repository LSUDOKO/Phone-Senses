# Verify before release

Things that can't be checked from the code or the emulator, or that need a decision or an account. Tick
each with **who checked it and when**. "Pilot" items must be done before the first family (Play internal
testing); the rest before a public release.

Last updated: 30 November 2026.

## 1. The release build, end to end over HTTPS (pilot)

The R8-shrunk release build has only been smoke-tested on the emulator: it starts, shows Hindi, and handles
an unreachable server without crashing. Each item below needs the release build talking to a backend over
real HTTPS. **Status: not done.** It is waiting for the staging choice (Cloudflare Tunnel or a small hosted
instance; see the latest status report). The backend's `ENV=staging` mode, with its `file` OTP and
mock-WhatsApp stand-ins, is ready for it.

- [ ] Staging backend reachable over HTTPS with a valid public certificate.
- [ ] **Sign-in:** the code arrives as a real SMS (on the emulator, through the staging SMS stand-in and
      `adb emu sms send`) and **SMS Retriever fills it in** in the release build.
- [ ] **Keystore signing:** after sign-in, signed requests succeed (backend log `200` on `/v1/consent`,
      `/v1/check`…), and a request with a broken signature is refused.
- [ ] **On-device OCR:** "Check a screenshot" with `tests/fixtures/screenshots/hi_bijli_scam.png` gives caution
      and "threatens to cut your electricity", and the backend log shows only `/v1/check`, no image upload.
- [ ] **Check anything:** text shared from another app gives a red result; "Was this right?" is sent.
- [ ] **Kin Verify:** invite → JOIN → "Is it really them?" → amber, then red after "No, it's not me". Green after
      "Yes, it's me".
- [ ] **Pause:** an unknown call → the warning → the Pause screen with "Call <family>". (The payment-app
      trigger can't be tested in a release build on the emulator, which has no UPI app; see section 3.)
- [ ] R8 hasn't stripped anything needed: no crash in any of the above. Read `adb logcat -b crash`.

## 2. People (pilot)

- [ ] **Hindi review by a native speaker.** Every Hindi sentence was written for this project and hasn't
      been reviewed:
  - `plugin/kinward_core/templates/hi.json`: verdicts, Kin Verify, Pause, recovery, disclosures, bot replies,
    errors.
  - `android/app/src/main/java/app/phonesenses/Strings.kt` (`hi`): the app's own screens, feedback.
  - `docs/WHATSAPP_TEMPLATES.md`: the Hindi templates for Meta.
  - `site/privacy.html` (Hindi section) and `docs/pilot/SETUP_GUIDE.hi.md`.

  Check for plain words a 65-year-old would use, a respectful tone, and that amber Kin Verify text never
  sounds like an accusation.
- [ ] **Participant information sheet and consent forms** (pilot and optional story consent), in English and
      Hindi; see `PILOT_PLAN.md`.

## 3. Real phones (pilot)

Test on at least one low-cost phone (Android 10 to 14; Android Go if possible) and one recent phone.

- [ ] Onboarding with the real SMS provider (after DLT): the code fills in by itself.
- [ ] Check anything from WhatsApp's share sheet, with text and with a screenshot; Hindi screenshots read
      correctly (ML Kit Devanagari).
- [ ] Kin Verify with a real family member on real WhatsApp, once the templates are approved.
- [ ] The call warning on a real incoming call from an unsaved number. The call must ring normally and never
      be blocked.
- [ ] **The real WhatsApp call-notification check.** With "Protect me automatically after calls" on, receive
      a WhatsApp voice call and a video call from a number that isn't saved, then a missed one. Each should
      start the watch window: the "looking out for payment apps" note appears, and in a debug build logcat
      shows `watch window started by the auto-protect listener`. This confirms that WhatsApp marks its call
      notifications with the `call` (or `missed_call`) category, which the app relies on. Then a call from a
      **saved** contact must **not** start it. Repeat with Telegram and Signal if possible. If an app doesn't
      use the category, its calls are silently not covered: note which.
- [ ] **The real-phone secure-hardware check.** In a debug build on each phone, run the Keystore test
      (`./gradlew :app:connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.class=app.phonesenses.KeystoreTest`)
      and read `device key security level` in logcat. Expect `tee` or `strongbox` (the emulator says
      `software`). Note any phone that reports `software`.
- [ ] The payment-app warning when PhonePe, Google Pay or Paytm opens during a watch window (real UPI apps;
      the emulator used Chrome as a stand-in).
- [ ] Read aloud: Hindi and English voices, checked by ear.
- [ ] Battery: with auto-protect on for a day, Phone Senses should not appear among the top battery users.

## 4. Package names (Android, pilot)

`Watch.PAYMENT_APPS` (PhonePe, Google Pay, Paytm, BHIM) are well known. These were written from memory and are
marked `UNVERIFIED_PAYMENT_APPS` in `android/app/src/main/java/app/phonesenses/Watch.kt`. A wrong name causes
no false warnings; it only means that app is missed.

| App | Package name to confirm on its Play Store page |
|---|---|
| [ ] CRED | `com.dreamplug.androidapp` |
| [ ] MobiKwik | `com.mobikwik_new` |
| [ ] Amazon (Amazon Pay) | `in.amazon.mShop.android.shopping` |
| [ ] SBI YONO | `com.sbi.lotusintouch` |
| [ ] SBI Pay | `com.sbi.upi` |
| [ ] ICICI iMobile | `com.csam.icici.bank.imobile` |
| [ ] HDFC Bank MobileBanking | `com.snapwork.hdfc` |
| [ ] Axis Mobile | `com.axis.mobile` |
| [ ] Kotak | `com.msf.kbank.mobile` |

Each package name is in the URL of the app's Play Store page (`play.google.com/store/apps/details?id=…`).
Once confirmed, move it to `PAYMENT_APPS`, and add any big bank app that's missing.

## 5. Accounts, approvals and decisions (pilot)

- [ ] **Free pilot hosting** set up by the owner as in `DEPLOY_FREE.md`:
  - [ ] Render web service (Docker, Singapore) and Neon Postgres (Singapore).
  - [ ] The keep-awake ping is working.
  - [ ] Backups: weekly backups are enabled, and **one real backup has been downloaded, decrypted and
        restored** into a scratch database (`tests/test_backup.py` proves the tool; this proves the setup).
  - [ ] `SERVER_KEY` and the backup private key are stored in the owner's password manager. Losing
        `SERVER_KEY` signs every phone out.
- [ ] **DLT registration** for Indian SMS: entity, sender ID and the sign-in template (`backend/README.md`).
      Then a real `OtpProvider` (MSG91 or Firebase).
- [ ] **WhatsApp templates** approved by Meta in English and Hindi (`docs/WHATSAPP_TEMPLATES.md`).
- [ ] **Privacy policy** (`site/privacy.html`): yellow blanks filled in (operator, contact, grievance officer,
      SMS provider), reviewed by a lawyer, and published at a public URL. Hosting is filled in: Render and Neon,
      Singapore, with encrypted backups on GitHub.
- [ ] **Play Console:**
  - Data Safety, answering the DECIDE rows in `android/PLAY_DATA_SAFETY.md`.
  - The declarations for the foreground service (`specialUse`), Usage access and notification access
    (`android/PLAY_POLICY_NOTES.md`).
  - An internal testing track with the testers' emails.
- [x] **Crash reporting:** decided, Play Console Android vitals only, with no SDK. The Data Safety "Crash
      logs" row (not collected) and the privacy policy already match.
- [ ] **Adults only:** the privacy policy says 18+. Confirm this with the lawyer (the DPDP Act's rules for
      children).
- [x] **Database migrations:** Alembic, run on every start (so on every deploy). A test checks that the
      migrations build exactly the models. Every schema change needs a new revision:
      `python -m backend.migrate revision "what changed"`.

## 6. Hermes plugin users (before merging to `main`)

- [ ] `hermes plugins doctor plugin --ci` passes.
- [ ] `hermes plugins validate plugin --install-deps` passes, with warnings reviewed.
- [ ] The owner approves the PR `kinward-foundation` → `main`.
- [ ] After merging: the catalog entry's commit sha is updated before any catalog PR.

## 7. Builds (public release)

- [ ] A release signing key (upload key) kept outside the repo, and Play App Signing enabled.
- [ ] Release-build sizes re-measured with `bundletool get-size total`. Last measured: arm64 7.44 MB,
      armeabi-v7a 6.55 MB.
