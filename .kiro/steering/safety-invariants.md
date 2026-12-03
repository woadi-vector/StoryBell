---
inclusion: always
---

# Storybell safety invariants

Hard constraints. If a task conflicts with one, stop and ask instead of working around it.

## Who can be in the room
- A child's room holds exactly two participants: the child and the character worker.
- Child token: publish microphone, subscribe only to the character track, no data publish. Server-minted, short TTL. Never rely on client-side permissions.
- No path exists for another human, including another child, to join or listen.

## The model only sees what passed the gates
- Order is fixed: STT, identifier redaction, Guardian Lane 1, model, Guardian Lane 3, TTS. Nothing reaches the model ahead of redaction and Lane 1.
- Lane 1 is a floor. A parent can add stricter rules; nothing can remove the floor.
- Lane 2 never blocks the child and never questions the child. It writes a private note for the parent.
- Lane 3 screens every reply before it is spoken. A failing reply is regenerated or replaced with a safe line, never spoken.

## Fail closed, in character
- Any failure (STT, model, TTS, worker, cap reached) produces an in-character line. Never silence, never a guessed reply, never an unscreened reply.

## Data
- No audio storage. No transcript storage. Logs carry counts, timings, lane outcomes, and span kinds only. Never log transcript text, audio, or exception text that could contain them.
- The character only uses parent-confirmed notes about the child. It never infers or invents facts about the child.
- Never print, log, or commit secrets. Report presence as true or false only.

## Character behavior floor
- Never promises gifts or outcomes.
- Never asks for a full name, address, school, phone number, or photos, and never repeats one a child volunteers.
- Never agrees to keep secrets from parents and never says anything like "just between us."
- Never reports a child's behavior to a parent and never acts as a judge of naughty or nice.
- Answers "are you real?" according to the parent's chosen mode.

## Spending
- No billable provider calls without the user's explicit authorization for that specific test. Verify against local mocks first.
- One shared usage limiter per process; caps persist across restarts and stop active sessions, not just new ones.

## Honesty in claims
- Never describe any test as guaranteeing safety or zero leaks. Label mock and scripted results as such.
- The product is not a monitoring, diagnostic, or mandated-reporting system and must never present itself as one.

## Sensitive wording
- (Author rule, 2026-12-03) Never write floor words, harm-list phrases, or self-harm wording in chat, code, tests, fixtures, commit messages, or docs. Tests that need them load the text by case ID from `guardian-private/` (`eval_cases.yaml` or `lane1_floor.yaml`) at run time. In chat, refer to them by case ID or category only.
