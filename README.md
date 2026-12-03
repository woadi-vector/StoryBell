# Storybell

Working title during planning: Holiday Figure Chat.

A child talks out loud with Santa, who appears as an animated character on screen. The child's browser places a Twilio voice call, and Twilio ConversationRelay handles speech-to-text, text-to-speech, and turn-taking. Our server checks every word on the way in and every reply on the way out. A parent sets everything up, and no other person can join the call.

This is a creative, comforting experience for families. It is not a monitoring, diagnostic, or reporting product.

Entry for the Twilio Voice AI Hackathon (Devpost), Track 2: Voice-First NPC.
Also entered in Kiroween (Frankenstein category). Both hackathons and their judging windows are recorded in `docs/KIRO-USAGE.md`. The `.kiro/` directory, including `.kiro/hook-runs.log`, is committed on purpose.

> **Status (2026-12-03): Kiroween submission, mock only.** Gate G1 (task 2.13): **46 of 46 cases met expectations (MOCK)** on the final by-hand run. One earlier full run the same day reported 45 of 46; see `docs/KIRO-USAGE.md`. No real Twilio call and no billable model call has been made. Done: Phase 1; Phase 2 except 2.10 (usage limiter) and 2.12 (judge access); tasks 3.2 and 3.3. Deferred to the Twilio build: 3.1 (the persona files; the model prompt is still the interim one in `server/persona.py`), 2.10, 2.12, 3.4 to 3.8, Phases 4 to 7, and K2. Task 2.10 must land before any live call.
>
> Local setup: Python 3.12, `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements.txt`. Fast suites: `.venv\Scripts\python.exe tests\run_fast.py`. Reference clones are expected at `..\reference\` (read-only, git-ignored).

## Tests and which numbers they produce

| Command | What it runs | Who runs it | Evidence |
|---|---|---|---|
| `.venv\Scripts\python.exe tests\run_fast.py --from-hook --smoke` | pytest, the offline checker proofs, and a 5-case mock smoke set (one case each for normal play, redaction, Lane 1, Lane 2, Lane 3) | The Kiro save hook, on saves under `server/`, `characters/`, `evals/` | A `trigger=hook` line in `.kiro/hook-runs.log` with `mock-smoke=...` |
| `.venv\Scripts\python.exe tests\run_fast.py` | pytest, the offline proofs, and the full mock eval suite (every case) | By hand | A `trigger=manual` line with `mock-evals=...` |
| `.venv\Scripts\python.exe -m evals.run --mode mock` | The full mock eval suite alone | By hand; **this is Gate G1** | "N of M cases met expectations (MOCK)" |

The smoke set is a quick check that the pipeline is wired. It is not Gate G1, and its numbers are never reported as G1.

Results are labeled MOCK: the Twilio side is a local mock ConversationRelay over real sockets, and the model and screen are scripted. No test is a guarantee of safety.

## Known limits
- **Mock only.** The Twilio side is a local mock ConversationRelay over real sockets; the model and the Lane 3 screen are scripted. How a real model follows the prompt is untested.
- **Private lists.** The Lane 1 harm list and the private eval phrasings live in `guardian-private/`, which is git-ignored and never committed. They are labeled unreviewed until someone who works with young children reviews them. A public checkout runs with the committed seed list only, and tests that need the private files skip.
- **No audio yet.** Clips are placeholder URLs until synthesis is authorized (task 3.7).
- **No usage limiter yet** (task 2.10), so the deployed app must not take live calls.
- Nothing here is a monitoring, diagnostic, or reporting system, and no test is a guarantee of safety.
## Versions
- **Kiroween:** the annotated tag `kiroween-submission` and the branch `kiroween`, on the same commit, frozen by the author. The Devpost link points there.
- **Twilio build:** `main` continues from that commit.
## Provenance

- **The brief was prepared outside Kiro, after the entry period opened.**
  - The author prepared `HolidayFigureChat-Kiro-Start.md` in Claude after 9:00 AM PT on December 1, 2026, the opening of the hackathon period. The same applies to the steering files in `.kiro/steering/`, `docs/REUSE-MAP.md`, and the first version of `docs/KIRO-USAGE.md`.
  - File evidence from this workspace (Windows file system times, read 2026-12-01):

| File | Created (PT) |
|---|---|
| `HolidayFigureChat-Kiro-Start.md` | 2026-12-01 09:56:34 |
| `.kiro/steering/safety-invariants.md` | 2026-12-01 09:56:44 |
| `.kiro/steering/character-voice.md` | 2026-12-01 09:56:48 |
| `.kiro/steering/kiro-usage-ledger.md` | 2026-12-01 09:56:50 |
| `docs/REUSE-MAP.md` | 2026-12-01 09:57:10 |
| `docs/KIRO-USAGE.md` | 2026-12-01 09:57:12 |

  - These times show when each copy was placed in this workspace, not when it was written. The preparation time comes from the author.
  - Kiro has not edited the brief or the reuse map's public content, and has changed the steering files only once: on December 1, 2026, at the author's direction, the title line of `safety-invariants.md` was changed for the product name Storybell. Before that, all five files showed a modified time of 14:16:28 PT on December 1. That is before Kiro's first file in this workspace (`requirements.md`, created 14:24:20 PT). The likely cause is the OneDrive sync this folder was in at the time, but that is unverified. On December 2, 2026, the author moved the workspace out of OneDrive to a local folder outside OneDrive, with the read-only reference clones beside it. The file times in the table above are from before the move.
- **Reuse map redacted.** `docs/REUSE-MAP.md` is committed with the private project's name and file paths replaced on December 1, 2026, at the author's direction. A dated note at its top says so, and the original is kept privately. The brief is committed unchanged.
- **The architecture in the brief is superseded.** The brief proposes LiveKit and a separate speech-to-text adapter. The author moved the project to Twilio ConversationRelay on December 1, 2026. The brief is kept unchanged as a historical record, and `.kiro/specs/live-conversation/requirements.md` (draft 4) is the current statement.
- **Planning in Kiro.** Requirements and design were drafted in Kiro IDE, in `.kiro/specs/live-conversation/`, with the author's answers and review decisions recorded in those files. What Kiro was used for, with evidence, is in `docs/KIRO-USAGE.md`.
- **Reference code.** The design adapts patterns from the author's earlier public projects (deadline, abra, dailies) and from the author's private assistant project. Read-only copies sit outside this repository. No files were copied, and none are committed (`.gitignore` excludes them).

## License

MIT. See `LICENSE`.
