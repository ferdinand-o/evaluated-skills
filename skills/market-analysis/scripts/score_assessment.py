"""Punktzahl, ACH, Verdikt und Zahlenblock aus den Einstufungen. Tier 1: nur Stdlib.

Aufruf: score_assessment.py score <ordner>   dossier.json, review-audit.json, review-redteam.json,
                                             params.json → scores.json
        score_assessment.py render <ordner>  füllt den Zahlenblock in report.md
Liegt schon eine scores.json im Ordner, gilt sie als früherer Stand: Was sich ohne passenden
neuen Beleg verbessert hätte, bleibt beim alten Stand und wird vermerkt. Alte Fakten sind je ID
unveränderlich.
Exit 0 gerechnet, 1 Befund (nichts geschrieben), 3 Eingabe unbrauchbar.
"""
from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path

import economics_model
import ma_common as common
import ma_dossier

WEIGHTS = {"D1": 20, "D2": 20, "D3": 15, "D4": 20, "D5": 15, "D6": 10}
LABELS = {"D1": "Problem und Nachfrage", "D2": "Strategie und Differenzierung", "D3": "Distribution",
          "D4": "Tragfähigkeit", "D5": "Ausführungsrisiko", "D6": "Falsifizierbarkeit und Timing"}
ANCHORS = (0, 25, 50, 75, 100)
VETOES = {"G-KO-1": "Engpass unbelegt oder fiktiv", "G-KO-2": "Strategisch inkohärent",
          "G-KO-3": "Kein Distributionsweg", "G-KO-4": "Bear-Case nicht tragfähig",
          "G-KO-5": "Irreversibler Rechts-, Compliance- oder Reputationsschaden"}
HARD_VETOES = {"G-KO-1", "G-KO-5"}
RANK = {"NO-GO": 0, "RE-ARCHITECT": 1, "VALIDATE-FIRST": 2, "GO": 3}
HYPOTHESES = {"H1": "Tragfähiger Fall", "H2": "Nischen- oder Hobby-Plateau", "H3": "Strukturelles Scheitern"}
GO_FROM, VALIDATE_FROM = 70, 50
SCHEMA = 1
BEGIN, END = "<!-- market-analysis:numbers -->", "<!-- /market-analysis:numbers -->"
HEADER = "<!-- skill: market-analysis | schema: 1 | generated: python scripts/score_assessment.py render -->"
UNVERIFIED = "[UNVERIFIED_ASSUMPTION]"


