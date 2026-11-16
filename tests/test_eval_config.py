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
    assert c.store_schema_version() == "1.3.0"
    assert c.valid_services_exclusions("RE2") == ("loadgenerator",)
    assert c.valid_services_exclusions("RE3") == ()
    assert c.judge_order() == "tier_first"
    # PR #33 drew splits/reserved_remeasure.json and recorded its hash, so the hash is now set (a SHA-256 hex digest)
    import re
    assert re.fullmatch(r"[0-9a-f]{64}", c.require("reserved.sha256"))


def test_committed_config_holds_the_signoff_proposals():
    """The values proposed for the Gate 1 sign-off (gate1_rules.md; all pending team sign-off)."""
    c = EvalConfig.load(EVAL_CONFIG)
    assert c.coverage_target() == 0.5 and c.match_tolerance() == 0.05
    assert (c.require("bootstrap.n_resamples"), c.require("bootstrap.percentile_interpolation"),
            c.require("bootstrap.max_undefined_fraction"), c.require("bootstrap.min_groups_for_cluster_ci")) == (
        10000, "linear", 0.05, 10)
    assert (c.require("gate1.tau"), c.require("gate1.delta_ac1_points"), c.require("gate1.epsilon_points"),
            c.require("gate1.g1a_agreement_threshold")) == (0.8, 5, 5, 0.9)
    assert (c.require("success.precision_margin_vs_judge_points"), c.require("success.poisoning_rise_points")) == (5, 5)
    assert (c.require("success.precision_margin_vs_filter_points"), c.require("gate1.g1e_margin_points"),
            c.require("gate1.g1b_rate_threshold")) == (5, 5, 0.10)
    b = c.bootstrap_settings()                                            # now complete, with the proposed seed
    assert (b.n_resamples, b.seed, b.interpolation, b.max_undefined_fraction, b.min_groups) == (
        10000, 20261112, "linear", 0.05, 10)
    assert c.chance_seed() == 20261113 and c.bootstrap_settings().seed != c.chance_seed()
    # no proposal for these: the RQ3 margin and the G1f budget
    for key in ("success.rq3_margin", "gate1.g1f_budget"):
        with pytest.raises(ConfigUnsetError):
            c.require(key)


def test_match_tolerance_is_validated_and_fails_when_unset():
    assert EvalConfig({"coverage": {"match_tolerance": 0.05}}).match_tolerance() == 0.05
    with pytest.raises(ConfigUnsetError, match=r"coverage\.match_tolerance"):
        EvalConfig({}).match_tolerance()
    for bad in (-0.1, 1.5, True, "5%"):
        with pytest.raises(ConfigError):
            EvalConfig({"coverage": {"match_tolerance": bad}}).match_tolerance()
