#!/usr/bin/env python3
"""triage.py — ordnet jeden Fund eines Prüfpunkts in eine Klasse ein (Spec 30, Teil D).

Tier 1: nur Stdlib. `plan_to_tasks.py fix-task` lädt dieses Modul als Geschwister; es
importiert selbst nichts aus der Skill.

Die erste zutreffende Regel gilt. In die Fix-Task gehen nur „jetzt beheben" und
„Beleg zuerst"; alles andere nennt die Übergabe mit seiner Klasse. Die Befundliste
`.skills/subagent-dev/findings.jsonl` hält je Aufruf und Fund eine Zeile; je `id` gilt
die letzte.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

LEDGER_PATH = Path(".skills") / "subagent-dev" / "findings.jsonl"
LEDGER_META = {"skill": "subagent-dev", "schema": 1,
               "generated": "python skills/subagent-dev/scripts/plan_to_tasks.py fix-task"}

REJECTED = "abgelehnt"
FIX_NOW = "jetzt beheben"
PRESENT = "vorlegen"
LATER = "später"
DECIDE = "entscheiden"
NOTE_ONLY = "nur Hinweis"
REBUILD = "umbauen"
PROOF_FIRST = "Beleg zuerst"
CLASSES = (FIX_NOW, PROOF_FIRST, PRESENT, DECIDE, REBUILD, LATER, NOTE_ONLY, REJECTED)
FIX_CLASSES = (FIX_NOW, PROOF_FIRST)

KINDS = ("fehler", "regelverstoss", "risiko", "stil", "struktur")
REFUTED = "widerlegt"
ACCEPT, DECLINE = "accept", "decline"
PROVEN_LEVELS = ("A", "B")
OLD_ORIGIN = "vorbestehend"


class TriageError(ValueError):
    """Eine Eingabe, mit der die Triage nicht einordnen kann (unbekannte Nummer, Widerspruch)."""


def finding_identity(finding: dict) -> str:
    """Die `id` des Funds (ULID von `merge`). Ein Fund ohne `id`, etwa aus der Liste von
    `/code-review`, bekommt einen Schlüssel aus Datei, Zeile und Zusammenfassung, damit
    `--accept` und `--decline` ihn über zwei Aufrufe wiederfinden."""
    if isinstance(finding.get("id"), str) and finding["id"]:
        return finding["id"]
    basis = json.dumps([finding.get("file"), finding.get("line"), finding.get("summary")],
                       ensure_ascii=False, sort_keys=True)
    return "k:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:20]


def empty_state() -> dict:
    return {"accepted": set(), "declined": set(), "declined_fingerprints": {}}


def classify(finding: dict, state: dict) -> tuple[str, int, str]:
    """Klasse, Nummer der Regel und ein Vermerk für die Übergabe.

    `state` trägt `accepted` und `declined` (Mengen von `id`) und
    `declined_fingerprints` (Fingerabdruck → `id` des abgelehnten Funds).
    """
    identity = finding_identity(finding)
    kind = finding.get("kind") if finding.get("kind") in KINDS else None
    level = finding.get("evidence_level")
    fingerprint = finding.get("fingerprint")

    if finding.get("verdict") == REFUTED:
        return REJECTED, 1, "vom Prüfer widerlegt"
    if identity in state["declined"]:
        return REJECTED, 1, "vom Nutzer abgelehnt"
    if identity in state["accepted"]:
        return FIX_NOW, 2, "vom Nutzer freigegeben"
    if finding.get("severe") is True:
        return PRESENT, 3, "Sicherheit oder Datenverlust"
    declined_twin = state["declined_fingerprints"].get(fingerprint) if fingerprint else None
    if declined_twin and declined_twin != identity:
        return PRESENT, 4, f"gleicht dem abgelehnten Fund {declined_twin}"
    if finding.get("origin") == OLD_ORIGIN:
        return LATER, 5, "bestand vor dem Bereich"
    if finding.get("spec_gap") is True:
        return DECIDE, 6, "Verhalten ist nirgends festgelegt"
    if kind == "stil":
        return NOTE_ONLY, 7, "Stil"
    if kind is not None and level == "C":
        return NOTE_ONLY, 7, "ohne Bestätigung im frischen Kontext (Stufe C)"
    if kind == "struktur":
        return REBUILD, 8, "geplante Umbau-Task über work-plan"
    if kind == "regelverstoss" and level in PROVEN_LEVELS:
        return FIX_NOW, 9, f"Regelverstoß, Stufe {level}"
    if kind == "fehler" and level == "A":
        return FIX_NOW, 9, "Fehler mit ausgeführtem Beleg"
    if kind == "fehler" and level == "B":
        return PROOF_FIRST, 10, "Fehler, bestätigt, noch ohne roten Test"
    return PRESENT, 11, "ohne Felder für die Einordnung" if kind is None else "keine Regel trifft zu"


def load_ledger(path: Path | str) -> list[dict]:
    """Die Zeilen der Befundliste ohne `_meta`; eine fehlende Datei ist eine leere Liste.
    Eine Zeile, die kein JSON-Objekt ist oder deren `id` oder `fingerprint` kein Text ist,
    bricht ab: Eine Liste, die nicht lesbar ist, darf keine abgelehnten Funde vergessen.
    Getrennt wird nur an `\n`, denn U+2028 und U+0085 stehen roh in einer Zeile."""
    path = Path(path)
    if not path.is_file():
        return []
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").split("\n"), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError as exc:
            raise TriageError(f"{path}: Zeile {number} ist kein JSON: {exc}") from exc
        if not isinstance(entry, dict):
            raise TriageError(f"{path}: Zeile {number} ist kein Objekt")
        if "id" in entry and not isinstance(entry["id"], str):
            raise TriageError(f"{path}: Zeile {number}: `id` ist kein Text ({entry['id']!r})")
        if not isinstance(entry.get("fingerprint"), (str, type(None))):
            raise TriageError(f"{path}: Zeile {number}: `fingerprint` ist weder Text noch null ({entry['fingerprint']!r})")
        if "_meta" not in entry:
            entries.append(entry)
    return entries


def ledger_state(entries: list[dict], plan: str) -> dict:
    """Freigaben und Ablehnungen dieses Plans; je `id` gilt die letzte Zeile. Die
    Fingerabdrücke der abgelehnten setzt `run_triage` nach `--accept` und `--decline`."""
    last = {entry["id"]: entry for entry in entries if entry.get("plan") == plan and "id" in entry}
    state = empty_state()
    for identity, entry in last.items():
        if entry.get("decision") == ACCEPT:
            state["accepted"].add(identity)
        elif entry.get("decision") == DECLINE:
            state["declined"].add(identity)
    return state


def _numbers_to_ids(numbers, by_number: dict[int, dict], flag: str) -> set[str]:
    unknown = sorted(n for n in numbers if n not in by_number)
    if unknown:
        raise TriageError(f"{flag} nennt {', '.join(map(str, unknown))} — diese Nummer gibt es in den Funden nicht")
    return {finding_identity(by_number[n]) for n in numbers}


def run_triage(numbered: list[tuple[int, dict]], *, plan: str, run: str | None, ledger_path: Path | str,
               accept=(), decline=()) -> dict:
    """Jeden Fund einordnen, die Befundliste fortschreiben, das Ergebnis für `triage.json` liefern.

    `numbered`: `(Nummer, Fund)` mit der Nummer aus `findings.json`. `accept` und `decline`
    sind solche Nummern; sie gelten ab diesem Aufruf für die `id` des Funds.
    """
    ledger_path = Path(ledger_path)
    for number, finding in numbered:
        if not isinstance(finding.get("fingerprint"), (str, type(None))):
            raise TriageError(f"Fund {number}: `fingerprint` ist weder Text noch null ({finding['fingerprint']!r})")
    by_number = dict(numbered)
    accepted = _numbers_to_ids(set(accept), by_number, "--accept")
    declined = _numbers_to_ids(set(decline), by_number, "--decline")
    if accepted & declined:
        raise TriageError("--accept und --decline nennen denselben Fund")
    entries = load_ledger(ledger_path)
    state = ledger_state(entries, plan)
    state["accepted"] = (state["accepted"] - declined) | accepted
    state["declined"] = (state["declined"] - accepted) | declined
    # Aus allen noch abgelehnten `id`s neu: Ein Fingerabdruck kann mehreren gehören, und
    # die Freigabe einer davon hebt Regel 4 für die übrigen nicht auf.
    fingerprints = {entry["id"]: entry.get("fingerprint") for entry in entries if entry.get("plan") == plan and "id" in entry}
    fingerprints.update((finding_identity(finding), finding.get("fingerprint")) for _, finding in numbered)
    state["declined_fingerprints"] = {fp: identity for identity, fp in fingerprints.items()
                                      if fp and identity in state["declined"]}

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, lines = [], []
    for number, finding in numbered:
        identity = finding_identity(finding)
        cls, rule, note = classify(finding, state)
        decision = ACCEPT if identity in state["accepted"] else DECLINE if identity in state["declined"] else None
        rows.append({"number": number, "id": identity, "fingerprint": finding.get("fingerprint"),
                     "class": cls, "rule": rule, "note": note,
                     "file": finding.get("file"), "line": finding.get("line"), "summary": finding.get("summary")})
        lines.append({"id": identity, "fingerprint": finding.get("fingerprint"), "class": cls, "rule": rule,
                      "decision": decision, "plan": plan, "run": run, "at": stamp})
    _append_ledger(ledger_path, lines)
    return {
        "plan": plan, "run": run,
        "findings": rows,
        "fix_task": [row["number"] for row in rows if row["class"] in FIX_CLASSES],
        "counts": {cls: sum(row["class"] == cls for row in rows) for cls in CLASSES},
    }


def _append_ledger(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        if not existing.strip():
            handle.write(json.dumps({"_meta": LEDGER_META}, ensure_ascii=False) + "\n")
        elif not existing.endswith("\n"):
            handle.write("\n")
        for line in lines:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def summary_line(counts: dict) -> str:
    """Die Zahl je Klasse für die Ausgabe, nur Klassen mit Funden, in fester Reihenfolge."""
    return ", ".join(f"{counts[cls]} {cls}" for cls in CLASSES if counts.get(cls)) or "keine Funde"
