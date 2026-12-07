"""triage.py (Spec 30, Teil D): Klasse je Fund, Reihenfolge der Regeln, Befundliste."""

import json

import pytest

from conftest import REPO_ROOT, load_script

triage = load_script("skills/subagent-dev/scripts/triage.py")
PLAN = "docs/plans/x.md"


def _finding(n, **fields):
    base = {"file": f"src/m{n}.py", "line": n, "summary": f"Fund {n}", "failure_scenario": "Ablauf",
            "kind": "fehler", "spec_gap": False, "origin": "diff", "severe": False,
            "id": f"01JE{n:022d}", "fingerprint": f"fehler|src/m{n}.py|f{n}", "evidence_level": "B",
            "verdict": "bestätigt"}
    base.update(fields)
    return base


def _classify(finding, **state):
    full = triage.empty_state()
    full.update(state)
    return triage.classify(finding, full)[:2]


def test_merged_findings_json_shape_is_what_triage_reads(tmp_path):
    """So schreibt `merge` einen Fund: mit id, fingerprint und evidence_level."""
    whole = {"_meta": {"skill": "deep-review"}, "findings": [_finding(1), _finding(2, kind="regelverstoss", rule="ERR-01")]}
    result = triage.run_triage(list(enumerate(whole["findings"], 1)), plan=PLAN, run="lauf-1",
                               ledger_path=tmp_path / "findings.jsonl")
    assert [(row["class"], row["rule"]) for row in result["findings"]] == [("Beleg zuerst", 10), ("jetzt beheben", 9)]
    assert result["fix_task"] == [1, 2]


@pytest.mark.parametrize("fields, state, expected", [
    ({"verdict": "widerlegt"}, {}, ("abgelehnt", 1)),
    ({}, {"declined": {"01JE0000000000000000000001"}}, ("abgelehnt", 1)),
    ({"kind": "stil", "evidence_level": "C"}, {"accepted": {"01JE0000000000000000000001"}}, ("jetzt beheben", 2)),
    ({"severe": True}, {}, ("vorlegen", 3)),
    ({}, {"declined_fingerprints": {"fehler|src/m1.py|f1": "01JEALT"}}, ("vorlegen", 4)),
    ({"origin": "vorbestehend"}, {}, ("später", 5)),
    ({"spec_gap": True}, {}, ("entscheiden", 6)),
    ({"kind": "stil"}, {}, ("nur Hinweis", 7)),
    ({"kind": "regelverstoss", "evidence_level": "C", "verdict": None}, {}, ("nur Hinweis", 7)),
    ({"kind": "struktur"}, {}, ("umbauen", 8)),
    ({"kind": "regelverstoss"}, {}, ("jetzt beheben", 9)),
    ({"kind": "regelverstoss", "evidence_level": "A"}, {}, ("jetzt beheben", 9)),
    ({"evidence_level": "A"}, {}, ("jetzt beheben", 9)),
    ({}, {}, ("Beleg zuerst", 10)),
    ({"kind": "risiko"}, {}, ("vorlegen", 11)),
])
def test_each_rule(fields, state, expected):
    assert _classify(_finding(1, **fields), **state) == expected


def test_order_severe_beats_level_c_and_style():
    assert _classify(_finding(1, severe=True, evidence_level="C", verdict="unklar")) == ("vorlegen", 3)
    assert _classify(_finding(1, severe=True, kind="stil")) == ("vorlegen", 3)


def test_order_refuted_beats_severe_and_accept():
    assert _classify(_finding(1, severe=True, verdict="widerlegt")) == ("abgelehnt", 1)
    assert _classify(_finding(1, verdict="widerlegt"), accepted={"01JE0000000000000000000001"}) == ("abgelehnt", 1)


def test_order_old_origin_beats_spec_gap_and_structure():
    assert _classify(_finding(1, origin="vorbestehend", spec_gap=True)) == ("später", 5)
    assert _classify(_finding(1, origin="vorbestehend", kind="struktur")) == ("später", 5)


def test_order_spec_gap_beats_fix():
    assert _classify(_finding(1, spec_gap=True, kind="regelverstoss")) == ("entscheiden", 6)


def test_order_unclear_error_is_note_only():
    assert _classify(_finding(1, verdict="unklar", evidence_level="C")) == ("nur Hinweis", 7)


def test_order_structure_with_level_c_is_note_only():
    assert _classify(_finding(1, kind="struktur", evidence_level="C", verdict=None)) == ("nur Hinweis", 7)


