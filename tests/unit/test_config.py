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
    assert c.judges["twilio"]["session_minutes"] == 5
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


def _judges():
    return tomllib.loads((cfg.CONFIG_DIR / "judges.toml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("account", ["twilio", "kiroween"])
def test_judge_access_until_needs_offset(account):
    j = _judges()
    j[account]["access_until"] = "2027-02-16T17:00:00"
    with pytest.raises(cfg.ConfigError, match=f"judges.{account}.*offset"):
        cfg.parse_judges(j)


def test_two_judge_accounts_with_their_own_cutoffs_and_caps():
    j = cfg.load().judges
    assert set(j) == {"twilio", "kiroween"}
    assert j["twilio"]["access_until"].isoformat() == "2027-02-16T17:00:00-08:00"
    assert j["kiroween"]["access_until"].isoformat() == "2027-01-29T13:00:00-08:00"  # Judging Period end, 1:00 PM PT
    assert j["kiroween"]["access_until"] < j["twilio"]["access_until"]
    assert j["twilio"]["window_usd_cap"] == 15.0  # approved (Q18)
    assert j["twilio"]["cr_minutes_per_day"] == j["kiroween"]["cr_minutes_per_day"] == 30  # raised 2026-12-02
    assert j["kiroween"]["window_usd_cap"] > 0 and j["kiroween"]["window_usd_cap"] != j["twilio"]["window_usd_cap"]


@pytest.mark.parametrize("missing", ["twilio", "kiroween"])
def test_both_judge_accounts_are_required(missing):
    j = _judges()
    del j[missing]
    with pytest.raises(cfg.ConfigError, match="exactly the accounts"):
        cfg.parse_judges(j)


def test_a_third_judge_account_is_refused():
    j = _judges()
    j["extra"] = dict(j["twilio"])
    with pytest.raises(cfg.ConfigError, match="exactly the accounts"):
        cfg.parse_judges(j)


@pytest.mark.parametrize("account", ["twilio", "kiroween"])
@pytest.mark.parametrize("key,value", [("session_minutes", 0), ("sessions_per_hour", -1), ("cr_minutes_per_day", 2.5),
                                       ("pin_max_failures", True), ("window_usd_cap", 0), ("window_usd_cap", "15"),
                                       ("hackathon", "")])
def test_judge_limits_are_validated_per_account(account, key, value):
    j = _judges()
    j[account][key] = value
    with pytest.raises(cfg.ConfigError, match=f"judges.{account}"):
        cfg.parse_judges(j)


def test_judge_config_holds_no_credentials():
    lines = (cfg.CONFIG_DIR / "judges.toml").read_text(encoding="utf-8").lower().splitlines()
    text = "\n".join(ln for ln in lines if not ln.lstrip().startswith("#"))  # values only; comments may say "password"
    for word in ("password", "pin_hash", "username", "secret"):
        assert word not in text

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
