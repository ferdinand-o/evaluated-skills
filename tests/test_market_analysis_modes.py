"""Stufe 2: je Modus eine Handrechnung, die Gates, ein voller Lauf und die Sperre gegen
Verbesserungen ohne neuen Beleg."""
import datetime
import json
import sys

import pytest

from conftest import REPO_ROOT, load_script
from market_analysis_case import TODAY, audit, redteam

SKILL = REPO_ROOT / "skills/market-analysis"
sys.path.insert(0, str(SKILL / "scripts"))
eco = load_script("skills/market-analysis/scripts/economics_model.py")
score = load_script("skills/market-analysis/scripts/score_assessment.py")
validate = load_script("skills/market-analysis/scripts/validate_market_report.py")
modes = sys.modules["ma_modes"]
common = sys.modules["ma_common"]

PARAMS = {
    "saas": {"acv": 1200, "cac": 500, "gross_margin_pct": 80, "monthly_churn_pct": 2,
             "upfront_cost": 10000, "fixed_cost_m": 500, "customers": 40},
    "ai-native": {"price_m": 29, "base_infra_m": 2, "tasks_per_user_m": 40, "tokens_per_task": 50000,
                  "price_per_mtok": 1, "p95_mult": 5, "upfront_cost": 5000, "fixed_cost_m": 200,
                  "customers": 30},
    "internal-tool": {"build_cost": 30000, "maint_rate_pct": 20, "saas_seat_yr": 600, "seats_y1": 40},
    "indie-game": {"wishlists": 10000, "dev_budget": 10000, "list_price": 20, "w1_conv_pct": 10, "y1_mult": 3,
                   "price_realisation_pct": 80, "refund_rate_pct": 10, "vat_pct": 20},
}


def params(mode, **over):
    out = {"submodel": mode, **PARAMS[mode]}
    out["evidence"] = {k: "E1" for k in PARAMS[mode]}
    out.update(over)
    return {k: v for k, v in out.items() if v is not None}


def case_dossier(mode, extra=()):
    numbers = ", ".join(f"{k} {v}" for k, v in PARAMS[mode].items())
    facts = [
        {"id": "E1", "kind": "observed", "source": "Unterlagen", "supports": ["D4", "D5"],
         "text": f"Die Unterlagen nennen: {numbers}."},
        {"id": "E2", "kind": "observed", "source": "Rechnung", "supports": ["D1", "D3"],
         "text": "Vier Betriebe haben bezahlt."},
        {"id": "E3", "kind": "claim", "text": "Die Nachfrage wächst.", "question": "Woran wurde das gemessen?"},
        {"id": "E4", "kind": "assumption", "text": "Es gibt keinen direkten Wettbewerber."},
        {"id": "E5", "kind": "observed", "source": "Notizen", "supports": ["D2", "D6"], "text": "Ein Test lief zwei Wochen."},
    ]
    return {"slug": "fall", "mode": mode, "research": "offline", "subject": "Ein Vorhaben für kleine Betriebe.",
            "facts": facts + list(extra)}


def case_redteam(today=TODAY):
    out = redteam()
    out["kill_criteria"][0]["by"] = (today + datetime.timedelta(days=270)).isoformat()
    return out


def run(mode, p=None, d=None, a=None, previous=None, today=TODAY):
    result, findings = score.evaluate(d or case_dossier(mode), a or audit(), case_redteam(today), p or params(mode),
                                      None, today) if previous is None else score.evaluate(
        d or case_dossier(mode), a or audit(), case_redteam(today), p or params(mode),
        {"_meta": {"schema": 1}, **previous}, today)
    return result, findings


