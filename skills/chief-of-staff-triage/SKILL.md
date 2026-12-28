---
name: chief-of-staff-triage
description: Triage incoming notifications for an owner into P0 call, P1 text, P2 digest, or P3 log, and escalate only what the owner must handle.
---

# Chief of staff triage

Use this skill when an item arrives from email, chat, a teammate, or a scheduled check, and someone has to decide whether the owner needs to hear about it now.

## Rubric

Assign exactly one tier.

- **P0 CALL.** The owner must decide or act within about an hour, the item blocks work, money or security is at risk, or the deadline is today.
- **P1 TEXT.** The owner needs to handle it today, but not within the hour.
- **P2 DIGEST.** Useful, but no action is required today. Batch it into the digest at 8 AM and 6 PM local time.
- **P3 LOG.** Record only. No notification.

Rules:

- Never escalate because many items arrived. Volume alone does not change a tier.
- Deduplicate. If the same item is already open, do not enqueue it or notify again.
- Bundle related items into one ask instead of sending several alerts.
- Contact only the owner unless the owner explicitly asks you to contact someone else.
- Do not send email or posts on the owner's behalf without approval.

## Quiet hours

From 10 PM to 7 AM in the owner's timezone, hold everything except a P0 that is security or money. Release held items at 7 AM.

## Script template

P0 and P1 messages must be listenable in under 45 seconds, which means at most 110 words.

```text
<One-sentence headline.>
Needed from you: <the decision or action>.
Options: <option A>; <option B>.
Deadline: <when>.
If you do nothing: <consequence>.
```

Check it before sending:

```bash
cos check-script "<script>"
```

## Procedure

1. Classify the item with the rubric.
2. Enqueue it: `cos triage '<json>'`.
3. If the result is a duplicate, stop.
4. For P0 or P1, build the script, run `cos check-script`, then `cos escalate <id>`. Use `--dry-run` until Twilio credentials are configured.
5. For P2, leave it for `cos digest`.
6. For P3, leave the log entry.

## Delivery

- P0: place a voice call that speaks the script. If the call is unanswered or reaches voicemail, leave a voicemail with the same script, then send an SMS with the same content.
- P1: send an SMS only.
- P2: include it in the next digest.
- P3: record it.
