"""configs/eval.toml loader (docs/eval/deviations.md D-7; metrics.md §5, §7). Synthetic configs only,
except one test that checks the committed file has the keys Stage A relies on."""
import pytest

from opspilot.eval.config import EVAL_CONFIG, EvalConfig
from opspilot.eval.errors import ConfigError, ConfigUnsetError


def cfg(text, tmp_path):
    p = tmp_path / "eval.toml"
    p.write_text(text, encoding="utf-8")
    return EvalConfig.load(p)


def test_require_returns_a_set_value_and_fails_on_a_missing_one(tmp_path):
    c = cfg("[bootstrap]\nseed = 7\n", tmp_path)
    assert c.require("bootstrap.seed") == 7
    with pytest.raises(ConfigUnsetError, match=r"'bootstrap\.n_resamples'.*metrics\.md section 7"):
        c.require("bootstrap.n_resamples")
    with pytest.raises(ConfigUnsetError, match="'nothing.here'.*no source recorded"):
        c.require("nothing.here")


def test_a_tbd_placeholder_string_counts_as_unset(tmp_path):
    c = cfg('[chance]\nseed = "[TBD: team]"\n', tmp_path)
    with pytest.raises(ConfigUnsetError, match=r"chance\.seed"):
        c.require("chance.seed")


def test_invalid_toml_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="not valid TOML"):
        cfg("[oops\n", tmp_path)


def test_exclusions_per_dataset(tmp_path):
    c = cfg('[valid_services]\nexclude = { RE2 = ["x", "y"], RE3 = [] }\n', tmp_path)
    assert c.valid_services_exclusions("RE2") == ("x", "y")
    assert c.valid_services_exclusions("RE3") == ()


def test_exclusions_unset_dataset_or_key_fails_naming_d7(tmp_path):
    with pytest.raises(ConfigUnsetError, match="valid_services.exclude.*D-7"):
        cfg("", tmp_path).valid_services_exclusions("RE2")
    c = cfg('[valid_services]\nexclude = { RE2 = ["x"] }\n', tmp_path)
    with pytest.raises(ConfigUnsetError, match=r"valid_services\.exclude\.RE3"):
        c.valid_services_exclusions("RE3")


@pytest.mark.parametrize("bad", ['exclude = "loadgenerator"', 'exclude = { RE2 = "x" }',
                                 'exclude = { RE2 = [1] }', 'exclude = { RE2 = [""] }'])
def test_exclusions_malformed(bad, tmp_path):
    with pytest.raises(ConfigError):
        cfg(f"[valid_services]\n{bad}\n", tmp_path).valid_services_exclusions("RE2")


def test_judge_order_values(tmp_path):
    assert cfg('[ranking]\njudge_order = "tier_first"\n', tmp_path).judge_order() == "tier_first"
    with pytest.raises(ConfigError, match="judge_order must be one of"):
        cfg('[ranking]\njudge_order = "random"\n', tmp_path).judge_order()
    with pytest.raises(ConfigUnsetError, match="judge_order"):
        cfg("", tmp_path).judge_order()


def test_committed_config_has_the_stage_a_keys_and_leaves_tbd_values_unset():
    c = EvalConfig.load(EVAL_CONFIG)
    assert c.store_schema_version() == "1.1.0"
    assert c.valid_services_exclusions("RE2") == ("loadgenerator",)
    assert c.valid_services_exclusions("RE3") == ()
    assert c.judge_order() == "tier_first"
    for key in ("bootstrap.seed", "bootstrap.n_resamples", "chance.seed", "coverage.target"):
        with pytest.raises(ConfigUnsetError):
            c.require(key)


def test_match_tolerance_is_validated_and_fails_when_unset():
    assert EvalConfig({"coverage": {"match_tolerance": 0.05}}).match_tolerance() == 0.05
    with pytest.raises(ConfigUnsetError, match=r"coverage\.match_tolerance"):
        EvalConfig({}).match_tolerance()
    for bad in (-0.1, 1.5, True, "5%"):
        with pytest.raises(ConfigError):
            EvalConfig({"coverage": {"match_tolerance": bad}}).match_tolerance()
