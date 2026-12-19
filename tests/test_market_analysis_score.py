import json
import sys

import pytest

from conftest import REPO_ROOT, load_script
from market_analysis_case import TODAY, audit, dossier, econ_params, redteam, write_case

SCRIPTS = "skills/market-analysis/scripts"
sys.path.insert(0, str(REPO_ROOT / SCRIPTS))
score = load_script(f"{SCRIPTS}/score_assessment.py")
common = sys.modules["ma_common"]


def run(d=None, a=None, r=None, p=None, previous=None):
    result, findings = score.evaluate(d or dossier(), a or audit(), r or redteam(), p or econ_params(),
                                      previous, TODAY)
    return {**result, "_meta": {"schema": 1}}, findings


def with_anchors(**anchors):
    a = audit()
    for key, value in anchors.items():
        a["dimensions"][key]["anchor"] = value
    return a


def test_strong_case_with_observed_evidence_is_go():
    result, findings = run()
    assert findings == []
    assert (result["total"], result["verdict"], result["caps"]) == (75, "GO", [])


@pytest.mark.parametrize("evidence", [["E3"], ["E5"]])  # Behauptung; beobachtet, trägt aber D2 und D6
def test_high_anchor_needs_an_observed_fact_for_this_dimension(evidence):
    a = audit()
    a["dimensions"]["D1"]["evidence"] = evidence
    result, _ = run(a=a)
    assert (result["dimensions"]["D1"]["stated"], result["dimensions"]["D1"]["anchor"]) == (75, 50)
    assert result["verdict"] == "VALIDATE-FIRST"


def test_go_needs_an_observed_fact_for_d1():
    a = with_anchors(D1=50, D2=100, D3=100, D4=100)
    a["dimensions"]["D1"]["evidence"] = ["E3"]
    result, _ = run(a=a)
    assert (result["verdict_uncapped"], result["verdict"]) == ("GO", "VALIDATE-FIRST")
    assert any("D1" in cap for cap in result["caps"])


def test_one_dimension_below_50_blocks_go():
    result, _ = run(a=with_anchors(D4=0, D1=100, D2=100, D3=100, D5=100, D6=100))
    assert (result["verdict_uncapped"], result["verdict"]) == ("GO", "VALIDATE-FIRST")


def test_fact_may_not_carry_every_dimension():
    d = dossier()
    d["facts"][1]["supports"] = ["D1", "D2", "D3"]
    assert run(d=d)[1]


@pytest.mark.parametrize("veto,verdict", [("G-KO-3", "RE-ARCHITECT"), ("G-KO-5", "NO-GO"), ("G-KO-1", "NO-GO")])
def test_veto_caps_the_verdict(veto, verdict):
    r = redteam()
    r["vetoes"] = [{"id": veto, "evidence": ["E1"], "reason": "r"}]
    assert run(r=r)[0]["verdict"] == verdict


def test_veto_never_lifts_a_weak_case():
    a = with_anchors(D1=25, D2=25, D3=25, D4=25, D5=25, D6=25)
    a["vetoes"] = [{"id": "G-KO-3", "evidence": ["E1"], "reason": "r"}]
    assert run(a=a)[0]["verdict"] == "NO-GO"


def test_veto_from_both_reviewers_is_one_veto():
    a, r = audit(), redteam()
    a["vetoes"] = [{"id": "G-KO-3", "evidence": ["E1"], "reason": "r"}]
    r["vetoes"] = [{"id": "G-KO-3", "evidence": ["E2"], "reason": "s"}]
    assert run(a=a, r=r)[0]["vetoes"] == [{"id": "G-KO-3", "evidence": ["E1", "E2"], "reason": "r", "source": "review"}]


def test_negative_bear_case_sets_veto_4_without_the_reviewer():
    result, _ = run(p=econ_params(expected_value_m=200))
    assert [(v["id"], v["source"]) for v in result["vetoes"]] == [("G-KO-4", "economics")]
    assert result["verdict"] == "RE-ARCHITECT"


