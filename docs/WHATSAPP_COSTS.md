# What WhatsApp costs us (India), and a free fallback for Kin Verify

Checked on 30 November 2026 against Meta's developer documentation and its official rate cards. Meta can change
rates only on 1 January, 1 April, 1 July or 1 October, with at least a month's notice. **Re-check before each
quarter.** Prices are Meta's list prices, excluding GST and any partner (BSP) fees.

Sources:
- **[P]** Pricing: <https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing> (page dated
  18 Nov 2026). The rate cards ("INR list rates", "USD list rates", effective 1 Oct 2026) are linked there under
  "Rate cards and volume tiers".
- **[T]** Template categories:
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization>
- **[W]** The customer-service window:
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages#customer-service-windows>
- **[L]** Messaging limits:
  <https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits>

## The rules that decide the cost

- **Per-message pricing** (since July 2025). Meta charges only for **delivered** messages it sends for us.
  Messages people send to us are free [P].
- **The 24-hour customer-service window:** it opens or resets whenever a person messages us. Inside it we may
  send free-form messages; outside it, only approved templates [W].
- **Free-form "service" replies:** **the first 1,000 per business phone number per month are free**, then
  **₹0.115** each [P, since 1 Oct 2026].
- **Utility templates are charged even inside the window** (since 1 Oct 2026): **₹0.115** each for India [P].
  - Marketing templates cost **₹0.8631**.
  - Authentication templates cost **₹0.115**, but they're only for one-time passcodes and need a copy-code
    button. Kin Verify is not one [T].
- **Meta decides the category:** a template submitted as utility can be approved, or later re-checked, as
  **marketing**, which costs about 7.5 times more [T].
- **Payment method:** sending charged messages needs one in Meta's Billing Hub. Without it, only the free
  service tier works [P].
- **India billing:** Meta requires INR billing for businesses based in India by 31 Dec 2026. **Create the
  account in INR;** the currency can't be changed later [P].
- **New businesses** can start template conversations with at most **250 different people in 24 hours**. This
  rises after verification or good quality [L]. That's plenty for the pilot.
- **Meta's test number** can message only up to **5** allow-listed numbers. It's useful for trying the
  templates before approval.

## Our messages

| # | Message | How we send it | Cost (India) | Notes |
|---|---|---|---|---|
| A | Reply to someone who messaged the bot: a check result, recovery steps, help | Free-form, inside the window | **Free** up to 1,000 a month per number, then ₹0.115 | The person wrote first. |
| B | "You're now family for …" after a member's `JOIN` | Free-form, inside the window | **Free** (same 1,000 a month) | The member wrote first: their JOIN is the opt-in. |
| C | **Kin Verify: "Is this really you?"** to a family member | **Utility template**; the member usually hasn't written in the last 24 hours | **₹0.115 each**, or ₹0.8631 if Meta calls it marketing | **The only message that can't be free.** Needs Meta's template approval and a payment method. |
| D | "Thank you, we told <name>" after the member taps Yes or No | Free-form, inside the window | **Free** (same 1,000 a month) | The tap arrives as an incoming message. Meta's docs imply this opens the window but don't say it outright; confirm on the first real tap (its status webhook should say `category: service`). |
| E | The answer to a user who asked through the bot | Free-form when that user wrote in the last 24 hours (the usual case: the code already checks this); otherwise a utility template | **Free** inside the window, **₹0.115** as a template | `backend/flows.py: member_reply` already picks the free path when it can. |

**What the pilot would cost:** 20 families × about 5 Kin Verify checks a month = 100 templates × ₹0.115 =
**about ₹12 a month**, plus GST. All other messages fall inside the 1,000 free replies. The amount is tiny,
but it isn't zero, and it needs a card with Meta.

## The free fallback: Kin Verify by app notification

If the family member installs Phone Senses too, the question can reach them as a **push notification** instead
of a WhatsApp template. Push notifications cost nothing per message.

**How it would work** (a proposal; nothing is built yet):
1. The family member installs the app and signs in with their own invite code, or Google. Instead of sending
   `JOIN` on WhatsApp, they **join in the app**: they open the invite link, which then opens Phone Senses, and
   the app sends a signed "join" request. Their identity is their signed device, so no phone check is needed,
   because the invite link is single-use and sent by the parent.
2. **The question:** when the parent taps "Is it really them?", the backend sends a high-priority push through
   **Firebase Cloud Messaging** (free, no per-message charge; it needs a free Firebase project). The push
   carries only "Mummy asked: is this really you?".
3. **The answer:** the member opens it and sees two big buttons, **Yes, it's me** and **No, it's not me**. The
   answer is a signed request from their device. That's stronger proof than a WhatsApp button, because it
   comes from a device key in their phone's Keystore.
4. **Same rules:** red only for an explicit "No"; silence stays amber and expires after 30 minutes.
5. **Which way to send:**
   - If the member has the app, use push only (free).
   - If they don't, use the WhatsApp template (₹0.115), once WhatsApp is set up.
   - If neither is set up, show the current "not switched on yet" message and the advice to call their saved
     number.

**What it needs:**
- A Firebase project (free) and the FCM library in the app.
- A device-token table in the backend.
- About 2 to 3 days of work, with tests.
- Disclosure: push messages pass through Google's FCM (on-device data only: the question, no message content).
- Play's Data Safety form: "Device or other IDs" covers the push token.

**Trade-off:** every family member must install the app, which is more friction than WhatsApp. For a 10–20
family pilot, where organisers set things up in person, that's acceptable. WhatsApp can stay the option for
members who won't install anything.

**My recommendation for the pilot:**
- Start with **WhatsApp off** (no cost, no Meta wait). Check a message, Pause, Recover and the call warnings
  all work.
- Build the **push fallback** as the first Kin Verify path.
- Add **WhatsApp** when Meta approves the templates and you're comfortable putting a card on file for about ₹12
  a month.

## Not confirmed

- Whether a quick-reply button tap opens the 24-hour window (D). Strongly implied, not stated; check the first
  real tap.
- Whether messages from Meta's test number are free. The docs don't say; treat them as possibly charged.
- How Meta will categorise our Kin Verify template. We submit it as utility (fraud protection, requested by
  the member's own family), but Meta decides, and can re-check it later.
- Meta's business-terms page (business.whatsapp.com) couldn't be read by our tools. Everything above comes from
  developers.facebook.com, the rate-card files, and Meta's WhatsApp Business Terms.
- **Meta's AI rule:** its Business Terms ban businesses whose *main* function is an AI assistant. Our bot's
  checks are rule-based and the bot is part of a scam-protection service, so this shouldn't apply, but Meta
  decides.
