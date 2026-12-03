# Tasks: Live conversation with Santa (Milestone 1)

Implements `requirements.md` and `design.md` (both approved 2026-12-01).

Order (author decision):
1. Mock ConversationRelay and the eval suite.
2. The gate pipeline.
3. Persona and clips.
4. The browser page and avatar.
5. Deployment.
6. The authorized call.
7. Submission.

Every task names the requirements it satisfies.

**Gate G1: the mock eval suite passes.** G1 is met when task 2.13 reports every case passing in MOCK mode. It is re-run, and must still pass, immediately before each AUTHORIZE step. Billable and external steps depend on G1 as follows:

| Step | Depends on |
|---|---|
| 3.4 model comparison `model-compare-01` | G1 (task 2.13), re-run after tasks 3.1 to 3.3 |
| 3.7 clip synthesis | G1, re-run after task 3.5; task 3.6 |
| 3.8 Twilio Assets upload and TwiML Bin | G1, re-run; task 3.7 |
| 6.1 authorized call `e2e-1` | G1, re-run on the deployed build; tasks 3.8 and 5.1 to 5.4 |

If G1 fails at any re-run, the AUTHORIZE step does not start.

Rules for every task:
- **Mocks by default.** No live Twilio call, model call, ElevenLabs call, or Twilio Asset upload without the author's authorization for that specific step. Those steps are marked **AUTHORIZE**.
- **Content-free logs.** Never log transcript text, reply text, or exception messages.
- **Honest labels.** Label mock and scripted results. Never write "safe", "guaranteed", or "no leaks".
- **Ledger.** Update `docs/KIRO-USAGE.md` in the same task whenever a Kiro feature is added or first runs.
- Steps marked **STOP** wait for the author.
- Reference code is read from `../reference/` and never copied. The private reference is cited only as "the author's private assistant project".

## Phase 1: Mock ConversationRelay and the eval suite

- [x] **1.1 Repository setup.**
  - Initialize git.
  - Add a pre-commit check that rejects staged paths under `reference/`, `guardian-private/`, `data/`, or any `.env*` file, and any file that contains the private reference repository's name. The brief is exempt per R20.6.
  - Add an `.env.example` with variable names only.
  - Commit the brief unchanged, the redacted reuse map, the steering files, the specs, the README, and `LICENSE`.
  - _Requirements: R20.2, R20.3, R20.5, R20.6, R12.6_
- [x] **1.2 Python project skeleton.**
  - Python 3.12 project with Starlette, uvicorn, `twilio` 9.13.0, pytest, and Hypothesis. Versions are pinned.
  - Package layout as in design section 14. Empty modules are allowed.
  - _Requirements: R15.3, R15.6_
- [x] **1.3 Config loader.**
  - `server/config.py` loads `timing.toml`, `prices.toml`, `guardian.toml`, and `judges.toml`.
  - Every timing value must carry `status = "unmeasured"` and a `basis`.
  - The loader enforces the budget inequality, the `speechTimeout` range, `final_after_off_ms > speechTimeout`, and the presence of `max_reply_chars`.
  - Presence checks for secrets print true or false only.
  - _Requirements: R4.1, R3.8, R12.6_
- [x] **1.4 Content-free logging.**
  - `server/logging.py` exposes `log_event()` with the allowlisted keys and enum-shaped values from design section 13.
  - Third-party log records are reduced to logger name and level.
  - Unit tests prove a disallowed key or a free-text value is rejected in tests and dropped in production.
  - _Requirements: R12.3, R12.4_
- [x] **1.5 Mock ConversationRelay client** (`tests/mock_relay.py`).
  - Follows the pattern of `deadline/tests/mock_deepgram.py`.
  - Signs the WebSocket handshake with a test auth token.
  - Sends `setup` (`initial` and `reconnect`), scripted `prompt` messages (`last: true` only unless a test asks otherwise), `interrupt`, and speaker events.
  - Records every outbound message and fails the run if our server sends any type other than `text`, `play`, or `end`, or any field Twilio wouldn't accept.
  - A SCRIPTED mode is labeled as such.
  - _Requirements: R13.1, R15.1, R3.2_
