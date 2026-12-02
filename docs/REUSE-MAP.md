# Reuse map

> **Redaction note (2026-12-01):** private repository names and file paths in this file were replaced with "the author's private assistant project" on December 1, 2026, at the author's direction. The unredacted original is kept privately, outside this repository. Public repositories (deadline, abra, dailies) are unchanged.

Reference code in Jason's other repositories. Read it, adapt the pattern, write new code here. Paths are relative to each repo root. Reviewed December 1, 2026.

## Adapt

| Need here | Source | What to take | What changes |
|---|---|---|---|
| Room isolation by token grants | `woadi-vector/deadline` `worker/tokens.py`, `client/lib/livekit.ts`, `tests/test_isolation.py` | Server-minted short-TTL grants; attack tests with a modified client | Two participants only (child and character). Child subscribes to the character track only |
| Streaming STT with word timestamps | `deadline` `worker/stt.py` (`DeepgramSTT`, `Word`, `STTResult`), `tests/mock_deepgram.py` | Adapter, mock server for free testing | Tune endpointing for children; measure recognition on child speech separately |
| Spend and minutes caps | `deadline` `worker/stt.py` (`UsageLimiter`, `get_limiter`), `worker/main.py` watchdog | Persisted aggregate cap, wall-clock window, stops active streams | Count model and TTS cost too; add per-child daily minutes (parent screen-time control) |
| Identifier detection | `deadline` `worker/detector.py`, `tests/test_properties.py`, `tests/test_email_detection.py` | Word-level span detection, "I'm five is not a name" logic, property tests | Runs on text only (no audio holdback). First name allowed; flag surnames, street addresses, school names, recited phone numbers |
| Fail-closed principle | `deadline` `.kiro/steering/safety-invariants.md`, `worker/bridge.py` hold logic | Never pass through on failure | Failure becomes an in-character recovery line, not held audio |
| Content-free diagnostics | `deadline` `.kiro/steering/worker-pipeline.md` | Logs carry counts, timings, span kinds only | Same rule, stricter audience |
| Kiro save hook | `deadline` `.kiro/hooks/worker-fast-tests-on-save.json` | PostFileSave runs fast local suites | Also trigger on `characters/**` to run the eval suite on mocks |
| Scheduled ring | `deadline` `client/lib/returnLogic.ts`, `client/lib/returnStore.ts`, `client/lib/phoneAudio.ts` | Scheduled time, arrival window, ring duration, neutral ending, Web Audio ring | Delete mutual-choice logic. Parent books; parent's device rings. Swap ringback for sleigh bells |
| Voice loop mechanics | the author's private assistant project (voice gateway and voice page) | Push-to-talk default, mute panic button, barge-in, silence flush to end a turn, fallback when the model goes silent | Not Nova 2 Sonic: the middle becomes the cascade. No wake word |
| Canonical persona plus surface deltas | the author's private assistant project (canonical persona and voice deltas) | One persona file, voice adds spoken rules only; spoken rules (short sentences, numbers aloud, end cleanly) | One file per figure; behavior floor from safety steering |
| Real date in the prompt | the author's private assistant project (runtime date header) | Runtime date header | Add days until the figure's holiday |
| Confirmed facts only | the author's private assistant project (confirmed-profile flow) | Only confirmed entries are facts | Parent-confirmed notes about the child |
| Parent flag delivered live | the author's private assistant project (escalation flow and its table) | Insert a row, UI renders it in realtime | Lane 2 note, parent view only, descriptive not diagnostic |
| Quiet hours | the author's private assistant project (meeting auto-quiet) | Poll a window, suppress the surface | Bedtime quiet hours set by the parent |
| Avatar states and lip-sync | the author's private assistant project (avatar component, mood state, playback analyser) | SVG state machine (idle, speaking, happy); playback analyser drives the mouth | New art from the style bible |
| Three-lane safety | `woadi-vector/abra` `src/agents/guardian.js`, `GUARDIAN.md`, `config/guardian_blocklist.json`, `evals/guardian/` | Lane 1 block, Lane 2 parent flag, Lane 3 output screen; "normal play must pass"; 14-case eval suite | Lane 1 redirect spoken in character; add conversation-specific cases |
| Stable character identity | `abra` `src/agents/characterFriend.js` (`canonical`, `stableSeed`), `STYLE_BIBLE.md` | Canonical visual description plus deterministic seed, injected into every render | One sheet per figure, approved before art |
| Parent dashboard | `abra` `src/parentDashboard.js` | Parent-side surface pattern | Consent, notes, modes, caps, Lane 2 view |
| Character workshop (offline) | `woadi-vector/dailies` `agents/casting_director.py`, `agents/sound.py`, `run_casting.py` | Propose look, casting spec, voice per character; human approval gate | Runs offline per figure; output is a frozen, versioned character |
| Look consistency check | `dailies` `eval/consistency.py` | Embedding similarity against a reference | Only needed if expression sheets are generated by an image model |

## Leave behind

- Deadline's audio holdback and static masking (`worker/bridge.py` release path, `worker/audio.py`): it protects a human listener; here it would add 2.6 to 3.5 seconds of latency for no benefit.
- Deadline's call audio storage, clip finder, matching, mutual-choice return logic, waitlist, one-shared-line limit.
- From the author's private assistant project: its Nova 2 Sonic speech-to-speech path, wake word, work tools, two-layer memory, and calling features.

## Open decisions for design review

- Model provider and TTS provider, chosen on measured cost per conversation minute.
- Python worker (Deadline's path) versus TypeScript worker (the private assistant project's path). Default: Python, because the STT adapter, limiter, and detector to adapt are Python.
