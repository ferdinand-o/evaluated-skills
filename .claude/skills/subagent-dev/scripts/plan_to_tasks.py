#!/usr/bin/env python3
"""Plan -> Tasks für subagent-dev. Tier 1: nur Stdlib.

`generate` parst einen impl-plan- oder work-plan-Plan, baut die Datei- und
Interface-Überlappungsmatrix, fällt ein Gate-Urteil (parallel/sequenziell/keine
Delegation) und schreibt pro Task eine Handoff-Datei nach `.skills/cache/tasks/`.

`verify` prüft nach einem Dispatch mechanisch, ob ein Agent innerhalb seiner
Datei-Allowlist geblieben ist und ob die deklarierten `Produces`-Signaturen im
Ergebnis auftauchen. Fremder Code wird dafür nie importiert, nur mit `ast`
statisch gelesen (Vorab-Entscheidung A3).

Überlappung ist konservativ: Was nicht sicher ausgeschlossen werden kann, gilt
als Abhängigkeit (Vorab-Entscheidung B2) — ein übersehener Konflikt zerstört
Arbeitsstand, eine überflüssige Serialisierung kostet nur Zeit.

`checkpoint` führt den Review-Stand zwischen den Merges (`review-state.json`) und
sagt nach jedem Merge, ob ein Prüfpunkt fällig ist (`checkpoint.json`, Spec 27).

`lint` prüft einen Plan auf das Format, das `generate` liest; `lint-spec` prüft
die Skill-Spec davor (Kopfzeile mit Review-Vermerk, sieben Abschnitte, Eval-Tabelle,
Skill-Struktur, Tier, Abgrenzung) mit demselben Parser — der Konsument des Formats
ist sein Eigentümer (impl-plan Contract). Beides G2: meldet, blockiert nicht.
"""

import argparse
import ast
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SCHEMA_VERSION = 1
PARALLEL_THRESHOLD = 3
# Modellwahl (E8, Spec 27 M1–M3): Grenzwerte und Risikowörter als Konstanten.
BREADTH_MIN_FILES = 5
CONSUMERS_FOR_OPUS = 2
# C5 (Spec 27): ab so vielen geänderten Zeilen seit dem letzten Review ist ein Prüfpunkt fällig.
SIZE_TRIGGER_LINES = 400
MODELS = ("opus", "sonnet")
RISK_WORDS = ("auth", "login", "session", "security", "crypto", "permission",
              "migration", "migrations", "payment", "billing")

TASK_HEADER_RE = re.compile(r"^### Task (\d+):\s*(.+?)\s*$", re.MULTILINE)
FILE_LINE_RE = re.compile(r"^-\s*(Create|Modify|Test|Delete):\s*`([^`]+)`", re.MULTILINE)
RENAME_LINE_RE = re.compile(r"^-\s*Rename:\s*`([^`]+)`\s*->\s*`([^`]+)`", re.MULTILINE)
# Jede Bullet-Zeile im Files:-Block — dient als Sicherheitsnetz: Was hier eine
# Zeile mehr zählt als FILE_LINE_RE/RENAME_LINE_RE zusammen erkannt haben, ist
# eine Zeile, deren Vokabular der Parser nicht kennt (Fix D2).
BULLET_LINE_RE = re.compile(r"^-\s*.+$", re.MULTILINE)
LINE_RANGE_RE = re.compile(r"^(?P<path>.+?)(?::\d+(?:-\d+)?)?$")
STEP_RE = re.compile(r"^-\s*\[[ xX]\]\s*\*\*(Step \d+:[^*]*)\*\*", re.MULTILINE)
# Wie STEP_RE, aber zeilenweise und mit dem Rest der Zeile — der Anfang des Step-Texts.
STEP_LINE_RE = re.compile(r"^-\s*\[[ xX]\]\s*\*\*(Step \d+:[^*]*)\*\*(.*)$")
# Backtick-Symbol mit Klammern (Funktion/Methode) — Name vor der ersten "(".
CALLABLE_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]*)\(([^)]*)\)")
# Backtick-Symbol ohne Klammern (Klasse/Konstante) — nur, falls es kein
# Dateipfad ist (keine "/", keine bekannte Dateiendung).
BARE_SYMBOL_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]*)`")
FILE_LIKE_SUFFIXES = (".py", ".md", ".json", ".yaml", ".yml", ".txt", ".sh")
# "Consumes:"/"Produces:" ohne Backtick-Symbol, aber auch keine echte Prosa —
# der explizite Leerfall, den der Plan selbst so benennt.
NOTHING_NEW_RE = re.compile(r"^\(?nichts neues\)?\.?$", re.IGNORECASE)
# Interface-Vokabular (Spec 16): `fn:name(args)`, `token:Name`, `file:pfad`.
# Additiv zu nackten Bezeichnern; jedes andere Präfix bleibt fail-closed.
PREFIXED_SYMBOL_RE = re.compile(r"`(fn|token|file):([^`]+)`")
# Kopfzeile eines Plans (docs/artifact-header.md): impl-plan (Spec 16) für Specs dieser
# Sammlung, work-plan (Spec 23) für fremde Repos.
PLAN_HEADER_RE = re.compile(r"^<!--\s*skill:\s*(impl-plan|work-plan)\s*\|\s*schema:\s*\d+\s*\|\s*generated:\s*.+?\s*-->$")
# Pfad-Segmente, die ein Glob-Muster statt eines konkreten Pfads markieren.
GLOB_CHARS = frozenset("*?[")
# Pflicht-Titel (E8): solche Tasks konsumieren laut Plan alle Produces und zählen
# nicht als Abnehmer.
MANDATORY_TITLES = ("Verifikation", "Evals", "Nachbarn", "known-limits", "Report")
# Prüfpunkte (Spec 27 C1–C4): Profile vom niedrigeren zum höheren; fallen zwei auf
# dieselbe Stelle, bleibt die Art, die hier weiter hinten steht.
PROFILES = ("checkpoint", "standard")
CHECKPOINT_KINDS = ("before", "after", "group", "final")


class PlanParseError(ValueError):
    """Der Plan-Text folgt nicht dem Planformat von impl-plan und work-plan genug, um sicher geparst zu werden."""


@dataclass(frozen=True)
class FileRef:
    raw: str
    path: str
    verb: str = ""


@dataclass(frozen=True)
class PlanTask:
    id: int
    title: str
    files: list[FileRef]
    files_unknown: bool
    consumes: str
    produces: str
    interfaces_unknown: bool
    steps: list[str]
    # (Titel, Text) je Step — `steps` bleibt der reine Titel für den Lint.
    step_texts: list[tuple[str, str]] = field(default_factory=list)
    # `file:`-Konsumpfade aus Consumes (Spec 16) — fließen in die Pfad-Überlappung
    # des Gates ein, nicht in den Symbolabgleich.
    consumed_files: list[str] = field(default_factory=list)
    # Wert hinter `**Modell:**` unter dem Titel (M0), roh; None = keine Zeile.
    model_line: str | None = None
    # Werte hinter `**Name:**` und `**Effort:**` an derselben Stelle, roh (Spec 30);
    # was davon gilt, sagen `task_name` und `task_effort`. None = keine Zeile, "" = leere Zeile.
    name: str | None = None
    effort: str | None = None


@dataclass(frozen=True)
class Module:
    """Eine Zeile des Modulschnitts: wem ein Pfad gehört und was dort nicht hingehört."""
    path: str
    responsibility: str
    forbidden: str
    interface: str = ""
    dependencies: str = ""


@dataclass(frozen=True)
class PlanDoc:
    global_constraints: str
    tasks: list[PlanTask]
    modules: list[Module] = field(default_factory=list)


@dataclass(frozen=True)
class GateResult:
    verdict: str  # "parallel" | "sequential" | "no-delegate"
    parallel_group: list[int]
    reasoning: str
    components: list[list[int]] = field(default_factory=list)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


def _mask_fenced_blocks(text: str) -> str:
    """Blende Zeilen innerhalb von ```-Codezäunen aus (gleiche Länge, gleiche
    Zeilenzahl, damit alle Offsets im Rest des Parsers gültig bleiben).

    Ein Plan, der (wie dieser hier) Beispiel-Pläne als Codeblock zitiert, hätte
    sonst verschachtelte `### Task N:`-, `**Files:**`- oder `- [ ]`-Zeilen, die
    der Parser für echte Plan-Struktur hält. Ohne Maskierung wäre das ein
    stiller Fehlschlag (doppelte Task-IDs oder falsch geparste Sektionen),
    keine Fehlermeldung — genau der Fall, den A4 verbietet.
    """
    lines = text.split("\n")
    in_fence = False
    out: list[str] = []
    for line in lines:
        if line.lstrip().startswith("```"):
            out.append(line)
            in_fence = not in_fence
            continue
        out.append(" " * len(line) if in_fence else line)
    return "\n".join(out)


def _section(block: str, start_marker: str, end_markers: tuple[str, ...]) -> str:
    """Text zwischen `start_marker` und dem nächsten der `end_markers` (oder Blockende)."""
    start = block.find(start_marker)
    if start == -1:
        return ""
    start += len(start_marker)
    end = len(block)
    for marker in end_markers:
        pos = block.find(marker, start)
        if pos != -1:
            end = min(end, pos)
    return block[start:end].strip("\n")


def _strip_range(raw: str) -> str:
    match = LINE_RANGE_RE.match(raw)
    return match.group("path") if match else raw


def _parse_files(block: str) -> tuple[list[FileRef], bool]:
    """Files:-Block parsen. `files_unknown=True`, sobald auch nur eine Bullet-
    Zeile im Block keinem bekannten Muster entspricht (Fix D2) — nicht nur bei
    einem komplett leeren Block. Eine Zeile, die der Plan-Autor mit eigenem
    Vokabular schreibt (z. B. ein selbst erfundenes `Rename:`, ein Tippfehler),
    verschwindet sonst spurlos statt die Task als unsicher zu markieren.
    """
    files_text = _section(block, "**Files:**", ("**Interfaces:**", "\n- [ ]", "\n- [x]", "\n- [X]"))

    refs: list[FileRef] = []
    matched_lines = 0

    for verb, raw in FILE_LINE_RE.findall(files_text):
        refs.append(FileRef(raw=raw, path=_strip_range(raw), verb=verb))
        matched_lines += 1

    for old_raw, new_raw in RENAME_LINE_RE.findall(files_text):
        # Ein Rename betrifft zwei Pfade — beide gehören in die Allowlist und
        # in die Überlappungsprüfung; wer die alte ODER die neue Datei anfasst,
        # kollidiert mit diesem Task.
        refs.append(FileRef(raw=old_raw, path=_strip_range(old_raw), verb="Rename"))
        refs.append(FileRef(raw=new_raw, path=_strip_range(new_raw), verb="Rename"))
        matched_lines += 1

    total_lines = len(BULLET_LINE_RE.findall(files_text))
    unparsed_lines_exist = matched_lines < total_lines
    files_unknown = len(refs) == 0 or unparsed_lines_exist
    return refs, files_unknown


def _has_unrecognized_prose(text: str) -> bool:
    """True, wenn `text` etwas außer Backtick-Symbolen oder dem expliziten
    Leerfall "nichts Neues" enthält — Prosa, aus der `extract_symbols`
    kein Symbol ziehen kann, aber die trotzdem eine echte Abhängigkeit benennen
    könnte (Fix D3). Enthält der Text ein Backtick, gilt er als geparst, auch
    wenn drumherum Prosa steht — sonst wäre "Consumes: `parse()` aus Task 1"
    fälschlich unbekannt, obwohl das Symbol explizit genannt und erkannt wird.
    """
    stripped = text.strip()
    if not stripped:
        return False
    if NOTHING_NEW_RE.match(stripped):
        return False
    return "`" not in stripped


BACKTICK_SPAN_RE = re.compile(r"`([^`]+)`")


def _interface_lines(block: str) -> tuple[str, str, list[str]]:
    """Consumes-/Produces-Zeile und alle übrigen nicht-leeren Zeilen des
    Interfaces-Blocks. Zeilengenau: Früher lief `Produces:` bis zum ersten Step
    und schluckte erklärende Prosa darunter — das machte die Task unbekannt und
    erzeugte ein `sequential` mit falscher Begründung (known-limits, Einsatz an
    Spec 15). Die Prosa wird jetzt separat zurückgegeben, damit `lint` sie
    benennen kann, statt dass sie das Verdikt still verschiebt.
    """
    text = _section(block, "**Interfaces:**", ("\n- [ ]", "\n- [x]", "\n- [X]"))
    fields: dict[str, list[str]] = {"consumes": [], "produces": []}
    active: str | None = None
    stray: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("- Consumes:"):
            active = "consumes"
            fields[active].append(stripped[len("- Consumes:"):].strip())
        elif stripped.startswith("- Produces:"):
            active = "produces"
            fields[active].append(stripped[len("- Produces:"):].strip())
        elif stripped.startswith("-") and active is not None:
            # Unter-Bullet je Symbol — die übliche Form in diesem Repo
            # (`- Produces:` allein auf der Zeile, darunter eingerückt je ein
            # Symbol). Gehört zum aktiven Feld, nie zur Prosa.
            fields[active].append(stripped)
        else:
            stray.append(stripped)
    consumes = " ".join(s for s in fields["consumes"] if s).strip()
    produces = " ".join(s for s in fields["produces"] if s).strip()
    return consumes, produces, stray


def unextractable_backtick_spans(text: str) -> list[str]:
    """Backtick-Ausdrücke, aus denen `extract_symbols` kein Symbol zieht.

    Das ist die Lücke, die das Gate still geöffnet hat (known-limits, Einsatz an
    Spec 15): ``Unverified:``, ``Next:``, ``effort-ladder`` sind keine
    gültigen Bezeichner, liefern null Symbole — und galten trotzdem nicht als
    unbekannt, weil ein Backtick vorhanden war. Kein Symbol *und* nichts
    Unbekanntes hieß: keine Abhängigkeit. Jetzt gilt jeder solche Ausdruck als
    unbekannt (fail-closed), und `lint` sagt, welcher.
    """
    return [span for span in BACKTICK_SPAN_RE.findall(text) if symbol_kind(span) is None]


def _parse_interfaces(block: str) -> tuple[str, str, bool]:
    consumes, produces, _stray = _interface_lines(block)
    interfaces_unknown = (
        _has_unrecognized_prose(consumes)
        or _has_unrecognized_prose(produces)
        or bool(unextractable_backtick_spans(consumes))
        or bool(unextractable_backtick_spans(produces))
    )
    return consumes, produces, interfaces_unknown


def _parse_steps(block: str) -> list[str]:
    return [m.strip() for m in STEP_RE.findall(block)]


def parse_step_texts(block: str) -> list[tuple[str, str]]:
    """Je Step `(Titel, Text)`: der Text ist der Rest der Step-Zeile plus alle
    eingerückten Folgezeilen bis zum nächsten Step (Leerzeilen zählen mit, wenn
    danach wieder eingerückt weitergeht). Ein Step ohne Text liefert `""`. Die gemeinsame
    Einrückung der Folgezeilen entfällt, relative Einrückung und innere Leerzeilen
    bleiben. Die Step-Grenzen stehen am maskierten Block (ein Zaun im Step verdeckt
    keine Grenze), der Text kommt aus dem unmaskierten.
    """
    steps: list[tuple[str, str, list[str]]] = []
    open_step = False
    for line, masked in zip(block.split("\n"), _mask_fenced_blocks(block).split("\n")):
        match = STEP_LINE_RE.match(masked)
        if match:
            # Trenner zwischen Titel und Text („ — “, „, “) gehört nicht zum Text.
            steps.append((match.group(1).strip(), match.group(2).lstrip(" \t—–,:").strip(), []))
            open_step = True
        elif open_step and (not masked.strip() or masked[0] in " \t"):
            steps[-1][2].append(line)
        else:
            open_step = False
    result = []
    for title, first, rest in steps:
        body = textwrap.dedent("\n".join(rest)).rstrip()
        result.append((title, f"{first}\n{body}" if first and body else first or body.lstrip("\n")))
    return result


MODEL_LINE_RE = re.compile(r"^\*\*Modell:\*\*[ \t]*(.*?)[ \t]*$", re.MULTILINE)


NAME_LINE_RE = re.compile(r"^\*\*Name:\*\*[ \t]*(.*?)[ \t]*$", re.MULTILINE)
EFFORT_LINE_RE = re.compile(r"^\*\*Effort:\*\*[ \t]*(.*?)[ \t]*$", re.MULTILINE)
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME_WORD_RE = re.compile(r"[^\W_]+")
MODULE_SECTION = "## Modulschnitt"
# Die Überschrift am Zeilenanfang — Parser und Lint lesen sie über denselben Ausdruck.
GC_HEADING = "## Global Constraints"
GC_HEADING_RE = re.compile(rf"^{re.escape(GC_HEADING)}", re.MULTILINE)
TABLE_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")


def _parse_head_line(block: str, pattern: re.Pattern) -> str | None:
    """Wert einer Kopfzeile zwischen Titel und `**Files:**`; eine Zeile weiter unten,
    etwa in einem Step, zählt nicht."""
    head = re.split(r"\*\*Files:\*\*|\n- \[[ xX]\]", block, maxsplit=1)[0]
    match = pattern.search(head)
    return match.group(1) if match else None


def _parse_model_line(block: str) -> str | None:
    """Wert der `**Modell:**`-Zeile (M0)."""
    return _parse_head_line(block, MODEL_LINE_RE)


def task_name(task: PlanTask) -> str:
    """Der Name, unter dem die Task läuft: die Zeile `**Name:**` des Plans, sonst
    `T<ID>-` plus das erste Wort des Titels aus Buchstaben und Ziffern."""
    if task.name:
        return task.name
    word = NAME_WORD_RE.search(task.title)
    return f"T{task.id}-{word.group(0) if word else 'Task'}"


def task_effort(task: PlanTask) -> str | None:
    """Der Effort aus dem Plan, wenn er einer aus `EFFORTS` ist. Ohne Zeile bleibt er
    leer: Das Skript rechnet keinen aus, weil es dafür keine Messung gibt."""
    value = (task.effort or "").lower()
    return value if value in EFFORTS else None


def _table_cells(line: str) -> list[str]:
    """Die Zellen einer Tabellenzeile; der Strich am Anfang und am Ende ist Rahmen, kein Trenner.
    Eine Zeile ohne schließenden Strich behält so ihre letzte Zelle."""
    line = line.strip().removeprefix("|")
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [cell.strip().replace("\\|", "|") for cell in TABLE_CELL_SPLIT_RE.split(line)]


def parse_modulschnitt(text: str) -> list[Module]:
    """Die Zeilen der Tabelle unter `## Modulschnitt`; ohne den Abschnitt eine leere Liste.

    Spalten in dieser Reihenfolge: Modul, Zuständigkeit, Verboten, Schnittstelle,
    Abhängigkeiten. Fehlende Zellen bleiben leer; ob eine Zeile vollständig ist,
    meldet der Lint.
    """
    text = _mask_fenced_blocks(text)
    match = re.search(rf"^{re.escape(MODULE_SECTION)}[ \t]*$", text, re.MULTILINE)
    if match is None:
        return []
    rest = text[match.end():]
    end = re.search(r"^(## |### Task )", rest, re.MULTILINE)
    modules: list[Module] = []
    for line in (rest[:end.start()] if end else rest).splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _table_cells(line)
        if not cells or cells[0].lower() == "modul" or all(set(cell) <= set("-: ") for cell in cells):
            continue
        cells += [""] * (5 - len(cells))
        modules.append(Module(cells[0].strip("`").strip(), cells[1], cells[2], cells[3], cells[4]))
    return modules


def module_for(path: str, modules: list[Module]) -> Module | None:
    """Das Modul, zu dem eine Datei gehört: das mit dem längsten passenden Pfad."""
    wanted = _normalize_parts(path)
    best: tuple[int, Module] | None = None
    for module in modules:
        parts = _normalize_parts(module.path)
        if parts and wanted[:len(parts)] == parts and (best is None or len(parts) > best[0]):
            best = (len(parts), module)
    return best[1] if best else None


def parse_plan(text: str) -> PlanDoc:
    """Parse einen impl-plan- oder work-plan-Plan in `PlanDoc`.

    Wirft `PlanParseError`, wenn kein einziger `### Task N:`-Header gefunden
    wird — ein leerer Task-Zerlegung wäre sonst ein stiller Erfolg über einem
    Plan, den der Parser gar nicht verstanden hat (Vorab-Entscheidung A4).

    Zitierte Beispiel-Pläne in ```-Codeblöcken (wie in diesem Plan selbst)
    werden vor jeder Struktur-Erkennung ausmaskiert — siehe `_mask_fenced_blocks`.
    """
    raw, text = text, _mask_fenced_blocks(text)
    headers = list(TASK_HEADER_RE.finditer(text))
    if not headers:
        raise PlanParseError(
            "kein einziger '### Task N: Titel'-Header gefunden — ist das ein "
            "impl-plan- oder work-plan-Plan?"
        )

    gc_match = GC_HEADING_RE.search(text)
    gc_start = gc_match.start() if gc_match else -1
    global_constraints = ""
    if gc_start != -1:
        gc_end = len(text)
        for marker in ("\n## ", "\n---"):
            pos = text.find(marker, gc_start + len(GC_HEADING))
            if pos != -1:
                gc_end = min(gc_end, pos)
        # Im Layout von work-plan folgt direkt `### Task 1:`; ohne diese Grenze trüge
        # der Abschnitt alle Tasks in jede Task-Datei (Spec 30, Teil A).
        first_task = next((h.start() for h in headers if h.start() > gc_start), None)
        if first_task is not None:
            gc_end = min(gc_end, first_task)
        global_constraints = text[gc_start:gc_end].strip()
        # Die eigene "## Global Constraints"-Überschrift wird nicht mitkopiert —
        # render_task_file setzt bereits eine eigene Überschrift darüber.
        global_constraints = global_constraints[len(GC_HEADING):].strip("\n")

    tasks: list[PlanTask] = []
    for i, header in enumerate(headers):
        block_start = header.end()
        block_end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        block = text[block_start:block_end]
        task_id = int(header.group(1))
        title = header.group(2)
        files, files_unknown = _parse_files(block)
        consumes, produces, interfaces_unknown = _parse_interfaces(block)
        steps = _parse_steps(block)
        step_texts = parse_step_texts(raw[block_start:block_end])
        consumed_files = [name for kind, name, _ in extract_symbols(consumes) if kind == "file"]
        tasks.append(PlanTask(
            id=task_id, title=title, files=files, files_unknown=files_unknown,
            consumes=consumes, produces=produces, interfaces_unknown=interfaces_unknown,
            steps=steps, step_texts=step_texts, consumed_files=consumed_files,
            model_line=_parse_model_line(block),
            name=_parse_head_line(block, NAME_LINE_RE),
            effort=_parse_head_line(block, EFFORT_LINE_RE),
        ))

    seen: set[int] = set()
    for t in tasks:
        if t.id in seen:
            raise PlanParseError(f"Task-ID {t.id} ist im Plan doppelt vergeben")
        seen.add(t.id)

    return PlanDoc(global_constraints=global_constraints, tasks=tasks, modules=parse_modulschnitt(raw))


# --------------------------------------------------------------------------
# Überlappungsmatrix
# --------------------------------------------------------------------------


def _normalize_parts(path: str) -> tuple[str, ...]:
    """Pfad-Segmente für den Überlappungsvergleich: Backslashes zu Slashes
    (Windows-Schreibweise, D2), kleingeschrieben (Groß-/Kleinschreibungs-
    Drift zwischen zwei Plan-Autoren, D2), führendes `/` entfernt — ein
    absoluter Pfad wird dadurch mit einem relativen vergleichbar, siehe
    `_paths_overlap`s Suffix-Prüfung.
    """
    normalized = path.strip().rstrip("/").replace("\\", "/").lower()
    return PurePosixPath(normalized).parts


def _glob_root(parts: tuple[str, ...]) -> tuple[str, ...]:
    """Der konkrete Präfix eines Pfads vor dem ersten Glob-Segment.

    `src/**/*.py` und `src/*.py` liefern beide `("src",)`: Ohne Dateisystem-
    Zugriff kann nicht sicher ausgeschlossen werden, was ein Glob trifft —
    konservativ gilt deshalb sein ganzer Wurzel-Ordner als betroffen (B2).
    """
    root: list[str] = []
    for part in parts:
        if any(c in part for c in GLOB_CHARS):
            break
        root.append(part)
    return tuple(root)


def _paths_overlap(a: str, b: str) -> bool:
    pa, pb = _normalize_parts(a), _normalize_parts(b)
    if any(c in seg for seg in pa for c in GLOB_CHARS):
        pa = _glob_root(pa)
    if any(c in seg for seg in pb for c in GLOB_CHARS):
        pb = _glob_root(pb)
    if not pa or not pb:
        return False
    shorter, longer = (pa, pb) if len(pa) <= len(pb) else (pb, pa)
    # Verzeichnis-Präfix (eine Task nennt einen Ordner, die andere eine Datei
    # darin) ODER Suffix (ein absoluter Pfad endet auf denselben relativen
    # Pfad wie die andere Task) — beide Richtungen zählen als Überlappung.
    return longer[: len(shorter)] == shorter or longer[len(longer) - len(shorter):] == shorter


def extract_symbols(text: str) -> list[tuple[str, str, int | None]]:
    """Alle Interface-Symbole eines Consumes-/Produces-Texts als (kind, name, arity).

    Drei Präfixe (Spec 16): `fn:parse(line)` — Aufrufbares mit Arity;
    `token:Next` — wörtlicher Ausgabe-Token einer Doktrin; `file:docs/x.md` —
    Lese-Abhängigkeit auf eine Datei. Ohne Präfix gilt die bisherige Regel:
    ``name(a, b)`` ist ein Aufrufbares, ``Name`` ein Symbol ohne Arity, ein
    Dateipfad kein Symbol. Jedes andere Präfix (`foo:bar`) bleibt unerkannt —
    und damit fail-closed über `unextractable_backtick_spans`.
    """
    symbols: list[tuple[str, str, int | None]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, name: str, arity: int | None) -> None:
        if (kind, name) not in seen:
            seen.add((kind, name))
            symbols.append((kind, name, arity))

    for kind, body in PREFIXED_SYMBOL_RE.findall(text):
        body = body.strip()
        if kind == "fn":
            call = re.match(r"([A-Za-z_][A-Za-z0-9_.]*)\(([^)]*)\)$", body)
            if call:
                args = call.group(2).strip()
                add("fn", call.group(1), 0 if not args else len([a for a in args.split(",") if a.strip()]))
            elif re.match(r"[A-Za-z_][A-Za-z0-9_.]*$", body):
                add("fn", body, None)
        elif kind == "token" and body:
            add("token", body, None)
        elif kind == "file" and body:
            add("file", body, None)

    rest = PREFIXED_SYMBOL_RE.sub("", text)
    for name, args in CALLABLE_RE.findall(rest):
        args = args.strip()
        add("fn", name, 0 if not args else len([a for a in args.split(",") if a.strip()]))
    for name in BARE_SYMBOL_RE.findall(rest):
        if "/" in name or any(name.endswith(suf) for suf in FILE_LIKE_SUFFIXES):
            continue
        if ("fn", name) in seen:
            continue
        add("fn", name, None)
    return symbols


def symbol_kind(span: str) -> str | None:
    """Kind eines einzelnen Backtick-Inhalts, oder None, wenn er kein Symbol ist."""
    found = extract_symbols(f"`{span}`")
    return found[0][0] if found else None


def _symbol_pattern(name: str) -> str:
    """Wortgrenzen-sicheres Muster auch für Namen, die auf Nicht-Wortzeichen enden
    (`Unverified:`) — `\\b` würde dort nie greifen."""
    return rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])"


