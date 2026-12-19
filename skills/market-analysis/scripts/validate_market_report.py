"""Prüft Faktenakte und Bericht gegen die JSON-Dateien. Tier 1: nur Stdlib.

Aufruf: validate_market_report.py dossier <ordner> | report <ordner>
`report` schreibt validation.json. Exit 0 bestanden (Warnungen stehen in validation.json),
1 Befund, 3 Eingabe unbrauchbar. Exit 2 kommt absichtlich nicht vor: python3 endet so, wenn
es das Skript nicht findet. Geprüft werden Form und Rechnung, nicht die Wahrheit der Fakten.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import economics_model
import ma_common as common
import ma_dossier
import score_assessment as score
from ma_dossier import HYPE
from ma_figures import URL, _sections, _strings, backed_values, unbacked_figures
PRAISE_OPENING = re.compile(
    r"^\W*(tolle|super|spannende|großartige|starke|interessante|great|awesome|exciting)\b", re.IGNORECASE)
VERDICT_TOKEN = re.compile(r"(?<![\w-])(NO-GO|GO|RE-ARCHITECT|VALIDATE-FIRST)(?![\w-])")
SECTIONS = ("Stärkste Gegenargumente", "Strategie-Kern", "Pre-Mortem", "Was das Urteil ändern würde",
            "Datenlücken")
# Hier dürfen Zielwerte stehen, aber nur in Sätzen, die erkennbar eine Bedingung sind.
TARGET_SECTION = "Was das Urteil ändern würde"
CONDITIONAL = re.compile(r"\b(wenn|falls|sobald|erst|würden?|wäre[n]?|bräuchte[n]?|müsste[n]?|könnte[n]?)\b",
                         re.IGNORECASE)


def check_report(folder: Path) -> tuple[list[str], list[str]]:
    scores = common.load_json(folder / "scores.json")
    dossier = common.load_json(folder / "dossier.json")
    assessment = score.merge(common.load_json(folder / "review-audit.json"),
                             common.load_json(folder / "review-redteam.json"))
    params = common.load_json(folder / "params.json")
    result, economics, findings = score.recompute(folder, scores)
    stored = common.load_json(folder / "economics.json")
    if {k: value for k, value in stored.items() if k != "_meta"} != economics:
        findings.append("economics.json passt nicht zu params.json; erneut score_assessment.py score")
    report = common.read_text(folder / "report.md")

    for key in ("verdict", "total", "caps", "dimensions", "vetoes", "ach", "kill_criteria", "reference_class", "facts", "mode"):
        if scores.get(key) != result[key]:
            findings.append(f"scores.json passt nicht zu den Eingaben ({key}); score erneut laufen lassen")
            break
    first = next((line for line in report.splitlines() if line.strip()), "")
    if not first.startswith("<!-- skill: market-analysis |"):
        findings.append("report.md ohne Kopfzeile")
    before, found, after = score.split_report(report)
    if found != score.block(result, economics):
        findings.append("Zahlenblock fehlt oder weicht ab; render erneut laufen lassen")

    prose = re.sub(r"<!--.*?-->", "", before + "\n" + after, flags=re.DOTALL)
    sections = _sections(prose)
    findings += [f"Abschnitt „## {name}“ fehlt" for name in SECTIONS if name not in sections]
    targets = re.split(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*[-*])", sections.get(TARGET_SECTION, ""))
    stated = "\n".join([body for name, body in sections.items() if name != TARGET_SECTION]
                       + [s for s in targets if not CONDITIONAL.search(s)])
    # Begründungen stehen im Zahlenblock, stammen aber vom Modell und zählen wie Prosa.
    reasons = "\n".join(d["reason"] for d in result["dimensions"].values())
    reasons += "\n" + "\n".join(v["reason"] for v in result["vetoes"])
    text = f"{stated}\n{reasons}"

    for figure in unbacked_figures(URL.sub("", text), backed_values(dossier, params, economics)):
        findings.append(f"unbelegte Zahl „{figure}“: weder in Faktenakte noch Rechnung")
    for hit in sorted({m.group(0) for m in HYPE.finditer(ma_dossier.without_titles(dossier, prose + "\n" + reasons))}):
        findings.append(f"Werbewort „{hit}“")
    opening = next((line for line in prose.splitlines() if line.strip() and not line.startswith("#")), "")
    if PRAISE_OPENING.match(opening):
        findings.append("Bericht beginnt mit Lob")
    for token in sorted(set(VERDICT_TOKEN.findall(stated)) - {result["verdict"]}):
        findings.append(f"Prosa nennt {token}, gerechnet ist {result['verdict']}")

    known = set(URL.findall("\n".join(_strings(dossier))))
    if dossier.get("research") == "live":
        known |= {s.get("url") for s in assessment["sources"] if s.get("opened") is True and s.get("date")}
        if not any(s.get("stance") == "against" and s.get("opened") is True for s in assessment["sources"]):
            findings.append("Live-Recherche ohne geöffnete Gegenbeleg-Quelle (stance against)")
    for url in sorted({u.rstrip(".,;:") for u in URL.findall(report)} - {u.rstrip(".,;:") for u in known if u}):
        findings.append(f"URL ohne Beleg (nicht in der Faktenakte, nicht geöffnet und datiert): {url}")

    warnings = []
    if result["ach"]["diagnostic"] < 2:
        warnings.append("ACH mit weniger als zwei diagnostischen Belegen")
    if not any(f["kind"] == "observed" for f in dossier["facts"]):
        warnings.append("Faktenakte ohne beobachteten Fakt")
    return findings, warnings


def _main(argv=None) -> int:
    parser = common.Parser(prog="validate_market_report.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("dossier", "report"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if args.command == "dossier":
        findings, warnings = ma_dossier.check_dossier(common.load_json(args.folder / "dossier.json")), []
    else:
        # Ein altes „pass“ darf einen abgebrochenen Lauf nicht überleben.
        (args.folder / "validation.json").unlink(missing_ok=True)
        findings, warnings = check_report(args.folder)
    status = "fail" if findings else "warn" if warnings else "pass"
    if args.command == "report":
        common.write_json(args.folder / "validation.json",
                          {"status": status, "findings": findings, "warnings": warnings},
                          "python scripts/validate_market_report.py report")
    print(f"{args.command}: {status}", *findings, *warnings, sep="\n- ")
    return common.EXIT_FAIL if findings else common.EXIT_PASS


def main(argv=None) -> int:
    return common.run(_main, argv)


if __name__ == "__main__":
    sys.exit(main())