def test_own_declined_fingerprint_is_rule_one_not_four():
    state = {"declined": {"01JE0000000000000000000001"},
             "declined_fingerprints": {"fehler|src/m1.py|f1": "01JE0000000000000000000001"}}
    assert _classify(_finding(1), **state) == ("abgelehnt", 1)


def test_null_fingerprint_never_matches_a_declined_one():
    assert _classify(_finding(1, fingerprint=None), declined_fingerprints={None: "01JEALT"}) == ("Beleg zuerst", 10)


def test_findings_without_fields_go_to_the_user():
    bare = {"file": "src/a.py", "line": 3, "summary": "aus /code-review", "failure_scenario": "x"}
    assert _classify(bare) == ("vorlegen", 11)
    inherited = dict(bare, kind=None, evidence_level="C", id="01JEALT000000000000000000Z")
    assert _classify(inherited) == ("vorlegen", 11)


def test_finding_without_id_gets_a_stable_identity():
    bare = {"file": "src/a.py", "line": 3, "summary": "aus /code-review"}
    first, second = triage.finding_identity(bare), triage.finding_identity(dict(bare, failure_scenario="anders"))
    assert first == second and first.startswith("k:")
    assert triage.finding_identity(dict(bare, line=4)) != first


def _run(tmp_path, findings, run="lauf-1", plan=PLAN, **flags):
    return triage.run_triage(list(enumerate(findings, 1)), plan=plan, run=run,
                             ledger_path=tmp_path / ".skills" / "subagent-dev" / "findings.jsonl", **flags)


def _ledger(tmp_path):
    path = tmp_path / ".skills" / "subagent-dev" / "findings.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_ledger_has_meta_first_and_one_line_per_call_and_finding(tmp_path):
    findings = [_finding(1), _finding(2, kind="stil")]
    _run(tmp_path, findings)
    _run(tmp_path, findings)
    lines = _ledger(tmp_path)
    assert lines[0] == {"_meta": {"skill": "subagent-dev", "schema": 1,
                                  "generated": "python skills/subagent-dev/scripts/plan_to_tasks.py fix-task"}}
    assert len(lines) == 5 and all("_meta" not in line for line in lines[1:])
    assert set(lines[1]) == {"id", "fingerprint", "class", "rule", "decision", "plan", "run", "at"}
    assert (lines[1]["plan"], lines[1]["run"], lines[2]["class"]) == (PLAN, "lauf-1", "nur Hinweis")


def test_second_call_with_accept_reclassifies_the_same_file(tmp_path):
    findings = [_finding(1, kind="risiko"), _finding(2)]
    first = _run(tmp_path, findings)
    assert first["fix_task"] == [2] and first["findings"][0]["class"] == "vorlegen"
    second = _run(tmp_path, findings, accept=[1])
    assert second["fix_task"] == [1, 2]
    assert (second["findings"][0]["class"], second["findings"][0]["note"]) == ("jetzt beheben", "vom Nutzer freigegeben")
    third = _run(tmp_path, findings)
    assert third["fix_task"] == [1, 2], "die Freigabe gilt je id weiter"


def test_decline_then_same_fingerprint_with_new_id_goes_to_the_user(tmp_path):
    declined = _run(tmp_path, [_finding(1)], decline=[1])
    assert declined["findings"][0]["class"] == "abgelehnt" and declined["fix_task"] == []
    twin = _finding(1, id="01JENEU0000000000000000002")
    again = _run(tmp_path, [twin], run="lauf-2")
    row = again["findings"][0]
    assert (row["class"], row["rule"]) == ("vorlegen", 4) and "01JE0000000000000000000001" in row["note"]
    same = _run(tmp_path, [_finding(1)], run="lauf-2")
    assert same["findings"][0]["class"] == "abgelehnt"


def test_accept_after_decline_lifts_the_decline(tmp_path):
    _run(tmp_path, [_finding(1)], decline=[1])
    lifted = _run(tmp_path, [_finding(1)], accept=[1])
    assert lifted["findings"][0]["rule"] == 2
    twin = _finding(1, id="01JENEU0000000000000000002")
    assert _run(tmp_path, [twin])["findings"][0]["rule"] == 10