def _dependency_kinds(producer: PlanTask, consumer: PlanTask) -> list[tuple[str, str]]:
    """(kind, Name) aller Symbole, die `consumer` konsumiert und `producer` produziert."""
    found: list[tuple[str, str]] = []
    for kind, name, _ in extract_symbols(producer.produces):
        if kind == "file":
            continue  # Pfad-Überlappung, siehe build_overlap_graph
        if re.search(_symbol_pattern(name), consumer.consumes):
            found.append((kind, name))
    return found


def _dependency_symbols(producer: PlanTask, consumer: PlanTask) -> list[str]:
    """Namen aller Symbole, die `consumer` konsumiert und `producer` produziert."""
    return [name for _, name in _dependency_kinds(producer, consumer)]


def _interface_dependency(producer: PlanTask, consumer: PlanTask) -> str | None:
    """Name des Symbols, falls `consumer` etwas konsumiert, das `producer` produziert."""
    names = _dependency_symbols(producer, consumer)
    return names[0] if names else None


def title_is(title: str, word: str) -> bool:
    """Heißt die Task genau `word` oder `word — …`?"""
    return title == word or title.startswith(word + " —")


def is_mandatory_title(title: str) -> bool:
    """Ist das eine Pflicht-Task (genau der Titel oder `<Titel> — …`)? Sie konsumiert
    laut Plan alle `Produces` und zählt deshalb nicht als Abnehmer."""
    return any(title_is(title, word) for word in MANDATORY_TITLES)


def consumers_of(tasks: list[PlanTask]) -> dict[int, list[dict]]:
    """Task-ID -> Abnehmer: spätere Tasks, deren Consumes ein Produces-Symbol nennt.

    Je Abnehmer `{"task": id, "symbols": [...]}`; ein Symbol trägt seine Art als Präfix wie
    im Plan: `fn:name(arity)` (Arity aus dem Consumes des Abnehmers), `token:Name`; ein
    Symbol ohne Arity steht nackt als `name`. Pflicht-Tasks
    sind keine Abnehmer; eine Task mit `interfaces_unknown` hat keine erkennbaren.
    """
    result: dict[int, list[dict]] = {t.id: [] for t in tasks}
    for i, producer in enumerate(tasks):
        if producer.interfaces_unknown:
            continue
        for consumer in tasks[i + 1:]:
            if is_mandatory_title(consumer.title):
                continue
            found = _dependency_kinds(producer, consumer)
            if not found:
                continue
            arity = {n: a for k, n, a in extract_symbols(consumer.consumes) if k == "fn"}
            result[producer.id].append({
                "task": consumer.id,
                "symbols": [
                    f"token:{n}" if k == "token" else n if arity.get(n) is None else f"fn:{n}({arity[n]})"
                    for k, n in found
                ],
            })
    return result


def risk_words(path: str) -> list[str]:
    """Risikowörter (M2) im Pfad: zerlegt an `/`, `_`, `-`, `.` und vor jedem Großbuchstaben,
    ohne Groß-/Kleinschreibung verglichen; `.sql` am Ende zählt als eigener Treffer."""
    parts = re.split(r"[/_\-.]", re.sub(r"(?=[A-Z])", "_", path))
    found = [w.lower() for w in parts if w.lower() in RISK_WORDS]
    return found + [".sql"] if path.lower().endswith(".sql") else found


def _risk_path(task: PlanTask) -> str | None:
    """Erster Pfad unter `Files:` mit Risikowort (Bedingung von M2), sonst None."""
    return next((ref.path for ref in task.files if risk_words(ref.path)), None)


def choose_model(task: PlanTask, consumers: list[dict]) -> tuple[str, str]:
    """(model, model_reason) nach M0–M3; die erste Regel, die greift. `consumers` ist
    die Abnehmer-Liste dieser Task aus `consumers_of`. Ein ungültiger M0-Wert gilt
    nicht (der Lint meldet ihn), dann zählen M1 bis M3."""
    if task.model_line is not None and task.model_line.lower() in MODELS:
        return task.model_line.lower(), "Plan"
    if len(consumers) >= CONSUMERS_FOR_OPUS:
        return "opus", "Vorleistung für Task " + ", ".join(str(c["task"]) for c in consumers)
    risky = _risk_path(task)
    if risky:
        return "opus", f"Risikopfad {risky}"
    breadth = len({r.path for r in task.files if r.verb in ("Create", "Modify")})
    if breadth >= BREADTH_MIN_FILES:
        return "opus", f"Breite: {breadth} Dateien"
    return "sonnet", "Standard"


def place_checkpoints(tasks: list[PlanTask], consumers: dict[int, list[dict]], gate: GateResult) -> list[dict]:
    """Prüfpunkte nach C1–C4 über den ganzen Plan, in Plan-Reihenfolge.

    Je Prüfpunkt `kind`, `task`, `profile`, `reasons`. Die Bedingungen von M1/M2 gelten
    unabhängig von M0. Ein Prüfpunkt sitzt hinter einer Task (`before N` hinter der
    Task vor N); fallen zwei auf dieselbe Stelle, bleibt einer mit allen Gründen, dem
    höheren Profil und der Art, die in CHECKPOINT_KINDS weiter hinten steht. Läge ein
    Prüfpunkt hinter `final` (Parallel-Gruppe mit der Verifikation), wird er dort eingelegt.
    """
    pos = {t.id: i for i, t in enumerate(tasks)}
    raw: list[tuple[int, str, int | None, str, str]] = []  # (Stelle, kind, task, profile, Grund)
    for t in tasks:
        users, risky = consumers.get(t.id, []), _risk_path(t)
        if users and (len(users) >= CONSUMERS_FOR_OPUS or risky):
            first = users[0]["task"]
            why = ", ".join(
                ([f"{len(users)} Abnehmer"] if len(users) >= CONSUMERS_FOR_OPUS else [])
                + ([f"Risikopfad {risky}"] if risky else [])
            )
            raw.append((pos[first] - 1, "before", first, "checkpoint",
                        f"C1: Task {t.id} ({why}) vor dem ersten Abnehmer Task {first}"))
        if risky:
            raw.append((pos[t.id], "after", t.id, "standard", f"C2: Task {t.id} mit Risikopfad {risky}"))
    if gate.verdict == "parallel" and gate.parallel_group:
        last = max(gate.parallel_group)
        raw.append((pos[last], "group", last, "checkpoint",
                    "C3: nach dem Merge der Parallel-Gruppe " + ", ".join(map(str, sorted(gate.parallel_group)))))
    work = [t for t in tasks if not title_is(t.title, "Verifikation")]
    final_slot = pos[(work or tasks)[-1].id]
    raw.append((final_slot, "final", None, "standard", "C4: finaler Prüfpunkt"))

    merged: dict[int, dict] = {}
    for slot, kind, task_id, profile, reason in raw:
        slot = min(slot, final_slot)  # hinter `final` gibt es nichts mehr zu prüfen: dort zusammenlegen
        cp = merged.setdefault(slot, {"kind": kind, "task": task_id, "profile": profile, "reasons": []})
        if CHECKPOINT_KINDS.index(kind) > CHECKPOINT_KINDS.index(cp["kind"]):
            cp["kind"], cp["task"] = kind, task_id
        if PROFILES.index(profile) > PROFILES.index(cp["profile"]):
            cp["profile"] = profile
        cp["reasons"].append(reason)
    return [merged[slot] for slot in sorted(merged)]


def build_overlap_graph(tasks: list[PlanTask]) -> dict[int, set[int]]:
    """Task-ID -> Menge der Task-IDs, mit denen sie nicht parallel laufen darf."""
    overlap: dict[int, set[int]] = {t.id: set() for t in tasks}

    for i, ta in enumerate(tasks):
        for tb in tasks[i + 1:]:
            reason = False

            if ta.files_unknown or tb.files_unknown:
                reason = True
            else:
                for fa in ta.files:
                    for fb in tb.files:
                        if _paths_overlap(fa.path, fb.path):
                            reason = True
                            break
                    if reason:
                        break
                # `file:`-Konsumpfade (Spec 16): Wer eine Datei liest, die ein
                # anderer Task schreibt, hängt von ihm ab — Pfad gegen Files:.
                if not reason:
                    for consumed, writer in ((ta.consumed_files, tb.files), (tb.consumed_files, ta.files)):
                        if any(_paths_overlap(c, f.path) for c in consumed for f in writer):
                            reason = True
                            break

            if not reason:
                if ta.interfaces_unknown or tb.interfaces_unknown:
                    # Prosa ohne Backtick-Symbol in Consumes:/Produces: könnte eine
                    # echte Abhängigkeit benennen, die der Parser nicht lesen kann
                    # (Fix D3) — konservativ überlappt eine solche Task mit jeder
                    # anderen, statt stillschweigend "keine Überlappung" zu urteilen.
                    reason = True
                elif _interface_dependency(ta, tb) or _interface_dependency(tb, ta):
                    reason = True

            if reason:
                overlap[ta.id].add(tb.id)
                overlap[tb.id].add(ta.id)

    return overlap


def _connected_components(task_ids: list[int], overlap: dict[int, set[int]]) -> list[list[int]]:
    remaining = set(task_ids)
    components: list[list[int]] = []
    while remaining:
        start = min(remaining)
        stack = [start]
        component: set[int] = set()
        while stack:
            node = stack.pop()
            if node in component or node not in remaining:
                continue
            component.add(node)
            stack.extend(overlap.get(node, set()) & remaining)
        components.append(sorted(component))
        remaining -= component
    return sorted(components, key=lambda c: c[0])


def gate_verdict(tasks: list[PlanTask], overlap: dict[int, set[int]]) -> GateResult:
    """Fälle das Delegations-Urteil über genau die übergebene Task-Menge.

    Auch "keine Delegation" ist ein Ergebnis mit Begründung, kein Fehlschlag.
    """
    task_ids = [t.id for t in tasks]
    components = _connected_components(task_ids, overlap)
    singletons = [c[0] for c in components if len(c) == 1]
    multi = [c for c in components if len(c) > 1]

    if len(task_ids) < 2:
        return GateResult(
            verdict="no-delegate",
            parallel_group=[],
            reasoning=(
                f"Nur {len(task_ids)} Task(s) betrachtet — für Delegation braucht es "
                "mehr als einen Task."
            ),
            components=components,
        )

    if len(singletons) >= PARALLEL_THRESHOLD:
        blocked = [tid for c in multi for tid in c]
        reasoning = (
            f"{len(singletons)} Tasks ohne erkannte Datei- oder Interface-Überlappung "
            f"(Tasks {singletons}) — ab der Schwelle von {PARALLEL_THRESHOLD} lohnt "
            "sich Parallelisierung. "
        )
        if blocked:
            reasoning += (
                f"Tasks {blocked} überlappen erkennbar mit mindestens einer anderen "
                "Task und bleiben sequenziell bzw. im Hauptkontext."
            )
        else:
            reasoning += "Keine der geprüften Datei- oder Interface-Signale zeigt eine Überlappung."
        return GateResult(
            verdict="parallel", parallel_group=sorted(singletons), reasoning=reasoning,
            components=components,
        )

    if multi:
        # Mindestens ein Paar Tasks ist über Datei oder Interface gekoppelt —
        # diese Kopplung erzwingt eine Reihenfolge, unabhängig von der
        # Parallel-Schwelle. Sequenzieller Dispatch bleibt sinnvoll, nur eben
        # nicht gleichzeitig.
        reasoning = (
            f"Nur {len(singletons)} von {len(task_ids)} Tasks sind ohne erkannte "
            f"Überlappung — das liegt unter der Schwelle von {PARALLEL_THRESHOLD} "
            f"parallel-fähigen Paketen. Tasks {[tid for c in multi for tid in c]} sind "
            "über eine erkannte Datei- oder Interface-Überlappung gekoppelt (oder als "
            "unsicher markiert, siehe files_unknown/interfaces_unknown) und müssen in "
            "dieser Reihenfolge laufen — sequenzieller Dispatch statt Parallelisierung."
        )
        return GateResult(verdict="sequential", parallel_group=[], reasoning=reasoning, components=components)

    # Alle Tasks sind zwar ohne erkannte Überlappung (jede für sich parallel-
    # sicher), aber es sind zu wenige, um den Dispatch-Overhead zu
    # rechtfertigen — und nichts zwingt eine Reihenfolge. Delegation lohnt
    # sich hier nicht.
    reasoning = (
        f"{len(singletons)} Tasks, keine mit erkannter Datei- oder Interface-"
        f"Überlappung — das liegt unter der Schwelle von {PARALLEL_THRESHOLD} "
        "parallel-fähigen Paketen, und nichts erzwingt eine Reihenfolge. Delegation "
        "lohnt sich hier nicht; im Hauptkontext oder ohne Subagenten erledigen."
    )
    return GateResult(verdict="no-delegate", parallel_group=[], reasoning=reasoning, components=components)


# --------------------------------------------------------------------------
# Task-Dateien
# --------------------------------------------------------------------------


def _slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "task"


# Spec 28 (decide), Ablauf 5: fester Satz für Subagenten, wörtlich unter Nicht-Ziele jeder
# Task-Datei. Er nennt decide nicht, weil subagent-dev auch ohne decide läuft.
SUBAGENT_QUESTIONS_SENTENCE = (
    "Eigene Fragen mit zwei Lesarten und teuer umkehrbare Schritte, die nicht in dieser Task "
    "stehen, entscheidest und trägst du nicht selbst ein; nenn sie in deinem Bericht mit Frage, "
    "Optionen, Folgen und Empfehlung. Der Hauptagent ordnet sie ein."
)


def _header(command: str) -> str:
    return f"<!-- skill: subagent-dev | schema: {SCHEMA_VERSION} | generated: {command} -->"