def _ids(value, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise common.InputError(f"assessment.json: {where} muss eine Liste von Fakt-IDs sein")
    return value


def _objects(value, where: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise common.InputError(f"assessment.json: {where} muss eine Liste von Objekten sein")
    return value


def merge(audit: dict, redteam: dict) -> dict:
    """Die zwei Prüferdateien zu einer Einstufung; jedes Feld hat genau eine Quelle."""
    vetoes = {}
    for veto in _objects(audit.get("vetoes", []), "vetoes") + _objects(redteam.get("vetoes", []), "vetoes"):
        known = vetoes.get(str(veto.get("id")))
        if known is None:
            vetoes[str(veto.get("id"))] = dict(veto)
        else:
            known["evidence"] = sorted(set(_ids(known.get("evidence", []), "vetoes.evidence"))
                                       | set(_ids(veto.get("evidence", []), "vetoes.evidence")))
    return {"dimensions": audit.get("dimensions"), "resolved": audit.get("resolved", []),
            "reference_class": audit.get("reference_class"), "vetoes": list(vetoes.values()),
            "ach": redteam.get("ach", []), "premortem": redteam.get("premortem", []),
            "kill_criteria": redteam.get("kill_criteria", []),
            "sources": _objects(audit.get("sources", []), "sources") + _objects(redteam.get("sources", []), "sources")}


def _dimensions(assessment: dict, facts: dict, findings: list) -> dict:
    given = assessment.get("dimensions")
    if not isinstance(given, dict) or set(given) != set(WEIGHTS):
        raise common.InputError("assessment.json: dimensions braucht genau D1 bis D6")
    out = {}
    for key, weight in WEIGHTS.items():
        entry = given[key]
        if not isinstance(entry, dict) or type(entry.get("anchor")) is not int or entry["anchor"] not in ANCHORS:
            raise common.InputError(f"assessment.json: {key}.anchor muss 0, 25, 50, 75 oder 100 sein")
        evidence = _ids(entry.get("evidence", []), f"{key}.evidence")
        unknown = [e for e in evidence if e not in facts]
        if unknown:
            findings.append(f"{key}: unbekannte Fakt-ID {', '.join(unknown)}")
        stated = anchor = entry["anchor"]
        if stated >= 50 and not evidence:
            findings.append(f"{key}: Anker {stated} ohne Fakt-ID")
        if stated >= 75 and not ma_dossier.supports(facts, evidence, key):
            anchor = 50
        out[key] = {"anchor": anchor, "stated": stated, "weight": weight, "points": weight * anchor / 100,
                    "evidence": evidence, "reason": str(entry.get("reason", ""))}
    return out


def _vetoes(assessment: dict, facts: dict, economics: dict, findings: list) -> list[dict]:
    out = {}
    for veto in _objects(assessment.get("vetoes", []), "vetoes"):
        if veto.get("id") not in VETOES:
            raise common.InputError(f"assessment.json: unbekanntes Veto {veto.get('id')!r}")
        evidence = _ids(veto.get("evidence", []), "vetoes.evidence")
        if any(e not in facts for e in evidence):
            findings.append(f"{veto['id']}: unbekannte Fakt-ID")
        if not str(veto.get("reason", "")).strip():
            findings.append(f"{veto['id']}: ohne Begründung")
        out[veto["id"]] = {"id": veto["id"], "evidence": evidence, "reason": str(veto.get("reason", "")),
                           "source": "review"}
    if "negative_bear_contribution" in economics["flags"]:
        out["G-KO-4"] = {"id": "G-KO-4", "evidence": [], "source": "economics",
                         "reason": "Monatsbeitrag im Bear-Case ist nicht positiv."}
    return [out[k] for k in sorted(out)]


def _ach(assessment: dict, facts: dict, findings: list) -> dict:
    dropped, groups = [], {}
    for row in _objects(assessment.get("ach", []), "ach"):
        marks = [row.get(h) for h in HYPOTHESES]
        if not isinstance(row.get("evidence"), str) or any(m not in ("C", "I", "N") for m in marks):
            raise common.InputError("assessment.json: jede ach-Zeile braucht evidence und C, I oder N je Hypothese")
        if row["evidence"] not in facts:
            findings.append(f"ACH: unbekannte Fakt-ID {row['evidence']}")
        if len(set(marks)) == 1:
            dropped.append(row["evidence"])
            continue
        against = groups.setdefault(str(row.get("group") or row["evidence"]), set())
        against.update(h for h, mark in zip(HYPOTHESES, marks) if mark == "I")
    inconsistent = {h: sum(h in against for against in groups.values()) for h in HYPOTHESES}
    leader = None
    if groups:
        # Bei Gleichstand gewinnt die pessimistischere Hypothese.
        leader = min(sorted(HYPOTHESES, reverse=True), key=inconsistent.get)
    return {"inconsistent": inconsistent, "leader": leader, "dropped": dropped, "diagnostic": len(groups)}


def _kill_criteria(assessment: dict, today: datetime.date, findings: list) -> list[dict]:
    causes = _objects(assessment.get("premortem", []), "premortem")
    if len(causes) < 3 or not all(str(c.get("cause", "")).strip() for c in causes):
        findings.append("Pre-Mortem: verlangt sind mindestens 3 Ursachen mit Text")
    criteria = _objects(assessment.get("kill_criteria", []), "kill_criteria")
    if len(criteria) < 3:
        findings.append(f"Abbruchkriterien: {len(criteria)}, verlangt sind mindestens 3")
    out = []
    for number, item in enumerate(criteria, 1):
        entry = {k: str(item.get(k, "")).strip() for k in ("metric", "threshold", "by", "action")}
        if not entry["metric"] or not entry["action"]:
            findings.append(f"Abbruchkriterium {number}: Messgröße oder Folge fehlt")
        if not re.search(r"\d", entry["threshold"]):
            findings.append(f"Abbruchkriterium {number}: Schwelle ohne Zahl")
        try:
            if datetime.date.fromisoformat(entry["by"]) <= today:
                findings.append(f"Abbruchkriterium {number}: Datum {entry['by']} liegt nicht in der Zukunft")
        except ValueError:
            findings.append(f"Abbruchkriterium {number}: Datum muss JJJJ-MM-TT sein")
        entry["cause"] = item.get("cause")
        out.append(entry)
    for number in (1, 2, 3):
        if number not in [k["cause"] for k in out]:
            findings.append(f"Pre-Mortem-Ursache {number} hat kein Abbruchkriterium")
    return out


def _reference_class(assessment: dict, findings: list) -> dict:
    given = assessment.get("reference_class")
    if not isinstance(given, dict) or not str(given.get("name") or "").strip():
        findings.append("Referenzklasse fehlt")
        given = {}
    return {k: str(given.get(k) or "").strip() for k in ("name", "base_rate", "source")}


def _previous_state(previous: dict) -> dict:
    try:
        if previous["_meta"]["schema"] != SCHEMA:
            raise common.InputError(f"scores.json: schema {SCHEMA} erwartet, {previous['_meta']['schema']} gefunden")
        return {"anchors": {k: previous["dimensions"][k]["anchor"] for k in WEIGHTS},
                "vetoes": {v["id"]: v for v in previous["vetoes"]},
                "rank": RANK[previous["verdict"]], "verdict": previous["verdict"],
                "kill_criteria": previous["kill_criteria"],
                "facts": {i: (f["kind"], f["text"]) for i, f in previous["facts"].items()},
                "open": set(previous["open_facts"]), "inputs": dict(previous["inputs"])}
    except (KeyError, TypeError, AttributeError) as exc:
        raise common.InputError(f"scores.json: früherer Stand unvollständig ({exc})") from exc


def _new_facts(facts: dict, old: dict, unused: set, findings: list) -> set[str]:
    """Alte Fakten sind je ID unveränderlich. Neu ist ein anders lautender Beleg, der noch keine
    Änderung getragen hat: Wer ihn beim ersten Lauf zu zitieren vergisst, verliert ihn nicht."""
    for fact_id, (kind, text) in old.items():
        fact = facts.get(fact_id)
        if fact is None or (fact["kind"], ma_dossier.normalized(fact["text"])) != (kind, text):
            findings.append(f"Fakt {fact_id} wurde geändert oder entfernt; Neues bekommt eine neue ID")
    spent = {i: f for i, f in old.items() if i not in unused}
    new = set()
    for fact_id, fact in facts.items():
        text = f" {ma_dossier.normalized(fact['text'])} "
        repeats = any(f" {t} " in text or text in f" {t} " for _, t in spent.values())
        if fact_id not in spent and not repeats and fact["kind"] == "observed" and fact.get("supports"):
            new.add(fact_id)
    return new


def _same_criteria(old: list, new: list) -> bool:
    key = lambda k: (ma_dossier.normalized(k["metric"]), ma_dossier.normalized(k["threshold"]), k["by"])
    return sorted(map(key, old)) == sorted(map(key, new))


# Richtung, in der eine Änderung das Ergebnis verbessert.
FAVOURABLE = {"upfront_cost": -1, "recurring_cost_m": -1, "expected_value_m": 1, "horizon_months": 1}


def _inputs(params: dict) -> dict:
    backing = params.get("evidence") or {}
    return {k: [params.get(k), backing.get(k)] for k in FAVOURABLE}


def _better(field: str, value, old) -> bool:
    """Ein weggelassener Wert zählt mit: Er nimmt dem Ergebnis, was gegen das Vorhaben sprach."""
    if old is None or value == old:
        return False
    return value is None or (value - old) * FAVOURABLE[field] > 0


def _unbacked_amounts(old: dict, params: dict, new: set) -> dict:
    return {field: old[field] for field, (value, fact_id) in _inputs(params).items()
            if field in old and _better(field, value, old[field][0]) and fact_id not in new}


def effective_params(params: dict, held: dict) -> dict:
    """params.json mit den festgehaltenen Werten; ein festgehaltener Wert verbessert nie."""
    out = {**params, "evidence": dict(params.get("evidence") or {})}
    for field, (value, fact_id) in (held.get("amounts") or {}).items():
        if field in FAVOURABLE and _better(field, out.get(field), value):
            out[field] = value
            out["evidence"].pop(field, None)
            if fact_id:
                out["evidence"][field] = fact_id
    return out


def _hold_anchors(dimensions: dict, held: dict) -> None:
    for key, old in held.get("anchors", {}).items():
        entry = dimensions[key]
        entry["anchor"] = min(entry["anchor"], old)
        entry["points"] = entry["weight"] * entry["anchor"] / 100


def _against_previous(state: dict, assessment: dict, new: set, facts: dict, dimensions: dict,
                      vetoes: list, params: dict) -> tuple[dict, set[str]]:
    """Was ohne passenden neuen Beleg beim alten Stand bleibt."""
    held = {"anchors": {}, "vetoes": [], "notes": []}
    cited = set()
    for key, entry in dimensions.items():
        old = state["anchors"][key]
        if entry["anchor"] <= old:
            continue
        if ma_dossier.supports(facts, new & set(entry["evidence"]), key):
            cited |= new & set(entry["evidence"])
        else:
            held["anchors"][key] = old
            held["notes"].append(f"{key} bleibt {old}: kein neuer beobachteter Fakt für {key}")
    resolved = {r.get("id"): _ids(r.get("evidence", []), "resolved.evidence")
                for r in _objects(assessment.get("resolved", []), "resolved")}
    # Nur ein geänderter Betrag mit neuem Beleg trägt etwas; ein Verweis allein nicht.
    changed = {field: fact_id for field, (value, fact_id) in _inputs(params).items()
               if [value, fact_id] != state["inputs"].get(field) and fact_id in new}
    cited |= set(changed.values())
    contribution = {"recurring_cost_m", "expected_value_m"} & set(changed)
    for gone in sorted(set(state["vetoes"]) - {v["id"] for v in vetoes}):
        backing = new & set(resolved.get(gone, []))
        # G-KO-4 kommt aus der Rechnung: Ein neu belegter Betrag löst es ebenso.
        if ma_dossier.supports(facts, backing, "D" + gone[-1]) or (gone == "G-KO-4" and contribution):
            cited |= backing
        else:
            held["vetoes"].append({**state["vetoes"][gone], "source": "previous"})
            held["notes"].append(f"{gone} bleibt: kein neuer beobachteter Fakt, der es auflöst")
    return held, cited


def evaluate(dossier: dict, audit: dict, redteam: dict, params: dict, previous: dict | None,
             today: datetime.date, held: dict | None = None) -> tuple[dict, list[str]]:
    """`held` wiederholt beim Nachrechnen die Kappungen der abgelegten Wertung; sie senken nur."""
    findings = [f"Faktenakte: {f}" for f in ma_dossier.check_dossier(dossier)]
    facts = ma_dossier.facts_by_id(dossier)
    assessment = merge(audit, redteam)
    for field, fact_id in (params.get("evidence") or {}).items():
        if fact_id not in facts:
            findings.append(f"params.json: {field} verweist auf unbekannte Fakt-ID {fact_id}")
        elif field in economics_model.AMOUNTS and params.get(field) is not None:
            if params[field] not in ma_dossier.numbers_in(facts[fact_id]["text"]):
                findings.append(f"params.json: {field} {params[field]} steht nicht im zitierten Fakt {fact_id}")
    state = _previous_state(previous) if previous else None
    new: set[str] = set()
    amounts: dict = {}
    if state:
        new = _new_facts(facts, state["facts"], state["open"], findings)
        amounts = _unbacked_amounts(state["inputs"], params, new)
        held = {"amounts": amounts}
    held = held or {}
    params = effective_params(params, held)
    economics = economics_model.compute(params)
    backing = params["evidence"]
    dimensions = _dimensions(assessment, facts, findings)
    vetoes = _vetoes(assessment, facts, economics, findings)
    ach = _ach(assessment, facts, findings)
    criteria = _kill_criteria(assessment, today, findings)
    reference = _reference_class(assessment, findings)

    cited: set[str] = set()
    if state:
        held, cited = _against_previous(state, assessment, new, facts, dimensions, vetoes, params)
        held["amounts"] = amounts
        held["notes"] += [f"{field} bleibt {value}: kein neuer beobachteter Fakt, der den besseren Wert trägt"
                          for field, (value, _) in amounts.items()]
    _hold_anchors(dimensions, held)
    present = {v["id"] for v in vetoes}
    vetoes = sorted(vetoes + [v for v in held.get("vetoes", []) if v["id"] not in present], key=lambda v: v["id"])
    total = sum(d["points"] for d in dimensions.values())
    total = int(total) if total == int(total) else round(total, 2)

    uncapped = "GO" if total >= GO_FROM else "VALIDATE-FIRST" if total >= VALIDATE_FROM else "NO-GO"
    if vetoes:
        # Ein Veto deckelt nur: Es darf ein schwaches Konzept nie besser stellen.
        ceiling = "NO-GO" if HARD_VETOES & {v["id"] for v in vetoes} else "RE-ARCHITECT"
        uncapped = min(uncapped, ceiling, key=RANK.get)
    caps = []
    if uncapped == "GO":
        if not ma_dossier.supports(facts, dimensions["D1"]["evidence"], "D1"):
            caps.append("D1 ohne beobachteten Fakt")
        weak = [k for k, d in dimensions.items() if d["anchor"] < 50]
        if weak:
            caps.append(f"Dimension unter 50: {', '.join(weak)}")
        if ach["leader"] != "H1":
            caps.append("ACH führt nicht H1")
        if economics["status"] != "ok":
            caps.append("Ökonomie mit Datenlücke")
        else:
            base = economics["scenarios"]["base"]
            unbacked = [k for k in economics_model.AMOUNTS
                        if facts.get(backing.get(k), {}).get("kind") != "observed"]
            if unbacked:
                caps.append(f"Nicht als beobachtet belegt: {', '.join(unbacked)}")
            if base["breakeven_month"] is None:
                caps.append("Base-Case zahlt sich im Zeitraum nicht zurück")
            elif base["npv"] <= 0:
                caps.append("Barwert im Base-Case nicht positiv")
    verdict = "VALIDATE-FIRST" if caps else uncapped

    if state:
        diagnostic = {r["evidence"] for r in assessment["ach"] if len({r.get(h) for h in HYPOTHESES}) > 1}
        if RANK[verdict] > state["rank"] and not (cited | (new & diagnostic)):
            held["verdict"] = state["verdict"]
            held["notes"].append("Verdikt bleibt: kein neuer Beleg trägt die Änderung")
        if not new and not _same_criteria(state["kill_criteria"], criteria):
            held["kill_criteria"] = state["kill_criteria"]
            held["notes"].append("Abbruchkriterien bleiben: ohne neuen Beleg wird nichts verschoben")
    if held.get("verdict") and RANK[held["verdict"]] < RANK[verdict]:
        verdict = held["verdict"]
    criteria = held.get("kill_criteria") or criteria

    unused: set[str] = set()
    if state:
        used = set(cited)
        for key, d in dimensions.items():
            if d["anchor"] < state["anchors"][key]:
                used |= set(d["evidence"])
        if RANK[verdict] > state["rank"]:
            used |= {r["evidence"] for r in assessment["ach"]}
        if not _same_criteria(state["kill_criteria"], criteria):
            used |= new
        unused = new - used

    result = {
        "scored_on": today.isoformat(), "total": total,
        "verdict": verdict, "verdict_uncapped": uncapped, "caps": caps,
        "dimensions": dimensions, "vetoes": vetoes, "ach": ach, "kill_criteria": criteria,
        "reference_class": reference, "held": held,
        "facts": {i: {"kind": f["kind"], "text": ma_dossier.normalized(f["text"])} for i, f in facts.items()},
        "open_facts": sorted(unused), "inputs": _inputs(params),
    }
    return result, findings


def _cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "/")


def block(result: dict, economics: dict) -> str:
    """Der Zahlenblock, zeichengleich aus scores.json und dem Rechenergebnis."""
    lines = [BEGIN, "## Urteil", "",
             f"**{result['verdict']}** · {result['total']} von 100 Punkten"]
    if result["caps"]:
        lines.append(f"Gedeckelt von {result['verdict_uncapped']}: {'; '.join(result['caps'])}.")
    lines += [f"Gegenüber dem früheren Stand: {note}." for note in result["held"].get("notes", [])]
    ref = result["reference_class"]
    rate = (f"{_cell(ref['base_rate'])} (Quelle: {_cell(ref['source'])})" if ref["base_rate"] and ref["source"]
            else f"{_cell(ref['base_rate']) or 'keine Basisrate'} [UNVERIFIED_BASE_RATE]")
    lines += ["", "## Referenzklasse", "", f"{_cell(ref['name'])}: {rate}"]
    lines += ["", "## Dimensionen", "", "| Dimension | Anker | Punkte | Belege | Begründung |",
              "| --- | --- | --- | --- | --- |"]
    for key, d in result["dimensions"].items():
        cut = f" (angegeben {d['stated']})" if d["stated"] != d["anchor"] else ""
        lines.append(f"| {key} {LABELS[key]} | {d['anchor']}{cut} | {d['points']:g}/{d['weight']} | "
                     f"{', '.join(d['evidence']) or '–'} | {_cell(d['reason'])} |")
    lines += ["", "## K.-o.-Kriterien", ""]
    lines += [f"- **{v['id']}** {VETOES[v['id']]}: {_cell(v['reason'])}" for v in result["vetoes"]] or ["- keines ausgelöst"]
    lines += ["", "## Ökonomie", ""]
    if economics["status"] == "ok":
        currency = economics["currency"]
        lines += [f"| Szenario | Beitrag je Monat ({currency}) | Netto gesamt | Barwert | Break-even-Monat | Je Stunde |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for name in ("bear", "base", "bull"):
            s = economics["scenarios"][name]
            lines.append(f"| {name} | {s['contribution_m']:g} | {s['net_total']:g} | {s['npv']:g} | "
                         f"{s['breakeven_month'] or 'keiner'} | "
                         f"{'–' if s['return_per_hour'] is None else format(s['return_per_hour'], 'g')} |")
    else:
        lines.append(f"Nicht gerechnet, es fehlt: {', '.join(economics['missing'])}.")
    a = economics["assumptions"]
    lines += ["", "Faktoren Nutzen/Kosten: " + ", ".join(
        f"{n} {a[n]['value']:g}/{a[n]['cost']:g}" for n in ("bear", "base", "bull"))
        + f"; Zins {a['discount_rate_y'] * 100:g} % je Jahr."]
    if economics["assumed"]:
        lines.append(f"{UNVERIFIED} ohne Beleg: {', '.join(economics['assumed'])}.")
    ach = result["ach"]
    lines += ["", "## Konkurrierende Hypothesen", ""]
    lines += [f"- {h} {name}: {ach['inconsistent'][h]} Gegenbelege" for h, name in HYPOTHESES.items()]
    lines.append(f"Es führt: {ach['leader'] or 'unentschieden'}. Nicht diagnostisch und gestrichen: "
                 f"{', '.join(ach['dropped']) or 'keine'}.")
    lines += ["", "## Abbruchkriterien", ""]
    lines += [f"- {_cell(k['metric'])}: {_cell(k['threshold'])} bis {k['by']} → {_cell(k['action'])}"
              + (f" (Pre-Mortem {k['cause']})" if k["cause"] else "")
              for k in result["kill_criteria"]]
    return "\n".join(lines + [END])


def split_report(text: str) -> tuple[str, str | None, str]:
    """(davor, Block mit Marken, danach); ohne Endmarke ist der Block nur die Anfangsmarke."""
    if text.count(BEGIN) != 1 or text.count(END) > 1:
        raise common.InputError(f"report.md braucht genau eine Marke {BEGIN}")
    start = text.index(BEGIN)
    if END not in text:
        return text[:start], None, text[start + len(BEGIN):]
    stop = text.index(END) + len(END)
    if stop < start:
        raise common.InputError("report.md: Endmarke steht vor der Anfangsmarke")
    return text[:start], text[start:stop], text[stop:]


def stored_date(scores: dict) -> datetime.date:
    try:
        return datetime.date.fromisoformat(scores["scored_on"])
    except (KeyError, TypeError, ValueError) as exc:
        raise common.InputError("scores.json: scored_on fehlt oder ist kein Datum") from exc


def inputs(folder: Path) -> tuple[dict, dict, dict]:
    return tuple(common.load_json(folder / name)
                 for name in ("dossier.json", "review-audit.json", "review-redteam.json"))


def recompute(folder: Path, scores: dict) -> tuple[dict, dict, list[str]]:
    """Ergebnis und Ökonomie neu aus den Eingaben, zum Datum der abgelegten Wertung."""
    params = common.load_json(folder / "params.json")
    held = scores.get("held")
    result, findings = evaluate(*inputs(folder), params, None, stored_date(scores),
                                held if isinstance(held, dict) else None)
    return result, economics_model.compute(effective_params(params, result["held"])), findings


def score_folder(folder: Path) -> int:
    target = folder / "scores.json"
    previous = common.load_json(target) if target.exists() else None
    params = common.load_json(folder / "params.json")
    result, findings = evaluate(*inputs(folder), params, previous, datetime.date.today())
    if findings:
        print("Nicht gewertet, scores.json bleibt unverändert:", *findings, sep="\n- ")
        return common.EXIT_FAIL
    common.write_json(folder / "economics.json",
                      economics_model.compute(effective_params(params, result["held"])),
                      "python scripts/score_assessment.py score")
    common.write_json(target, result, "python scripts/score_assessment.py score")
    print(f"scores.json: {result['verdict']}, {result['total']} Punkte")
    return common.EXIT_PASS


def render_folder(folder: Path) -> int:
    scores = common.load_json(folder / "scores.json")
    result, economics, findings = recompute(folder, scores)
    if findings or result["verdict"] != scores.get("verdict") or result["total"] != scores.get("total"):
        print("scores.json passt nicht zu den Eingaben; erst score laufen lassen.", *findings, sep="\n- ")
        return common.EXIT_FAIL
    report = folder / "report.md"
    before, _, after = split_report(common.read_text(report))
    if not before.lstrip().startswith("<!-- skill: market-analysis"):
        before = f"{HEADER}\n{before}"
    report.write_text(before + block(result, economics) + after, encoding="utf-8")
    print("report.md: Zahlenblock geschrieben")
    return common.EXIT_PASS


def _main(argv=None) -> int:
    parser = common.Parser(prog="score_assessment.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("score", "render"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    return (score_folder if args.command == "score" else render_folder)(args.folder)


def main(argv=None) -> int:
    return common.run(_main, argv)


if __name__ == "__main__":
    sys.exit(main())
