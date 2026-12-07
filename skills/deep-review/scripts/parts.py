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
ARG_CHUNK_CHARS = 8000      # Pfade je Aufruf von `check`, wie `ARG_CHUNK_CHARS` in review_kit.py

# Präfixe der Regel-IDs je Teil: ein erster Schnitt (Spec 30, „Für den Bau zu entscheiden").
PARTS = {
    "struktur": ("MOD", "ABS", "FNC"),
    "kopplung": ("MOD", "STA"),
    "duplizierung": ("DUP",),
}
PART_KIND = "struktur"
SIZE_CHECKS = ("CS-FILE-SIZE", "CS-CLASS-SIZE", "CS-SVELTE-SCRIPT")
# Sprache je Endung wie `LANGUAGES` in code-standards; nur diese Dateien sind Quelldateien.
LANGUAGES = {
    ".py": "python",
    ".ts": "typescript", ".tsx": "typescript", ".js": "typescript", ".mjs": "typescript",
    ".jsx": "typescript", ".cjs": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".svelte": "svelte",
    ".rs": "rust",
    ".pas": "delphi", ".dpr": "delphi",
}
SOURCE_SUFFIXES = tuple(LANGUAGES)
# Abschnitte des Regelblocks, deren Regeln für eine Datei der Sprache gelten; `core` und
# `tests` gelten für jede Datei.
RULE_SECTIONS = {"svelte": ("svelte", "typescript")}
COMMON_SECTIONS = ("core", "tests")
MISSING_NOTE = "ohne Regel-IDs — code-standards fehlt"
NONE_DUE = "keine Teilprüfung fällig"

RUST_VISIBILITY = r"(?:pub(?:\([^)]*\))?\s+)?"
TS_IMPORT_RE = re.compile(r"^\s*import\b|^\s*export\b.*\bfrom\s*['\"]|\bimport\s*\(|\brequire\s*\(")
# Parameter mit höchstens einer Ebene innerer Klammern (`(cb: () => void)`). Die Muster
# lassen kein Leerzeichen an zwei benachbarten Stellen zu, sonst wüchse die Laufzeit
# quadratisch mit der Zeilenlänge.
TS_PARAMS = r"\((?:[^()]|\([^()]*\))*\)"
TS_MODIFIER = r"(?:(?:public|private|protected|static|async|override|readonly|abstract|get|set)\s+)"
TS_DEFINITION_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function\s*(?:\*\s*)?[A-Za-z_$]|class\s+[A-Za-z_$])"
    r"|^\s*export\s+default\s+(?:async\s+)?function\b|^\s*export\s+default\s+(?:abstract\s+)?class\b"
    rf"|^\s*(?:export\s+)?(?:(?:const|let|var)\s+|{TS_MODIFIER}*)[A-Za-z_$#][\w$]*\s*(?::[^=]+)?=\s*"
    rf"(?:async\s+)?(?:function\b|(?:{TS_PARAMS}|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>)"
    rf"|^\s*{TS_MODIFIER}*(?:\*\s*)?(?!(?:if|for|while|switch|catch|with|return|function)\b)"
    rf"[A-Za-z_$#][\w$]*(?:\s*<[^>]*>)?\s*{TS_PARAMS}\s*(?::\s*[^\s{{;=][^{{;=]*)?\{{\s*$"
    rf"|^\s*(?:{TS_MODIFIER}+[A-Za-z_$#][\w$]*|constructor)(?:\s*<[^>]*>)?\s*\(\s*$")
