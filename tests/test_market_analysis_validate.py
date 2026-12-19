import json
import sys

import json

import pytest

from conftest import REPO_ROOT, load_script
from market_analysis_case import audit, dossier, econ_params, redteam, write_case

SCRIPTS = "skills/market-analysis/scripts"
sys.path.insert(0, str(REPO_ROOT / SCRIPTS))
score = load_script(f"{SCRIPTS}/score_assessment.py")
check = load_script(f"{SCRIPTS}/validate_market_report.py")

PROSE = """# Terminwerkzeug

<!-- market-analysis:numbers -->

## Stärkste Gegenargumente

Werkstätten planen heute auf Papier und wechseln ungern.

## Strategie-Kern

Der Engpass ist die Terminannahme am Telefon.

## Pre-Mortem

Nach einem Jahr fehlen zahlende Kunden.

## Was das Urteil ändern würde

Ein GO bräuchte mehr zahlende Werkstätten, etwa 20.

## Datenlücken

Keine Messung zur Zahlungsbereitschaft über 100 EUR.
"""


def build(tmp_path, prose=PROSE, d=None, a=None, r=None, p=None):
    write_case(tmp_path, d=d, a=a, r=r, p=p)
    (tmp_path / "report.md").write_text(prose, encoding="utf-8")
    assert score.main(["score", str(tmp_path)]) == 0
    assert score.main(["render", str(tmp_path)]) == 0


def verdict_of(tmp_path):
    code = check.main(["report", str(tmp_path)])
    data = json.loads((tmp_path / "validation.json").read_text(encoding="utf-8"))
    return code, data


def test_clean_report_passes(tmp_path):
    build(tmp_path)
    code, data = verdict_of(tmp_path)
    assert (code, data["status"], data["findings"]) == (0, "pass", [])


@pytest.mark.parametrize("addition,needle", [
    ("Der Markt ist 5 Mio. EUR groß.", "5"),
    ("Die Marge liegt bei 80 %.", "80"),
    ("Umsatz: €12.500 im Jahr.", "12.500"),
    ("Eine revolutionäre Lösung.", "revolutionär"),
    ("Mehr unter https://beispiel.example/markt.", "URL"),
    ("Damit ist es ein NO-GO.", "NO-GO"),
])
def test_unbacked_statements_fail(tmp_path, addition, needle):
    build(tmp_path, prose=PROSE.replace("## Strategie-Kern", f"{addition}\n\n## Strategie-Kern"))
    code, data = verdict_of(tmp_path)
    assert code == 1
    assert any(needle in f for f in data["findings"])


@pytest.mark.parametrize("figure", ["1.000 EUR", "1000 EUR", "€1,000", "30 %", "100 Euro", "300 EUR", "10 %", "1 Tsd. EUR"])
def test_figures_from_dossier_or_computation_pass(tmp_path, figure):
    build(tmp_path, prose=PROSE.replace("## Strategie-Kern", f"Betrag {figure}.\n\n## Strategie-Kern"))
    assert verdict_of(tmp_path)[0] == 0, verdict_of(tmp_path)[1]


def test_praise_as_opening_fails(tmp_path):
    build(tmp_path, prose=PROSE.replace("# Terminwerkzeug\n", "# Terminwerkzeug\n\nSpannende Idee mit Potenzial.\n"))
    assert verdict_of(tmp_path)[0] == 1


@pytest.mark.parametrize("sentence", [
    "Schon jetzt ein klares NO-GO.",
    "Der Gewinn liegt bei 900000 EUR.",
])
def test_target_section_is_checked_for_unconditional_statements(tmp_path, sentence):
    build(tmp_path, prose=PROSE.replace("## Datenlücken", f"{sentence}\n\n## Datenlücken"))
    assert verdict_of(tmp_path)[0] == 1


def test_conditional_target_figure_passes(tmp_path):
    build(tmp_path, prose=PROSE.replace("## Datenlücken", "Das wäre ab 2000 EUR Umsatz der Fall.\n\n## Datenlücken"))
    assert verdict_of(tmp_path)[0] == 0, verdict_of(tmp_path)[1]


def test_params_changed_after_scoring_fail(tmp_path):
    build(tmp_path)
    params = json.loads((tmp_path / "params.json").read_text(encoding="utf-8"))
    params["hours_per_month"] = params.get("hours_per_month", 10) + 5
    (tmp_path / "params.json").write_text(json.dumps(params), encoding="utf-8")
    assert verdict_of(tmp_path)[0] == 1


def test_missing_section_fails(tmp_path):
    build(tmp_path, prose=PROSE.replace("## Pre-Mortem", "## Vorschau"))
    assert verdict_of(tmp_path)[0] == 1


def test_edited_number_block_fails(tmp_path):
    build(tmp_path)
    report = tmp_path / "report.md"
    report.write_text(report.read_text(encoding="utf-8").replace("75 von 100", "95 von 100"), encoding="utf-8")
    code, data = verdict_of(tmp_path)
    assert code == 1 and any("Zahlenblock" in f for f in data["findings"])


def test_inputs_changed_after_scoring_fail(tmp_path):
    build(tmp_path)
    a = audit()
    a["dimensions"]["D5"]["anchor"] = 100
    (tmp_path / "review-audit.json").write_text(json.dumps(a), encoding="utf-8")
    assert verdict_of(tmp_path)[0] == 1