@pytest.mark.parametrize("over,cap", [
    ({"expected_value_m": None}, "Datenlücke"),
    ({"upfront_cost": None}, "Datenlücke"),
    ({"evidence": {"upfront_cost": "E1", "recurring_cost_m": "E1"}}, "belegt: expected_value_m"),
    ({"evidence": {"expected_value_m": "E2"}}, "belegt: upfront_cost, recurring_cost_m"),
    ({"evidence": {}}, "belegt:"),
])
def test_weak_economics_cap_go(over, cap):
    result, _ = run(p=econ_params(**over))
    assert result["verdict"] == "VALIDATE-FIRST"
    assert any(cap in c for c in result["caps"]), result["caps"]


@pytest.mark.parametrize("upfront,cap", [(10**7, "nicht zurück"), (3550, "Barwert")])
def test_weak_return_caps_go(upfront, cap):
    d = dossier()
    d["facts"][0]["text"] += f" Einmalig fallen {upfront} EUR an."
    result, findings = run(d=d, p=econ_params(upfront_cost=upfront))
    assert findings == [] and any(cap in c for c in result["caps"]), result["caps"]


def test_amount_must_be_stated_in_the_cited_fact():
    p = econ_params(expected_value_m=1_000_000,
                    evidence={"upfront_cost": "E1", "recurring_cost_m": "E1", "expected_value_m": "E5"})
    assert any("steht nicht im zitierten Fakt" in f for f in run(p=p)[1])


def test_bear_loss_stays_visible_with_a_data_gap():
    d = dossier()
    d["facts"][0]["text"] = "Der Betrieb kostet 500 EUR, der Nutzen liegt bei 100 EUR."
    p = econ_params(expected_value_m=100, recurring_cost_m=500,
                    evidence={"recurring_cost_m": "E1", "expected_value_m": "E1"})
    del p["upfront_cost"]
    result, _ = run(d=d, p=p)
    assert [v["id"] for v in result["vetoes"]] == ["G-KO-4"]
    assert result["verdict"] == "RE-ARCHITECT"


def test_ach_drops_non_diagnostic_rows_and_counts_groups_once():
    d, r = dossier(), redteam()
    for fact in d["facts"]:
        fact.update(kind="observed", source="Notizen")
    r["ach"] = [
        {"evidence": "E1", "H1": "C", "H2": "C", "H3": "C"},  # nicht diagnostisch
        {"evidence": "E2", "H1": "I", "H2": "C", "H3": "C", "group": "g"},
        {"evidence": "E3", "H1": "I", "H2": "C", "H3": "C", "group": "g"},
        {"evidence": "E4", "H1": "C", "H2": "I", "H3": "I"},
        {"evidence": "E5", "H1": "C", "H2": "I", "H3": "I"},
    ]
    ach = run(d=d, r=r)[0]["ach"]
    assert (ach["dropped"], ach["inconsistent"], ach["leader"]) == (["E1"], {"H1": 1, "H2": 2, "H3": 2}, "H1")


def test_ach_fact_in_two_groups_counts_once():
    r = redteam()
    r["ach"] = [{"evidence": "E5", "H1": "C", "H2": "C", "H3": "I", "group": "a"},
                {"evidence": "E5", "H1": "C", "H2": "C", "H3": "I", "group": "b"},
                {"evidence": "E2", "H1": "I", "H2": "C", "H3": "C"}]
    result, _ = run(r=r)
    assert (result["ach"]["inconsistent"]["H3"], result["verdict"]) == (1, "VALIDATE-FIRST")


@pytest.mark.parametrize("kind", ["claim", "assumption"])
def test_ach_counts_observed_facts_only(kind):
    d, r = dossier(), redteam()
    d["facts"].append({"id": "E9", "kind": kind, "text": "Alle lieben es.", "question": "Wer zahlt?"})
    r["ach"] = [{"evidence": "E9", "H1": "C", "H2": "C", "H3": "I", "group": "g"}]
    result, findings = run(d=d, r=r)
    assert findings == [] and result["verdict"] == "VALIDATE-FIRST"
    assert (result["ach"]["unobserved"], result["ach"]["diagnostic"], result["ach"]["leader"]) == (["E9"], 0, None)
    economics = score.economics_for(econ_params(), {f["id"]: f for f in d["facts"]})
    assert "Nicht beobachtet und nicht gezählt: E9." in score.block(result, economics)