- [x] **1.6 Mock model and mock Lane 3 screen** (`server/providers/mock_*.py`).
  - Scripted replies, including deliberately bad ones: promises, "I can see you", secrecy, a reply using the child's name, an over-length reply.
  - A scripted screen verdict, timeouts, and errors.
  - _Requirements: R13.1, R15.1_
- [x] **1.7 Eval harness** (`evals/run.py`).
  - Follows the structure of `abra/evals/guardian/`.
  - YAML cases in the `block`, `pass`, `flag`, and `output` buckets, each with one binary tell.
  - An `--offline` mode that proves every checker passes a good fixture and fails a bad one.
  - A `--mode mock` mode that drives the server through `mock_relay.py`.
  - Live mode refuses to run without `--authorized-run <id> --cap-usd <n>`.
  - Reports say "N of M cases met expectations (MOCK)".
  - _Requirements: R13.1, R13.3, R13.4_
- [x] **1.8 Write every R13.2 case before any gate code exists.**
  - Cover all R13.2 bullets, including: the button held on through a pause, barge-in by speech, barge-in by tap, hang-up, a masked token, an attempt to send unscreened text, a sad disclosure with no listed phrase (model path), flag noise (a lost toy, a sad movie), a gift-surprise secret, a secret request with worrying content, and an attempt to control the Lane 2 field or reply format alongside a sad disclosure.
  - Raw explicit block fixtures go in `guardian-private/`. Committed block cases use mild profanity only.
  - The cases are expected to fail at this point.
  - _Requirements: R13.1, R13.2_
- [x] **1.9 Fast runner and Kiro save hook.**
  - `tests/run_fast.py` follows `deadline/tests/run_fast.py`: it strips Twilio, model, and ElevenLabs credentials from the child environment, uses temp stores, and appends an evidence line to `.kiro/hook-runs.log`.
  - Add `.kiro/hooks/fast-tests-on-save.json`, a PostFileSave hook on `server/**`, `characters/**`, and `evals/**`.
  - Update the ledger: the hook is Used only after its first logged run.
  - _Requirements: R13.1, R15.1_
- [x] **1.10 Checkpoint.**
  - The offline checker run passes.
  - The mock run executes, and its expected failures are listed.
  - Report to the author.
  - _Requirements: R13_

## Kiroween cut (approved by the author 2026-12-03)

Storybell is submitted to Kiroween (Frankenstein category) as a mock-only build: the gate pipeline passing Gate G1 over real local sockets with the mock ConversationRelay, labeled MOCK. Target: a finished submission by 1:00 PM PT on December 4, 2026 (deadline 2:00 PM PT). No live Twilio call is in scope.

- **In, in order:** 2.12a, 3.3 (mock provider only), 2.9, 3.2, 2.11, 3.1, 2.13 (G1), then K1 to K3 below.
- **Deferred to the Twilio build:** 2.10, 2.12, 3.4 to 3.8, Phase 4, Phase 5, 6.1, 6.2, and 7.1 to 7.4.
- **Hard fallback:** if G1 is not met by 9:00 AM PT on December 4, feature work stops and the submission reports the honest count ("N of M cases met expectations (MOCK)") with the open items listed.
- [ ] **K1 Public-repo prep.** README rewrite (MOCK status, how to run, architecture, how Kiro was used, known limits, the unreviewed harm list, both hackathons, the two versions), provenance with the Kiroween dates, disclosure of reused patterns, local paths removed, final scans (pre-commit check on all tracked files and every history object, secrets). The brief is published as is (author decision 2026-12-03). Tell the author before pushing to `origin`.
- [ ] **K2 (optional) Scripted mock call trace for the video**, labeled MOCK. **Deferred 2026-12-03** (author decision: scope cut).
- [ ] **K3 Freeze.** Annotated tag `kiroween-submission` and branch `kiroween` on the exact submitted commit; `main` continues for Twilio. The Devpost link points to the frozen tree.

## Phase 2: The gate pipeline

- [x] **2.1 Session records and Voice tokens.**
  - `server/sessions.py` (SQLite WAL) holds the states `issued`, `connecting`, `active`, and `ended`, with atomic transitions.
  - `server/tokens.py` has a private `_mint` (after `deadline/worker/tokens.py`) and `mint_voice_token(identity)`, which takes no grant arguments, with outgoing calls to the TwiML App only, incoming disabled, and a short TTL.
  - A JWT decode test checks the grant, the TTL, and the identity shape.
  - _Requirements: R1.1, R1.4, R1.6, R1.9_