# Endungen, die keine Code-Datei sind (Spec 30, Teil A) — eine Festlegung ohne Messung.
# Welche Sprachregeln zu einer Endung gehören, entscheidet code-standards.
NON_CODE_SUFFIXES = (".md", ".rst", ".txt", ".csv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", "")
CODE_STANDARDS_SCRIPT = Path(__file__).resolve().parent.parent.parent / "code-standards" / "scripts" / "check_conventions.py"
RULES_TIMEOUT_SECONDS = 60
RULES_NONE_TEXT = "keine — keine Code-Datei in der Allowlist"
RULES_MISSING_TEXT = "ungeprüft — code-standards fehlt"
RULES_UNKNOWN_PREFIX = "Ohne Sprachregeln (Endung nicht unterstützt): "


def is_code_file(path: str) -> bool:
    """Ein Ordner in der Allowlist (`src/pkg/`) zählt als Code: Was darin entsteht, ist offen."""
    path = path.replace("\\", "/")
    return path.endswith("/") or PurePosixPath(path).suffix.lower() not in NON_CODE_SUFFIXES


def _rules_error(reason: str) -> tuple[str, str]:
    return f"ungeprüft — code-standards: {' '.join(reason.split()) or 'ohne Meldung'}", "error"


def rules_block(files: list[str], out_path: Path | str | None) -> tuple[str, str]:
    """Der Text unter `### Code-Regeln` und die Lage (`none`, `ok`, `partial`, `missing`, `error`).

    Die Regeln holt `check_conventions.py rules` als Prozess aus dem Nachbarordner
    code-standards; die Regelzeilen stehen wörtlich. `out_path` ist die Datei, die
    `rules` schreibt; ohne Angabe eine temporäre.
    """
    code_files = [path for path in files if is_code_file(path)]
    if not code_files:
        return RULES_NONE_TEXT, "none"
    if not CODE_STANDARDS_SCRIPT.is_file():
        return RULES_MISSING_TEXT, "missing"
    with tempfile.TemporaryDirectory() as scratch:
        # Der Pfad geht so weiter, wie er kam: `rules` schreibt ihn in die Kopfzeile der Datei.
        target = Path(out_path) if out_path is not None else Path(scratch) / "rules.md"
        try:
            done = subprocess.run(
                [sys.executable, str(CODE_STANDARDS_SCRIPT), "rules", "--files", *code_files, "--out", str(target)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=RULES_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return _rules_error(str(exc))
        if done.returncode != 0:
            return _rules_error(done.stderr or done.stdout)
        try:
            written = target.read_text(encoding="utf-8")
        except OSError as exc:
            return _rules_error(str(exc))
    lines = [line for line in written.splitlines() if not line.startswith("<!--")]
    text = "\n".join("##" + line if line.startswith("## ") else line for line in lines).strip("\n")
    unknown = [line[len(RULES_UNKNOWN_PREFIX):] for line in done.stdout.splitlines()
               if line.startswith(RULES_UNKNOWN_PREFIX)]
    if unknown:
        return f"{text}\n\nohne Sprachregeln: {', '.join(unknown)}", "partial"
    return text, "ok"


def _module_lines(allowlist: list[str], modules: list[Module]) -> str:
    """Die Zeilen des Modulschnitts, deren Modul eine Datei der Allowlist enthält."""
    lines = []
    for module in modules:
        parts = _normalize_parts(module.path)
        if not parts or not any(_normalize_parts(path)[:len(parts)] == parts for path in allowlist):
            continue
        line = f"- `{module.path}` — Zuständigkeit: {module.responsibility or '(fehlt)'}; verboten: {module.forbidden or '(fehlt)'}"
        if module.interface:
            line += f"; Schnittstelle: {module.interface}"
        if module.dependencies:
            line += f"; Abhängigkeiten: {module.dependencies}"
        lines.append(line)
    return "\n".join(lines)


def render_task_file(task: PlanTask, doc: PlanDoc, plan_path: str,
                     consumers: list[dict], model: tuple[str, str], command: str | None = None,
                     *, rules: tuple[str, str] | None = None, name: str | None = None) -> str:
    """`consumers`: Abnehmer dieser Task, `model`: `(model, model_reason)` — beides aus
    dem ganzen Plan (`write_tasks`); `doc` kann gefiltert sein und taugt dafür nicht.
    `command` ersetzt den Aufruf in der Kopfzeile (Fix-Task). `rules` ist das Ergebnis
    von `rules_block` für die Allowlist; ohne Angabe wird es hier geholt. `name`
    ersetzt den Namen aus dem Plan (Fix-Task)."""
    model, model_reason = model
    allowlist = [f.path for f in task.files]
    rules_text, rules_state = rules if rules is not None else rules_block(allowlist, None)
    name, effort = name or task_name(task), task_effort(task)
    constraints_md = doc.global_constraints or "(keine im Plan gefunden)"
    module_md = _module_lines(allowlist, doc.modules)
    if module_md:
        constraints_md += f"\n\n### Modulschnitt\n\n{module_md}"
    constraints_md += f"\n\n### Code-Regeln\n\n{rules_text}"
    produces = [s for s in extract_symbols(task.produces) if s[0] != "file"]
    others = [f"Task {t.id} – {t.title}" for t in doc.tasks if t.id != task.id]

    allowlist_md = "\n".join(f"- `{p}`" for p in allowlist) if allowlist else (
        "- (keine geparst — Allowlist unklar, gilt als leer und damit als riskant)"
    )
    # Titel als Listenpunkt, der Text eingerückt darunter — ein Step ohne Text bleibt eine Zeile.
    steps_md = "\n".join(
        f"- {title}" + "".join(f"\n  {l}" if l else "\n" for l in text.split("\n") if text)
        for title, text in task.step_texts
    ) if task.step_texts else "- (keine Steps im Plan gefunden)"
    others_md = "\n".join(f"- {o}" for o in others) if others else "- (keine weiteren Tasks in diesem Plan)"
    consumers_md = ", ".join(
        f"Task {c['task']} (" + ", ".join(f"`{s}`" for s in c["symbols"]) + ")" for c in consumers
    ) or "keine"

    machine_block = {
        "task_id": task.id,
        "plan": plan_path,
        "allowlist": allowlist,
        "produces": [{"kind": k, "name": n, "arity": a} for k, n, a in produces],
        "model": model,
        "consumers": consumers,
        "name": name,
        "effort": effort,
        "rules": rules_state,
    }

    return (
        f"{_header(command or f'python skills/subagent-dev/scripts/plan_to_tasks.py generate {plan_path}')}\n\n"
        f"# Task {task.id}: {task.title}\n\n"
        f"## Ziel\n\n{task.title}\n\n"
        f"## Datei-Allowlist\n\n"
        f"Außerhalb dieser Dateien wird nicht geschrieben:\n\n{allowlist_md}\n\n"
        f"## Interfaces\n\n"
        f"- Consumes: {task.consumes or '(nichts Neues)'}\n"
        f"- Produces: {task.produces or '(nichts Neues)'}\n\n"
        f"## Modell und Abnehmer\n\n"
        f"- Name: `{name}`\n"
        f"- Modell: `{model}` — {model_reason}\n"
        f"- Effort: {f'`{effort}`' if effort else 'keiner'}\n"
        f"- Abnehmer: {consumers_md}\n\n"
        f"## Akzeptanzkriterien\n\n{steps_md}\n\n"
        f"## Global Constraints\n\n{constraints_md}\n\n"
        f"## Nicht-Ziele\n\n"
        f"Alles außerhalb der Datei-Allowlist oben. Andere Tasks dieses Plans "
        f"gehören nicht hierher:\n\n{others_md}\n\n"
        f"{SUBAGENT_QUESTIONS_SENTENCE}\n\n"
        f"```json\n{json.dumps(machine_block, indent=2, ensure_ascii=False)}\n```\n"
    )


MACHINE_BLOCK_RE = re.compile(r"^```json\n(.*?)\n```+[ \t]*$", re.DOTALL | re.MULTILINE)


def _machine_block_match(text: str) -> re.Match | None:
    """Der Maschinenblock ist der letzte ```json-Zaun der Task-Datei; davor können Steps
    oder Global Constraints des Plans eigene tragen. Beide Zäune stehen am Zeilenanfang:
    Der Zaun eines Steps ist in der Task-Datei eingerückt und zählt so nicht. Der Schlusszaun
    darf wie in CommonMark länger sein und Leerzeichen oder Tabs dahinter tragen."""
    matches = list(MACHINE_BLOCK_RE.finditer(text))
    return matches[-1] if matches else None


def parse_task_machine_block(text: str) -> dict:
    match = _machine_block_match(text)
    if not match:
        raise PlanParseError("Task-Datei enthält keinen ```json-Maschinenblock")
    return json.loads(match.group(1))


def write_tasks(doc: PlanDoc, plan_path: str, out_dir: Path, only: set[int] | None = None) -> dict:
    """Abnehmer, Modell und Prüfpunkte rechnen über den ganzen Plan (C3 mit dem Gate über
    den ganzen Plan); erst danach filtert `only` (`--tasks`). Die bisherigen Gate-Schlüssel
    gelten wie bisher für die gefilterte Menge."""
    out_dir = Path(out_dir)
    if not out_dir.exists():
        print(f"Lege {out_dir} an (erster Lauf)")
    out_dir.mkdir(parents=True, exist_ok=True)

    consumers = consumers_of(doc.tasks)
    models = {t.id: choose_model(t, consumers[t.id]) for t in doc.tasks}
    overlap = build_overlap_graph(doc.tasks)
    gate = gate_verdict(doc.tasks, overlap)
    checkpoints = place_checkpoints(doc.tasks, consumers, gate)
    # Reihenfolge des ganzen Plans für `checkpoint status` — auch wenn `tasks` gefiltert ist.
    plan_order = [{"id": t.id, "title": t.title} for t in doc.tasks]
    if only is not None:
        doc = PlanDoc(global_constraints=doc.global_constraints, tasks=[t for t in doc.tasks if t.id in only],
                      modules=doc.modules)
        overlap = build_overlap_graph(doc.tasks)
        gate = gate_verdict(doc.tasks, overlap)
    rules = {t.id: rules_block([f.path for f in t.files], out_dir / f"rules-task-{t.id}.md") for t in doc.tasks}

    gate_payload = {
        "_meta": {
            "skill": "subagent-dev",
            "schema": SCHEMA_VERSION,
            "generated": f"python skills/subagent-dev/scripts/plan_to_tasks.py generate {plan_path}",
        },
        "plan": plan_path,
        "tasks": [
            {
                "id": t.id, "title": t.title, "files": [f.path for f in t.files],
                "files_unknown": t.files_unknown, "interfaces_unknown": t.interfaces_unknown,
                "model": models[t.id][0], "model_reason": models[t.id][1], "consumers": consumers[t.id],
                "name": task_name(t), "effort": task_effort(t), "rules": rules[t.id][1],
            }
            for t in doc.tasks
        ],
        "overlap": {str(k): sorted(v) for k, v in overlap.items()},
        "verdict": gate.verdict,
        "parallel_group": gate.parallel_group,
        "reasoning": gate.reasoning,
        "components": gate.components,
        "checkpoints": checkpoints,
        "plan_order": plan_order,
    }
    (out_dir / "gate.json").write_text(json.dumps(gate_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    task_files: dict[int, Path] = {}
    for task in doc.tasks:
        rendered = render_task_file(task, doc, plan_path, consumers[task.id], models[task.id], rules=rules[task.id])
        target = out_dir / f"task-{task.id}-{_slug(task.title)}.md"
        target.write_text(rendered, encoding="utf-8")
        task_files[task.id] = target

    return {"gate": gate, "task_files": task_files, "models": models, "checkpoints": checkpoints,
            "rules": {tid: state for tid, (_, state) in rules.items()}}


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------


def _git(worktree: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=worktree, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, check=False,
    )
    if done.returncode != 0:
        raise PlanParseError(f"git {' '.join(args)} fehlgeschlagen: {done.stderr.strip()}")
    return done.stdout


def check_allowlist(worktree: Path, base_ref: str, allowlist: list[str]) -> list[str]:
    """Geänderte Dateien (committed seit `base_ref` und uncommittete), die außerhalb
    der Allowlist liegen — exakte, Verzeichnis-Präfix- oder Suffix-Treffer
    (siehe `_paths_overlap`) zählen als erlaubt."""
    # -z überall: ohne -z setzt git Pfade mit Leerzeichen oder Nicht-ASCII-Zeichen in
    # Anführungszeichen und escapt sie (core.quotepath) — `specs/Spec 00 – x.md` passte
    # dann auf keinen Allowlist-Eintrag (beim Bau von Spec 20 und 21 beobachtet).
    committed = _git(worktree, "diff", "--name-only", "-z", f"{base_ref}...HEAD").split("\0")
    entries = _git(worktree, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")

    dirty_paths: list[str] = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        dirty_paths.append(path)
        if "R" in code or "C" in code:
            # Mit -z steht eine (auch nur staged) Umbenennung als zwei Einträge,
            # erst der neue, dann der alte Pfad (L3). Beide zählen einzeln — ein
            # Task, der sich an seine Allowlist hielt, darf keinen Fehlalarm sehen.
            if i < len(entries) and entries[i]:
                dirty_paths.append(entries[i])
            i += 1

    changed = sorted({*committed, *dirty_paths} - {""})
    return [path for path in changed if not any(_paths_overlap(path, allowed) for allowed in allowlist)]


def _positional(node: ast.AST) -> list[ast.arg]:
    args = [*node.args.posonlyargs, *node.args.args]
    return args[1:] if args and args[0].arg in ("self", "cls") else args


def arity_matches(node: ast.AST, expected: int | None) -> bool:
    """Eine Arity-Regel für `Produces`- und Abnehmer-Check (Spec 27): passend, wenn
    `expected` zwischen den positionalen Pflichtparametern und allen positionalen
    Parametern (posonly eingeschlossen, `self`/`cls` nicht) liegt — mit `*args` ohne
    Obergrenze. Ein kwonly-Parameter ohne Default macht jede Arity unpassend. Ohne
    `expected` und bei einer Klasse zählt nur die Präsenz."""
    if expected is None or isinstance(node, ast.ClassDef):
        return True
    if any(default is None for default in node.args.kw_defaults):
        return False
    positional = _positional(node)
    required = max(0, len(positional) - len(node.args.defaults))
    return required <= expected and (expected <= len(positional) or node.args.vararg is not None)


def _arity_text(node: ast.AST) -> str:
    """Lesbare Arity einer Definition für `detail`: `2`, `1–2`, `1+`, ggf. mit kwonly."""
    if isinstance(node, ast.ClassDef):
        return "Klasse"
    positional = _positional(node)
    required = max(0, len(positional) - len(node.args.defaults))
    text = f"{required}+" if node.args.vararg else (
        str(required) if required == len(positional) else f"{required}–{len(positional)}")
    kwonly = [a.arg for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults) if d is None]
    return text + (f" (kwonly ohne Default: {', '.join(kwonly)})" if kwonly else "")


def check_produces(worktree: Path, allowlist: list[str], produces: list[tuple]) -> list[dict]:
    """Prüfe deklarierte Produces-Symbole gegen die Allowlist-Dateien, nach kind.

    `fn` per `ast` (Name + Arity nach `arity_matches`), `token` per Textsuche des
    Namens in den Allowlist-Dateien — ein Doktrin-Token steht in einer SKILL.md,
    nicht in einem Funktionskopf, und `ast` würde ihn für jeden Doktrin-Task als
    `missing` melden (Spec-16-Review). Einträge dürfen (name, arity) oder (kind,
    name, arity) sein; ohne kind gilt `fn`.

    Nie ein Import — fremder Code aus einem gerade dispatchten Agenten wird
    ausschließlich statisch gelesen (Vorab-Entscheidung A3).

    `ast.walk` kennt keinen Scope — zwei gleichnamige, fachlich unabhängige
    Definitionen (Top-Level-Funktion + verschachtelte Hilfsfunktion, oder
    gleichnamige Methoden zweier Klassen) sind über den ganzen Baum hinweg
    nicht unterscheidbar. Statt die zuletzt gefundene Definition stillschweigend
    gewinnen zu lassen (L2), werden alle Definitionen gesammelt: Passt mindestens
    eine zur erwarteten Arity, gilt das Symbol als vorhanden; passt keine, aber es
    gibt mehrere unterschiedliche Definitionen, ist das Ergebnis `ambiguous`
    statt eines geratenen PASS oder FAIL.
    """
    found: dict[str, list[ast.AST]] = {}
    for relpath in allowlist:
        path = worktree / relpath
        if not path.is_file():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=str(path))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                found.setdefault(node.name, []).append(node)

    normalized: list[tuple[str, str, int | None]] = [
        (entry[0], entry[1], entry[2]) if len(entry) == 3 else ("fn", entry[0], entry[1]) for entry in produces
    ]
    text_cache: dict[str, str] = {}
    results: list[dict] = []
    for kind, name, expected_arity in normalized:
        if kind == "token":
            hit = False
            for relpath in allowlist:
                path = worktree / relpath
                if not path.is_file():
                    continue
                if relpath not in text_cache:
                    text_cache[relpath] = path.read_text(encoding="utf-8", errors="replace")
                if name in text_cache[relpath]:
                    hit = True
                    break
            results.append({
                "name": name, "status": "present" if hit else "missing",
                "detail": f"token {'gefunden' if hit else 'in keiner Allowlist-Datei gefunden'} (Textsuche)",
            })
            continue
        if name not in found:
            results.append({"name": name, "status": "missing", "detail": "in keiner Allowlist-Datei gefunden"})
            continue
        nodes = found[name]
        distinct = sorted({_arity_text(n) for n in nodes})
        if expected_arity is None or any(isinstance(n, ast.ClassDef) for n in nodes):
            results.append({"name": name, "status": "present", "detail": "gefunden (Arity ungeprüft)"})
        elif any(arity_matches(n, expected_arity) for n in nodes):
            note = "" if len(distinct) == 1 else f"; weitere Definitionen mit Arities {distinct}"
            results.append({
                "name": name, "status": "present",
                "detail": f"gefunden, passt zu {expected_arity} Parametern{note}",
            })
        elif len(distinct) > 1:
            results.append({
                "name": name, "status": "ambiguous",
                "detail": (
                    f"{len(distinct)} unterschiedliche Definitionen mit den Arities {distinct} "
                    f"gefunden, keine passt zu {expected_arity} — nicht eindeutig, welche maßgeblich "
                    "ist (kein Scope-Abgleich ohne Import, Vorab-Entscheidung A3)"
                ),
            })
        else:
            results.append({
                "name": name, "status": "arity_mismatch",
                "detail": f"erwartet {expected_arity} Parameter, gefunden {distinct[0]}",
            })
    return results


CONSUMER_SYMBOL_RE = re.compile(r"^(?:(fn|token):)?(.+?)(?:\((\d+)\))?$")
CONSUMER_BROKEN = ("missing", "arity_mismatch", "ambiguous")


def check_consumers(worktree: Path, allowlist: list[str], consumers: list[dict] | None) -> list[dict]:
    """Abnehmer-Check (Spec 27): die Symbole, die spätere Tasks laut Maschinenblock
    erwarten (`name`, `fn:name(arity)` oder `token:Name`; ohne Präfix gilt `fn`, ein
    Nicht-Bezeichner ein Token — so lesen sich auch Task-Dateien von früher), mit derselben Regel wie
    `check_produces` — je Symbol `task`, `name`, `status`, `detail`.

    `consumers` ist None für eine Task-Datei von vor Spec 27: dann `unchecked`, nie
    `present`. Liegt keine Python-Datei in der Allowlist (Delphi, TS), bleibt jedes
    `fn`-Symbol `unchecked` mit Grund; Tokens gehen per Textsuche wie im `Produces`-Check.
    """
    if consumers is None:
        return [{"task": None, "name": None, "status": "unchecked",
                 "detail": "Task-Datei ohne consumers (vor Spec 27 erzeugt) — Abnehmer ungeprüft"}]
    python = any(PurePosixPath(p).suffix == ".py" for p in allowlist)
    entries: list[tuple[int, str, str, int | None]] = []
    for consumer in consumers:
        for symbol in consumer["symbols"]:
            prefix, name, arity = CONSUMER_SYMBOL_RE.match(symbol).groups()
            kind = prefix or ("fn" if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name) else "token")
            entries.append((consumer["task"], kind, name, None if arity is None else int(arity)))
    checked = iter(check_produces(worktree, allowlist, [(k, n, a) for _, k, n, a in entries if python or k == "token"]))
    results: list[dict] = []
    for task, kind, name, _ in entries:
        if kind == "fn" and not python:
            results.append({"task": task, "name": name, "status": "unchecked",
                            "detail": "keine Python-Datei in der Allowlist — per ast nicht prüfbar"})
        else:
            results.append({"task": task, **next(checked)})
    return results


HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
DIFF_ARGS = ("-c", "core.quotepath=off", "diff", "-U0", "--inter-hunk-context=0", "--no-color",
             "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")
# fest, unabhängig von diff.mnemonicPrefix und diff.interHunkContext (sonst Kontextzeilen im Hunk)
DEBUG_RE = re.compile(r"\b(?:print|console\.log|(?i:writeln)|(?i:outputdebugstring))\(")
TDD_LOG_PATH = Path(".skills") / "cache" / "test-first" / "log.md"


def _added_lines(diff: str) -> list[tuple[str, int, str]]:
    """(Pfad, Zeilennummer, Text) der hinzugefügten Zeilen eines `git diff -U0`.

    Ein `+++ `-Kopf gilt nur direkt nach einer `--- `-Zeile und außerhalb eines Hunks; die
    Zeilenzahlen im `@@`-Kopf sagen, wo der Hunk endet (eine hinzugefügte Zeile `++ x`
    sieht sonst wie ein Kopf aus). Git hängt bei Pfaden mit Leerzeichen einen Tab an.
    """
    added: list[tuple[str, int, str]] = []
    path, line, old_left, new_left, after_old_header = None, 0, 0, 0, False
    for raw in diff.splitlines():
        if old_left or new_left:
            if raw.startswith("+"):
                new_left -= 1
                if path:
                    added.append((path, line, raw[1:]))
                line += 1
            elif raw.startswith("-"):
                old_left -= 1
            continue
        if raw.startswith("+++ ") and after_old_header:
            path = raw[4:].rstrip("\t").removeprefix("b/") if raw.rstrip("\t") != "+++ /dev/null" else None
        elif (hunk := HUNK_RE.match(raw)):
            old_count, line, new_count = hunk.group(1), int(hunk.group(2)), hunk.group(3)
            old_left = 1 if old_count is None else int(old_count)
            new_left = 1 if new_count is None else int(new_count)
        after_old_header = raw.startswith("--- ")
    return added


def _log_hints(worktree: Path) -> list[dict]:
    """Hinweise aus dem Log von test-first (letzter Abschnitt): Tests, die sofort grün liefen."""
    log = worktree / TDD_LOG_PATH
    where = TDD_LOG_PATH.as_posix()
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [{"kind": "log-fehlt", "path": where, "line": None,
                 "text": "kein test-first-Log im Worktree — Test-Zyklus ungeprüft"}]
    phases: dict[str, list[str]] = {}
    for row in text.rsplit("\n## Abschnitt ", 1)[-1].splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if row.startswith("| ") and len(cells) >= 2 and cells[0] != "Test" and not row.startswith("| ---"):
            phases.setdefault(cells[0], []).append(cells[1])
    # Ein späteres `red` desselben Tests heißt: geschärft — dann meldet er nichts mehr.
    return [{"kind": "sofort-grün", "path": where, "line": None, "text": test}
            for test, seq in phases.items() if "sofort-grün" in seq[max(i for i, ph in enumerate(seq) if ph == "red") + 1 if "red" in seq else 0:]]


def collect_hints(worktree: Path, base: str | None) -> list[dict]:
    """Hinweise (Spec 27), je `{kind, path, line, text}` — sie ändern das Verdikt nie.

    In den hinzugefügten Zeilen seit `base` (und uncommittet): Platzhalter (`PLACEHOLDER_RE`
    des Plan-Lints) und Debug-Ausgaben. Ohne `base` gibt es keinen Diff — das meldet ein
    Hinweis `diff-ungeprüft`, kein stiller Erfolg. Dazu das test-first-Log im Worktree.
    """
    hints: list[dict] = []
    if not base:
        hints.append({"kind": "diff-ungeprüft", "path": None, "line": None,
                      "text": "--base fehlt — Platzhalter und Debug-Ausgaben im Diff ungeprüft"})
    else:
        diff = _git(worktree, *DIFF_ARGS, f"{base}...HEAD") + _git(worktree, *DIFF_ARGS, "HEAD")
        added = _added_lines(diff)
        # Untracked Dateien stehen in keinem Diff: sie zählen ganz als hinzugefügt (ohne `.skills/`).
        for rel in filter(None, _git(worktree, "-c", "core.quotepath=off", "ls-files", "-z", "--others",
                                     "--exclude-standard").split("\0")):
            if PurePosixPath(rel).parts[0] != ".skills" and (worktree / rel).is_file():
                body = (worktree / rel).read_text(encoding="utf-8", errors="replace").splitlines()
                added += [(rel, n, text) for n, text in enumerate(body, 1)]
        for path, line, text in added:
            for kind, pattern in (("platzhalter", PLACEHOLDER_RE), ("debug-ausgabe", DEBUG_RE)):
                if pattern.search(text):
                    hints.append({"kind": kind, "path": path, "line": line, "text": text.strip()[:200]})
    return hints + _log_hints(worktree)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _cmd_generate(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    try:
        text = plan_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Plan nicht lesbar: {exc}", file=sys.stderr)
        return 1
    try:
        doc = parse_plan(text)
    except PlanParseError as exc:
        print(f"Plan nicht parsbar: {exc}", file=sys.stderr)
        return 1

    wanted = None
    if args.tasks:
        wanted = {int(x) for x in args.tasks.split(",")}
        if not any(t.id in wanted for t in doc.tasks):
            print("Keine der angegebenen Task-IDs im Plan gefunden.", file=sys.stderr)
            return 1

    result = write_tasks(doc, str(plan_path), Path(args.out_dir), wanted)
    gate: GateResult = result["gate"]
    print(f"{len(result['task_files'])} Task(s) verarbeitet -> {args.out_dir}")
    print(f"Gate-Urteil: {gate.verdict}")
    print(gate.reasoning)
    if gate.parallel_group:
        print(f"Parallel-Gruppe: Tasks {gate.parallel_group}")
    for tid in result["task_files"]:
        print(f"Task {tid}: {result['models'][tid][0]} ({result['models'][tid][1]}); "
              f"Code-Regeln: {result['rules'][tid]}")
    for cp in result["checkpoints"]:
        print(f"Prüfpunkt {cp['kind']} {cp['task'] if cp['task'] is not None else '-'} [{cp['profile']}]: "
              + "; ".join(cp["reasons"]))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    task_file = Path(args.task_file)
    try:
        block = parse_task_machine_block(task_file.read_text(encoding="utf-8"))
    except (OSError, PlanParseError, json.JSONDecodeError) as exc:
        print(f"Task-Datei nicht lesbar: {exc}", file=sys.stderr)
        return 1

    worktree = Path(args.worktree)
    allowlist = block["allowlist"]
    # `kind` fehlt in Task-Dateien vor Spec 16 — dann gilt `fn`, wie bisher.
    produces = [(p.get("kind", "fn"), p["name"], p["arity"]) for p in block["produces"]]

    # Fix D1: Ohne --base wird die Allowlist-Prüfung nicht "bestanden", sondern
    # übersprungen — und ein übersprungenes Gate meldet nie stillschweigend
    # Erfolg (Spec 00 §3, Sichtbarkeits-Regel). `allowlist_checked=False` macht
    # das sichtbar; das Gesamtverdikt kann dann höchstens "unverified" sein,
    # nie "pass" — es sei denn, ein anderer Teil (Produces) ist bereits
    # eindeutig gescheitert, dann bleibt es ehrlich "fail".
    allowlist_checked = bool(args.base)
    violations = check_allowlist(worktree, args.base, allowlist) if allowlist_checked else []
    produce_results = check_produces(worktree, allowlist, produces)
    produces_ok = all(r["status"] == "present" for r in produce_results)
    consumer_results = check_consumers(worktree, allowlist, block.get("consumers"))
    consumers_broken = any(r["status"] in CONSUMER_BROKEN for r in consumer_results)
    consumers_unchecked = any(r["status"] == "unchecked" for r in consumer_results)
    hints = collect_hints(worktree, args.base)

    if violations or not produces_ok or consumers_broken:
        verdict = "fail"
    elif not allowlist_checked or consumers_unchecked:
        verdict = "unverified"
    else:
        verdict = "pass"
    ok = verdict == "pass"

    if allowlist_checked:
        print(f"Allowlist-Verstöße: {len(violations)}")
        for v in violations:
            print(f"  außerhalb der Allowlist: {v}")
    else:
        print("Allowlist-Prüfung: ÜBERSPRUNGEN (--base fehlt) — nicht geprüft, nicht bestanden")
    for r in produce_results:
        print(f"  {r['name']}: {r['status']} — {r['detail']}")
    for r in consumer_results:
        print(f"  Abnehmer Task {r['task'] if r['task'] is not None else '?'}, "
              f"{r['name'] or '-'}: {r['status']} — {r['detail']}")
    for h in hints:
        print(f"  Hinweis {h['kind']}: {h['path'] or '-'}{':' + str(h['line']) if h['line'] else ''} — {h['text']}")
    print(f"Verdikt: {verdict.upper()}")

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "_meta": {
                "skill": "subagent-dev",
                "schema": SCHEMA_VERSION,
                "generated": (
                    f"python skills/subagent-dev/scripts/plan_to_tasks.py verify "
                    f"--task-file {args.task_file} --worktree {args.worktree}"
                    + (f" --base {args.base}" if args.base else "")
                ),
            },
            "task_file": str(task_file),
            "worktree": str(worktree),
            "allowlist_checked": allowlist_checked,
            "allowlist_violations": violations,
            "produces": produce_results,
            "consumer_check": consumer_results,
            "hints": hints,
            "verdict": verdict,
            "ok": ok,
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Verify-Ergebnis geschrieben -> {out_path}")

    return 0 if ok else 1



# --------------------------------------------------------------------------
# checkpoint — Review-Stand zwischen den Merges (Spec 27)
# --------------------------------------------------------------------------

TASKS_DIR = Path(".skills") / "cache" / "tasks"
REVIEW_STATE_MISSING = "review-state fehlt — Basis unbekannt"


def _checkpoint_meta(repo: Path, command: str) -> dict:
    cmd = f"python skills/subagent-dev/scripts/plan_to_tasks.py checkpoint {command}"
    if str(repo) != ".":
        cmd += f" --repo {shlex.quote(str(repo))}"
    return {"skill": "subagent-dev", "schema": SCHEMA_VERSION, "generated": cmd}


def _read_json(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _rev(repo: Path, ref: str) -> str:
    """Jede Git-Ref als Commit-SHA — ein annotierter Tag zeigt auf seinen Commit."""
    return _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def changed_lines(repo: Path, since: str) -> tuple[int, list[str]]:
    """Hinzugefügte plus gelöschte Zeilen in `since..HEAD` und die Binärdateien darin
    (sie zählen 0). `.skills/` zählt nicht, damit das committete runlog keinen
    Prüfpunkt auslöst."""
    out = _git(repo, "diff", "--numstat", "-z", "--no-renames", f"{since}..HEAD", "--", ".", ":(exclude).skills")
    total, binary = 0, []
    for record in filter(None, out.split("\0")):
        added, deleted, path = record.split("\t", 2)
        if added == "-":
            binary.append(path)
        else:
            total += int(added) + int(deleted)
    return total, binary


def _checkpoint_after(cp: dict, tasks: list[dict]) -> int | None:
    """Die Task, nach deren Merge der Prüfpunkt fällig ist — aus der Plan-Reihenfolge in
    `gate.json`, nie als ID + 1: IDs können Lücken haben, und ein zusammengelegter
    Prüfpunkt heißt `after N` statt `before <nächste>`."""
    ids = [t["id"] for t in tasks]
    if cp["kind"] == "final":
        work = [t["id"] for t in tasks if not title_is(t["title"], "Verifikation")]
        return (work or ids or [None])[-1]
    if cp["kind"] == "before":
        i = ids.index(cp["task"]) if cp["task"] in ids else 0
        return ids[i - 1] if i > 0 else None
    return cp["task"]  # after; group: höchste ID der Gruppe


def checkpoint_init(repo: Path, base: str) -> dict:
    """Schreibt `review-state.json`: `base` und `last_reviewed` = aufgelöster SHA von `base`."""
    repo = Path(repo)
    sha = _rev(repo, base)
    gate = _read_json(repo / TASKS_DIR / "gate.json") or {}
    state = {
        "_meta": _checkpoint_meta(repo, f"init --base {shlex.quote(base)}"),
        "plan": gate.get("plan"), "base": sha, "last_reviewed": sha, "runs": [], "reviewed_tasks": [],
    }
    _write_json(repo / TASKS_DIR / "review-state.json", state)
    return state


def checkpoint_status(repo: Path, after_task: int, tests_red: bool) -> dict:
    """Ist nach dem Merge von Task `after_task` ein Prüfpunkt fällig (C1–C5)? Schreibt
    `checkpoint.json`. Ohne `review-state.json` ist er fällig, ohne Bereich (E7)."""
    repo = Path(repo)
    gate = _read_json(repo / TASKS_DIR / "gate.json")
    if gate is None:
        raise PlanParseError(f"{TASKS_DIR / 'gate.json'} fehlt — erst generate")
    state = _read_json(repo / TASKS_DIR / "review-state.json")
    order = gate.get("plan_order") or gate["tasks"]
    if after_task not in [t["id"] for t in order]:
        raise PlanParseError(f"Task {after_task} steht nicht im Plan von gate.json "
                             f"(bekannt: {', '.join(str(t['id']) for t in order)})")
    planned = [cp for cp in gate.get("checkpoints", []) if _checkpoint_after(cp, order) == after_task]
    reasons = [r for cp in planned for r in cp["reasons"]]
    profiles = [cp["profile"] for cp in planned]
    final = any(cp["kind"] == "final" for cp in planned)
    span, lines, binary, since_runs = None, None, [], []
    if state is None:
        reasons.append(REVIEW_STATE_MISSING)
        profiles.append("checkpoint")
    else:
        last, head = _rev(repo, state["last_reviewed"]), _rev(repo, "HEAD")
        lines, binary = changed_lines(repo, last)
        if lines >= SIZE_TRIGGER_LINES:
            reasons.append(f"C5: {lines} geänderte Zeilen seit {last[:12]} (ab {SIZE_TRIGGER_LINES})")
            profiles.append("checkpoint")
        span = f"{_rev(repo, state['base']) if final else last}..{head}"
        since_runs = list(state["runs"]) if final else []
    if tests_red:
        reasons.append("C5: Gesamttests rot nach dem Merge")
        profiles.append("checkpoint")
    payload = {
        "_meta": _checkpoint_meta(repo, f"status --after-task {after_task}" + (" --tests-red" if tests_red else "")),
        "due": bool(reasons), "reasons": reasons, "range": span, "changed_lines": lines,
        "binary_files": binary, "profile": max(profiles, key=PROFILES.index) if profiles else None,
        "since_runs": since_runs,
        # An `group` und `final` folgt ein zweiter Lauf mit Fokus `quality` (Spec 30, Teil E).
        "quality_due": any(cp["kind"] in QUALITY_KINDS for cp in planned),
    }
    _write_json(repo / TASKS_DIR / "checkpoint.json", payload)
    return payload


def checkpoint_mark(repo: Path, commit: str, run: str, tasks: list[int]) -> dict:
    """Nach Review und Nachprüfung: `last_reviewed` = aufgelöster `commit`, Lauf-ID an
    `runs` (`none` hängt nichts an), `tasks` an `reviewed_tasks`."""
    repo = Path(repo)
    path = repo / TASKS_DIR / "review-state.json"
    state = _read_json(path)
    if state is None:
        raise PlanParseError(f"{path} fehlt — erst checkpoint init")
    state["last_reviewed"] = _rev(repo, commit)
    if run != "none":
        state["runs"].append(run)
    for tid in tasks:
        if tid not in state["reviewed_tasks"]:
            state["reviewed_tasks"].append(tid)
    _write_json(path, state)
    return state


def _cmd_checkpoint(args: argparse.Namespace) -> int:
    try:
        if args.action == "init":
            state = checkpoint_init(args.repo, args.base)
            print(f"review-state.json: base = last_reviewed = {state['base']}")
        elif args.action == "status":
            cp = checkpoint_status(args.repo, args.after_task, args.tests_red)
            print(f"Prüfpunkt nach Task {args.after_task}: {'FÄLLIG' if cp['due'] else 'nicht fällig'}"
                  + (f" [{cp['profile']}]" if cp["due"] else ""))
            for reason in cp["reasons"]:
                print(f"  {reason}")
            print(f"Bereich: {cp['range'] or '-'}; geänderte Zeilen: {cp['changed_lines']}")
        else:
            tasks = [int(x) for x in args.tasks.split(",") if x.strip()]
            state = checkpoint_mark(args.repo, args.commit, args.run, tasks)
            print(f"last_reviewed = {state['last_reviewed']}; Läufe: {len(state['runs'])}")
    except (PlanParseError, ValueError, KeyError) as exc:  # ValueError: auch int() und JSON
        reason = f"Schlüssel {exc} fehlt in gate.json/review-state.json" if isinstance(exc, KeyError) else exc
        print(f"checkpoint {args.action}: {reason}", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------
# fix-task — Funde eines Prüfpunkts als Task-Datei (Spec 27, Fix-Pfad)
# --------------------------------------------------------------------------

FIX_STATUSES = ("bestätigt", "plausibel")
FIX_REFUTED = "widerlegt"   # `verdict` eines Funds in findings.json von deep-review (Spec 28): fällt weg
FIX_TASK_NAME = "fix-task.md"
FIX_RULES_NAME = "rules-fix-task.md"
QUALITY_KINDS = ("group", "final")   # Prüfpunkte, an denen `checkpoint status` `quality_due` meldet
FIX_NAME = "Fix-Funde"   # `description` des Dispatchs der Fix-Task; der Hook liest dafür ihren Maschinenblock
FIX_LINE_RE = re.compile(r"\s*[Ll]?(\d+)(?:\s*(?:-|–|bis)\s*[Ll]?(\d+))?\s*")  # wie LINE_TEXT_RE in review_kit.py
FIX_DRIVE_RE = re.compile(r"[A-Za-z]:(/|$)")   # `C:/…`, `C:` — `a:notes.md` ist ein Dateiname


def _loc(path: str, lines: object) -> str:
    """`pfad:zeilen` für das Kriterium; ohne Zeile (null oder leer) nur der Pfad. 0 bleibt stehen."""
    return f"{path}:{lines}" if lines not in (None, "") else path


def _clean_line(value: object, where: str, key: str = "line", free: bool = False):
    """`line` eines Funds in fester Form wie `_clean_line` in review_kit.py: eine Zahl ≥ 0, ein
    Bereich `"a-b"` (`12-14`, `12 - 14`, `L12-L14`, `12 bis 14`, Halbgeviertstrich; vertauschte
    Enden werden sortiert, `12-12` ist 12) oder None (null, leerer Text). Mit `free` (die alten
    Formen verdicts.jsonl und /code-review-Liste) bleibt ein Text, der sich so nicht lesen lässt
    (`12, 14`), unverändert stehen wie vor Spec 26; in findings.json von merge ist er schon
    normalisiert. Alles andere ist ein PlanParseError mit `where`."""
    if isinstance(value, bool) or not (value is None or isinstance(value, (int, str))):
        raise PlanParseError(f"{where}: {key} muss eine ganze Zahl, ein Text oder null sein ({value!r})")
    if isinstance(value, int):
        if value < 0:
            raise PlanParseError(f"{where}: {key} {value} ist negativ")
        return value
    if value is None or not value.strip():
        return None
    match = FIX_LINE_RE.fullmatch(value)
    if not match:
        if free:
            return value
        raise PlanParseError(f"{where}: {key} {value!r} ist keine Zeilenangabe (erwartet eine Zahl oder "
                             "einen Bereich wie 12-14, L12-L14 oder 12 bis 14)")
    first, last = sorted((int(match[1]), int(match[2] or match[1])))
    return first if first == last else f"{first}-{last}"


def _fix_root() -> Path:
    """Wurzel, gegen die fix-task Pfade prüft: `git rev-parse --show-toplevel` vom
    Arbeitsverzeichnis aus; ohne Git-Repo (oder ohne git) das Arbeitsverzeichnis."""
    try:
        done = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return Path.cwd()
    top = done.stdout.rstrip("\r\n")
    return Path(top) if done.returncode == 0 and top else Path.cwd()


def _inside(root: Path, text: str) -> str | None:
    """Ein absoluter Pfad relativ zu `root` als POSIX-Pfad (`..` aufgelöst, auch über die
    aufgelösten Symlinks beider Seiten wie `_shown_path` in review_kit.py) oder None, wenn er
    außerhalb liegt."""
    path = Path(os.path.abspath(text))
    for mine, base in ((path, Path(os.path.abspath(root))), (path.resolve(), Path(root).resolve())):
        try:
            return mine.relative_to(base).as_posix()
        except ValueError:
            continue
    return None


def _repo_path(value: object, where: str, root: Path) -> str:
    """Ein Repo-relativer POSIX-Pfad einer Datei oder PlanParseError. `\\` wird `/`, `./` und
    doppelte `/` fallen weg (`./src/a.py` und `src/a.py` sind ein Eintrag), ein absoluter Pfad
    in `root` wird relativ wie `_finding_path` in review_kit.py. Abgelehnt: leer, `.`, ein
    absoluter Pfad außerhalb von `root` (auch `C:/…` und `C:` außerhalb von Windows), `..`, die
    Glob-Zeichen `*` und `?` (`[` und `]` stehen in echten Dateinamen wie `app/[id]/page.tsx`)
    und ein Pfad, der unter `root` ein Verzeichnis ist — eine Allowlist nennt Dateien, keinen
    Teilbaum. Ein Symlink auf ein Verzeichnis und ein Submodul (mit `.git`) sind für git ein
    Eintrag wie eine Datei und bleiben erlaubt."""
    if not isinstance(value, str) or not value.strip():
        raise PlanParseError(f"{where} ist kein nicht-leerer Text ({value!r})")
    text = value.strip().replace("\\", "/")
    pure = PurePosixPath(text)
    if pure.is_absolute() or os.path.isabs(text) or FIX_DRIVE_RE.match(text):
        inner = _inside(root, text) if pure.is_absolute() or os.path.isabs(text) else None
        if inner is None:
            raise PlanParseError(f"{where} liegt nicht im Repo ({value!r}, Wurzel {root})")
        pure = PurePosixPath(inner)
    if not pure.parts:
        raise PlanParseError(f"{where} ist leer oder `.` ({value!r}), erwartet eine Datei im Repo")
    if ".." in pure.parts:
        raise PlanParseError(f"{where} enthält `..` ({value!r}), erwartet ein Pfad im Repo")
    if any(c in text for c in "*?"):
        raise PlanParseError(f"{where} enthält Glob-Zeichen ({value!r}), erwartet eine Datei, kein Muster")
    path = pure.as_posix()
    full = root / path
    if text.endswith("/") or (full.is_dir() and not full.is_symlink() and not (full / ".git").exists()):
        raise PlanParseError(f"{where} ist ein Verzeichnis ({value!r}), erwartet eine Datei")
    return path


def _split_line(path: str, line: object, where: str, root: Path) -> tuple[str, object]:
    """(Pfad, Zeile) eines Funds aus dem geprüften Repo-Pfad und der schon gelesenen Zeile.
    Endet der Pfad auf `:<zeile>` (`a.py:12`, `a.py:L3-L5`) und gibt es ihn so nicht unter
    `root`, wird getrennt, wenn die Zeile leer ist und die Datei davor existiert; sonst ist es
    ein PlanParseError, damit `a.py:12` nie als Datei in die Allowlist kommt."""
    head, sep, tail = path.rpartition(":")
    if not sep or not head or not FIX_LINE_RE.fullmatch(tail) or os.path.lexists(root / path):
        return path, line
    if line is None and (root / head).is_file():
        return head, _clean_line(tail, where)
    why = (f"`line` ist schon {line!r}" if line is not None
           else f"{head!r} gibt es unter {root} nicht als Datei")
    raise PlanParseError(f"{where} endet auf eine Zeilenangabe `:{tail}` ({path!r}) — {why}; "
                         "Datei und Zeile getrennt angeben")


def _checked_finding(n: int, f: object, root: Path, free: bool) -> dict:
    """Ein Eintrag der /code-review-Liste oder von `findings`: Objekt mit `file` (Repo-Pfad),
    `summary` (Text, null oder fehlt), `failure_scenario` (Text, null oder fehlt; einer der
    beiden ist ein Text), `line` (Zahl, Text oder null; `free` siehe `_clean_line`) und
    optional `sources` (Liste von Objekten mit `line`, `summary`, `failure_scenario`)."""
    where = f"Fund {n}"
    if not isinstance(f, dict):
        raise PlanParseError(f"{where}: ist kein Objekt ({f!r})")
    path = _repo_path(f.get("file"), f"{where}: `file`", root)
    for key in ("summary", "failure_scenario"):
        if not isinstance(f.get(key), (str, type(None))):
            raise PlanParseError(f"{where}: `{key}` ist weder Text noch null ({f.get(key)!r})")
    if not any(isinstance(f.get(key), str) and f[key].strip() for key in ("summary", "failure_scenario")):
        raise PlanParseError(f"{where}: weder `summary` noch `failure_scenario` ist ein Text")
    path, line = _split_line(path, _clean_line(f.get("line"), where, free=free), f"{where}: `file`", root)
    sources = f.get("sources")
    if sources is None:
        sources = []
    if not isinstance(sources, list):
        raise PlanParseError(f"{where}: `sources` ist keine Liste ({sources!r})")
    cleaned = []
    for m, src in enumerate(sources, 1):
        if not isinstance(src, dict):
            raise PlanParseError(f"{where}: Quelle {m} ist kein Objekt ({src!r})")
        src_line = _clean_line(src.get("line"), f"{where}: Quelle {m}", free=free)
        for key in ("summary", "failure_scenario"):
            if not isinstance(src.get(key), (str, type(None))):
                raise PlanParseError(f"{where}: Quelle {m}: `{key}` ist weder Text noch null ({src.get(key)!r})")
        cleaned.append({**src, "line": src_line})
    return {**f, "file": path, "line": line, "sources": cleaned}


def _line_span(line: object) -> tuple[int, int] | None:
    if isinstance(line, int) and not isinstance(line, bool):
        return line, line
    match = FIX_LINE_RE.fullmatch(line) if isinstance(line, str) else None
    if match:
        first, last = int(match[1]), int(match[2] or match[1])
        return min(first, last), max(first, last)
    return None


def _pair(line: object, summary: object, scenario: object) -> str:
    """Eine Quelle als `<line>: <summary>; <failure_scenario>`; fehlende Teile entfallen."""
    text = "; ".join(x for x in (summary, scenario) if x)
    if line in (None, ""):
        return text
    return f"{line}: {text}" if text else str(line)


def _list_findings(items: list, root: Path, free: bool, numbers: list | None = None) -> list[dict]:
    """Funde aus einer Liste mit `file`, `line`, `summary`, `failure_scenario` (geprüft von
    `_checked_finding`). `line` ist eine Zahl, ein Text `a-b` oder null. Hat ein Fund
    `sources` (vereinigter Fund von `review_kit.py merge`), steht je verschiedener Quelle ein
    Paar `<line>: <summary>; <failure_scenario>` (gleiche Quellen aus mehreren Paketen einmal),
    und das Kriterium nennt die Spanne aller Quellzeilen; sonst `summary; failure_scenario`
    wie bei der /code-review-Liste. `packets` und `reused_from` bleiben unbeachtet. `numbers`:
    die Nummer je Eintrag (Standard 1, 2, …) — so behält ein Fund nach dem Weglassen widerlegter
    seine Nummer aus findings.json."""
    out = []
    for i, raw in zip(numbers or range(1, len(items) + 1), items):
        f = _checked_finding(i, raw, root, free)
        lines = f.get("line")
        reason = "; ".join(x for x in (f.get("summary"), f.get("failure_scenario")) if x)
        if f["sources"]:
            spans = [s for s in (_line_span(src.get("line")) for src in f["sources"]) if s]
            if spans:
                first, last = min(s[0] for s in spans), max(s[1] for s in spans)
                lines = first if first == last else f"{first}-{last}"
            pairs = dict.fromkeys(_pair(s.get("line"), s.get("summary"), s.get("failure_scenario"))
                                  for s in f["sources"])
            reason = "\n".join(f"- {p}" for p in pairs if p) or reason
        out.append({"id": f"F{i}", "path": f["file"], "lines": lines, "related": [], "reason": reason})
    return out


class NoFindings(PlanParseError):
    """Die Datei ist lesbar, trägt aber keinen Fund, der zu beheben wäre (leer, alle widerlegt)."""


def _deep_review_findings(path: Path, whole: dict, root: Path) -> list[dict]:
    """`findings.json` von `review_kit.py merge`: `_meta.skill` ist `deep-review`, und `_meta`
    hat kein `packet` — das trägt nur `results/<id>.json`, das Ergebnis eines Pakets. Ein
    Objekt nur mit `_meta` ist ein findings.json ohne Funde."""
    meta = whole.get("_meta")
    if not isinstance(meta, dict):
        raise PlanParseError(f"{path}: `_meta` fehlt oder ist kein Objekt — kein findings.json von deep-review")
    if meta.get("skill") != "deep-review":
        raise PlanParseError(f"{path}: `_meta.skill` ist {meta.get('skill')!r}, nicht 'deep-review' — "
                             "kein findings.json von deep-review")
    if "packet" in meta:
        raise PlanParseError(f"{path}: ist ein Paket-Ergebnis, nicht findings.json (`_meta.packet` = "
                             f"{meta['packet']!r}); erst `review_kit.py merge --run <lauf>`, dann dessen findings.json")
    return _findings_list(path, whole, "findings.json", root, free=False, skip_refuted=True)


def _is_refuted(item: object) -> bool:
    return isinstance(item, dict) and item.get("verdict") == FIX_REFUTED


def _refuted_count(path: Path) -> int:
    """Die Zahl der Funde mit `verdict` widerlegt in einer findings.json von deep-review; 0 für
    alles andere (auch unlesbar — `_read_findings` hat es dann schon gemeldet)."""
    try:
        whole = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return 0
    meta = whole.get("_meta") if isinstance(whole, dict) else None
    items = whole.get("findings") if isinstance(whole, dict) else None
    if not (isinstance(meta, dict) and meta.get("skill") == "deep-review" and "packet" not in meta
            and isinstance(items, list)):
        return 0
    return sum(map(_is_refuted, items))


def _findings_list(path: Path, whole: dict, what: str, root: Path, free: bool,
                   skip_refuted: bool = False) -> list[dict]:
    """Die Liste unter `findings` eines Objekts (fehlt sie, gibt es keine Funde); `what` nennt
    das Format in der Meldung „ohne Funde“. Mit `skip_refuted` (findings.json von deep-review)
    fallen Funde mit `verdict` widerlegt weg; `bestätigt`, `unklar` und Funde ohne Urteil
    bleiben, mit ihrer Nummer in der Liste. Sind alle widerlegt, gibt es nichts zu beheben."""
    items = whole.get("findings", [])
    if not isinstance(items, list):
        raise PlanParseError(f"{path}: `findings` ist keine Liste")
    if not items:
        raise NoFindings(f"{path}: {what} ohne Funde")
    numbers = [n for n, item in enumerate(items, 1) if not (skip_refuted and _is_refuted(item))]
    if not numbers:
        raise NoFindings(f"{path}: alle {len(items)} Funde sind {FIX_REFUTED} — nichts zu beheben")
    return _list_findings([items[n - 1] for n in numbers], root, free, numbers)


def _verdict_findings(path: Path, rows: list[tuple[int, object]], root: Path) -> list[dict]:
    """Zeilen von `verdicts.jsonl` als `(Dateizeile, Zeile)`: ohne die `_meta`-Zeile, nur Status
    `bestätigt`/`plausibel`. Jede davon braucht `id` (nicht leerer Text oder ganze Zahl wie vor
    Spec 26), `path` und `related` (Repo-Pfade), `reason` (Text oder null, sonst leer) und
    `lines` (`_clean_line` mit `free`: Freitext bleibt stehen); jede Meldung nennt die Zeile
    über ihre Dateizeile und, wenn lesbar, über die id."""
    if not all(isinstance(r, dict) for _, r in rows):
        raise PlanParseError(f"{path}: Format nicht erkannt — verdicts.jsonl braucht je Zeile ein Objekt")
    kept = [(n, r) for n, r in rows if "_meta" not in r and r.get("status") in FIX_STATUSES]
    if not kept:
        raise NoFindings(f"{path}: keine Funde mit Status {'/'.join(FIX_STATUSES)}")
    out = []
    for lineno, r in kept:
        fid = r.get("id")
        if fid is None or (isinstance(fid, str) and not fid.strip()):
            raise PlanParseError(f"Zeile {lineno}: id fehlt")
        if isinstance(fid, bool) or not isinstance(fid, (str, int)):
            raise PlanParseError(f"Zeile {lineno}: id ist weder ein nicht-leerer Text noch eine ganze Zahl ({fid!r})")
        fid = str(fid).strip()
        where = f"{fid} (Zeile {lineno})"
        reason = r.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise PlanParseError(f"{where}: `reason` ist weder Text noch null ({reason!r})")
        related = r.get("related") or []
        if not isinstance(related, list):
            raise PlanParseError(f"{where}: `related` ist keine Liste ({related!r})")
        file = _repo_path(r.get("path"), f"{where}: `path`", root)
        file, lines = _split_line(file, _clean_line(r.get("lines"), where, "lines", free=True),
                                  f"{where}: `path`", root)
        out.append({**r, "id": fid, "reason": reason or "", "path": file, "lines": lines,
                    "related": [_split_line(_repo_path(p, f"{where}: `related`", root), None,
                                            f"{where}: `related`", root)[0] for p in related]})
    return out


def _read_findings(path: Path) -> list[dict]:
    """Funde aus `findings.json` von `review_kit.py merge` (Spec 26: Objekt mit `_meta` und
    `findings`; jeder Fund zählt), aus `verdicts.jsonl` (Spec 26: `_meta` in Zeile 1, Status
    je Fund; nur `bestätigt` und `plausibel` zählen) oder aus der JSON-Liste von
    `/code-review` (`file`, `line`, `summary`; ohne Status gilt jeder übernommene Fund).
    Ein `json.loads` über die ganze Datei (BOM erlaubt) entscheidet: Liste, Objekt mit
    `findings` oder nur mit `_meta` (mit `_meta.skill` deep-review ein findings.json ohne Funde,
    sonst die `_meta`-Zeile einer verdicts.jsonl ohne Funde), eine einzelne Verdikt-Zeile;
    nur wenn es scheitert, gilt die Datei als jsonl. Pfade gelten ab `_fix_root`. Jede
    Meldung nennt das Format, an dem sie scheitert."""
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        raise PlanParseError(f"{path}: Datei ist leer")
    root = _fix_root()
    try:
        whole = json.loads(text)
    except json.JSONDecodeError:
        try:
            rows = [(n, json.loads(line)) for n, line in enumerate(text.split("\n"), 1) if line.strip()]
        except json.JSONDecodeError as exc:
            raise PlanParseError(f"{path}: Format nicht erkannt — weder JSON noch verdicts.jsonl ({exc})") from None
        return _verdict_findings(path, rows, root)
    if isinstance(whole, list):
        if not whole:
            raise NoFindings(f"{path}: /code-review-Liste ohne Funde")
        return _list_findings(whole, root, free=True)
    meta_only = isinstance(whole, dict) and set(whole) == {"_meta"}
    if meta_only and not (isinstance(whole["_meta"], dict) and whole["_meta"].get("skill") == "deep-review"):
        return _verdict_findings(path, [(1, whole)], root)  # nur die `_meta`-Zeile einer verdicts.jsonl
    if isinstance(whole, dict) and ("findings" in whole or meta_only):
        if "_meta" not in whole:  # wie die /code-review-Liste, nur in `findings` verpackt
            return _findings_list(path, whole, "`findings`", root, free=True)
        return _deep_review_findings(path, whole, root)
    if isinstance(whole, dict) and "status" in whole:
        first = next(n for n, line in enumerate(text.split("\n"), 1) if line.strip())
        return _verdict_findings(path, [(first, whole)], root)  # verdicts.jsonl mit einer Zeile
    keys = ", ".join(map(str, whole)) if isinstance(whole, dict) else type(whole).__name__
    raise PlanParseError(f"{path}: Format nicht erkannt ({keys}) — erwartet findings.json von deep-review "
                         "(Objekt mit `_meta` und `findings`), verdicts.jsonl oder eine /code-review-Liste")


TRIAGE_SCRIPT = Path(__file__).resolve().parent / "triage.py"
TRIAGE_NAME = "triage.json"
TRIAGE_UNAVAILABLE = "ungeprüft — Triage nicht verfügbar"
LEDGER_RELATIVE = Path(".skills") / "subagent-dev" / "findings.jsonl"
NO_PLAN = "(ohne Plan)"


class TriageUnavailable(RuntimeError):
    """`triage.py` fehlt neben diesem Skript: Ohne Einordnung entsteht keine Fix-Task."""


def _load_triage():
    """Das Geschwister-Modul `triage.py`, über seinen Pfad geladen."""
    if not TRIAGE_SCRIPT.is_file():
        raise TriageUnavailable(f"{TRIAGE_UNAVAILABLE} ({TRIAGE_SCRIPT.name} fehlt)")
    spec = importlib.util.spec_from_file_location("subagent_dev_triage", TRIAGE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ledger_path(out_dir: Path) -> Path:
    """Die Befundliste des Plans. Liegt `out_dir` unter `.skills/cache/tasks`, ist es
    `.skills/subagent-dev/findings.jsonl` desselben Repos, sonst eine Datei in `out_dir`."""
    resolved = out_dir.resolve()
    if resolved.parts[-3:] == TASKS_DIR.parts:
        return resolved.parents[2] / LEDGER_RELATIVE
    return out_dir / LEDGER_RELATIVE.name


def triage_numbers(verdicts_path: Path | str) -> list[tuple[int, dict, dict | None]]:
    """Je Fund `(Nummer, Fund für die Triage, Fund für die Fix-Task oder None)`.

    Aus `findings.json` von deep-review und aus der Liste von `/code-review` zählt jeder
    Eintrag mit seiner Nummer in der Datei, auch ein widerlegter (er hat keinen Fund für
    die Fix-Task). Aus `verdicts.jsonl` zählen die Zeilen mit Status aus `FIX_STATUSES`,
    mit ihrer Nummer unter allen Fund-Zeilen der Datei (ohne `_meta`); sie tragen keine
    Felder für die Einordnung.
    """
    verdicts_path = Path(verdicts_path)
    cleaned = _read_findings(verdicts_path)  # nie leer: jedes Format meldet „ohne Funde“ selbst
    text = verdicts_path.read_text(encoding="utf-8-sig")
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    items = whole if isinstance(whole, list) else whole.get("findings") if isinstance(whole, dict) else None
    if isinstance(items, list):
        by_id = {f["id"]: f for f in cleaned}
        return [(n, item, by_id.get(f"F{n}")) for n, item in enumerate(items, 1) if isinstance(item, dict)]
    # `_read_findings` hat jede Zeile schon als Objekt gelesen; seine Auswahl ist dieselbe.
    rows = [whole] if isinstance(whole, dict) else [json.loads(line) for line in text.split("\n") if line.strip()]
    numbers = [n for n, row in enumerate((row for row in rows if "_meta" not in row), 1)
               if row.get("status") in FIX_STATUSES]
    return [(n, {"file": f["path"], "line": f["lines"], "summary": f["reason"] or f["id"]}, f)
            for n, f in zip(numbers, cleaned)]


def _triage_run_id(verdicts_path: Path) -> str | None:
    try:
        whole = json.loads(verdicts_path.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None
    meta = whole.get("_meta") if isinstance(whole, dict) else None
    return meta.get("run") if isinstance(meta, dict) and isinstance(meta.get("run"), str) else None


def _remove_fix_task(out_dir: Path) -> None:
    for name in (FIX_TASK_NAME, FIX_RULES_NAME):
        (out_dir / name).unlink(missing_ok=True)


def _fix_criterion(triage, row: dict, raw: dict, finding: dict) -> str:
    """Der Akzeptanzsatz eines Funds in der Fix-Task, je Klasse und Art."""
    where = f"Fund {finding['id']} ({_loc(finding['path'], finding.get('lines'))})"
    if row["class"] == triage.PROOF_FIRST:
        return (f"Beleg zuerst — {where}: ein Versuch für einen roten Test; gelingt er, beheben, "
                "sonst nichts ändern und vorlegen")
    suffix = " — vom Nutzer freigegeben" if row["rule"] == 2 else ""
    if raw.get("kind") == "regelverstoss":
        rule = f" (Regel {raw['rule']})" if raw.get("rule") else ""
        return f"Jetzt beheben — {where}: behoben{rule}, mit Test nur, wenn die Regel Verhalten betrifft{suffix}"
    return f"Jetzt beheben — {where}: roter Test, dann behoben{suffix}"


def _entry_covers(entry: str, path: str) -> bool:
    """Derselbe Pfad, oder `path` liegt unter dem Ordner bzw. Muster `entry`. Enger als
    `_paths_overlap`: Ein Suffix-Treffer (`pkg/util.py` zu `util.py`) gibt keine Schreibrechte."""
    parts = _normalize_parts(entry)
    if any(c in seg for seg in parts for c in GLOB_CHARS):
        parts = _glob_root(parts)
    return bool(parts) and _normalize_parts(path)[:len(parts)] == parts


def _affected_test_files(gate: dict, paths: list[str]) -> list[str]:
    """Testdateien der Tasks aus `gate.json`, deren Dateien die Funde berühren: Ohne sie ist
    der verlangte rote Test nicht schreibbar. Einträge, die `_repo_path` ablehnt (Ordner,
    Muster), bleiben draußen — eine Allowlist nennt Dateien."""
    found, root = [], _fix_root()
    for task in gate.get("tasks", []):
        files = task.get("files", [])
        if not any(_entry_covers(own, p) for own in files for p in paths):
            continue
        for entry in filter(_is_test_path, files):
            try:
                found.append(_repo_path(entry, "gate.json: `files`", root))
            except PlanParseError:
                continue
    return [f for f in dict.fromkeys(found) if f not in paths]


def fix_task_from_verdicts(verdicts_path: Path | str, out_dir: Path | str, accept=(), decline=()) -> Path:
    """Ordnet die Funde aus `findings.json` (deep-review), `verdicts.jsonl` oder der
    `/code-review`-Liste ein (`triage.py`, Spec 30 Teil D), schreibt `triage.json` und, wenn
    es Funde der Klassen „jetzt beheben“ oder „Beleg zuerst“ gibt, `fix-task.md` nach `out_dir`.

    Allowlist aus `path` und `related` dieser Funde und den Testdateien der betroffenen Tasks,
    Akzeptanz je Fund nach Klasse, Modell das
    höchste der Tasks aus `gate.json`, deren Dateien die Funde berühren (sonst `opus`).
    `accept` und `decline` sind Nummern von Funden; sie gelten ab diesem Aufruf für die `id`.
    Ohne Fund für die Fix-Task ist das ein `PlanParseError` mit der Zahl je Klasse;
    `triage.json` steht dann trotzdem. Dann, ohne Fund in der Datei und ohne `triage.py`
    entfallen `fix-task.md` und `rules-fix-task.md` einer früheren Runde: Sie passen nicht
    mehr zur Einordnung. In den beiden letzten Fällen läuft keine Triage, und auch ihre
    `triage.json` mit dem alten `run` entfällt.
    """
    verdicts_path, out_dir = Path(verdicts_path), Path(out_dir)
    try:
        numbered = triage_numbers(verdicts_path)
        triage = _load_triage()
    except (NoFindings, TriageUnavailable):
        _remove_fix_task(out_dir)
        (out_dir / TRIAGE_NAME).unlink(missing_ok=True)
        raise
    gate = _read_json(out_dir / "gate.json") or {}
    plan_name = gate.get("plan") if isinstance(gate.get("plan"), str) else NO_PLAN
    command = f"python skills/subagent-dev/scripts/plan_to_tasks.py fix-task --verdicts {shlex.quote(str(verdicts_path))}"
    for flag, numbers in (("accept", accept), ("decline", decline)):
        if numbers:
            command += f" --{flag} {','.join(map(str, numbers))}"
    try:
        result = triage.run_triage([(n, raw) for n, raw, _ in numbered], plan=plan_name,
                                   run=_triage_run_id(verdicts_path), ledger_path=_ledger_path(out_dir),
                                   accept=accept, decline=decline)
    except triage.TriageError as exc:
        raise PlanParseError(str(exc)) from None
    _write_json(out_dir / TRIAGE_NAME, {"_meta": {"skill": "subagent-dev", "schema": SCHEMA_VERSION, "generated": command},
                                        **result})
    rows = {row["number"]: row for row in result["findings"]}
    chosen = [(rows[n], raw, finding) for n, raw, finding in numbered
              if finding is not None and n in result["fix_task"]]
    summary = triage.summary_line(result["counts"])
    if not chosen:
        _remove_fix_task(out_dir)
        raise PlanParseError(f"keine Fix-Task — kein Fund der Klassen „{triage.FIX_NOW}“ oder „{triage.PROOF_FIRST}“ "
                             f"({summary}); Einordnung in {out_dir / TRIAGE_NAME}")
    # „jetzt beheben“ vor „Beleg zuerst“, je Klasse in der Reihenfolge der Funde.
    chosen.sort(key=lambda entry: triage.FIX_CLASSES.index(entry[0]["class"]))
    findings = [finding for _, _, finding in chosen]
    paths = list(dict.fromkeys(p for f in findings for p in [f["path"], *f.get("related", [])]))
    hit = [t["model"] for t in gate.get("tasks", [])
           if t.get("model") in MODELS and any(_paths_overlap(f, p) for f in t.get("files", []) for p in paths)]
    # MODELS steht stärkstes Modell zuerst — min ist das höchste.
    model = (min(hit, key=MODELS.index), "höchstes Modell der betroffenen Tasks") if hit else ("opus", "keine betroffene Task in gate.json")
    # Erst nach der Modellwahl: Eine geteilte Testdatei hebt das Modell nicht an.
    paths += _affected_test_files(gate, paths)
    task = PlanTask(
        id=0, title="Funde des Prüfpunkts beheben", files=[FileRef(raw=p, path=p) for p in paths],
        files_unknown=False, consumes="", produces="", interfaces_unknown=False, steps=[],
        step_texts=[(_fix_criterion(triage, row, raw, finding), finding.get("reason", ""))
                    for row, raw, finding in chosen],
    )
    constraints = (f"- Nur die Funde dieser Datei beheben; die übrigen stehen mit ihrer Klasse in {TRIAGE_NAME} "
                   f"({summary}).\n"
                   "- „Jetzt beheben“ bei einem Fehler: zuerst ein Test, der rot ist. „Beleg zuerst“: ein Versuch für "
                   "den roten Test; ohne ihn nichts ändern.\n"
                   "- Änderungen nur in der Allowlist.")
    refuted = _refuted_count(verdicts_path)
    if refuted:
        constraints += (f"\n- Weggelassen: {refuted} widerlegte {'Fund' if refuted == 1 else 'Funde'} "
                        f"(verdict {FIX_REFUTED} in findings.json); die Nummern der Funde bleiben die von findings.json.")
    doc = PlanDoc(global_constraints=constraints, tasks=[task])
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / FIX_TASK_NAME
    rules = rules_block(paths, out_dir / FIX_RULES_NAME)
    target.write_text(render_task_file(task, doc, str(verdicts_path), [], model, command, rules=rules, name=FIX_NAME),
                      encoding="utf-8")
    return target


def _numbers_arg(value: str | None, flag: str) -> list[int]:
    if not value:
        return []
    try:
        return [int(part) for part in value.split(",") if part.strip()]
    except ValueError:
        raise PlanParseError(f"--{flag} erwartet Nummern von Funden, durch Komma getrennt, nicht {value!r}") from None


class EscalateError(ValueError):
    """`escalate` kann das Modell nicht anheben (höchstes Modell, unbekannte Task, kein gate.json)."""


def escalate_task(tasks_dir: Path | str, task_id: int) -> tuple[str, str]:
    """Das nächsthöhere Modell für eine Task in `gate.json` und ihrer Task-Datei setzen;
    liefert `(alt, neu)`. So bleibt `gate.json` die eine Quelle für den Dispatch, und der
    Hook braucht keine Ausnahme für die Eskalation (Spec 30, Teil C). Geschrieben wird erst,
    wenn beide Dateien gelesen und geändert sind."""
    tasks_dir = Path(tasks_dir)
    gate_path = tasks_dir / "gate.json"
    try:
        gate = _read_json(gate_path)
    except (OSError, ValueError) as exc:
        raise EscalateError(f"{gate_path} nicht lesbar: {exc}") from exc
    if not isinstance(gate, dict) or not isinstance(gate.get("tasks"), list):
        raise EscalateError(f"{gate_path} fehlt oder hat keine Tasks — erst `generate <plan>`")
    entry = next((t for t in gate["tasks"] if isinstance(t, dict) and t.get("id") == task_id), None)
    if entry is None:
        raise EscalateError(f"Task {task_id} steht nicht in {gate_path} — erst `generate <plan>`")
    old = entry.get("model")
    if old not in MODELS:
        raise EscalateError(f"Task {task_id}: Modell {old!r} ist keines von {', '.join(MODELS)}")
    # MODELS steht stärkstes Modell zuerst.
    if MODELS.index(old) == 0:
        raise EscalateError(f"Task {task_id} läuft schon mit dem höchsten Modell ({old}) — nicht weiter anheben, vorlegen")
    new, reason = MODELS[MODELS.index(old) - 1], f"Eskalation nach {old}"
    # Der Titel aus gate.json bestimmt die Datei: Nach einem geänderten Titel liegt die alte
    # Task-Datei noch daneben, denn `generate` räumt sie nicht weg.
    title = entry.get("title")
    task_file = tasks_dir / f"task-{task_id}-{_slug(title)}.md" if isinstance(title, str) else None
    if task_file is None or not task_file.is_file():
        raise EscalateError(f"Task {task_id}: keine Task-Datei zum Titel {title!r} unter {tasks_dir} — erst `generate <plan>`")
    text = task_file.read_text(encoding="utf-8")
    try:
        block = parse_task_machine_block(text)
    except (PlanParseError, ValueError) as exc:
        raise EscalateError(f"{task_file}: Maschinenblock nicht lesbar: {exc}") from exc
    block["model"] = new
    block_json = json.dumps(block, indent=2, ensure_ascii=False)
    span = _machine_block_match(text)
    text = f"{text[:span.start()]}```json\n{block_json}\n```{text[span.end():]}"
    text = re.sub(r"^- Modell: `[^`]*` — .*$", lambda _: f"- Modell: `{new}` — {reason}", text, count=1, flags=re.MULTILINE)
    entry["model"], entry["model_reason"] = new, reason
    task_file.write_text(text, encoding="utf-8")
    _write_json(gate_path, gate)
    return old, new


def _cmd_escalate(args: argparse.Namespace) -> int:
    try:
        old, new = escalate_task(args.out_dir, args.task)
    except EscalateError as exc:
        print(f"escalate: {exc}", file=sys.stderr)
        return 1
    print(f"Task {args.task}: {old} → {new} (gate.json und Task-Datei)")
    return 0


def _cmd_fix_task(args: argparse.Namespace) -> int:
    try:
        target = fix_task_from_verdicts(args.verdicts, args.out_dir,
                                        accept=_numbers_arg(args.accept, "accept"),
                                        decline=_numbers_arg(args.decline, "decline"))
    except TriageUnavailable as exc:
        print(f"fix-task: {exc} — keine Fix-Task geschrieben", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError, PlanParseError, KeyError, json.JSONDecodeError) as exc:
        print(f"fix-task: {exc}", file=sys.stderr)
        return 1
    triage_path = Path(args.out_dir) / TRIAGE_NAME
    counts = (_read_json(triage_path) or {}).get("counts", {})
    print(f"Fix-Task geschrieben -> {target}")
    print(f"Triage: {', '.join(f'{n} {cls}' for cls, n in counts.items() if n)} -> {triage_path}")
    return 0


# --------------------------------------------------------------------------
# log — je Runde und je Prüfpunkt eine Zeile (Spec 27, runlog)
# --------------------------------------------------------------------------

RUNLOG_PATH = Path(".skills") / "subagent-dev" / "runlog.jsonl"
RUNLOG_KEYS = ("plan", "task", "checkpoint", "model", "reason", "verdicts",
               "subagent_tokens", "findings", "finding_task")


def append_log(path: Path | str, entry: dict) -> None:
    """Hängt eine Zeile mit festen Schlüsseln an; fehlende Felder sind `null`. `_meta`
    steht nur in Zeile 1, also nur, wenn die Datei neu ist."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if not path.exists() or path.stat().st_size == 0:
        cmd = "python skills/subagent-dev/scripts/plan_to_tasks.py log"
        lines.append(json.dumps({"_meta": {"skill": "subagent-dev", "schema": SCHEMA_VERSION, "generated": cmd}},
                                ensure_ascii=False))
    lines.append(json.dumps({k: entry.get(k) for k in RUNLOG_KEYS}, ensure_ascii=False))
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def _cmd_log(args: argparse.Namespace) -> int:
    append_log(args.repo / RUNLOG_PATH, {
        "plan": args.plan, "task": args.task, "checkpoint": args.checkpoint, "model": args.model,
        "reason": args.reason, "verdicts": args.verdict, "subagent_tokens": args.subagent_tokens,
        "findings": args.findings, "finding_task": args.finding_task})
    print(f"runlog: Zeile angehängt -> {args.repo / RUNLOG_PATH}")
    return 0


# --------------------------------------------------------------------------
# Lint — sagt, *warum* das Gate eine Task für unsicher hält (G2: meldet, blockiert nicht)
# --------------------------------------------------------------------------

PLACEHOLDER_RE = re.compile(r"\b(TBD|TODO|FIXME|XXX)\b|\?\?\?|<platzhalter>|<placeholder>", re.IGNORECASE)
SPEC_LINE_RE = re.compile(r"^\*\*Spec:\*\*\s*`([^`]+)`", re.MULTILINE)
KNOWN_FILE_VERBS = ("Create", "Modify", "Test", "Delete", "Rename")


@dataclass(frozen=True)
class LintFinding:
    task_id: int | None  # None = Plan-Ebene
    message: str

    def render(self) -> str:
        where = "Plan" if self.task_id is None else f"Task {self.task_id}"
        return f"{where}: {self.message}"


def _explain_files(block: str) -> list[str]:
    files_text = _section(block, "**Files:**", ("**Interfaces:**", "\n- [ ]", "\n- [x]", "\n- [X]"))
    if "**Files:**" not in block:
        return ["files_unknown: kein **Files:**-Block"]
    reasons: list[str] = []
    for line in BULLET_LINE_RE.findall(files_text):
        if FILE_LINE_RE.match(line) or RENAME_LINE_RE.match(line):
            continue
        reasons.append(
            f"files_unknown: Bullet-Zeile ohne bekanntes Verb {KNOWN_FILE_VERBS}: {line.strip()!r}"
        )
    if not BULLET_LINE_RE.findall(files_text):
        reasons.append("files_unknown: **Files:**-Block ohne Bullet-Zeilen")
    return reasons


def plan_kind(text: str) -> str | None:
    """`impl-plan`, `work-plan` oder None — aus der ersten nicht-leeren Zeile."""
    for line in text.splitlines():
        if line.strip():
            m = PLAN_HEADER_RE.match(line.strip())
            return m.group(1) if m else None
    return None


def check_header(text: str) -> str | None:
    """Befund, falls die erste nicht-leere Zeile keine Kopfzeile von impl-plan oder
    work-plan ist."""
    for line in text.splitlines():
        if line.strip():
            if PLAN_HEADER_RE.match(line.strip()):
                return None
            if line.strip().startswith("<!--"):
                return f"Kopfzeile fremd oder fehlerhaft: {line.strip()[:70]!r}"
            return "Kopfzeile fehlt (docs/artifact-header.md, skill: impl-plan oder work-plan)"
    return "Datei leer, keine Kopfzeile"


AUFTRAG_LINE_RE = re.compile(r"^\*\*Auftrag:\*\*\s*\S", re.MULTILINE)

# Schema 2 (Spec 30, Teil B): Die Drei stammt aus der Bewertung 4.3; gezählt werden
# `Create` und `Modify`, nicht `Test`.
HOTSPOT_MIN_TASKS = 3
MODULE_CUT_MIN_NEW_FILES = 2
PLAN_SCHEMA_RE = re.compile(r"\|\s*schema:\s*(\d+)\s*\|")
HOTSPOT_LINE_RE = re.compile(r"^[ \t]*-[ \t]*Hotspot:[ \t]*`([^`]+)`[ \t]*[—–-]+[ \t]*\S", re.MULTILINE)
TEST_PATH_RE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|(_test|\.test|\.spec)\.[^./]+$", re.IGNORECASE)
WRITE_VERBS = ("Create", "Modify")


def plan_schema(text: str) -> int | None:
    """Die Schemanummer aus der Kopfzeile; None ohne Kopfzeile von impl-plan oder work-plan."""
    for line in text.splitlines():
        if line.strip():
            if not PLAN_HEADER_RE.match(line.strip()):
                return None
            return int(PLAN_SCHEMA_RE.search(line).group(1))
    return None


def _is_test_path(path: str) -> bool:
    return bool(TEST_PATH_RE.search(path.replace("\\", "/")))


def _written_code_files(task: PlanTask, verbs: tuple[str, ...] = WRITE_VERBS) -> list[str]:
    """Code-Dateien, keine Tests und keine Ordner: Ein Ordner zählt nur für den Regelblock
    als Code (`is_code_file`), Hotspot und Modulschnitt sprechen von Dateien."""
    return [f.path for f in task.files if f.verb in verbs and is_code_file(f.path) and not _is_test_path(f.path)
            and not f.path.replace("\\", "/").endswith("/")]


def schema2_findings(text: str, doc: PlanDoc) -> list[LintFinding]:
    """Die Regeln, die nur für Pläne ab `schema: 2` gelten: Global Constraints,
    Hotspot, Modulschnitt, Name, Effort. Ältere Pläne linten wie bisher."""
    masked = _mask_fenced_blocks(text)
    findings: list[LintFinding] = []

    if not GC_HEADING_RE.search(masked):
        findings.append(LintFinding(None, "Global Constraints: Abschnitt `## Global Constraints` fehlt"))
    elif not doc.global_constraints.strip():
        findings.append(LintFinding(None, "Global Constraints: Abschnitt `## Global Constraints` ist leer"))

    has_cut = re.search(rf"^{re.escape(MODULE_SECTION)}[ \t]*$", masked, re.MULTILINE) is not None
    reasoned = [_normalize_parts(path) for path in HOTSPOT_LINE_RE.findall(doc.global_constraints)]
    # Schlüssel ist der normalisierte Pfad (`./`, Backslash, Groß- und Kleinschreibung);
    # gezeigt wird die erste Schreibweise.
    spellings: dict[tuple[str, ...], tuple[str, list[int]]] = {}
    for task in doc.tasks:
        for parts, path in {_normalize_parts(path): path for path in _written_code_files(task)}.items():
            spellings.setdefault(parts, (path, []))[1].append(task.id)
    touched = dict(spellings.values())
    for path, task_ids in touched.items():
        if len(task_ids) < HOTSPOT_MIN_TASKS or module_for(path, doc.modules) or _normalize_parts(path) in reasoned:
            continue
        findings.append(LintFinding(None, (
            f"Hotspot: `{path}` steht in {len(task_ids)} Tasks ({', '.join(map(str, task_ids))}) unter Create oder "
            f"Modify — nenne die Datei im Modulschnitt oder in einer Zeile `- Hotspot: <pfad> — <Grund>` "
            "unter Global Constraints"
        )))

    created = list(dict.fromkeys(path for task in doc.tasks for path in _written_code_files(task, ("Create",))))
    if len(created) >= MODULE_CUT_MIN_NEW_FILES and not has_cut:
        findings.append(LintFinding(None, (
            f"Modulschnitt fehlt: der Plan legt {len(created)} Code-Dateien an "
            f"({', '.join(f'`{path}`' for path in created)}) und hat keinen Abschnitt `{MODULE_SECTION}`"
        )))
    if has_cut:
        for module in doc.modules:
            missing = [label for label, value in (("Zuständigkeit", module.responsibility), ("Verbotenes", module.forbidden))
                       if not value]
            if missing:
                findings.append(LintFinding(None, f"Modulschnitt unvollständig: `{module.path}` ohne {' und ohne '.join(missing)}"))
        for path in touched:
            if module_for(path, doc.modules) is None:
                findings.append(LintFinding(None, f"Modulschnitt unvollständig: `{path}` gehört zu keinem Modul"))

    names: dict[str, list[int]] = {}
    for task in doc.tasks:
        names.setdefault(task_name(task), []).append(task.id)
        if task.name is not None and not re.fullmatch(rf"T{task.id}-[^\W_]+", task.name):
            findings.append(LintFinding(task.id, f"**Name:** {task.name!r} passt nicht auf `T{task.id}-<Wort>`"))
        if task.effort is not None and task.effort.lower() not in EFFORTS:
            findings.append(LintFinding(task.id, f"**Effort:** {task.effort!r} ist keiner von {', '.join(EFFORTS)}"))
    for name, task_ids in names.items():
        if len(task_ids) > 1:
            findings.append(LintFinding(None, f"Name `{name}` ist doppelt vergeben (Tasks {', '.join(map(str, task_ids))})"))
    return findings
FEATURE_SPEC_HEADER_RE = re.compile(r"^<!--\s*skill:\s*feature-spec\s*\|")


def check_work_plan(text: str, plan_path: Path | None) -> list[str]:
    """Regeln nur für work-plan (Spec 23): genau eine Quelle — `**Spec:**` oder
    `**Auftrag:**` — und als letzter Task `Verifikation`. `plan_path` bleibt für
    künftige Pfadregeln in der Signatur; heute prüft die Funktion nur den Text."""
    del plan_path
    masked = _mask_fenced_blocks(text)
    problems: list[str] = []
    has_spec = SPEC_LINE_RE.search(masked) is not None or "**Spec:**" in masked
    has_auftrag = AUFTRAG_LINE_RE.search(masked) is not None
    if has_spec and has_auftrag:
        problems.append("work-plan braucht genau eine Quelle: **Spec:** oder **Auftrag:**, nicht beide")
    elif not has_spec and not has_auftrag:
        problems.append("work-plan ohne Quelle: **Spec:** (feature-spec) oder **Auftrag:** fehlt")
    headers = list(TASK_HEADER_RE.finditer(masked))
    titles = [m.group(2).strip() for m in headers]
    if "Verifikation" not in titles:
        problems.append("work-plan ohne Task `Verifikation` (Spec 23: der letzte Task führt den Verifikationsbefehl aus)")
    elif titles[-1] != "Verifikation":
        problems.append("Task `Verifikation` ist nicht der letzte Task")
    return problems


def feature_spec_criteria(spec_text: str) -> list[str] | None:
    """Titel der `### `-Kriterien unter `## Akzeptanzkriterien` einer feature-spec-Spec,
    oder None, wenn die Datei keine feature-spec-Kopfzeile trägt."""
    first = next((line.strip() for line in spec_text.splitlines() if line.strip()), "")
    if not FEATURE_SPEC_HEADER_RE.match(first):
        return None
    titles: list[str] = []
    in_section = False
    for line in spec_text.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == "## Akzeptanzkriterien"
        elif in_section and line.startswith("### "):
            titles.append(line[4:].strip())
    return titles


# Überschrift des Evals-Abschnitts: ab Ebene 2 (ein H1-Titel, der „Evals" nennt,
# machte sonst das ganze Dokument zum Abschnitt) und mit dem ganzen Wort — „Evaluation
# der Alternativen" ist kein Evals-Abschnitt, „Eval-Tabelle" und „§2 Evals" schon.
EVAL_HEADING_RE = re.compile(r"^(#{2,6})\s+.*\bevals?\b", re.IGNORECASE)
_ID_CELL_RE = re.compile(r"`([^`]+)`")


def spec_eval_table(spec_text: str) -> tuple[list[str], list[str]] | None:
    """Eval-Tabelle einer Spec: die erste Tabelle mit einer Spalte `id` **unter
    einer Überschrift, die „Eval" enthält** (`### Evals`, `## §2 Evals`). Tabellen
    anderswo — ein Contract mit einer Spalte `user_id` — zählen nicht. Liefert
    (ids, fehlerhafte Zeilen): eine Zeile, deren id-Zelle gefüllt ist, aber keinen
    Backtick-Wert trägt, wird gemeldet statt still übergangen. None, wenn es keine
    solche Tabelle gibt — ältere Specs nennen Evals in Prosa, dort wird nicht geraten.
    Codezäune sind maskiert: ein `# Kommentar` in einem Beispielblock ist keine
    Überschrift. Tiefere Unterüberschriften schließen den Abschnitt nicht."""
    lines = _mask_fenced_blocks(spec_text).splitlines()
    located = _locate_eval_table(lines)
    if located is None:
        return None
    return _eval_table_rows(lines, located)


def _eval_table_rows(lines: list[str], located: tuple[int, list[str]]) -> tuple[list[str], list[str]]:
    """(ids, fehlerhafte Zeilen) der Tabelle, die `_locate_eval_table` gefunden hat."""
    i, cells = located
    idx = cells.index("id")
    ids: list[str] = []
    malformed: list[str] = []
    for row in lines[i + 1:]:
        if not row.lstrip().startswith("|"):
            break
        row_cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(row_cells) <= idx or set(row_cells[idx]) <= set("-: "):
            continue
        match = _ID_CELL_RE.search(row_cells[idx])
        if match:
            ids.append(match.group(1))
        elif row_cells[idx]:
            malformed.append(row_cells[idx])
    return ids, malformed


def _locate_eval_table(lines: list[str]) -> tuple[int, list[str]] | None:
    """(Zeilenindex der Kopfzeile, Spaltennamen) der ersten Tabelle mit Spalte `id`
    unter einer Evals-Überschrift — die eine Definition, die `spec_eval_table` und
    `lint-spec` teilen."""
    in_evals, level = False, 0
    for i, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s", line)
        if heading:
            depth = len(heading.group(1))
            if in_evals and depth <= level:
                in_evals = False
            if not in_evals and EVAL_HEADING_RE.match(line):
                in_evals, level = True, depth
            continue
        if not in_evals or not line.lstrip().startswith("|"):
            continue
        cells = [c.strip().strip("`").lower() for c in line.strip().strip("|").split("|")]
        if "id" in cells:
            return i, cells
    return None


def spec_eval_ids(spec_text: str) -> list[str] | None:
    """Nur die IDs der Eval-Tabelle (siehe `spec_eval_table`); None ohne Tabelle."""
    table = spec_eval_table(spec_text)
    return None if table is None else table[0]


def _task_blocks(masked: str) -> list[tuple[int, re.Match, str]]:
    """(task_id, header, block) je Task. Ein Block endet am nächsten `### Task`-Header
    oder an der nächsten Überschrift bis Ebene 3 — ein `## Notizen` hinter dem letzten
    Task gehört zu keinem Task, und was dort steht, deckt keine Eval-ID."""
    headers = list(TASK_HEADER_RE.finditer(masked))
    stops = [m.start() for m in re.finditer(r"^#{1,3}\s", masked, re.MULTILINE)]
    blocks = []
    for header in headers:
        end = next((s for s in stops if s > header.start()), len(masked))
        blocks.append((int(header.group(1)), header, masked[header.end():end]))
    return blocks


def _id_pattern(eval_id: str) -> str:
    """Eine Eval-ID zählt nur als ganzes Wort — `note-carries-header` steckt sonst
    in `stale-note-carries-header-foo` und gälte als abgedeckt."""
    return rf"(?<![A-Za-z0-9_-]){re.escape(eval_id)}(?![A-Za-z0-9_-])"


def lint_meta(plan_path: Path | str, spec: Path | str | None = None, skill: str | None = None) -> dict:
    """`generated` ist das Kommando, so wie man es erneut eintippen würde
    (docs/artifact-header.md) — mit `--spec`/`--skill`, sonst reproduziert es
    die Befunde nicht."""
    return _artifact_meta("lint", plan_path, spec=spec, skill=skill)


def _artifact_meta(subcommand: str, path: Path | str, **flags: object) -> dict:
    """Kopfzeile eines JSON-Artefakts (docs/artifact-header.md): `generated` ist das
    Kommando mit allen gesetzten Flags, so wie man es erneut eintippen würde."""
    cmd = f"python skills/subagent-dev/scripts/plan_to_tasks.py {subcommand} {shlex.quote(str(path))}"
    for name, value in flags.items():
        if value:
            cmd += f" --{name.replace('_', '-')} {shlex.quote(str(value))}"
    return {"skill": "subagent-dev", "schema": SCHEMA_VERSION, "generated": cmd}


def _resolve_near(plan_path: Path | None, rel: Path) -> Path | None:
    candidates = [rel]
    if plan_path is not None:
        candidates += [parent / rel for parent in plan_path.resolve().parents]
    return next((c for c in candidates if c.is_file()), None)


def _explain_interfaces(block: str) -> list[str]:
    if "**Interfaces:**" not in block:
        return ["interfaces_unknown: kein **Interfaces:**-Block"]
    consumes, produces, stray = _interface_lines(block)
    reasons: list[str] = []
    for label, text in (("Consumes", consumes), ("Produces", produces)):
        if _has_unrecognized_prose(text):
            reasons.append(f"interfaces_unknown: {label} ist Prosa ohne Backtick-Symbol: {text!r}")
        for span in unextractable_backtick_spans(text):
            reasons.append(
                f"interfaces_unknown: {label} nennt `{span}` — kein gültiger Bezeichner "
                f"([A-Za-z_][A-Za-z0-9_.]*), kein Symbol extrahierbar (fail-closed)"
            )
    for kind, name, _ in extract_symbols(produces):
        if kind == "file":
            reasons.append(f"Produces nennt `file:{name}` — eine erzeugte Datei gehört in **Files:**, nicht in Produces")
    for line in stray:
        reasons.append(f"Prosa im Interfaces-Block, weder Consumes noch Produces: {line!r}")
    return reasons


@dataclass
class LintReport:
    findings: list[LintFinding]
    coverage: dict


def lint_report(
    text: str,
    plan_path: Path | None = None,
    spec_path: Path | None = None,
    skill: str | None = None,
) -> LintReport:
    """Befunde plus Coverage-Status. Wirft `PlanParseError` bei unparsbarem Plan
    — das ist kein Befund, das ist das Ende der Prüfung.

    Spec-Coverage (jede Eval-ID der Eval-Tabelle kommt in einem Task-Block vor)
    läuft gegen `spec_path` oder, ohne `--spec`, gegen die Datei aus der eigenen
    `**Spec:**`-Zeile — Coverage ist eine Eigenschaft des Plans, nicht des
    Aufrufs. `coverage["status"]` sagt `checked` oder `unchecked` mit Grund;
    ein übersprungener Abgleich sieht nie aus wie ein bestandener.
    `skill`: IDs aus `evals/<skill>/evals.json` müssen in der Spec vorkommen.
    Alles Befunde, keine Abbrüche (G2: meldet)."""
    doc = parse_plan(text)
    findings: list[LintFinding] = []
    masked = _mask_fenced_blocks(text)

    header_problem = check_header(text)
    if header_problem:
        findings.append(LintFinding(None, header_problem))
    kind = plan_kind(text)

    required = ("**Goal:**",) if kind == "work-plan" else ("**Goal:**", "**Spec:**")
    for field_name in required:
        if field_name not in masked:
            findings.append(LintFinding(None, f"Kopffeld {field_name} fehlt"))
    if kind == "work-plan":
        findings.extend(LintFinding(None, problem) for problem in check_work_plan(text, plan_path))
    spec_match = SPEC_LINE_RE.search(masked)
    if spec_match:
        spec_ref = Path(spec_match.group(1))
        resolved = _resolve_near(plan_path, spec_ref)
        if resolved is None:
            findings.append(LintFinding(None, f"**Spec:** zeigt auf {spec_ref} — Datei nicht gefunden"))
        elif spec_path is None:
            spec_path = resolved
        elif resolved.resolve() != Path(spec_path).resolve():
            findings.append(LintFinding(None, f"--spec {spec_path} weicht von der **Spec:**-Zeile ab ({spec_ref}) — eines von beiden ist falsch"))
    elif "**Spec:**" in masked:
        findings.append(LintFinding(None, "**Spec:** ohne Backtick-Pfad — der Lint kann die Spec nicht auflösen, Coverage bleibt ungeprüft"))

    coverage: dict = {
        "spec": str(spec_path) if spec_path is not None else None,
        "eval_table": False,
        "ids_checked": 0,
        "evals_file": None,
        "status": "unchecked",
        "reason": "keine Spec: weder --spec noch eine auflösbare **Spec:**-Zeile",
    }
    blocks = _task_blocks(masked)
    task_region = "\n".join(block for _, _, block in blocks)
    if kind == "work-plan" and spec_path is None:
        coverage["reason"] = "Quelle ist ein Auftrag, keine Spec"
    elif kind == "work-plan":
        spec_text = spec_path.read_text(encoding="utf-8")
        criteria = feature_spec_criteria(spec_text)
        if criteria is None:
            coverage["reason"] = "Spec ohne feature-spec-Kopfzeile — Kriterien nicht abgeglichen"
        else:
            coverage.update(ids_checked=len(criteria), status="checked", reason=None)
            # Kriterien-Titel stehen oft im Task-Titel; der zählt hier mit.
            titled_region = "\n".join(f"{header.group(0)}{block}" for _, header, block in blocks)
            for title in criteria:
                if title not in titled_region:
                    findings.append(LintFinding(None, f"Akzeptanzkriterium „{title}“ aus der Spec hat keinen Task"))
    elif spec_path is not None:
        spec_text = spec_path.read_text(encoding="utf-8")
        table = spec_eval_table(spec_text)
        if table is None:
            coverage["reason"] = "keine Eval-Tabelle mit Spalte `id` unter einer Evals-Überschrift in der Spec"
        else:
            ids, malformed = table
            coverage.update(eval_table=True, ids_checked=len(ids), status="checked", reason=None)
            for cell in malformed:
                findings.append(LintFinding(None, f"Eval-Tabelle der Spec: id-Zelle ohne Backtick-Wert, nicht prüfbar: {cell!r}"))
            for eval_id in ids:
                if not re.search(_id_pattern(eval_id), task_region):
                    findings.append(LintFinding(None, f"Eval-ID `{eval_id}` aus der Spec hat keinen Task"))
        if skill:
            evals_file = _resolve_near(plan_path, Path("evals") / skill / "evals.json")
            if evals_file is None:
                findings.append(LintFinding(None, f"evals/{skill}/evals.json nicht gefunden (--skill)"))
            else:
                coverage["evals_file"] = str(evals_file)
                try:
                    listed = [e.get("id", "") for e in json.loads(evals_file.read_text(encoding="utf-8")).get("evals", [])]
                except (json.JSONDecodeError, AttributeError) as exc:
                    listed = []
                    findings.append(LintFinding(None, f"evals/{skill}/evals.json nicht lesbar: {exc}"))
                for eval_id in listed:
                    if eval_id and not re.search(_id_pattern(eval_id), spec_text):
                        findings.append(LintFinding(None, f"Eval-ID `{eval_id}` aus evals/{skill}/evals.json fehlt in der Spec"))
    elif skill:
        findings.append(LintFinding(None, f"--skill {skill} ohne Spec: Abgleich evals/{skill}/evals.json ↔ Spec nicht möglich"))

    if (plan_schema(text) or 0) >= 2:
        findings.extend(schema2_findings(text, doc))

    for m in PLACEHOLDER_RE.finditer(masked):
        line_no = masked.count("\n", 0, m.start()) + 1
        findings.append(LintFinding(None, f"Platzhalter {m.group(0)!r} in Zeile {line_no}"))

    for task_id, header, block in blocks:
        task = next(t for t in doc.tasks if t.id == task_id)
        if task.files_unknown:
            findings.extend(LintFinding(task_id, r) for r in _explain_files(block))
        for r in _explain_interfaces(block):
            findings.append(LintFinding(task_id, r))
        if task.model_line is not None and task.model_line.lower() not in MODELS:
            findings.append(LintFinding(task_id, f"**Modell:** {task.model_line!r} ist weder opus noch sonnet — die Zeile gilt nicht, das Skript wählt nach M1–M3"))
        if not task.steps:
            findings.append(LintFinding(task_id, "keine Steps im Format `- [ ] **Step N: …**`"))
    return LintReport(findings, coverage)


def lint_plan(
    text: str,
    plan_path: Path | None = None,
    spec_path: Path | None = None,
    skill: str | None = None,
) -> list[LintFinding]:
    """Nur die Befunde — siehe `lint_report` für den Coverage-Status."""
    return lint_report(text, plan_path, spec_path=spec_path, skill=skill).findings


def _cmd_lint(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    try:
        text = plan_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Plan nicht lesbar: {exc}", file=sys.stderr)
        return 2
    spec_path = Path(args.spec) if args.spec else None
    if spec_path is not None and not spec_path.is_file():
        print(f"Spec nicht gefunden: {spec_path}", file=sys.stderr)
        return 2
    try:
        report = lint_report(text, plan_path, spec_path=spec_path, skill=args.skill)
    except PlanParseError as exc:
        print(f"Plan nicht parsbar: {exc}", file=sys.stderr)
        return 2
    findings = report.findings
    if report.coverage["status"] != "checked":
        print(f"Hinweis: Spec-Coverage NICHT geprüft — {report.coverage['reason']}.")
    else:
        unit = "Eval-ID(s)" if report.coverage["eval_table"] else "Akzeptanzkriterien"
        print(f"Spec-Coverage geprüft: {report.coverage['ids_checked']} {unit} aus {report.coverage['spec']}.")

    if findings:
        for f in findings:
            print(f.render())
        print(f"{len(findings)} Befund(e). Das Gate wertet jede unsichere Task als Abhängigkeit — "
              f"Befunde beheben, nicht umformulieren, bis es 'parallel' sagt.")
    else:
        print("Keine Befunde — Plan ist für das Gate vollständig lesbar.")

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "_meta": lint_meta(plan_path, spec=args.spec, skill=args.skill),
            "plan": str(plan_path),
            "coverage": report.coverage,
            "findings": [{"task": f.task_id, "message": f.message} for f in findings],
            "status": "clean" if not findings else "findings",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if findings else 0


# ---------------------------------------------------------------------------
# lint-spec: eine Skill-Spec dieser Sammlung prüfen, bevor impl-plan sie liest
# (docs/assessment-brainstorming.md §6 Punkt 3, Branch claude/assessment-brainstorming).
# Geprüft wird Form, nicht Inhalt: Kopfzeile, die sieben Abschnitte, Eval-Tabelle mit
# Pflichtspalten, Skill-Struktur, Tier je Skript, Abgrenzung gegen zwei Nachbarn,
# Gate-Wörter, Platzhalter — und der Review-Vermerk in der Kopfzeile, an dem Schritt 1
# von skill-forge (Review der Spec durch einen Subagenten) erkennbar wird. Der Lint
# gehört dem Konsumenten des Formats (impl-plan Contract), derselbe Parser wie
# `spec_eval_table`. G2: meldet.

SPEC_SECTIONS = ("Problem", "Constraints", "Approach", "Alternatives considered",
                 "Out of scope", "Open questions", "Next steps")
SPEC_HEADER_RE = re.compile(r"^Skill-Spezifikation\s*·\s*Zyklus\s*(\d+|NN)\b")  # NN: das Gerüst von skill-forge — als Platzhalter gemeldet
SPEC_REVIEW_NOTE = "Überarbeitet nach unabhängigem Review"
# Pflichtspalten der Eval-Tabelle (Specs 16/17); ein Tupel = eine von beiden genügt.
# Verglichen wird als Präfix des Spaltennamens: „Assertion" und „Assertions" gelten beide.
SPEC_EVAL_COLUMNS: tuple = ("id", "klasse", "fixture", ("assertion", "mechanismus"), "diskriminator")
SPEC_NUMBER_RE = re.compile(r"Spec\s+(\d+)")
SPEC_LINT_CUTOFF = 18  # Specs ab dieser Nummer müssen sauber sein; ältere sind Historie
# G3-Wortwahl nach Spec 00 §4: Verb und Substantiv („blockiert", „Abnahme-Blocker").
SPEC_GATE_WORD_RE = re.compile(r"\b(blockier\w*|\w*blocker\w*|erzwing\w*|stellt sicher)\b", re.IGNORECASE)
SPEC_NEGATION_RE = re.compile(r"\b(nicht|nichts|nie|niemals|kein\w*|statt|verworfen)\b", re.IGNORECASE)
# Nachbar-Kandidaten in der Abgrenzung: ein Skill-Name (auch ohne Bindestrich, wie
# `explain`) oder ein Name mit Namensraum (`superpowers:writing-skills`). Ob ein Kandidat
# zählt, entscheidet `skills/<name>/` unter der Repo-Wurzel bzw. der Namensraum.
SPEC_NAME_RE = re.compile(r"(?<![\w/.:])([a-z][a-z0-9-]*:[a-z][a-z0-9-]+|[a-z][a-z0-9-]{2,})(?![\w/:])")
SPEC_TREE_ROOT_RE = re.compile(r"^\s*skills/([a-z][a-z0-9-]*)/(?:\s+\S.*)?$")  # Anhang hinter der Wurzel erlaubt
SPEC_TREE_PREFIX_RE = re.compile(r"^[\s│├└─]*")
SPEC_TIER_RE = re.compile(r"\bTier\s*[0-3]\b")
SPEC_SCRIPT_EXT = (".py", ".sh")
SPEC_QUOTE_SPAN_RE = re.compile(r"„[^„“\"\n]{1,40}[\"“]")  # „TBD" in Prosa ist eine Erwähnung, kein Platzhalter
SPEC_UNIT_MARKER_RE = re.compile(r"^\s*(\||[-*+]\s|\d+\.\s)")


@dataclass(frozen=True)
class SpecFinding:
    rule: str
    message: str

    def render(self) -> str:
        return f"{self.rule}: {self.message}"


def spec_number(spec_path: Path | str | None) -> int | None:
    """Nummer aus dem Dateinamen (`Spec 17 – skill-forge.md` → 17); None ohne Nummer."""
    if spec_path is None:
        return None
    match = SPEC_NUMBER_RE.search(Path(spec_path).name)
    return int(match.group(1)) if match else None


def _spec_headings(masked: str) -> list[tuple[int, str]]:
    out = []
    for line in masked.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if match:
            out.append((len(match.group(1)), match.group(2)))
    return out


def _spec_section(masked: str, title_re: str, min_level: int = 2) -> str | None:
    """Text unter der ersten Überschrift (Ebene ≥ min_level), die `title_re` trifft,
    bis zur nächsten Überschrift gleicher oder höherer Ebene; None ohne Treffer."""
    lines = masked.splitlines()
    level = None
    body: list[str] = []
    for line in lines:
        match = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if match:
            depth = len(match.group(1))
            if level is not None and depth <= level:
                break
            if level is None and depth >= min_level and re.search(title_re, match.group(2), re.IGNORECASE):
                level = depth
            continue
        if level is not None:
            body.append(line)
    return "\n".join(body) if level is not None else None


def _spec_fences(text: str) -> tuple[list[list[str]], bool]:
    """(Inhalt jedes Codezauns ohne Markerzeilen, Zaun offen geblieben?) — dieselbe
    Zaun-Erkennung wie `_mask_fenced_blocks`: ein Marker darf eingerückt sein."""
    fences: list[list[str]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if current is None:
                current = []
            else:
                fences.append(current)
                current = None
            continue
        if current is not None:
            current.append(line)
    return fences, current is not None


def _spec_structure(text: str) -> tuple[str | None, list[str] | None]:
    """(Skill-Name der Baumwurzel, Zeilen des Skill-Struktur-Blocks): der Zaun, dessen
    erste Zeile die Baumwurzel `skills/<name>/` ist. Ein Kommando-Zaun, der
    `skills/x/SKILL.md` nur nennt, ist kein Baum."""
    for fence in _spec_fences(text)[0]:
        content = [line for line in fence if line.strip()]
        if not content:
            continue
        root = SPEC_TREE_ROOT_RE.match(content[0])
        if root and any("SKILL.md" in line for line in content):
            return root.group(1), fence
    return None, None


def _spec_tree_entries(structure: list[str]) -> list[tuple[str, str]]:
    """(Pfad relativ zur Baumwurzel, Zeile) je Eintrag. Der Pfad-Token ist das erste
    Wort nach dem Baum-Präfix; Kommentare dahinter zählen nicht. Ordner (Token endet
    auf `/`) öffnen einen Kontext für tiefer eingerückte Zeilen, sodass `scripts/` +
    `    └── check.py` denselben Pfad ergibt wie `scripts/check.py`."""
    entries: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []  # (Einrückung, Ordnername)
    root_seen = False
    for line in structure:
        if not line.strip():
            continue
        stripped = SPEC_TREE_PREFIX_RE.sub("", line, count=1)
        token = stripped.split()[0] if stripped.split() else ""
        if not token:
            continue
        if not root_seen and SPEC_TREE_ROOT_RE.match(line):
            root_seen = True
            continue
        indent = len(SPEC_TREE_PREFIX_RE.match(line).group(0))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = "".join(d for _, d in stack) + token
        entries.append((path, line))
        if token.endswith("/"):
            stack.append((indent, token))
    return entries


def _spec_tier_findings(entries: list[tuple[str, str]], own: set[str]) -> list[SpecFinding]:
    """Jedes Skript unter `scripts/` trägt „Tier N" in seiner Zeile — flach
    (`scripts/x.py Tier 1`) oder verschachtelt. Skripte anderer Skills
    (`skills/<andere>/…`), die eine Spec nur erweitert, sind nicht ihr Tier."""
    findings: list[SpecFinding] = []
    for path, line in entries:
        foreign = re.match(r"skills/([a-z][a-z0-9-]*)/", path)
        if foreign and foreign.group(1) not in own:
            continue
        if not path.endswith(SPEC_SCRIPT_EXT) or "scripts/" not in path:
            continue
        if not SPEC_TIER_RE.search(line):
            findings.append(SpecFinding("tier", f'{path} ohne „Tier N" in seiner Zeile der Skill-Struktur (Spec 00 §3)'))
    return findings


def _spec_own_names(text: str, spec_path: Path | str | None, tree_name: str | None) -> set[str]:
    """Dateiname und Baumwurzel — beide sind „diese Skill", auch wenn sie abweichen."""
    names = set()
    if spec_path is not None:
        match = re.search(r"Spec\s+\d+\s*[–-]\s*([a-z][a-z0-9-]*)", Path(spec_path).name)
        if match:
            names.add(match.group(1))
    if tree_name:
        names.add(tree_name)
    return names


def _spec_repo_root(spec_path: Path | str | None) -> Path | None:
    if spec_path is None:
        return None
    for parent in Path(spec_path).resolve().parents:
        if (parent / "skills").is_dir():
            return parent
    return None


def _spec_units(masked: str) -> list[str]:
    """Absätze, durch Leerzeilen getrennt; Tabellen- und Listenzeilen sind je eine
    eigene Einheit (wie `_units` in lint_skill.py) — die Spalte „nicht" im Tabellenkopf
    negiert nicht die Zeile darunter."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", masked):
        lines = [l for l in para.split("\n") if l.strip()]
        if not lines:
            continue
        if not any(SPEC_UNIT_MARKER_RE.match(l) for l in lines):
            units.append(para)
            continue
        current: list[str] = []
        for line in lines:
            if SPEC_UNIT_MARKER_RE.match(line) and current:
                units.append("\n".join(current))
                current = []
            current.append(line)  # eingerückte Fortsetzung eines Listenpunkts bleibt bei ihm
        if current:
            units.append("\n".join(current))
    return units


def lint_spec(text: str, spec_path: Path | str | None = None, repo_root: Path | str | None = None) -> list[SpecFinding]:
    """Formbefunde einer Skill-Spec. Alles Befunde, keine Abbrüche (G2: meldet).
    `repo_root` (sonst aus `spec_path` hergeleitet) entscheidet, welche Namen in
    der Abgrenzung als Skills zählen: Ordner unter `skills/` oder ein Name mit
    Namensraum (`superpowers:writing-skills`). Ohne Root zählen nur Namen mit
    Bindestrich oder Namensraum, und der Befund sagt das."""
    findings: list[SpecFinding] = []
    lines = _mask_fenced_blocks(text).splitlines()
    masked = "\n".join(lines)
    root = Path(repo_root) if repo_root is not None else _spec_repo_root(spec_path)

    # Offener Zaun: alles danach wäre maskiert, jede Meldung zeigte auf die falsche Stelle
    fences, unclosed = _spec_fences(text)
    if unclosed:
        findings.append(SpecFinding("fence", "ein Codezaun (```) wird nicht geschlossen — der Rest der Spec gilt als Code, die übrigen Befunde sind bis dahin unzuverlässig"))

    # Kopfzeile und Review-Vermerk
    header = None
    for line in text.splitlines()[:8]:
        if SPEC_HEADER_RE.match(line.strip()):
            header = line.strip()
            break
    if header is None:
        findings.append(SpecFinding("header", 'Kopfzeile „Skill-Spezifikation · Zyklus N · Entscheidung: …" fehlt in den ersten acht Zeilen'))
    elif SPEC_REVIEW_NOTE not in header:
        findings.append(SpecFinding("review-note", f'Kopfzeile ohne „{SPEC_REVIEW_NOTE}" — skill-forge Schritt 1: Review durch einen Subagenten (references/spec-reviewer-prompt.md), dann Vermerk, dann dieser Lint'))

    # Die sieben Abschnitte, in dieser Reihenfolge
    h2 = [title for depth, title in _spec_headings(masked) if depth == 2]
    positions = []
    for name in SPEC_SECTIONS:
        idx = next((i for i, t in enumerate(h2) if t.lower().startswith(name.lower())), None)
        if idx is None:
            findings.append(SpecFinding("sections", f'Abschnitt „## {name}" fehlt'))
        else:
            positions.append(idx)
    if positions != sorted(positions):
        findings.append(SpecFinding("sections", "Abschnitte nicht in der Reihenfolge des Templates: " + " / ".join(SPEC_SECTIONS)))

    # Eval-Tabelle — einmal gesucht, Kopfzeile und IDs aus demselben Fund
    located = _locate_eval_table(lines)
    ids: list[str] = []
    if located is None:
        findings.append(SpecFinding("eval-table", "keine Tabelle mit Spalte `id` unter einer Evals-Überschrift — ohne sie prüft impl-plan keine Coverage"))
    else:
        cells = located[1]
        ids, malformed = _eval_table_rows(lines, located)
        missing = []
        for col in SPEC_EVAL_COLUMNS:
            options = col if isinstance(col, tuple) else (col,)
            if not any(any(c.startswith(o) for c in cells) for o in options):
                missing.append(" oder ".join(options))
        if missing:
            findings.append(SpecFinding("eval-table", "Pflichtspalten fehlen: " + ", ".join(missing)))
        if malformed:
            findings.append(SpecFinding("eval-table", "id-Zellen ohne Backtick-Wert: " + ", ".join(malformed[:3])))
        if not ids:
            findings.append(SpecFinding("eval-table", "Eval-Tabelle ohne Zeilen"))
        elif not any(i.startswith("anti-ceremony-") for i in ids):
            findings.append(SpecFinding("eval-table", "keine ID mit Präfix `anti-ceremony-` (Spec 00 §2, Pflicht-Eval)"))

    # Skill-Struktur-Block, Tier je Skript, Hook im Baum
    tree_name, structure = _spec_structure(text)
    own = _spec_own_names(text, spec_path, tree_name)
    entries = _spec_tree_entries(structure) if structure else []
    if structure is None:
        findings.append(SpecFinding("skill-structure", "kein Codeblock, der mit der Baumwurzel `skills/<name>/` beginnt und `SKILL.md` enthält — impl-plan leitet daraus die Tasks ab"))
    else:
        findings.extend(_spec_tier_findings(entries, own))
    has_hook = any(path.startswith("assets/hooks") for path, _ in entries)

    # Abgrenzung gegen mindestens zwei Nachbarn
    section = _spec_section(masked, r"\bAbgrenzung\b", min_level=2)
    if section is None:
        findings.append(SpecFinding("abgrenzung", 'keine Überschrift „Abgrenzung" — zwei Konkurrenten mit Rückverweis (Spec 00 §5)'))
    else:
        candidates = {n for n in SPEC_NAME_RE.findall(section) if n not in own}
        if root is not None:
            names = {n for n in candidates if ":" in n or (root / "skills" / n).is_dir()}
            if len(names) < 2:
                findings.append(SpecFinding("abgrenzung", f"weniger als zwei Nachbarn erkannt (Ordner unter skills/ oder Name mit Namensraum): {sorted(names) or 'keiner'}"))
        else:
            names = {n for n in candidates if ":" in n or "-" in n}
            if len(names) < 2:
                findings.append(SpecFinding("abgrenzung", f"weniger als zwei Namen in der Abgrenzung: {sorted(names) or 'keiner'} (ohne Repo-Root zählen nur Namen mit Bindestrich oder Namensraum)"))

    # Gate-Wörter: G3-Wortwahl nur, wenn der Baum einen Hook trägt (Pfad-Token
    # `assets/hooks/…`, kein Kommentar). Negation gilt je Einheit: Absatz, Tabellen-
    # oder Listenzeile — wie `_units` in lint_skill.py.
    if not has_hook:
        hits = [u for u in _spec_units(masked) if SPEC_GATE_WORD_RE.search(u) and not SPEC_NEGATION_RE.search(u)]
        for hit in hits[:3]:
            first = next(line.strip() for line in hit.splitlines() if line.strip())
            findings.append(SpecFinding("gate-language", f"G3-Wort ohne Hook in der Skill-Struktur und ohne Negation in derselben Einheit (Spec 00 §4): {first[:90]!r}"))

    # Platzhalter — Inline-Code und „Zitate" sind maskiert (eine Spec, die den
    # Platzhalter-Scan beschreibt, trägt keinen).
    prose = "\n".join(BACKTICK_SPAN_RE.sub("`…`", line) for line in lines)  # zeilenweise: ein einzelner Backtick weiter oben verschiebt sonst die Paarung
    prose = SPEC_QUOTE_SPAN_RE.sub('„…"', prose)
    placeholders = sorted({m.group(0) for m in PLACEHOLDER_RE.finditer(prose)})
    # Template-Reste nur dort, wo sie Schaden tun: `Zyklus NN` in der Kopfzeile und
    # `<…>` in einer Eval-ID (impl-plan macht daraus einen Task). `<name>` in einem
    # Kommandobeispiel ist Konvention, kein Rest.
    if header and re.search(r"Zyklus\s+NN\b", header):
        placeholders.append("Zyklus NN")
    placeholders += sorted(i for i in ids if "<" in i)
    if placeholders:
        findings.append(SpecFinding("placeholders", "Platzhalter oder Template-Reste: " + ", ".join(placeholders)))

    return findings


def spec_lint_meta(spec_path: Path | str, repo_root: Path | str | None = None) -> dict:
    return _artifact_meta("lint-spec", spec_path, repo_root=repo_root)


def _cmd_lint_spec(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec)
    try:
        text = spec_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"Spec nicht lesbar: {exc}", file=sys.stderr)
        return 2
    findings = lint_spec(text, spec_path, repo_root=args.repo_root)
    number = spec_number(spec_path)
    legacy = number is not None and number < args.cutoff
    for f in findings:
        print(f.render())
    if not findings:
        print("Keine Befunde — Spec trägt alles, was impl-plan und skill-forge lesen.")
    elif legacy:
        print(f"{len(findings)} Befund(e) — Spec {number} liegt vor dem Cutoff {args.cutoff}: Historie, kein Fehlschlag.")
    else:
        print(f"{len(findings)} Befund(e). Beheben, bevor impl-plan den Plan schreibt.")
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "_meta": spec_lint_meta(spec_path, args.repo_root),
            "spec": str(spec_path),
            "number": number,
            "cutoff": args.cutoff,
            "findings": [{"rule": f.rule, "message": f.message} for f in findings],
            "status": "clean" if not findings else ("legacy" if legacy else "findings"),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 1 if findings and not legacy else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan -> Tasks für subagent-dev")
    sub = parser.add_subparsers(dest="command", required=True)

    spec_lint = sub.add_parser("lint-spec", help="Skill-Spec prüfen: Kopfzeile mit Review-Vermerk, sieben Abschnitte, Eval-Tabelle, Skill-Struktur, Tier, Abgrenzung, Gate-Wörter")
    spec_lint.add_argument("spec", help="Pfad zur Spec (specs/Spec NN – <name>.md)")
    spec_lint.add_argument("--repo-root", help="Repo-Wurzel für die Nachbarn-Prüfung; sonst aus dem Spec-Pfad hergeleitet")
    spec_lint.add_argument("--cutoff", type=int, default=SPEC_LINT_CUTOFF, help=f"Specs ab dieser Nummer müssen sauber sein (Default {SPEC_LINT_CUTOFF}); ältere melden, scheitern nicht")
    spec_lint.add_argument("--out", help="Befunde zusätzlich als JSON-Artefakt schreiben")
    spec_lint.set_defaults(func=_cmd_lint_spec)

    gen = sub.add_parser("generate", help="Plan parsen, Gate fällen, Task-Dateien schreiben")
    gen.add_argument("plan", help="Pfad zum impl-plan- oder work-plan-Plan")
    gen.add_argument("--tasks", help="Kommagetrennte Task-IDs, sonst alle")
    gen.add_argument("--out-dir", default=str(TASKS_DIR))
    gen.set_defaults(func=_cmd_generate)

    lint = sub.add_parser("lint", help="Plan prüfen: warum ist eine Task unsicher, wo stehen Platzhalter, fehlt etwas im Kopf")
    lint.add_argument("plan", help="Pfad zum Plan")
    lint.add_argument("--spec", help="Spec-Datei: jede Eval-ID ihrer Eval-Tabelle braucht einen Task")
    lint.add_argument("--skill", help="Skill-Name: IDs aus evals/<skill>/evals.json müssen in der Spec vorkommen")
    lint.add_argument("--out", help="Befunde zusätzlich als JSON-Artefakt schreiben")
    lint.set_defaults(func=_cmd_lint)

    ver = sub.add_parser("verify", help="Allowlist + Produces-Signaturen gegen einen Worktree prüfen")
    ver.add_argument("--task-file", required=True)
    ver.add_argument("--worktree", required=True)
    ver.add_argument(
        "--base",
        help=(
            "Basis-Revision für git diff. Ohne --base wird die Allowlist NICHT geprüft "
            "(nicht stillschweigend als bestanden gewertet) — das Gesamtverdikt ist dann "
            "höchstens 'unverified', nie 'pass' (Fix D1)."
        ),
    )
    ver.add_argument("--out", help="Verify-Ergebnis zusätzlich als JSON-Artefakt schreiben (z. B. .skills/cache/tasks/verify-task-1.json)")
    ver.set_defaults(func=_cmd_verify)

    repo_arg = argparse.ArgumentParser(add_help=False)
    repo_arg.add_argument("--repo", default=".", help="Repo-Wurzel; Ablage unter .skills/cache/tasks/")
    cp = sub.add_parser("checkpoint", help="Review-Stand führen: init nach generate, status nach jedem Merge, mark nach einem Review")
    cp_sub = cp.add_subparsers(dest="action", required=True)
    cp_init = cp_sub.add_parser("init", parents=[repo_arg], help="review-state.json mit base = last_reviewed anlegen")
    cp_init.add_argument("--base", required=True, help="Git-Ref vor der ersten Task")
    cp_status = cp_sub.add_parser("status", parents=[repo_arg], help="checkpoint.json: ist ein Prüfpunkt fällig?")
    cp_status.add_argument("--after-task", type=int, required=True, help="ID der zuletzt gemergten Task")
    cp_status.add_argument("--tests-red", action="store_true", help="Gesamttests nach dem Merge rot")
    cp_mark = cp_sub.add_parser("mark", parents=[repo_arg], help="last_reviewed setzen, Lauf an runs anhängen")
    cp_mark.add_argument("--commit", required=True, help="Git-Ref nach dem Fix")
    cp_mark.add_argument("--run", required=True, help="Lauf-ID der Nachprüfung; none hängt nichts an")
    cp_mark.add_argument("--tasks", required=True, help="Kommagetrennte Task-IDs des Bereichs")
    cp.set_defaults(func=_cmd_checkpoint)

    fix = sub.add_parser("fix-task", help="Funde eines Prüfpunkts (findings.json von deep-review, verdicts.jsonl oder /code-review-Liste) als Fix-Task-Datei schreiben")
    fix.add_argument("--verdicts", required=True, help="findings.json (Spec 26, deep-review merge), verdicts.jsonl (Spec 26) oder JSON-Liste von /code-review-Funden")
    fix.add_argument("--out-dir", default=str(TASKS_DIR))
    fix.add_argument("--accept", help="Nummern von Funden, die der Nutzer freigegeben hat, durch Komma getrennt")
    fix.add_argument("--decline", help="Nummern von Funden, die der Nutzer abgelehnt hat, durch Komma getrennt")
    fix.set_defaults(func=_cmd_fix_task)

    esc = sub.add_parser("escalate", help="Das nächsthöhere Modell für eine Task in gate.json und ihrer Task-Datei setzen")
    esc.add_argument("--task", type=int, required=True, help="Task-ID")
    esc.add_argument("--out-dir", default=str(TASKS_DIR))
    esc.set_defaults(func=_cmd_escalate)

    log = sub.add_parser("log", help="Eine Zeile je Runde oder Prüfpunkt an .skills/subagent-dev/runlog.jsonl anhängen")
    log.add_argument("--repo", type=Path, default=Path("."), help="Repo-Wurzel; Ablage unter .skills/subagent-dev/")
    log.add_argument("--plan", required=True)
    target = log.add_mutually_exclusive_group(required=True)
    target.add_argument("--task", type=int, help="Task der Runde")
    target.add_argument("--checkpoint", help="Prüfpunkt (before, after, group, final)")
    log.add_argument("--model", required=True)
    log.add_argument("--reason", required=True)
    log.add_argument("--verdict", action="append", default=[], help="Verdikt; mehrfach angebbar")
    log.add_argument("--subagent-tokens", type=int, default=None, help="aus der Rückmeldung des Agent-Werkzeugs; fehlt -> null")
    log.add_argument("--findings", type=int, default=None, help="Funde des Prüfpunkts")
    log.add_argument("--finding-task", type=int, default=None, help="Task, deren Dateien die Funde betreffen")
    log.set_defaults(func=_cmd_log)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