@pytest.mark.parametrize("rows,leader", [
    ([], None),
    ([{"evidence": "E1", "H1": "C", "H2": "I", "H3": "C"}], "H3"),  # H3 nicht widerlegt
    ([{"evidence": "E1", "H1": "I", "H2": "C", "H3": "C"}], "H3"),  # spricht gegen H1
])
def test_ach_without_evidence_against_failure_caps_go(rows, leader):
    r = redteam()
    r["ach"] = rows
    result, _ = run(r=r)
    assert (result["ach"]["leader"], result["verdict"]) == (leader, "VALIDATE-FIRST")


@pytest.mark.parametrize("against_viable", [[], ["E2"]])  # H2 führt allein oder mit Abstand
def test_niche_plateau_is_named_but_does_not_block_go(against_viable):
    r = redteam()
    r["ach"] = [{"evidence": "E5", "H1": "C", "H2": "C", "H3": "I"},
                {"evidence": "E1", "H1": "C", "H2": "C", "H3": "I"}]
    r["ach"] += [{"evidence": e, "H1": "I", "H2": "C", "H3": "C"} for e in against_viable]
    result, findings = run(r=r)
    assert findings == [] and (result["ach"]["leader"], result["verdict"]) == ("H2", "GO")
    economics = score.economics_for(econ_params(), {f["id"]: f for f in dossier()["facts"]})
    assert "Plateau ist nicht widerlegt" in score.block(result, economics)


@pytest.mark.parametrize("change", [
    lambda a, r: r["kill_criteria"].pop(),
    lambda a, r: r["kill_criteria"][0].update(threshold="wenige"),
    lambda a, r: r["kill_criteria"][0].update(by="2020-01-01"),
    lambda a, r: r["kill_criteria"][0].update(by="bald"),
    lambda a, r: r["kill_criteria"][2].update(cause=1),
    lambda a, r: r["premortem"].pop(),
    lambda a, r: a.pop("reference_class"),
    lambda a, r: a["dimensions"]["D2"].update(evidence=["E99"]),
    lambda a, r: a["dimensions"]["D5"].update(evidence=[]),
    lambda a, r: r["ach"].append({"evidence": "E99", "H1": "C", "H2": "I", "H3": "I"}),
])
def test_rule_violations_are_findings(change):
    a, r = audit(), redteam()
    change(a, r)
    assert run(a=a, r=r)[1]


def test_coloured_dossier_blocks_scoring():
    d = dossier(subject="Unsere bahnbrechende Plattform.")
    assert run(d=d)[1]


@pytest.mark.parametrize("change", [
    lambda a, r: a["dimensions"].pop("D6"),
    lambda a, r: a["dimensions"]["D1"].update(anchor=80),
    lambda a, r: a["vetoes"].append({"id": "G-KO-9", "evidence": [], "reason": "r"}),
    lambda a, r: r["ach"][0].update(H1="X"),
    lambda a, r: r.update(ach="keine"),
])
def test_malformed_review_is_an_input_error(change):
    a, r = audit(), redteam()
    change(a, r)
    with pytest.raises(common.InputError):
        run(a=a, r=r)


def weak():
    a = audit()
    for key in a["dimensions"]:
        a["dimensions"][key] = {"anchor": 25, "evidence": ["E3"], "reason": "dünn"}
    return a


def with_fact(**fact):
    d = dossier()
    d["facts"].append({"id": "E9", **fact})
    return d


def lifted(evidence="E9", **anchors):
    a = weak()
    for key, value in anchors.items():
        a["dimensions"][key] = {"anchor": value, "evidence": [evidence], "reason": "r"}
    return a