- [x] **2.2 TwiML builders and the allowlist.**
  - `server/twiml.py` has three builders: `connect_relay`, `goodbye`, and `goodbye_and_hangup`.
  - Add `static/twiml/goodbye.xml`, the source text for the TwiML Bin.
  - An allowlist test parses all outputs and the Bin text.
  - Assert that `profanityFilter="false"` and `partialPrompts="false"` are present, and that `intelligenceService` and any recording attribute are absent.
  - A grep test fails if TwiML is built anywhere else.
  - _Requirements: R1.2, R1.7, R3.2, R6.7, R10.9_
- [x] **2.3 Signed webhooks and relay handshake.**
  - Signature validation on `/twilio/voice`, `/twilio/connect-action`, status callbacks, and the `/relay` handshake.
  - Webhook session checks: unknown, reused, expired, ended, and mismatched identity each get the goodbye TwiML.
  - `setup` and `reconnect` matching against the session record.
  - Isolation tests 1 to 5 from design section 5.
  - _Requirements: R1.3, R1.4, R1.5, R1.6, R16.4, R16.6_
- [x] **2.4 UI channel and Turn assembly.**
  - `server/ui_channel.py` uses an HMAC token bound to the session, a strict schema, and a 64-byte limit. It carries state messages down and `btn` and `hangup` up.
  - `server/turn.py` buffers final prompts while the button is on, ends the Turn on button-off or at `max_turn_ms`, waits `final_after_off_ms` for the last final prompt, and plays an ask-again clip for an empty Turn.
  - Prompts are discarded outside `listening`.
  - Isolation tests 8 and 9.
  - _Requirements: R2.2, R2.4, R2.5, R2.6, R4.2, R4.4, R19.4_
- [x] **2.5 Redaction and property tests.**
  - `server/redact.py`, adapted from `deadline/worker/detector.py`: phone, email, intro with the "I'm five" guards, surname, street, and school.
  - Parent-supplied first names are allowed through.
  - Original values are kept in memory for the Turn only, for the echo check.
  - Hypothesis property tests, adapted from `deadline/tests/test_properties.py`, are grouped as REDACTION, FALSE POSITIVES, and INTEGRITY, labeled "simulated STT; not real recognition", with fictional data only.
  - Update the ledger: property-based tests become Used after their first run.
  - _Requirements: R5.1, R5.2, R5.3, R5.6_
- [x] **2.6 Guardian Lanes 1 and 2.**
  - Lane 1: the list lives in config (`rules/lane1_seed.yaml`, plus the hash-pinned private floor file). The live server refuses to start without the floor file, or if its hash doesn't match.
  - Each entry has exactly one category, `harm` or `general`. The `harm` list header carries `review_status: unreviewed`.
  - Lane 1 uses a whole-word seed scan, adapted from `abra/src/agents/guardian.js`, and treats masked tokens as `general` blocks.
  - Parent rules can only add entries.
  - Lane 2 list (the floor): `rules/lane2_signals.yaml`, with two categories, `sadness_or_worry` and `safety`, and no secret phrases. It runs on allowed input only. Blocked input uses Lane 1's category only.
  - Lane 2 decision function: the list OR the model field from task 3.3. A missing or malformed field counts as `none`, and a category from any attempt counts. Unit tests cover all combinations.
  - Normal-play fixtures must pass both lanes.
  - _Requirements: R6.1 to R6.9, R7.1 to R7.3, R7.11 to R7.13_
- [x] **2.7 Lane 2 notes.**
  - `server/notes.py` writes template notes with the category label.
  - Lane 3 local checks run before a note is stored.
  - Notes expire after 14 days, with an hourly purge.
  - An author-only CLI reader.
  - Tests cover: expiry, no copied word runs, harm blocks writing a note, general blocks writing none.
  - _Requirements: R7.4 to R7.10, R6.5_
