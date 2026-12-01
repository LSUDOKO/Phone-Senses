# Google Play policy notes

These notes explain how the Android app's design follows Google Play policy. Policy wording changes, so
re-check each item against the live Play Console forms before submitting. None of this has been reviewed by
Google yet.

## What the app does not use

| Not used | Why |
|---|---|
| `READ_SMS`, `RECEIVE_SMS` | SMS permissions are limited to default SMS apps and a few exceptions. The sign-in code arrives through the **SMS Retriever API**, which needs no permission. No feature reads the inbox. If one is ever added, it goes behind a flag that is off by default. |
| `READ_CALL_LOG`, `READ_CONTACTS` | Call-log access is limited to default dialer and assistant apps. **`CallScreeningService`** gets incoming calls from numbers *not* in contacts, without either permission. |
| Accessibility services | Not used to watch other apps. |
| `SYSTEM_ALERT_WINDOW` (overlays) | Nothing is drawn over UPI or banking apps. |
| `USE_FULL_SCREEN_INTENT` | Android 14 restricts it to calling and alarm apps. Warnings are high-priority heads-up notifications. |
| `QUERY_ALL_PACKAGES` | A `<queries>` list names the few payment apps instead. |

Every permission below is optional. If any is refused, the app still works fully: Check anything, Kin
Verify, Family and Recover need none of them.

## Permissions used

| Permission or role | Used for | If refused |
|---|---|---|
| `INTERNET` | Talking to the Phone Senses backend | Recover still shows offline steps and the "Call 1930" button |
| `POST_NOTIFICATIONS` (asked in Settings) | Call warnings and the payment-app warning | No warnings; everything else works |
| Call-screening role (`RoleManager.ROLE_CALL_SCREENING`, asked in Settings) | An offline warning when a number not in contacts calls. The call is **never** blocked, rejected or silenced | No call warnings |
| Usage access (`PACKAGE_USAGE_STATS`, special access the user turns on in Settings) | Only during a watch window: noticing that a payment app came to the front | No payment-app warning |
| `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_SPECIAL_USE` | The time-boxed watch window (below) | n/a (needs usage access first) |
| Notification access (`NotificationListenerService`, `BIND_NOTIFICATION_LISTENER_SERVICE`; special access the user turns on) | Optional **"Protect me automatically after calls"**, off by default (below) | Tap-to-start: the call warning's button, or opening the app, starts the watch |

## The foreground service: type `specialUse`

`WatchService` is a foreground service with `android:foregroundServiceType="specialUse"`. It is **not**
always on:

- **What starts it:** a risk trigger.
  - A "Check anything" result of danger or caution, with the app on screen.
  - A call from a number not in contacts. Android 12+ does not let the call-screening hook start a
    foreground service in the background (tested on API 35: `ForegroundServiceStartNotAllowedException`).
    So the call warning carries a **"Warn me before paying"** button, and opening the app during the window
    also starts it.
- **How long it runs:** the window lasts 30 minutes by default (15, 30 or 60 in Settings). The service
  stops itself when the window ends.
- **What it does:** it reads the usage events every 1.5 s. If a listed payment app comes to the front, it
  shows one heads-up notification per window, and tapping it opens the calm Pause screen. Nothing is sent
  anywhere.
- **Why no other type fits:**
  - `dataSync`, `mediaPlayback`, `location` and `phoneCall` do not describe it. `phoneCall` is for apps
    that run the call itself.
  - `shortService` stops after about 3 minutes, but a scam call plus the payment that follows usually takes
    longer.

**Subtype declared in the manifest (`PROPERTY_SPECIAL_USE_FGS_SUBTYPE`):**

> For a limited time after a suspected scam call or message, warns the user before they open a payment app so they can pause and call family first.

**Draft for the Play Console foreground-service declaration (special use):**

> Phone Senses protects people, often older users, from phone scams. A scammer typically keeps the victim on a call and pushes them to pay over UPI within minutes. When the user is called by a number that is not in their contacts, or checks a message that looks like a scam, the user can turn on a watch window of 15 to 60 minutes (default 30). During that window a foreground service, with a visible notification, uses Usage Access to notice when a payment app comes to the front. It then shows a notification that opens a calm "wait before you pay" screen with one button to call a family member. The service stops when the window ends and never runs otherwise. It reads no screen content and sends nothing off the device. The task must run promptly while the user is in another app, and lasts longer than the 3-minute limit of shortService.

**Demo video for review:** a call from an unknown number → the warning with its button → tap it → open a
payment app → the heads-up warning → the Pause screen. The emulator steps are in `android/README.md`.

## Notification access: "Protect me automatically after calls"

- **Off by default.** It is offered in two places:
  - in Settings,
  - on the Family screen, right after the invite is made. That's when a family organiser is usually
    setting up a parent's phone.
- **When turned on:** it opens Android's own notification-access page for Phone Senses ("Phone Senses:
  protect me after calls").
- **What it does with access:**
  - It starts the watch window automatically after a call from a number not in contacts (SIM calls,
    through the call screening).
  - It notices incoming WhatsApp, Telegram, Signal, Zoom, Meet, Teams, imo, Viber and Skype calls from
    unsaved numbers. Those apps show a saved contact's name and an unsaved caller's number.
  - The watch runs inside the listener, which Android keeps connected, so no background service start is
    needed. The visible "looking out for payment apps" note is still shown.
- **What it reads:** only notifications whose category is `call` or `missed_call`, and from those only the
  package name and the title. For every other notification, messages included, the code returns before
  reading anything. Nothing is stored or sent.
- **If refused or turned off later:** no errors. The app goes back to tap-to-start. It asks Android
  whether access is granted right now (`isNotificationListenerAccessGranted`), because on API 35 a revoked
  listener was not always told it was disconnected.
- **Tested on the emulator (API 35):**
  - With access, the app in the background (launcher on top, no foreground service), an unknown call
    started the watch: `call warning; watch: listener`. Opening a payment-app stand-in then showed the
    heads-up warning.
  - With access revoked: `call warning; watch: tap`, the warning carried its button, and there were 0
    crashes.
  - Full log in `AUTO_PROTECT_EVIDENCE.txt`.

**Draft for the Play Console (permissions declaration / store listing):**

> Phone Senses can optionally "protect you automatically after calls". If you turn this on, Phone Senses uses notification access only to notice incoming calls from numbers that are not saved in your contacts, including calls in WhatsApp and other calling apps. After such a call it watches for payment apps for 15 to 60 minutes (your choice) and shows a warning before you pay, so you can pause and call family first. It reads only call notifications (the caller's number or name shown in them), never message notifications, and it does not store or send anything. It is off by default, and you can turn it off at any time in Phone Senses or in Android settings; the app keeps working without it.

**Unverified:** whether WhatsApp and the other apps label their call notifications with the `call` or
`missed_call` category on real phones. If one doesn't, its calls are not noticed (no false warnings).
This is listed in `VERIFY_BEFORE_RELEASE.md`.

## Other Play forms to fill in

- **Data safety:** declare notification access as on-device only; nothing from it is collected.
- **Data safety, the rest:**
  - Collected: phone number, the user's optional name, family members' names and numbers (needed for Kin
    Verify).
  - Shared: Meta (WhatsApp) receives family members' numbers when a Kin Verify question is sent.
  - Message text sent to the server for checks is processed and not stored. Screenshot images never leave
    the phone.
  - Deletion: in the app (Settings → Delete my data) and by sending DELETE to the bot.
- **Usage access:** say in the store listing and the in-app setting what it is used for (the sentence
  above).
- **Target API:** the app targets API 35. Check Play's current target-API deadline before release.