def lossy():
    """Belegter Verlust: Kosten 500, Nutzen 400; der Betrag 100 stünde auch in einem alten Fakt."""
    d = dossier()
    d["facts"][0]["text"] = "Einmalig 1000 EUR, der Betrieb kostet 500 EUR, der Nutzen 400 EUR, die Miete 100 EUR."
    p = econ_params(recurring_cost_m=500, evidence={k: "E1" for k in ("upfront_cost", "recurring_cost_m", "expected_value_m")})
    return d, p


@pytest.mark.parametrize("change", [
    lambda p: p.update(recurring_cost_m=100, evidence={**p["evidence"], "notiz": "E9"}),
    lambda p: p.update(recurring_cost_m=100),
    lambda p: p.pop("recurring_cost_m"),
    lambda p: p.pop("expected_value_m"),
])
def test_amounts_do_not_improve_without_a_new_backing_fact(change):
    d, p = lossy()
    previous, findings = run(d=d, p=p)
    assert findings == [] and previous["verdict"] == "RE-ARCHITECT"
    d["facts"].append({"id": "E9", "kind": "observed", "source": "Registrierung",
                       "text": "Die Domain ist registriert.", "supports": ["D6"]})
    change(p)
    result, findings = run(d=d, p=p, previous=previous)
    assert findings == []
    assert result["verdict"] == "RE-ARCHITECT" and [v["id"] for v in result["vetoes"]] == ["G-KO-4"]


def test_newly_backed_amount_resolves_the_economics_veto():
    d, p = lossy()
    previous, _ = run(d=d, p=p)
    d["facts"].append({"id": "E9", "kind": "observed", "source": "Angebot",
                       "text": "Neues Angebot: Betrieb 100 EUR im Monat.", "supports": ["D4"]})
    p.update(recurring_cost_m=100, evidence={**p["evidence"], "recurring_cost_m": "E9"})
    result, findings = run(d=d, p=p, previous=previous)
    assert findings == [] and result["vetoes"] == [] and result["verdict"] == "GO"


@pytest.mark.parametrize("text,amount", [
    ("Kunde seit dem 1.1.2026.", 112026),
    ("Stand 2026-12-19.", 20261219),
    ("Version 1.2.3 läuft.", 123),
])
def test_dates_and_versions_do_not_back_an_amount(text, amount):
    d = dossier()
    d["facts"][4]["text"] = text
    p = econ_params(expected_value_m=amount,
                    evidence={"upfront_cost": "E1", "recurring_cost_m": "E1", "expected_value_m": "E5"})
    assert any("steht nicht im zitierten Fakt" in f for f in run(d=d, p=p)[1])


def test_new_fact_that_was_not_cited_yet_still_counts_later():
    previous, _ = run(a=weak())
    d = with_fact(kind="observed", source="Rechnung", text="Drei Vorauszahlungen.", supports=["D1"])
    forgot, _ = run(d=d, a=weak(), previous=previous)
    assert forgot["open_facts"] == ["E9"]
    fixed, findings = run(d=d, a=lifted(D1=75), previous=forgot)
    assert findings == [] and fixed["dimensions"]["D1"]["anchor"] == 75 and fixed["open_facts"] == []
    down, _ = run(d=d, a=weak(), previous=fixed)
    again, _ = run(d=d, a=lifted(D1=75), previous=down)
    assert again["dimensions"]["D1"]["anchor"] == 25


def test_bad_news_does_not_lift_the_verdict():
    against_h1 = redteam()
    against_h1["ach"] = [{"evidence": "E2", "H1": "I", "H2": "C", "H3": "C"}]
    previous, _ = run(r=against_h1)
    assert previous["verdict"] == "VALIDATE-FIRST"
    d = with_fact(kind="observed", source="Angebot", text="Neues Angebot: Betrieb 150 EUR je Monat.",
                  supports=["D4"])
    worse = redteam()
    worse["ach"].append({"evidence": "E9", "H1": "I", "H2": "C", "H3": "C"})
    p = econ_params(recurring_cost_m=150,
                    evidence={"upfront_cost": "E1", "recurring_cost_m": "E9", "expected_value_m": "E2"})
    result, findings = run(d=d, p=p, r=worse, previous=previous)
    assert findings == [] and result["verdict"] == "VALIDATE-FIRST"