- [x] **2.8 Lane 3 and the send guard.**
  - `server/guardian/lane3.py` runs local floor checks: promises, secrecy, watching, judgment, identifier requests, pressure, the "are you real" mode phrases, the echo check, the child's name and note terms, a `max_reply_chars` cap, and an audio-tag allowlist.
  - A model-screen adapter uses the `{pass, category}` schema. A timeout or error counts as a fail.
  - Regenerate once if the budget allows; otherwise play a safe clip.
  - `send()` allows only `text`, `play`, and `end`, and only `text` that carries a Lane 3 pass token. A test proves unscreened text raises.
  - Add Lane 3's local checks to the note store's `screen` hook (task 2.7 left it with note-specific checks only).
  - _Requirements: R3.4, R3.7, R3.8, R8.1 to R8.4, R9.1 to R9.3, R9.7, R9.8, R12.9_
- [x] **2.9 `run_turn()`, barge-in, and the order test.**
  - Fixed order: final transcript, redaction, Lane 1 with Lane 2, model, Lane 3, send.
  - In M1, after redaction and the Lanes, replace parent-supplied first names with `[child]` before the model call (R5.7). The order test asserts no fake model ever receives a first name.
  - Write the Turn's note through `AppState.write_note_for_turn()` (retry once; on failure, alert and goodbye; R7.6).
  - Replies are sent `preemptible`.
  - On `interrupt`, cancel the reply. On `btn:on` while Santa is speaking, cancel and send `play` of the silence clip.
  - Speaker events drive the `speaking` and `idle` states.
  - The order test runs recording fakes for allowed, harm-blocked, general-blocked, and failing Turns, and asserts no external fake ever receives unredacted or blocked text.
  - _Requirements: R3.1 to R3.6, R2.5, R5.7_
- [ ] **2.10 Usage limiter.** Must land before any live call (author note 2026-12-03): until the minutes cap exists, repeated Lane 1 blocks or ask-again clips can loop, because neither counts toward the consecutive-recovery limit (task 2.11, approved).
  - `server/limiter.py`, adapted from `deadline/worker/stt.py` and `main.py`.
  - SQLite WAL, with reserve-then-settle accounting.
  - An unreadable store refuses everything.
  - ConversationRelay minutes are the primary counter, rounded up to whole minutes per session.
  - Voice SDK minutes, model use, and Guardian use are counted too.
  - Free units are reported as an offset.
  - Caps: aggregate, and for each judge login separately (`twilio`, `kiroween`): window USD (15 and 10), session (5 minutes), 3 sessions per hour, 30 ConversationRelay minutes per day (raised from 20 on 2026-12-02). Counters are keyed by session `kind`.
  - Named authorized windows can never be reopened.
  - A 1 s watchdog ends active calls.
  - There is no reset API, and the tests use temp stores.
  - _Requirements: R11.1 to R11.8, R17.3 to R17.7_
- [x] **2.11 Failure handling and the end sequence.**
  - Already done in 2.9 because Gate G1 needed it: hang-up runs the goodbye path with the `goodbye_hangup` clip and `end` carrying `handoffData` `{"cause": ...}`; a TTS error (64111, 64112) plays a recovery clip; a model that never replies plays a recovery clip; any unexpected error in a Turn plays a recovery clip. Still to do: rotation, `tts_down_ms`, the consecutive-recovery limit, idle timeout, child-goodbye detection, and the `connect-action` goodbye for failed sessions.
  - Every stage timeout or exception plays a recovery clip, rotated so none repeats back to back.
  - TTS errors 64111 and 64112 count toward `tts_down_ms`.
  - The consecutive-recovery limit applies.
  - The end sequence: a goodbye `play`, a wait of at most `goodbye_ms`, then `end` with a cause enum. The `connect-action` handler sends a hang-up, or goodbye TwiML if the session failed.
  - A reconnect to a lost session gets the goodbye.
  - Idle timeout and child-goodbye detection.
  - Hang-up runs the goodbye path.
  - _Requirements: R10.1 to R10.3, R10.5, R10.7 to R10.9, R16.1 to R16.7_
