import json
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_script

SCRIPTS = "skills/market-analysis/scripts"
sys.path.insert(0, str(REPO_ROOT / SCRIPTS))
eco = load_script(f"{SCRIPTS}/economics_model.py")
common = sys.modules["ma_common"]


def params(**over):
    base = {"submodel": "general", "horizon_months": 12, "upfront_cost": 1000,
            "recurring_cost_m": 100, "expected_value_m": 400,
            "evidence": {"upfront_cost": "E1", "recurring_cost_m": "E1", "expected_value_m": "E2"}}
    base.update(over)
    return base


def test_scenarios_apply_default_factors():
    out = eco.compute(params())
    assert out["status"] == "ok"
    assert out["scenarios"]["base"]["contribution_m"] == 300
    assert out["scenarios"]["bear"]["contribution_m"] == 400 * 0.5 - 100 * 1.25
    assert out["scenarios"]["bull"]["contribution_m"] == 400 * 1.5 - 100 * 0.9
    assert out["scenarios"]["base"]["net_total"] == -1000 + 300 * 12
    assert out["scenarios"]["base"]["breakeven_month"] == 4
    assert out["scenarios"]["base"]["npv"] < out["scenarios"]["base"]["net_total"]
    assert out["flags"] == []
    assert out["assumed"] == []


def test_bear_without_positive_contribution_is_flagged():
    out = eco.compute(params(expected_value_m=200))  # bear: 100 - 125
    assert "negative_bear_contribution" in out["flags"]


def test_payback_beyond_horizon_is_flagged():
    out = eco.compute(params(upfront_cost=100_000))
    assert out["scenarios"]["base"]["breakeven_month"] is None
    assert "payback_exceeds_horizon" in out["flags"]


def test_missing_value_is_a_data_gap_not_a_number():
    p = params()
    del p["expected_value_m"]
    out = eco.compute(p)
    assert out["status"] == "data_gap"
    assert out["missing"] == ["expected_value_m"]
    assert out["scenarios"] == {}


def test_input_without_evidence_counts_as_assumed():
    out = eco.compute(params(evidence={"upfront_cost": "E1"}))
    assert out["assumed"] == ["expected_value_m", "recurring_cost_m"]


def test_return_per_hour_needs_hours():
    assert eco.compute(params())["scenarios"]["base"]["return_per_hour"] is None
    out = eco.compute(params(hours_upfront=60, hours_per_month=10))
    assert out["scenarios"]["base"]["return_per_hour"] == pytest.approx(2600 / 180, abs=0.01)


@pytest.mark.parametrize("over", [
    {"upfront_cost": -1}, {"expected_value_m": "viel"}, {"horizon_months": 0},
    {"horizon_months": True}, {"expected_value_m": float("inf")}, {"submodel": "hardware"},
    {"scenarios": {"bear": {"value": 0.9}}}, {"scenarios": {"bear": {"cost": 1.0}}},
    {"scenarios": {"worst": {}}}, {"evidence": ["E1"]},
    {"scenarios": {"base": {"value": 2}}}, {"discount_rate_y": 0.02}, {"horizon_months": 61},
])
def test_unusable_input_is_rejected(over):
    with pytest.raises(common.InputError):
        eco.compute(params(**over))


def test_bear_may_be_tightened():
    out = eco.compute(params(scenarios={"bear": {"value": 0.25}}))
    assert out["scenarios"]["bear"]["contribution_m"] == 400 * 0.25 - 125
    assert out["assumptions"]["bear"]["value"] == 0.25


def run_cli(*args):
    return subprocess.run([sys.executable, str(REPO_ROOT / SCRIPTS / "economics_model.py"), *args],
                          capture_output=True, text=True)


def test_cli_writes_result_and_wrong_call_exits_3(tmp_path):
    assert run_cli().returncode == 3
    assert run_cli(str(tmp_path)).returncode == 3  # params.json fehlt
    (tmp_path / "params.json").write_text(json.dumps(params()), encoding="utf-8")
    done = run_cli(str(tmp_path))
    assert done.returncode == 0, done.stderr
    written = json.loads((tmp_path / "economics.json").read_text(encoding="utf-8"))
    assert written["_meta"]["skill"] == "market-analysis"