def test_saas_arithmetic():
    out = eco.compute(params("saas"))
    base, bear = out["scenarios"]["base"], out["scenarios"]["bear"]
    assert [base[k] for k in ("contribution_m", "payback_months", "ltv", "ltv_cac")] == [80, 6.2, 4000, 8]
    assert [bear[k] for k in ("contribution_m", "payback_months", "ltv", "ltv_cac")] == [40, 15.6, 1600, 2.56]
    assert (base["surplus_m"], base["breakeven_month"]) == (2300, 5) and bear["surplus_m"] == 350
    assert out["vetoes"] == [] and out["caps"] == []


@pytest.mark.parametrize("over,flag", [
    ({"gross_margin_pct": 55}, "gm_below_60_veto"),
    ({"acv": 240}, "payback_over_24m_veto"),
    ({"monthly_churn_pct": 10}, "ltv_cac_below_2_veto"),
    ({"gross_margin_pct": 0}, "payback_over_24m_veto"),
])
def test_saas_gates(over, flag):
    out = eco.compute(params("saas", **over))
    assert flag in out["flags"] and out["vetoes"]


def test_saas_gate_fires_with_a_data_gap():
    out = eco.compute({"submodel": "saas", "gross_margin_pct": 40})
    assert out["status"] == "data_gap" and out["flags"] == ["gm_below_60_veto"]


@pytest.mark.parametrize("mode,given", [
    ("saas", {"acv": 1200, "customers": 4, "fixed_cost_m": 900}),
    ("ai-native", {"price_m": 29, "customers": 4, "fixed_cost_m": 900}),
])
def test_fixed_costs_above_revenue_are_a_loss_despite_data_gaps(mode, given):
    out = eco.compute({"submodel": mode, **given})
    assert out["status"] == "data_gap" and out["flags"] == ["bear_does_not_cover_fixed_costs"] and out["vetoes"]


def test_saas_bear_case_caps_go():
    out = eco.compute(params("saas", cac=1900))  # base 2,1 — bear verdient den Kunden nicht zurück
    assert any("Bear-Case" in c for c in out["caps"])


def test_saas_small_churn_still_shortens_the_bear_lifetime():
    out = eco.compute(params("saas", monthly_churn_pct=0))
    assert (out["scenarios"]["base"]["ltv"], out["scenarios"]["bear"]["ltv"]) == (80 * 60, 40 * 48)


@pytest.mark.parametrize("mode", ["saas", "ai-native"])
def test_fixed_costs_count(mode):
    out = eco.compute(params(mode, fixed_cost_m=10**6))
    assert "bear_does_not_cover_fixed_costs" in out["flags"] and out["vetoes"]
    out = eco.compute(params(mode, upfront_cost=10**7))
    assert any("nicht zurück" in c for c in out["caps"])
    assert eco.compute(params(mode, customers=None))["status"] == "data_gap"


@pytest.mark.parametrize("mode,over,flag", [
    ("ai-native", {"tasks_per_user_m": 200, "base_infra_m": None}, "p95_negative_margin_veto"),
    ("ai-native", {"tasks_per_user_m": 700, "p95_mult": None}, "p95_negative_margin_veto"),
    ("indie-game", {"dev_budget": 10**6, "vat_pct": None}, "bear_net_below_dev_budget"),
])
def test_a_data_gap_does_not_hide_a_certain_loss(mode, over, flag):
    out = eco.compute(params(mode, **over))
    assert out["status"] == "data_gap" and flag in out["flags"]


def test_ai_native_arithmetic():
    out = eco.compute(params("ai-native"))
    base = out["scenarios"]["base"]
    assert (base["contribution_m"], base["ier"], base["breakeven_tasks"]) == (25, 14.5, 540)
    assert base["gm_pct"] == pytest.approx(86.21) and base["p95_gm_pct"] == pytest.approx(58.62)
    assert out["vetoes"] == [] and out["caps"] == []


