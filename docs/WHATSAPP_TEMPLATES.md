# WhatsApp message templates

> **Status: NEEDS META APPROVAL.** None of these templates has been submitted yet. Until Meta approves them,
> the bot can only reply inside the 24-hour window after someone writes to it, and Kin Verify cannot
> reach a family member.

WhatsApp allows a business to start a conversation only with a template Meta has approved. Replies within
24 hours of the person's last message are free-form. These are the only messages Phone Senses starts
itself. Everything else is a reply.

**Rule behind every template:** the bot writes first only to someone who opted in. A family member opts in
by sending the `JOIN` message from their invite link. Nobody gets a cold message.

Language codes are `en` and `hi`. Variables are written `{{1}}`. Names match the code in `backend/flows.py`.

---

## 1. `kin_verify_request`: ask a family member "is this really you?"

- **Category:** Utility.
- **Sent to:** a family member who accepted the invite (`status = active`).
- **When:** the user taps Kin Verify in the app, or sends `VERIFY <name>` to the bot.
- **Buttons:** two quick replies. The code fills each button's payload when sending (`KV:<id>:YES:<code>`,
  `KV:<id>:NO`). The person never types or sees the code.

| | English (`en`) | Hindi (`hi`) |
|---|---|---|
| Body | Phone Senses check: someone contacted {{1}} saying they are you. Is it really you? | Phone Senses जाँच: किसी ने {{1}} से संपर्क करके कहा कि वह आप हैं। क्या यह सच में आप हैं? |
| Footer | Reply STOP to stop these messages. | ये मैसेज बंद करने के लिए STOP लिखें। |
| Button 1 | Yes, it's me | हाँ, मैं ही हूँ |
| Button 2 | No, it's not me | नहीं, यह मैं नहीं हूँ |

- `{{1}}` is what the family calls the user ("Mummy"), set in the app; otherwise their number.
- **Sample for review:** {{1}} = "Mummy".
- **What the answers do:**
  - Only button 2 (an explicit "No, it's not me") turns the user's screen red.
  - No answer, or an unclear reply, stays amber.
  - Button 1 is green only when its payload carries the right code.

## 2. Family invite: no template, on purpose

You asked for a family-invite template. Sending an invite *from the bot* would be a cold message to someone
who has not opted in, which rule 6 of the brief forbids. So the invite works like this:

1. The user's app (or the bot, after `FAMILY <name> <number>`) gives the user a message to forward **from
   their own WhatsApp**:

   | English | Hindi |
   |---|---|
   | I've added you as my family on Phone Senses. If someone calls me saying they are you, you'll get a WhatsApp asking "Is this really you?". You'll never see my private messages. To accept, open this link and press send: `https://wa.me/<bot>?text=JOIN%20<code>` | मैंने आपको Phone Senses पर अपने परिवार में जोड़ा है। अगर कोई मुझे फ़ोन करके कहे कि वह आप हैं, तो आपको WhatsApp पर पूछा जाएगा "क्या यह सच में आप हैं?"। आप मेरे निजी मैसेज कभी नहीं देखेंगे। मंज़ूर करने के लिए यह लिंक खोलें और भेजें दबाएं: `https://wa.me/<bot>?text=JOIN%20<code>` |

2. The family member taps the link and sends `JOIN <code>`. That is the opt-in. It must come from the
   invited number; a forwarded invite opened by someone else is refused.
3. The bot's confirmation is a reply inside the 24-hour window, so it needs no template.

If you still want an approved template for the invite, it would only be sent as a reply to the member's
own `JOIN`. That is already allowed free-form, so a template adds nothing.

## 3. `verification_confirmed` and `verification_denied`: tell the user the answer

- **Category:** Utility.
- **Sent to:** the user who asked, only when they use the bot and the answer arrives more than 24 hours
  after they last wrote to it. Inside the window, the same words go as a normal reply.
- **Amber has no template, on purpose.** Silence is never sent as a result, so nobody gets a message that
  could read as "your son is a scammer".

| Template | English (`en`) | Hindi (`hi`) |
|---|---|---|
| `verification_confirmed` | Phone Senses: {{1}} confirmed it's really them. | Phone Senses: {{1}} ने पुष्टि की है कि यह सच में वही हैं। |
| `verification_denied` | Phone Senses: {{1}} says this is NOT them. Do not pay. | Phone Senses: {{1}} ने बताया है कि यह वे नहीं हैं। पैसे न भेजें। |

- `{{1}}` is the family member's name as the user saved it.
- **Sample for review:** {{1}} = "Raju".

---

## Before submitting

- [ ] A business account verified with Meta, and a display name approved for the bot's number.
- [ ] Submit each template in English and in Hindi, with the sample values above.
- [ ] Unverified: whether Meta classes `kin_verify_request` as Utility or Authentication. It contains no
      code the person types, so Utility is expected, but Meta decides at review.
- [ ] After approval, test a real send to a test number before switching `WHATSAPP_TRANSPORT=cloud`.