IMPORT_RES = {
    "python": re.compile(r"^\s*(?:import\s+[\w.]+(?:\s+as\s+\w+)?\s*(?:[,;#]|$)|from\s+[\w.]+\s+import\b)"),
    "typescript": TS_IMPORT_RE,
    "svelte": TS_IMPORT_RE,
    "rust": re.compile(rf"^\s*{RUST_VISIBILITY}(?:use\s|mod\s+\w+\s*;|extern\s+crate\s)"),
    "delphi": re.compile(r"^\s*uses\b", re.IGNORECASE),
}
DEFINITION_RES = {
    "python": re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+[A-Za-z_]\w*\s*[(:\[]"),
    "typescript": TS_DEFINITION_RE,
    "svelte": TS_DEFINITION_RE,
    "rust": re.compile(
        rf"^\s*{RUST_VISIBILITY}(?:default\s+)?(?:(?:const|async|unsafe|extern(?:\s+\"[^\"]*\")?)\s+)*"
        r"(?:fn\s+[A-Za-z_]|(?:struct|enum|trait|union)\s+[A-Za-z_]|impl\b)"),
    "delphi": re.compile(
        r"^\s*(?:class\s+)?(?:procedure|function|constructor|destructor|operator)\s+[A-Za-z_]"
        r"|^\s*[A-Za-z_]\w*(?:<[^>]*>)?\s*=\s*(?:packed\s+)?(?:class|record|interface|object)\b"
        r"(?!\s*;)(?!\s+of\b)", re.IGNORECASE),
}
RULE_LINE_RE = re.compile(r"^- \*\*([A-Z]{2,5}-\d{2})\*\*")
DIFF_HEADER = "diff --git "
# C-Quoting von git: Steuerzeichen nach dem Backslash; jedes andere Zeichen steht für sich.
C_ESCAPES = {ord("a"): 7, ord("b"): 8, ord("t"): 9, ord("n"): 10, ord("v"): 11, ord("f"): 12,
             ord("r"): 13}


class PartsError(RuntimeError):
    """code-standards ist da, hat aber nicht geliefert; die Meldung nennt den Grund."""


def available() -> bool:
    return CODE_STANDARDS_SCRIPT.is_file()


def _language(path: str) -> str | None:
    return LANGUAGES.get(PurePosixPath(path.replace("\\", "/")).suffix.lower())


def is_source(path: str) -> bool:
    return _language(path) is not None


def _unquote(name: str) -> str:
    """Ein Pfad aus dem Kopf von `git diff` ohne C-Quoting (`"a/q\\"x.py"` → `a/q"x.py`)."""
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return name
    data = name[1:-1].encode("utf-8", errors="surrogateescape")
    out = bytearray()
    index = 0
    while index < len(data):
        if data[index] != 0x5C or index + 1 >= len(data):
            out.append(data[index])
            index += 1
        elif 0x30 <= data[index + 1] <= 0x37:
            out.append(int(data[index + 1:index + 4], 8) & 0xFF)
            index += 4
        else:
            out.append(C_ESCAPES.get(data[index + 1], data[index + 1]))
            index += 2
    return out.decode("utf-8", errors="surrogateescape")


def _header_path(rest: str) -> str | None:
    """Der Pfad aus `diff --git <a> <b>` ohne Umbenennung: Beide Namen sind gleich lang und
    durch ein Leerzeichen getrennt, so zählt auch ` b/` mitten im Pfad nicht als Grenze. In
    Anführungszeichen (C-Quoting) wird der Name entschlüsselt; sonst None."""
    half = len(rest) // 2
    if len(rest) % 2 == 0 or rest[half] != " ":
        return None
    first, second = _unquote(rest[:half]), _unquote(rest[half + 1:])
    if first.startswith("a/") and second.startswith("b/") and first[2:] == second[2:]:
        return second[2:]
    return None


def _diff_facts(diff_text: str) -> dict:
    """Was der Diff zeigt: angelegte Quelldateien, geänderte Dateien, eine Importzeile, ein
    Definitionskopf. Muster gelten je Sprache der Datei; ein Dateikopf, den `_header_path`
    nicht liest, beendet die vorige Datei."""
    created, changed = [], []
    import_line = definition_line = None
    current = language = None
    for line in diff_text.splitlines():
        if line.startswith(DIFF_HEADER):
            current = _header_path(line[len(DIFF_HEADER):])
            language = _language(current) if current is not None else None
            if current is not None:
                changed.append(current)
            continue
        if line.startswith("new file mode") and language is not None:
            created.append(current)
            continue
        if line.startswith(("+++", "---")) or not line.startswith(("+", "-")) or language is None:
            continue
        body = line[1:]
        if import_line is None and IMPORT_RES[language].search(body):
            import_line = f"{current}: {body.strip()}"
        if definition_line is None and line.startswith("+") and DEFINITION_RES[language].match(body):
            definition_line = f"{current}: {body.strip()}"
    return {"created": created, "changed": changed, "import": import_line, "definition": definition_line}


def _size_finding(metrics: dict | None, changed: list[str]) -> str | None:
    wanted = {path.replace("\\", "/") for path in changed}
    for finding in (metrics or {}).get("findings", []):
        if finding.get("check") in SIZE_CHECKS and str(finding.get("file", "")).replace("\\", "/") in wanted:
            return f"{finding['check']} in {finding['file']}"
    return None


def _unmeasured(metrics: dict | None, files: list[str]) -> list[str]:
    """`<datei>: <grund>` je Datei aus `files`, die `check` nicht messen konnte (`unchecked`)."""
    wanted = {path.replace("\\", "/") for path in files}
    return [f"{entry.get('file')}: {entry.get('reason')}" for entry in (metrics or {}).get("unchecked", [])
            if str(entry.get("file", "")).replace("\\", "/") in wanted]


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
        unmeasured = "".join(f"; nicht gemessen — {entry}" for entry in _unmeasured(metrics, facts["changed"]))
        structure = (False, f"keine neue Quelldatei, keine Größenmeldung in einer geänderten Datei{unmeasured}")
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
    `#### <sprache>`, Regelzeilen wörtlich), `ids` über alle Abschnitte und `sections`
    (Abschnitt → IDs des Teils). Fehlt code-standards, ist `text` leer, `state` `missing`
    und `sections` fehlt. code-standards bekommt je Endung eine Datei: Die Abschnitte folgen der
    Sprache; der Abschnitt `tests`, der vom Pfad abhängt, trägt keine Regel eines Teils."""
    if part not in PARTS:
        raise PartsError(f"unbekannter Teil {part!r}")
    if not available():
        return {"state": "missing", "text": "", "ids": []}
    per_suffix: dict[str, str] = {}
    for path in files:
        per_suffix.setdefault(PurePosixPath(path.replace("\\", "/")).suffix.lower(), path)
    with tempfile.TemporaryDirectory() as scratch:
        target = Path(scratch) / "rules.md"
        done = _run(["rules", "--files", *per_suffix.values(), "--out", str(target)], Path(scratch))
        if done.returncode != 0:
            raise PartsError(f"code-standards rules: {' '.join((done.stderr or done.stdout).split())}")
        written = target.read_text(encoding="utf-8")
    sections: dict[str, list[str]] = {}
    lines_of: dict[str, list[str]] = {}
    current = None
    for line in written.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current], lines_of[current] = [], []
            continue
        match = RULE_LINE_RE.match(line)
        if match and current is not None and match.group(1).split("-")[0] in PARTS[part]:
            lines_of[current].append(line)
            sections[current].append(match.group(1))
    ids = list(dict.fromkeys(rule for found in sections.values() for rule in found))
    text = "\n\n".join(f"#### {name}\n\n" + "\n".join(lines) for name, lines in lines_of.items() if lines)
    return {"state": "ok", "text": text, "ids": ids, "sections": sections}


def rule_allowed(rule: object, sections: dict, file: str) -> bool:
    """Ob eine Regel-ID für `file` zu den Regeln eines Auftrags gehört: in `core`, `tests`
    oder einem Abschnitt der Sprache der Datei (`sections` aus `part_rules`)."""
    language = _language(file)
    names = COMMON_SECTIONS + (RULE_SECTIONS.get(language, (language,)) if language else ())
    return isinstance(rule, str) and any(rule in sections.get(name, ()) for name in names)


def _path_chunks(files: list[str]):
    """Die Pfade in Stücken, deren Länge mit Trennzeichen `ARG_CHUNK_CHARS` nicht
    überschreitet — so bleibt jeder Aufruf unter der Grenze der Kommandozeile unter Windows."""
    chunk: list[str] = []
    size = 0
    for path in files:
        if chunk and size + 1 + len(path) > ARG_CHUNK_CHARS:
            yield chunk
            chunk, size = [], 0
        size += len(path) + (1 if chunk else 0)
        chunk.append(path)
    if chunk:
        yield chunk


def collect_metrics(repo: Path | str, files: list[str], out_path: Path | str) -> dict:
    """`check --paths <dateien> --out <out_path>` ausführen und den Bericht liefern. `--out`
    schreibt nur diese Datei: kein Cache im Arbeitsbaum, kein überschriebener Bericht. Viele
    Pfade laufen in Stücken; der Bericht vereinigt dann die Listen und `files_checked` und
    steht so in `out_path`."""
    out = Path(out_path)
    chunks = list(_path_chunks(files)) or [[]]
    report: dict = {}
    for chunk in chunks:
        try:
            out.unlink(missing_ok=True)
        except OSError as exc:
            raise PartsError(f"{out} nicht schreibbar: {exc}") from exc
        done = _run(["check", "--paths", *chunk, "--out", str(out.resolve())], Path(repo))
        try:
            part = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            reason = " ".join((done.stderr or done.stdout).split()) or str(exc)
            raise PartsError(f"code-standards check (Exit {done.returncode}): {reason}") from exc
        if not report:
            report = part
            continue
        report["files_checked"] = report.get("files_checked", 0) + part.get("files_checked", 0)
        for key, value in part.items():
            if isinstance(value, list) and isinstance(report.get(key), list):
                report[key].extend(value)
    if len(chunks) > 1:
        out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def metrics_lines(metrics: dict, files: list[str]) -> list[str]:
    """Die Messwerte der Dateien eines Pakets als Zeilen für den Auftrag; Dateien, die `check`
    nicht messen konnte, stehen als „nicht gemessen — <datei>: <grund>“."""
    wanted = {path.replace("\\", "/") for path in files}
    lines = []
    for finding in metrics.get("findings", []):
        if str(finding.get("file", "")).replace("\\", "/") not in wanted:
            continue
        numbers = f"{finding.get('value')} > {finding.get('limit')}" if finding.get("limit") else finding.get("text", "")
        lines.append(f"- {finding.get('check')} ({finding.get('rule')}) {finding.get('file')}:{finding.get('line')} "
                     f"{finding.get('symbol', '')} {numbers}".rstrip())
    return lines + [f"- nicht gemessen — {entry}" for entry in _unmeasured(metrics, files)]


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
