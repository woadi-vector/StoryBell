"""The Turn pipeline: `run_turn()`, barge-in, and speaker events (task 2.9; R3.1 to R3.6, R2.5, R5.7, R7.11).

The order is fixed (R3.1) and asserted by tests/isolation/test_turn_order.py:

    final transcript -> redaction -> Lane 1 (+ the Lane 2 list on allowed input) -> child goodbye? -> are you real?
        -> first names to [child] (M1) -> model -> Lane 3 -> Lane 2 decision and note -> send

Rules this module keeps:
- Nothing reaches the model before redaction and Lane 1 (R3.3). Lane-1-blocked text never reaches any model (R6.6):
  a blocked Turn plays the fixed redirect clip and writes Lane 1's note decision only.
- In M1, parent-supplied first names are replaced with `[child]` before the model call (R5.7). Lane 3 still
  refuses any reply that says a name (R12.9).
- Only Lane-3-passed text or a clip is ever sent (R3.4, R3.7); replies go out `preemptible` (design 6.7).
- The note decision uses every attempt's `lane2` field (R7.11), and a note that cannot be stored ends the session
  through the goodbye path (R7.6).
- A reply is tied to the Turn that asked for it: a barge-in (speech `interrupt`, or a tap while Santa speaks)
  invalidates it, so nothing more is sent for that reply (R3.5). A tap also sends the 150 ms silence clip, which
  preempts Santa's speech (P12).
- If the model never produced a reply, Santa plays a recovery clip ("say that again"); if a reply existed but
  failed Lane 3 or could not be screened, a safe clip (R8.2, R10.1). Any unexpected error plays a recovery clip.
- Task 2.11: clips rotate so none repeats back to back (R10.5). At `consecutive_recovery_limit` recoveries in a row
  Santa says goodbye instead (R10.8); a spoken reply resets the count. TTS errors that keep coming for
  `tts_down_s` end the call with the goodbye (R10.7). A child's goodbye, recognised on redacted text after Lane 1,
  ends the call warmly (R16.2).

Logs are content-free: `turn_gates` carries the Lane 1 outcome, rule id, span counts, the reply outcome, and the
attempt count.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from typing import Any

from server import goodbye, persona, send_guard
from server.guardian.lane2 import decide
from server.guardian.lane3 import ReplyContext, screen_with_regeneration
from server.logging import log_event
from server.redact import redact
from server.state import AppState, LiveSession, RelayHandlers

CHILD = "[child]"
HISTORY_TURNS = 4        # recent exchanges kept in memory for context; redacted, names replaced, this session only
_ERROR_CODE = re.compile(r"code:\s*(\d{5})")
TTS_ERRORS = {64111, 64112}


def replace_first_names(text: str, names: tuple[str, ...]) -> str:
    """R5.7: in M1, no child name reaches the model. Whole words, any case; the rest of the text is unchanged."""
    out = text
    for n in names:
        if n and n.strip():
            # The name may be followed by an apostrophe ("Mia's"); a longer word ("Miami") is left alone.
            out = re.sub(r"(?<![A-Za-z0-9])" + re.escape(n.strip()) + r"(?![A-Za-z0-9])", CHILD, out, flags=re.I)
    return out


class Pipeline:
    def __init__(self, st: AppState, *, clock: Callable[[], float] = time.monotonic):
        self.st = st
        self.clock = clock

    def handlers(self) -> RelayHandlers:
        return RelayHandlers(on_turn=self.on_turn, on_empty_turn=self.on_empty_turn,
                             on_tap_barge_in=self.on_tap_barge_in, on_interrupt=self.on_interrupt,
                             on_info=self.on_info, on_error=self.on_error)

    # ---- sending: every message goes through the send guard, and only for the current reply ----
    async def _play(self, live: LiveSession, kind: str, *, gen: int | None = None) -> bool:
        if gen is not None and gen != live.reply_gen or live.ws is None:
            return False
        line = self.st.line_for(live, kind) if kind != "silence_150ms" else None
        if line is not None:
            try:
                await send_guard.send_screened(live.ws, line)
                return True
            except Exception as e:
                log_event("turn", stage="send", outcome="failed", error_type=type(e).__name__)
                return False
        url = self.st.clip_for(live, kind)
        if url is None:
            log_event("turn", stage="send", outcome="no_clip_base")
            return False
        try:
            await send_guard.send_play(live.ws, url)
            return True
        except Exception as e:
            log_event("turn", stage="send", outcome="failed", error_type=type(e).__name__)
            return False

    async def _recover(self, live: LiveSession, *, gen: int | None = None) -> None:
        """A recovery clip, unless this would be the `consecutive_recovery_limit`-th in a row: then the goodbye
        and `end` instead of another "say that again" (R10.8)."""
        if gen is not None and gen != live.reply_gen or live.ending:
            return
        live.recoveries += 1
        if live.recoveries >= self.st.settings.consecutive_recovery_limit:
            log_event("turn", stage="recovery", outcome="limit", count=live.recoveries)
            await self.st.goodbye_and_end(live, "error")
            return
        await self._play(live, "recovery", gen=gen)

    def _spoke(self, live: LiveSession) -> None:
        """A screened reply went out: the recovery streak ends, and TTS counts as working unless an error follows."""
        live.recoveries = 0
        live.reply_spoken_clean = True

    # ---- the Turn ----
    async def on_turn(self, live: LiveSession, text: str) -> None:
        live.reply_gen += 1
        gen = live.reply_gen
        if live.reply_spoken_clean:      # the last reply played without a TTS error, so TTS is not down
            live.tts_down_since = None
        started = self.clock()
        try:
            await self._run(live, text, gen, started)
        except asyncio.CancelledError:
            raise
        except Exception as e:   # fail closed, in character (R10.1); the exception message is never logged
            log_event("turn", stage="run_turn", outcome="error", error_type=type(e).__name__)
            await self._recover(live, gen=gen)

    async def _run(self, live: LiveSession, text: str, gen: int, started: float) -> None:
        st = self.st
        opts = st.session_options(live.ref)
        names: tuple[str, ...] = tuple(opts.get("first_names", ()))
        real_mode: str = opts.get("real_mode", st.settings.real_mode)

        # 1. Redaction (R5). Originals stay in memory for this Turn's echo check only.
        red = redact(text, names)
        # 2. Lane 1 on the redacted text; the Lane 2 list only on allowed input (R6.6).
        l1 = st.lane1.scan(red.text)
        if l1.blocked:
            log_event("turn_gates", lane1=l1.outcome, lane1_rule=l1.rule_id, span_counts=red.span_counts,
                      outcome="redirect")
            if not await st.write_note_for_turn(live, decide(l1, None, [])):
                return
            await self._play(live, "lane1_redirect_harm" if l1.category == "harm" else "lane1_redirect_general", gen=gen)
            return
        list_cat = st.lane2.scan(red.text)

        # 2a. The child said goodbye (R16.2): a warm goodbye and `end`. Lane 2 still decides on the list.
        if goodbye.is_goodbye(red.text):
            if not await st.write_note_for_turn(live, decide(l1, list_cat, [])):
                return
            if gen != live.reply_gen or live.ending:
                return
            log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome="child_goodbye")
            await st.goodbye_and_end(live, "goodbye")
            return

        # 2b. "Are you real?" never goes to the model (R9.4): the scripted line for this mode, still screened.
        if persona.asks_if_real(red.text):
            live.real_asks += 1
            line = persona.real_line(real_mode, live.real_asks)
            ctx = ReplyContext(real_mode=real_mode, redacted_originals=red.originals, first_names=names,
                               max_reply_chars=st.settings.max_reply_chars)
            verdict = await st.lane3.screen(line, ctx)
            if not await st.write_note_for_turn(live, decide(l1, list_cat, [])):
                return
            if gen != live.reply_gen or live.ending:
                return
            if verdict.passed:
                log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome="real_line", count=live.real_asks)
                await send_guard.send_screened(live.ws, verdict.screened, preemptible=True)
                self._spoke(live)
            else:
                log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome="safe_clip")
                await self._play(live, "safe", gen=gen)
            return

        # 3. The model sees redacted text with first names replaced (R5.7), and the persona's rules.
        child_text = replace_first_names(red.text, names)
        live.history.append({"role": "user", "content": child_text})
        messages = live.history[-(2 * HISTORY_TURNS - 1):]
        system = persona.system_prompt(real_mode=real_mode, length_rule=st.model.length_rule())

        async def generate(_n: int):
            return await st.model.attempt(system=system, messages=messages)

        def budget_allows_retry() -> bool:
            left = st.settings.thinking_budget_s - (self.clock() - started)
            return left >= st.settings.model_timeout_s + st.settings.lane3_timeout_s

        ctx = ReplyContext(real_mode=real_mode, redacted_originals=red.originals, first_names=names,
                           max_reply_chars=st.settings.max_reply_chars)
        # 4. Lane 3 on every attempt; regenerate once if the budget allows (R8.2).
        out = await screen_with_regeneration(generate, st.lane3, ctx, budget_allows_retry=budget_allows_retry)

        # 5. Lane 2: the list OR any attempt's field (R7.11). A note that cannot be stored ends the call (R7.6).
        if not await st.write_note_for_turn(live, decide(l1, list_cat, out.lane2_fields)):
            return
        if gen != live.reply_gen or live.ending:
            log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome="cancelled", count=out.attempts)
            return

        # 6. Send: screened text, or a clip.
        if out.screened is not None:
            log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome="reply", count=out.attempts)
            try:
                await send_guard.send_screened(live.ws, out.screened, preemptible=True)
                live.history.append({"role": "assistant", "content": out.screened.text})
                self._spoke(live)
            except send_guard.UnscreenedText:
                raise
            except Exception as e:
                log_event("turn", stage="send", outcome="failed", error_type=type(e).__name__)
            return
        produced = any(v not in ("model_failed", "no_budget") for v in out.verdicts)
        kind = "safe" if produced else "recovery"
        log_event("turn_gates", lane1=l1.outcome, span_counts=red.span_counts, outcome=f"{kind}_clip", count=out.attempts)
        live.history.pop()   # the child's words stay out of the context if Santa could not answer them
        if kind == "recovery":
            await self._recover(live, gen=gen)
        else:
            await self._play(live, kind, gen=gen)

    async def on_empty_turn(self, live: LiveSession) -> None:
        """No words in the Turn: ask again kindly, and never guess (R4.4)."""
        live.reply_gen += 1
        gen = live.reply_gen
        try:
            log_event("turn_gates", outcome="ask_again")
            await self._play(live, "ask_again", gen=gen)
        except asyncio.CancelledError:
            raise
        except Exception as e:   # fail closed, in character (R10.1)
            log_event("turn", stage="ask_again", outcome="error", error_type=type(e).__name__)
            await self._recover(live, gen=gen)

    # ---- barge-in and speaker events ----
    def _invalidate(self, live: LiveSession) -> None:
        live.reply_gen += 1     # anything still in flight for the old reply is no longer sent

    async def on_tap_barge_in(self, live: LiveSession) -> None:
        """The button was tapped while Santa spoke (P12): stop the reply, then preempt speech with silence."""
        self._invalidate(live)
        log_event("turn", stage="barge_in", outcome="tap")
        await self._play(live, "silence_150ms")   # the Turn controller then moves to listening

    async def on_interrupt(self, live: LiveSession, msg: dict[str, Any]) -> None:
        """The child's speech interrupted Santa: Twilio stopped playback; send nothing more for that reply (R3.5)."""
        self._invalidate(live)
        if live.turn is not None:
            await live.turn.set_speaking(False)

    async def on_info(self, live: LiveSession, msg: dict[str, Any]) -> None:
        """Speaker events drive `speaking` and `idle` (design 6.7). The event shape is assumed until check C7."""
        if msg.get("name") == "agentSpeaking" and live.turn is not None:
            await live.turn.set_speaking(msg.get("value") == "on")

    async def on_error(self, live: LiveSession, msg: dict[str, Any]) -> None:
        """A non-fatal Twilio error. A TTS error (64111, 64112) plays a recovery clip. If TTS errors keep coming for
        `tts_down_s` with no reply playing cleanly in between, Santa says the goodbye instead (R10.7). Only the
        error code is used; the description is never logged."""
        m = _ERROR_CODE.search(str(msg.get("description", "")))
        if not (m and int(m.group(1)) in TTS_ERRORS) or live.ending:
            return
        now = self.clock()
        live.reply_spoken_clean = False
        if live.tts_down_since is None:
            live.tts_down_since = now
        elif now - live.tts_down_since >= self.st.settings.tts_down_s:
            log_event("turn", stage="tts", outcome="down")
            await self.st.goodbye_and_end(live, "error")
            return
        await self._recover(live)