def test_ai_native_heavy_user_and_ier_gates():
    out = eco.compute(params("ai-native", tasks_per_user_m=200))
    assert {"p95_negative_margin_veto", "ier_below_3_veto"} <= set(out["flags"])
    assert any("Bear-Case" in c for c in eco.compute(params("ai-native", base_infra_m=10))["caps"])
    assert "ier_below_5_warn" in eco.compute(params("ai-native", tasks_per_user_m=130))["flags"]
    tripled = eco.compute(params("ai-native", agent_mult=3))
    assert tripled["scenarios"]["base"]["ier"] == pytest.approx(4.83)


def test_internal_tool_arithmetic_and_cap():
    out = eco.compute(params("internal-tool"))
    base = out["scenarios"]["base"]
    assert base == {"build_tco": 60000, "buy_tco": 120000, "saving": 60000, "crossover_year": 2}
    assert out["scenarios"]["bear"]["saving"] == 45000 and out["caps"] == []
    assert any("nicht billiger" in c for c in eco.compute(params("internal-tool", seats_y1=20))["caps"])
    assert any("Bear-Case" in c for c in eco.compute(params("internal-tool", seats_y1=22))["caps"])


def test_indie_waterfall_and_budget_veto():
    out = eco.compute(params("indie-game"))
    assert out["scenarios"]["base"] == {"units": 3000, "gross": 48000, "net_revenue": 36000,
                                        "developer_net": 25200, "result": 15200}
    assert out["vetoes"] == []
    assert "bear_net_below_dev_budget" in eco.compute(params("indie-game", dev_budget=11000))["flags"]
    taxed = eco.compute(params("indie-game", us_share_pct=50, us_withholding_pct=30))
    assert taxed["scenarios"]["base"]["developer_net"] == 25200 * 0.85


def test_valve_share_is_tiered():
    assert eco._valve(20_000_000) == 3_000_000 + 2_500_000
    assert eco._valve(60_000_000) == 3_000_000 + 10_000_000 + 2_000_000


@pytest.mark.parametrize("mode,over", [
    ("saas", {"gross_margin_pct": 0.8}), ("saas", {"monthly_churn_pct": 0.02}), ("saas", {"gross_margin_pct": 120}),
    ("saas", {"cac": 0}), ("internal-tool", {"maint_rate_pct": 0}), ("ai-native", {"p95_mult": 0.5}), ("ai-native", {"price_m": 0}), ("internal-tool", {"years": 30}),
    ("indie-game", {"y1_mult": 0.5}), ("indie-game", {"refund_rate_pct": 101}),
])
def test_unusable_input_is_rejected(mode, over):
    with pytest.raises(common.InputError):
        eco.compute(params(mode, **over))


