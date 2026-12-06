#!/usr/bin/env python3
"""parts.py — Teilprüfungen des Fokus `quality` (Spec 30, Teil E).

Tier 1: nur Stdlib. `review_kit.py` lädt dieses Modul als Geschwister. Regeln und
Messwerte holt es von code-standards als Prozess über den Nachbarordner; es zählt und
formuliert nichts selbst und kennt keinen eigenen Grenzwert.

Ein Teil läuft nur, wenn seine Bedingung am Diff zutrifft:

    struktur       der Bereich legt eine Quelldatei an, oder check meldet eine Größe
    kopplung       eine hinzugefügte oder entfernte Zeile ist ein Import
    duplizierung   der Diff fügt den Kopf einer Definition hinzu
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

CODE_STANDARDS_SCRIPT = Path(__file__).resolve().parent.parent.parent / "code-standards" / "scripts" / "check_conventions.py"
PARTS_REFERENCE = Path(__file__).resolve().parent.parent / "references" / "parts.md"
TIMEOUT_SECONDS = 120

# Präfixe der Regel-IDs je Teil: ein erster Schnitt (Spec 30, „Für den Bau zu entscheiden").
PARTS = {
    "struktur": ("MOD", "ABS", "FNC"),
    "kopplung": ("MOD", "STA"),
    "duplizierung": ("DUP",),
}
PART_KIND = "struktur"
SIZE_CHECKS = ("CS-FILE-SIZE", "CS-CLASS-SIZE", "CS-SVELTE-SCRIPT")
SOURCE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".svelte", ".rs", ".pas", ".dpr", ".inc")
MISSING_NOTE = "ohne Regel-IDs — code-standards fehlt"
NONE_DUE = "keine Teilprüfung fällig"

IMPORT_RE = re.compile(r"^\s*(import\b|from\s+\S+\s+import\b|use\s|uses\b|.*\brequire\()")
DEFINITION_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?|pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
    r"(?:def|class|function|fn|procedure|constructor|destructor)\s+[A-Za-z_]", re.IGNORECASE)
RULE_LINE_RE = re.compile(r"^- \*\*([A-Z]{2,5}-\d{2})\*\*")
DIFF_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")


class PartsError(RuntimeError):
    """code-standards ist da, hat aber nicht geliefert; die Meldung nennt den Grund."""


def available() -> bool:
    return CODE_STANDARDS_SCRIPT.is_file()


def is_source(path: str) -> bool:
    return PurePosixPath(path.replace("\\", "/")).suffix.lower() in SOURCE_SUFFIXES


def _diff_facts(diff_text: str) -> dict:
    """Was der Diff zeigt: angelegte Quelldateien, geänderte Dateien, eine Importzeile, ein Definitionskopf."""
    created, changed = [], []
    import_line = definition_line = None
    current = None
    for line in diff_text.splitlines():
        header = DIFF_FILE_RE.match(line)
        if header:
            current = header.group(2)
            changed.append(current)
            continue
        if line.startswith("new file mode") and current is not None:
            if is_source(current):
                created.append(current)
            continue
        if line.startswith(("+++", "---")) or not line.startswith(("+", "-")):
            continue
        if current is None or not is_source(current):
            continue
        body = line[1:]
        if import_line is None and IMPORT_RE.match(body):
            import_line = f"{current}: {body.strip()}"
        if definition_line is None and line.startswith("+") and DEFINITION_RE.match(body):
            definition_line = f"{current}: {body.strip()}"
    return {"created": created, "changed": changed, "import": import_line, "definition": definition_line}


def _size_finding(metrics: dict | None, changed: list[str]) -> str | None:
    wanted = {path.replace("\\", "/") for path in changed}
    for finding in (metrics or {}).get("findings", []):
        if finding.get("check") in SIZE_CHECKS and str(finding.get("file", "")).replace("\\", "/") in wanted:
            return f"{finding['check']} in {finding['file']}"
    return None


def part_conditions(diff_text: str, metrics: dict | None) -> list[dict]:
    """Je Teil `name`, `runs` und `reason`, in fester Reihenfolge. `metrics` ist der Bericht
    von `check` (oder None, wenn keine Messwerte erhoben wurden)."""
    facts = _diff_facts(diff_text)
    size = _size_finding(metrics, facts["changed"])
    if facts["created"]:
        structure = (True, f"legt eine Quelldatei an: {facts['created'][0]}")
    elif size:
        structure = (True, f"check meldet {size}")
    else:
        structure = (False, "keine neue Quelldatei, keine Größenmeldung in einer geänderten Datei")
    coupling = (True, f"Importzeile geändert: {facts['import']}") if facts["import"] else (
        False, "keine hinzugefügte oder entfernte Importzeile")
    duplication = (True, f"neue Definition: {facts['definition']}") if facts["definition"] else (
        False, "kein hinzugefügter Kopf einer Definition")
    return [{"name": name, "runs": runs, "reason": reason}
            for name, (runs, reason) in zip(PARTS, (structure, coupling, duplication))]


def _run(args: list[str], repo: Path) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([sys.executable, str(CODE_STANDARDS_SCRIPT), "--repo", str(repo), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PartsError(f"code-standards nicht ausführbar: {exc}") from exc


def part_rules(part: str, files: list[str]) -> dict:
    """Die Regelzeilen des Teils für die Sprachen der Dateien: `text` (Abschnitte mit
    `#### <sprache>`, Regelzeilen wörtlich) und `ids`. Fehlt code-standards, ist `text`
    leer und `state` `missing`."""
    if part not in PARTS:
        raise PartsError(f"unbekannter Teil {part!r}")
    if not available():
        return {"state": "missing", "text": "", "ids": []}
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "rules.md"
        done = _run(["rules", "--files", *files, "--out", str(target)], Path(scratch))
        if done.returncode != 0:
            raise PartsError(f"code-standards rules: {' '.join((done.stderr or done.stdout).split())}")
        written = target.read_text(encoding="utf-8")
    sections: list[tuple[str, list[str]]] = []
    ids: list[str] = []
    for line in written.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
            continue
        match = RULE_LINE_RE.match(line)
        if match and sections and match.group(1).split("-")[0] in PARTS[part]:
            sections[-1][1].append(line)
            if match.group(1) not in ids:
                ids.append(match.group(1))
    text = "\n\n".join(f"#### {name}\n\n" + "\n".join(lines) for name, lines in sections if lines)
    return {"state": "ok", "text": text, "ids": ids}


def rule_allowed(rule: object, ids: list[str]) -> bool:
    """Ob eine Regel-ID zu den Regeln eines Auftrags gehört."""
    return isinstance(rule, str) and rule in ids


def collect_metrics(repo: Path | str, files: list[str], out_path: Path | str) -> dict:
    """`check --paths <dateien> --out <out_path>` ausführen und den Bericht liefern. `--out`
    schreibt nur diese Datei: kein Cache im Arbeitsbaum, kein überschriebener Bericht."""
    done = _run(["check", "--paths", *files, "--out", str(Path(out_path).resolve())], Path(repo))
    try:
        return json.loads(Path(out_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        reason = " ".join((done.stderr or done.stdout).split()) or str(exc)
        raise PartsError(f"code-standards check (Exit {done.returncode}): {reason}") from exc


def metrics_lines(metrics: dict, files: list[str]) -> list[str]:
    """Die Messwerte der Dateien eines Pakets als Zeilen für den Auftrag."""
    wanted = {path.replace("\\", "/") for path in files}
    lines = []
    for finding in metrics.get("findings", []):
        if str(finding.get("file", "")).replace("\\", "/") not in wanted:
            continue
        numbers = f"{finding.get('value')} > {finding.get('limit')}" if finding.get("limit") else finding.get("text", "")
        lines.append(f"- {finding.get('check')} ({finding.get('rule')}) {finding.get('file')}:{finding.get('line')} "
                     f"{finding.get('symbol', '')} {numbers}".rstrip())
    return lines


def part_text(part: str, reference: Path | None = None) -> str:
    """Der Auftragstext des Teils aus `references/parts.md`: das Zitat unter `### <teil>`."""
    path = reference or PARTS_REFERENCE
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PartsError(f"{path} nicht lesbar: {exc}") from exc
    match = re.search(rf"^### {re.escape(part)}[ \t]*\n(.*?)(?=^#{{2,3}} |\Z)", text, re.MULTILINE | re.DOTALL)
    quoted = [line[1:].removeprefix(" ") for line in (match.group(1).splitlines() if match else [])
              if line.startswith(">")]
    if not quoted:
        raise PartsError(f"{path}: kein Auftragstext unter `### {part}`")
    return "\n".join(quoted).strip()
