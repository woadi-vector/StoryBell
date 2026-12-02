"""Task 1.3: config loader rules."""
import copy
import tomllib

import pytest

from server import config as cfg


def _timing():
    return tomllib.loads((cfg.CONFIG_DIR / "timing.toml").read_text(encoding="utf-8"))


def test_repo_config_loads_and_is_unmeasured():
    c = cfg.load()
    assert c.timing.app["max_reply_chars"] == 160
    assert all(s == "unmeasured" for s in c.timing.status.values())
    assert c.judges["session_minutes"] == 5
    assert c.guardian["lane1"]["harm_review_status"] == "unreviewed"


def test_budget_inequality_enforced():
    d = _timing()
    d["app"]["model_ms"]["value"] = 9000
    with pytest.raises(cfg.ConfigError, match="exceeds thinking_budget_ms"):
        cfg.parse_timing(d)


@pytest.mark.parametrize("value", [599, 5001, "fast"])
def test_speech_timeout_range(value):
    d = _timing()
    d["cr"]["speechTimeout"]["value"] = value
    with pytest.raises(cfg.ConfigError, match="speechTimeout"):
        cfg.parse_timing(d)


def test_speech_timeout_auto_counts_as_3000():
    d = _timing()
    d["cr"]["speechTimeout"]["value"] = "auto"
    with pytest.raises(cfg.ConfigError, match="greater than cr.speechTimeout"):
        cfg.parse_timing(d)  # 1500 is not greater than 3000


def test_final_after_off_must_exceed_speech_timeout():
    d = _timing()
    d["app"]["final_after_off_ms"]["value"] = 800
    with pytest.raises(cfg.ConfigError, match="greater than cr.speechTimeout"):
        cfg.parse_timing(d)


@pytest.mark.parametrize("field,value,msg", [
    ("status", None, "needs status"),
    ("status", "guessed", "needs status"),
    ("basis", "", "needs a one-line basis"),
])
def test_every_value_needs_status_and_basis(field, value, msg):
    d = _timing()
    entry = d["app"]["idle_timeout_ms"]
    if value is None:
        del entry[field]
    else:
        entry[field] = value
    with pytest.raises(cfg.ConfigError, match=msg):
        cfg.parse_timing(d)


def test_measured_needs_a_measurement_reference():
    d = _timing()
    d["app"]["max_turn_ms"]["status"] = "measured"
    with pytest.raises(cfg.ConfigError, match="names no measurement"):
        cfg.parse_timing(d)
    d["app"]["max_turn_ms"]["measurement"] = "dataset X, run 2027-01-10"
    assert cfg.parse_timing(d).status["app.max_turn_ms"] == "measured"


def test_max_reply_chars_required():
    d = _timing()
    del d["app"]["max_reply_chars"]
    with pytest.raises(cfg.ConfigError, match="max_reply_chars"):
        cfg.parse_timing(d)


def test_enum_values_checked():
    d = _timing()
    d["cr"]["interruptible"]["value"] = "sometimes"
    with pytest.raises(cfg.ConfigError, match="interruptible"):
        cfg.parse_timing(d)


def test_unverified_prices_listed():
    c = cfg.load()
    assert cfg.unverified_prices(c.prices) == ["voice_sdk_minute"]


def test_guardian_requires_exactly_two_lane2_categories():
    g = tomllib.loads((cfg.CONFIG_DIR / "guardian.toml").read_text(encoding="utf-8"))
    bad = copy.deepcopy(g)
    bad["lane2"]["categories"] = ["sadness_or_worry", "safety", "being_hurt"]
    with pytest.raises(cfg.ConfigError, match="R7.12"):
        cfg.parse_guardian(bad)


def test_judge_access_until_needs_offset():
    j = tomllib.loads((cfg.CONFIG_DIR / "judges.toml").read_text(encoding="utf-8"))
    j["access_until"] = "2027-02-16T17:00:00"
    with pytest.raises(cfg.ConfigError, match="offset"):
        cfg.parse_judges(j)


def test_secret_presence_reports_booleans_only():
    env = {"TWILIO_AUTH_TOKEN": "super-secret-value", "MODEL_API_KEY": "  "}
    report = cfg.secret_presence(env)
    assert report["TWILIO_AUTH_TOKEN"] is True
    assert report["MODEL_API_KEY"] is False
    assert all(isinstance(v, bool) for v in report.values())
    assert "super-secret-value" not in repr(report)


@pytest.mark.parametrize("value", [600, 601, 800, 4999, 5000])
def test_speech_timeout_accepts_documented_range_inclusive(value):
    """Twilio docs (checked by the author 2026-12-02): milliseconds, 'auto' or an integer 600 to 5000."""
    d = _timing()
    d["cr"]["speechTimeout"]["value"] = value
    d["app"]["final_after_off_ms"]["value"] = 5001  # must exceed speechTimeout
    d["app"]["thinking_budget_ms"]["value"] = 20000
    assert cfg.parse_timing(d).cr["speechTimeout"] == value


@pytest.mark.parametrize("value", [0, 599, 5001, -800, 800.5, "800", "AUTO", True, None, [800]])
def test_speech_timeout_rejects_everything_else(value):
    d = _timing()
    d["cr"]["speechTimeout"]["value"] = value
    with pytest.raises(cfg.ConfigError, match="speechTimeout"):
        cfg.parse_timing(d)


def test_speech_timeout_auto_is_accepted_when_final_after_off_exceeds_3000():
    d = _timing()
    d["cr"]["speechTimeout"]["value"] = "auto"
    d["app"]["final_after_off_ms"]["value"] = 3001
    d["app"]["thinking_budget_ms"]["value"] = 20000
    assert cfg.parse_timing(d).speech_timeout_ms() == 3000
