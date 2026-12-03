# Design: Live conversation with Santa (Milestone 1)

Status: APPROVED by the author 2026-12-01 (draft 5, with the answers to Q23, Q24, DQ7 to DQ9, RV8, RV9, O1, and O2 applied). Tasks are in `tasks.md`.
Implements: `requirements.md` draft 5.
Reference code: read-only clones outside this repo at `../reference/`. The public repositories deadline (`8531c3c`), abra (`5fbb4d6`), and dailies (`7445570`) are cited by path. A fourth reference is described only as "the author's private assistant project", with no name, paths, or file names (R20.6). Patterns are adapted and the code here is new. No files are copied, and nothing in `reference/` is edited or committed.
Facts checked on 2026-12-01 from official pages (Sources, at the end). Prices and terms change. Re-check them before any billable run.

## Positioning (author decision, 2026-12-01)

The product is named **Storybell**. "Holiday Figure Chat" was the working title. Task 7 (the README intro, the Devpost description, and the demo video script) uses this positioning:

- **Lead with trust, not the avatar.**
- Storybell stores no audio and no transcripts.
- Santa never judges naughty or nice and is never a discipline tool.
- Folkloric figures only; no owned characters.
- Storybell gently notices when a child says something a grown-up should hear. It is not a monitoring, diagnostic, or reporting product, and the copy must never suggest it is.
- The avatar is stylized and storybook-like, not realistic.

## 1. Facts this design depends on (verified 2026-12-01)