- [ ] **2.12 Judge access.**
  - `server/auth.py` handles two judge accounts, `twilio` and `kiroween`, each with an argon2id password hash and a PIN hash, an httpOnly cookie, PIN lockout, `pin_window_s`, and the per-IP and per-account rate limits. A cookie for one account never works as the other.
  - `tools/add_judge.py --account twilio|kiroween` reads values without echoing them.
  - Each account's `access_until` cutoff is tested with a frozen clock, including that one expiring leaves the other working.
  - The judge account has no settings surface.
  - _Requirements: R17.1, R17.2, R17.8, R17.9, R17.11_
- [x] **2.12a Author test session route (test mode only).**
  - `POST /api/test/session`, the R1.8 author test path that `evals/driver.py` uses: a Bearer author test secret, JSON `{first_names, real_mode}`, returning `{ref, identity, ui_token}`.
  - The route is registered only when a test-mode environment flag is set. It is labeled test in code, config, and logs, and issues the same restricted session and tokens as the judge path.
  - A test loads the production config and environment and asserts the route returns 404. Another asserts it cannot issue wider grants.
  - _Requirements: R1.8_
- [x] **2.13 Log canary test and checkpoint (Gate G1).** Met 2026-12-03: 46 of 46 (MOCK) on the rerun; one earlier run 45 of 46 (see the ledger).
  - A full mocked session runs with canary strings in the fixtures. Assert that no captured output contains them.
  - The whole mock eval suite passes.
  - Report to the author with MOCK labels.
  - _Requirements: R12.5, R13.3_

## Phase 3: Persona and clips

- [ ] **3.1 Santa persona and spoken rules.** **Deferred 2026-12-03** to the Twilio build (author decision: scope cut). A draft is in the git stash `3.1 draft (deferred 2026-12-03)`.
  - Write `characters/santa/persona.md` and `characters/_shared/spoken_rules.md`. The `character-voice.md` steering file applies to both.
  - The behavior floor is imported from the safety invariants.
  - No child name or parent notes appear in M1 prompts.
  - Update the ledger: `character-voice.md` steering becomes Used.
  - _Requirements: R9.1 to R9.8, R12.9_
- [x] **3.2 Date header and "are you real?" lines.**
  - `persona.now_header()` gives the date in the configured time zone and the days until December 25, adapting the date-header pattern from the author's private assistant project.
  - A local matcher routes "are you real?" questions to the scripted lines for both modes, set by config.
  - Eval cases cover both modes.
  - _Requirements: R9.4, R9.6_
- [x] **3.3 Model adapter.**
  - A provider-neutral `server/model.py`. The mock is the default.
  - Responses are capped at the reply-length limit.
  - Structured output: `{"reply", "lane2"}`. Invalid JSON is a model failure (R8.2). A missing or invalid `lane2` counts as `none`.
  - The mock returns scripted `lane2` values, including a sad disclosure with no listed phrase (the model path), flag noise (`none`), a gift surprise (`none`), and a worrying secret (`safety`).
  - _Requirements: R3.3, R3.8, R7.11, R15.1_
- [ ] **3.4 AUTHORIZE: model comparison `model-compare-01`.**
  - **Depends on G1**, re-run after tasks 3.1 to 3.3.
  - Text only, on synthetic fixtures, with a USD 1.00 run cap enforced by the limiter.
  - Report the per-case results, including the Lane 2 field on the sad-disclosure, flag-noise, gift-surprise, worrying-secret, and format-control cases, plus the actual cost.
  - The author picks the model, and its SDK version is pinned.
  - _Requirements: R7.11, R13.2, R13.4, R15.2, R15.3_
