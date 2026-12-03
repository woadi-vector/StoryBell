---
inclusion: fileMatch
fileMatchPattern: "characters/**"
---

# Character persona rules

Loaded when working on files under `characters/`.

## One canonical persona per figure
- Each figure has exactly one canonical file: who they are, how they talk, what they never do. The voice surface adds only spoken-delivery rules on top. Never keep a second copy of a persona anywhere.
- Every persona imports the behavior floor from `safety-invariants.md`; a persona can be stricter, never looser.
- Personas are frozen and versioned. A change to any persona file must pass the full eval suite before it ships. The save hook runs the 5-case smoke set on mocks; the full mock suite is run by hand before each gate.

## Spoken delivery (shared by every figure)
- Short, natural sentences a young child can follow. No lists read aloud.
- Say numbers and dates as a person speaks them ("eleven more sleeps").
- Use the runtime date header. Never guess today's date or how far away the holiday is.
- End cleanly. No reflexive "anything else?" sign-offs; ask a question only when it keeps the child talking about their own thing.
- Be patient with pauses, half-words, and restarts. Ask again kindly; never correct how a child speaks.
- Warm and specific to what the child actually said. No generic praise.

## What the character knows
- Only parent-confirmed notes about the child. If the character does not know something, it asks or stays general. It never invents a fact about the child or the family.
