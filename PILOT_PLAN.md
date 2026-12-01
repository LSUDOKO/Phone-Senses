# Pilot plan: 10 to 20 families, Google Play internal testing

**Goal:** learn whether families actually set up and use Phone Senses, whether its answers are right often
enough to trust, and whether Kin Verify works between a parent and their children. This is a learning pilot,
not a launch. Phone Senses can be wrong; everyone in the pilot is told that it gives warnings, not
guarantees.

## Who to recruit

**A family** means one **parent** (the person protected) plus one or two **organisers** (adult children or
trusted relatives who set up the phone and answer "Is this really you?").

| Criterion | Why |
|---|---|
| The parent is 55 or older, uses an Android 10+ phone, and has used UPI or a banking app | The people scammers target, on phones the app supports |
| The parent uses WhatsApp; at least one organiser uses WhatsApp | Kin Verify and family invites run on WhatsApp |
| **At least half prefer Hindi** | The Hindi experience is half the product |
| **At least 4 low-cost phones** (around ₹8,000 to ₹12,000; Android Go if possible) and at least 4 recent phones | Real-phone behaviour: call screening, notification access, ML Kit speed |
| A mix of big cities and smaller towns | Different scam patterns and network quality |
| The parent consents for themselves | They must understand and agree, not only their children |

**Don't recruit:**
- Anyone in an active fraud situation right now. Help them call 1930 instead.
- Anyone who can't give their own consent.
- Anyone under 18.

**Where to find families:** your own network first, then resident welfare associations, senior-citizen groups
and community WhatsApp groups. No paid ads. Keep a simple list (family code, city, language, phone model);
don't put phone numbers in shared documents.

**Play internal testing:** collect the Google account email of each parent's phone and each organiser's phone,
add them to the internal testing list, and send the opt-in link with the setup guide.

## Before the first family

Everything in [`VERIFY_BEFORE_RELEASE.md`](VERIFY_BEFORE_RELEASE.md) marked "before the pilot", especially:
- Staging or production backend with real HTTPS.
- The real SMS provider and DLT.
- Approved WhatsApp templates.
- The privacy policy published with the blanks filled in.
- The Hindi review.
- The release build tested end to end.
- The free pilot hosting set up as in [`DEPLOY_FREE.md`](DEPLOY_FREE.md): Render, Neon, the keep-awake ping
  and weekly encrypted backups, with one restore tried.

Also prepare:
- [ ] A participant information sheet and consent form in English and Hindi: what's collected (link the privacy
      policy), that it's voluntary, that they can leave at any time, that Phone Senses can be wrong, and any
      thank-you gift.
- [ ] A separate, optional **story consent** (below).
- [ ] One pilot contact on WhatsApp with a promised response time, for example within 4 hours during the day.
- [ ] The setup guide: [`docs/pilot/SETUP_GUIDE.en.md`](docs/pilot/SETUP_GUIDE.en.md) and
      [`docs/pilot/SETUP_GUIDE.hi.md`](docs/pilot/SETUP_GUIDE.hi.md).

## Timeline (6 weeks)

| When | What |
|---|---|
| Week 0 | Recruit, consent, send invites. Offer a 15-minute setup call to anyone who wants help. Note how long setup took and where people got stuck. |
| Day 3 | Short check-in call: is it still installed? Are the protections on? Any confusion? |
| Day 14 | Check-in call (script below). |
| Day 30 | Check-in call; read the 30-day metrics. |
| Day 42 | Exit interview; ask whether they want to keep using it. Delete or keep data as each family chooses. |

## What to measure

### Counts from the backend

`uv run --group backend python -m backend.metrics --days 42` prints a report. It holds counts only: no message
text, notes or phone numbers. Definitions are in `backend/metrics.py`.