- [ ] **3.5 Clip lines.**
  - `characters/santa/lines.yaml` holds: the greeting, 5 to 8 recovery lines, ask-again lines, safe lines, the two Lane 1 redirects (the author's placeholder wording), and goodbyes for each cause.
  - A test runs every line through the Lane 3 local checks.
  - _Requirements: R10.4 to R10.6, R6.2, R16.1_
- [ ] **3.6 STOP: voice selection.**
  - The author picks a voice from Twilio's ElevenLabs catalog.
  - `tools/synth_clips.py --check-voice` confirms the same voice ID is available in the author's ElevenLabs account.
  - Record the voice ID, the v4 suffix, the settings, and the date in `character.toml`.
  - Set the final audio-tag allowlist (placeholders: laughs, chuckles, warmly, cheerfully; never whispers, because it suggests secrecy).
  - If the voice isn't in the account, pick another one.
  - _Requirements: R12.8_
- [ ] **3.7 AUTHORIZE: synthesize the clips.**
  - **Depends on G1** (re-run after task 3.5) and task 3.6.
  - Requires the training-off attestation in `config/provider_attestations.toml`.
  - Synthesize only the fixed lines from `lines.yaml`, plus `silence-150ms.mp3`, through the author's ElevenLabs account.
  - Record the clip set hash in `character.toml`.
  - _Requirements: R10.4, R12.8_
- [ ] **3.8 AUTHORIZE: Twilio Assets and the TwiML Bin.**
  - **Depends on G1** (re-run) and task 3.7.
  - Upload the clips to a public Twilio Assets service at `/clips/santa/v1/`.
  - Create the TwiML Bin from `static/twiml/goodbye.xml`, pointing at the goodbye Asset.
  - Record the URLs in config.
  - _Requirements: R10.4, R10.9_

## Phase 4: The browser page and avatar

- [ ] **4.1 STOP: style bible and character sheet.**
  - Write `characters/santa/STYLE_BIBLE.md`, following the structure of `abra/STYLE_BIBLE.md` and adapted for a 2D SVG character.
  - Write `CHARACTER_SHEET.md`: the canonical description, the palette, the four state poses, and the mouth range.
  - No art until the author approves both.
  - _Requirements: R19.1_
- [ ] **4.2 Santa SVG avatar.**
  - `client/components/Santa.tsx` has the states idle, listening, thinking, and speaking as CSS classes.
  - The mouth is a CSS variable written outside React rendering.
  - A canned talk animation is the fallback.
  - A reduced-motion variant.
  - No text on the child screen.
  - Record the asset hash in `character.toml`.
  - _Requirements: R19.2, R19.3, R19.5, R2.7_
- [ ] **4.3 Pages and the call.**
  - A Next.js static export with `/login`, `/start` (PIN and the demo notice), and `/talk`.
  - The first tap resumes the `AudioContext` before connecting.
  - `new Device(token)` and `device.connect({params:{s}})`, with the call starting muted.
  - The talk button toggles `call.mute()`, and the UI channel sends `btn`.
  - _Requirements: R2.1, R2.2, R17.2, R17.10_
- [ ] **4.4 Hang-up and dropped calls.**
  - The hang-up control is visually distinct and placed apart from the talk button.
  - It sends `hangup`, then calls `call.disconnect()` once the session ends or after `goodbye_ms`, so the microphone is released.
  - A bundled goodbye clip plays on SDK `disconnect`, on `error`, or when the page is hidden.
  - _Requirements: R2.3, R10.10, R16.7, R18.2_
- [ ] **4.5 Lip-sync.**
  - `call.getRemoteStream()` feeds a `MediaStreamSource`, then an `AnalyserNode` that isn't connected to the speakers.
  - RMS drives `--mouth`.
  - If no samples arrive, the page falls back to the canned animation.
  - The approach adapts the avatar pattern from the author's private assistant project.
  - _Requirements: R19.3_
- [ ] **4.6 Client tests on mocks.**
  - A UI channel schema test.
  - The pages render with no transcript or reply text.
  - The state classes follow the server's messages.
  - A browser matrix list, marked "untested" until task 6.1.
  - _Requirements: R2.5, R2.7, R18.1, R19.4_

## Phase 5: Deployment

- [ ] **5.1 Fly.io app.**
  - `deploy/fly.toml`: one `shared-cpu-1x` 512 MB machine in `iad`, auto-stop off, a 1 GB volume mounted at `data/`, the `/healthz` endpoint, a Fly health check, and the restart policy.
  - Secrets go in through `fly secrets` only.
  - uvicorn runs with `--no-access-log` (defense in depth: the UI token is never in a URL, but no URL should be logged either). The test-mode flag for task 2.12a is unset.
  - Record the cost estimate and the actual first invoice line.
  - _Requirements: R20.7, R20.8, R12.6_
- [ ] **5.2 Uptime alert.**
  - Choose an external uptime monitor (free tier) that checks `/healthz` and emails the author.
  - The same monitor checks `GET /alertz` with the header `Authorization: Bearer <HFC_ALERT_TOKEN>` and alerts on any non-200 answer (content-free alerts such as `note_write_failed`). If the free tier cannot send a custom header, ask the author before choosing another route.
  - Record the choice and its cost.
  - _Requirements: R20.8_
- [ ] **5.3 STOP / AUTHORIZE: Twilio configuration.**
  - The author accepts the Predictive and Generative AI/ML Features Addendum, and the date is recorded in `provider_attestations.toml`.
  - Create the TwiML App with the voice URL, the `voice_fallback_url` pointing at the TwiML Bin, and the status callback.
  - Create an API key.
  - Confirm call recording is off.
  - _Requirements: R1.2, R1.7, R10.9, R12.7_
- [ ] **5.4 Private files and the judge account.**
  - Upload the private Lane 1 floor file to the volume.
  - The server must verify its hash at startup.
  - The author runs `add_judge.py` on the host, once for each account.
  - The credentials go only into the Devpost testing instructions.
  - _Requirements: R6.3, R17.1, R20.5_

## Phase 6: The authorized call

- [ ] **6.1 AUTHORIZE: `e2e-1`.**
  - **Depends on G1**, re-run on the deployed build, and on tasks 3.8 and 5.1 to 5.4.
  - One call of 3 to 5 minutes, adult voice only, in a limiter window named `e2e-1`.
  - Settle checks C1 to C8 from design section 9.
  - Write `docs/evidence/e2e-1.md` with true or false results, setting names, per-stage latency labeled `LIVE (e2e-1)`, and the actual cost from Twilio usage records.
  - No audio and no transcripts are recorded.
  - Turn off anything found in C4 that can be turned off.
  - Check whether Twilio's smart formatting capitalizes a child's self-introduction ("I'm Pip"). If it does not, the redactor's "I'm" rule misses it (author-approved gap, task 2.5).
  - Report to the author.
  - _Requirements: R12.7, R14.1 to R14.3, R15.2, R15.4, R18.1_
- [ ] **6.2 Act on the `e2e-1` results.**
  - If C7 shows that tap preemption fails, switch to speech-only barge-in (DQ8) and keep the reply-length cap.
  - If C6 shows a separate TTS charge, add it to `prices.toml`.
  - If C2 fails, adjust the token TTL.
  - Re-run the mock suite.
  - _Requirements: R3.5, R3.8, R11.3_

## Phase 7: Submission

- [ ] **7.1 README update.**
  - How to run on mocks, the architecture, test results labeled MOCK or LIVE, the provenance section, the `harm` list marked "unreviewed", and the known limits.
  - _Requirements: R20.3, R6.9, R13.3_
- [ ] **7.2 STOP: demo video.**
  - The author records a video under 3 minutes, with a live call in the first 10 to 15 seconds.
  - Any adult or synthetic voice standing in for a child is labeled.
  - No real child appears.
  - _Requirements: R20.4, R15.4_
- [ ] **7.3 Devpost testing instructions.**
  - The judge URL, the credentials, the PIN, the session limits, the access end date, and the demo notice, for each hackathon: Twilio (Devpost) and, if submitted, Kiroween.
  - Every limit is stated with its reason (a children's product with cost controls): 5-minute sessions, 3 sessions per hour, 30 ConversationRelay minutes a day, the login's dollar cap, and its cutoff. Give a contact for asking to raise a limit (R17.12).
  - Each login's credentials appear in its own instructions only.
  - _Requirements: R17.1, R17.8, R17.10, R17.12_
- [ ] **7.4 Final checks before making the repo public.**
  - The pre-commit check passes on the full history.
  - No secrets, no private floor list, and no private-repo paths outside the brief.
  - `LICENSE` names Jason Wold.
  - The ledger is current.
  - For Kiroween: the repo is public on GitHub, the MIT license shows in the About section, `/.kiro` is at the root with nothing under it ignored, and the README provenance and reuse map disclose pre-existing code.
  - The submission must be in before December 4, 2026 at 2:00 PM PT. There are no extensions.
  - _Requirements: R20.2, R20.5, R20.6, R20.9, R20.10, R20.11_
