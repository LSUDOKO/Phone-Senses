# Google Play Data Safety form: draft answers

**Draft for the pilot (Play internal testing).** These answers match what the code does as of commit
`e9a7ad5` and later, and the privacy policy draft in `site/privacy.html`. Re-check them whenever the app or
the backend changes what it sends. Rows marked **DECIDE** are judgment calls for the owner, or for a lawyer.

Google's form asks, for each data type: is it **collected** (sent off the device), is it **shared**
(transferred to a third party), is it **processed ephemerally**, is it **required or optional**, and for
**which purposes**.

## Overview questions

| Question | Answer | Why |
|---|---|---|
| Does the app collect or share any of the required user data types? | **Yes** | Phone number, names, and so on (below) |
| Is all user data collected by the app encrypted in transit? | **Yes** | Release builds refuse plain http (`Api.kt`); the backend is served over HTTPS |
| Do you provide a way for users to request that their data be deleted? | **Yes** | In the app: Settings → Delete my data (`DELETE /v1/me`). On WhatsApp: send DELETE. The web deletion URL is DECIDE: Play also asks for a page outside the app, which could be the privacy page plus an email address. |
| Has the app been independently security reviewed? | **No** | |

## Data types

| Play data type | Collected? | Shared? | Ephemeral? | Required? | Purposes | What exactly |
|---|---|---|---|---|---|---|
| **Personal info → Phone number** | Yes | **DECIDE**: see "Meta" below | No | Required | Account management; App functionality | The user's own number, for sign-in. |
| **Personal info → Name** | Yes | **DECIDE** (Meta) | No | Optional | App functionality | "What does your family call you?", shown in Kin Verify questions. |
| **Personal info → Other info** | Yes | **DECIDE** (Meta) | No | Optional | App functionality | Family members' names and numbers that the user types in. The app does **not** read the phone's contacts. **DECIDE:** some apps declare this under "Contacts" instead. Ask Play support or a lawyer which fits typed-in numbers of other people. |
| **Messages → Other in-app messages** | Yes | No | **Yes** | Optional | App functionality | Text the user pastes or shares to "Check a message", and text read on the phone from a screenshot. The server checks it and forgets it (nothing stored, nothing logged). |
| **Messages → SMS or MMS** | **No** | No | | | | No SMS permission. SMS Retriever gives the app only our own sign-in SMS. |
| **Photos and videos → Photos** | **No** | No | | | | Screenshots are read on the phone with ML Kit; only the text leaves the phone. (WhatsApp-bot users send screenshots through WhatsApp, which is outside the app.) |
| **App activity → App interactions** | Yes | No | No | Optional (sent automatically, can't be turned off yet; **DECIDE** whether to add an off switch for the pilot) | Analytics | When the user last used the app, and which optional protections are on (on/off). Daily totals are anonymous. |
| **App activity → Other user-generated content** | Yes | No | No | Optional | Analytics; App functionality | "Was this right?" answers: verdict, reason codes, optional note. Deleted after 24 hours. |
| **App info and performance → Crash logs** | **No** (today) | No | | | | There is no crash-reporting SDK in the app. Play Console's Android vitals come from Google, for users who opted in with Google. If a crash reporter is added, update this row. |
| **App info and performance → Diagnostics** | No | No | | | | |
| **Device or other IDs** | Yes | No | No | Required | Account management; Fraud prevention, security, and compliance | A random per-install device id that the server uses to check request signatures. It is not an Android or advertising id. |
| **Location** | No | | | | | Not used by the app. (The separate Hermes plugin can read location, but that is not this app.) |
| **Contacts** | No (see DECIDE above) | | | | | The app never reads the phone's contacts. |
| **Calendar, Health, Financial info, Web browsing, Audio, Files** | No | | | | | |

### On-device only (not declared as collected)

Play doesn't count data that is processed only on the device and never sent:
- Call screening: the incoming number is used on the phone to show a warning.
- Usage access: noticing that a payment app came to the front.
- Notification access: reading call notifications, if "Protect me automatically" is turned on.
- ML Kit OCR.

Only the on/off flags of these protections are sent ("App interactions" above).

## Sharing: Meta (WhatsApp)

To ask a family member "Is this really you?", the backend sends a WhatsApp template to the family member's
number, with the user's chosen name. Play does **not** count it as "sharing" when data goes to a **service
provider** that processes it on your behalf under your instructions. Whether Meta's WhatsApp Cloud API counts
as such a service provider here is **DECIDE**.
- **Conservative answer:** declare Phone number, Name and Other info as **shared**, for **App functionality**.
- **Otherwise:** keep them "not shared", and say in the privacy policy that WhatsApp carries the messages,
  which it already does.

Data also goes to the SMS provider (the user's number and the code) and to the hosting provider. Both are
service providers, so this is not sharing.

## Before submitting

- [ ] The privacy policy is published at a public URL with the yellow `[TO FILL]` parts completed. Play needs
      the URL.
- [ ] The DECIDE rows are answered.
- [ ] The answers are re-checked against the release build that is submitted. The R8 release has not yet been
      tested end to end; see `VERIFY_BEFORE_RELEASE.md`.
