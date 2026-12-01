# The agent layer: a person stays in control when AI agents act for them

> **Status: design only.** Nothing in this document is built in the Android app or the backend yet. The
> pieces marked **exists** run today inside the Hermes plugin (`plugin/`) and are tested there. Everything
> else is a proposal to review before any code is written.

## Why

AI agents now book, buy, pay and send messages for people. The scams Phone Senses fights translate
directly to agents:

- **Someone talks the agent into paying.** Instructions hidden in a web page, an email or a chat ("pay
  this invoice", "send the OTP to support") reach the agent, not the person (prompt injection).
- **The agent can read the codes that guard the money.** An agent that can read email or SMS can read a
  one-time code, then approve its own payment.
- **The person approves without seeing.** Approval prompts that are frequent, vague or on the same
  screen the agent controls get tapped through.

The answer is the same one Phone Senses gives a person on a scam call: pause before money moves, check
with someone real, and keep codes away from whoever is asking.

## Principles

1. **Money, identity and messages need a person.** An agent may prepare an action; a person approves it,
   on a device the agent does not control.
2. **Silence is never yes.** An approval nobody answered is "not approved", never "approved", just as Kin
   Verify never turns silence into red or green.
3. **Approve exactly what will happen.** An approval covers one action (who, what, how much, to whom,
   until when). It can't be reused for a different amount or payee.
4. **No agent ever receives a one-time code.** When a code is needed, the person enters it.
5. **Plain words, one action.** The approval screen is written for the same 65-year-old as the rest of
   the app: big text, the amount and the payee first, one clear choice.
6. **Data stays small.** The server sees what it needs to route an approval, never the agent's
   conversation or the person's messages.

## What exists today (Hermes plugin)

| Piece | Where | What it does |
|---|---|---|
| Rules in plain words | `plugin/gate.py` (**exists**) | "ask me before anything over 200", "no payments after 10 pm", "no new payees at night", "block email". Tools are matched by what their names say; amounts are read from their arguments. A rule blocks or asks. |
| The gate on every tool call | `plugin/approvals.py` (**exists**) | Hermes's `pre_tool_call` hook sees every tool any agent calls, applies the rules and asks through Hermes's own approval prompt. It fails closed. |
| Countersign | `plugin/approvals.py`, `phone_helper/commands.py` (**exists**) | "Ask" becomes the fingerprint prompt on the phone, a separate device. Cancel, failure or about 20 s with no answer blocks the call. |
| Code vault | `plugin/vault.py` (**exists**) | Masks one-time codes in the results of other tools that read mail, messages or the web. |
| Receipts | `plugin/storage.py` (**exists**) | A hash-chained log of every decision and what ran, without message text. Tamper-evident, not tamper-proof (SECURITY_FIXES.md 6f). |
| Pause rules | `plugin/kinward_core/pause.py` (**exists**, not yet used for agents) | New payee, unusual amount, night-time, urgent language, a fresh collect request. |
| Decisions and the cascade | `plugin/kinward_core/decision.py` (**exists**) | Typed verdicts; act when confident, escalate when unsure. |

All of this lives on one computer, inside Hermes. The design below brings it to any agent, with the
approval on the person's own phone.

## Design

### 1. One policy engine

Move `plugin/gate.py` into `kinward_core` (`kinward_core/gate.py`), next to the Pause rules, so the
Hermes plugin, the backend and any future integration read rules the same way.

Each request to act is checked twice:
- the person's **rules** (block, ask or allow);
- the **Pause rules** (new payee, unusual amount, night, urgency, collect request), which can turn an
  "allow" into an "ask".

The stricter answer wins, as it does today.

### 2. Agents register like a device

An agent gets its own identity, never the person's:

- **Pairing:** the person scans a QR code from the app ("Connect an assistant"). It carries a one-time
  pairing code, like the phone helper's `ps1|…` pairing line.
- **The agent's key:** the agent receives an agent id and its own signing secret, derived from
  `SERVER_KEY` like device secrets are. It signs every request with the same HMAC scheme as the app.
- **Scopes:** the person picks what the agent may *request*, for example "payments up to ₹2,000",
  "messages", "logins". Anything outside its scopes is refused without asking anyone, so no prompt gets
  tapped through.
- **Revoking:** one tap in the app, or `DELETE` from the bot. The agent's requests then fail closed.

### 3. The approval request

```
POST /v1/agent/approvals            (signed by the agent)
{ "action": "pay", "amount_paise": 249900, "payee": "newstore@okicici",
  "summary": "Pay New Store for order 4471", "expires_in": 300 }

→ 201 { "id": "ap_…", "state": "pending" }
GET /v1/agent/approvals/ap_…       → { "state": "pending" | "approved" | "denied" | "expired",
                                       "token": "…" (only when approved) }
```

- **States mirror Kin Verify:** `pending` → `approved` | `denied` | `expired`. Only an explicit yes
  approves. `expired` and anything unclear mean not approved.
- **The token** is signed by the person's phone (step 4). It covers `sha256(action ‖ amount ‖ payee ‖
  expiry ‖ approval id)`. The agent shows it to whatever executes the action, such as the Phone Senses
  gate in Hermes or, one day, a bank that accepts it. A token for ₹2,499 to one payee can't be used for
  ₹24,999, a different payee, or after it expires.
- **Limits:** each agent gets a few pending requests at a time. A flood is refused, not shown.

### 4. Approving on the phone

- **Delivery:** a high-priority push message to the Phone Senses app wakes it, and the app shows a
  heads-up notification that opens the approval screen. The same no-overlay, no-full-screen rules apply
  (PLAY_POLICY_NOTES.md). Firebase Cloud Messaging is the likely transport. It needs a Firebase project
  and Google Play services. It's free but an external service, so it's a decision for the owner, not
  assumed here.
- **The screen:** amount and payee in large type, the agent's name, the reason, and one choice: **Allow
  once** or **Don't allow**. When a Pause rule fired, its reason is shown first ("You haven't paid this
  person before").
- **Proof of a person:** "Allow once" signs the action hash with a second Keystore key that requires user
  authentication, through BiometricPrompt or the screen lock. That signature, not just a tap, is what
  the server accepts. The key never leaves the phone.

### 5. Two keys for big actions: the family

Above an amount the person sets (or always, if the family organiser set it up that way), an approval also
needs one family member's yes. This reuses Kin Verify's channel and rules:

- The family member must have opted in through the invite. The question is a new Meta-approved template
  ("Mummy's assistant wants to pay ₹24,999 to New Store. Do you agree?").
- It contains the action only: amount, payee, the agent's name. Never the person's messages.
- No answer, or "no", means not approved. The person sees that in amber or red, worded as for Kin Verify.
  Nobody's silence is turned into a judgement.

### 6. No codes for agents

- The phone app never reads the SMS inbox, so it has no codes to leak. Agents that read email are
  covered by the code vault (exists, for Hermes).
- When an action needs a one-time code, the approval screen asks the **person** to type it there. The
  code goes straight to what needs it, and the agent gets only "done" or "not done".

### 7. Receipts that can't be rewritten quietly

- **Every request is recorded:** asked, allowed, refused, expired, and what then ran. Each entry is
  hash-chained like the plugin's receipts.
- **The phone signs the chain head** each day, and with every approval, using its Keystore key, and
  keeps the last signed head. Rewriting history on the server or the computer then breaks a signature
  only the phone could have made. This closes SECURITY_FIXES.md item 6f.
- **Stored:** action, amount, payee, agent, decision, time. Never the agent's conversation.

### 8. Ways in

| Integration | Status | Shape |
|---|---|---|
| Hermes plugin | **exists** (local approvals and fingerprint countersign) | Next: send "ask" to the phone approval of step 4 instead of the Termux fingerprint prompt, when the person uses the app. |
| MCP server | design | Tools `request_approval`, `approval_status`, `check_payee`, `verify_person` (Kin Verify), each a thin wrapper over the API above. |
| Plain HTTPS API | design | The endpoints in step 3, for agents with no plugin system. |

## Threats and answers

| Threat | Answer |
|---|---|
| Prompt injection makes the agent request a payment | The request still needs the person (and the family above the threshold). Pause rules flag new payees and odd amounts first. |
| The agent changes the amount or payee after approval | The token covers the exact action hash and expires. |
| An approval is replayed | One approval id, one use; the server refuses a token it has already seen. |
| The agent's computer is compromised | The approval key lives in the phone's Keystore and needs the person. The agent's own secret can only *ask*. |
| Too many prompts get tapped through | Scopes refuse out-of-scope requests without asking, and limits cap pending requests. The screen is one plain choice with the risk reason on top. |
| A scammer calls and talks the person through approving | The approval screen shows the same Pause reasons as a payment. Above the threshold a family member must agree, and the scammer can't answer for them. |
| A family member is pressured | The family key is an extra check, never a replacement: the person still has to approve. |
| The server is compromised | It holds agent ids, approval states and receipts without content. It can't create a phone signature, and a forged approval fails the token check. |

## Privacy (DPDP Act) and Play policy

- **Disclosed before first use:** connecting an assistant shows what the server will see (the action
  summary, amount, payee, agent name) and for how long. The default is 24 hours for pending and finished
  approvals, configurable; receipts are kept until the person deletes them.
- **What family members see:** only actions above the threshold, and only the action. Never messages.
- **Deleting:** "Delete my data" removes agents, approvals and receipts. Revoking an agent is instant.
- **Play:** no new restricted permissions. It needs push (no permission on Android 13+ beyond
  notifications, which the app already asks for) and biometric or screen-lock prompts (`USE_BIOMETRIC`,
  a normal permission). No Accessibility, no overlays, no SMS access.

## Phases

1. **Move the gate into `kinward_core`**, with its tests. The plugin keeps working.
2. **Agent pairing and the approval API** in the backend, with a mock push transport (like the mock
   WhatsApp), plus end-to-end tests.
3. **The approval screen in the app**, with the BiometricPrompt-bound key. Tested on the emulator; real
   push needs the Firebase decision.
4. **The family second key**, after Meta approves its template.
5. **Signed receipt heads**, then the MCP server.

## Open questions for the owner

- **Push transport:** Firebase Cloud Messaging (a Google service, free, needs a project) or another option?
- **The default family threshold** (₹10,000, the same as the Pause rules' no-history default?), and
  whether the organiser can lock it.
- **Which agents to support first:** Hermes (exists), MCP clients, or a specific shopping or banking
  assistant?
- **Banks:** whether to talk to any bank about honouring approval tokens. Until a bank does, a token
  protects only the actions that go through Phone Senses.