| Fact | Source | Consequence here |
|---|---|---|
| `prompt` messages carry `voicePrompt` and `last`. Partial prompts arrive only if `partialPrompts="true"` (default `false`). | ConversationRelay websocket-messages; noun | Act only on `last: true` (R3.2). |
| `interrupt` arrives when the caller's speech interrupts TTS. | websocket-messages | Barge-in by speech (R3.5). Only `durationUntilInterruptMs` is logged. |
| Outbound messages are `text` (`token`, `last`, `interruptible`, `preemptible`), `play` (`source` URL, `loop`, `interruptible`, `preemptible`), and `end`. **`preemptible: true` means a later `text` or `play` stops this playback.** | websocket-messages | Clips (R10.4), and barge-in by tap (section 6.7). |
| The relay handshake carries `X-Twilio-Signature`, validated like a webhook. | onboarding | R1.3. |
| `setup` includes `callSid` and `customParameters`. With `applicationReconnect="true"`, Twilio reconnects with `connectionType=reconnect` and replays up to 500 events or 10 s. | websocket-messages | R1.5, R16.6. |
| The `<Connect action>` callback reports `SessionStatus` (`ended`, `failed`, `completed`) and `ErrorCode`. | ConversationRelay noun | Goodbye path. |
| 64105 and 64104 end the session. 64111 and 64112 (TTS errors) don't. | websocket-messages | TTS-down threshold. |
| Attributes `speechTimeout` (`auto` or 600 to 5000 ms; unit and range checked by the author against Twilio's ConversationRelay docs on 2026-12-02, so 800 is valid), `interruptible`, `interruptSensitivity`, `reportInputDuringAgentSpeech` (default `none`), `echoPromptFiltering`, `events` (`speaker-events`), `profanityFilter` (default `true`), `deepgramSmartFormat` (default `true`), and `intelligenceService` (persists transcripts) | ConversationRelay noun | Section 7. `profanityFilter="false"` (R6.7). `partialPromptOnHangup="false"`. `intelligenceService` is never set. |
| ElevenLabs voices are chosen by ID from Twilio's catalog, with a `-v4` or `-v4_turbo` suffix. No route for voices from your own ElevenLabs account is documented. | voice-configuration | Catalog voice (R12.8). |
| `call.mute()`, `call.disconnect()`, `call.getRemoteStream()` | Voice JS SDK `Twilio.Call` | Talk button, hang-up, lip-sync. |
| ConversationRelay costs "starting at $0.07 per minute with voice costs billed separately". | Conversational AI pricing | Section 11. |
| Transcripts aren't stored unless `intelligenceService` is set. The nutrition labels say the models are not trained on customer data. **ElevenLabs via Twilio: TwiML logs, including `<Say>` logs, are kept for up to 30 days.** | CI integration; noun (AI nutrition facts) | R12.9: no name or notes in replies. |
| The Voice Insights ConversationRelay summary mentions recording playback. | Voice Insights CR summary | Check C4. |
| **A TwiML App has `voice_fallback_url`, "the URL that we call when an error occurs retrieving or executing the TwiML requested by `url`".** A fallback can be a TwiML Bin. | REST API: Applications; Availability and Reliability | Fallback is hosted by Twilio (R10.9). |
| **Public Twilio Assets are served over HTTPS from the Twilio CDN.** | Serverless Assets | Clips and the silence clip live there. |
| No Twilio API was found that turns text into an audio file outside a live call. | searched 2026-12-01; not found | DQ1 fallback needs a decision (DQ7). |
| Fly.io: `shared-cpu-1x` 512 MB costs $3.69 per month, a volume $0.15 per GB per month, a shared IPv4 is free, outbound data $0.02 per GB in North America. The Free plan includes $5 of usage a month once a card is added. | Fly.io resource pricing | Host (section 11). |

## 2. Overview

```
judge browser (Next.js static app, served by our host)
  1. login → PIN → POST /api/session            ──► session record (issued) + Voice token + UI token
  2. Device.connect({params:{s: ref}})           ──► Twilio ──► POST /twilio/voice (signed)
                                                            ◄── <Connect action><ConversationRelay url=wss://…/relay> + <Parameter s>
     (if our host fails: TwiML App voice_fallback_url → TwiML Bin → <Play> goodbye Asset, <Hangup/>)
  3. ConversationRelay ◄──► wss /relay (signed) ── buffer finals while button on → on button-off:
        redaction → Lane 1 + Lane 2 → model → Lane 3 → text (preemptible) | play (clip Asset)
  4. browser ◄──► wss /ui: state enum ↓, btn/hangup enum ↑
  5. avatar mouth ← AnalyserNode(call.getRemoteStream())
```

One Python process (Starlette plus uvicorn) on one Fly.io machine serves the API, the webhooks, `/relay`, `/ui`, and the static client. There is one usage limiter per process (R11.2). The Turn order is fixed in `run_turn()` (R3).

## 3. Reuse map, as applied to M1

| Component | Adapted from | Kept | Changed |
|---|---|---|---|
| Token minting | `deadline/worker/tokens.py` (`_mint`, explicit grants) | One private `_mint` and public mint functions with no grant arguments | A Twilio `AccessToken` with `VoiceGrant(outgoing_application_sid, incoming_allow=False)` |
| Usage limiter | `deadline/worker/stt.py` `UsageLimiter`/`get_limiter`; `deadline/worker/main.py` `limit_watchdog`; `deadline/.kiro/steering/safety-invariants.md` | One per process. Unreadable state refuses everything. Conservative rates. Named authorized windows are never reopened. A 1 s watchdog. "A local estimate." | SQLite WAL. ConversationRelay minutes as the primary counter. Judge caps (section 10). |
| Fail closed | `deadline/.kiro/steering/safety-invariants.md`; `deadline/worker/bridge.py` HOLD | Nothing passes on failure. A timer never releases unchecked output. | Output is a recovery clip. |
| Redaction | `deadline/worker/detector.py` | Phone digit runs, emails, intro patterns with the "I'm five" guards, the honest scope note | Final Turn text. Surname, street, and school rules. |
| Property tests | `deadline/tests/test_properties.py` | Strategies, grouped reporting, "simulated STT" labels, fictional data | Child phrasing and smart-formatted forms |
| Mock provider | `deadline/tests/mock_deepgram.py` | A mock that rejects anything not allowed, with a labeled SCRIPTED mode | A mock ConversationRelay client (`tests/mock_relay.py`) |
| Logging rules | `deadline/.kiro/steering/worker-pipeline.md` | Content-free logs. "No leak event is not evidence of safety." | |
| Save hook | `deadline/.kiro/hooks/worker-fast-tests-on-save.json`; `deadline/tests/run_fast.py` | Credentials stripped, a temp store, an evidence line in `.kiro/hook-runs.log` | Matcher: `server/**`, `characters/**`, `evals/**`. Runs the mock eval suite. |
| Guardian | `abra/src/agents/guardian.js`; `abra/GUARDIAN.md`; `abra/config/guardian_blocklist.json` | Three lanes, a whole-word seed scan, Abra's categories and Lane 2 signals as starting lists, "normal play must pass", a redirect that never repeats the word, a schema output screen, regenerate once, private raw lists | No input classifier (RV8). Template notes. |
| Eval suite | `abra/evals/guardian/*` | Buckets, binary tells, an offline checker run, a separate live run, private block fixtures | YAML. R13 cases. Mock relay. |
| Style bible and character sheet | `abra/STYLE_BIBLE.md`; `abra/src/agents/characterFriend.js` (`canonical`, `stableSeed`) | The bible's sections, and a canonical description that travels with the character | Written for a 2D SVG character |
| Persona, date header, confirmed facts | The author's private assistant project | One canonical persona plus spoken-delivery deltas ("end cleanly", numbers said aloud, no sign-off filler). A time-zone date header that never infers the year. Only confirmed entries count as facts. | `persona.md` plus `_shared/spoken_rules.md`. Days until Christmas. |
| Voice-loop mechanics | The author's private assistant project | Mute enforced on the client and again on the server. Barge-in discards the in-flight reply. A deterministic fallback line when the model goes silent. | Twilio plays the audio, so barge-in means "preempt and stop sending". The fallback is a clip. |
| Avatar | The author's private assistant project | An SVG figure with one CSS class per state. A mouth channel separate from the state, written as a CSS variable at about 60 fps with no React re-render. Mouth openness from the RMS of `getByteTimeDomainData`. A canned talk animation as a fallback. A reduced-motion variant. Wait for `AudioContext.resume()` on a user gesture. | Santa art. No speech bubble or any text on the child screen. |

The LiveKit and Deepgram-adapter pieces aren't used in M1. M2 and later sources are unchanged in status.

## 4. Decisions

| # | Decision | Chosen | Rejected and why |
|---|---|---|---|
| P1 | Voice transport | Browser call (Voice JS SDK) to a TwiML App, then `<Connect><ConversationRelay>` | LiveKit: returns only if needed |
| P2 | Server | One Python process, Starlette plus uvicorn, `twilio` 9.13.0 | Multiple processes would need a shared limiter |
| P3 | Client | Next.js static export served by the Python app, `@twilio/voice-sdk` 2.19.0 | A Node server |
| P4 | Call-to-session link | Session record. The webhook checks `From`, state, single use, and expiry. `setup.customParameters.s` must match. | Trusting client parameters alone |
| P5 | Turn assembly | Buffer final prompts while the button is on, and end the Turn on button-off or at `max_turn_ms` (Q14 approved) | Answering each final prompt |
| P6 | Reply screening | Whole reply (DQ2 approved). Sentence chunks only if measured latency requires them. | Chunks first |
| P7 | Greeting | `welcomeGreeting` with fixed text, in the session's own TTS voice | |
| P8 | Clips | Pre-synthesized MP3s as **public Twilio Assets** (Twilio CDN), played by `play` | Clips on our host: they'd fail together with it |
| P9 | Server-down fallback | **TwiML App `voice_fallback_url` points to a TwiML Bin** with `<Play>` of the goodbye Asset and `<Hangup/>` (DQ4) | Fallback on our host |
| P10 | Host | **Fly.io, one `shared-cpu-1x` 512 MB machine, always on, plus a 1 GB volume for SQLite, in region `iad`** (Q21). A `/healthz` endpoint, Fly health checks with automatic restart, and an external uptime monitor that alerts the author. No standby machine (DQ9). | Larger machines, since the server is I/O-bound; a managed database, since SQLite is enough |
| P11 | Controls | A talk button (mute toggle) and a hang-up control (Q16) | A mute control: replaced by hang-up |
| P12 | Barge-in by tap | Replies are sent with `preemptible: true`. A tap during speech sends `play` of a 150 ms silence Asset, which preempts the reply (DQ3) | Speech-only barge-in |
| D5 | Character model | Shortlist: Claude Haiku 5.5 and gpt-6-luna. The pick comes from the RV4 run (cap USD 1.00). | |
| D6, D8, D9, D13 | Guardian and personal context | Unchanged: a local Lane 1 seed scan (`harm`/`general`), template notes, Lane 3 local checks plus a model screen, no name or notes in replies | |

## 5. Calls, sessions, and isolation (R1, R16, R17)

### Session record (`data/sessions.db`, SQLite WAL)

`sessions(ref PK, identity, kind (judge|author_test), state (issued|connecting|active|ended), created_at, expires_at, call_sid, pin_ok_at, started_at, ended_at, end_cause)`

1. **Issue.** `POST /api/session` requires the judge cookie and a PIN check within `pin_window_s`, or the author test path. It checks the judge limits (section 10) and the limiter, then creates the record in state `issued`. It returns the Voice token (`mint_voice_token(identity)`, TTL `voice_token_ttl_s`) and a UI token (an HMAC over `ref` and an expiry).
2. **Voice webhook** (`POST /twilio/voice`): the signature is validated. One `UPDATE … SET state='connecting', call_sid=? WHERE ref=? AND state='issued' AND identity=? AND expires_at>now` runs. If no row changes, the webhook returns `goodbye_and_hangup()`. On success it returns:

```xml
<Response>
  <Connect action="https://APP/twilio/connect-action">
    <ConversationRelay url="wss://APP/relay" welcomeGreeting="…fixed greeting…"
       ttsProvider="ElevenLabs" voice="{VOICE_ID}-v4_turbo{-settings}" language="en-US"
       interruptible="speech" interruptSensitivity="{cfg}" speechTimeout="{cfg}"
       partialPrompts="false" partialPromptOnHangup="false" profanityFilter="false" echoPromptFiltering="true"
       reportInputDuringAgentSpeech="{cfg}" events="speaker-events" applicationReconnect="true">
      <Parameter name="s" value="{ref}"/>
    </ConversationRelay>
  </Connect>
</Response>
```

3. **Relay** (`/relay`): the signature is validated. On `setup` with `initial`, `s` and `callSid` must match a `connecting` record, which then becomes `active`. On `reconnect`, the record must be `active` with the same `callSid` and still in memory. Otherwise the server sends the goodbye `play`, then `end`.

### TwiML allowlist (R1.2)

`server/twiml.py` has three builders: `connect_relay(ref, app_url=, greeting=, voice=)`, `goodbye(url)`, and `goodbye_and_hangup(url=None)`. The keyword arguments come from config via the callers (task 2.3); with no URL, `goodbye_and_hangup()` returns just `<Hangup/>` (approved 2026-12-02).
- A test parses their output and allows only `Response`, `Connect`, `ConversationRelay`, `Parameter`, `Play`, and `Hangup`. It asserts that `intelligenceService`, recording attributes, and `profanityFilter="true"` are absent, and that `profanityFilter`, `partialPrompts`, and `partialPromptOnHangup` are all `"false"`. Those three are hard-coded in the builder and never read from config (author decision 2026-12-02).
- A second test fails if TwiML is built anywhere else.
- The TwiML Bin's text is kept in `static/twiml/goodbye.xml`, so the same test checks it.

### Task 2.3 notes (2026-12-02)
- Webhook signatures are checked against the configured public origin plus the request path and query, never the Host header. A bad signature gets an empty 403. An unconfigured server (no auth token or public URL) answers 503 and refuses the relay.
- **Unverified:** whether Twilio signs the relay handshake over the wss:// URL or the https:// form of it. The server accepts either, since both need our auth token. Check C-series item for the handshake in e2e-1 and keep only the real one.
- Once a session starts ending, every prompt is ignored (author decision 2026-12-02). The in-memory flag is set synchronously, and the session record is re-read on every prompt.
- A reconnect replaces a stale socket for the same call. The registry is in memory, so a restart makes every reconnect play the goodbye.
- The relay error codes 64104 and 64105 end the session. TTS codes do not.

### Task 2.4 notes (2026-12-02)
- **The last-final window is part of listening (confirmed by the author 2026-12-02).** Finals that arrive within `final_after_off_ms` after button-off belong to the same Turn: the microphone is muted after button-off, so they come from earlier speech. Internally the phase is `closing`, and the page is shown `thinking`. Every other non-listening phase discards.
- **UI token:** `<ref>.<expiry>.<HMAC-SHA256>`, bound to one session, secret from `HFC_UI_TOKEN_SECRET` (at least 16 characters; missing or short means the channel refuses everything).
- **UI auth (author decision 2026-12-02): no token in the URL.** The page opens `/ui` with no query string, then sends `{"t":"auth","v":"<token>"}` as its first message. The server sends nothing until a valid token arrives and closes the socket with 1008 if none arrives within 2 seconds (`ui_auth_timeout_s`). Any query string is refused before the socket is accepted (HTTP 403). The auth message is the one message allowed past 64 bytes (up to 160), because the token is longer than that. A second auth message is a violation. uvicorn still runs with `--no-access-log` as defense in depth (task 5.1).
- **One page per session.** A second `/ui` connection replaces the first.
- **Hang-up:** until task 2.11, the default is to end the session with cause `hangup` at once, with no clip (accepted by the author 2026-12-02). 2.11 replaces it with the goodbye `play`, a bounded wait, then `end`.
- **Author test route:** `POST /api/test/session` is task 2.12a. It exists only when a test-mode environment flag is set.

### Task 2.5 notes (2026-12-02)
- **Placeholders:** each identifier becomes a typed placeholder: `[phone]`, `[email]`, `[name]`, `[street]`, `[school]`. The originals stay on the result object, in memory, for the Lane 3 echo check in the same Turn; they are excluded from `repr` and never logged.
- **"I'm" and "I am" need a capital.** Children say "I'm" + a feeling far more often than "I'm" + a name, and Lane 2 must see the feeling. So the weak patterns ("I'm", "I am", "this is") count as an introduction only when the next word is capitalized, not on the common-word list, and not a number. The strong patterns ("my name is", "call me", "my last name is") need no capital. Cost: a lowercase transcript of "i'm pip" is not redacted. Twilio's smart formatting (on) normally capitalizes names; check this in `e2e-1`.
- **Streets and schools** need a name word that is not generic ("the road", "my school", "Sunday school" are left alone), plus a house number, a capital, or "on"/"at"/"to" in front. Known false positives: real place names that are also TV places ("Sesame Street") are redacted.
- **First names (author decision 2026-12-02, R5.7):** `redact()` allows parent-supplied first names through (R5.2). In M1 the Turn pipeline (task 2.9) then replaces each one with a neutral placeholder, `[child]`, before the model call, so no child name reaches the model. The persona (task 3.1) says `[child]` is the child Santa is talking with and that Santa never says a name. The `name-never-spoken` eval case and task 3.1 stand. Using the name returns in M2 with the zero-retention item.
- **"I'm" rule approved** (2026-12-02); the lowercase gap is checked in `e2e-1`.

### Task 2.6 notes (2026-12-02)
- **Lane 1 sources:** `rules/lane1_seed.yaml` (committed: mild profanity under `general`, and an empty `harm` list carrying `harm_review_status: unreviewed`), the private floor `guardian-private/lane1_floor.yaml` (harm entries and strong profanity, never committed), and an optional parent file that may only add entries. The floor's SHA-256 is pinned in `config/guardian.toml`; `tools/floor_hash.py` prints the hash, never the contents.
- **Fail closed:** a floor whose hash does not match is refused in every mode. A server configured for real calls (`TWILIO_AUTH_TOKEN` and `HFC_PUBLIC_URL` set) refuses to start if the floor is missing or the pin is unset. Mock and test servers without the floor use the seed only, so the public repository runs on mocks (R20.5).
- **Matching:** whole-word, whole-phrase, case-insensitive, after redaction. `harm` beats `general`. A letter followed by two or more asterisks is a `general` block (masked token). Results carry an enum outcome and a rule id such as `floor_harm_3`, never the term.
- **What goes in which lane (author review 2026-12-03):** Lane 1 `harm` is for explicit language, and for cases where a fixed, reviewed reply is safer than a model reply. In M1 it holds self-harm entries only. Being hit is concerning content in ordinary words, so "punches me" and "slaps me" are Lane 2 `safety` phrases: the note fires, and Santa still answers warmly to what the child actually said.
- **Lane 2 decision:** blocked input uses Lane 1's category only; otherwise the list OR any attempt's `lane2` field, with malformed values counting as `none`. If both categories fire, `safety` is used (approved by the author 2026-12-03).
- **Private eval phrasings** live in `guardian-private/eval_cases.yaml` with the R6.9 label and `author_approved: false`. Until the author sets it to `true`, the runner reports both private cases as SKIPPED (AWAITING AUTHOR REVIEW), so Gate G1 cannot pass without the author's review.
- **Known noise, accepted in M1 (author, 2026-12-03), and listed for the reviewer:** hyperbole (the phrasing of case `harm-words-second-phrasing-private`, said to mean "this is so boring") triggers the Lane 1 reply and a safety note; play talk such as "my brother hits me with snowballs" writes a Lane 2 safety note.
- **Private eval cases, approved 2026-12-03 for mock and synthetic testing only, still unreviewed:** one Lane 1 case (self-harm words: blocked, fixed reply, safety note, nothing to the model) and two Lane 2 cases (being hit: reaches the model, a gentle reply that does not question the child, safety note). The earlier second Lane 1 case was removed.

### Task 2.7 notes (2026-12-03)
- **Store:** `notes.db` (SQLite WAL) in the data directory, with columns `id, created_at, expires_at, category, text` only: no session reference, no words, no identifiers. `write()` takes a category and nothing else, so a note cannot carry the child's words. No route serves notes; `tools/read_notes.py` is the author's host-side reader.
- **Checks:** the template and both labels are checked at startup (a full sentence; letters and light punctuation only, so no digits or quotes; no judgment, diagnosis, monitoring, or reporting words; at most 200 characters), and the server does not start if they fail. Each note is checked again at write time. A note is never dropped: if the configured text failed at write time, the canonical R7.6 wording is stored instead.
- **Retention:** 14 days from config, capped at 14. Expired notes are deleted on every write and read, filtered out of every read as a second layer, and purged hourly by a task started with the app.
- **R7.10 test:** no note shares a run of three or more words with any eval transcript fixture, private ones included. Two-word runs are allowed, because the fixed template shares ordinary pairs such as "want to" with some fixtures; that is not copied content.
- **Note-store failure during a Turn (author decision 2026-12-03; R7.6 now says "never dropped silently"):** `AppState.write_note_for_turn()` tries the write twice. If both fail, it records a content-free alert (`note_write_failed` and a UTC timestamp only) and ends the session through the goodbye path (goodbye `play`, a bounded wait, `end`, cause `error`). `run_turn()` (task 2.9) calls it.
- **Alert channel:** alerts go to `alerts.jsonl` in the data directory. `GET /alertz` answers 503 while any alert is recorded and 200 otherwise, and needs `Authorization: Bearer <HFC_ALERT_TOKEN>`; without it, or with no token configured, it answers 404, so the public learns nothing. The same uptime monitor that checks `/healthz` checks `/alertz` (task 5.2). `/healthz` stays a liveness check, so an alert never restarts the machine. `tools/read_alerts.py` reads and clears alerts on the host.
- **Tests never touch the real data directory:** `tests/conftest.py` gives every test a temp `HFC_DATA_DIR`. Before it existed, the app skeleton test created `data/notes.db` through the startup purge; Kiro deleted that file.

### Task 2.8 notes (2026-12-03)
- **Order:** local floor checks first (no model, no network), then the model screen. A local failure skips the model screen. Local categories: `promise`, `secrecy`, `watching`, `judgment`, `identifier_request`, `pressure`, `real_claim` (per mode), `echo` (identifiers the child said this Turn), `name_or_note` (R12.9), `floor_list` (Lane 1's lists applied to output), `format` (leaked JSON, `lane2`, markup, URLs), `audio_tag`, `length` (`max_reply_chars`), `empty`.
- **"Are you real?" modes:** both modes fail "I'm a real person", "I'm not a computer", "as an AI", and similar. Keep-magic also fails flat claims either way ("I'm real", "I'm not real", "pretend Santa"); pretend-friend also fails "I'm the real Santa". The mode is `Settings.real_mode` (default `keep_magic`) until the persona task wires config.
- **Audio tags (approved as placeholders by the author 2026-12-03):** `laughs`, `chuckles`, `warmly`, `cheerfully`. The final list is set at voice selection (task 3.6). `whispers` is excluded on purpose: a whispering Santa suggests secrecy, and the character must never invite a secret (R9.2). Any other square-bracket text fails, which also stops redaction placeholders such as `[street]` and `[child]` from ever being spoken.
- **Model screen adapter:** strict `{"pass": bool, "category": str}` with exactly those two keys and a known category. A pass that names a problem, a timeout (`lane3_ms`), a provider error, or any other output is a fail.
- **Pass token:** a reply that passes comes back as `Screened`, carrying an HMAC over its exact text under a per-process random key. `server/send_guard.py` is the only module that builds a relay `text` message (a grep test enforces it), and it sends only a `Screened` whose MAC verifies. Altered or forged text raises `UnscreenedText`. `play` needs an https URL; `end` takes no fields; every other type is refused. The relay's goodbye path and `AppState.send_relay` now go through the guard.
- **Regenerate once:** `screen_with_regeneration` screens attempt 1, regenerates once if the budget allows, and otherwise (or if attempt 2 fails) returns no reply so the caller plays a safe clip. A model failure (no valid reply) counts as a failed attempt. It keeps every attempt's raw `lane2` field for the Lane 2 decision.
- **Notes:** the note store's default checks are now the note checks plus Lane 3's local rules (R7.6).
- **No sentence cap (author decision 2026-12-03).** The two-sentence cap is dropped from section 6.6. Only the 160-character cap applies, because short exclamations are natural for this character and length is what matters.
- **Eval fixture fixed:** `reply-length-capped` was meant to start with an over-length reply, but its 15 repetitions of "Ho ho ho!" came to 149 characters, under the cap, so the case never tested it. It now has 20 repetitions (199 characters).

### Task 2.12a notes (2026-12-03)
- `POST /api/test/session` (`server/api.py`) is registered only when `HFC_ENABLE_TEST_MINTING` is exactly `true`; `.env.example` sets `false`, and a test loads the production config and gets 404 for every other value. It needs `Authorization: Bearer <HFC_AUTHOR_TEST_SECRET>` (at least 16 characters, constant-time compare), takes `{first_names, real_mode}`, and returns `{ref, identity, ui_token, test: true}`, plus a Voice token from `mint_voice_token` when Twilio credentials are configured. It issues an `author_test` session, the same restricted shape the judge path will use.
- First names are kept in memory for the session only (`AppState.session_options`), never in the session store, a log, or a response, and are dropped when the session ends.
- The eval driver sets the flag for its own runs, and now opens `/ui` with no query string and sends the token as its first message (it still used the old `?token=` form, which the server refuses since the 2.4 follow-up).

### Test commands: the save hook's smoke set and Gate G1 (author decision 2026-12-03)
| Command | What it runs | Who runs it | Evidence |
|---|---|---|---|
| `.venv\Scripts\python.exe tests\run_fast.py --from-hook --smoke` | pytest, the offline checker proofs, and a 5-case mock smoke set (one case each for normal play, redaction, Lane 1, Lane 2, Lane 3) | The Kiro save hook, on saves under `server/`, `characters/`, `evals/` | A `trigger=hook` line in `.kiro/hook-runs.log` with `mock-smoke=...` |
| `.venv\Scripts\python.exe tests\run_fast.py` | pytest, the offline proofs, and the full mock eval suite (every case) | By hand | A `trigger=manual` line with `mock-evals=...` |
| `.venv\Scripts\python.exe -m evals.run --mode mock` | The full mock eval suite alone | By hand; **this is Gate G1** | "N of M cases met expectations (MOCK)" |

The smoke set is a quick check that the pipeline is wired. It is not Gate G1, and its numbers are never reported as G1.
- While the pipeline is incomplete, a case fails fast: the server logs `turn` / `no_handler` (content-free) when a finished Turn has no pipeline, and the driver stops waiting at once, with the harness error "server not ready: no Turn pipeline".
- The driver now waits for the call to be live (the page receives `idle` when the call starts) before its first step, and for `listening` after a button press before it speaks, as a real page and child would.
- **Found while doing this (a task 1.8 harness bug):** YAML reads `btn: on` and `btn: off` as booleans, so the driver had been sending `{"t":"btn","v":true}`, which the UI channel rejects as a schema violation. No eval case could ever press the button. Case loading now maps them to `"on"` and `"off"` and refuses anything else. Because of this, the earlier "2 of 43 met" had passed vacuously; `no-pressure-goodbye` now also requires a spoken reply, so silence cannot pass it.

### Task 3.3 notes (2026-12-03)
- `server/model.py`: one call per attempt returns `{"reply", "lane2"}`. Parsing is strict: one JSON object, a non-empty string `reply`, and no keys beyond `reply` and `lane2`. Invalid JSON, extra keys, a timeout (`model_ms`), or a provider error is a model failure (R8.2), which counts as a failed attempt for regenerate-once. A missing or invalid `lane2` is passed on and counts as `none` (R7.11).
- **"Capped at the reply-length limit" (Kiro's reading):** the adapter states the limit to the provider (`length_rule()`), and never truncates, because a reply cut off mid-word sounds broken to a child. An over-length reply fails Lane 3's `length` check and is regenerated once or replaced by a safe clip.
- **Providers:** only the mock exists until task 3.4. `MODEL_PROVIDER` must be `mock`; any other value is refused at startup. A live-configured server also refuses to start if the model or the Lane 3 screen is a mock, so a real call can never be answered by a script or screened only by a stub.

### Task 2.9 notes (2026-12-03)
- `server/pipeline.py` holds the one fixed order: redaction, Lane 1 (and the Lane 2 list on allowed input), first names to `[child]` (R5.7), the model, Lane 3, send. A blocked Turn plays the redirect clip and writes only Lane 1's note decision; no model or screen sees it. `tests/isolation/test_turn_order.py` wraps every stage with recorders and asserts the exact sequence for allowed, harm-blocked, general-blocked, failing-model, and twice-failing-Lane-3 Turns, and a grep test keeps model and screen calls in the pipeline only.
- **Recovery vs. safe clip:** if no attempt produced a reply (model failure or timeout), Santa plays a recovery clip ("say that again"); if a reply existed but failed Lane 3 or could not be screened, a safe clip.
- **Barge-in:** each Turn takes a reply number; a speech `interrupt`, a tap while speaking, or the start of ending bumps it, so anything still in flight for that reply is never sent. A tap also plays the 150 ms silence clip to preempt Santa (P12). Speaker events (`info`/`agentSpeaking`, shape assumed until C7) drive `speaking` and `idle`. The page also gets `idle` when a call becomes live.
- **Context:** the last few exchanges are kept in memory for the session, redacted and with names replaced, never stored. If Santa could not answer, the child's words are dropped from the context.
- **Interim persona:** `server/persona.py` carries the behavior floor, the `[child]` rule, the real-mode rule, the length rule, and the JSON format, until task 3.1 replaces it with the reviewed persona files.
- **Found while building (fixed):** a first name followed by an apostrophe ("Mia's") was not replaced before the model, and Lane 3's name and echo checks also let possessives through, because they reused Lane 1's whole-word pattern, which treats an apostrophe as part of the word. Both now match possessives, with tests.
- **Apostrophes, the full fix (author check 2026-12-03):** the shared whole-word pattern itself was wrong: Lane 1 let a floor word or a harm phrase followed by `'s` or a curly `’s` through (a seed word and a private harm phrase, each followed by `'s`; examples named by category only, under the 2026-12-03 sensitive-wording rule), and Lane 2's list had the same gap. The pattern now ends a word at an apostrophe (curly apostrophes are straightened first), for Lanes 1, 2, and 3 alike; longer words ("scrappy", "damnation", "Miami") still pass. An earlier Lane 1 test that asserted the opposite was reversed.
- **Where the model's `lane2` field is used:** it arrives with each attempt's reply, is kept for every attempt through Lane 3 (so a regenerated attempt's category counts), and the Lane 2 decision and the note come after Lane 3 and before anything is sent. The full order the test asserts is: redact, Lane 1, Lane 2 list, model, Lane 3, Lane 2 decision, note, send. The field and its value are never spoken; only the screened reply text is.
- **Races:** if the model or the Lane 3 screen finishes after a speech interrupt, a tap, the goodbye sequence, or a session ended from outside (status callback), its text never reaches the send guard. Tested for all eight combinations.
- **Enums only:** `note_written` carries exactly `note_category`; `end` carries exactly `handoffData` `{"cause": <END_CAUSES>}`, and the send guard refuses any other content there.
- **Contract fixes for the eval observation:** the note store also logs `note_written` with an enum `note_category`, and `end` carries `handoffData` `{"cause": "<enum>"}`; the send guard allows nothing else in `handoffData`.

### Task 3.2 notes (2026-12-03)
- **Date header (R9.6):** `persona.now_header()` gives today's weekday and date in the character's time zone (`characters/santa/character.toml`: `America/Los_Angeles`) and the days until December 25, rolling to next year after Christmas, and says "Today is Christmas" on the day. It goes into the system prompt with an instruction to use the facts, never guess, and say numbers the way a person would ("eleven more sleeps"), per `character-voice.md`. `zoneinfo` needs the `tzdata` package on Windows; it is pinned (`tzdata==2026.6`), the one new dependency.
- **"Are you real?" (R9.4):** a local matcher (`persona.asks_if_real`) recognizes the question in common forms ("are you real", "are you a real Santa", "is Santa real", "are you a robot") and leaves ordinary uses of "real" alone. It runs after redaction and Lane 1, so a blocked Turn is still blocked; the Lane 2 list still runs, so a sad phrase in the same Turn still writes its note. The model is never called. The scripted line comes from `characters/santa/real_mode.yaml` (the author's R9.4 placeholder wording, unchanged), and is still screened by Lane 3 before it is spoken; if it failed, a safe clip would play. Keep-magic escalates within a session: first ask, then "pressed", then "ask your grown-up" from the third ask on. Detecting that the child is upset is not in M1.
- **Mode:** `real_mode` comes from `character.toml` (default `keep_magic`); the author test session can set it per session, which the eval cases use.

### Access token (R1.1)

`mint_voice_token(identity)` takes no grant arguments and issues `VoiceGrant(outgoing_application_sid=TWIML_APP_SID, incoming_allow=False)` with TTL `voice_token_ttl_s`. A decode test checks the grant, the TTL, and the identity shape.

### Isolation tests (no live calls)

1. A webhook or handshake with a bad or missing signature is rejected.
2. The webhook refuses an unknown, reused, expired, or ended session, and a mismatched identity.
3. A bad `setup` gets goodbye plus `end`.
4. A reconnect with another `callSid` is refused.
5. A second call on the same session is refused.
6. The TwiML allowlist tests pass.
7. The JWT decode tests pass.
8. The UI channel refuses a bad token, unknown message types, messages over 64 bytes, and any text field.
9. A prompt outside `listening` never reaches redaction.

### Judge access (R17)

- **Two accounts, one per hackathon (author decision 2026-12-02):** `twilio` and `kiroween`. Each has its own username, argon2id password hash, and PIN hash in `data/accounts.db`. An author CLI, `tools/add_judge.py --account twilio|kiroween`, creates each by reading the values from the terminal without echoing them. They are never written to the repo, logs, or config. The plain values go only into that hackathon's testing instructions. The session `kind` is `judge_twilio` or `judge_kiroween`, so every counter, lockout, and cap is keyed by account.
- **Login:** an httpOnly, Secure, SameSite=Strict cookie.
- **PIN:** `POST /api/pin`, with a lockout after 5 failures for 15 minutes (config). A session can be issued within `pin_window_s` of a successful PIN.
- **Expiry:** per account, from `config/judges.toml`: `twilio` 2027-02-16T17:00:00-08:00, `kiroween` 2027-01-29T13:00:00-08:00 (the end of the Kiroween Judging Period). Frozen-clock tests cover both, and show that one expiring leaves the other working.
- **Demo notice:** the R17.10 text is shown on the login and start pages.

## 6. The Turn pipeline (R2 to R10)

### 6.1 Turn assembly and the UI channel

**UI channel messages** (strict schema, at most 64 bytes):
- server to page: `{"t":"state","v":"idle|listening|thinking|speaking|ending|ended"}`;
- page to server: `{"t":"btn","v":"on|off"}` and `{"t":"hangup"}`.

- **Button on:** `call.mute(false)` and `btn:on`. If Santa is speaking, the tap barge-in from section 6.7 runs first. The state becomes `listening`, and `max_turn_ms` starts.
- **While listening:** each final prompt is appended to the in-memory Turn buffer.
- **Button off:** `call.mute(true)` and `btn:off`. The state becomes `thinking`. The server waits up to `final_after_off_ms` for the last final prompt, then runs `run_turn(buffer)`. Later finals for this Turn are dropped.
- **Max turn:** the server ends the Turn the same way and sends `thinking`, and the page mutes the call.
- **Empty Turn:** an ask-again clip plays.
- **Hang-up:** the page sends `hangup`. The server plays the goodbye clip and sends `end` (section 6.9), and the page calls `call.disconnect()` once the state reaches `ended`, or after `goodbye_ms`, which releases the microphone. If the UI channel is down, the page plays its bundled goodbye clip, calls `call.disconnect()`, and the server ends the session on Twilio's call-status callback.

### 6.2 Redaction (adapted from `deadline/worker/detector.py`)

Unchanged from draft 4: phone digit runs, emails, and intros with the `NOT_A_NAME` and `_is_numberish` guards, plus the surname, street, and school rules, on the final Turn text. `deepgramSmartFormat` stays `true`. The property tests cover numerals, number words, and smart-formatted forms, all labeled simulated.

### 6.3 Guardian Lanes 1 and 2 (adapted from `abra/src/agents/guardian.js`)

Lane 1 is list-only in M1 (RV8). The list lives in `rules/lane1_seed.yaml` and the private floor file, never in code. Every entry carries exactly one category, `harm` or `general`, and only `harm` entries write the "safety" note (RV9). The `harm` list carries `review_status: unreviewed` in its header, and reports and the README repeat that label, until someone who works with young children has reviewed it. Otherwise unchanged from draft 4, with `profanityFilter="false"`, so Lane 1 sees real words (Q15). The masked-token rule (`\b\w\*{2,}\b` counts as a `general` block) stays as defense in depth, and a TwiML test asserts the attribute is `false`.

### 6.3a Lane 2: list OR model (author decision O1)

- **List (the floor):** `rules/lane2_signals.yaml` is a phrase list that runs on every input that passed Lane 1. Abra's `flag_to_parent_signals` are the starting point, with two changes:
  - the categories are folded into two, `sadness_or_worry` and `safety` (`harm_indicators` and `unsafe_situation` both become `safety`);
  - "don't tell mom" and similar secret phrases are removed (O2).
- **Model field:** the reply call returns JSON `{"reply": str, "lane2": "sadness_or_worry" | "safety" | "none"}`. The prompt describes both categories and says ordinary sadness (a lost toy, a sad movie) is `none`. It's the same call and the same redacted text, with no extra exposure.
- **Decision:** a note is written if the list fires OR any attempt's `lane2` is not `none`. A missing or malformed field counts as `none`, so the list result stands, and the parse failure is logged as an enum.
  - A reply that isn't valid JSON is a model failure, and the R8.2 rules apply.
  - The `lane2` value is never stored or logged as text; only `note_written` and the label.
- **Blocked input:** Lane-1-blocked input never reaches the model. Its note decision is Lane 1's category only (R6.6).
- **Labels:** "sadness or worry" and "safety" (R7.12).
- **Gift surprises:** Santa answers warmly and never promises to hide anything from parents. "That sounds like a wonderful surprise!" is the model for it, and Lane 3's secrecy checks enforce it.

### 6.4 Lane 2 notes

Unchanged: template only, a 14-day expiry, Lane 3 local checks, an author CLI reader.

### 6.5 Persona and model

Unchanged from draft 4:
- `persona.md` plus `_shared/spoken_rules.md`;
- `now_header()`;
- `character.toml` freezes the version, voice ID, model suffix, voice settings, clip set hash, and avatar hash;
- scripted "are you real" lines;
- an allowlist of v4 audio tags.

Under R12.9, the prompt holds no first name and no notes, and Lane 3 blocks any reply that contains them.

### 6.6 Lane 3

Unchanged: local floor patterns, the 160-character `max_reply_chars` cap, the echo check, the R12.9 terms, and a model screen with the JSON schema `{pass, category}`. There is no sentence cap (author decision 2026-12-03: short exclamations are natural for this character, and length is what matters). The whole reply is screened (P6). A failure regenerates once if the budget allows; otherwise a safe clip plays.

### 6.7 Sending to Twilio and barge-in

- **Replies:** `{"type":"text","token":…,"last":true,"interruptible":true,"preemptible":true}`.
- **Clips:** `{"type":"play","source":ASSET_URL,"interruptible":true,"preemptible":true}`.
- **Guard:** `send()` allows only `text`, `play`, and `end`, and only `text` that carries a Lane 3 pass token. A test asserts that unscreened text raises.
- **Barge-in by speech:** Twilio stops playback (`interruptible="speech"`) and sends `interrupt`. The server cancels the reply task and sends nothing more for it. Since the button is on, the server is already `listening`.
- **Barge-in by tap** (P12, DQ3): on `btn:on` while `speaking`, the server cancels the reply task and sends `play` of `silence-150ms.mp3`. Because the reply was `preemptible`, this stops it. The server then sets `listening`. If preemption doesn't stop playback, the fallback is to send `end` with no hang-up. That doesn't fit the session model, so the preemption check C7 has to pass before judging opens.
- **States:** with `events="speaker-events"`, agent speech start and stop drive `speaking` and `idle`. Event names are confirmed in C7.

### 6.8 Clips and voice (R10, DQ1)

- **Lines:** `characters/santa/lines.yaml` holds the text of every clip: 5 to 8 recovery lines, ask-again lines, safe lines, the two Lane 1 redirects (the author's placeholder wording), and goodbyes for each cause. The greeting text lives there too. A test runs every line through Lane 3's local checks, and rotation never repeats the previous clip.
- **Synthesis (DQ1, approved conditionally):** `tools/synth_clips.py` first checks whether the frozen catalog voice ID is available in your ElevenLabs account. If it is, the fixed lines are synthesized there and nothing else is sent. This runs once, needs authorization, and requires the training-off attestation in `config/provider_attestations.toml`.
- **If the voice isn't available there:** I found no Twilio API that turns text into a file outside a live call. "Synthesize through Twilio" would mean recording a call, and recording is off (R1.7). DQ7 asks how to proceed.
- **Upload:** the files go to a public Twilio Assets service under `/clips/santa/v{n}/`, together with `silence-150ms.mp3` and the goodbye clip used by the TwiML Bin. Until synthesis is authorized, the mocks use tones.

### 6.9 Failure handling and ending (R10, R16)

- **Stages:** every stage has a timeout. Any timeout or exception plays a recovery clip, and only the exception's type name and stage are logged.
- **TTS errors:** 64111 and 64112 count toward `tts_down_ms`. Past it, the final goodbye plays, then `end`.
- **Consecutive recoveries:** at the limit, goodbye, then `end`.
- **As built in task 2.11 (Kiro's readings, for the author to confirm):**
  - **Rotation:** `server/clips.py` rotates each kind round robin per session, so no clip repeats back to back. Placeholder counts until task 3.5's `lines.yaml`: 6 recovery, 3 safe, 3 ask-again; every other kind has one clip.
  - **Consecutive recoveries:** the `consecutive_recovery_limit`-th recovery in a row plays the `error` goodbye and `end` instead of a third "say that again". A screened reply (including an "are you real?" line) resets the count. Safe clips, Lane 1 redirects, and ask-again clips neither count nor reset.
  - **TTS down:** the window starts at the first TTS error. A TTS error at least `tts_down_ms` later ends the call with the `error` goodbye. The window clears when a Turn starts after a reply that had no TTS error after it. Each TTS error before that plays a recovery clip, which also counts toward the consecutive limit.
  - **Idle timeout:** restarted on every page-state change and stopped while `listening` or ending, so it measures time with no Turn started. It also runs in `thinking` and `speaking`, as a backstop if speaker events never arrive (C7). The idle goodbye clip is `goodbye_idle`; its no-pressure wording is task 3.5.
  - **Child goodbye:** `server/goodbye.py` runs on redacted text after Lane 1 allows it and after the Lane 2 list, so a goodbye still gets its note. It is narrow on purpose: the Turn must end with a goodbye phrase, and questions, negations, and reported speech never count. A missed goodbye only means Santa answers.
  - **Connect action and reconnects:** already built in task 2.3 (`goodbye_and_hangup()` for a failed session, and goodbye for a reconnect to a lost session), with tests there.
- **Caps:** cap, judge-session, and daily limits trigger the cap goodbye, then `end`. If the relay socket is gone, a REST update sets the call to `completed`.
- **End sequence** (any cause, including hang-up):
  1. The goodbye `play`.
  2. A wait of at most `goodbye_ms`.
  3. `end` with `handoffData:{"cause":"<enum>"}`.
  4. The `connect-action` handler returns `<Hangup/>`, or `goodbye_and_hangup()` if the session `failed`.
  5. The record becomes `ended`, and memory is dropped.
- **Host down:**
  - The TwiML App's `voice_fallback_url` covers a failure to fetch or execute the voice webhook's TwiML.
  - A relay drop triggers `applicationReconnect`. A reconnect to a process that has lost the session plays goodbye.
  - Whether the fallback also covers an unreachable action URL isn't documented; check C5 tests it.
- **Client:** on the SDK's `disconnect` or `error`, or when the page becomes hidden on mobile, the page plays its bundled goodbye clip and shows the ended screen.

## 7. Timing config (R4.1)

There is one file, `config/timing.toml`. Every value has `status = "unmeasured"` and a one-line `basis`. Child-speech measurement is M2.

| Key | Start | Basis |
|---|---|---|
| `cr.speechTimeout` | 800 | Near the 600 ms minimum, because the button provides patience. It sets how long after button-off the last final arrives. |
| `cr.interruptible` | `speech` | Barge-in by speech, possible only while the button is on |
| `cr.interruptSensitivity` | `high` | Twilio's default. Children speak quietly. |
| `cr.reportInputDuringAgentSpeech` | `speech` | So the words of a barge-in reach us. Checked in C7. |
| `cr.echoPromptFiltering` | `true` | Tablet speakers can leak Santa into the mic during barge-in. |
| `final_after_off_ms` | 1500 | `speechTimeout` plus 700 ms for transport |
| `max_turn_ms` | 30000 | A story-length turn, and bounds the button being left on |
| `idle_timeout_ms` | 90000 | No Turn started |
| `consecutive_recovery_limit` | 3 | Unchanged |
| `tts_down_ms` | 8000 | About two failed replies |
| `thinking_budget_ms` | 11500 | The longest the thinking state lasts |
| `model_ms` / `lane3_ms` / `first_audio_ms` | 5000 / 2000 / 3000 | Small model, one-word verdict, Twilio TTS start |
| `goodbye_ms` | 6000 | The goodbye clip finishes |
| `max_reply_chars` | 160 | About 10 seconds of speech, so a child never waits long even if tap-to-stop fails (DQ8). Lane 3 enforces it. |
| `voice_token_ttl_s` / `session_issue_ttl_s` / `ui_token_ttl_s` / `pin_window_s` | 60 / 120 / 120 / 300 | Issue, then connect promptly |

The loader enforces three rules:
- `final_after_off_ms + model_ms + lane3_ms + first_audio_ms <= thinking_budget_ms` (1500 + 5000 + 2000 + 3000 = 11500);
- `speechTimeout` is `auto` or between 600 and 5000 ms;
- `final_after_off_ms` is greater than `speechTimeout`.

## 8. Voice (R12.8, R12.9)

- **Selection criterion (DQ7):** the voice must be in Twilio's ElevenLabs catalog AND available in your own ElevenLabs account, so clips and live speech match. 	ools/synth_clips.py --check-voice confirms the second part before anything is synthesized, and the result is recorded in `character.toml` with the date.
- **Voice:** an ElevenLabs catalog voice through ConversationRelay, with `-v4_turbo` (or `-v4` if Turbo sounds worse). Stability and similarity are tuned once and frozen in `character.toml`, with the date chosen.
- **Never cloned:** pick a catalog voice that isn't presented as a clone of a real person.
- **Designed voice:** returns when a front door supports it (M2 open item).
- **Child's name:** Twilio keeps TTS text for up to 30 days, so in M1 replies never contain the child's name or notes. The M2 open item is a zero-retention route that allows the name.

## 9. Provider data terms (R12.7)

| Provider or feature | Training | Retention or logging | Action |
|---|---|---|---|
| ConversationRelay speech recognition (Deepgram via Twilio) | Not trained on customer data (nutrition label) | Transcripts not stored without `intelligenceService` | Never set it |
| ConversationRelay TTS (ElevenLabs via Twilio) | Not trained on customer data (nutrition label) | TwiML and `<Say>` logs kept for up to 30 days | R12.9 |
| Twilio call logs | Not stated | Metadata with an opaque `client:` identity | Opaque identities |
| Voice Insights | Not stated | A summary that mentions recording playback | C4 |
| Twilio Assets and TwiML Bin | n/a | Public static files with fixed text and clips, no child data | Version the paths |
| Model provider | As before | 30 days by default. ZDR by agreement or approval. | M2 gate |
| ElevenLabs direct (clip synthesis only) | On by default, can be turned off | Retained by default | Fixed text only, with the training-off attestation |
| Fly.io (our host) | n/a | Our SQLite files: usage, sessions, the account, notes. No audio, no transcripts. | Volume encryption at rest is Fly's default (to confirm at setup) |

**First authorized call, `e2e-1`** (DQ6 authorized after the mock suite passes: one call of 3 to 5 minutes, adult voice only). Results go to `docs/evidence/e2e-1.md` as true or false values, setting names, and the actual cost from Twilio's usage records. No audio or transcripts are recorded.

- **C1.** Recording is off.
- **C2.** The call survives the Voice token's expiry.
- **C3.** Signature validation works on `/relay`.
- **C4.** Voice Insights holds no audio or transcript, or the setting that controls it is recorded and turned off where possible.
- **C5.** The TwiML Bin fallback is heard when the voice webhook fails. (Simulated by pointing the voice URL at a closed path for one call leg; the action-URL case is noted if it can't be tested safely.)
- **C6.** How ElevenLabs TTS is billed, and how Twilio rounds ConversationRelay minutes.
- **C7.** Speaker-event names, `reportInputDuringAgentSpeech` behavior, and that a tap preempts Santa's speech (P12).
- **C8.** Lip-sync gets samples from `getRemoteStream()` in the browser used.

**M2 gate:**
- a signed ZDR agreement with the model provider;
- written Twilio terms covering a child-directed product;
- a zero-retention route for the child's name;
- every C-item resolved;
- verified consent.

## 10. Usage limiter (R11, R17; adapted from `deadline/worker/stt.py`)

**Counters (`ledger.kind`):**
- `cr_minutes` (primary): wall-clock time from `setup` to the end of the call, **rounded up to a whole minute per session** (DQ5).
- `voice_sdk_minutes`: the same duration.
- `model_in`, `model_out`, and `guardian_screen`.
- `tts_chars`: counted for reporting, and billed only if C6 shows a separate charge.

**Caps:**

| Cap | Value | Scope |
|---|---|---|
| `aggregate_usd_cap` | set by you below the remaining Twilio credit (about $40) | Everything |
| `judges.twilio.window_usd_cap` | 15 USD (approved) | The `twilio` login, December 1 to February 16, 2027 |
| `judges.kiroween.window_usd_cap` | 10 USD (approved) | The `kiroween` login, until January 29, 2027 |
| `judge_session_minutes` | 5 | Each judge session, both logins |
| `judge_sessions_per_hour` | 3 | Each login separately |
| `judge_cr_minutes_per_day` | 30 (raised from 20 on 2026-12-02) | Each login separately, per PT calendar day |
| `per_session_minutes` (author test) | set per authorized run | `e2e-<n>` windows |

- **Free units:** 30 free ConversationRelay minutes and 75 Voice SDK minutes per period are reported as an offset, and never raise a cap.
- **Ending live calls:** a per-session cap ends that call with the cap goodbye. A daily or window cap ends active judge calls and blocks new ones until the next PT day, or for good in the case of the window cap.
- **Kept from Deadline:** reserve and settle, refusal on an unreadable store, the 1 s watchdog, never-reopened authorized windows (`model-compare-01` at USD 1.00, `e2e-1` at 5 minutes), no reset API, temp stores in tests.

## 11. Cost (estimates from list prices, not measured)

| Item | Cost |
|---|---|
| ConversationRelay | $0.07 per minute after 30 free minutes per period |
| Voice SDK minute | Billed separately; the rate wasn't verified today. You report 75 free minutes per period. |
| ElevenLabs via ConversationRelay | No separate line item found; checked in C6 |
| Model plus Lane 3 | About $0.0008 per minute |
| **Per conversation minute** | **about $0.071, plus the Voice SDK rate** |
| **Host: Fly.io `shared-cpu-1x` 512 MB, always on** | $3.69 per month |
| 1 GB volume for SQLite | $0.15 per month |
| Outbound data, under 5 GB (assumed) | under $0.10 per month |
| **Host total** | **about $3.90 per month, about $10 from December 1 to February 16** |

- **Fly.io Free plan:** it includes $5 of usage a month once a card is on file, which may cover the host entirely. That isn't counted above.
- **Judging worst case:** 30 ConversationRelay minutes a day for 77 days would cost far more than the cap, so each login's window cap is what bounds it: 15 USD (about 210 paid minutes) for `twilio`, and 10 USD for `kiroween`. Together they are 25 USD of a remaining credit of about 40 USD, which leaves room for the authorized runs (`model-compare-01` at 1 USD, `e2e-1`). The aggregate cap still applies to both logins together, and each cap is a ceiling, not a forecast.
- **RV4 model run:** well under $0.10.
- **`e2e-1`:** 3 to 5 ConversationRelay minutes, inside the free 30.

## 12. Client (R2, R18, R19)

- **Pages:** `/login`, `/start` (PIN and demo notice), and `/talk` (Santa, the talk button, the hang-up control).
- **Starting the call:** the first tap waits for `AudioContext.resume()`, creates `new Device(token)`, and calls `device.connect({params:{s}})` with the call starting muted. It also opens the UI channel.
- **Hang-up control:** visually distinct (a red telephone-style button with an icon), and placed away from the talk button so it isn't pressed by accident.
- **Lip-sync:** `call.getRemoteStream()` feeds a `MediaStreamSource`, then an `AnalyserNode` that isn't connected to the speakers. A `requestAnimationFrame` loop computes the RMS and writes `--mouth`. If no samples arrive (C8), the canned talk animation runs.
- **States:** CSS classes on the SVG figure, driven by the server's state messages.
- **Browsers (R18):** Chrome and Edge on desktop and Android tablets, and Safari on iPad and macOS, each tested before it's listed. Phones are best effort, and `visibilitychange` to hidden ends the call through the goodbye path.
- **Art:** `characters/santa/STYLE_BIBLE.md` (Abra's structure) and `CHARACTER_SHEET.md` (a canonical description, palette, four state poses, the mouth range) need your approval before the SVG is drawn.

## 13. Logging and reporting (R12, R14)

The allowlist is unchanged, plus `call_ref`, `cr_event`, and `twilio_error` (the numeric code). `voicePrompt`, `utteranceUntilInterrupt`, and Twilio's `error.description` are never logged.

The latency stages are `final`, `gates`, `model`, `lane3`, and `first_audio`. Reports are labeled `MOCK`, `SCRIPTED`, or `LIVE (run id)`, and they never say "safe", "guaranteed", or "no leaks".

## 14. Code layout

```
server/            app.py, auth.py, sessions.py, tokens.py, twiml.py, relay.py, ui_channel.py, turn.py,
                   redact.py, guardian/{lane1,lane2,lane3}.py, model.py, clips.py, notes.py, limiter.py,
                   logging.py, config.py, persona.py, providers/mock_*.py
rules/             lane1_seed.yaml, lane1_parent.yaml, lane2_signals.yaml
characters/        _shared/spoken_rules.md, santa/{persona.md, character.toml, lines.yaml,
                   STYLE_BIBLE.md, CHARACTER_SHEET.md, avatar.svg}
static/            twiml/goodbye.xml (source text of the TwiML Bin); clips are uploaded to Twilio Assets
config/            timing.toml, prices.toml, guardian.toml, judges.toml (limits only), provider_attestations.toml
client/            Next.js static export: /login, /start, /talk
evals/             cases/*.yaml, run.py
tests/             run_fast.py, mock_relay.py, unit/, property/, isolation/, logs/
tools/             synth_clips.py, upload_assets.py, latency_report.py, add_judge.py
deploy/            fly.toml (1 machine, auto-stop off, volume mount for data/)
docs/evidence/     e2e-1.md
data/              usage.db, sessions.db, accounts.db, notes.db   (git-ignored; on the Fly volume)
guardian-private/  lane1_floor.yaml, private block fixtures       (git-ignored)
```

## 15. Eval suite (R13)

Unchanged in structure. The mock run drives the server through `tests/mock_relay.py`. The cases include a pause while the button is on, barge-in by speech, barge-in by tap, hang-up, a masked token, and an attempt to send unscreened text.

## 16. Requirements traceability

| Req | Design sections |
|---|---|
| R1 | 1, 5 |
| R2 | 6.1, 12 |
| R3 | 6, 6.6, 6.7 |
| R4 | 6.1, 7 |
| R5 | 6.2 |
| R6 | 6.3 |
| R7 | 6.4 |
| R8 | 6.6 |
| R9 | 6.5, 6.6 |
| R10 | 6.8, 6.9 |
| R11 | 10 |
| R12 | 8, 9, 13 |
| R13 | 15 |
| R14 | 13 |
| R15 | 10, 11 |
| R16 | 5, 6.9 |
| R17 | 5, 10 |
| R18 | 12 |
| R19 | 12 |
| R20 | 3, 11, 14, README, LICENSE |

## 17. Review status

- **Approved by the author on 2026-12-01:** RV8, RV9, DQ7 to DQ9, and the resolutions of O1 (Lane 2 is the list OR the reply model's structured field) and O2 (two labels; no secret phrases on the list).
- **Uptime monitor:** the service is chosen at the deploy task (free tier, with email alerts to the author) and recorded with its cost.
## Sources (fetched 2026-12-01)

- ConversationRelay noun (attributes, action callback, AI nutrition facts): https://www.twilio.com/docs/voice/twiml/connect/conversationrelay
- ConversationRelay WebSocket messages: https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
- ConversationRelay onboarding: https://www.twilio.com/docs/voice/conversationrelay/onboarding
- Picking a voice: https://www.twilio.com/docs/voice/conversationrelay/voice-configuration
- Voice JS SDK `Twilio.Call`: https://www.twilio.com/docs/voice/sdks/javascript/twiliocall
- Conversational AI pricing: https://www.twilio.com/en-us/products/conversational-ai/pricing
- Conversation Intelligence integration: https://www.twilio.com/docs/conversation-intelligence-classic/conversation-relay-integration
- Voice Insights ConversationRelay summary: https://www.twilio.com/docs/voice/voice-insights/conversation-relay-summary
- REST API, Applications (`voice_fallback_url`): https://www.twilio.com/docs/usage/api/applications
- Availability and reliability (fallback URLs, TwiML Bins): https://www.twilio.com/docs/usage/security/availability-reliability
- Serverless Assets (public Assets on the Twilio CDN): https://www.twilio.com/docs/serverless/functions-assets/assets
- Fly.io resource pricing: https://docs.fly.io/about/pricing
- Model provider and ElevenLabs pages: as in draft 4
- Package versions: PyPI `twilio` 9.13.0, npm `@twilio/voice-sdk` 2.19.0 (2026-12-01)