def test_missing_header_fails(tmp_path):
    build(tmp_path)
    report = tmp_path / "report.md"
    report.write_text(report.read_text(encoding="utf-8").split("\n", 1)[1], encoding="utf-8")
    assert verdict_of(tmp_path)[0] == 1


def test_thin_evidence_passes_with_a_recorded_warning(tmp_path):
    r = redteam()
    r["ach"] = r["ach"][1:]
    build(tmp_path, r=r)
    code, data = verdict_of(tmp_path)
    assert (code, data["status"]) == (0, "warn")


def test_live_url_needs_an_opened_dated_source_and_a_counter_source(tmp_path):
    url = "https://beispiel.example/markt"
    prose = PROSE.replace("## Strategie-Kern", f"Siehe {url}.\n\n## Strategie-Kern")
    r = redteam()
    r["sources"] = [{"url": url, "opened": True, "date": "2026-01-10", "stance": "against"}]
    build(tmp_path, prose=prose, d=dossier(research="live"), r=r)
    assert verdict_of(tmp_path)[0] == 0, verdict_of(tmp_path)[1]
    for broken in ({"opened": False}, {"stance": "for"}, {"date": ""}):
        changed = redteam()
        changed["sources"] = [{**r["sources"][0], **broken}]
        (tmp_path / "review-redteam.json").write_text(json.dumps(changed), encoding="utf-8")
        assert verdict_of(tmp_path)[0] == 1, broken


def test_figure_from_an_unbacked_parameter_fails(tmp_path):
    build(tmp_path, prose=PROSE.replace("## Strategie-Kern", "Nutzen 777 EUR.\n\n## Strategie-Kern"),
          p=econ_params(expected_value_m=777, evidence={"upfront_cost": "E1", "recurring_cost_m": "E1"}))
    assert verdict_of(tmp_path)[0] == 1


def test_aborted_check_leaves_no_old_pass(tmp_path):
    build(tmp_path)
    assert verdict_of(tmp_path)[0] == 0
    (tmp_path / "report.md").write_text("ohne Marke", encoding="utf-8")
    assert check.main(["report", str(tmp_path)]) == 3
    assert not (tmp_path / "validation.json").exists()


def test_missing_scores_is_an_input_error(tmp_path):
    write_case(tmp_path)
    (tmp_path / "report.md").write_text(PROSE, encoding="utf-8")
    assert check.main(["report", str(tmp_path)]) == 3


def dossier_check(tmp_path, d):
    write_case(tmp_path, d=d, p=econ_params())
    return check.main(["dossier", str(tmp_path)])


def test_neutral_dossier_passes(tmp_path):
    assert dossier_check(tmp_path, dossier()) == 0


def test_meinung_is_not_first_person(tmp_path):
    d = dossier()
    d["facts"][0]["text"] = "Die Meinung der US-Kunden ist offen."
    assert dossier_check(tmp_path, d) == 0


@pytest.mark.parametrize("change", [
    lambda d: d["facts"][0].update(text="Wir haben 4 Kunden."),
    lambda d: d["facts"][0].update(text="Unser Markt wächst."),
    lambda d: d["facts"][0].update(text="We have four customers."),
    lambda d: d.update(subject="Eine bahnbrechende Plattform."),
    lambda d: d["facts"][2].update(question=""),
    lambda d: d["facts"][2].update(question="Das wird wachsen."),
    lambda d: d["facts"][0].pop("source"),
    lambda d: d.update(research="egal"),
])
def test_coloured_dossier_is_reported(tmp_path, change):
    d = dossier()
    change(d)
    assert dossier_check(tmp_path, d) == 1


TITLE = "No, I'm not a Huge Human"


def quoted_title(tmp_path, text, titles, subject=None):
    d = dossier()
    d["titles"] = titles
    d["facts"][3]["text"] = text
    if subject:
        d["subject"] = subject
    write_case(tmp_path, d=d)
    return check.main(["dossier", str(tmp_path)])


@pytest.mark.parametrize("quoted", [f"„{TITLE}“", f"“{TITLE}”", f'"{TITLE}"', f"»{TITLE}«"])
def test_listed_title_in_quotes_is_not_first_person_or_hype(tmp_path, quoted):
    assert quoted_title(tmp_path, f"Ein Vergleichstitel ist {quoted}.", [TITLE]) == 0


@pytest.mark.parametrize("text,titles", [
    (f"Ein Vergleichstitel ist „{TITLE}“.", []),
    (f"Ein Vergleichstitel ist {TITLE}.", [TITLE]),
    (f"Neben „{TITLE}“ sehen wir keinen.", [TITLE]),
])
def test_title_exemption_needs_list_and_quotes_and_covers_only_the_title(tmp_path, text, titles):
    assert quoted_title(tmp_path, text, titles) == 1


@pytest.mark.parametrize("titles", ["wir", [""], [1]])
def test_broken_title_list_is_unusable_input(tmp_path, titles):
    assert quoted_title(tmp_path, "Ein Satz.", titles) == 3


def test_listed_title_does_not_count_as_hype_in_report(tmp_path):
    d = dossier()
    d["titles"] = [TITLE]
    build(tmp_path, prose=PROSE.replace("## Strategie-Kern", f"Nah liegt „{TITLE}“.\n\n## Strategie-Kern"), d=d)
    assert verdict_of(tmp_path)[0] == 0, verdict_of(tmp_path)[1]
