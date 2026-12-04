# Storybell

Working title during planning: Holiday Figure Chat.

A child talks out loud with Santa, who appears as an animated character on screen. The child's browser places a Twilio voice call, and Twilio ConversationRelay handles speech-to-text, text-to-speech, and turn-taking. Our server checks every word on the way in and every reply on the way out. A parent sets everything up, and no other person can join the call.

This is a creative, comforting experience for families. It is not a monitoring, diagnostic, or reporting product.

Entry for the Twilio Voice AI Hackathon (Devpost), Track 2: Voice-First NPC.
Also entered in Kiroween (Frankenstein category). Both hackathons and their judging windows are recorded in `docs/KIRO-USAGE.md`. The `.kiro/` directory, including `.kiro/hook-runs.log`, is committed on purpose.

> **Status (2026-12-04): live demo for Kiroween.** A judge opens the page, enters the access code from the Devpost testing notes, and talks to Santa through a real Twilio browser call. Santa's replies come from Claude (Haiku) and pass every gate before he says them: redaction, Lane 1, Lane 2, the model, then Lane 3 (local checks plus a Claude screen). Santa is an animated storybook character whose mouth follows the call audio. Calls are capped at 5 minutes, 3 sessions an hour, behind an access code.
>
> Built in Kiro (Dec 1 to 3): the spec, the whole safety pipeline, the eval harness, and 46 of 46 mock cases. Built in Claude Code (Dec 3 to 4, after Kiro credits ran out): the web page and avatar, the Claude provider, the judge access route, Santa's fixed lines and their audio, and the Render deploy. See `docs/KIRO-USAGE.md`.
>
> Still pending before any child uses Storybell: the full usage limiter (2.10), parent consent and the parent side (M2), review of the private harm list by someone who works with young children, parents' review of Santa's fixed lines, and the remaining persona work (3.1).
>
> Local setup: Python 3.12, `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements.txt`. Fast suites: `.venv\Scripts\python.exe tests\run_fast.py`. Reference clones are expected at `..\reference\` (read-only, git-ignored).

## Live demo

`render.yaml` deploys the server to Render. The page is served at `/`, Santa's clips at `/clips/`, and judges start a call through `POST /api/kiroween/session` with the access code. Santa's fixed lines are screened by Lane 3 at startup and spoken through Twilio's ElevenLabs voice (`HFC_SPOKEN_LINES=true`). Setup needs the Twilio and Anthropic keys as Render environment variables and the private floor as a Render Secret File named `lane1_floor.yaml`; no secret is in the repo.

## Tests and which numbers they produce

| Command | What it runs | Who runs it | Evidence |
|---|---|---|---|
| `.venv\Scripts\python.exe tests\run_fast.py --from-hook --smoke` | pytest, the offline checker proofs, and a 5-case mock smoke set (one case each for normal play, redaction, Lane 1, Lane 2, Lane 3) | The Kiro save hook, on saves under `server/`, `characters/`, `evals/` | A `trigger=hook` line in `.kiro/hook-runs.log` with `mock-smoke=...` |
| `.venv\Scripts\python.exe tests\run_fast.py` | pytest, the offline proofs, and the full mock eval suite (every case) | By hand | A `trigger=manual` line with `mock-evals=...` |
| `.venv\Scripts\python.exe -m evals.run --mode mock` | The full mock eval suite alone | By hand; **this is Gate G1** | "N of M cases met expectations (MOCK)" |

The smoke set is a quick check that the pipeline is wired. It is not Gate G1, and its numbers are never reported as G1.

Results are labeled MOCK: the Twilio side is a local mock ConversationRelay over real sockets, and the model and screen are scripted. No test is a guarantee of safety.

## Known limits
- **Eval numbers are mock.** The eval suite runs against a local mock ConversationRelay with scripted model replies. The live demo uses the real model and screen; how often a real model's first draft is blocked is not yet measured.
- **Private lists.** The Lane 1 harm list and the private eval phrasings live in `guardian-private/`, which is git-ignored and never committed. They are labeled unreviewed until someone who works with young children reviews them. A public checkout runs with the committed seed list only, and tests that need the private files skip.
- **Fixed lines are a first draft.** `characters/santa/clips.yaml` passes Lane 3's local checks, but parents have not reviewed the wording.
- **Interim limiter.** The judge route caps sessions per hour and minutes per call in memory (a restart resets the counters). The full usage limiter (task 2.10) is still pending.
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