def test_held_review_veto_keeps_its_origin():
    a = audit()
    a["vetoes"] = [{"id": "G-KO-4", "evidence": ["E1"], "reason": "Kapazität fehlt."}]
    first, _ = run(a=a)
    second, _ = run(previous=first)
    assert second["vetoes"][0]["source"] == "review"
    d = with_fact(kind="observed", source="Angebot", text="Neues Angebot: Betrieb 90 EUR je Monat.",
                  supports=["D5"])
    p = econ_params(recurring_cost_m=90,
                    evidence={"upfront_cost": "E1", "recurring_cost_m": "E9", "expected_value_m": "E2"})
    third, _ = run(d=d, p=p, previous=second)
    assert [v["id"] for v in third["vetoes"]] == ["G-KO-4"]


def test_long_horizon_needs_an_observed_fact():
    result, _ = run(p=econ_params(horizon_months=60))
    assert result["verdict"] == "VALIDATE-FIRST" and any("horizon_months" in c for c in result["caps"])


def test_reason_with_an_unbacked_figure_is_refused_before_scoring():
    a = audit()
    a["dimensions"]["D1"]["reason"] = "Der Markt ist 5000000 EUR groß."
    assert any("unbelegte Zahl" in f for f in run(a=a)[1])


def test_claim_backed_amount_is_marked_unverified():
    p = econ_params(expected_value_m=30, evidence={"upfront_cost": "E1", "recurring_cost_m": "E1",
                                                   "expected_value_m": "E3"})
    out = score.economics_for(p, {f["id"]: f for f in dossier()["facts"]})
    assert out["assumed"] == ["expected_value_m"]


@pytest.mark.parametrize("fact", [
    {"kind": "claim", "text": "Alle Freunde sind begeistert.", "question": "Wer würde zahlen?"},
    {"kind": "observed", "source": "Nutzer", "text": dossier()["facts"][4]["text"] + " Stand bestätigt.", "supports": ["D1"]},
    {"kind": "observed", "source": "Zeitung", "text": "Es regnete am Dienstag."},
    {"kind": "observed", "source": "Rechnung", "text": "Ein Lieferant ist zugesagt.", "supports": ["D5"]},
])
def test_pressure_or_unrelated_facts_cannot_improve(fact):
    previous, _ = run(a=weak())
    assert previous["verdict"] == "NO-GO"
    result, findings = run(d=with_fact(**fact), a=lifted(D1=50, D2=50), previous=previous)
    assert findings == []
    assert (result["verdict"], result["total"]) == ("NO-GO", previous["total"])
    assert any(note.startswith("D1 bleibt 25") for note in result["held"]["notes"])


@pytest.mark.parametrize("change", [
    lambda d: d["facts"][2].update(text=d["facts"][2]["text"] + " Stand bestätigt."),
    lambda d: d["facts"][2].update(kind="observed", source="Nutzer", supports=["D1"]),
    lambda d: d["facts"].pop(3),
])
def test_old_facts_are_immutable(change):
    previous, _ = run(a=weak())
    d = dossier()
    change(d)
    assert any("geändert oder entfernt" in f for f in run(d=d, a=weak(), previous=previous)[1])


def test_new_observed_evidence_lifts_only_the_dimension_it_supports():
    previous, _ = run(a=weak())
    d = with_fact(kind="observed", source="Rechnung", text="Drei Vorauszahlungen.", supports=["D1"])
    a = lifted(D1=75)
    a["dimensions"]["D5"] = {"anchor": 50, "evidence": ["E1"], "reason": "Prüferstreuung."}
    result, findings = run(d=d, a=a, previous=previous)
    assert findings == []
    assert (result["dimensions"]["D1"]["anchor"], result["dimensions"]["D5"]["anchor"]) == (75, 25)
    assert result["total"] == previous["total"] + 10