def test_accepting_one_of_two_declined_twins_keeps_rule_four_for_the_third(tmp_path):
    fingerprint = "regelverstoss|a.py|foo"
    twins = [_finding(n, kind="regelverstoss", fingerprint=fingerprint) for n in (1, 2, 3)]
    first = _run(tmp_path, twins, decline=[1, 2])
    assert first["findings"][2]["rule"] == 4
    second = _run(tmp_path, twins, accept=[2])
    assert [row["rule"] for row in second["findings"]] == [1, 2, 4]
    assert second["fix_task"] == [2]


def test_decisions_of_another_plan_do_not_count(tmp_path):
    _run(tmp_path, [_finding(1)], decline=[1], plan="docs/plans/anderer.md")
    assert _run(tmp_path, [_finding(1)])["findings"][0]["class"] == "Beleg zuerst"


def test_unknown_number_and_contradiction_are_errors(tmp_path):
    with pytest.raises(triage.TriageError, match="--accept nennt 7"):
        _run(tmp_path, [_finding(1)], accept=[7])
    with pytest.raises(triage.TriageError, match="denselben Fund"):
        _run(tmp_path, [_finding(1)], accept=[1], decline=[1])


def test_unreadable_ledger_is_an_error_not_an_empty_list(tmp_path):
    path = tmp_path / ".skills" / "subagent-dev" / "findings.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"_meta": {}}\nkaputt\n', encoding="utf-8")
    with pytest.raises(triage.TriageError, match="Zeile 2"):
        _run(tmp_path, [_finding(1)])


def _ledger_file(tmp_path, text, encoding="utf-8"):
    path = tmp_path / ".skills" / "subagent-dev" / "findings.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding=encoding)
    return path


def test_ledger_with_bom_stays_readable(tmp_path):
    meta = json.dumps({"_meta": triage.LEDGER_META})
    decline = json.dumps({"id": "01JE0000000000000000000001", "fingerprint": None, "decision": "decline", "plan": PLAN})
    _ledger_file(tmp_path, f"{meta}\n{decline}\n", encoding="utf-8-sig")
    assert _run(tmp_path, [_finding(1)])["findings"][0]["class"] == "abgelehnt"
    assert _run(tmp_path, [_finding(1)])["findings"][0]["class"] == "abgelehnt"


def test_line_separator_in_a_finding_keeps_the_ledger_readable(tmp_path):
    odd = _finding(1, file="src/a b.py", fingerprint="fehler|a b.py|foo", summary="x\x85y")
    _run(tmp_path, [odd])
    assert _run(tmp_path, [odd])["findings"][0]["class"] == "Beleg zuerst"


def test_ledger_without_final_newline_gets_one_before_the_next_line(tmp_path):
    _ledger_file(tmp_path, json.dumps({"_meta": triage.LEDGER_META}))
    _run(tmp_path, [_finding(1)])
    assert _run(tmp_path, [_finding(1)])["findings"][0]["class"] == "Beleg zuerst"
    assert len(_ledger(tmp_path)) == 3


@pytest.mark.parametrize("line", [
    {"id": ["x"], "plan": PLAN, "decision": "decline"},
    {"id": "01JEALT", "fingerprint": ["x"], "plan": PLAN, "decision": "decline"},
])
def test_ledger_field_of_the_wrong_type_is_an_error_with_the_line(tmp_path, line):
    _ledger_file(tmp_path, json.dumps({"_meta": triage.LEDGER_META}) + "\n" + json.dumps(line) + "\n")
    with pytest.raises(triage.TriageError, match="Zeile 2"):
        _run(tmp_path, [_finding(1)])


def test_finding_with_a_fingerprint_that_is_no_text_is_an_error(tmp_path):
    with pytest.raises(triage.TriageError, match="Fund 2: `fingerprint`"):
        _run(tmp_path, [_finding(1), _finding(2, fingerprint=["x"])], decline=[2])


def test_counts_and_summary_line(tmp_path):
    result = _run(tmp_path, [_finding(1), _finding(2, kind="stil"), _finding(3, spec_gap=True), _finding(4)])
    assert result["counts"]["Beleg zuerst"] == 2 and result["counts"]["abgelehnt"] == 0
    assert triage.summary_line(result["counts"]) == "2 Beleg zuerst, 1 entscheiden, 1 nur Hinweis"
    assert triage.summary_line({}) == "keine Funde"


def test_triage_imports_nothing_from_the_skill():
    source = (REPO_ROOT / "skills" / "subagent-dev" / "scripts" / "triage.py").read_text(encoding="utf-8")
    assert "plan_to_tasks" not in "\n".join(line for line in source.splitlines() if line.startswith(("import ", "from ")))
    assert "Tier 1" in source
