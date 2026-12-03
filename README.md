# Storybell

Working title during planning: Holiday Figure Chat.

A child talks out loud with Santa, who appears as an animated character on screen. The child's browser places a Twilio voice call, and Twilio ConversationRelay handles speech-to-text, text-to-speech, and turn-taking. Our server checks every word on the way in and every reply on the way out. A parent sets everything up, and no other person can join the call.

This is a creative, comforting experience for families. It is not a monitoring, diagnostic, or reporting product.

Entry for the Twilio Voice AI Hackathon (Devpost), Track 2: Voice-First NPC.
The author may also submit it to Kiroween (Frankenstein category). Both hackathons and their judging windows are recorded in `docs/KIRO-USAGE.md`. The `.kiro/` directory, including `.kiro/hook-runs.log`, is committed on purpose.

> **Status (2026-12-02): Phase 1 done, Phase 2 started.** Requirements and design are approved. Phase 1 (mock ConversationRelay and the eval suite) is complete. The gate pipeline is under construction, so the mock eval suite reports 0 of 39 cases met (MOCK), as expected until Phase 2 finishes.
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
  - Kiro has not edited the brief or the reuse map's public content, and has changed the steering files only once: on December 1, 2026, at the author's direction, the title line of `safety-invariants.md` was changed for the product name Storybell. Before that, all five files showed a modified time of 14:16:28 PT on December 1. That is before Kiro's first file in this workspace (`requirements.md`, created 14:24:20 PT). The likely cause is the OneDrive sync this folder was in at the time, but that is unverified. On December 2, 2026, the author moved the workspace out of OneDrive to `C:\Users\jason\dev\holiday-figure-chat-kiro`, and the read-only reference clones to `C:\Users\jason\dev\reference`. The file times in the table above are from before the move.
- **Reuse map redacted.** `docs/REUSE-MAP.md` is committed with the private project's name and file paths replaced on December 1, 2026, at the author's direction. A dated note at its top says so, and the original is kept privately. The brief is committed unchanged.
- **The architecture in the brief is superseded.** The brief proposes LiveKit and a separate speech-to-text adapter. The author moved the project to Twilio ConversationRelay on December 1, 2026. The brief is kept unchanged as a historical record, and `.kiro/specs/live-conversation/requirements.md` (draft 4) is the current statement.
- **Planning in Kiro.** Requirements and design were drafted in Kiro IDE, in `.kiro/specs/live-conversation/`, with the author's answers and review decisions recorded in those files. What Kiro was used for, with evidence, is in `docs/KIRO-USAGE.md`.
- **Reference code.** The design adapts patterns from the author's earlier public projects (deadline, abra, dailies) and from the author's private assistant project. Read-only copies sit outside this repository. No files were copied, and none are committed (`.gitignore` excludes them).

## License

MIT. See `LICENSE`.