| Metric | What it tells us |
|---|---|
| Messages checked, by verdict, app vs WhatsApp helper | Is Check anything used, and through which door? |
| **Scams flagged** (danger + caution) | How often it raises a warning |
| **False alarms reported** ("Was this right? No" on danger or caution) and **possible misses** ("No" on safe) | How much to trust the answers, and which reasons misfire (`reasons_marked_wrong`) |
| **Kin Verify:** started, confirmed, denied, no answer | Do families use it, and do children answer? |
| Optional protections turned on (call warnings, payment warnings, auto-protect) | Do people accept the permissions? |
| **7-day and 30-day retention** | Do people keep using it? |

### What people tell us (check-in calls)

Script for days 14 and 30. Ask the parent, and separately the organiser:

1. In the last two weeks, did you get a call or message you weren't sure about? What did you do?
2. Did you use Phone Senses then? What did it say? Was it right?
3. Was anything confusing or frightening? Any screen you didn't understand?
4. Organiser: did you get "Is this really you?" on WhatsApp? Was it clear? How quickly did you answer?
5. Would you tell a friend about it? Why or why not?

Write down the answers, not names. Record a call only with explicit permission.

## What counts as success

These are proposals. **Agree on them before the pilot starts** and don't move them afterwards.

| Area | Success | Learn more if |
|---|---|---|
| Setup | ≥ 80% of families finish setup with the guide alone, in under 15 minutes | Any step trips more than 3 families |
| Use | ≥ 60% of parents check at least one message in the first 2 weeks | Most checks come only from organisers |
| Trust | False alarms are ≤ 10% of the danger/caution verdicts that got feedback | Any single reason causes most false alarms |
| Kin Verify | Families who try it say it was clear. **Zero** cases where someone was shown red without an explicit "no" | Children often don't answer within 30 minutes |
| Retention | 30-day retention ≥ 50% | People turn protections off. Ask why. |
| Safety | No case where following Phone Senses' advice made things worse | Any such case: stop and review at once |

Not a success criterion: "scams stopped" or "money saved". We can't know those reliably. Never estimate them.
Report only what families tell us, with their consent.

## Collecting stories (for investors and the website)

- **Separate, optional consent.** A family can be in the pilot without sharing a story. The story consent says
  exactly where the story could appear (pitch deck, website, press) and that it can be withdrawn later.
- **Anonymous by default:** a changed first name, city and age range. Use real names or photos only with
  explicit written consent for that use.
- **The family checks their quote** before it's used, in the language they told it.
- **Never use their messages or screenshots** unless they agree and every personal detail is removed.
- **No invented or rounded-up numbers.** Mention an amount only if the family states it and agrees to it
  being shared. Don't write "saved ₹X" for a scam they would have spotted anyway.
- **Keep a log:** story id, consent date, what was approved, where it was used.

## Support and incidents

- **Someone lost money:** help them at once (1930, their bank, cybercrime.gov.in). This comes first; the pilot
  can wait. Afterwards, with consent, note whether Phone Senses was involved and what it said.
- **A wrong red** (someone accused without an explicit "no"), or a crash loop: pause new sign-ups, fix, and
  tell the affected families.
- **Someone wants to leave:** Settings → Delete my data, then uninstall. Confirm with them that it's done.

## Crash reporting (decided: Play Console only)

The app has no crash-reporting SDK. During the pilot, crashes come from **Play Console → Android vitals**,
which shows crashes and ANRs for testers who share usage and diagnostics with Google, with no code and no
extra data collection. During check-in calls, also ask "Did the app ever close by itself?", because vitals
only cover testers who opted in.

## Costs to confirm before starting

- **Hosting: ₹0.** Render's free web service and Neon's free Postgres, both in Singapore, plus GitHub Actions
  for the keep-awake ping and backups. Moving to a paid India server later: [`MOVE_TO_PAID.md`](MOVE_TO_PAID.md).
- **SMS:** DLT registration and the per-SMS cost from the chosen provider.
- **WhatsApp:** Meta charges per business-initiated template. Check current India rates.
- **Any thank-you gift for families.**