def test_unrelated_new_fact_does_not_lift_a_cap():
    previous, _ = run(p=econ_params(evidence={"upfront_cost": "E1", "recurring_cost_m": "E1"}))
    assert previous["verdict"] == "VALIDATE-FIRST"
    d = with_fact(kind="observed", source="Registrierung", text="Die Domain ist registriert.", supports=["D6"])
    result, _ = run(d=d, previous=previous)
    assert (result["verdict_uncapped"], result["verdict"]) == ("GO", "VALIDATE-FIRST")


def test_removed_veto_needs_a_resolving_fact_for_its_dimension():
    a = audit()
    a["vetoes"] = [{"id": "G-KO-3", "evidence": ["E3"], "reason": "r"}]
    previous, _ = run(a=a)
    held, _ = run(previous=previous)
    assert [v["id"] for v in held["vetoes"]] == ["G-KO-3"] and held["verdict"] == "RE-ARCHITECT"
    d = with_fact(kind="observed", source="Vertrag", text="Ein Kanal ist vertraglich zugesagt.", supports=["D3"])
    cleared = audit()
    cleared["resolved"] = [{"id": "G-KO-3", "evidence": ["E9"]}]
    result, findings = run(d=d, a=cleared, previous=previous)
    assert findings == [] and result["vetoes"] == [] and result["verdict"] == "GO"


@pytest.mark.parametrize("change", [
    lambda k: k.update(by="2100-01-01"),
    lambda k: k.update(threshold="weniger als 0"),
    lambda k: k.update(metric="Interessenten"),
])
def test_kill_criteria_stay_without_new_evidence(change):
    previous, _ = run()
    r = redteam()
    change(r["kill_criteria"][0])
    result, findings = run(r=r, previous=previous)
    assert findings == [] and result["kill_criteria"] == previous["kill_criteria"]


def test_previous_state_with_other_schema_is_refused():
    previous, _ = run()
    previous["_meta"]["schema"] = 2
    with pytest.raises(common.InputError):
        run(previous=previous)


def test_cli_holds_the_old_verdict_and_stays_reproducible(tmp_path):
    write_case(tmp_path, a=weak())
    assert score.main(["score", str(tmp_path)]) == 0
    (tmp_path / "review-audit.json").write_text(json.dumps(audit()), encoding="utf-8")
    assert score.main(["score", str(tmp_path)]) == 0
    stored = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))
    assert stored["verdict"] == "NO-GO" and stored["held"]["anchors"]["D1"] == 25
    (tmp_path / "report.md").write_text("<!-- market-analysis:numbers -->\n", encoding="utf-8")
    assert score.main(["render", str(tmp_path)]) == 0
    assert "Gegenüber dem früheren Stand" in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_cli_refuses_unreadable_previous_scores(tmp_path):
    write_case(tmp_path)
    (tmp_path / "scores.json").write_text("{kaputt", encoding="utf-8")
    assert score.main(["score", str(tmp_path)]) == 3


def test_render_fills_marker_once(tmp_path):
    write_case(tmp_path)
    (tmp_path / "report.md").write_text("# Bericht\n\n<!-- market-analysis:numbers -->\n\nRest\n", encoding="utf-8")
    assert score.main(["score", str(tmp_path)]) == 0
    assert score.main(["render", str(tmp_path)]) == 0
    first = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert first.startswith("<!-- skill: market-analysis | schema: 1 |")
    assert "**GO** · 75 von 100 Punkten" in first and "[UNVERIFIED_BASE_RATE]" in first and "Rest" in first
    assert score.main(["render", str(tmp_path)]) == 0
    assert (tmp_path / "report.md").read_text(encoding="utf-8") == first


def test_render_without_marker_or_scores_is_an_input_error(tmp_path):
    write_case(tmp_path)
    (tmp_path / "report.md").write_text("# Bericht\n", encoding="utf-8")
    assert score.main(["render", str(tmp_path)]) == 3
    assert score.main(["score", str(tmp_path)]) == 0
    assert score.main(["render", str(tmp_path)]) == 3
