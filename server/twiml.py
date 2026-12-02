"""The only TwiML builders (task 2.2; R1.2, R1.7, R3.2, R6.7, R10.9).

Three builders, and no TwiML is built anywhere else (a grep test enforces it):
  connect_relay(ref, ...)       <Connect><ConversationRelay> for one session
  goodbye(url)                  <Play> of the goodbye clip
  goodbye_and_hangup(url=None)  <Play> (when a clip URL is given) then <Hangup/>

Output is built with ElementTree, so every value is escaped and nothing is concatenated into
markup. Every input is validated first. `profanityFilter`, `partialPrompts`, and `partialPromptOnHangup` are hard-coded "false" here and are\nnever read from config. Never emitted: Dial, Conference, Enqueue, Stream, Record,
Gather, Refer, `intelligenceService`, recording attributes, `profanityFilter="true"`, or
`partialPrompts="true"`.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from server import config as cfg

_REF = re.compile(r"^[a-f0-9]{32}$")
_VOICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SENSITIVITY = {"high", "medium", "low"}
_EVENTS = {"none", "dtmf", "speech", "any"}


class TwimlError(ValueError):
    """An input to a TwiML builder broke a rule. The message never echoes the value."""


def _https_url(value: str, what: str, *, host_only: bool = False) -> str:
    if not isinstance(value, str) or not value or len(value) > 512 or any(c.isspace() or c in '<>"\'' for c in value):
        raise TwimlError(f"{what} must be an https URL")
    p = urlsplit(value)
    if p.scheme != "https" or not p.hostname or p.username or p.password:
        raise TwimlError(f"{what} must be an https URL")
    if host_only and (p.path not in ("", "/") or p.query or p.fragment):
        raise TwimlError(f"{what} must be a bare https origin")
    return value


def _xml(root: ET.Element) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="unicode")


def _bool(v: bool) -> str:
    return "true" if v else "false"


def connect_relay(ref: str, *, app_url: str, greeting: str, voice: str, language: str = "en-US",
                  timing: cfg.Timing | None = None) -> str:
    """TwiML that connects one call to our ConversationRelay socket. Timing values come from config."""
    if not isinstance(ref, str) or not _REF.fullmatch(ref):
        raise TwimlError("ref must be a session reference")
    origin = _https_url(app_url, "app_url", host_only=True).rstrip("/")
    if not isinstance(greeting, str) or not greeting.strip() or len(greeting) > 300:
        raise TwimlError("greeting must be short non-empty text")
    if not isinstance(voice, str) or not _VOICE.fullmatch(voice):
        raise TwimlError("voice must be a voice identifier")
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", language):
        raise TwimlError("language must look like en-US")

    t = timing or cfg.load().timing
    cr = t.cr
    if cr["interruptSensitivity"] not in _SENSITIVITY:
        raise TwimlError("bad interruptSensitivity")
    if cr["interruptible"] not in _EVENTS or cr["reportInputDuringAgentSpeech"] not in _EVENTS:
        raise TwimlError("bad interrupt setting")

    response = ET.Element("Response")
    connect = ET.SubElement(response, "Connect", {"action": f"{origin}/twilio/connect-action"})
    relay = ET.SubElement(connect, "ConversationRelay", {
        "url": "wss://" + origin.removeprefix("https://") + "/relay",
        "welcomeGreeting": greeting,
        "ttsProvider": "ElevenLabs",
        "voice": voice,
        "language": language,
        "interruptible": str(cr["interruptible"]),
        "interruptSensitivity": str(cr["interruptSensitivity"]),
        "speechTimeout": str(cr["speechTimeout"]),
        "partialPrompts": "false",
        "partialPromptOnHangup": "false",
        "profanityFilter": "false",
        "echoPromptFiltering": _bool(bool(cr["echoPromptFiltering"])),
        "reportInputDuringAgentSpeech": str(cr["reportInputDuringAgentSpeech"]),
        "events": "speaker-events",
        "applicationReconnect": "true",
    })
    ET.SubElement(relay, "Parameter", {"name": "s", "value": ref})
    return _xml(response)


def goodbye(url: str) -> str:
    """Play the goodbye clip. The call ends when the document ends."""
    response = ET.Element("Response")
    ET.SubElement(response, "Play").text = _https_url(url, "goodbye url")
    return _xml(response)


def goodbye_and_hangup(url: str | None = None) -> str:
    """Play the goodbye clip (if a URL is given), then hang up. With no URL, just hang up."""
    response = ET.Element("Response")
    if url is not None:
        ET.SubElement(response, "Play").text = _https_url(url, "goodbye url")
    ET.SubElement(response, "Hangup")
    return _xml(response)
