# Verify before release

These items can't be checked from the code or the emulator, and each must be done by a person before the
app or the bot reaches real users. Tick each one with who checked it and when.

## People

- [ ] **Hindi review by a native speaker.** Every Hindi sentence was written for this project and has not
      been reviewed:
  - `plugin/kinward_core/templates/hi.json`: check results, Kin Verify, Pause, recovery steps, the
    disclosures, the bot's replies.
  - `android/app/src/main/java/app/phonesenses/Strings.kt` (`hi`): the app's own screens.
  - `docs/WHATSAPP_TEMPLATES.md`: the Hindi templates that will go to Meta.

  Check for plain words a 65-year-old would use, a respectful tone, and that Kin Verify's amber text never
  sounds like an accusation.
- [ ] **Real-phone test**, on at least one low-cost Android phone (Android 10 to 14; Android Go if
      possible) and one recent phone:
  - [ ] Onboarding: the SMS code arrives through the real provider (after DLT registration) and fills in
        by itself (SMS Retriever).
  - [ ] Check anything from WhatsApp's share sheet, with text and with a screenshot; Hindi screenshots
        read correctly (ML Kit Devanagari).
  - [ ] Kin Verify with a real family member on real WhatsApp, once the templates are approved.
  - [ ] The call warning on a real incoming call from an unsaved number. The call must ring normally and
        never be blocked.
  - [ ] **Protect me automatically:** a real WhatsApp call from an unsaved number starts the watch. This
        checks that WhatsApp marks its call notification with the `call` category. Repeat for Telegram
        and Signal if possible.
  - [ ] The payment-app warning when PhonePe, Google Pay or Paytm opens during the window.
  - [ ] Read aloud: Hindi and English voices, checked by ear.
  - [ ] Where the device key lives: the app logs `device key security level` in debug builds. Expect
        `tee` or `strongbox` on a real phone; the emulator reports `software`.

## Package names (Android)

The app watches for these payment apps during a watch window. `Watch.PAYMENT_APPS` (PhonePe, Google Pay,
Paytm, BHIM) are well known. These were written from memory and are marked `UNVERIFIED_PAYMENT_APPS` in
`android/app/src/main/java/app/phonesenses/Watch.kt`. A wrong name doesn't cause false warnings; it only
means that app is missed.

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

## Accounts and approvals

- [ ] **DLT registration** for Indian SMS: entity, sender ID and the sign-in template (`backend/README.md`).
- [ ] **WhatsApp templates** approved by Meta in English and Hindi (`docs/WHATSAPP_TEMPLATES.md`).
- [ ] **Play Console declarations:** the foreground service (`specialUse`), Usage access, notification
      access, and Data safety (`android/PLAY_POLICY_NOTES.md`).

## Builds

- [ ] **The R8-shrunk release build, tested end to end against an https backend.** On the emulator it was
      only smoke-tested: it starts, shows Hindi, and handles an unreachable server without crashing.
      Sign-in, Keystore signing and ML Kit have not been run in the shrunk build.
- [ ] A release signing key (upload key) kept outside the repo, and Play App Signing enabled.
