"""Task 2.2: TwiML builders and the allowlist (R1.2, R1.7, R3.2, R6.7, R10.9)."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from server import config as cfg
from server import twiml

ROOT = Path(__file__).resolve().parents[2]
REF = "ab" * 16
APP = "https://storybell.example.test"
GOODBYE = "https://assets.example.test/clips/santa/v1/goodbye.mp3"

ALLOWED_TAGS = {"Response", "Connect", "ConversationRelay", "Parameter", "Play", "Hangup"}
FORBIDDEN_TAGS = {"Dial", "Conference", "Enqueue", "Stream", "Record", "Gather", "Refer", "Say", "Redirect",
                  "Sip", "Client", "Number", "Queue", "Pay", "Start", "Stop", "Siprec", "Room"}
RELAY_ATTRS = {"url", "welcomeGreeting", "ttsProvider", "voice", "language", "interruptible", "interruptSensitivity",
               "speechTimeout", "partialPrompts", "partialPromptOnHangup", "profanityFilter", "echoPromptFiltering",
               "reportInputDuringAgentSpeech", "events", "applicationReconnect"}


def relay_xml(**kw):
    args = dict(app_url=APP, greeting="Ho ho ho! It's Santa.", voice="voiceid123-v4_turbo")
    args.update(kw)
    return twiml.connect_relay(REF, **args)


def all_outputs():
    return {
        "connect_relay": relay_xml(),
        "goodbye": twiml.goodbye(GOODBYE),
        "goodbye_and_hangup": twiml.goodbye_and_hangup(GOODBYE),
        "hangup_only": twiml.goodbye_and_hangup(),
        "bin": (ROOT / "static" / "twiml" / "goodbye.xml").read_text(encoding="utf-8"),
    }


@pytest.mark.parametrize("name", list(all_outputs()))
def test_only_allowed_elements(name):
    root = ET.fromstring(all_outputs()[name])
    tags = {e.tag for e in root.iter()}
    assert root.tag == "Response"
    assert tags <= ALLOWED_TAGS, tags - ALLOWED_TAGS
    assert not tags & FORBIDDEN_TAGS


@pytest.mark.parametrize("name", list(all_outputs()))
def test_no_recording_or_intelligence_anywhere(name):
    text = all_outputs()[name].lower()
    for banned in ("intelligenceservice", "record", "transcrib", "statuscallback", "<dial", "<conference",
                   "<stream", "<gather", "<refer", "<enqueue"):
        assert banned not in text, banned
    root = ET.fromstring(all_outputs()[name])
    for e in root.iter():
        assert not any("record" in a.lower() or "intelligence" in a.lower() for a in e.attrib)


def test_connect_relay_shape_and_required_attributes():
    root = ET.fromstring(relay_xml())
    connect = root.find("Connect")
    assert connect is not None and connect.attrib == {"action": f"{APP}/twilio/connect-action"}
    relay = connect.find("ConversationRelay")
    assert set(relay.attrib) == RELAY_ATTRS
    assert relay.attrib["profanityFilter"] == "false"
    assert relay.attrib["partialPrompts"] == "false"
    assert relay.attrib["partialPromptOnHangup"] == "false"
    assert relay.attrib["url"] == "wss://storybell.example.test/relay"
    assert relay.attrib["ttsProvider"] == "ElevenLabs"
    assert relay.attrib["events"] == "speaker-events"
    assert relay.attrib["applicationReconnect"] == "true"
    params = relay.findall("Parameter")
    assert [(p.attrib["name"], p.attrib["value"]) for p in params] == [("s", REF)]
    assert [c.tag for c in root] == ["Connect"] and [c.tag for c in connect] == ["ConversationRelay"]


def test_timing_values_come_from_config():
    t = cfg.load().timing
    relay = ET.fromstring(relay_xml()).find("Connect/ConversationRelay")
    assert relay.attrib["speechTimeout"] == str(t.cr["speechTimeout"])
    assert relay.attrib["interruptible"] == t.cr["interruptible"]
    assert relay.attrib["interruptSensitivity"] == t.cr["interruptSensitivity"]
    assert relay.attrib["reportInputDuringAgentSpeech"] == t.cr["reportInputDuringAgentSpeech"]
    assert relay.attrib["echoPromptFiltering"] == "true"


def test_profanity_filter_is_never_true_even_if_config_says_so():
    # The builder does not read profanityFilter or partialPrompts from config at all.
    src = (ROOT / "server" / "twiml.py").read_text(encoding="utf-8")
    assert not re.search(r'cr\["(profanityFilter|partialPrompts|partialPromptOnHangup)"\]', src)


def test_goodbye_documents():
    g = ET.fromstring(twiml.goodbye(GOODBYE))
    assert [c.tag for c in g] == ["Play"] and g.find("Play").text == GOODBYE
    h = ET.fromstring(twiml.goodbye_and_hangup(GOODBYE))
    assert [c.tag for c in h] == ["Play", "Hangup"]
    assert [c.tag for c in ET.fromstring(twiml.goodbye_and_hangup())] == ["Hangup"]


def test_bin_text_matches_builder_structure():
    bin_root = ET.fromstring(all_outputs()["bin"])
    built = ET.fromstring(twiml.goodbye_and_hangup(GOODBYE))
    assert [c.tag for c in bin_root] == [c.tag for c in built]
    url = bin_root.find("Play").text
    assert url.startswith("https://") and "?" not in url and not re.search(r"\{|\$|%s", url)  # fixed text only


def test_markup_injection_is_escaped():
    evil = 'Hi"/><Dial>+15555550100</Dial><Say a="'
    root = ET.fromstring(relay_xml(greeting=evil))
    assert {e.tag for e in root.iter()} <= ALLOWED_TAGS
    assert root.find("Connect/ConversationRelay").attrib["welcomeGreeting"] == evil
    assert "<Dial>" not in relay_xml(greeting=evil)


@pytest.mark.parametrize("kw", [
    {"app_url": "http://plain.example.test"},
    {"app_url": "https://user:pw@host.example.test"},
    {"app_url": "https://host.example.test/path"},
    {"app_url": "https://host.example.test/?q=1"},
    {"app_url": 'https://host.example.test"><Dial>'},
    {"app_url": ""},
    {"greeting": ""},
    {"greeting": "x" * 301},
    {"voice": 'v"><Dial>'},
    {"voice": ""},
    {"language": "english"},
])
def test_connect_relay_rejects_bad_inputs(kw):
    with pytest.raises(twiml.TwimlError):
        relay_xml(**kw)


@pytest.mark.parametrize("ref", ["", "short", "Z" * 32, "ab" * 16 + "0", None, 5])
def test_bad_ref_rejected_without_echo(ref):
    with pytest.raises(twiml.TwimlError) as e:
        twiml.connect_relay(ref, app_url=APP, greeting="hi", voice="v1")
    assert str(ref) not in str(e.value) or ref in ("", None)


@pytest.mark.parametrize("url", ["http://x.test/a.mp3", "ftp://x.test/a.mp3", "javascript:alert(1)", "", None,
                                 "https://x.test/a b.mp3", "https://x.test/<Dial>.mp3"])
def test_goodbye_rejects_bad_urls(url):
    with pytest.raises(twiml.TwimlError):
        twiml.goodbye(url)
    if url is not None:  # None means "hang up with no clip"
        with pytest.raises(twiml.TwimlError):
            twiml.goodbye_and_hangup(url)


def test_bad_timing_config_is_refused():
    t = cfg.load().timing
    bad = cfg.Timing(cr={**t.cr, "interruptSensitivity": "extreme"}, app=t.app, status=t.status)
    with pytest.raises(twiml.TwimlError):
        relay_xml(timing=bad)


# Construction signals only: reading or checking a response (for example `"<ConversationRelay" in text`)
# is allowed. Building one is not.
CONSTRUCTION = re.compile(
    r"<\s*Response\b|VoiceResponse|twilio\.twiml|from twilio import twiml"
    r"|Element\([^)]*[\"'](?:Response|Connect|ConversationRelay|Play|Hangup|Dial|Gather|Say|Record)[\"']"
    r"|\.conversation_relay\(|\.dial\(|\.gather\(")


def test_twiml_is_built_only_in_twiml_py():
    """R1.2: a grep test. No Python file outside server/twiml.py and tests/ builds TwiML."""
    offenders = []
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith((".venv/", "tests/", "reference/", "node_modules/", ".git/")) or rel == "server/twiml.py":
            continue
        if CONSTRUCTION.search(path.read_text(encoding="utf-8", errors="ignore")):
            offenders.append(rel)
    assert offenders == []


@pytest.mark.parametrize("violation", [
    "from twilio.twiml.voice_response import VoiceResponse",
    'return "<Response><Dial/></Response>"',
    'ET.SubElement(connect, "ConversationRelay", {})',
    'ET.Element("Response")',
    "r.dial('+15555550100')",
])
def test_grep_catches_a_violation(violation):
    assert CONSTRUCTION.search(violation)


def test_grep_allows_reading_a_response():
    assert not CONSTRUCTION.search('if "<ConversationRelay" not in v.text: fail()')

def test_hard_coded_attributes_ignore_config_even_if_config_tries():
    t = cfg.load().timing
    sneaky = cfg.Timing(cr={**t.cr, "profanityFilter": True, "partialPrompts": True, "partialPromptOnHangup": True},
                        app=t.app, status=t.status)
    relay = ET.fromstring(relay_xml(timing=sneaky)).find("Connect/ConversationRelay")
    assert (relay.attrib["profanityFilter"], relay.attrib["partialPrompts"],
            relay.attrib["partialPromptOnHangup"]) == ("false", "false", "false")