@pytest.mark.parametrize("mode", PARAMS)
def test_full_run_passes_the_checker(tmp_path, mode):
    today = datetime.date.today()
    for name, data in (("dossier", case_dossier(mode)), ("review-audit", audit()),
                       ("review-redteam", case_redteam(today)), ("params", params(mode))):
        (tmp_path / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    assert score.main(["score", str(tmp_path)]) == 0
    (tmp_path / "report.md").write_text(
        "# Fall\n\n<!-- market-analysis:numbers -->\n\n" + "".join(
            f"## {s}\n\nText.\n\n" for s in validate.SECTIONS), encoding="utf-8")
    assert score.main(["render", str(tmp_path)]) == 0
    assert validate.main(["report", str(tmp_path)]) == 0, (tmp_path / "validation.json").read_text(encoding="utf-8")
    assert f"Modus: {mode}." in (tmp_path / "report.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode,bad,veto", [
    ("saas", {"gross_margin_pct": 55}, "G-KO-4"),
    ("ai-native", {"tasks_per_user_m": 200}, "G-KO-4"),
    ("indie-game", {"dev_budget": 20000}, "I-KO-3"),
])
def test_gate_input_cannot_be_loosened_without_a_new_fact(mode, bad, veto):
    d = case_dossier(mode)
    d["facts"][0]["text"] += " Früher gemessen: " + ", ".join(f"{v}" for v in bad.values()) + "."
    previous, findings = run(mode, p=params(mode, **bad), d=d)
    assert findings == [] and [v["id"] for v in previous["vetoes"]] == [veto]
    result, findings = run(mode, d=d, previous=previous)
    assert findings == [] and [v["id"] for v in result["vetoes"]] == [veto]
    assert result["verdict"] == previous["verdict"]
    field, good = next(iter(bad)), PARAMS[mode][next(iter(bad))]
    d["facts"].append({"id": "E9", "kind": "observed", "source": "Neue Messung", "supports": ["D4"],
                       "text": f"Neu gemessen wurden {good}."})
    renewed = params(mode)
    renewed["evidence"][field] = "E9"
    result, findings = run(mode, p=renewed, d=d, previous=previous)
    assert findings == [] and result["vetoes"] == [] and result["verdict"] == "GO"


@pytest.mark.parametrize("mode,first,second,field", [
    ("indie-game", {"us_share_pct": 50, "us_withholding_pct": 30}, {}, "us_withholding_pct"),
    ("internal-tool", {}, {"seat_growth_pct": 30}, "seat_growth_pct"),
    ("internal-tool", {}, {"years": 10}, "years"),
    ("internal-tool", {}, {"years": 1}, "years"),
    ("ai-native", {"agent_mult": 4}, {}, "agent_mult"),
])
def test_optional_inputs_and_defaults_are_held_too(mode, first, second, field):
    previous, _ = run(mode, p=params(mode, **first))
    result, findings = run(mode, p=params(mode, **second), previous=previous)
    assert findings == [] and field in result["held"]["amounts"]


def test_mode_switch_is_a_finding():
    previous, _ = run("saas", p=params("saas", gross_margin_pct=55,
                                       evidence={k: "E3" for k in PARAMS["saas"] if k != "gross_margin_pct"}))
    general = {"submodel": "general", "horizon_months": 12, "upfront_cost": 1, "recurring_cost_m": 1,
               "expected_value_m": 9}
    d = case_dossier("saas")
    d["mode"] = "general"
    assert any("Modus gewechselt" in f for f in run("saas", p=general, d=d, previous=previous)[1])


def test_params_and_dossier_must_agree_on_the_mode():
    assert any("passt nicht zum Modus" in f for f in run("saas", p=params("ai-native"))[1])


def test_internal_tool_needs_a_revisit_date():
    result, findings = score.evaluate(case_dossier("internal-tool"), audit(), redteam(), params("internal-tool"),
                                      None, TODAY)
    assert any("6 bis 12 Monate" in f for f in findings)


def test_indie_has_its_own_weights_and_vetoes():
    result, findings = run("indie-game")
    assert findings == [] and result["dimensions"]["D1"]["weight"] == 25
    a = audit()
    a["vetoes"] = [{"id": "G-KO-3", "evidence": [], "reason": "r"}]
    with pytest.raises(common.InputError):
        run("indie-game", a=a)
    a["vetoes"] = [{"id": "I-KO-5", "evidence": [], "reason": "r"}]
    assert run("indie-game", a=a)[0]["verdict"] == "NO-GO"


def test_formats_review_examples_score_without_findings(tmp_path):
    text = (SKILL / "references/formats.md").read_text(encoding="utf-8")
    blocks = [json.loads(part.split("```")[0]) for part in text.split("```json\n")[1:]]
    result, findings = score.evaluate(blocks[0], blocks[1], blocks[2], blocks[3], None, TODAY)
    assert findings == []


@pytest.mark.parametrize("mode", PARAMS)
def test_reference_names_every_input_and_veto(mode):
    text = (SKILL / f"references/mode-{mode}.md").read_text(encoding="utf-8")
    for name in (*eco.MODELS[mode].fields, *modes.MODES[mode].vetoes):
        assert name in text, name
    assert "## Vergleichswerte" in text
