"""Rangfolge aus Paarvergleichen (Spec 31, Stufe 3)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/market-analysis/scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import market_analysis_case as case  # noqa: E402
import rank_concepts as ranking  # noqa: E402
import score_assessment as score  # noqa: E402


def make(base, slug, anchor=75, veto=None, support="D5"):
    folder = base / slug
    folder.mkdir()
    dossier = case.dossier(slug=slug, subject=f"Vorhaben {slug}.")
    dossier["facts"].append({"id": "E6", "kind": "observed", "source": "Notizen", "supports": [support],
                             "text": f"Bei {slug} liegt eine Anfrage vor."})
    audit = case.audit()
    for key in ("D2", "D6"):
        audit["dimensions"][key]["anchor"] = anchor
    if veto:
        audit["vetoes"] = [{"id": veto, "evidence": ["E1"], "reason": "Begründung."}]
    case.write_case(folder, dossier, audit, case.redteam(), case.econ_params())
    assert score.main(["score", str(folder)]) == 0


def compare(base, slugs):
    folder = base / "vergleich-x"
    folder.mkdir(exist_ok=True)
    (folder / "compare.json").write_text(json.dumps({"concepts": slugs}), encoding="utf-8")
    return folder


@pytest.fixture
def three(tmp_path):
    make(tmp_path, "stark", anchor=100)
    make(tmp_path, "mittel", anchor=75)
    make(tmp_path, "veto", anchor=100, veto="G-KO-1")
    return compare(tmp_path, ["mittel", "veto", "stark"])


def run(folder, *args):
    return ranking.main([*args, str(folder)])


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def judge(folder, choose):
    """choose(karte_a, karte_b) -> "A", "B" oder "tie"; urteilt über jede offene Match-Datei."""
    for path in sorted(folder.glob("matches-*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out = [{"match": m["id"], "winner": choose(data["cards"][m["A"]], data["cards"][m["B"]]), "reason": "Grund."}
               for m in data["matches"]]
        target = folder / path.name.replace("matches-", "judgement-")
        target.write_text(json.dumps({"tournament": data["tournament"], "judgements": out}), encoding="utf-8")


def prefers(word):
    return lambda a, b: "A" if word in a["subject"] else "B" if word in b["subject"] else "tie"


@pytest.mark.parametrize("word", ["stark", "mittel"])
def test_judge_preference_survives_the_swap(three, word):
    """Richtungs-Test: Wer unabhängig von der Seite dasselbe Konzept wählt, setzt es auf Platz 1."""
    assert run(three, "schedule") == 0
    judge(three, prefers(word))
    assert run(three, "aggregate") == 0
    out = read(three, "ranking.json")
    assert [r["slug"] for r in out["ranking"]][0] == word
    assert any("gekippt: 0 von 1" in n for n in out["notes"])


def test_judge_who_always_picks_slot_a_produces_a_tie(three):
    run(three, "schedule")
    judge(three, lambda a, b: "A")
    assert run(three, "aggregate") == 0
    out = read(three, "ranking.json")
    assert [r["rank"] for r in out["ranking"]] == [1, 1]
    assert out["escalate"] and any("gekippt: 1 von 1" in n for n in out["notes"])


def test_vetoed_concept_is_excluded_and_cards_carry_no_verdict(three):
    assert run(three, "gate") == 0
    assert read(three, "gate.json")["survivors"] == ["stark", "mittel"]
    run(three, "schedule")
    first, second = sorted(three.glob("matches-*.json"))
    text = first.read_text(encoding="utf-8")
    assert "Vorhaben veto" not in text
    assert not any(word in json.dumps(json.loads(text)["cards"]) for word in ("verdict", "total", "slug", "Punkte"))
    a, b = (json.loads(p.read_text(encoding="utf-8"))["matches"][0] for p in (first, second))
    assert (a["A"], a["B"]) == (b["B"], b["A"])


def done(folder, word="stark"):
    assert run(folder, "schedule") == 0
    judge(folder, prefers(word))
    assert run(folder, "aggregate") == 0
    return [r["slug"] for r in read(folder, "ranking.json")["ranking"]]


def test_same_evidence_keeps_the_ranking(three, capsys):
    done(three)
    before = (three / "ranking.json").read_text(encoding="utf-8")
    capsys.readouterr()
    assert run(three, "schedule", "--rounds", "3") == 0
    assert "Rangfolge unverändert: keine neue Evidenz" in capsys.readouterr().out
    assert (three / "ranking.json").read_text(encoding="utf-8") == before


def test_new_folder_cannot_reroll_a_judged_pair(three, capsys):
    done(three)
    other = three.parent / "vergleich-neu"
    other.mkdir()
    (other / "compare.json").write_text(json.dumps({"concepts": ["stark", "mittel"]}), encoding="utf-8")
    capsys.readouterr()
    assert run(other, "schedule") == 0 and "Keine Richter nötig" in capsys.readouterr().out
    assert not list(other.glob("matches-*"))
    assert run(other, "aggregate") == 0
    out = read(other, "ranking.json")
    assert [r["slug"] for r in out["ranking"]] == ["stark", "mittel"] and out["left_out"][0]["slug"] == "veto"


def test_added_concept_only_judges_the_new_pairs(three):
    done(three)
    make(three.parent, "neu", anchor=75)
    compare(three.parent, ["stark", "mittel", "veto", "neu"])
    for path in three.glob("matches-*"):
        path.unlink()
    assert run(three, "schedule") == 0
    assert all(len(json.loads(p.read_text(encoding="utf-8"))["matches"]) == 2 for p in three.glob("matches-*"))


def test_new_claim_does_not_reopen_and_edited_facts_need_a_new_score(three):
    done(three)
    path = three.parent / "mittel/dossier.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["facts"].append({"id": "E9", "kind": "claim", "text": "Alle lieben es.", "question": "Wer zahlt?"})
    path.write_text(json.dumps(data), encoding="utf-8")
    assert run(three, "schedule") == 1
    assert score.main(["score", str(path.parent)]) == 0
    assert run(three, "schedule") == 0 and len(list(three.glob("matches-*"))) == 2


def fact(number, text, kind="observed"):
    return {"id": f"E{number}", "kind": kind, "text": text}


def test_repeated_evidence_does_not_count():
    old, again = fact(1, "Zwei zahlen."), fact(2, "Zwei zahlen. Stand bestätigt.")
    assert ranking._evidence([old, again]) == ranking._evidence([again, old]) == ["zwei zahlen"]
    assert ranking._evidence([old, fact(10, "Zwei zahlen. Seit Mai."), fact(9, "Drei fragen.")]) == [
        "drei fragen", "zwei zahlen"]


def test_better_verdict_ranks_first_without_a_duel(tmp_path):
    make(tmp_path, "gut", anchor=100, support="D1")
    make(tmp_path, "offen", anchor=75)
    assert json.loads((tmp_path / "gut/scores.json").read_text(encoding="utf-8"))["verdict"] == "GO"
    data = json.loads((tmp_path / "offen/review-redteam.json").read_text(encoding="utf-8"))
    data["ach"] = [{"evidence": "E2", "H1": "I", "H2": "C", "H3": "C"}]
    (tmp_path / "offen/review-redteam.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "offen/scores.json").unlink()
    assert score.main(["score", str(tmp_path / "offen")]) == 0
    folder = compare(tmp_path, ["offen", "gut"])
    assert run(folder, "schedule") == 0 and not list(folder.glob("matches-*"))
    assert run(folder, "aggregate") == 0
    out = read(folder, "ranking.json")
    assert [(r["rank"], r["slug"], r["verdict"]) for r in out["ranking"]] == [
        (1, "gut", "GO"), (2, "offen", "VALIDATE-FIRST")]
    assert not out["escalate"]


def test_intervals_need_three_rounds_that_differ(three):
    assert run(three, "schedule", "--rounds", "3") == 0
    judge(three, prefers("stark"))
    assert run(three, "aggregate") == 0
    assert read(three, "ranking.json")["ranking"][0]["interval"] is None
    assert "kein Intervall" in (three / "ranking.md").read_text(encoding="utf-8")
    assert ranking.intervals(2, {(0, 1): [1.0, 1.0, 0.0]}) is not None
    assert ranking.intervals(2, {(0, 1): [1.0, 0.0]}) is None


def test_changed_verdict_is_not_reported_as_unchanged(three, capsys):
    make(three.parent, "dritt", anchor=75)
    compare(three.parent, ["stark", "mittel", "dritt"])
    first = done(three)[0]
    folder = three.parent / first
    audit = json.loads((folder / "review-audit.json").read_text(encoding="utf-8"))
    audit["vetoes"] = [{"id": "G-KO-1", "evidence": ["E1"], "reason": "Begründung."}]
    (folder / "review-audit.json").write_text(json.dumps(audit), encoding="utf-8")
    assert score.main(["score", str(folder)]) == 0
    capsys.readouterr()
    assert run(three, "schedule") == 0
    out = capsys.readouterr().out
    assert "Keine Richter nötig" in out and "unverändert" not in out
    assert run(three, "aggregate") == 0
    assert first not in [r["slug"] for r in read(three, "ranking.json")["ranking"]]


def test_unaggregated_judgements_count_in_another_folder(three, capsys):
    run(three, "schedule")
    judge(three, prefers("mittel"))
    other = three.parent / "vergleich-neu"
    other.mkdir()
    (other / "compare.json").write_text(json.dumps({"concepts": ["stark", "mittel"]}), encoding="utf-8")
    assert run(other, "schedule") == 0 and not list(other.glob("matches-*"))
    assert run(other, "aggregate") == 0
    assert read(other, "ranking.json")["ranking"][0]["slug"] == "mittel"


def test_half_judged_pair_blocks_a_second_tournament(three, capsys):
    run(three, "schedule")
    judge(three, prefers("mittel"))
    sorted(three.glob("judgement-*"))[1].unlink()
    other = three.parent / "vergleich-neu"
    other.mkdir()
    (other / "compare.json").write_text(json.dumps({"concepts": ["stark", "mittel"]}), encoding="utf-8")
    capsys.readouterr()
    assert run(other, "schedule") == 1 and "vergleich-x/judgement-" in capsys.readouterr().out
    assert run(three, "schedule", "--rounds", "5") == 0 and read(three, "tournament.json")["rounds"] == 1


def test_shortened_fact_does_not_reopen_a_pair():
    old = fact(1, "Bei uns liegt eine Anfrage vor.")
    assert ranking._evidence([fact(2, "eine Anfrage vor."), old]) == ranking._evidence([old])


def test_winner_over_first_place_escalates():
    rows = [{"slug": s, "verdict": "GO", "rank": i, "interval": None} for i, s in ((1, "a"), (2, "b"))]
    assert ranking._escalation(rows, {("a", "b"): [0.0]}) and ranking._escalation(rows, {("b", "a"): [1.0]})
    assert not ranking._escalation(rows, {("a", "b"): [1.0]}) and not ranking._escalation(rows, {("b", "a"): [0.0]})


@pytest.mark.parametrize("content", ["kein JSON", '{"tournament": "x", "judgements": ["m1"]}',
                                     "[" * 100000], ids=["text", "kein-objekt", "tief"])
def test_unreadable_judgement_is_a_finding_not_a_crash(three, content):
    run(three, "schedule")
    judge(three, prefers("stark"))
    sorted(three.glob("judgement-*.json"))[0].write_text(content, encoding="utf-8")
    assert run(three, "aggregate") == 1 and not (three / "ranking.json").exists()


@pytest.mark.parametrize("damage", [
    lambda data: data.update(tournament="alt"),
    lambda data: data["judgements"].pop(),
    lambda data: data["judgements"][0].update(winner="K1"),
    lambda data: data["judgements"][0].update(reason=""),
    lambda data: data["judgements"][0].update(reason=None),
])
def test_broken_judgement_writes_nothing(three, damage):
    run(three, "schedule")
    judge(three, prefers("stark"))
    path = sorted(three.glob("judgement-*.json"))[0]
    data = json.loads(path.read_text(encoding="utf-8"))
    damage(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert run(three, "aggregate") == 1 and not (three / "ranking.json").exists()


def test_missing_judgement_writes_nothing(three):
    run(three, "schedule")
    assert run(three, "aggregate") == 1 and not (three / "ranking.json").exists()


def test_edited_scores_are_refused(three):
    path = three.parent / "mittel/scores.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["verdict"], data["total"] = "GO", 99
    path.write_text(json.dumps(data), encoding="utf-8")
    assert run(three, "gate") == 1


def test_unscored_concept_is_named(tmp_path, capsys):
    make(tmp_path, "stark")
    assert run(compare(tmp_path, ["stark", "neu"]), "gate") == 1
    assert "neu: keine scores.json" in capsys.readouterr().out


@pytest.mark.parametrize("slugs", [["a"], ["a", "a"], ["../a", "b"], ["a/b", "c"], "a"])
def test_bad_concept_list_is_unusable_input(tmp_path, slugs):
    assert run(compare(tmp_path, slugs), "gate") == 3


def test_one_survivor_needs_no_judges(tmp_path):
    make(tmp_path, "stark")
    make(tmp_path, "veto", veto="G-KO-1")
    folder = compare(tmp_path, ["stark", "veto"])
    assert run(folder, "schedule") == 0 and not list(folder.glob("matches-*"))
    assert run(folder, "aggregate") == 0
    out = read(folder, "ranking.json")
    assert [r["slug"] for r in out["ranking"]] == ["stark"] and out["excluded"][0]["slug"] == "veto"
    assert not (tmp_path / ranking.LEDGER).exists()


@pytest.mark.parametrize("n,count", [(2, 1), (6, 15), (7, 14), (12, 24)])
def test_pairing_sequence(n, count):
    out = ranking.ring(n)
    assert len(out) == len(set(out)) == count
    assert {i for pair in out for i in pair} == set(range(n))


def test_fit_orders_a_chain_and_stays_finite():
    outcomes = [(0, 1, 1.0), (1, 2, 1.0), (0, 2, 1.0)]
    theta, nu = ranking.fit(3, outcomes)
    assert theta[0] > theta[1] > theta[2] and all(abs(t) < 20 for t in theta) and nu < 1
    swapped, _ = ranking.fit(3, [(1, 0, 0.0), (2, 1, 0.0), (2, 0, 0.0)])
    assert theta == pytest.approx(swapped, abs=1e-4)


def test_contradiction_between_pointwise_and_pairwise_is_counted(three):
    run(three, "schedule")
    judge(three, prefers("mittel"))
    run(three, "aggregate")
    assert any("höherer Punktzahl: 1 von 1" in n for n in read(three, "ranking.json")["notes"])


def edit(folder, name, change):
    data = json.loads((folder / name).read_text(encoding="utf-8"))
    change(data)
    (folder / name).write_text(json.dumps(data), encoding="utf-8")


def rescore(folder):
    assert score.main(["score", str(folder)]) == 0


def test_half_judged_tournament_is_not_replaced_in_its_own_folder(three, capsys):
    compare(three.parent, ["stark", "mittel"])
    run(three, "schedule")
    judge(three, prefers("mittel"))
    sorted(three.glob("judgement-*"))[1].unlink()
    tid = read(three, "tournament.json")["tournament"]
    make(three.parent, "dritt", anchor=75)
    compare(three.parent, ["stark", "mittel", "dritt"])
    capsys.readouterr()
    assert run(three, "schedule") == 1
    assert f"judgement-{tid}-" in capsys.readouterr().out
    assert read(three, "tournament.json")["tournament"] == tid


def test_broken_judgement_is_named_by_schedule(three, capsys):
    run(three, "schedule")
    judge(three, prefers("stark"))
    broken = sorted(three.glob("judgement-*.json"))[0]
    broken.write_text("```json", encoding="utf-8")
    capsys.readouterr()
    assert run(three, "schedule") == 1 and broken.name in capsys.readouterr().out


@pytest.mark.parametrize("name,change", [
    ("review-audit.json", lambda d: d["dimensions"]["D6"].update(anchor=50)),
    ("dossier.json", lambda d: d["facts"].reverse()),
    ("dossier.json", lambda d: d["facts"][-1].update(supports=[])),
], ids=["anker", "reihenfolge", "supports"])
def test_judged_pair_stays_without_new_evidence(three, name, change):
    done(three)
    edit(three.parent / "mittel", name, change)
    rescore(three.parent / "mittel")
    for path in three.glob("matches-*"):
        path.unlink()
    assert run(three, "schedule") == 0 and not list(three.glob("matches-*"))


def test_new_adverse_evidence_reopens_the_pair(three, capsys):
    done(three)
    edit(three.parent / "mittel", "dossier.json", lambda d: d["facts"].append(
        {"id": "E9", "kind": "observed", "source": "Notizen", "text": "Zwei Werkstätten haben gekündigt."}))
    rescore(three.parent / "mittel")
    for path in three.glob("matches-*"):
        path.unlink()
    capsys.readouterr()
    assert run(three, "schedule") == 0 and "unverändert" not in capsys.readouterr().out
    assert len(list(three.glob("matches-*"))) == 2


def test_concept_scored_outside_the_list_is_not_reported_unchanged(three, capsys):
    done(three)
    make(three.parent, "spaeter", anchor=100)
    capsys.readouterr()
    assert run(three, "schedule") == 0
    out = capsys.readouterr().out
    assert "Keine Richter nötig" in out and "unverändert" not in out


def test_comparison_folder_must_be_named_vergleich(three):
    other = three.parent / "compare-ab"
    other.mkdir()
    (other / "compare.json").write_text(json.dumps({"concepts": ["stark", "mittel"]}), encoding="utf-8")
    assert run(other, "schedule") == 3 and not list(other.glob("matches-*"))
