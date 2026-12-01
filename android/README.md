# Phone Senses for Android

This is a Kotlin and Jetpack Compose app for people who are not "tech people": big text, Hindi or English, and one
clear action per screen.

- **Check a message:** paste the text, share it from any app, or pick a screenshot. Screenshots are read on
  the phone with ML Kit (Latin and Devanagari), and only the text goes to the server.
- **Is it really them?** (Kin Verify) asks a family member on WhatsApp. The screen stays amber until they
  answer, and turns red only if they say "No, it's not me".
- **My family:** the user sends the invite from their own WhatsApp; family members join by sending one
  message.
- **Money was taken:** a "Call 1930" button, plus the India recovery steps. These work offline.
- **Optional protection:**
  - A warning when a number not in contacts calls. The call is never blocked.
  - After that call or a risky check, a 30-minute window that warns before a payment app opens. By
    default the call warning has a "Warn me before paying" button that starts it.
  - **Protect me automatically after calls** (off by default; offered in Settings and while setting up
    family). With notification access, the window starts by itself after an unknown call, including
    WhatsApp and other app calls from unsaved numbers. Tested from the background on the emulator; see
    `AUTO_PROTECT_EVIDENCE.txt`.
  - Reading everything aloud in Hindi or English.

Sign-in is a phone number and an SMS code, read with the SMS Retriever API (no SMS permission). See
`PLAY_POLICY_NOTES.md` for every permission and why.

## Look

The brand comes from `brand/banner.svg` and `brand/mark.svg`:
- The chrome mark and the "Phone Senses" wordmark (Archivo ExtraBold, subset to those letters,
  SIL Open Font License) sit on near-black `#050507` with an electric-blue `#1F2BFF` halo.
  They appear in the launcher icon, the splash screen and the header of the first and Home screens.
- Pages are off-white `#F1F1EE` with near-black text.
- Electric blue is used for buttons only, never for a verdict. Red, amber and green keep their meaning.

## Build and run on the emulator

You need JDK 17, the Android SDK (platform 35) and an emulator image with Google Play services
(`google_apis`).

```bash
# 1. the backend, from the repo root (dev mode: sign-in codes come back to the app, WhatsApp is mocked)
SERVER_KEY=$(python -c "import secrets;print(secrets.token_hex(32))") WHATSAPP_APP_SECRET=dev-webhook-secret \
WHATSAPP_BOT_NUMBER=919000000000 uv run --group backend uvicorn backend.main:app --port 8000

# 2. the app (the emulator reaches the host at 10.0.2.2:8000)
cd android
export JAVA_HOME=~/sdks/jdk-17.0.20.1+1 ANDROID_HOME=~/Android/Sdk
./gradlew :app:installDebug
```

Release builds refuse plain `http`. Set `-Pphonesenses.backendUrl=https://…`.

## Tests

```bash
./gradlew :app:testDebugUnitTest                      # JVM: request signing matches the backend, strings, rules
./gradlew :app:connectedDebugAndroidTest -Pphonesenses.webhookSecret=dev-webhook-secret
```

The UI tests run on the emulator:
- The Pause screen in English and in Hindi.
- One end-to-end run against the dev backend: onboarding → Check anything → family invite (the test plays
  the son on WhatsApp through the signed webhook) → Kin Verify amber, then red after his "No, it's not me".

Without the backend or the secret, the end-to-end test is skipped, not failed.

### Trying things by hand on the emulator

- **SMS autofill:** debug builds log the app's SMS Retriever hash (`adb logcat -s PhoneSenses`). Set it as
  the backend's `ANDROID_APP_HASH`. Then, on the code screen:
  `adb emu sms send 5550001234 "123456 is your Phone Senses code. <hash>"`.
- **Call warning:** grant the role with
  `adb shell cmd role add-role-holder android.app.role.CALL_SCREENING app.phonesenses`, then
  `adb emu gsm call +447700900123`.
- **Payment-app warning without a UPI app:** build with `-Pphonesenses.testPaymentApp=com.android.chrome`
  (debug builds only; empty by default). Turn on usage access, tap "Warn me before paying" on a call
  warning, then open Chrome.

## Security and size

- **The device secret is a non-exportable HMAC key in Android Keystore:** StrongBox where the phone has
  it, otherwise its trusted environment. Requests are signed inside Keystore, and the secret is never in
  app storage. Secrets saved by earlier builds move there on first use (`KeystoreTest`).
- **The Gradle wrapper jar matches Gradle 8.7's official checksum,** and `distributionSha256Sum` pins the
  Gradle download.
- **Release builds use R8 (code and resource shrinking) as an App Bundle:**

  ```bash
  ./gradlew :app:bundleRelease -Pphonesenses.backendUrl=https://your-backend
  ```

  Download size per phone, estimated by bundletool 1.17.2 `get-size total` (the debug APK is 65 MB):

  | Phone CPU | Download size |
  |---|---|
  | arm64-v8a (most phones since about 2017) | 7.44 to 7.46 MB |
  | armeabi-v7a (older and low-cost 32-bit phones) | 6.55 to 6.56 MB |
  | x86_64 / x86 (emulators, a few tablets) | 7.50 to 7.65 MB |

## Known limits

Before release, see `../VERIFY_BEFORE_RELEASE.md`: unverified bank package names, the Hindi review, and
the real-phone test.
- Read-aloud uses the phone's text-to-speech. A phone without a Hindi voice stays silent rather than read
  Hindi in an English voice. On the emulator, speech was not checked by ear.
