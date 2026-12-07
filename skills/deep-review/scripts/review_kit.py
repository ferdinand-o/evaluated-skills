#!/usr/bin/env python3
"""deep-review: Paketplan, Gegenstellen und Abdeckung für `/code-review`. Tier 1: nur Stdlib.

Das Skript reviewt nichts. Es schneidet einen Bereich `BASIS..ZIEL` nach einer festen
Schnittregel in Pakete, schreibt den Plan nach `.skills/cache/deep-review/<lauf>/plan.json`
und nimmt später die Ergebnisse je Paket an (Spec 26). Zielcode wird nie importiert oder
gestartet. Git schreibt nur Objekte und Refs unter `refs/deep-review/<lauf>/` (die
Hilfscommits der Paket-Bereiche, gebaut über einen temporären Index; der Vergleich mit dem
Arbeitsbaum läuft auf einer Kopie des Index); HEAD, Index und Arbeitsbaum des Nutzers
bleiben unberührt (E6).

Stand Task 7: Lauf-ID, JSON-Schreiber, Zählung über `git diff --numstat --no-renames`
ab der Merge-Basis, Einordnung (reviewt oder `not_reviewed` mit Grund), Schnittregel mit
Spannen in großen Dateien (`split_file_spans`, Spec 28), `build_plan`, der Pfad-Modus
(`build_path_plan`, Spec 28: die Dateien eines Pfads am Ziel als neu), Paket-Bereiche (`make_packet_range`), `cleanup` und die Gegenstellen für
Python (`collect_python`; Zielcode nur per `ast` gelesen) und Delphi (`collect_delphi`,
Text-Scanner über `mask_pascal`), beide aus Git am ZIEL, mit `render_block` und
`write_counterparts` (Spec 28: die Gegenstellen sammelt `plan` einmal und legt sie je Datei
im Laufordner ab, `store_collected`/`load_collected`; die Stufe je Paket steht als `level`
im Plan); dazu die Datei-Schlüssel (`file_keys`) und die Folgeläufe
(`apply_since`, `plan_since`); `record` (Ergebnis je Paket), `merge` (`findings.json`),
`report` (`report.md` bis vor `## Einordnung`, `render_report`/`write_report`; Spec 28),
`audit` (`audit.json`, vergleicht den Bericht Text gegen Text mit `render_report`) und `main`
mit den Unterbefehlen

    plan --range R [--profile P] [--focus F] [--level S] [--verify] [--split-at N]
         [--since L[,L…]] [--soll-file D] [--with-tests]
    plan --path P[,P…] [--target Z] [--profile P] [--focus F] [--level S] [--verify]
         [--soll-file D] [--with-tests]
    counterparts --run L
    record --run L --packet ID --tool T [--no-block] DATEI|-
    merge --run L
    verify --run L
    verdict --run L --number N DATEI|-
    report --run L
    audit --run L [--report D]
    cleanup (--run L | --stale [--run L])

je mit `--repo` (Default: aktueller Ordner). Exit 0 bei Erfolg, 1 bei einem Fehler mit
Meldung auf stderr und bei `audit` mit Lücke (audit.json ist dann trotzdem geschrieben),
2 bei falschem Aufruf (argparse).
"""

from __future__ import annotations

import argparse
import ast
import bisect
import contextlib
import copy
import datetime as dt
import fnmatch
import functools
import hashlib
import importlib.util
import io
import json
import math
import os
import posixpath
import re
import secrets
import shlex
import shutil
import socket
import string
import subprocess
import sys
import tempfile
import time
import tokenize
import warnings
from collections import Counter, deque
from pathlib import Path, PurePath, PurePosixPath
from typing import NamedTuple

# Grenzwerte (Spec 26, E7). Der Report nennt sie.
SPLIT_AT = 800            # bis hierher ein Paket über den Originalbereich
PACKET_SIZE = 600         # obere Paketgröße beim Teilen (kleiner von diesem Wert und split_at)
PATH_SPLIT_AT = 6000      # Pfad-Modus: bis hierher Zeilen der Pfad-Dateien ein Paket
PATH_PACKET_SIZE = 3000   # Pfad-Modus: obere Paketgröße beim Teilen
SPAN_MIN_SHARE = 0.25     # Spanne vor Definition/Leerzeile nur ab diesem Anteil von packet_size
BLOCK_MAX_CHARS = 30000   # Gegenstellen-Block je Paket
MERGE_LINE_GAP = 3        # Funde derselben Datei mit höchstens diesem Abstand vereinigen
RAISE_DEPTH = 2           # raise-Stellen transitiv im selben Modul
FACTORY_DEPTH = 2         # raise fabrik(...): Fabriken in Fabriken so tief auf ihren Typ auflösen
FLAG_DEPTH = 4            # Weg eines Schlüsselwort-Arguments durch die Gegenstellen
AMBIGUOUS_MAX = 3         # mehr gleichnamige Definitionen ohne Importbezug: nicht raten
EXTERNAL = "extern"       # Empfänger eines Attribut-Aufrufs ist ein Modul außerhalb des Repos
EINORDNUNG_MAX_LINES = 8  # Anti-Zeremonie (`split: false`): Textzeilen ab `## Einordnung`

SKILL_NAME = "deep-review"
SCHEMA_VERSION = 1
RESERVED_META = ("skill", "schema")
# `_meta.generated` nennt das Kommando relativ zum Skill-Ordner (`python scripts/review_kit.py
# <befehl> …`), so wie man es dort erneut eintippt (docs/artifact-header.md). Ein Repo-Pfad
# gälte nur in diesem Repo, nicht in einer Plugin-Installation oder Projekt-Kopie.
SCRIPT_CMD = "python scripts/review_kit.py"
CACHE_DIR = PurePosixPath(".skills/cache/deep-review")
# Legt `plan` in den Cache-Ordner, wenn sie fehlt: `*` blendet die Läufe und sich selbst aus
# Git aus. Die .gitignore des Repos bleibt unberührt.
CACHE_IGNORE = ".gitignore"
CACHE_IGNORE_TEXT = "*\n"
# Damit kündigt `plan` die Datei an, wenn es sie anlegt (docs/artifact-header.md,
# Bootstrap-Regel: der erste Lauf nennt, was er anlegt, mit Pfad).
CACHE_CREATED = f"Angelegt: {(CACHE_DIR / CACHE_IGNORE).as_posix()} (ignoriert den Cache)"
DEFAULT_RANGE = "HEAD"    # ohne Bereich: der letzte Commit
MODES = ("range", "path")  # `mode` im Plan; ohne Feld gilt `range` (Spec 26, E8)
# Dieselbe Pathspec wie subagent-dev (plan_to_tasks.py, changed_lines); `numstat` ruft git
# immer aus der Repo-Wurzel auf, `.` ist also das ganze Repo. Der Unterschied bleibt die
# Basis: subagent-dev zählt `since..HEAD` direkt gegen BASIS (aus seinem Arbeitsordner),
# hier wird ab der Merge-Basis gezählt — ist BASIS weitergelaufen, zählt subagent-dev dessen
# neuere Änderungen mit, dieser Zähler nicht.
DIFF_PATHSPEC = (".", ":(exclude).skills")
GIT_TIMEOUT = 120         # Sekunden je git-Aufruf

# Paket-Bereiche (E6): Hilfscommits nur unter REF_ROOT/<lauf>/<id>/{von,bis}, mit fester
# Identität, gebaut über einen temporären Index.
REF_ROOT = "refs/deep-review"
HELPER_NAME = "deep-review"
HELPER_EMAIL = "deep-review@localhost"
RUN_ID_RE = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}-[0-9a-f]{7}-[0-9a-z]{4}")
RUN_STAMP_CHARS = len("2026-01-01-000000")   # Zeitteil der Lauf-ID (UTC, sekundengenau)
# Stand einer Datei in `file_keys` (`base_blob`, `target_blob`): `<modus>:<blob-SHA>`, sonst
# eine Marke.
BLOB_FIELDS = ("base_blob", "target_blob")
ABSENT_MARK = "absent"                        # die Datei fehlt in diesem Baum
GITLINK_MARK = "gitlink:"                     # Submodul: Marke plus Commit-SHA
NOTE_TARGET_NOT_HEAD = "target_not_head"
NOTE_WORKTREE_DIFFERS = "worktree_differs"
NOTE_WORKTREE_UNKNOWN = "worktree_unknown"
PACKET_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
# Pfade je git-Aufruf als Pathspecs: unter der Grenze von cmd.exe (8191 Zeichen) und der
# Windows-Kommandozeile (32767), mit Platz für git und die übrigen Argumente.
ARG_CHUNK_CHARS = 8000
LOCK_NAME = "plan.lock"   # Sperrdatei im Laufordner, solange plan.json geändert wird
BREAK_SUFFIX = ".break"   # Brechsperre plan.lock.break: nur ihr Halter entfernt eine tote Sperre
LOCK_WAIT = 600           # Sekunden, die ein Aufruf auf die Sperre wartet
LOCK_POLL = 0.05          # Sekunden zwischen zwei Versuchen
MESSAGE_CACHE_SIZE = 64   # Commit-Messages so vieler Bereiche je Prozess zwischenspeichern

PROFILES = ("standard", "checkpoint")
FOCI = ("bugs", "security", "quality")
# Stufe je Paket für `/code-review <stufe>` (Spec 28, Ablauf Schritt 2): Standard je Profil aus
# der Sonde B; `max` nur mit ausdrücklichem `--level max`. Ein Plan ohne `level` (Spec 26)
# liest sich mit dem Standard seines Profils (`plan_level`, E8).
LEVELS = ("low", "medium", "high", "xhigh", "max")
PROFILE_LEVELS = {"standard": "medium", "checkpoint": "high"}
# Marke je Paket (Spec 28, Ablauf Schritt 3): `dr-<paket>-<MARKER_HEX Hexzeichen>`. Sie steht in
# `plan.json` beim Paket und als letzte Zeile von `packets/<id>.prompt.md`.
MARKER_HEX = 6
VERDICTS = ("bestätigt", "widerlegt", "unklar")   # Urteile von `verdict` (Spec 28, Schritt 6)
VERIFY_DIR = "verify"        # Prüfaufträge `verify/<n>.md` im Laufordner
VERDICTS_DIR = "verdicts"    # Urteile `verdicts/<fund-identität>.json` im Laufordner
FINDING_KEY_CHARS = 16       # Länge der Fund-Identität (Hex) in einem Urteil
VERIFY_ORDER_RE = re.compile(r"[0-9]+\.md")          # ein Prüfauftrag in `verify/`
VERIFY_KEY_RE = re.compile(r"\| finding: ([0-9]+) \| key: ([0-9a-f]+) -->")   # seine Kopfzeile
# Aus welchen Profilen ein Folgelauf (`--since`) übernimmt: Beide Profile reviewen denselben
# Bereich; checkpoint hat als Soll die Datei aus `--soll-file` (Pflicht) statt der
# Commit-Messages, ein Soll mindestens so genau. Also übernimmt standard aus beiden,
# checkpoint nur aus checkpoint (ein standard-Lauf hatte nur die Commit-Messages).
SINCE_PROFILES = {"standard": ("standard", "checkpoint"), "checkpoint": ("checkpoint",)}

RUN_SUFFIX_CHARS = string.ascii_lowercase + string.digits
RUN_SUFFIX_LEN = 4
SHORT_SHA_LEN = 7

# Einordnung (Spec 26, Ablauf Schritt 2): Dateien ohne Quellcode werden nie reviewt,
# Testdateien nur mit --with-tests. Die Python-Muster und die Testordner gelten ohne
# Rücksicht auf Groß/Klein; die Delphi-Regel steht bei TEST_PAS_WORD.
DOC_SUFFIXES = frozenset({".md", ".markdown", ".rst"})
DOC_NAMES = frozenset({"NEWS", "CHANGES", "CHANGELOG", "AUTHORS", "LICENSE", "COPYING"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".svg", ".webp",
                            ".tif", ".tiff"})
PROJECT_SUFFIXES = frozenset({".dproj", ".res"})
TEST_NAME_PATTERNS = ("test_*.py", "*_test.py")
# `.pas` nach Gliedern, auf den Namen ohne Endung: Er wird an `.` und `_` geteilt, jedes Stück
# in Wörter — ein großgeschriebenes Wort (`Test`), eine Folge von Großbuchstaben, die vor einem
# solchen Wort endet (`HTMLTest` → `HTML`, `Test`), sonst die ganze Folge (`FooTEST` → `Foo`,
# `TEST`), und Ziffern für sich (`MyTest2` → `My`, `Test`, `2`). Eine Testdatei ist es, wenn ein
# Glied `Test` oder `Tests` heißt, Groß/Klein egal: `MyApp.Tests.Utils`, `App.Test.Core`,
# `Foo_Test_Helpers`, `MyTestsUnit`, `FooTEST`, `HTMLTest`, `Test`. Sonst nicht — `Testament`,
# `TestimonialService`, `Testing`, `LATEST`, `CONTEST`, `Latest` sind keine Testdateien.
TEST_PAS_SPLIT = re.compile(r"[._]")
TEST_PAS_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
TEST_PAS_SEGMENTS = frozenset({"test", "tests"})
TEST_DIRS = frozenset({"tests", "unittests"})

REASON_DOC = "keine Quelldatei: Doku"
REASON_IMAGE = "keine Quelldatei: Bild"
REASON_PROJECT = "keine Quelldatei: Delphi-Projekt oder Ressource"
REASON_TEST = "Testdatei: nur mit --with-tests"
REASON_NOT_UTF8 = "Pfad ist kein UTF-8"
REASON_SOURCE_NOT_UTF8 = "Quelldatei mit Nicht-UTF-8-Pfad — nicht reviewt"


class KitError(RuntimeError):
    """Ein Schritt ist gescheitert — mit einer Ursache, die der Nutzer versteht."""


# --- Git ----------------------------------------------------------------------------------

class GitError(KitError):
    """git lief, endete aber mit Exit ≠ 0. `returncode` und `detail` (stderr) bleiben
    erhalten, damit Aufrufer nur die Fälle umdeuten, die sie kennen."""

    def __init__(self, message: str, returncode: int, detail: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.detail = detail


def _git(repo: Path, *args: str, env: dict | None = None, stdin: bytes | None = None) -> str:
    """git-Aufruf, der bei Fehlschlag wirft. Ausgabe als UTF-8, nie geraten; Bytes, die kein
    UTF-8 sind, bleiben als Surrogate erhalten (`os.fsdecode`-Form). `env` ersetzt die
    Umgebung (None: die des Prozesses), `stdin` geht als Bytes an git (None: leer).
    Fehlerarten wie bei `_git_bytes`."""
    return _git_bytes(repo, *args, env=env, stdin=stdin).decode("utf-8", errors="surrogateescape")


def _git_bytes(repo: Path, *args: str, env: dict | None = None,
               stdin: bytes | None = None) -> bytes:
    """Wie `_git`, aber die Ausgabe als Bytes — für Blob-Inhalte (`cat-file --batch`), die
    sonst einmal als Text und einmal als Bytes im Speicher lägen.

    Drei Fehlerarten mit eigener Meldung: git startet nicht (fehlt, Ordner fehlt) — KitError
    „konnte nicht gestartet werden"; Zeitgrenze — KitError „abgebrochen"; Exit ≠ 0 —
    GitError mit git's eigener Meldung."""
    feed = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    try:
        done = subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, env=env,
            timeout=GIT_TIMEOUT, check=False, **feed,
        )
    except subprocess.TimeoutExpired:
        raise KitError(f"git {' '.join(args)} nach {GIT_TIMEOUT} s abgebrochen") from None
    except (OSError, subprocess.SubprocessError) as exc:
        raise KitError(f"git {' '.join(args)} konnte nicht gestartet werden: {exc}") from exc
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        detail = stderr or f"Exit {done.returncode}"
        raise GitError(f"git {' '.join(args)} fehlgeschlagen: {detail}", done.returncode, detail)
    return done.stdout


class UnknownRevision(KitError):
    """Die Revision gibt es nicht oder sie ist kein Commit (Exit 1 von
    `rev-parse --verify --quiet`) — der einzige Fehler von `_commit`, den Aufrufer umdeuten
    dürfen."""


def _toplevel(repo) -> Path:
    """Repo-Wurzel zu `repo` (auch aus einem Unterordner). Kein Repo: KitError mit git's
    Meldung, nie „Revision unbekannt"."""
    repo = Path(repo)
    if not repo.is_dir():
        raise KitError(f"kein Git-Repository: Ordner {repo} fehlt")
    try:
        return Path(_git(repo, "rev-parse", "--show-toplevel").strip())
    except GitError as exc:
        raise KitError(f"kein Git-Repository: {repo} ({exc.detail})") from None


def _commit(repo: Path, rev: str) -> str:
    """SHA des Commits zu `rev`. Nur „gibt es nicht oder ist kein Commit" (Exit 1 von
    `rev-parse --verify --quiet`) heißt „unbekannt" (`UnknownRevision`); jeder andere
    Fehler behält seine Ursache."""
    if not rev or rev.startswith("-"):
        raise KitError(f"ungültige Revision: {rev!r}")
    try:
        return _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()
    except GitError as exc:
        if exc.returncode == 1:
            raise UnknownRevision(f"Revision {rev!r} unbekannt oder kein Commit") from None
        raise


def _empty_tree(repo: Path) -> str:
    """SHA des leeren Baums im Hash-Format dieses Repos; schreibt nichts."""
    return _git(repo, "hash-object", "-t", "tree", "--stdin").strip()


class Span(NamedTuple):
    """Ein aufgelöster Bereich. `base..target` wird gezählt und reviewt (wie
    `git diff BASIS...ZIEL`): `base` ist die Merge-Basis, beim Wurzel-Commit der leere Baum.
    `log_base` ist die aufgelöste BASIS für die Commit-Messages (`git log log_base..target`);
    beim Wurzel-Commit None, die Messages liefert dann `git log target`."""
    base: str
    target: str
    log_base: str | None


class Numstat(NamedTuple):
    """Rückgabe von `numstat`: geänderte Zeilen je Datei und der Bereich, über den gezählt
    wurde — einmal aufgelöst, damit Plan und Lauf-ID denselben Commit meinen."""
    counts: dict
    span: Span


def _requested_range(rng) -> str:
    """Der Bereich, wie der Auftrag ihn meint: None heißt der letzte Commit. Die einzige
    Stelle, an der dieser Standard gilt."""
    rng = DEFAULT_RANGE if rng is None else rng
    if not isinstance(rng, str) or not rng.strip():
        raise KitError(f"leerer Bereich {rng!r} — gib BASIS..ZIEL oder eine Revision an")
    return rng


def range_text(span: Span) -> str:
    """`range` für Plan und Pakete, das `split_range` wieder zu demselben Span auflöst:
    `<merge-basis>..<ziel>` als SHAs; beim Wurzel-Commit nur `<ziel>` — der leere Baum ist
    kein Commit und ginge in `A..B` nicht."""
    return span.target if span.log_base is None else f"{span.base}..{span.target}"


SHALLOW_HINT = "flacher Klon: Basis fehlt, git fetch --unshallow oder Bereich angeben"


def _is_shallow(repo: Path) -> bool:
    return _git(repo, "rev-parse", "--is-shallow-repository").strip() == "true"


def _shallow_cuts(repo: Path, shas) -> bool:
    """Liegt hinter einem der Commits `shas` (eine Liste) eine Grenze eines flachen Klons
    (`git rev-parse --is-shallow-repository`, Grenzen in `.git/shallow`)? Grenze heißt: der
    Commit steht in der Grenzdatei, und sein Objekt nennt einen Elter (`git cat-file`) — git
    führt bei `--depth 1` auch Wurzel-Commits dort, hinter ihnen fehlt aber nichts. Gesucht
    wird über alles, was `git rev-list` von `shas` aus erreicht. Ist die Grenzdatei nicht
    lesbar, gilt der flache Klon als abgeschnitten — lieber der Hinweis als eine falsche
    Basis."""
    if not _is_shallow(repo):
        return False
    shallow = Path(_git(repo, "rev-parse", "--git-path", "shallow").strip())
    try:
        listed = set((repo / shallow).read_text(encoding="ascii", errors="replace").split())
    except OSError:
        return True
    reached = listed & set(_git(repo, "rev-list", *shas, "--").split())
    for sha in sorted(reached):
        head = _git(repo, "cat-file", "commit", sha).split("\n\n", 1)[0]
        if any(line.startswith("parent ") for line in head.splitlines()):
            return True
    return False


def _shallow_boundary(repo: Path, sha: str) -> bool:
    """Ist `sha` selbst die Grenze eines flachen Klons (`_shallow_cuts`)? Er hat in Git dann
    keine Eltern, ist aber kein Wurzel-Commit."""
    return _shallow_cuts(repo, [sha])


def split_range(repo: Path, rng) -> Span:
    """`BASIS..ZIEL` → Span. Eine einzelne Revision `X` heißt `X^..X`, beim Wurzel-Commit
    leerer Baum..X; ohne Bereich (None) der letzte Commit `HEAD`. Bei zwei Punkten wird ab
    der Merge-Basis gezählt. Drei Punkte sind abgelehnt — zwei Punkte zählen schon so. Ein
    schon aufgelöster `Span` kommt unverändert zurück, ohne git: So lösen die Sammler und die
    Datei-Schlüssel in `build_plan` den Bereich nicht ein zweites Mal auf. Die Grenze eines
    flachen Klons ist kein Wurzel-Commit: Fehlt dort die Basis, ist das ein KitError
    (`SHALLOW_HINT`), nie der leere Baum. Finden BASIS und ZIEL keine Merge-Basis, kommt
    `SHALLOW_HINT` nur, wenn von einem der beiden aus eine Grenze erreichbar ist
    (`_shallow_cuts`), sonst „keine gemeinsame Basis"."""
    if isinstance(rng, Span):
        return rng
    rng = _requested_range(rng)
    if "..." in rng:
        raise KitError("Bereich mit '...' nicht unterstützt — gib BASIS..ZIEL an")
    if ".." not in rng:
        target = _commit(repo, rng)
        parents = _git(repo, "rev-list", "--parents", "-n", "1", target).split()[1:]
        if not parents:
            if _shallow_boundary(repo, target):
                raise KitError(f"Bereich {rng!r}: {SHALLOW_HINT}")
            return Span(_empty_tree(repo), target, None)
        return Span(parents[0], target, parents[0])
    base_rev, target_rev = rng.split("..", 1)
    log_base, target = _commit(repo, base_rev or "HEAD"), _commit(repo, target_rev or "HEAD")
    try:
        merge_base = _git(repo, "merge-base", log_base, target).strip()
    except GitError as exc:
        if exc.returncode == 1:
            why = (SHALLOW_HINT if _shallow_cuts(repo, [log_base, target])
                   else "BASIS und ZIEL haben keine gemeinsame Basis")
            raise KitError(f"Bereich {rng!r}: {why}") from None
        raise
    return Span(merge_base, target, log_base)


def _is_utf8(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _escaped(path: str) -> str:
    """Ein Pfad mit Surrogaten in lesbarer, schreibbarer Form: `caf\\xe9.png`."""
    return path.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="backslashreplace")


def numstat(repo, rng):
    """Geänderte Zeilen je Datei im Bereich: hinzugefügte plus gelöschte, nach Pfad sortiert.

    `git diff --numstat --no-renames MERGE-BASIS ZIEL` aus der Repo-Wurzel, auch wenn `repo`
    ein Unterordner ist: eine Umbenennung ist eine gelöschte und eine neue Datei;
    Binärdateien zählen 0; `.skills/` schließt dieselbe Pathspec aus wie subagent-dev. Pfade
    sind repo-relativ in POSIX-Form, wie Git sie ausgibt; ein Pfad, der kein UTF-8 ist,
    trägt Surrogate (`os.fsdecode`-Form) — `build_plan` führt ihn unter `not_reviewed`.
    Rückgabe: `Numstat(counts, span)`."""
    repo = _toplevel(repo)
    span = split_range(repo, rng)
    out = _git(repo, "diff", "--numstat", "--no-renames", "--no-textconv", "--no-ext-diff",
               "-z", span.base, span.target, "--", *DIFF_PATHSPEC)
    counts: dict[str, int] = {}
    for record in out.split("\0"):
        if not record:
            continue
        added, deleted, path = record.split("\t", 2)
        lines = 0 if "-" in (added, deleted) else int(added) + int(deleted)
        counts[path] = counts.get(path, 0) + lines
    return Numstat(dict(sorted(counts.items())), span)


# --- Einordnung und Schnittregel -------------------------------------------------------------

def classify(path, with_tests):
    """None, wenn die Datei reviewt wird; sonst der Grund für `not_reviewed`.

    Ohne Quellcode (nie reviewt): Doku (Markdown, reStructuredText, `NEWS` und Verwandte
    ohne Endung), Bilder, `.dproj`, `.res`. Tests nur mit `with_tests` — so lief die
    Messung: `test_*.py`, `*_test.py` und Dateien unter `tests/` oder `unittests/` ohne
    Rücksicht auf Groß/Klein; `.pas`, wenn ein Glied des Namens (geteilt an `.`, `_` und
    Wortgrenzen, Regel bei `TEST_PAS_WORD`) `Test` oder `Tests` heißt
    (`MyApp.Tests.Utils.pas`, `FooTEST.pas` ja, `Testament.pas`, `LATEST.pas` nein)."""
    pure = PurePosixPath(path)
    suffix = pure.suffix.lower()
    if suffix in DOC_SUFFIXES or pure.name.upper() in DOC_NAMES:
        return REASON_DOC
    if suffix in IMAGE_SUFFIXES:
        return REASON_IMAGE
    if suffix in PROJECT_SUFFIXES:
        return REASON_PROJECT
    if with_tests:
        return None
    name = pure.name.lower()
    is_test = (
        any(fnmatch.fnmatchcase(name, pattern) for pattern in TEST_NAME_PATTERNS)
        or (suffix == ".pas" and any(word.lower() in TEST_PAS_SEGMENTS
                                     for piece in TEST_PAS_SPLIT.split(pure.stem)
                                     for word in TEST_PAS_WORD.findall(piece)))
        or any(part.lower() in TEST_DIRS for part in pure.parts[:-1])
    )
    return REASON_TEST if is_test else None


def _check_packet_size(packet_size) -> int:
    if not isinstance(packet_size, int) or isinstance(packet_size, bool) or packet_size < 1:
        raise KitError(f"packet_size muss eine positive Zahl sein, nicht {packet_size!r}")
    return packet_size


def cut_packets(files, packet_size, repo=None, rng=None):
    """Pakete nach der Schnittregel (Spec 26, Ablauf Schritt 2; Spannen Spec 28).

    `files`: Dict Pfad → geänderte Zeilen oder Paare (Pfad, Zeilen). Dateien nach Pfad
    sortiert und nach Verzeichnis gruppiert, Gruppen in der Reihenfolge ihres ersten
    Auftretens. Gruppen füllen der Reihe nach Pakete bis `packet_size`; ein Paket nimmt
    mehrere Verzeichnisse auf. Eine Gruppe über `packet_size` wird an Dateigrenzen geteilt.
    Eine Datei über `packet_size` ist ein eigenes Paket — mit `repo` und `rng` (der Bereich,
    auch ein `Span`) wird sie in Spannen geteilt (`split_file_spans`), und jede Spanne ist ein
    eigenes Paket mit `spans` = `[{"file", "lines": [von, bis]}]` und den geänderten Zeilen
    der Spanne; ergibt das Teilen nur eine Spanne, bleibt die Datei ganz. Vorrang: Datei ganz
    vor Verzeichnis zusammen vor Paketgröße. IDs `p1`, `p2`, … in dieser Reihenfolge.

    Rückgabe: Liste von {"id", "files", "changed_lines"} (Spannen-Pakete dazu `spans`)."""
    _check_packet_size(packet_size)
    items = files.items() if isinstance(files, dict) else files
    groups: dict[str, list[tuple[str, int]]] = {}
    for path, lines in sorted((str(p), int(n)) for p, n in items):
        groups.setdefault(PurePosixPath(path).parent.as_posix(), []).append((path, lines))

    # Ein Element: (Pfad, geänderte Zeilen, Spanne (von, bis) oder None für die ganze Datei).
    chunks: list[list[tuple]] = []
    current: list[tuple] = []
    size = 0

    def close() -> None:
        nonlocal current, size
        if current:
            chunks.append(current)
        current, size = [], 0

    for group in groups.values():
        total = sum(n for _, n in group)
        if total <= packet_size:
            if size + total > packet_size:
                close()
            current.extend((path, lines, None) for path, lines in group)
            size += total
            continue
        close()
        for path, lines in group:
            if lines > packet_size:
                close()
                spans = [] if repo is None else _file_spans(repo, rng, path, packet_size)
                if len(spans) > 1:
                    chunks += [[(path, count, lines_range)] for lines_range, count in spans]
                else:
                    chunks.append([(path, lines, None)])
                continue
            if size + lines > packet_size:
                close()
            current.append((path, lines, None))
            size += lines
    close()
    packets = []
    for i, chunk in enumerate(chunks, 1):
        packet = {"id": f"p{i}", "files": list(dict.fromkeys(p for p, _n, _s in chunk)),
                  "changed_lines": sum(n for _p, n, _s in chunk)}
        spans = [{"file": p, "lines": list(s)} for p, _n, s in chunk if s is not None]
        if spans:
            packet["spans"] = spans
        packets.append(packet)
    return packets


def _pack(files, focus, split_at, packet_size, repo=None, rng=None):
    """Die Pakete eines Plans — die eine Stelle der Packregel für `build_plan` und
    `apply_since`. `files`: Dict Pfad → geänderte Zeilen der zu reviewenden Dateien, in
    Plan-Reihenfolge. Über `split_at` Zeilen und nicht Fokus `security`: die Pakete von
    `cut_packets` mit `packet_size` (mit `repo` und `rng` große Dateien in Spannen), wenn es
    mehr als eines sind; sonst ein Paket mit allen Dateien, `p1` (bei Fokus `security` `s1`).
    Keine Datei: keine Pakete. Rückgabe: Liste von {"id", "files", "changed_lines"} (dazu
    `spans` bei Spannen-Paketen) ohne `range`; mehr als ein Paket heißt geteilt."""
    if not files:
        return []
    changed = sum(files.values())
    if focus != "security" and changed > split_at:
        cut = cut_packets(files, packet_size, repo, rng)
        if len(cut) > 1:
            return cut
    return [{"id": "s1" if focus == "security" else "p1", "files": list(files),
             "changed_lines": changed}]


# --- Spannen in großen Dateien (Spec 28, Ablauf Schritt 2) ----------------------------------
#
# Eine Spanne ist ein Zeilenbereich der Datei am ZIEL (1-basiert, inklusiv). Gewicht einer
# Zeile: 1, wenn sie am ZIEL hinzugefügt ist; die gelöschten Zeilen eines Hunks zählen an
# seinem Anker (die erste Zeile des Hunks am ZIEL, bei einer reinen Löschung die Zeile danach).
# Dieselbe Regel baut `von`: Zeilen der Spanne auf dem Stand der Basis, der Rest am ZIEL.

HUNK_RE = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")   # a,b → c,d
SPAN_LINE_RE = re.compile(rb"[^\n]*\n|[^\n]+\Z")       # Zeilen wie git sie zählt, mit Zeilenende
PAS_IMPLEMENTATION_RE = re.compile(r"\s*implementation\b", re.IGNORECASE)
# Routine der obersten Ebene: Kopf in Spalte 0 (lokale Routinen sind eingerückt).
PAS_ROUTINE_HEAD_RE = re.compile(
    r"(?:class\s+)?(?:procedure|function|constructor|destructor|operator)\b", re.IGNORECASE)
REGULAR_MODES = ("100644", "100755")


class _FileDiff(NamedTuple):
    """Eine Datei im Bereich: ihre Zeilen am ZIEL und an der Basis (Bytes mit Zeilenende) und
    die Hunks `(a, b, c, d)` aus `@@ -a,b +c,d @@` von `git diff -U0`."""
    target: list
    base: list
    hunks: list


def _diff_hunks(repo: Path, span: Span, files) -> dict:
    """Die Hunks `(a, b, c, d)` aus `@@ -a,b +c,d @@` je Datei am ZIEL — die eine Stelle, an
    der `git diff -U0 BASIS ZIEL -- <dateien>` läuft (Pathspecs in Stücken), ohne
    Umbenennungen, externe Diffs, Textconv und Farbe, mit festen Präfixen `a/` `b/` gegen
    `diff.noprefix` und `--inter-hunk-context=0` gegen `diff.interHunkContext` (sonst zählten
    Kontextzeilen zwischen zwei Hunks als geändert). Ein Hunk-Parser (`HUNK_RE`) für die
    Sammler (`_changed_lines`) und die Spannen (`_file_diff`). Eine gelöschte Datei fehlt."""
    hunks: dict[str, list] = {}
    for chunk in _literal_chunks(files):
        out = _git(repo, "diff", "-U0", "--inter-hunk-context=0", "--no-renames",
                   "--no-ext-diff", "--no-textconv", "--no-color", "--src-prefix=a/",
                   "--dst-prefix=b/", span.base, span.target, "--", *chunk)
        current, header = None, False
        for line in out.split("\n"):
            if line.startswith("diff --git "):
                current, header = None, True
            elif header and line.startswith("+++ "):
                name = _unquote_path(line[4:])
                current = name[2:] if name.startswith("b/") else None
            elif line.startswith("@@"):
                header = False
                match = HUNK_RE.match(line)
                if match and current is not None:
                    hunks.setdefault(current, []).append(
                        (int(match[1]), int(match[2] or 1), int(match[3]), int(match[4] or 1)))
    return hunks


def _file_diff(repo: Path, span: Span, path: str, memo=None):
    """`_FileDiff` von `path` über `span`, aus Git (nie aus dem Arbeitsbaum); None, wenn die
    Datei am ZIEL keine reguläre Datei ist (fehlt, Symlink, Submodul) oder an der Basis da,
    aber keine reguläre Datei (Symlink, Submodul: ein Typwechsel wird nicht in Spannen
    geteilt, die Datei bleibt ein ganzes Paket). Fehlt sie an der Basis, gilt jede Zeile als
    neu.

    `memo`: ein Dict, das der Aufrufer für einen Lauf anlegt (`write_counterparts`: je
    Spannen-Paket `von` aus demselben Diff) — kein Speicher im Modul. Basis und Ziel werden
    darin je Revision einmal aufgelöst (`_base_object`), der Diff steht unter
    `(Basis-SHA, Ziel-SHA, Pfad)`; ein Ref-Name meint so in jedem Lauf seinen Commit von dann.
    Ohne `memo` wird jedes Mal neu gerechnet. Das Ergebnis wird nicht verändert."""
    path = str(path)
    if memo is None:
        return _file_diff_at(repo, span.base, span.target, path)
    shas = []
    for rev in (span.base, span.target):
        if ("rev", rev) not in memo:
            memo[("rev", rev)] = _base_object(repo, rev)
        shas.append(memo[("rev", rev)])
    key = (*shas, path)
    if key not in memo:
        memo[key] = _file_diff_at(repo, *shas, path)
    return memo[key]


def _file_diff_at(repo: Path, base: str, target: str, path: str):
    """`_file_diff` ohne Memo: einmal aus Git gerechnet."""
    found = _tree_entries(repo, target, [path])
    if path not in found or found[path][1] != "blob" or found[path][0] not in REGULAR_MODES:
        return None
    before = _tree_entries(repo, base, [path])
    if path in before and before[path][0] not in REGULAR_MODES:
        return None                          # Typwechsel: keine Spannen
    base_sha = before[path][2] if path in before else None
    blobs = _blob_contents(repo, [found[path][2]] + ([base_sha] if base_sha else []))
    lines = SPAN_LINE_RE.findall(blobs[found[path][2]])
    if base_sha is None:
        return _FileDiff(lines, [], [(0, 0, 1, len(lines))] if lines else [])
    hunks = _diff_hunks(repo, Span(base, target, None), [path]).get(path, [])
    return _FileDiff(lines, SPAN_LINE_RE.findall(blobs[base_sha]), hunks)


def _anchor(c: int, d: int, n: int) -> int:
    """Zeile am ZIEL, an der die gelöschten Zeilen eines Hunks `+c,d` zählen (1…n)."""
    return min(max(c if d else c + 1, 1), n)


def _line_weights(diff: _FileDiff) -> list:
    """Geänderte Zeilen je Zeile am ZIEL, Index 1…n (Index 0 bleibt 0).

    Ausnahme ohne Gewicht: Hat die letzte Zeile der Basis kein Zeilenende und löscht ein Hunk
    genau diese eine Zeile, deren erste hinzugefügte Zeile dieselbe mit Zeilenende ist, ergänzt
    er dort nur das Zeilenende — git zählt das als gelöscht und neu, gewogen wird es mit 0
    (die übrigen Zeilen des Hunks, etwa angehängte, zählen). So entsteht keine Spanne, deren
    einzige Änderung diese Ergänzung wäre: Mitten in `von` braucht die Zeile ihr Zeilenende
    (`_von_content`), ihre Spanne allein hätte einen leeren Diff. Die Summe der Gewichte liegt
    dann um 2 unter der Zahl von `numstat`. Sichtbar bleibt die Ergänzung im Diff der Spanne,
    die die letzte Basis-Zeile enthält, wenn diese Spanne bis zum Dateiende reicht (dann steht
    die Zeile in `von` am Ende, ohne Zeilenende). Bekannte Grenze: Hängt das Ziel Zeilen an,
    die in einer späteren Spanne liegen, zeigt kein Paket-Diff die Ergänzung — `von` kann das
    fehlende Zeilenende mitten in der Datei nicht tragen; die angehängten Zeilen zeigt ihre
    Spanne."""
    n = len(diff.target)
    weights = [0] * (n + 1)
    last = diff.base[-1] if diff.base and not diff.base[-1].endswith(b"\n") else None
    for a, b, c, d in diff.hunks:
        newline_only = (last is not None and b == 1 and a == len(diff.base) and d
                        and diff.target[c - 1] == last + b"\n")
        for line in range(c + 1 if newline_only else c, c + d):
            weights[line] += 1
        if b and not newline_only:
            weights[_anchor(c, d, n)] += b
    return weights


def _definition_starts(path: str, data: bytes) -> list:
    """Zeilen, an denen eine Definition der obersten Ebene beginnt, sortiert: Python über
    `ast` (def, async def, class; mit Dekoratoren deren erste Zeile — nie importiert), Delphi
    über einen Zeilenscan des maskierten Texts (`mask_pascal`): Kopf einer Routine in Spalte 0
    nach `implementation`. Andere Sprachen und ein Python-Syntaxfehler: keine."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in PYTHON_SUFFIXES:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")      # etwa SyntaxWarning: nichts auf stderr
                tree = ast.parse(data, filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return []
        return sorted({min([node.lineno] + [d.lineno for d in node.decorator_list])
                       for node in tree.body if isinstance(node, (*_FUNCS, ast.ClassDef))})
    if suffix in DELPHI_SUFFIXES:
        starts, implementation = [], False
        for number, line in enumerate(mask_pascal(_pas_text(data)).split("\n"), 1):
            if not implementation:
                implementation = PAS_IMPLEMENTATION_RE.match(line) is not None
            elif PAS_ROUTINE_HEAD_RE.match(line):
                starts.append(number)
        return starts
    return []


def _cut_spans(weights: list, starts: list, blanks: list, packet_size: int) -> list:
    """Spannen `[von, bis]` über die Zeilen 1…n: ab dem Anfang so viele Zeilen, wie ihr Gewicht
    `packet_size` nicht übersteigt; geschnitten vor der letzten Definition darin (`starts`),
    sonst nach der letzten Leerzeile darin (`blanks`), sonst genau dort. Vor einer Definition
    und nach einer Leerzeile nur, wenn die Spanne dann mindestens `SPAN_MIN_SHARE` ×
    `packet_size` geänderte Zeilen trägt — keine Kleinst-Spanne (etwa nur die Importe vor der
    ersten Klasse) als eigenes Paket; die letzte Spanne der Datei darf kleiner sein. Jede
    Spanne trägt mindestens eine geänderte Zeile: Geschnitten wird nie vor der ersten
    geänderten Zeile der Spanne, und was nach der letzten geänderten Zeile kommt, gehört zur
    letzten Spanne. Eine einzelne Zeile über `packet_size` ist eine Spanne für sich."""
    n = len(weights) - 1
    changed = [line for line in range(1, n + 1) if weights[line]]
    prefix = [0]                                     # prefix[i]: Gewicht der Zeilen 1…i
    for line in range(1, n + 1):
        prefix.append(prefix[-1] + weights[line])
    least = SPAN_MIN_SHARE * packet_size
    spans, start = [], 1
    while start <= n:
        total, last = 0, start - 1
        while last < n and total + weights[last + 1] <= packet_size:
            last += 1
            total += weights[last]
        k = bisect.bisect_right(changed, last)
        if k == len(changed):            # keine geänderte Zeile mehr dahinter
            spans.append([start, n])
            break
        first = changed[bisect.bisect_left(changed, start)]   # erste geänderte Zeile ab start
        cut = None
        i = bisect.bisect_right(starts, last + 1)
        if i and starts[i - 1] > first and prefix[starts[i - 1] - 1] - prefix[start - 1] >= least:
            cut = starts[i - 1] - 1
        if cut is None:
            j = bisect.bisect_right(blanks, last)
            if j and blanks[j - 1] >= first and prefix[blanks[j - 1]] - prefix[start - 1] >= least:
                cut = blanks[j - 1]
        if cut is None:
            cut = max(last, first)
        if bisect.bisect_right(changed, cut) == len(changed):
            cut = n                          # der Rest trägt keine geänderte Zeile
        spans.append([start, cut])
        start = cut + 1
    return spans


def _file_spans(repo, rng, path, packet_size) -> list:
    """`split_file_spans` mit den geänderten Zeilen je Spanne: Liste von `((von, bis), n)`."""
    _check_packet_size(packet_size)
    repo = _toplevel(repo)
    span = split_range(repo, rng)
    path = str(path)
    diff = _file_diff(repo, span, path)
    if diff is None or not diff.target:
        return []
    weights = _line_weights(diff)
    blanks = [i for i, line in enumerate(diff.target, 1) if not line.strip()]
    spans = _cut_spans(weights, _definition_starts(path, b"".join(diff.target)), blanks,
                       packet_size)
    return [((a, b), sum(weights[a:b + 1])) for a, b in spans]


def split_file_spans(repo, rng, path, packet_size):
    """Zeilenbereiche `[von, bis]` (1-basiert, inklusiv, am ZIEL) einer Datei, je höchstens
    `packet_size` geänderte Zeilen (Spec 28, Ablauf Schritt 2). `rng` wie bei `numstat` (auch
    ein `Span`); gelesen wird aus Git, die Datei wird nie importiert oder gestartet.

    Geschnitten wird möglichst nahe an `packet_size` geänderten Zeilen: vor einer Definition
    der obersten Ebene (Python: `def`/`class` über `ast`; Delphi: Routine in Spalte 0 im
    implementation-Teil), fehlt eine, nach einer Leerzeile, sonst nach genau so vielen Zeilen,
    dass `packet_size` erreicht ist (bei einer neuen Datei: `packet_size` Zeilen). Gelöschte
    Zeilen zählen an ihrem Anker (erste Zeile des Hunks am ZIEL). Die Spannen decken die Datei
    lückenlos; unter `packet_size` ist es eine Spanne über die ganze Datei. Eine Datei, die am
    ZIEL fehlt, leer oder keine reguläre Datei ist, oder die an der Basis keine reguläre Datei
    ist (Symlink, Submodul — ihr Typ ändert sich im Bereich): `[]`, sie bleibt ein ganzes
    Datei-Paket, dessen Diff den Typwechsel vollständig zeigt."""
    return [list(lines) for lines, _count in _file_spans(repo, rng, path, packet_size)]


def _spans_valid(spans, files) -> bool:
    """Die eine Prüfung von `spans` (Plan und `render_block`): eine Liste (oder ein Tupel) von
    Objekten mit `file` (Text, einer der Pfade `files`) und `lines` `[von, bis]` (ganze Zahlen,
    1 ≤ von ≤ bis). null ist keine Liste."""
    if not isinstance(spans, (list, tuple)):
        return False
    for item in spans:
        lines = item.get("lines") if isinstance(item, dict) else None
        if not (isinstance(item, dict) and isinstance(item.get("file"), str)
                and item["file"] in files and isinstance(lines, (list, tuple)) and len(lines) == 2
                and all(_is_count(n) and n >= 1 for n in lines) and lines[0] <= lines[1]):
            return False
    return True


def _packet_spans(packet) -> dict:
    """Pfad → Liste `(von, bis)` aus `spans` eines Pakets; ohne `spans` leer (ganze Dateien)."""
    out: dict[str, list] = {}
    for item in packet.get("spans") or ():
        out.setdefault(str(item["file"]), []).append(tuple(item["lines"]))
    return out


def _in_spans(spans: dict, path: str, line) -> bool:
    """Liegt `line` von `path` in einer Spanne? Eine Datei ohne Spanne zählt ganz."""
    ranges = spans.get(str(path))
    return ranges is None or any(a <= line <= b for a, b in ranges)


def _span_entries(entries, spans: dict) -> list:
    """Die Gegenstellen-Einträge, deren Aufrufstelle (`file`, `line`) in einer Spanne liegt
    (`_in_spans`) — der eine Filter für `_stored_found` und `render_block`; ohne Spannen alle.
    Idempotent: zweimal gefiltert ist einmal gefiltert."""
    return [e for e in entries if _in_spans(spans, e["file"], e["line"])] if spans else list(entries)


def _spans_text(packet) -> str | None:
    """`datei:von-bis` je Spanne des Pakets, mit `, ` getrennt; None ohne Spanne."""
    spans = packet.get("spans") or ()
    return ", ".join(f"{s['file']}:{s['lines'][0]}-{s['lines'][1]}" for s in spans) or None


def _von_content(diff: _FileDiff, ranges) -> bytes:
    """Inhalt der Datei in `von` eines Spannen-Pakets: außerhalb der Spannen `ranges` der
    Stand am ZIEL, innerhalb der Stand der Basis — je Hunk die hinzugefügten Zeilen in der
    Spanne entfernt, die gelöschten zurück, wenn sein Anker in der Spanne liegt. Bei einer
    neuen Datei fehlen so genau die Zeilen der Spanne."""
    n = len(diff.target)

    def inside(line: int) -> bool:
        return any(a <= line <= b for a, b in ranges)

    out, pos = [], 1
    for a, b, c, d in diff.hunks:
        start = c if d else c + 1
        out += diff.target[pos - 1:start - 1]
        if b and inside(_anchor(c, d, n)):
            out += diff.base[a - 1:a - 1 + b]
        out += [diff.target[line - 1] for line in range(start, start + d) if not inside(line)]
        pos = start + d
    out += diff.target[pos - 1:]
    # Eine letzte Zeile ohne Zeilenende, die nun mitten im Text steht, bekommt eines.
    return b"".join(line if line.endswith(b"\n") or i == len(out) - 1 else line + b"\n"
                    for i, line in enumerate(out))


# --- Lauf-ID und JSON -------------------------------------------------------------------

_ISSUED: set[str] = set()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def new_run_id(sha):
    """Lauf-ID `<JJJJ-MM-TT>-<HHMMSS>-<kurz-sha>-<4 Zufallszeichen>` in UTC.

    UTC, damit IDs auch über eine Zeitumstellung in der Reihenfolge ihres Entstehens
    sortieren. Zwei IDs aus demselben Prozess sind nie gleich, auch nicht in derselben
    Sekunde; zwischen Prozessen sichert `build_plan` über das Anlegen des Laufordners ab."""
    short = str(sha).strip().lower()[:SHORT_SHA_LEN]
    if len(short) < SHORT_SHA_LEN or any(c not in string.hexdigits for c in short):
        raise KitError(f"kein Commit-SHA: {sha!r}")
    now = _now()
    if now.utcoffset() != dt.timedelta(0):
        raise KitError(f"Zeit für die Lauf-ID muss UTC sein, nicht {now!r}")
    stamp = now.strftime("%Y-%m-%d-%H%M%S")
    while True:
        suffix = "".join(secrets.choice(RUN_SUFFIX_CHARS) for _ in range(RUN_SUFFIX_LEN))
        run_id = f"{stamp}-{short}-{suffix}"
        if run_id not in _ISSUED:
            _ISSUED.add(run_id)
            return run_id


def _normalize(value):
    """Wert so, wie er als JSON gelesen zurückkäme: Pfad-Objekte als repo-relative
    POSIX-Pfade, Tupel als Listen, Unterklassen von bool/int/float/str als deren schlichter
    Wert (eine IntEnum als Zahl, nie über ein eigenes `__str__`/`__repr__`). NaN, Infinity
    und alles andere, was JSON nicht kennt, sind ein KitError."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise KitError(f"JSON-Schlüssel muss Text sein, nicht {key!r}")
            out[str.__str__(key)] = _normalize(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, PurePath):
        if value.is_absolute():
            raise KitError(f"absoluter Pfad in einem Artefakt: {value}")
        return value.as_posix()
    if value is None:
        return None
    if isinstance(value, bool):
        return value is True
    if isinstance(value, int):
        return int.__int__(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise KitError(f"keine endliche Zahl, in JSON nicht schreibbar: {float.__repr__(value)}")
        return float.__float__(value)
    if isinstance(value, str):
        return str.__str__(value)
    raise KitError(f"nicht als JSON schreibbar: {type(value).__name__}")


def write_json(path, meta, payload):
    """Die eine Schreibfunktion für alle JSON-Artefakte des Laufs (Spec 26, E3).

    `_meta` zuerst mit `skill`, `schema` (fest, `meta` darf sie nicht setzen), dann den
    Feldern aus `meta` (Pflicht: `generated`, das Kommando); danach `payload` in seiner
    Reihenfolge. `ensure_ascii=False`, Pfad-Objekte als repo-relative POSIX-Pfade; Text, der
    kein UTF-8 ist, und NaN/Infinity sind ein KitError. Schreibt über eine eigene Temp-Datei
    im Zielordner (Rechte nach der umask, wie eine normal angelegte Datei), ersetzt atomar und
    räumt die Temp-Datei bei jedem Fehler weg. Rückgabe: das geschriebene Objekt, so wie es
    von der Platte gelesen zurückkäme."""
    if "generated" not in meta:
        raise KitError("_meta braucht 'generated' (das Kommando)")
    reserved = [key for key in RESERVED_META if key in meta]
    if reserved:
        raise KitError(f"_meta-Felder {', '.join(reserved)} sind fest und nicht überschreibbar")
    if "_meta" in payload:
        raise KitError("payload darf kein eigenes _meta tragen")
    data = _normalize({"_meta": {"skill": SKILL_NAME, "schema": SCHEMA_VERSION, **meta},
                       **payload})
    try:
        text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except ValueError as exc:
        raise KitError(f"nicht als JSON schreibbar: {exc}") from None
    _write_text(path, text)
    return data


def _write_text(path, text: str) -> None:
    """Text als UTF-8 atomar schreiben — für `write_json` und die Paketblöcke. Text, der kein
    UTF-8 ist, ist ein KitError. Schreibt über eine eigene Temp-Datei im Zielordner (Rechte
    nach der umask), ersetzt atomar und räumt die Temp-Datei bei jedem Fehler weg."""
    try:
        raw = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        bad = text[exc.start:exc.end].encode("utf-8", errors="surrogateescape")
        raise KitError(f"Text ist kein UTF-8 ({bad!r}) — Artefakt nicht geschrieben") from None
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # os.open mit 0o666: die umask wirkt wie bei jeder neuen Datei (NamedTemporaryFile legte
    # 0600 an); O_EXCL, damit keine fremde Datei überschrieben wird.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    for _ in range(100):
        tmp = path.parent / f".{path.name}.{secrets.token_hex(4)}.tmp"
        try:
            fd = os.open(tmp, flags, 0o666)
        except FileExistsError:
            continue
        break
    else:
        raise KitError(f"keine freie Temp-Datei neben {path}")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# --- Plan ---------------------------------------------------------------------------------

def run_dir(repo, run_id) -> Path:
    """Ordner eines Laufs unter dem Repo: `.skills/cache/deep-review/<lauf>/`."""
    return Path(repo) / CACHE_DIR / run_id


def _ignore_cache(repo: Path) -> None:
    """Den Cache-Ordner anlegen und `<cache>/.gitignore` mit `*` schreiben, wenn sie fehlt —
    so stehen die Läufe nicht als ungetrackt im Status und kommen nicht über `git add -A` in
    einen Commit. Eine vorhandene Datei bleibt, wie sie ist; die .gitignore des Repos auch.
    Angekündigt wird eine neu angelegte Datei in `_cmd_plan` (`CACHE_CREATED`)."""
    cache = Path(repo) / CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        with open(cache / CACHE_IGNORE, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(CACHE_IGNORE_TEXT)


def _new_run_dir(repo: Path, sha: str) -> tuple[str, Path]:
    _ignore_cache(repo)
    for _ in range(100):
        run_id = new_run_id(sha)
        directory = run_dir(repo, run_id)
        try:
            directory.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            continue
        return run_id, directory
    raise KitError("keine freie Lauf-ID gefunden")


def _plan_command(rng: str, profile: str, focus: str, split_at: int | None, with_tests: bool,
                  level=None, verify=None) -> str:
    """Der Befehl des Plans; `split_at` None (Teil-Pakete, Schnitt des Pfad-Modus) fehlt darin."""
    cmd = f"{SCRIPT_CMD} plan --range {shlex.quote(rng)} --profile {profile} --focus {focus}"
    cmd += f" --split-at {split_at}" if split_at is not None else ""
    cmd += f" --level {level}" if level is not None else ""
    cmd += " --verify" if verify else ""
    return cmd + (" --with-tests" if with_tests else "")


def plan_verify(plan) -> bool:
    """Ob der Plan Prüfaufträge verlangt (`verify`); ohne Feld (Plan aus Spec 26 oder vor
    Task 9) gilt false (E8)."""
    return plan.get("verify") is True


def plan_level(plan) -> str:
    """Stufe der Reviews eines Plans: `level`, ohne (Plan aus Spec 26) der Standard seines
    Profils aus `PROFILE_LEVELS` (E8). Ohne `level` und ohne Profil aus `PROFILES` ein
    KitError — kein TypeError und kein stiller Standard."""
    level = plan.get("level")
    if level is not None:
        return level
    profile = plan.get("profile")
    if not isinstance(profile, str) or profile not in PROFILES:
        raise KitError(f"Plan ohne level mit Profil {profile!r} — erlaubt: {', '.join(PROFILES)}")
    return PROFILE_LEVELS[profile]


# --- Teilprüfungen im Fokus quality (Spec 30, Teil E) ----------------------------------
#
# `plan --focus quality` rechnet je Teil eine Bedingung am Diff (`parts.py`) und legt für
# jeden laufenden Teil eigene Pakete an: die geänderten Quelldateien ganz, am Stand des Ziels,
# geschnitten wie im Pfad-Modus. Fehlt code-standards, bleibt es beim Auftrag „Fassung 2“.

PARTS_SCRIPT = Path(__file__).resolve().parent / "parts.py"
QUALITY_WITHOUT_RULES = "ohne Regel-IDs — code-standards fehlt"
QUALITY_WITHOUT_SOURCES = "ohne Teilprüfungen — keine Quelldatei mit Regeln von code-standards im Bereich"
QUALITY_PARTS_NOT_DUE = ("ohne Teilprüfungen — kein Teil fällig, der Bereich ändert Dateien ohne "
                         "Teil-Paket")
REASON_PART_DELETED = "Quelldatei am Ziel gelöscht — Teil-Pakete prüfen den Stand am Ziel"
REASON_PART_NO_SOURCE = "keine Quelldatei mit Regeln von code-standards — kein Teil-Paket"
METRICS_FILE = "metrics.json"
METRICS_COLLECTED = "erhoben"


class NoPartsDue(KitError):
    """Im Fokus `quality` trifft keine Bedingung einer Teilprüfung zu: kein Lauf, kein Fehler."""

    def __init__(self, message: str, parts: list):
        super().__init__(message)
        self.parts = parts


def _load_parts():
    """Das Geschwister-Modul `parts.py`, über seinen Pfad geladen; None, wenn es fehlt."""
    if not PARTS_SCRIPT.is_file():
        return None
    spec = importlib.util.spec_from_file_location("deep_review_parts", PARTS_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _metrics_for(module, repo: Path, target: str, files: list) -> tuple:
    """`(Bericht von check oder None, Vermerk)`. Messwerte gibt es nur, wenn das Ziel `HEAD`
    ist und der Arbeitsbaum ihm in diesen Dateien entspricht, weil `check` den Arbeitsbaum
    liest. Geschrieben wird in einen temporären Ordner, nie in den Arbeitsbaum."""
    if not files:
        return None, "Messwerte nicht erhoben — keine Quelldatei im Bereich"
    try:
        head = _git(repo, "rev-parse", "HEAD").strip()
    except KitError:
        head = None
    if head != target:
        return None, "Messwerte nicht erhoben — das Ziel ist nicht HEAD"
    try:
        dirty = "".join(_git(repo, "status", "--porcelain", "--", *chunk)
                        for chunk in _literal_chunks(files)).strip()
    except KitError as exc:
        return None, f"Messwerte nicht erhoben — Arbeitsbaum nicht prüfbar ({exc})"
    if dirty:
        return None, "Messwerte nicht erhoben — der Arbeitsbaum weicht vom Ziel ab"
    with tempfile.TemporaryDirectory() as scratch:
        try:
            return module.collect_metrics(repo, files, Path(scratch) / METRICS_FILE), METRICS_COLLECTED
        except module.PartsError as exc:
            return None, f"Messwerte nicht erhoben — {exc}"


def _quality_parts(repo: Path, span: Span, reviewed: dict) -> dict | None:
    """Die Teilprüfungen für einen Bereich: None, wenn `parts.py` oder code-standards fehlt
    (dann gilt der Auftrag „Fassung 2“); sonst `module`, `parts` (je Teil `name`, `runs`,
    `reason`), `sources` (die geänderten Quelldateien, die es am Ziel gibt), `skipped` (die
    übrigen reviewten Dateien mit Grund, Form von `not_reviewed`), `metrics` und
    `metrics_note`. Den Diff liest `git diff` in Stücken (`_literal_chunks`), mit festen
    Präfixen und ungequoteten Pfaden, ohne externe Diffs und Textconv."""
    module = _load_parts()
    if module is None or not module.available():
        return None
    present = _tree_entries(repo, span.target, [path for path in reviewed if module.is_source(path)])
    sources = [path for path in reviewed if path in present]
    skipped = [{"file": path, "reason": REASON_PART_DELETED if module.is_source(path) else REASON_PART_NO_SOURCE}
               for path in reviewed if path not in present]
    diff_text = "".join(
        _git(repo, "-c", "core.quotePath=false", "diff", "--no-color", "--no-renames", "--no-ext-diff",
             "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/", f"{span.base}..{span.target}",
             "--", *chunk)
        for chunk in _literal_chunks(reviewed))
    metrics, note = _metrics_for(module, repo, span.target, sources)
    return {"module": module, "parts": module.part_conditions(diff_text, metrics), "sources": sources,
            "skipped": skipped, "metrics": metrics, "metrics_note": note}


def _quality_plan(repo, quality: dict, resolved: str, generated: str, profile, with_tests, level, verify):
    """Der Plan mit Teil-Paketen, oder `NoPartsDue`, wenn kein Teil läuft."""
    running = [part["name"] for part in quality["parts"] if part["runs"]]
    if not running:
        reasons = "; ".join(f"{part['name']}: {part['reason']}" for part in quality["parts"])
        raise NoPartsDue(f"{quality['module'].NONE_DUE} ({reasons})", quality["parts"])
    plan = build_path_plan(repo, quality["sources"], profile, "quality", with_tests, level=level,
                           target=resolved.rsplit("..", 1)[-1], verify=verify,
                           quality={**quality, "range": resolved, "generated": generated})
    if quality["metrics"] is not None:
        directory = run_dir(repo, plan["_meta"]["run"])
        _write_text(directory / METRICS_FILE,
                    json.dumps(quality["metrics"], indent=1, ensure_ascii=False) + "\n")
    return plan


def build_plan(repo, rng, profile, focus, split_at, with_tests, level=None, verify=None):
    """Paketplan für `rng` schreiben und zurückgeben (Spec 26, Ablauf Schritt 2).

    `rng` None = der letzte Commit. Der Bereich wird einmal aufgelöst und steht dreifach
    eindeutig im Plan: `base` ist die gezählte Basis (Merge-Basis, beim Wurzel-Commit der
    leere Baum) — auf ihren Stand setzen die Paket-Bereiche die Paketdateien —, `target` das
    Ziel, `log_base` die aufgelöste BASIS für die Commit-Messages (`git log log_base..target`,
    beim Wurzel-Commit None: `git log target`). `range` ist `<base>..<target>` als SHAs,
    beim Wurzel-Commit nur `<target>` (`range_text`); `numstat(repo, range)` zählt wieder
    dasselbe. `root` ist true nur beim Wurzel-Commit: Ein Wurzel-Commit-Plan braucht immer
    Hilfscommits (ein Basis-Commit mit leerem Baum), denn `/code-review` läse das blanke
    `<target>` als Ref und reviewte einen leeren Diff — deshalb trägt dort jedes Paket
    `range: null`, bis die Hilfscommits den reviewbaren Bereich liefern. Der Wortlaut des
    Auftrags steht in `_meta.generated`, `mode` ist `range` (Pfad-Modus: `build_path_plan`).
    `changed_lines` zählt die
    reviewten Dateien; die übrigen stehen mit Grund unter `not_reviewed`, ein Pfad, der kein
    UTF-8 ist, in escapter Form (`caf\\xe9.png`) — als Quelldatei mit eigenem Grund
    `REASON_SOURCE_NOT_UTF8`, sonst `REASON_NOT_UTF8`. Ohne reviewte Datei: KitError
    „nichts zu reviewen", der solche Quelldateien nennt; kein Lauf. Gepackt wird über
    `_pack` (dieselbe Regel wie in `apply_since`): Bis `split_at` (None = `SPLIT_AT`) — oder
    wenn das Schneiden nur ein Paket ergäbe — ein Paket `p1` über den Originalbereich,
    `split: false`; sonst `split: true`, Pakete nach `cut_packets` mit `packet_size` =
    kleiner von `PACKET_SIZE` und `split_at`, deren `range` die Paket-Bereiche füllen; eine
    Datei über `packet_size` wird dabei in Spannen geteilt (`split_file_spans`), je Spanne ein
    Paket mit `spans` (Spec 28; `file_keys` bleiben je Datei). Fokus
    `security`: ein Paket `s1` über den ganzen Bereich, nie geteilt. `file_keys` trägt je
    reviewter Datei `{"key", "changed_lines", "base_blob", "target_blob", "reused_from":
    null}`: den Datei-Schlüssel (`file_keys()`, über die Gegenstellen des Bereichs — bei Fokus
    `quality`, der keine sammelt, nur über den Inhalt), die geänderten Zeilen, die
    `apply_since` zum Neupacken braucht, und den Stand der Datei an der gezählten Basis und am
    ZIEL (`_file_blobs`: `<modus>:<blob-SHA>`, `ABSENT_MARK` oder `gitlink:<commit>`), aus dem
    `apply_since` die Abdeckungskette prüft. Sammler und Schlüssel bekommen den einmal
    aufgelösten Bereich (`Span`), sie lösen ihn nicht neu auf. Die Lauf-ID
    steht in `_meta.run`; `plan.json` liegt in `run_dir(repo, run)`. `--since` übernimmt
    erst `plan_since` auf dem geschriebenen Plan. Scheitert das Schreiben (oder das Sammeln
    der Schlüssel), bleibt kein Laufordner zurück.

    `level` (Spec 28): die Stufe je Paket für `/code-review`, None = Standard des Profils
    (`PROFILE_LEVELS`; `max` also nur ausdrücklich); eine Stufe außerhalb von `LEVELS` ist ein
    KitError. Die Gegenstellen, die für die Schlüssel ohnehin gesammelt werden, legt
    `store_collected` je Datei im Laufordner ab; `write_counterparts` liest sie dort
    (`load_collected`) statt sie je Paket noch einmal zu sammeln (Delphi nach `--since` mit
    übernommenen Delphi-Dateien ausgenommen, siehe dort). Der Speicher ist nur
    Zwischenspeicher: Scheitert sein Schreiben (KitError oder OSError), entsteht der Lauf ohne
    ihn. Fokus `quality` sammelt nichts und legt nichts ab.

    `verify` (Spec 28, Schritt 6): None = Standard des Profils (`checkpoint` true, sonst
    false), true verlangt für jeden Fund ohne `evidence` einen Prüfauftrag (`write_verify`) und
    ein Urteil (`verdict`); der Plan trägt das Feld nur mit `verify: true` (ohne Feld gilt
    false, E8; so behalten Pläne ohne Prüfung Felder und Fingerabdruck)."""
    _check_plan_options(profile, focus, level)
    given_split_at = split_at
    split_at = SPLIT_AT if split_at is None else split_at
    if not isinstance(split_at, int) or isinstance(split_at, bool) or split_at < 1:
        raise KitError(f"split_at muss eine positive Zahl sein, nicht {split_at!r}")
    rng = _requested_range(rng)

    repo = _toplevel(repo)
    stat = numstat(repo, rng)
    span = stat.span
    resolved = range_text(span)
    reviewed, not_reviewed = _sorted_files(stat.counts, with_tests, f"in {rng!r}")
    packet_size = min(PACKET_SIZE, split_at)
    command = _plan_command(rng, profile, focus, split_at, with_tests, level, verify)
    quality_note = None
    if focus == "quality":
        quality = _quality_parts(repo, span, reviewed)
        due = quality is not None and any(part["runs"] for part in quality["parts"])
        if quality is None:
            quality_note = QUALITY_WITHOUT_RULES
        elif not quality["sources"]:
            quality_note = QUALITY_WITHOUT_SOURCES
        elif not due and quality["skipped"]:
            # Kein Teil fällig, aber Dateien ohne Teil-Paket: Damit sie nicht still entfallen,
            # bekommt der ganze Bereich „Fassung 2“.
            quality_note = QUALITY_PARTS_NOT_DUE
        else:
            if given_split_at is not None and due:
                raise KitError(f"--split-at gilt nicht mit Teilprüfungen (Fokus quality): Teil-Pakete "
                               f"schneidet der Pfad-Modus ab PATH_SPLIT_AT = {PATH_SPLIT_AT} Zeilen")
            return _quality_plan(repo, {**quality, "not_reviewed": not_reviewed + quality["skipped"]}, resolved,
                                 _plan_command(rng, profile, focus, None, with_tests, level, verify),
                                 profile, with_tests, level, verify)

    packed = _pack(reviewed, focus, split_at, packet_size, repo, span)
    split = len(packed) > 1
    root = span.log_base is None
    # Beim Wurzel-Commit ist `resolved` nur `<ziel>`; /code-review läse das als Ref und
    # reviewte einen leeren Diff — den Bereich liefern erst die Hilfscommits. Geteilte Pakete
    # bekommen ihren Bereich ebenfalls erst dort.
    packets = [{**p, "range": None if split or root else resolved, "reused_from": None}
               for p in packed]
    head = {"mode": "range", "range": resolved, "base": span.base, "target": span.target,
            "log_base": span.log_base, "root": root}
    if quality_note:
        head["quality_note"] = quality_note
    return _write_new_plan(repo, span, command,
                           head, profile, focus, level, split_at, packet_size, packets,
                           reviewed, not_reviewed, verify)


def _check_plan_options(profile, focus, level) -> None:
    """Profil, Fokus und Stufe eines neuen Plans — dieselbe Prüfung für `build_plan` und
    `build_path_plan`; ein falscher Wert ist ein KitError."""
    if profile not in PROFILES:
        raise KitError(f"Profil {profile!r} unbekannt — erlaubt: {', '.join(PROFILES)}")
    if focus not in FOCI:
        raise KitError(f"Fokus {focus!r} unbekannt — erlaubt: {', '.join(FOCI)}")
    if profile == "checkpoint" and focus != "bugs":
        raise KitError("Profil checkpoint prüft nur Fokus bugs")
    if level is not None and level not in LEVELS:
        raise KitError(f"Stufe {level!r} unbekannt — erlaubt: {', '.join(LEVELS)}")


def _sorted_files(counts: dict, with_tests: bool, where: str) -> tuple[dict, list]:
    """(reviewte Dateien Pfad → Zeilen, `not_reviewed`) aus den gezählten Dateien `counts`
    nach `classify` — für Bereichs- und Pfad-Modus dieselbe Regel. Ein Pfad, der kein UTF-8
    ist, steht escapt unter `not_reviewed`: als Quelldatei mit `REASON_SOURCE_NOT_UTF8`, sonst
    `REASON_NOT_UTF8`. Ohne reviewte Datei ein KitError „nichts zu reviewen <where>", der
    solche Quelldateien nennt."""
    reviewed: dict[str, int] = {}
    not_reviewed = []
    source_not_utf8 = []
    for path, lines in counts.items():
        if not _is_utf8(path):
            # Erst einordnen: eine Quelldatei fehlt im Review, ein Bild oder Doku nicht.
            escaped = _escaped(path)
            if classify(escaped, with_tests) is None:
                source_not_utf8.append(escaped)
                not_reviewed.append({"file": escaped, "reason": REASON_SOURCE_NOT_UTF8})
            else:
                not_reviewed.append({"file": escaped, "reason": REASON_NOT_UTF8})
            continue
        reason = classify(path, with_tests)
        if reason is None:
            reviewed[path] = lines
        else:
            not_reviewed.append({"file": path, "reason": reason})
    if not reviewed:
        skipped = f", {len(not_reviewed)} Datei(en) ohne Review" if not_reviewed else ""
        sources = (f"; Quelldatei(en) mit Nicht-UTF-8-Pfad nicht reviewt: {', '.join(source_not_utf8)}"
                   if source_not_utf8 else "")
        raise KitError(f"nichts zu reviewen {where}: keine geänderte Quelldatei{skipped}{sources}")
    return reviewed, not_reviewed


def _write_new_plan(repo: Path, span: Span, generated: str, head: dict, profile: str,
                    focus: str, level, split_at: int, packet_size: int, packets: list,
                    reviewed: dict, not_reviewed: list, verify=None) -> dict:
    """Der gemeinsame Schluss von `build_plan` und `build_path_plan`: Gegenstellen sammeln
    (außer Fokus `quality`), `file_keys`, Laufordner, `plan.json` und den Gegenstellen-Speicher
    schreiben. `head` sind die ersten Felder des Plans (`mode`, beim Pfad-Modus `paths`,
    `range`, `base`, `target`, `log_base`, `root`; `mode` ist `range` oder `path`, ein Plan
    ohne `mode` gilt als `range`, E8). Speicher und Schlüssel sind auch im Pfad-Modus
    ungefiltert; den Pfad-Filter (`_leaving_path`) wendet `write_counterparts` je Paket an
    und schreibt die Zahl ins Kopf-Feld des Blocks, aus dem der Bericht sie liest
    (`_counterpart_cell`; nur ohne Block zählt er aus dem Speicher). Scheitert das Schreiben, bleibt kein Laufordner."""
    # Der schon aufgelöste Span geht an die Sammler: kein zweites Auflösen der SHAs. Je Datei
    # abgelegt (`store_collected`), damit `counterparts` nicht noch einmal sammelt.
    collected = None
    entries = []
    if focus != "quality":
        per_file: dict = {}
        entries = _collect_all(repo, span, list(reviewed), per_file).entries
        collected = _collected_payload(repo, span, focus, list(reviewed), per_file)
    keys = file_keys(repo, span.target, list(reviewed), entries)
    base_blobs = _file_blobs(repo, span.base, list(reviewed))
    target_blobs = _file_blobs(repo, span.target, list(reviewed))
    keyed = {path: {"key": keys[path], "changed_lines": lines, "base_blob": base_blobs[path],
                    "target_blob": target_blobs[path], "reused_from": None}
             for path, lines in reviewed.items()}

    run_id, directory = _new_run_dir(repo, span.target)
    meta = {"generated": generated, "run": run_id}
    payload = {
        **head,
        "profile": profile,
        "focus": focus,
        "level": PROFILE_LEVELS[profile] if level is None else level,
        **({"verify": True} if (profile == "checkpoint" if verify is None else verify) else {}),
        "split": len(packets) > 1,
        "split_at": split_at,
        "packet_size": packet_size,
        "changed_lines": sum(reviewed.values()),
        "packets": packets,
        "file_keys": keyed,
        "not_reviewed": not_reviewed,
    }
    try:
        if collected is not None:
            # Nur ein Zwischenspeicher: was nicht geschrieben werden kann (KitError, auch ein
            # OSError wie volle Platte oder fehlende Rechte), sammelt `counterparts` selbst.
            with contextlib.suppress(KitError, OSError):
                store_collected(directory, collected)
        return write_json(directory / "plan.json", meta, payload)
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


# --- Pfad-Modus (Spec 28, Ablauf Schritt 1) -----------------------------------------------
#
# Ein Pfad wird wie ein Bereich vom leeren Stand bis zum Ziel behandelt (analog Wurzel-Commit):
# Basis ist der Baum des Ziels ohne die Dateien des Pfads, gezählt wird `basis..ziel` — so
# zählt jede Zeile der Pfad-Dateien als neu. Die Hilfscommits je Paket baut wie immer
# `make_packet_range` (temporärer Index, E6).

# Orte, die die Sammler in einen Eintrag schreiben (`Collected`): Gegenstelle, `raise … at`,
# `inherited … at`, `deklariert:`, die Wegzeilen nach `geändert: …; Weg:` (Ort der Zeile und
# `[datei:zeile]` der Weitergabe) — je Treffer Datei und Zeile.
COUNTERPART_REF_RE = re.compile(r"- Gegenstelle .*? \[(.+?):(\d+)\]: ")   # Ort einer Gegenstelle
AT_REF_RE = re.compile(r"\s+(?:raise|inherited|throw|panic)\b.* at (.+):(\d+)$")
DECLARED_REF_RE = re.compile(r"\s+deklariert: (.+):(\d+)$")
FLOW_HEAD_RE = re.compile(r"\s+geändert: .*; Weg:$")
FLOW_REF_RE = re.compile(r" {4}(.+?):(\d+): ")
FLOW_CALL_REF_RE = re.compile(r"\S+ -> .*\[(.+?):(\d+)\]$")
RTL_LINE_RE = re.compile(r"\s*Besitz \(RTL\): ")   # Angabe ohne Datei im Repo
PATH_BLOCK_NOTE = ("Pfad-Modus ({paths}): Ein Eintrag fehlt hier nur, wenn alle seine Orte "
                   "(Gegenstelle, raise, Weg) in Dateien oder Spannen dieses Pakets liegen — die "
                   "reviewt dieses Paket selbst. Einträge mit einem Ort außerhalb (auch in anderen "
                   "Paketen des Pfads) und Besitz-Defaults der RTL stehen hier, auch wenn ihre "
                   "Gegenstelle im eigenen Paket liegt.")


def _path_list(paths) -> list:
    """Die Pfade des Auftrags, repo-relativ in POSIX-Form, ohne Dopplung, in der gegebenen
    Reihenfolge: Text (durch Komma getrennt) oder Liste. `\\` wird `/`, `./` und ein `/` am
    Ende fallen weg. Leer, absolut oder mit `..` außerhalb des Repos: KitError."""
    items = paths.split(",") if isinstance(paths, str) else paths
    if not isinstance(items, (list, tuple)):
        raise KitError(f"Pfade als Text oder Liste erwartet, nicht {paths!r}")
    out: list[str] = []
    for raw in items:
        if not isinstance(raw, str):
            raise KitError(f"Pfad {raw!r} ist kein Text")
        text = raw.strip().replace("\\", "/")
        if not text:
            continue
        if text.startswith("/") or re.match(r"[A-Za-z]:/", text):
            raise KitError(f"Pfad {raw!r} ist absolut — gib ihn relativ zum Repo an")
        norm = posixpath.normpath(text)
        if norm == ".." or norm.startswith("../"):
            raise KitError(f"Pfad {raw!r} liegt außerhalb des Repos")
        if norm not in out:
            out.append(norm)
    if not out:
        raise KitError("leerer Pfad — gib --path <pfad>[,<pfad>…] an (relativ zum Repo)")
    return out


def _path_files(repo: Path, target: str, paths: list) -> list:
    """Die Dateien der `paths` im Baum von `target` (Ordner rekursiv, auch Symlinks und
    Submodule), ohne `.skills/`, sortiert — ein `ls-tree` über alle Pfade (in Stücken,
    `_literal_chunks`). Ein Pfad ohne Datei dort: KitError — geprüft je Pfad per Bisektion
    in der sortierten Liste (`path` selbst oder der erste Eintrag ab `path/`)."""
    files: set[str] = set()
    for chunk in _literal_chunks(paths):
        out = _git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", target, "--",
                   *chunk)
        files.update(p for p in out.split("\0") if p and not _under_skills(p))
    ordered = sorted(files)
    for path in paths:
        prefix = "" if path == "." else path + "/"
        pos = bisect.bisect_left(ordered, path)
        hit = pos < len(ordered) and ordered[pos] == path
        pos = bisect.bisect_left(ordered, prefix)
        if not (hit or (pos < len(ordered) and ordered[pos].startswith(prefix))):
            raise KitError(f"Pfad {path!r} fehlt am Ziel {target[:SHORT_SHA_LEN]} "
                           "(oder enthält nur .skills/)")
    return ordered


def _tree_without(repo: Path, target: str, files: list) -> str:
    """SHA des Baums von `target` ohne `files` — über einen temporären Index; HEAD, Index und
    Arbeitsbaum des Nutzers bleiben (E6). Git schreibt nur das Baum-Objekt."""
    null = "0" * len(target)
    with tempfile.TemporaryDirectory(prefix="deep-review-index-") as tmp:
        env = _helper_env(Path(tmp) / "index")
        _git(repo, "read-tree", target, env=env)
        _git(repo, "update-index", "-z", "--index-info", env=env,
             stdin=_index_info(files, {}, null))
        return _git(repo, "write-tree", env=env).strip()


def _entry_refs(lines) -> list:
    """Die Orte `(datei, zeile)` eines Eintrags nach seiner Überschrift: jede Zeilenform der
    Sammler mit Ort (`COUNTERPART_REF_RE`, `AT_REF_RE`, `DECLARED_REF_RE`, die Wegzeilen nach
    `FLOW_HEAD_RE` mit `FLOW_REF_RE` und `FLOW_CALL_REF_RE`)."""
    refs, in_flow = [], False
    for line in lines[1:]:
        if in_flow and (m := FLOW_REF_RE.match(line)):
            refs.append((m[1], int(m[2])))
            if c := FLOW_CALL_REF_RE.match(line[m.end():]):
                refs.append((c[1], int(c[2])))
            continue
        in_flow = bool(FLOW_HEAD_RE.match(line))
        m = (COUNTERPART_REF_RE.match(line) or AT_REF_RE.match(line)
             or DECLARED_REF_RE.match(line))
        if m:
            refs.append((m[1], int(m[2])))
    return refs


def _leaving_path(entries, inside, spans) -> list:
    """Die Gegenstellen-Einträge, die das Paket verlassen: mindestens einer ihrer Orte
    (`_entry_refs`) liegt nicht in den Dateien `inside` oder dort außerhalb der Spannen `spans`
    (`_in_spans`, eine Datei ohne Spanne zählt ganz), der Eintrag nennt keinen, oder er trägt
    eine Angabe ohne Datei im Repo (`Besitz (RTL)`, `RTL_LINE_RE`). Idempotent."""
    out = []
    for entry in entries:
        refs = _entry_refs(entry["lines"])
        if (not refs or any(f not in inside or not _in_spans(spans, f, n) for f, n in refs)
                or any(RTL_LINE_RE.match(line) for line in entry["lines"])):
            out.append(entry)
    return out


def _path_command(paths: list, profile: str, focus: str, with_tests: bool, level,
                  target, verify=None) -> str:
    cmd = (f"{SCRIPT_CMD} plan --path {shlex.quote(','.join(paths))} --profile {profile} "
           f"--focus {focus}")
    cmd += f" --target {shlex.quote(target)}" if target is not None else ""
    cmd += f" --level {level}" if level is not None else ""
    cmd += " --verify" if verify else ""
    return cmd + (" --with-tests" if with_tests else "")


def _part_packets(packed: list, quality: dict) -> list:
    """Je laufendem Teil eine Kopie der Pakete des Pfads, mit `part`, den Regel-IDs des
    Auftrags (`rules`) und denselben IDs je Abschnitt des Regelblocks (`rule_sections`), an
    denen `record` einen Fund für die Sprache seiner Datei prüft."""
    module, packets = quality["module"], []
    for part in quality["parts"]:
        if not part["runs"]:
            continue
        for packet in packed:
            try:
                rules = module.part_rules(part["name"], packet["files"])
            except module.PartsError as exc:
                raise KitError(f"Teilprüfung {part['name']}: {exc}") from None
            packets.append({**packet, "id": f"{part['name']}-{packet['id']}", "part": part["name"],
                            "rules": rules["ids"], "rule_sections": rules["sections"]})
    return packets


def build_path_plan(repo, paths, profile, focus, with_tests, *, level=None, target=None,
                    verify=None, quality=None):
    """Paketplan für Pfade schreiben und zurückgeben (Spec 28, Ablauf Schritt 1: `plan
    --path`).

    `paths`: Ordner oder Dateien relativ zum Repo (Text mit Komma oder Liste, `_path_list`).
    Geprüft wird der Stand am Ziel `target` (None = `HEAD`), nicht der Arbeitsbaum. Die
    Dateien der Pfade am Ziel gelten als neu, analog zum Wurzel-Commit: `base` ist der Baum des
    Ziels ohne sie (`_tree_without`, ein Baum, kein Commit), gezählt wird `base..target` wie im
    Bereichsmodus (`numstat`), also jede Zeile der Pfad-Dateien. Testdateien, Doku, Bilder,
    Projektdateien und Pfade ohne UTF-8 stehen wie im Bereichsmodus unter `not_reviewed`
    (`_sorted_files`). Bis `PATH_SPLIT_AT` Zeilen ein Paket `p1` (`split: false`), darüber
    Pakete nach der Schnittregel bis `PATH_PACKET_SIZE`, eine größere Datei in Spannen
    (`split_file_spans`); Fokus `security` ein Paket `s1`. Jedes Paket hat `range: null`: Einen
    Originalbereich, den `/code-review` lesen könnte, gibt es nicht — den reviewbaren Bereich
    liefern die Hilfscommits von `counterparts` (`von` = Ziel ohne die Paketdateien, `bis` =
    Baum des Ziels).

    Der Plan trägt `mode: "path"` und `paths`, dazu `range` = `<base>..<target>` (ein
    Diff-Bereich über einen Baum, kein Log-Bereich), `log_base` null und `root` false; sonst
    dieselben Felder und Dateien wie `build_plan`; Speicher und Schlüssel ungefiltert — erst
    `write_counterparts` behält je Paket nur Einträge, die dessen Dateien und Spannen
    verlassen (`_leaving_path`). Bekannte Grenze: Weil jede Zeile der Pfad-Dateien als
    geändert zählt, lösen die Sammler jeden Aufruf auf (Auflösung, raise-Scans, Delphi-Units
    bei Bedarf), auch die, deren Einträge der Filter danach verwirft; bei `--path .` oder einem großen
    Quellordner kostet `plan` entsprechend Zeit. Vorab filtern ginge nicht: Wohin ein Aufruf
    führt, steht erst nach der Auflösung fest. `level` wie bei
    `build_plan`, ebenso `verify`. Ein leerer Pfad, ein Pfad, den das Ziel nicht hat, oder ein unbekanntes Ziel
    ist ein KitError; ohne reviewte Datei „nichts zu reviewen"; kein Lauf."""
    _check_plan_options(profile, focus, level)
    wanted = _path_list(paths)
    repo = _toplevel(repo)
    target_sha = _commit(repo, DEFAULT_RANGE if target is None else target)
    base = _tree_without(repo, target_sha, _path_files(repo, target_sha, wanted))
    span = Span(base, target_sha, None)
    stat = numstat(repo, span)
    reviewed, not_reviewed = _sorted_files(stat.counts, with_tests,
                                           f"im Pfad {','.join(wanted)!r}")
    packed = _pack(reviewed, focus, PATH_SPLIT_AT, PATH_PACKET_SIZE, repo, span)
    if quality is not None:
        packed = _part_packets(packed, quality)
    packets = [{**p, "range": None, "reused_from": None} for p in packed]
    head = {"mode": "path", "paths": wanted, "range": f"{base}..{target_sha}", "base": base,
            "target": target_sha, "log_base": None, "root": False}
    if quality is not None:
        # Der Bereich, den der Nutzer nannte; `range` ist der des Pfad-Modus (Ziel ohne die Dateien).
        head.update({"parts": quality["parts"], "quality_range": quality["range"],
                     "metrics": quality["metrics_note"]})
        not_reviewed = quality["not_reviewed"] + not_reviewed
    return _write_new_plan(repo, span, quality["generated"] if quality is not None else
                           _path_command(wanted, profile, focus, with_tests, level, target, verify),
                           head, profile, focus, level, PATH_SPLIT_AT, PATH_PACKET_SIZE,
                           packets, reviewed, not_reviewed, verify)


# --- Paket-Bereiche und cleanup -------------------------------------------------------------

def _check_run_id(run_id) -> str:
    """Eine Lauf-ID in der Form von `new_run_id`; alles andere (auch `../x`) ist ein
    KitError, bevor daraus ein Pfad oder ein Ref-Name wird."""
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise KitError(f"keine Lauf-ID: {run_id!r}")
    return run_id


def _pid_alive(pid: int):
    """Lebt der Prozess `pid` auf diesem Rechner? True, False oder None (nicht prüfbar).
    POSIX: `os.kill(pid, 0)`; unter Windows über OpenProcess/GetExitCodeProcess, weil
    `os.kill` dort den Prozess beenden würde."""
    if pid <= 0:
        return None
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
            if not handle:
                return False if kernel32.GetLastError() == 87 else None  # INVALID_PARAMETER
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return None
                return code.value == 259                        # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except (OSError, AttributeError):
            return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def _lock_owner(lock: Path):
    """Inhalt der Sperrdatei und ihr Besitzer: (Text, PID oder None, lebt: True/False/None).
    Der Besitzer zählt nur als tot, wenn die PID auf diesem Rechner nicht lebt; eine Sperre
    eines anderen Rechners oder ohne lesbare PID gilt als belegt. Fehlt die Datei: None."""
    try:
        text = lock.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    except OSError:
        return "", None, None
    fields = text.split()
    if not fields or not fields[0].isdigit():
        return text, None, None
    pid = int(fields[0])
    host = fields[1] if len(fields) > 1 else None
    if host is not None and host != socket.gethostname():
        return text, pid, None
    return text, pid, _pid_alive(pid)


def _breaker(lock: Path) -> Path:
    """Die Brechsperre neben `lock`: wer eine tote Sperre entfernt, hält sie."""
    return lock.with_name(lock.name + BREAK_SUFFIX)


def _break_lock(lock: Path, text: str) -> bool:
    """Die Sperre eines toten Besitzers entfernen, ohne je eine lebende zu treffen. Erst die
    Brechsperre (`_breaker`) mit O_EXCL anlegen — so bricht immer nur einer —, darunter die
    Sperre neu lesen und nur löschen, wenn ihr Inhalt noch der gelesene `text` ist und ihr
    Besitzer weiter nicht lebt. Solange die tote Sperre liegt, legt niemand eine neue an,
    und löschen darf sie nur der Halter der Brechsperre; zwischen Lesen und Löschen ändert
    sie sich also nicht. Hat ein anderer sie schon gebrochen und hält eine neue, bleibt diese
    unberührt — nichts wird umbenannt. True: der Aufrufer versucht die Sperre neu. False:
    die Brechsperre ist belegt; der Aufrufer wartet wie bei einer belegten Sperre und endet
    nach der Frist mit KitError. Eine liegengebliebene Brechsperre wird nie gebrochen:
    lieber ein KitError als zwei Halter."""
    breaker = _breaker(lock)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(breaker, flags, 0o666)
    except OSError:
        return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{os.getpid()} {socket.gethostname()}\n")
        owner = _lock_owner(lock)
        if owner is not None and owner[0] == text and owner[2] is False:
            lock.unlink(missing_ok=True)
        return True
    finally:
        breaker.unlink(missing_ok=True)


@contextlib.contextmanager
def _plan_lock(directory: Path, run_id: str, wait=None):
    """Exklusive Sperre auf `plan.json` eines Laufs: Sperrdatei `plan.lock` im Laufordner,
    angelegt mit O_EXCL, mit PID und Rechnername des Besitzers, im `finally` wieder
    gelöscht. Lebt der Besitzer einer vorhandenen Sperre auf diesem Rechner nicht mehr
    (abgestürzter Aufruf), wird sie übernommen. Sonst wartet der Aufruf bis `wait` Sekunden
    (Default `LOCK_WAIT`); danach KitError „gesperrt" mit Pfad und Besitzer. Fehlt der
    Laufordner: KitError „hat keinen Plan"."""
    lock = directory / LOCK_NAME
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    deadline = time.monotonic() + (LOCK_WAIT if wait is None else wait)
    while True:
        try:
            fd = os.open(lock, flags, 0o666)
            break
        except FileExistsError:
            owner = _lock_owner(lock)
            if owner is None:
                continue
            text, pid, alive = owner
            if alive is False and _break_lock(lock, text):
                continue
            if time.monotonic() >= deadline:
                if alive is False:
                    who = f"Sperre des beendeten Prozesses {pid} lässt sich nicht entfernen"
                    if _breaker(lock).exists():
                        who += (f": Brechsperre {_breaker(lock)} belegt; läuft kein Aufruf "
                                "mehr, sie entfernen")
                elif alive:
                    who = f"Prozess {pid} hält sie noch; später erneut aufrufen"
                elif pid is not None:
                    who = f"Besitzer {text.strip()} ist von hier aus nicht prüfbar"
                else:
                    who = "Sperrdatei ohne PID; läuft kein Aufruf mehr, sie entfernen"
                raise KitError(f"Plan von Lauf {run_id} ist gesperrt ({lock}) — {who}") from None
            time.sleep(LOCK_POLL)
        except FileNotFoundError:
            raise KitError(f"Lauf {run_id} hat keinen Plan ({directory / 'plan.json'})") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{os.getpid()} {socket.gethostname()}\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def _load_plan(repo: Path, run_id: str) -> tuple[Path, dict]:
    """`plan.json` des Laufs, geprüft auf die Felder, die die Paket-Bereiche lesen: `_meta`
    ein Objekt, `base`/`target` Text, `log_base` Text oder null, `packets` eine Liste von
    Objekten mit eindeutiger `id` (Text aus Buchstaben, Ziffern, `_`, `-`), `files` (Liste
    von Text) und `range` (Text oder null), `notes` eine Liste von Objekten mit `packet`,
    `kind`, `text` (Text) und `files` (Liste von Text), `profile` ein Wert aus `PROFILES`,
    `level` (wenn gesetzt) einer aus `LEVELS`, `mode` (wenn gesetzt; ohne gilt `range`, E8)
    einer aus `MODES` und bei `path` `paths` eine nicht leere Liste von Text, `spans` eines Pakets (wenn gesetzt; ohne gilt
    die ganze Datei, E8) eine Liste von `{"file": Datei des Pakets, "lines": [von, bis]}`.
    Alles andere ist ein KitError, kein TypeError."""
    path = run_dir(repo, run_id) / "plan.json"
    return path, _read_plan(path, run_id)


def _plan_error(run_id: str, path: Path, why: str) -> KitError:
    return KitError(f"Plan von Lauf {run_id} ist kein deep-review-Plan ({why}): {path}")


def _read_plan(path: Path, run_id: str) -> dict:
    """`plan.json` unter `path` lesen und prüfen wie `_load_plan` — für den eigenen Lauf und
    die früheren Läufe von `--since` (`_earlier_plan`)."""
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise KitError(f"Lauf {run_id} hat keinen Plan ({path})") from None
    except (OSError, ValueError) as exc:
        raise KitError(f"Plan von Lauf {run_id} nicht lesbar: {exc}") from None

    def bad(why: str) -> KitError:
        return _plan_error(run_id, path, why)

    if not isinstance(plan, dict) or not all(k in plan for k in ("_meta", "base", "target",
                                                                   "log_base", "packets")):
        raise bad("Pflichtfelder fehlen")
    if not isinstance(plan["_meta"], dict):
        raise bad("_meta ist kein Objekt")
    for key in ("base", "target"):
        if not isinstance(plan[key], str) or not plan[key]:
            raise bad(f"{key} ist kein SHA")
    for key in ("log_base", "range"):
        if plan.get(key) is not None and not isinstance(plan[key], str):
            raise bad(f"{key} ist weder Text noch null")
    if not isinstance(plan.get("profile"), str) or plan["profile"] not in PROFILES:
        raise bad(f"profile {plan.get('profile')!r} ist kein Profil aus {', '.join(PROFILES)}")
    if plan.get("level") is not None and plan["level"] not in LEVELS:
        raise bad(f"level {plan['level']!r} ist keine Stufe aus {', '.join(LEVELS)}")
    if plan.get("verify") is not None and not isinstance(plan["verify"], bool):
        raise bad(f"verify {plan['verify']!r} ist weder true noch false")
    if plan.get("mode", "range") not in MODES:
        raise bad(f"mode {plan.get('mode')!r} ist keiner aus {', '.join(MODES)}")
    if plan.get("mode") == "path" and not (
            isinstance(plan.get("paths"), list) and plan["paths"]
            and all(isinstance(p, str) and p for p in plan["paths"])):
        raise bad("paths ist keine Liste von Pfaden (mode path)")
    if not isinstance(plan["packets"], list):
        raise bad("packets ist keine Liste")
    seen = set()
    for packet in plan["packets"]:
        if not isinstance(packet, dict):
            raise bad(f"Paket {packet!r} ist kein Objekt")
        pid = packet.get("id")
        if not isinstance(pid, str) or not PACKET_ID_RE.fullmatch(pid) or pid in seen:
            raise bad(f"Paket-ID {pid!r} ungültig oder doppelt")
        seen.add(pid)
        files = packet.get("files")
        if not isinstance(files, list) or not all(isinstance(f, str) and f for f in files):
            raise bad(f"files von {pid} ist keine Liste von Pfaden")
        if packet.get("range") is not None and not isinstance(packet["range"], str):
            raise bad(f"range von {pid} ist weder Text noch null")
        if packet.get("marker") is not None and not isinstance(packet["marker"], str):
            raise bad(f"marker von {pid} ist weder Text noch null")
        if not _spans_valid(packet.get("spans", []), files):
            raise bad(f"spans von {pid} ist keine Liste von Objekten mit file (Datei des "
                      "Pakets) und lines [von, bis]")
    notes = plan.get("notes", [])
    if not isinstance(notes, list) or not all(isinstance(n, dict) for n in notes):
        raise bad("notes ist keine Liste von Objekten")
    for note in notes:
        files = note.get("files")
        if not (all(isinstance(note.get(k), str) for k in ("packet", "kind", "text"))
                and isinstance(files, list) and all(isinstance(f, str) for f in files)):
            raise bad(f"Hinweis {note!r} braucht packet, kind, text (Text) und files "
                      "(Liste von Text)")
    return plan


def _check_file_keys(keyed, bad) -> dict:
    """`file_keys` eines Plans prüfen; `bad(grund)` liefert den KitError. Ein Objekt Pfad →
    Objekt mit `key` (Text), `changed_lines` (Zahl ≥ 0), `base_blob`/`target_blob` (Text,
    wenn vorhanden — ältere Pläne haben sie nicht), `reused_from` (Text oder null),
    `reused_chain` (Liste von Text, wenn vorhanden), `findings` (Liste, wenn vorhanden) und
    `outside` (wenn vorhanden: Liste von Objekten mit `finding` (Objekt), `packet_files`
    (nicht leere Liste von Text) und `file_blob` (Text); siehe `apply_since`).
    Fehlt `file_keys` ganz: leer."""
    if keyed is None:
        return {}
    if not isinstance(keyed, dict):
        raise bad("file_keys ist kein Objekt")
    for path, info in keyed.items():
        where = f"file_keys[{path!r}]"
        if not isinstance(info, dict):
            raise bad(f"{where} ist kein Objekt")
        if not isinstance(info.get("key"), str) or not info["key"]:
            raise bad(f"{where} ohne key")
        lines = info.get("changed_lines")
        if not isinstance(lines, int) or isinstance(lines, bool) or lines < 0:
            raise bad(f"{where}: changed_lines ist keine Zahl")
        for field in BLOB_FIELDS:
            if field in info and (not isinstance(info[field], str) or not info[field]):
                raise bad(f"{where}: {field} ist kein Text")
        if info.get("reused_from") is not None and not isinstance(info["reused_from"], str):
            raise bad(f"{where}: reused_from ist weder Text noch null")
        if "findings" in info and not isinstance(info["findings"], list):
            raise bad(f"{where}: findings ist keine Liste")
        chain = info.get("reused_chain", [])
        if not isinstance(chain, list) or not all(isinstance(r, str) and r for r in chain):
            raise bad(f"{where}: reused_chain ist keine Liste von Lauf-IDs")
        outside = info.get("outside", [])
        if not isinstance(outside, list) or not all(
                isinstance(item, dict) and isinstance(item.get("finding"), dict)
                and isinstance(item.get("packet_files"), list) and item["packet_files"]
                and all(isinstance(p, str) and p for p in item["packet_files"])
                and isinstance(item.get("file_blob"), str) and item["file_blob"]
                for item in outside):
            raise bad(f"{where}: outside ist keine Liste von Objekten mit finding, packet_files "
                      "und file_blob")
    return keyed


def _write_plan(path: Path, plan: dict, notes=None) -> dict:
    """`plan` zurückschreiben, `_meta` ohne die festen Felder, `notes` (die gegebenen, sonst
    die vorhandenen) als letzter Schlüssel. Rückgabe: der geschriebene Plan, so wie er von der
    Platte gelesen zurückkäme (`write_json`) — ohne zweites Lesen."""
    meta = {k: v for k, v in plan["_meta"].items() if k not in RESERVED_META}
    payload = {k: v for k, v in plan.items() if k not in ("_meta", "notes")}
    if notes is not None:
        payload["notes"] = notes
    elif "notes" in plan:
        payload["notes"] = plan["notes"]
    return write_json(path, meta, payload)


def _base_object(repo: Path, rev) -> str:
    """SHA der gezählten Basis: ein Commit, beim Wurzel-Commit der leere Baum. Nur „kein
    Commit" (`UnknownRevision`) fällt auf die Baum-Suche durch; Zeitgrenze, Startfehler und
    andere git-Fehler behalten ihre Ursache."""
    try:
        return _commit(repo, rev)
    except UnknownRevision:
        pass
    try:
        return _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{tree}}").strip()
    except GitError as exc:
        if exc.returncode == 1:
            raise KitError(f"Basis {rev!r} unbekannt — weder Commit noch Baum") from None
        raise


def _head(repo: Path):
    """SHA von HEAD; None nur, wenn HEAD noch keinen Commit hat."""
    try:
        return _commit(repo, "HEAD")
    except UnknownRevision:
        return None


def _literal_chunks(paths):
    """Pfade als `:(literal)<pfad>`-Pathspecs in Stücken, deren Länge mit Trennzeichen
    `ARG_CHUNK_CHARS` nicht überschreitet — so bleibt jeder Aufruf unter der Grenze der
    Kommandozeile unter Windows. Ein einzelner längerer Pfad steht allein."""
    chunk: list[str] = []
    size = 0
    for path in paths:
        spec = f":(literal){path}"
        if chunk and size + 1 + len(spec) > ARG_CHUNK_CHARS:
            yield chunk
            chunk, size = [], 0
        size += len(spec) + (1 if chunk else 0)
        chunk.append(spec)
    if chunk:
        yield chunk


def _tree_entries(repo: Path, treeish: str, paths) -> dict:
    """Pfad → (Modus, Typ, SHA) für die `paths`, die in `treeish` liegen. `ls-tree` bekommt
    nur diese Pfade als `:(literal)`-Pathspecs (in Stücken, `_literal_chunks`), listet also
    nicht den ganzen Baum; übernommen wird nur, was genau einem Pfad gleicht — ein Pfad, der
    in `treeish` ein Ordner ist, zählt nicht."""
    wanted = sorted(set(paths))
    entries = {}
    for chunk in _literal_chunks(wanted):
        out = _git(repo, "ls-tree", "-r", "-z", "--full-tree", treeish, "--", *chunk)
        for record in out.split("\0"):
            if not record:
                continue
            info, path = record.split("\t", 1)
            if path in wanted:
                mode, kind, sha = info.split()
                entries[path] = (mode, kind, sha)
    return entries


def _worktree_differs(repo: Path, target: str, files, entries: dict) -> list:
    """Paketdateien, deren Stand im Arbeitsbaum von ZIEL abweicht. git vergleicht selbst:
    `git diff --name-only --no-renames ZIEL -- :(literal)<pfade>` (in Stücken), mit den
    Filtern und der Symlink-Behandlung des Repos (auch `core.symlinks=false`); ein
    Submodul nur, wenn sein ausgecheckter Commit abweicht. `git diff` frischt den Index auf
    und schreibt ihn trotz `GIT_OPTIONAL_LOCKS=0` — deshalb läuft es auf einer Kopie des
    Index (`GIT_INDEX_FILE`), der des Nutzers bleibt unberührt (E6). Die Kopie behält die
    Zeit des Index (`copy2`): sonst gälten „racy" Einträge als sauber, und eine gleich
    lange Änderung im selben Zeittakt fiele nicht auf. Dazu kommt, was git
    nicht sieht: eine Datei, die ZIEL gelöscht hat (`entries` = Einträge von ZIEL) und die
    ungetrackt noch da liegt (ein Ordner an ihrer Stelle zählt nicht). Fehlt der Index des
    Nutzers, ist nichts zu vergleichen — gegen einen leeren Index wiche jede Datei ab:
    Rückgabe None (Arbeitsbaum nicht geprüft)."""
    files = sorted(set(files))
    index = Path(_git(repo, "rev-parse", "--git-path", "index").strip())
    index = index if index.is_absolute() else repo / index
    if not index.is_file():
        return None
    differs: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="deep-review-index-") as tmp:
        copy = Path(tmp) / "index"
        shutil.copy2(index, copy)
        env = dict(os.environ)
        env.update(GIT_INDEX_FILE=str(copy), GIT_OPTIONAL_LOCKS="0")
        for chunk in _literal_chunks(files):
            out = _git(repo, "diff", "--name-only", "--no-renames", "--no-ext-diff",
                       "--ignore-submodules=dirty", "-z", target, "--", *chunk, env=env)
            differs.update(p for p in out.split("\0") if p)
    for path in files:
        disk = repo / path
        if (path not in entries and path not in differs and os.path.lexists(disk)
                and (disk.is_symlink() or not disk.is_dir())):
            differs.add(path)
    return sorted(differs)


def _range_notes(repo: Path, pid: str, head, target: str, files, entries: dict) -> list:
    """Hinweise für den Bericht: Der Reviewer liest den Arbeitsbaum, nicht ZIEL."""
    notes = []
    if head != target:
        where = head[:SHORT_SHA_LEN] if head else "ohne Commit"
        notes.append({"packet": pid, "kind": NOTE_TARGET_NOT_HEAD, "files": [],
                      "text": f"ZIEL {target[:SHORT_SHA_LEN]} ist nicht HEAD ({where}) — "
                              "der Reviewer liest den Arbeitsbaum, nicht ZIEL"})
    differs = _worktree_differs(repo, target, files, entries)
    if differs is None:
        notes.append({"packet": pid, "kind": NOTE_WORKTREE_UNKNOWN, "files": [],
                      "text": "Index fehlt, Arbeitsbaum nicht geprüft — der Reviewer liest "
                              "den Arbeitsbaum, ob er ZIEL gleicht, ist offen"})
    elif differs:
        notes.append({"packet": pid, "kind": NOTE_WORKTREE_DIFFERS, "files": differs,
                      "text": f"Arbeitsbaum weicht in {len(differs)} Paketdatei(en) von ZIEL "
                              "ab — der Reviewer liest den Arbeitsbaum"})
    return notes


@functools.lru_cache(maxsize=MESSAGE_CACHE_SIZE)
def _range_message(repo: Path, log_base, target: str) -> bytes:
    """Die Commit-Messages des Bereichs (das Soll): `git log log_base..target`, beim
    Wurzel-Commit `git log target`. Zwischengespeichert, begrenzt auf
    `MESSAGE_CACHE_SIZE` Bereiche — `log_base` und `target` sind SHAs, das Ergebnis also
    unveränderlich."""
    rev = target if log_base is None else f"{log_base}..{target}"
    out = _git(repo, "log", "--no-show-signature", "--format=%B", rev, "--")
    return out.encode("utf-8", errors="surrogateescape")


def _path_message(plan: dict) -> bytes:
    """Message von `bis` im Pfad-Modus: Pfade und Ziel. Ein Verlauf gehört nicht dazu — der
    Pfad-Modus prüft einen Stand, keine Änderung."""
    text = (f"deep-review: Pfad {','.join(plan['paths'])} am Ziel {plan['target']}\n\n"
            "Die Dateien des Pfads stehen in diesem Diff als neu.\n")
    return text.encode("utf-8", errors="surrogateescape")


def _index_info(files, entries: dict, null: str) -> bytes:
    """`update-index --index-info`-Eingabe: die Paketdateien auf den Stand von `entries`.
    Erst entfernen, dann setzen — so steht keine Datei einem gleichnamigen Ordner im Weg."""
    records = [f"0 {null}\t{p}" for p in files if p not in entries]
    records += [f"{entries[p][0]} {entries[p][2]}\t{p}" for p in files if p in entries]
    return b"".join(r.encode("utf-8", errors="surrogateescape") + b"\0" for r in records)


def _helper_commits(repo: Path, run_id: str, pid: str, plan: dict, files,
                    target_entries: dict, spans=None, memo=None) -> tuple[str, str]:
    """`von` = ZIEL mit den Paketdateien auf dem Stand der gezählten Basis (Parent ZIEL),
    `bis` = `von` mit den Paketdateien auf dem Stand von ZIEL (Parent `von`, die Messages
    des Bereichs, im Pfad-Modus `_path_message`); beide unter `refs/deep-review/<lauf>/<id>/`. Nur temporärer Index,
    Objekte und diese Refs.

    Der Baum von `bis` ist der von ZIEL. Nur wenn eine Paketdatei auf dem Stand der Basis
    als Datei/Ordner mit einem Pfad außerhalb des Pakets kollidiert (BASIS hat die Datei
    `a`, ZIEL den Ordner `a/` eines anderen Pakets, oder umgekehrt), kann ein Baum nicht
    beides tragen: `von` verliert den fremden Pfad, und `bis` trägt ihn dann auch nicht —
    so zeigt `von..bis` weiter genau die Paketdateien.

    `spans` (Pfad → Liste `(von, bis)`, `_packet_spans`): eine Datei mit Spanne steht in `von`
    nicht auf dem Stand der Basis, sondern mit dem Inhalt aus `_von_content` (außerhalb der
    Spanne ZIEL, innerhalb Basis), als Blob über `git hash-object -w` geschrieben — `von..bis`
    zeigt so nur die Zeilen der Spanne. Modus: Im ersten Spannen-Paket der Datei (dem mit der
    kleinsten Anfangszeile ihrer Spannen im Plan) trägt sie in `von` den Modus der Basis, so
    dass eine Modusänderung (`chmod +x`) genau einmal erscheint; in den übrigen
    Spannen-Paketen und bei einer neuen Datei den Modus am ZIEL. Eine Datei, die an der Basis
    keine reguläre Datei ist (Symlink, Submodul), hat keine Spannen (`_file_diff` None).
    `memo`: das Diff-Memo des Laufs (`_file_diff`)."""
    target = plan["target"]
    null = "0" * len(target)
    von_entries = _tree_entries(repo, plan["base"], files)
    span = Span(plan["base"], target, plan["log_base"])
    first = {path: min(a for _pid, a, _b in ranges) for path, ranges in _plan_spans(plan).items()}
    for path, ranges in (spans or {}).items():
        diff = _file_diff(repo, span, path, memo) if path in target_entries else None
        if diff is None:
            continue
        base = von_entries.get(path)
        first_here = base is not None and any(a == first.get(path) for a, _b in ranges)
        sha = _git(repo, "hash-object", "-w", "--no-filters", "--stdin",
                   stdin=_von_content(diff, ranges)).strip()
        von_entries[path] = (base[0] if first_here else target_entries[path][0], "blob", sha)
    von_info = _index_info(files, von_entries, null)
    bis_info = _index_info(files, target_entries, null)
    message = (_path_message(plan) if plan.get("mode") == "path"
               else _range_message(repo, plan["log_base"], target))
    with tempfile.TemporaryDirectory(prefix="deep-review-index-") as tmp:
        env = _helper_env(Path(tmp) / "index")
        _git(repo, "read-tree", target, env=env)
        _git(repo, "update-index", "-z", "--replace", "--index-info", env=env, stdin=von_info)
        von_tree = _git(repo, "write-tree", env=env).strip()
        von = _git(repo, "commit-tree", "--no-gpg-sign", "-p", target,
                   "-m", f"deep-review {run_id} {pid}: Basis", von_tree, env=env).strip()
        _git(repo, "update-index", "-z", "--replace", "--index-info", env=env, stdin=bis_info)
        bis_tree = _git(repo, "write-tree", env=env).strip()
        bis = _git(repo, "commit-tree", "--no-gpg-sign", "-p", von, "-F", "-",
                   bis_tree, env=env, stdin=message).strip()
    prefix = f"{REF_ROOT}/{run_id}/{pid}"
    _git(repo, "update-ref", "--stdin",
         stdin=f"update {prefix}/von {von}\nupdate {prefix}/bis {bis}\n".encode("utf-8"))
    return von, bis


def _helper_env(index_file: Path) -> dict:
    """Umgebung für die Hilfscommits: temporärer Index statt dem des Nutzers, feste
    Identität (kein user.name nötig), keine optionalen Sperren."""
    env = dict(os.environ)
    env.update(GIT_INDEX_FILE=str(index_file), GIT_OPTIONAL_LOCKS="0",
               GIT_AUTHOR_NAME=HELPER_NAME, GIT_AUTHOR_EMAIL=HELPER_EMAIL,
               GIT_COMMITTER_NAME=HELPER_NAME, GIT_COMMITTER_EMAIL=HELPER_EMAIL)
    return env


def _refs_hold(repo: Path, run_id: str, pid: str, rng: str) -> bool:
    """Stehen `refs/deep-review/<lauf>/<id>/von|bis` noch auf `rng` (`<von>..<bis>`)?"""
    prefix = f"{REF_ROOT}/{run_id}/{pid}/"
    found = {}
    for line in _git(repo, "for-each-ref", "--format=%(objectname) %(refname)",
                     prefix).splitlines():
        sha, ref = line.split(" ", 1)
        found[ref] = sha
    return f"{found.get(prefix + 'von')}..{found.get(prefix + 'bis')}" == rng


def _check_span(repo: Path, run_id: str, plan: dict, base, target) -> None:
    """`base` None, die gezählte Basis des Plans oder die getippte BASIS (`log_base`);
    `target` None oder ZIEL des Plans. Sonst KitError."""
    base_ok = base is None or _base_object(repo, base) in (plan["base"], plan["log_base"])
    target_ok = target is None or _commit(repo, target) == plan["target"]
    if not (base_ok and target_ok):
        raise KitError(f"Bereich {base}..{target} passt nicht zum Plan von Lauf {run_id} "
                       f"({plan['base']}..{plan['target']})")


def make_packet_range(repo, run_id, packet, base, target):
    """Reviewbarer Bereich eines Pakets; trägt ihn als `range` in `plan.json` ein.

    `packet` ist das Paket aus dem Plan (Dict) oder seine ID; maßgeblich sind die Dateien im
    Plan des Laufs. `base` und `target` dürfen None sein und heißen dann die Werte des Plans;
    sonst muss `base` die gezählte Basis (`base`) oder die getippte BASIS (`log_base`) des
    Plans meinen und `target` dessen `target` (Revision oder SHA), sonst KitError. Ein
    vorhandener `range` kommt ohne neue Refs zurück: bei `split: false` ohne Wurzel-Commit der
    Originalbereich, sonst ein früher gebauter, solange
    `refs/deep-review/<lauf>/<id>/von|bis` noch auf ihm stehen — fehlen sie (`cleanup`,
    anderer Worktree), wird neu gebaut. Sonst baut die Funktion zwei Hilfscommits (Spec 26,
    Paket-Bereich; E6): über einen temporären Index (`GIT_INDEX_FILE`) `read-tree ZIEL`, je
    Paketdatei Modus und Blob aus der gezählten Basis oder entfernt (beim Wurzel-Commit ist
    die Basis leer), `write-tree`, `commit-tree` als `deep-review <deep-review@localhost>`;
    `von` hat Parent ZIEL und die Message „deep-review <lauf> <id>: Basis", `bis` den Baum
    von ZIEL (Ausnahme Datei/Ordner-Kollision, `_helper_commits`), Parent `von` und die
    Commit-Messages des Bereichs; `update-ref refs/deep-review/<lauf>/<id>/von|bis`.
    `git diff von..bis` zeigt so genau die Paketdateien, der Reviewer sieht den vollen Code.
    Ein Paket mit `spans` (Spec 28): die Datei steht in `von` außerhalb der Spanne am ZIEL und
    innerhalb auf dem Stand der Basis (neue Datei: die Zeilen der Spanne fehlen), `bis` bleibt
    der Baum von ZIEL — `von..bis` zeigt nur die Zeilen der Spanne; eine Modusänderung der
    Datei zeigt ihr erstes Spannen-Paket (`_helper_commits`).
    HEAD, Index und Arbeitsbaum des Nutzers bleiben unberührt.

    Lesen, Bauen und Schreiben von `plan.json` laufen unter der Sperre `plan.lock` des
    Laufs (`_plan_lock`); der Plan wird darin neu gelesen — zwei Aufrufe für verschiedene
    Pakete desselben Laufs, auch gleichzeitig, verlieren nichts. Ist ZIEL nicht HEAD oder
    weicht der Arbeitsbaum in Paketdateien von ZIEL ab, steht ein Hinweis unter `notes` im
    Plan (`packet`, `kind` = `target_not_head` | `worktree_differs` | `worktree_unknown`
    — Index fehlt, Arbeitsbaum nicht geprüft —, `files`, `text`), weil
    der Reviewer den Arbeitsbaum liest; HEAD und Arbeitsbaum werden bei jedem Aufruf
    gelesen; jeder Aufruf ersetzt die Hinweise seines Pakets. `notes`
    steht als letzter Schlüssel nach `not_reviewed`. Rückgabe: der Bereich `<von>..<bis>`
    (SHAs) oder der vorhandene."""
    return _packet_range(repo, run_id, packet, base, target)


def _packet_range(repo, run_id, packet, base, target, memo=None):
    """`make_packet_range` mit `memo` für die Spannen-Diffs eines Laufs (`_file_diff`)."""
    repo = _toplevel(repo)
    run_id = _check_run_id(run_id)
    pid = packet.get("id") if isinstance(packet, dict) else packet
    if not isinstance(pid, str):
        raise KitError(f"keine Paket-ID: {pid!r}")
    with _plan_lock(run_dir(repo, run_id), run_id):
        path, plan = _load_plan(repo, run_id)
        order = {p["id"]: i for i, p in enumerate(plan["packets"])}
        if pid not in order:
            raise KitError(f"Paket {pid!r} steht nicht im Plan von Lauf {run_id}")
        entry = plan["packets"][order[pid]]
        _check_span(repo, run_id, plan, base, target)
        target_sha = plan["target"]
        files = list(entry["files"])
        target_entries = _tree_entries(repo, target_sha, files)
        head = _head(repo)
        notes = _range_notes(repo, pid, head, target_sha, files, target_entries)
        rng = entry.get("range")
        if rng is not None and rng != plan.get("range") and not _refs_hold(repo, run_id, pid, rng):
            rng = None
        if rng is None:
            von, bis = _helper_commits(repo, run_id, pid, plan, files, target_entries,
                                       _packet_spans(entry), memo)
            rng = entry["range"] = f"{von}..{bis}"
        kinds = (NOTE_TARGET_NOT_HEAD, NOTE_WORKTREE_DIFFERS, NOTE_WORKTREE_UNKNOWN)
        kept = [n for n in plan.get("notes", []) if n.get("packet") != pid] + notes
        kept.sort(key=lambda n: (order.get(n.get("packet"), len(order)),
                                 kinds.index(n["kind"]) if n.get("kind") in kinds else len(kinds)))
        _write_plan(path, plan, kept)
    return rng


def _reset_ranges(repo: Path, deleted) -> None:
    """Nach dem Löschen: je Lauf, dessen `plan.json` in diesem Repo liegt, die Pakete, deren
    `range` genau auf die gelöschten `von`/`bis` zeigte, wieder auf null — nur nach Kräften:
    unter der Sperre des Plans, ohne auf sie zu warten. Ein Lauf ohne Plan hier (anderer
    Worktree), mit unlesbarem Plan oder mit belegter Sperre bleibt, wie er ist;
    `make_packet_range` prüft die Refs ohnehin und baut dann neu (`_refs_hold`)."""
    built: dict[str, dict[str, dict[str, str]]] = {}
    for ref, sha in deleted:
        parts = ref.split("/")
        if len(parts) == 5 and parts[4] in ("von", "bis") and RUN_ID_RE.fullmatch(parts[2]):
            built.setdefault(parts[2], {}).setdefault(parts[3], {})[parts[4]] = sha
    for run_id, packets in sorted(built.items()):
        directory = run_dir(repo, run_id)
        if not (directory / "plan.json").is_file():
            continue
        try:
            with _plan_lock(directory, run_id, wait=0):
                path, plan = _load_plan(repo, run_id)
                changed = False
                for packet in plan["packets"]:
                    ends = packets.get(packet["id"], {})
                    if packet.get("range") is not None and \
                            packet["range"] == f"{ends.get('von')}..{ends.get('bis')}":
                        packet["range"] = None
                        changed = True
                if changed:
                    _write_plan(path, plan)
        except (KitError, OSError):
            continue


def cleanup(repo, run_id, stale):
    """Hilfscommit-Refs löschen, in einer Transaktion über `git update-ref --stdin`.

    `stale` falsch: alle Refs unter `refs/deep-review/<run_id>/` (`run_id` Pflicht).
    `stale` wahr: die Refs aller anderen Läufe, auch die noch offener, die von `run_id`
    bleiben; `run_id` None löscht alle unter `refs/deep-review/`. Refs gelten für alle
    Worktrees eines Repos: `stale` löscht, mit oder ohne `run_id`, auch die eines Laufs, der
    in einem anderen Worktree noch läuft. Jede Ref wird nur mit ihrem gelesenen Wert gelöscht. Danach steht in jedem
    `plan.json` dieses Repos, dessen Bereiche auf gelöschte Refs zeigten, dort wieder
    `range: null` (`_reset_ranges`, nach Kräften: eine belegte Sperre wird übersprungen,
    nicht abgewartet). Objekte, HEAD, Index und Arbeitsbaum bleiben.
    Rückgabe: die gelöschten Refs, sortiert — auch wenn ein Plan nicht zurückgesetzt wurde."""
    repo = _toplevel(repo)
    if run_id is not None:
        _check_run_id(run_id)
    elif not stale:
        raise KitError("cleanup braucht eine Lauf-ID (--run) oder --stale")
    own = None if run_id is None else f"{REF_ROOT}/{run_id}/"
    doomed = []
    for line in _git(repo, "for-each-ref", "--format=%(objectname) %(refname)",
                     f"{REF_ROOT}/").splitlines():
        sha, ref = line.split(" ", 1)
        mine = own is not None and ref.startswith(own)
        if mine != bool(stale):
            doomed.append((ref, sha))
    if doomed:
        commands = "".join(f"delete {ref} {sha}\n" for ref, sha in doomed)
        _git(repo, "update-ref", "--stdin", stdin=commands.encode("utf-8", errors="surrogateescape"))
        _reset_ranges(repo, doomed)
    return sorted(ref for ref, _ in doomed)


# --- Gegenstellen (Spec 26, Ablauf Schritt 3) -----------------------------------------------
#
# Übernommen aus dem gemessenen Prototyp `docs/superpowers/reports/review-bench/counterparts.py`:
# Auflösung über die Importe der Datei (spezifischster Importpfad), voll qualifizierte
# Modulpfade `a.b.C(...)` zuerst, raise-Stellen transitiv im selben Modul, Weg eines
# Schlüsselwort-Arguments, `except` → Ausnahmen der Aufrufe im try-Block; ohne Importbezug und
# mit mehr als `AMBIGUOUS_MAX` gleichnamigen Definitionen: nichts statt Raten, aber gezählt.

PYTHON_SUFFIXES = frozenset({".py"})                  # Endungen je Sammler, klein; alle mit
DELPHI_SUFFIXES = frozenset({".pas", ".dpr", ".dpk"})  # Sammler: COUNTERPART_SUFFIXES (COLLECTORS)
JS_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})   # Sammler TypeScript
JS_RESOLVE_ORDER = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")   # Endung zu `./x`, in dieser Folge
NAME_LANGS = {".java": "typed", ".cs": "typed", ".c": "typed", ".h": "typed", ".cc": "typed",
              ".cpp": "typed", ".cxx": "typed", ".hpp": "typed", ".hh": "typed", ".hxx": "typed",
              ".go": "go", ".rs": "rust", ".kt": "kotlin", ".kts": "kotlin",
              ".swift": "swift"}   # Namens-Rückfall: Endung → Form der Definition
NAME_SUFFIXES = frozenset(NAME_LANGS)
UNIQUE_NAME_MARK = "(Name eindeutig, ohne Sammler)"   # Marke im Block (Namens-Rückfall)
ASYNC_NOTE = "  async: Aufruf ohne await, das Ergebnis und ein Fehler werden nicht abgewartet"
THROW_TYPE_CHARS = 60      # Typ oder Ausdruck einer throw-/panic-Zeile höchstens so lang
COUNTERPART_MAX_DEFS = 2   # Definitionen je Aufruf im Block (wie im Prototyp)
RAISE_LINES_MAX = 8        # raise-Zeilen je Gegenstelle
FLOW_LINES_MAX = 12        # Zeilen des Wegs je geändertem Schlüsselwort-Argument
DOC_CHARS = 240            # erste Docstring-Zeile höchstens so lang
INDEX_CACHE_SIZE = 1       # Definitions-Indizes so vieler (Repo, ZIEL) je Prozess
# Methodennamen der eingebauten Typen und der Stdlib-Typen, die ein Aufruf auf unbekanntem
# Empfänger meist meint (`m.start()` auf einem Match-Objekt): für sie gilt eine im Repo
# eindeutige Methode nicht als Gegenstelle. `find` steht nicht darin — `finder.find()` soll
# seine eindeutige Methode erreichen; `s.find()` auf einem str wird dann markiert geraten.
BUILTIN_METHOD_NAMES = frozenset({
    # str, bytes
    "capitalize", "casefold", "center", "count", "decode", "encode", "endswith",
    "expandtabs", "format", "format_map", "hex", "index", "isalnum", "isalpha", "isascii",
    "isdecimal", "isdigit", "isidentifier", "islower", "isnumeric", "isprintable", "isspace",
    "istitle", "isupper", "join", "ljust", "lower", "lstrip", "partition", "removeprefix",
    "removesuffix", "replace", "rfind", "rindex", "rjust", "rpartition", "rsplit", "rstrip",
    "split", "splitlines", "startswith", "strip", "swapcase", "title", "translate", "upper",
    "zfill",
    # list, dict, set
    "add", "append", "clear", "copy", "difference", "difference_update", "discard", "extend",
    "fromkeys", "get", "insert", "intersection", "intersection_update", "isdisjoint",
    "issubset", "issuperset", "items", "keys", "pop", "popitem", "remove", "reverse",
    "setdefault", "sort", "symmetric_difference", "union", "update", "values",
    # Dateiobjekte (io)
    "close", "fileno", "flush", "read", "readable", "readline", "readlines", "seek",
    "seekable", "tell", "truncate", "writable", "write", "writelines",
    # re.Match, re.Pattern
    "end", "expand", "findall", "finditer", "fullmatch", "group", "groupdict", "groups",
    "match", "search", "span", "start", "sub", "subn",
})
RECEIVER_GUESS = "(Empfänger unbekannt, Name eindeutig)"   # Marke im Block
NO_COLLECTOR ="Gegenstellen nicht gesammelt (Sprache)"
NOT_IN_TARGET = "nicht als Datei im Baum des ZIELS"
SKIP_NODE_MODULES = "unter node_modules, Gegenstellen nicht gesammelt"
SKIP_SYNTAX = "Syntaxfehler"
SKIP_SYMLINK = "Symlink"
SKIP_NOT_UTF8 = "Pfad nicht UTF-8"
SKIP_GITLINK = "Submodul (gitlink), keine Datei"
SKIP_UNBALANCED = "Blöcke gehen nicht auf (Delphi-Scanner)"
# Grund in `unparsed` für eine gelesene Delphi-Datei: `<n> SKIP_BRANCH (<zeilen>)`.
SKIP_BRANCH = "geänderte Zeile(n) in nicht gelesenem bedingtem Zweig"
_BRANCH_REASON = re.compile(r"(\d+) " + re.escape(SKIP_BRANCH) + r" \(.*\)")
QUALITY_INTRO = "## Gegenstellen\n\nGegenstellen nicht gesammelt (Fokus quality).\n"
_C_ESCAPES = {ord(k): ord(v) for k, v in
              {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
               '"': '"', "\\": "\\"}.items()}
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
_TRIES = (ast.Try, *((ast.TryStar,) if hasattr(ast, "TryStar") else ()))


class Collected(NamedTuple):
    """Rückgabe eines Sammlers (`collect_python`, `collect_delphi`).

    `entries`: je Stelle, die die Sammelregel trifft, ein Dict `{"file", "line", "kind",
    "lines"}` — `kind` `call` oder `except` (Python; TypeScript: `### <datei>:<zeile> catch
    (e)`), `call` oder `owner` (Delphi: `###
    <datei>:<zeile> <Op> auf <Empfänger>: <Typ>`, dann je Klasse `- Gegenstelle …`,
    `  inherited Create(…) at <datei>:<zeile>`, `  Besitz (RTL): …`; ein Delphi-Aufruf
    trägt `  deklariert: <datei>:<zeile>` für den Kopf), `lines[0]` die Überschrift
    `### <datei>:<zeile> …` (`### <datei>:<zeile>:<spalte> …`, wenn eine Zeile mehrere
    Einträge für denselben Namen hat), danach die Zeilen `- Gegenstelle <Name> [<datei>:<zeile>]:
    <Signatur>`, `  Doc: …`, `  wirft: <Typen>`, `    raise <Typ> at <datei>:<zeile>`,
    `  geändert: <arg>=<wert>; Weg:` mit eingerückten Wegzeilen; sortiert nach Datei, Zeile,
    Art. `unresolved`: Aufrufe ohne Importbezug mit mehr als `AMBIGUOUS_MAX` gleichnamigen
    Definitionen — auch Weitergaben eines geänderten Arguments, deren Weg dort endet — nicht
    im Block, aber gezählt. `unparsed`: Paare `(datei, grund)` der eigenen Dateien (aus
    `files`), die der Sammler am ZIEL nicht lesen konnte (Python: `Syntaxfehler`,
    `Symlink`, `Pfad nicht UTF-8`, `Submodul (gitlink), keine Datei`; Delphi dieselben, statt
    `Syntaxfehler` aber `SKIP_UNBALANCED`, wenn die Blockzählung des Scanners nicht aufgeht;
    sonst `NOT_IN_TARGET`), sortiert — übersprungen, im Paketblock genannt und gezählt. Bei
    Delphi steht hier auch eine gelesene Datei, deren geänderte Zeilen zum Teil in einem nicht
    gelesenen bedingten Zweig liegen: Grund `<n> SKIP_BRANCH (<zeilen>)`, im Block mit den
    Zeilen genannt und gezählt; ihre übrigen Stellen stehen in `entries`."""
    entries: list
    unresolved: int
    unparsed: list


def _has_collector(path: str) -> bool:
    """Hat die Datei nach Endung einen Sammler (`COLLECTORS`)?"""
    return any(collector.accepts(path) for collector in COLLECTORS)


def _under_skills(path: str) -> bool:
    return path == ".skills" or path.startswith(".skills/")


def _unquote_path(raw: str) -> str:
    """Pfad aus einer `---`/`+++`-Zeile von `git diff`: ohne den Tab, den git bei Pfaden mit
    Leerzeichen anhängt, und ohne C-Quoting (`"b/\\303\\244.py"` → `b/ä.py`)."""
    raw = raw[:-1] if raw.endswith("\t") else raw
    if len(raw) < 2 or raw[0] != '"' or raw[-1] != '"':
        return raw
    data = raw[1:-1].encode("utf-8", errors="surrogateescape")
    out = bytearray()
    i = 0
    while i < len(data):
        byte = data[i]
        if byte != 0x5C or i + 1 >= len(data):
            out.append(byte)
            i += 1
        elif 0x30 <= data[i + 1] <= 0x37:
            out.append(int(data[i + 1:i + 4], 8) & 0xFF)
            i += 4
        else:
            out.append(_C_ESCAPES.get(data[i + 1], data[i + 1]))
            i += 2
    return out.decode("utf-8", errors="surrogateescape")


def _changed_lines(repo: Path, span: Span, files) -> dict:
    """Geänderte Zeilen am ZIEL je Datei, aus den Hunks von `_diff_hunks` (dieselben wie für
    die Spannen). Eine reine Löschung ändert keine Zeile am ZIEL; eine gelöschte Datei fehlt."""
    changed: dict[str, set] = {}
    for path, hunks in _diff_hunks(repo, span, files).items():
        for _a, _b, start, count in hunks:
            if count:
                changed.setdefault(path, set()).update(range(start, start + count))
    return changed


def _is_python(path: str) -> bool:
    """Python-Datei nach Endung, ohne Rücksicht auf Groß/Klein — wie `_has_collector`."""
    return PurePosixPath(path).suffix.lower() in PYTHON_SUFFIXES


def _link_dest(path: str, raw: bytes):
    """Ziel eines Symlinks `path` im Repo (normalisiert, relativ zur Wurzel) oder None, wenn es
    absolut ist oder aus dem Repo hinausführt."""
    dest = raw.decode("utf-8", errors="surrogateescape")
    if not dest or dest.startswith("/"):
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), dest))
    return None if joined == ".." or joined.startswith("../") else joined


def _link_target(links: dict, rel: str):
    """Endziel eines Pfads über Symlinks im Repo (`links`: Pfad → Ziel oder None); None bei
    Zyklus oder Ziel außerhalb."""
    seen = set()
    while rel in links:
        if rel in seen:
            return None
        seen.add(rel)
        rel = links[rel]
        if rel is None:
            return None
    return rel


def _python_sources(repo: Path, target: str, links: dict | None = None) -> tuple[dict, dict]:
    """(Pfad → Bytes aller Python-Blobs am ZIEL, Pfad → Grund der übersprungenen), gelesen aus
    Git (`ls-tree`, `cat-file --batch` als Bytes), nie aus dem Arbeitsbaum. Ohne `.skills/`;
    im zweiten Dict stehen Einträge, die im Baum liegen, aber nicht gelesen werden: Symlinks
    (`SKIP_SYMLINK`), Pfade, die kein UTF-8 sind (`SKIP_NOT_UTF8`), und Submodule mit
    `.py`-Namen (`SKIP_GITLINK`). Ein übergebenes Dict `links` bekommt je Symlink sein Ziel
    im Repo (`_link_dest`, None ohne)."""
    return _tree_sources(repo, target, _is_python, links)


def _tree_sources(repo: Path, target: str, accept, links: dict | None = None) -> tuple[dict, dict]:
    """Wie `_python_sources`, für die Pfade, die `accept(pfad)` annimmt (Python, Delphi)."""
    blobs, skipped = [], {}
    for record in _git(repo, "ls-tree", "-r", "-z", "--full-tree", target).split("\0"):
        if not record:
            continue
        info, path = record.split("\t", 1)
        mode, kind, sha = info.split()
        if not accept(path) or _under_skills(path):
            continue
        if kind == "commit":
            skipped[path] = SKIP_GITLINK
        elif kind != "blob":
            continue
        elif not _is_utf8(path):
            skipped[path] = SKIP_NOT_UTF8
        elif mode == "120000":
            skipped[path] = SKIP_SYMLINK
            if links is not None:
                blobs.append((path, sha, True))
        else:
            blobs.append((path, sha, False))
    if not blobs:
        return {}, skipped
    feed = "".join(f"{sha}\n" for _, sha, _link in blobs).encode("ascii")
    data = _git_bytes(repo, "cat-file", "--batch", stdin=feed)
    sources, pos = {}, 0
    for path, _sha, is_link in blobs:
        end = data.index(b"\n", pos)
        fields = data[pos:end].split()
        if len(fields) != 3:
            raise KitError(f"git cat-file: unerwartete Antwort für {path}: {data[pos:end]!r}")
        size = int(fields[2])
        content = data[end + 1:end + 1 + size]
        if is_link:
            links[path] = _link_dest(path, content)
        else:
            sources[path] = content
        pos = end + 1 + size + 1
    return sources, skipped


def _walk_defs(tree):
    """Definitionen auf Modulebene und Methoden von Klassen auf Modulebene: (Klasse, Knoten)."""
    for node in tree.body:
        if isinstance(node, (*_FUNCS, ast.ClassDef)):
            yield None, node
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, _FUNCS):
                    yield node.name, item


class _PyIndex:
    """Alle Definitionen am ZIEL: Name → [(datei, qualname, knoten)]; Bäume je Datei;
    Python-Dateien ohne Baum in `unreadable` (Pfad → Grund: `Syntaxfehler`, `Symlink`,
    `Pfad nicht UTF-8`, Submodul) — übersprungen und gezählt. `links` hält je Symlink sein
    Ziel im Repo (None: keins), `raises_memo` die raise-Stellen je Definition, `source` die
    Bytes je Datei für Zeilen aus dem Quelltext."""

    def __init__(self, sources: dict, skipped: dict | None = None,
                 links: dict | None = None) -> None:
        self.trees: dict[str, ast.Module] = {}
        self.defs: dict[str, list] = {}
        self.unreadable: dict[str, str] = dict(skipped or {})
        self.links: dict[str, str | None] = dict(links or {})
        self.raises_memo: dict[tuple, list] = {}
        self.source: dict[str, bytes] = {}
        self._lines: dict[str, list] = {}
        self._prefixes: dict[str, set] = {}
        self._imports: dict[str, dict] = {}
        for rel in sorted(sources):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(sources[rel], filename=rel)
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                self.unreadable[rel] = SKIP_SYNTAX
                continue
            self.trees[rel] = tree
            self.source[rel] = sources[rel]
            for cls, node in _walk_defs(tree):
                qual = f"{cls}.{node.name}" if cls else node.name
                self.defs.setdefault(node.name, []).append((rel, qual, node))

    def not_indexed(self) -> dict:
        """Python-Dateien am ZIEL, in denen keine Gegenstelle gesucht wird (Pfad → Grund):
        `unreadable` ohne Submodule (keine Python-Dateien) und ohne Symlinks, deren Ziel —
        auch über weitere Symlinks — im Index steht; deren Definitionen sind unter dem Ziel
        schon gesucht."""
        out = {}
        for rel, reason in self.unreadable.items():
            if reason == SKIP_GITLINK:
                continue
            if reason == SKIP_SYMLINK and _link_target(self.links, rel) in self.trees:
                continue
            out[rel] = reason
        return out

    def _utf8_lines(self, rel: str) -> list:
        """Zeilen einer Datei als UTF-8-Bytes, so wie `ast` sie misst: dekodiert nach
        Coding-Cookie bzw. BOM (`tokenize.detect_encoding`, `utf-8-sig` ohne BOM) und neu als
        UTF-8 kodiert — die Spalten der Knoten sind UTF-8-Offsets in der dekodierten Zeile.
        Getrennt nur an `\\n`, `\\r\\n`, `\\r` wie im Parser."""
        lines = self._lines.get(rel)
        if lines is None:
            raw = self.source.get(rel, b"")
            try:
                encoding = tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
                text = raw.decode(encoding)
            except (SyntaxError, LookupError, UnicodeDecodeError):
                text = raw.decode("utf-8", errors="replace")
            lines = self._lines[rel] = text.encode("utf-8", errors="replace").splitlines()
        return lines

    def segment(self, rel: str, node) -> str:
        """Erste Zeile von `node` aus dem Quelltext, ab seiner Spalte (bei einzeiligen Knoten
        bis zu ihrem Ende), höchstens `DOC_CHARS` Zeichen — ohne `ast.unparse` des Knotens."""
        lines = self._utf8_lines(rel)
        if not 0 < node.lineno <= len(lines):
            return ""
        raw = lines[node.lineno - 1]
        end = node.end_col_offset if node.end_lineno == node.lineno else None
        text = raw[node.col_offset:end].decode("utf-8", errors="replace").strip()
        return text if len(text) <= DOC_CHARS else text[:DOC_CHARS] + "…"

    def column(self, rel: str, node) -> int:
        """Spalte von `node` in Zeichen, 1-basiert (wie `datei:zeile:spalte` in Compilern)."""
        lines = self._utf8_lines(rel)
        if not 0 < node.lineno <= len(lines):
            return node.col_offset + 1
        return len(lines[node.lineno - 1][:node.col_offset].decode("utf-8", errors="replace")) + 1

    def module_file(self, module):
        """Datei zu einem Modulpfad `a.b.c` (auch unter `src/`), sonst None."""
        if not module:
            return None
        base = module.replace(".", "/")
        for cand in (f"src/{base}.py", f"src/{base}/__init__.py", f"{base}.py",
                     f"{base}/__init__.py"):
            if cand in self.trees:
                return cand
        return None

    def import_prefixes(self, rel: str) -> set:
        """Dateien und Pakete (`pkg/`), aus denen `rel` Namen bezieht — der spezifischste
        Importpfad: `from a.b import C` nimmt `a/b/C.py`, wenn es die gibt, sonst `a/b.py`
        bzw. das Paket `a/b/`. Relative Importe gelten vom Paket der Datei aus."""
        if rel in self._prefixes:
            return self._prefixes[rel]
        out: set[str] = set()
        tree = self.trees.get(rel)

        def add(found):
            if found:
                out.add(found.rsplit("/", 1)[0] + "/" if found.endswith("__init__.py") else found)

        for node in ast.walk(tree) if tree is not None else ():
            if isinstance(node, ast.ImportFrom):
                module = _from_module(rel, node)
                for alias in node.names:
                    add(self.module_file(f"{module}.{alias.name}" if module else alias.name)
                        or self.module_file(module))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    add(self.module_file(alias.name))
        self._prefixes[rel] = out
        return out

    def import_names(self, rel: str) -> dict:
        """Die Namen, die die Importe von `rel` binden: Name → ("module", modulpfad) für ein
        Modul (`import a.b` bindet `a` und `a.b`, `import a.b as x` bindet `x`, `from a
        import b` bindet `b`, wenn `a.b` ein Modul im Repo ist) oder ("name", modulpfad,
        name) für einen Namen aus einem Modul (`from a import C`)."""
        if rel in self._imports:
            return self._imports[rel]
        out: dict[str, tuple] = {}
        tree = self.trees.get(rel)
        for node in ast.walk(tree) if tree is not None else ():
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        out[alias.asname] = ("module", alias.name)
                        continue
                    parts = alias.name.split(".")
                    for k in range(1, len(parts) + 1):
                        out.setdefault(".".join(parts[:k]), ("module", ".".join(parts[:k])))
            elif isinstance(node, ast.ImportFrom):
                module = _from_module(rel, node)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    full = f"{module}.{alias.name}" if module else alias.name
                    if module is None or self.module_file(full):
                        out[alias.asname or alias.name] = ("module", full)
                    else:
                        out[alias.asname or alias.name] = ("name", module, alias.name)
        self._imports[rel] = out
        return out

    def _has_class(self, rel: str, name: str) -> bool:
        tree = self.trees.get(rel)
        return tree is not None and any(
            isinstance(n, ast.ClassDef) and n.name == name for n in tree.body)

    def _reexport(self, found: str, name: str):
        """Wohin das Modul `found` den Namen `name` weiterreicht, eine Ebene: bindet es ihn
        per `from .x import name` (etwa im `__init__.py` eines Pakets), (datei, name) dort,
        sonst None."""
        entry = self.import_names(found).get(name)
        if entry is None or entry[0] != "name":
            return None
        home = self.module_file(entry[1])
        return (home, entry[2]) if home else None

    def _class_home(self, found: str, name: str):
        """(datei, klasse) für die Klasse `name` aus dem Modul `found` — dort definiert oder
        von dort eine Ebene weitergereicht (`_reexport`) —, sonst None."""
        if self._has_class(found, name):
            return found, name
        home = self._reexport(found, name)
        return home if home and self._has_class(*home) else None

    def _module_defs(self, found: str, name: str) -> list:
        """Die Funktion oder Klasse `name` des Moduls `found` — dort definiert oder eine Ebene
        weitergereicht (`_reexport`, auch unter anderem Namen)."""
        exact = [c for c in self.defs.get(name, []) if c[0] == found and c[1] == name]
        home = None if exact else self._reexport(found, name)
        if home:
            exact = [c for c in self.defs.get(home[1], []) if c[0] == home[0] and c[1] == home[1]]
        return exact

    def _guess(self, name: str):
        """Empfänger unbekannt: die eine Klasse oder Methode namens `name` im Repo, mit
        `RECEIVER_GUESS` markiert; keine, mehrere oder ein Name aus `BUILTIN_METHOD_NAMES`
        ergeben nichts, gezählt."""
        if name in BUILTIN_METHOD_NAMES:
            return [], True
        members = [c for c in self.defs.get(name, [])
                   if "." in c[1] or isinstance(c[2], ast.ClassDef)]
        if len(members) != 1:
            return [], True
        rel, qual, node = members[0]
        return [(rel, f"{qual} {RECEIVER_GUESS}", node)], False

    def receiver(self, dotted: str, from_file: str):
        """Wohin der Empfänger `dotted` eines Attribut-Aufrufs zeigt, nur über einen
        Importbezug oder eine Klasse: (datei, None) für ein Modul im Repo, (datei, klasse)
        für eine Klasse auf Modulebene (in der eigenen Datei, importiert oder als
        `modul.Klasse`, auch über einen Re-Export eines Pakets), EXTERNAL für ein Modul
        außerhalb des Repos, None, wenn der Typ unbekannt ist (eine Variable, ein Ausdruck,
        ein Attribut eines Moduls)."""
        parts = dotted.split(".")
        imports = self.import_names(from_file)
        for k in range(len(parts), 0, -1):
            entry = imports.get(".".join(parts[:k]))
            if entry is None:
                continue
            rest = parts[k:]
            if entry[0] == "name":
                found = self.module_file(entry[1])
                if found is None:
                    return EXTERNAL
                return None if rest else self._class_home(found, entry[2])
            files = [self.module_file(".".join([entry[1], *rest[:j]]))
                     for j in range(len(rest) + 1)]
            if not any(files):
                return EXTERNAL
            if files[-1]:
                return files[-1], None
            if len(files) > 1 and files[-2]:
                return self._class_home(files[-2], rest[-1])
            return None
        if len(parts) == 1 and self._has_class(from_file, parts[0]):
            return from_file, parts[0]
        return None

    def resolve(self, name: str, from_file: str):
        """(Definitionen, mehrdeutig) zu einem Namen: bevorzugt die eigene Datei, dann die
        importierten Dateien und Pakete; ohne Importbezug und mit mehr als `AMBIGUOUS_MAX`
        Kandidaten keine — `mehrdeutig` wahr."""
        cands = self.defs.get(name, [])
        if not cands:
            return [], False
        prefixes = self.import_prefixes(from_file)

        def rank(cand):
            rel = cand[0]
            if rel == from_file:
                return 0
            if any(rel == p or (p.endswith("/") and rel.startswith(p)) for p in prefixes):
                return 1
            return 2

        ranked = sorted(cands, key=rank)
        best = rank(ranked[0])
        if best == 2 and len(cands) > AMBIGUOUS_MAX:
            return [], True
        return [c for c in ranked if rank(c) == best][:COUNTERPART_MAX_DEFS], False

    def resolve_call(self, call: ast.Call, from_file: str):
        """Wie `resolve` für `name(...)`. Ein Attribut-Aufruf `x.name(...)` geht zuerst über
        einen Importbezug, `self`/`cls`/`super()` oder eine bekannte Klasse (`receiver`): ein
        Modul im Repo (`import helpers; helpers.load()`, `a.b.f()`) nimmt genau dessen
        Funktion, auch eine Ebene weitergereicht (`import pkg; pkg.load()` mit `from .impl
        import load` in `pkg/__init__.py`); eine Klasse (`Klasse.name()`,
        `Klasse(...).name()`, auch über einen Re-Export) ihre Methode — sonst wie `self` über
        den Namen —; `self`, `cls` und `super()` gehen über den Namen.

        Empfängerregel bei unbekanntem Typ (eine Variable `finder.find()`, ein Attribut
        `self.x.m()`, ein Aufrufergebnis): Gegenstelle ist die eine Klasse oder Methode
        dieses Namens im Repo, im Block markiert mit `RECEIVER_GUESS` — nur, wenn es genau
        eine gibt und der Name nicht in `BUILTIN_METHOD_NAMES` steht (`m.start()` auf einem
        Match-Objekt). Sonst, bei einem Modul außerhalb des Repos und bei einem Modul ohne
        diese Funktion gibt es nichts; die Stelle zählt als nicht aufgelöst, wenn es
        gleichnamige Definitionen gibt."""
        name = _callee_name(call) or ""
        if not isinstance(call.func, ast.Attribute):
            return self.resolve(name, from_file)
        recv = call.func.value
        if (isinstance(recv, ast.Name) and recv.id in ("self", "cls")) or (
                isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name)
                and recv.func.id == "super" and not recv.args):
            return self.resolve(name, from_file)
        made = isinstance(recv, ast.Call)
        dotted = _dotted(recv.func if made else recv)
        target = self.receiver(dotted, from_file) if dotted else None
        if made and not (isinstance(target, tuple) and target[1]):
            target = None   # nur `Klasse(...).name()` hat einen bekannten Typ
        module = isinstance(target, tuple) and target[1] is None
        if module:
            exact = self._module_defs(target[0], name)
            if exact:
                return exact[:COUNTERPART_MAX_DEFS], False
        cands = self.defs.get(name, [])
        if not cands:
            return [], False
        if module or target is EXTERNAL:
            return [], True
        if target is None:
            return self._guess(name)
        found, cls = target
        exact = [c for c in cands if c[0] == found and c[1] == f"{cls}.{name}"]
        if exact:
            return exact[:COUNTERPART_MAX_DEFS], False
        return self.resolve(name, from_file)


def _from_module(rel: str, node: ast.ImportFrom):
    """Absoluter Modulpfad eines `from … import`; relative Importe vom Paket der Datei aus."""
    if not node.level:
        return node.module
    parts = PurePosixPath(rel).parent.parts
    if node.level - 1 > len(parts):
        return None
    package = list(parts[:len(parts) - (node.level - 1)])
    if node.module:
        package.append(node.module)
    return ".".join(package) or None


def _callee_name(call: ast.Call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


@functools.lru_cache(maxsize=INDEX_CACHE_SIZE)
def _python_index(repo: Path, target: str) -> _PyIndex:
    """Definitions-Index am ZIEL, je (Repo, SHA) einmal gebaut — `target` ist ein SHA, der
    Index also unveränderlich."""
    links: dict = {}
    sources, skipped = _python_sources(repo, target, links)
    return _PyIndex(sources, skipped, links)


def _target_def(node):
    """Was ein Aufruf erreicht: bei einer Klasse ihr `__init__` (None ohne), sonst die
    Funktion selbst."""
    if isinstance(node, ast.ClassDef):
        return next((b for b in node.body if isinstance(b, _FUNCS) and b.name == "__init__"),
                    None)
    return node


def _signature(node) -> str:
    if isinstance(node, ast.ClassDef):
        bases = [ast.unparse(b) for b in node.bases] + [ast.unparse(k) for k in node.keywords]
        head = f"class {node.name}" + (f"({', '.join(bases)})" if bases else "")
        init = _target_def(node)
        return f"{head}: {_signature(init)}" if init is not None else head
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({ast.unparse(node.args)})"


def _own_nodes(fn):
    """Knoten im Rumpf von `fn`, ohne in geschachtelte Funktionen, Klassen und Lambdas zu
    steigen."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        item = stack.pop()
        yield item
        if not isinstance(item, (*_FUNCS, ast.ClassDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(item))


def _factory(index: _PyIndex, rel: str, scope, name: str):
    """Ist `name` in `raise name(...)` eine Funktion statt eines Typs? Gesucht wird in
    `scope` (geschachtelte Funktionen), dann auf Modulebene von `rel`, dann in den Dateien
    seiner Importe. None: keine Funktion dieses Namens bekannt (eine Klasse, ein Parameter,
    ein Builtin) — der Name ist der Typ. Sonst (datei, knoten) der Funktion, knoten None bei
    mehreren Kandidaten."""
    local = [n for n in ast.walk(scope) if isinstance(n, _FUNCS) and n.name == name
             and n is not scope]
    found = [(rel, n) for n in local]
    if not found:
        cands = [(drel, d) for drel, qual, d in index.defs.get(name, []) if qual == name]
        found = [c for c in cands if c[0] == rel]
        if not found:
            prefixes = index.import_prefixes(rel)
            found = [c for c in cands if any(
                c[0] == p or (p.endswith("/") and c[0].startswith(p)) for p in prefixes)]
    funcs = [c for c in found if isinstance(c[1], _FUNCS)]
    if not funcs:
        return None
    return funcs[0] if len(found) == 1 else (funcs[0][0], None)


def _returned_type(index: _PyIndex, rel: str, fn, depth: int):
    """Der Typ, den die Fabrik `fn` zurückgibt, wenn er eindeutig ist: die Annotation
    (`-> KitError`), sonst der gemeinsame Typ aller `return X(...)` (Fabriken darin bis
    `depth` tief aufgelöst). None, wenn das nicht eindeutig ist."""
    returns = fn.returns
    if isinstance(returns, ast.Constant) and isinstance(returns.value, str):
        try:
            returns = ast.parse(returns.value, mode="eval").body
        except SyntaxError:
            returns = None
    if isinstance(returns, (ast.Name, ast.Attribute)):
        return ast.unparse(returns)
    values = [n.value for n in _own_nodes(fn) if isinstance(n, ast.Return)]
    if depth <= 0 or not values or not all(isinstance(v, ast.Call) for v in values):
        return None
    kinds = {_exc_type(index, rel, fn, v, depth - 1) for v in values}
    kind = kinds.pop() if len(kinds) == 1 else None
    return None if kind is None or kind.endswith("(...)") else kind


def _exc_type(index: _PyIndex, rel: str, scope, exc, depth: int) -> str:
    """Typ einer raise-Stelle für `wirft:`. `raise X` und `raise X(...)` nennen `X`; ist `X`
    eine Funktion (eine Fabrik wie `bad(...)`, die eine Ausnahme liefert), steht ihr
    Rückgabetyp da, wenn er eindeutig ist (`_returned_type`), sonst `X(...)` — nie der Name
    der Fabrik, als wäre er ein Typ."""
    if not isinstance(exc, ast.Call):
        return ast.unparse(exc)
    if not isinstance(exc.func, ast.Name):
        return ast.unparse(exc.func)
    name = exc.func.id
    factory = _factory(index, rel, scope, name)
    if factory is None:
        return name
    frel, fn = factory
    returned = _returned_type(index, frel, fn, depth) if fn is not None else None
    return returned or f"{name}(...)"


def _raises_in(index: _PyIndex, rel: str, node, depth: int, seen: set) -> list:
    """(Typ, Zeile) aller `raise` in `node`, transitiv über Aufrufe von Funktionen desselben
    Moduls bis `depth` Ebenen tief."""
    key = (rel, node.lineno)
    if key in seen:
        return []
    seen.add(key)
    out = []
    for item in ast.walk(node):
        if isinstance(item, ast.Raise) and item.exc is not None:
            out.append((_exc_type(index, rel, node, item.exc, FACTORY_DEPTH), item.lineno))
        elif depth > 0 and isinstance(item, ast.Call):
            for drel, _qual, dnode in index.defs.get(_callee_name(item) or "", []):
                if drel == rel and isinstance(dnode, _FUNCS):
                    out += _raises_in(index, rel, dnode, depth - 1, seen)
    return out


def _raises(index: _PyIndex, rel: str, node) -> list:
    """raise-Stellen einer Definition (Tiefe `RAISE_DEPTH`), nach Zeile, ohne Doppelte — je
    Definition einmal berechnet (`index.raises_memo`)."""
    if node is None:
        return []
    key = (rel, node.lineno, node.col_offset)
    if key not in index.raises_memo:
        found = _raises_in(index, rel, node, RAISE_DEPTH, set())
        index.raises_memo[key] = sorted(set(found), key=lambda r: (r[1], r[0]))
    return index.raises_memo[key]


def _param_flow(index: _PyIndex, rel: str, fn, param: str, depth: int, seen: set,
                unresolved: set) -> list:
    """Wo landet ein Parameter: Bedingungen, die ihn prüfen, und Weitergaben als
    Schlüsselwort an aufgelöste Gegenstellen (rekursiv, `depth` Funktionen tief). Endet der
    Weg an einer mehrdeutigen Gegenstelle, zählt die Weitergabe in `unresolved`."""
    if depth == 0 or (rel, fn.lineno, param) in seen:
        return []
    seen.add((rel, fn.lineno, param))
    lines = []
    for item in ast.walk(fn):
        if isinstance(item, (ast.If, ast.IfExp, ast.While)) and any(
                isinstance(x, ast.Name) and x.id == param for x in ast.walk(item.test)):
            body = item.body if isinstance(item.body, list) else [item.body]
            first = index.segment(rel, body[0]) if body else ""
            lines.append(f"{rel}:{item.lineno}: if {ast.unparse(item.test)}: {first}")
        if isinstance(item, ast.Call):
            for kw in item.keywords:
                if isinstance(kw.value, ast.Name) and kw.value.id == param and kw.arg:
                    defs, ambiguous = index.resolve_call(item, rel)
                    if ambiguous:
                        unresolved.add((rel, item.lineno, item.col_offset))
                    for drel, qual, dnode in defs:
                        if isinstance(dnode, _FUNCS):
                            callee, _, mark = qual.partition(" ")   # Marke RECEIVER_GUESS
                            lines.append(f"{rel}:{item.lineno}: {param} -> {callee}({kw.arg}=...) "
                                         f"{mark + ' ' if mark else ''}[{drel}:{dnode.lineno}]")
                            lines += _param_flow(index, drel, dnode, kw.arg, depth - 1, seen,
                                                 unresolved)
    return lines


def _counterpart_head(drel: str, qual: str, node, raises: list) -> list:
    """`- Gegenstelle …`, erste Docstring-Zeile, `wirft:` und die raise-Zeilen."""
    lines = [f"- Gegenstelle {qual} [{drel}:{node.lineno}]: {_signature(node)}"]
    doc = ast.get_docstring(node)
    if doc and doc.strip():
        lines.append("  Doc: " + doc.strip().splitlines()[0].strip()[:DOC_CHARS])
    if raises:
        lines.append("  wirft: " + ", ".join(sorted({t for t, _ in raises})))
        lines += [f"    raise {t} at {drel}:{n}" for t, n in raises[:RAISE_LINES_MAX]]
    return lines


def _touches(changed: list, start: int, end: int) -> bool:
    """Liegt eine der sortierten geänderten Zeilen in `start..end` (inklusiv)? Per Bisektion,
    ohne die Zeilen des Bereichs aufzuzählen."""
    pos = bisect.bisect_left(changed, start)
    return pos < len(changed) and changed[pos] <= end


def _call_head(name: str) -> str:
    """Kopf eines Aufruf-Eintrags hinter `### <datei>:<zeile>` — für alle Sammler gleich."""
    return f"ruft {name}(...)"


class _Sites:
    """Die Einträge einer Datei, von allen Sammlern gleich gebaut: `add` legt einen Eintrag
    `### <datei>:<zeile> <kopf>` an, außer er gleicht einem früheren derselben Zeile, Art und
    desselben Namens; `done` liefert sie, und bleiben auf einer Zeile mehrere Einträge
    gleicher Art und gleichen Namens, trägt ihre Überschrift die Spalte:
    `### <datei>:<zeile>:<spalte> <kopf>`. Einträge ohne diese Regeln (geänderte
    `except`/`catch`) hängen direkt an `entries`."""

    def __init__(self, rel: str) -> None:
        self.rel, self.entries = rel, []
        self._shown: set = set()
        self._groups: dict[tuple, list] = {}

    def add(self, kind: str, line: int, name: str, col: int, head: str, body: list) -> None:
        key = (line, kind, name, tuple(body))
        if key in self._shown:
            return
        self._shown.add(key)
        entry = {"file": self.rel, "line": line, "kind": kind,
                 "lines": [f"### {self.rel}:{line} {head}", *body]}
        self.entries.append(entry)
        self._groups.setdefault((line, kind, name), []).append((entry, col, head))

    def done(self) -> list:
        for (line, _kind, _name), group in self._groups.items():
            if len(group) > 1:
                for entry, col, head in group:
                    entry["lines"][0] = f"### {self.rel}:{line}:{col} {head}"
        return self.entries


def _handler_span(handler: ast.ExceptHandler) -> tuple[int, int]:
    end = handler.type.end_lineno if handler.type is not None else handler.lineno
    return handler.lineno, end


def _python_sites(index: _PyIndex, rel: str, tree, lines: set, unresolved: set) -> list:
    """Die Stellen einer Datei nach der Sammelregel (Spec 26, Schritt 3). Je Aufruf ein
    Eintrag (zwei Aufrufe derselben Funktion auf einer Zeile behalten je ihre geänderten
    Argumente); ein Eintrag, der einem früheren derselben Zeile gleicht, entfällt. Bleiben auf
    einer Zeile mehrere Einträge für denselben Namen, trägt ihre Überschrift die Spalte des
    Aufrufs: `### <datei>:<zeile>:<spalte> ruft <name>(...)` (Zeichen, 1-basiert)."""
    sites = _Sites(rel)
    changed = sorted(lines)
    for node in ast.walk(tree):
        # geänderte except-Klausel: was können die Aufrufe im try-Block werfen?
        if isinstance(node, _TRIES):
            for handler in node.handlers:
                if not _touches(changed, *_handler_span(handler)):
                    continue
                found, reached = [], set()
                for stmt in node.body:
                    for call in ast.walk(stmt):
                        if not isinstance(call, ast.Call):
                            continue
                        defs, ambiguous = index.resolve_call(call, rel)
                        if ambiguous:
                            unresolved.add((rel, call.lineno, call.col_offset))
                        for drel, qual, dnode in defs:
                            raises = _raises(index, drel, _target_def(dnode))
                            if raises and (drel, dnode.lineno) not in reached:
                                reached.add((drel, dnode.lineno))
                                found.append(_counterpart_head(drel, qual, dnode, raises))
                if found:
                    caught = ast.unparse(handler.type) if handler.type is not None else "alles"
                    sites.entries.append({
                        "file": rel, "line": handler.lineno, "kind": "except",
                        "lines": [f"### {rel}:{handler.lineno} except {caught}",
                                  *(x for part in found for x in part)]})
        if not isinstance(node, ast.Call) or not _touches(changed, node.lineno, node.end_lineno):
            continue
        name = _callee_name(node)
        if not name:
            continue
        defs, ambiguous = index.resolve_call(node, rel)
        if ambiguous:
            unresolved.add((rel, node.lineno, node.col_offset))
        if not defs:
            continue
        changed_kw = [kw for kw in node.keywords if kw.arg and _touches(
            changed, kw.lineno, kw.value.end_lineno)]
        body, throws = [], False
        for drel, qual, dnode in defs:
            target = _target_def(dnode)
            raises = _raises(index, drel, target)
            throws = throws or bool(raises)
            body += _counterpart_head(drel, qual, dnode, raises)
            if target is None:
                continue
            for kw in changed_kw:
                flow = _param_flow(index, drel, target, kw.arg, FLAG_DEPTH, set(), unresolved)
                if flow:
                    body.append(f"  geändert: {kw.arg}={ast.unparse(kw.value)}; Weg:")
                    body += [f"    {x}" for x in flow[:FLOW_LINES_MAX]]
        if changed_kw or throws:
            sites.add("call", node.lineno, name, index.column(rel, node), _call_head(name), body)
    return sites.done()


def collect_python(repo, rng, files, per_file=None):
    """Gegenstellen der geänderten Python-Zeilen (Spec 26, Ablauf Schritt 3).

    `rng` wie bei `numstat` (`BASIS..ZIEL`, eine Revision, ein Paket-Bereich `von..bis`);
    `files` die Dateien, deren Stellen gesammelt werden — gezählt nur `.py` außerhalb von
    `.skills/`. Geänderte Zeilen aus `git diff -U0` über den Bereich, beschränkt auf `files`;
    der Code — die geänderten Dateien wie der Index aller Definitionen — kommt per `ast` aus
    dem Baum des ZIELS in Git, nie aus dem Arbeitsbaum, und wird nie importiert. Je Aufruf
    auf einer geänderten Zeile die erreichte Definition (aufgelöst über die Importe der Datei
    und voll qualifizierte Modulpfade, auch in vendortem Code), Signatur, erste
    Docstring-Zeile und raise-Stellen transitiv im selben Modul (`RAISE_DEPTH`); je
    geänderter `except`-Klausel die Ausnahmen der Aufrufe im try-Block; je geändertem
    Schlüsselwort-Argument sein Weg bis zu den Bedingungen (`FLAG_DEPTH`). Eine Stelle steht
    im Ergebnis, wenn eine ihrer Definitionen etwas wirft oder sie ein geändertes
    Schlüsselwort-Argument hat. Rückgabe: `Collected(entries, unresolved, unparsed)`;
    `per_file` (ein Dict) bekommt dazu je eigener Datei ihren Anteil (`_collect`)."""
    return _collect(repo, rng, files, _is_python, _python_index,
                    lambda index, rel: index.trees.get(rel), _python_sites, per_file=per_file)


def _entry_order(entry) -> tuple:
    """Reihenfolge der Einträge eines Sammlers: Datei, Zeile, Art."""
    return entry["file"], entry["line"], entry["kind"]


def _collect(repo, rng, files, accepts, build_index, parsed, sites, partial=None,
             per_file=None) -> Collected:
    """Gerüst beider Sammler: die Dateien aus `files`, die `accepts` annimmt (außerhalb von
    `.skills/`), der Index am ZIEL (`build_index(repo, ziel)`, mit `unreadable`), je Datei
    ihr gelesener Stand (`parsed(index, pfad)`, None ohne — für jede eigene Datei, auch ohne
    geänderte Zeilen, damit `unreadable` nicht von früheren Aufrufen abhängt), je Datei mit
    geänderten Zeilen ihre Stellen (`sites(index, pfad, stand, zeilen, unresolved)`) und,
    mit `partial(stand, zeilen)`, ein Grund für geänderte Zeilen, die der Sammler nicht
    gelesen hat (None ohne). Eigene Dateien ohne lesbaren Stand stehen in `unparsed` mit dem
    Grund aus `unreadable`, sonst `NOT_IN_TARGET`; teilweise gelesene mit dem Grund von
    `partial`.

    `per_file` (ein Dict oder None) bekommt je eigener Datei `{"entries": ihre Einträge
    (sortiert), "unresolved": die nicht aufgelösten Stellen, die beim Sammeln dieser Datei
    gezählt wurden, als sortierte Liste `[datei, zeile, spalte]`, "unparsed": Grund oder
    None}` — `store_collected` legt das ab. Die Stellen jeder Datei hängen nicht von den
    anderen ab; die Vereinigung der `unresolved` der Paketdateien zählt also, was ein Sammeln
    nur über die Paketdateien zählte."""
    repo = _toplevel(repo)
    wanted = sorted({str(f) for f in files if accepts(str(f)) and not _under_skills(str(f))})
    if not wanted:
        return Collected([], 0, [])
    span = split_range(repo, rng)
    index = build_index(repo, span.target)
    unresolved: set = set()
    entries = []
    mine: dict[str, tuple] = {}
    items = {rel: parsed(index, rel) for rel in wanted if rel not in index.unreadable}
    unparsed = {rel: index.unreadable[rel] for rel in wanted if rel in index.unreadable}
    for rel, lines in sorted(_changed_lines(repo, span, wanted).items()):
        if rel in unparsed:
            continue
        item = items.get(rel)
        if item is not None:
            counted: set = set()
            found = sites(index, rel, item, lines, counted)
            entries += found
            unresolved |= counted
            mine[rel] = (found, counted)
            reason = partial(item, lines) if partial is not None else None
            if reason:
                unparsed[rel] = reason
        else:
            excluded = getattr(index, "excluded", None)   # nur _JsIndex (node_modules)
            unparsed[rel] = (excluded and excluded(rel)) or index.unreadable.get(
                rel, NOT_IN_TARGET)
    entries.sort(key=_entry_order)
    if per_file is not None:
        for rel in wanted:
            found, counted = mine.get(rel, ([], set()))
            per_file[rel] = {"entries": sorted(found, key=_entry_order),
                             "unresolved": [list(item) for item in sorted(counted)],
                             "unparsed": unparsed.get(rel)}
    return Collected(entries, len(unresolved), sorted(unparsed.items()))


# --- Gegenstellen für Delphi (Text-Scanner) -------------------------------------------------
#
# Kein Parser: `_pas_scan` blendet Strings, Kommentare und bedingten Code nach dem ersten
# Zweig aus (Zeilen und Spalten bleiben; geänderte Zeilen im weggefallenen Zweig werden
# gezählt und genannt), danach zählt ein Token-Scanner Blöcke (`begin`/`case`/`try`/`asm`/
# `record` und Klassenrümpfe gegen `end`) bis zum Schluss-`end.`; geht die Zählung nicht
# auf, gilt die Unit als nicht lesbar. Bezeichner ohne Rücksicht auf Groß/Klein. Gesucht wird
# in der eigenen Unit und, erst bei Bedarf gescannt, in den Units ihrer `uses`-Listen; wie in
# Delphi verdeckt die zuletzt genannte Unit die früheren und eine Variable einen
# gleichnamigen Unit-Namen. Was der Scanner nicht sicher zuordnen kann, steht nicht im Block —
# lieber keine Gegenstelle und gezählt als eine falsche.

# Aufrufe, die besessene Objekte freigeben oder abgeben: Extract, ExtractPair und ExtractItem
# geben ab; Remove, Delete, Clear, Dequeue und Pop geben bei OwnsObjects frei (OWNERSHIP_RTL).
DELPHI_RELEASES = frozenset({"extract", "extractpair", "extractitem", "remove", "delete",
                             "clear", "dequeue", "pop", "free", "freeandnil",
                             "setcontentstream"})
CLASS_CHAIN_MAX = 4        # Klassen je Empfängertyp im Block (die Klasse und ihre Basisklassen)
INHERITED_LINES_MAX = 4    # inherited-Zeilen je Klasse
OWNERSHIP_RTL = {          # Besitz-Default der RTL je Basisklasse: (Name klein ohne <…>, generisch)
    ("tobjectlist", True): "TObjectList<…>: OwnsObjects standardmäßig wahr (Create(AOwnsObjects: "
                           "Boolean = True)) — Remove, Delete und Clear geben Elemente frei, "
                           "Extract nicht",
    ("tobjectdictionary", True): "TObjectDictionary<…>: Besitz nur nach Ownerships im "
                                 "Konstruktor (doOwnsKeys, doOwnsValues; das geerbte Create ohne "
                                 "sie besitzt nichts) — Remove und Clear geben Besitztes frei, "
                                 "ExtractPair nicht",
    ("tobjectqueue", True): "TObjectQueue<…>: OwnsObjects standardmäßig wahr (Create(AOwnsObjects: "
                            "Boolean = True)) — Dequeue und Clear geben Elemente frei, Extract "
                            "nicht",
    ("tobjectstack", True): "TObjectStack<…>: OwnsObjects standardmäßig wahr (Create(AOwnsObjects: "
                            "Boolean = True)) — Pop und Clear geben Elemente frei, Extract nicht",
    ("tobjectlist", False): "TObjectList (Contnrs, nicht generisch): OwnsObjects standardmäßig "
                            "wahr (Create; Create(AOwnsObjects: Boolean)) — Remove, Delete und "
                            "Clear geben Elemente frei, Extract nicht",
}
_PAS_SPECIAL = re.compile(r"[{('/]")
_PAS_EOL = re.compile(r"[\r\n]")
_PAS_NOT_BLANK = re.compile(r"[^\r\n]")
_PAS_MULTILINE_END = re.compile(r"\n[ \t]*'''")
_PAS_TOKEN = re.compile(r"&?[^\W\d]\w*|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\$[0-9A-Fa-f]+|:=|\.\.|<>"
                        r"|<=|>=|\S")
_PAS_IDENT = re.compile(r"&?[^\W\d]\w*")
_PAS_SPACE = re.compile(r"\s+")
_PAS_WORD_RUN = re.compile(r"\S+")
_PAS_TYPE_HEAD = re.compile(r"\s*&?([^\W\d][\w.]*)")
_PAS_QUOTED = re.compile(r"'([^']*)'")
_PAS_DIRECTIVE = re.compile(r"\$([A-Za-z]+)")
_PAS_IF_OPEN = frozenset({"if", "ifdef", "ifndef", "ifopt"})
_PAS_IF_ELSE = frozenset({"else", "elseif"})
_PAS_IF_CLOSE = frozenset({"endif", "ifend"})
_PAS_ROUTINES = frozenset({"procedure", "function", "constructor", "destructor", "operator"})
_PAS_STRUCTS = frozenset({"class", "record", "object", "interface", "dispinterface"})
# Vor einem Routinen-Wort steht bei einem Prozedurtyp oder einer anonymen Methode eines davon.
_PAS_TYPE_PREV = frozenset({"=", "to", ":", "of", "(", ",", ":="})
_PAS_PARAM_MODS = frozenset({"const", "var", "out", "constref"})
_PAS_DIRECTIVES = frozenset({
    "overload", "inline", "stdcall", "cdecl", "register", "pascal", "safecall", "winapi",
    "static", "virtual", "override", "reintroduce", "dynamic", "abstract", "final",
    "assembler", "platform", "deprecated", "experimental", "library", "varargs", "local",
    "message", "dispid", "export", "far", "near", "unsafe", "forward", "external", "noreturn"})
_PAS_KEYWORDS = frozenset({
    "and", "array", "as", "asm", "at", "begin", "case", "class", "const", "constructor",
    "destructor", "dispinterface", "div", "do", "downto", "else", "end", "except", "exports",
    "file", "finalization", "finally", "for", "function", "goto", "if", "implementation", "in",
    "inherited", "initialization", "inline", "interface", "is", "label", "library", "mod",
    "nil", "not", "object", "of", "on", "operator", "or", "packed", "procedure", "program",
    "property", "raise", "record", "repeat", "resourcestring", "set", "shl", "shr", "string",
    "then", "threadvar", "to", "try", "type", "unit", "until", "uses", "var", "while", "with",
    "xor"})
_PAS_NOT_TYPES = frozenset({"array", "set", "file", "packed", "procedure", "function",
                            "reference", "record", "class", "string"})
# Schlüsselwörter, die in Typargumenten `Name<…>(` stehen können (`TFunc<string>`).
_PAS_TYPE_ARG_WORDS = frozenset({"string", "array", "of", "set", "file", "packed"})
# Erste Teile der Unit-Namen der RTL und VCL/FMX (`System.SysUtils`, `Vcl.Forms`, …): ein
# Empfänger `System.X.Name(` ist ein Unit-Name, auch ohne Eintrag in den uses-Listen.
_PAS_UNIT_SCOPES = frozenset({
    "system", "vcl", "fmx", "data", "winapi", "posix", "macapi", "iosapi", "androidapi", "xml",
    "soap", "web", "rest", "datasnap", "firedac", "ibx", "bde", "vcltee", "fmxtee"})
# Nach einem Bezeichner ohne Klammer: hier endet eine Anweisung oder ein Teilausdruck — ein
# Aufruf `Validate;`, `if Ready then`, `X := Count + 1` ist möglich.
_PAS_PARENLESS_NEXT = frozenset({
    ";", "end", "else", "until", "except", "finally", "then", "do", "of", ")", ",", "]",
    "and", "or", "xor", "=", "<>", "<=", ">=", "+", "-", "*", "/", "div", "mod", "to",
    "downto", "in", "is", "as"})
# Vor und nach einer Anweisung, die nur aus einem Bezeichner-Pfad besteht (`Obj.Run;`).
_PAS_STMT_BEFORE = frozenset({";", "begin", "then", "else", "do", "try", "finally", "except",
                              "repeat"})
_PAS_STMT_AFTER = frozenset({";", "end", "else", "until", "except", "finally"})
# In einem const-Eintrag nie: hier beginnt oder endet ein Block oder ein Abschnitt.
_PAS_BLOCK_WORDS = frozenset({"begin", "end", "try", "case", "asm", "type", "var", "const",
                              "implementation", "initialization", "finalization", "procedure",
                              "function", "constructor", "destructor"})
_PAS_PROPERTY_STOP =frozenset({"read", "write", "default", "nodefault", "stored", "index",
                                "implements", "readonly", "writeonly", "dispid", ";"})


def _pas_eol(text: str, pos: int) -> int:
    match = _PAS_EOL.search(text, pos)
    return match.start() if match else len(text)


def _pas_string_end(text: str, pos: int) -> int:
    """Ende des String-Literals ab dem `'` bei `pos`: `''` ist ein Anführungszeichen im
    String, ein String endet spätestens am Zeilenende; `'''` allein am Zeilenende öffnet einen
    mehrzeiligen String (Delphi 12), der an einer Zeile endet, die mit `'''` beginnt."""
    eol = _pas_eol(text, pos)
    if text.startswith("'''", pos) and not text[pos + 3:eol].strip():
        match = _PAS_MULTILINE_END.search(text, eol)
        return match.end() if match else len(text)
    j = pos + 1
    while True:
        k = text.find("'", j, eol)
        if k < 0:
            return eol
        if k + 1 < eol and text[k + 1] == "'":
            j = k + 2
            continue
        return k + 1


def _pas_scan(text: str, branches: bool) -> tuple[str, str, list]:
    """In einem Durchgang: (Text ohne Kommentare, Text ohne Kommentare und String-Literale,
    Bereiche (von, bis) des weggefallenen bedingten Codes) — Kommentare (`{ }`, `(* *)`,
    `//`) und Strings werden Leerzeichen, Zeilenumbrüche bleiben, also auch Zeilen und
    Spalten. Mit `branches` fällt bedingter Code nach dem ersten Zweig weg: von `{$IFDEF}`,
    `{$IFNDEF}`, `{$IF}`, `{$IFOPT}` (geschachtelt) bleibt der Zweig bis zum ersten
    `{$ELSE}`/`{$ELSEIF}`, der Rest bis `{$ENDIF}`/`{$IFEND}` wird Leerraum — sonst zählte
    der Scanner `begin` und Köpfe beider Zweige; Code und Strings darin stehen in den
    Bereichen (nur solche mit mehr als Leerraum)."""
    clean, masked, skipped = [], [], []
    stack, active = [], True   # je offenes {$IF…}: ob der umschließende Code gelesen wird
    at = 0                     # Anfang des nächsten Stücks im Text

    def put(piece: str, kind: str) -> None:
        nonlocal at
        start, at = at, at + len(piece)
        if kind == "code" and active:
            clean.append(piece)
            masked.append(piece)
            return
        if not active and kind != "comment" and not piece.isspace() and piece:
            skipped.append((start, at))
        blank = _PAS_NOT_BLANK.sub(" ", piece)
        clean.append(piece if kind == "string" and active else blank)
        masked.append(blank)

    pos, i, n = 0, 0, len(text)
    while True:
        match = _PAS_SPECIAL.search(text, i)
        if match is None:
            break
        i = match.start()
        char, name_at = text[i], None
        if char == "{":
            j = text.find("}", i + 1)
            j = n if j < 0 else j + 1
            name_at = i + 1
        elif char == "(" or char == "/":
            if not text.startswith("(*" if char == "(" else "//", i):
                i += 1
                continue
            if char == "/":
                j = _pas_eol(text, i)
            else:
                j = text.find("*)", i + 2)
                j = n if j < 0 else j + 2
                name_at = i + 2
        else:
            j = _pas_string_end(text, i)
            put(text[pos:i], "code")
            put(text[i:j], "string")
            pos = i = j
            continue
        put(text[pos:i], "code")
        put(text[i:j], "comment")
        pos = i = j
        directive = _PAS_DIRECTIVE.match(text, name_at) if branches and name_at else None
        if directive:
            word = directive.group(1).lower()
            if word in _PAS_IF_OPEN:
                stack.append(active)
            elif word in _PAS_IF_ELSE and stack:
                active = False
            elif word in _PAS_IF_CLOSE and stack:
                active = stack.pop()
    put(text[pos:], "code")
    return "".join(clean), "".join(masked), skipped


def mask_pascal(text):
    """Object-Pascal-Quelltext mit ausgeblendeten `'…'`-Strings (auch `''` darin und
    mehrzeilige `'''`-Strings), `{ }`-, `(* *)`- und `//`-Kommentaren: jedes Zeichen darin
    wird ein Leerzeichen, Zeilenumbrüche bleiben — gleiche Länge, gleiche Zeilen und Spalten.
    Ein `end` in einem String oder Kommentar verschiebt so keinen Block. Compiler-Direktiven
    `{$…}` sind Kommentare und verschwinden mit; die Zweige bedingten Codes bleiben hier alle
    stehen (der Scanner selbst liest nur den ersten, `_pas_scan`)."""
    return _pas_scan(str(text), branches=False)[1]


def _pas_text(raw: bytes) -> str:
    """Quelltext einer Delphi-Datei: UTF-8 mit BOM, UTF-16 mit BOM, UTF-8, sonst Windows-1252
    (der Standard älterer Delphi-Projekte)."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _is_delphi(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in DELPHI_SUFFIXES


def _type_key(type_text):
    """Klassenname eines Typs, klein, ohne Unit-Präfix und ohne `<…>` — None ohne Namen."""
    match = _PAS_TYPE_HEAD.match(type_text or "")
    if not match:
        return None
    key = match.group(1).split(".")[-1].lower()
    return None if key in _PAS_NOT_TYPES else key


class _Tok(NamedTuple):
    low: str      # Bezeichner klein (ohne `&`, außer vor einem Schlüsselwort), sonst das Zeichen
    start: int
    end: int
    line: int
    ident: bool


class _PasHead:
    """Routinenkopf: Art, Name (Teile wie geschrieben), Parameter (klein → Typtext oder None),
    ob ein Parameter einen Default hat, Rückgabetyp, Signatur ohne `;`, Index des `;`."""
    __slots__ = ("kind", "parts", "low", "cls", "qual", "line", "params", "defaults", "ret",
                 "sig", "end")


class _PasClass:
    """Klassen-, Objekt- oder Record-Deklaration: Felder und Properties (klein → Typtext),
    Konstanten (Namen klein), Methodenköpfe (klein → [_PasHead]), Basisklasse als Text
    (`base`, None ohne) und als Schlüssel (`parent`, `_type_key`)."""
    __slots__ = ("name", "low", "line", "sig", "base", "parent", "fields", "consts", "methods")

    def __init__(self, name: str, line: int, sig: str, base) -> None:
        self.name, self.low, self.line, self.sig = name, name.lower(), line, sig
        self.base, self.parent = base, _type_key(base) if base else None
        self.fields: dict[str, str] = {}
        self.consts: set[str] = set()
        self.methods: dict[str, list] = {}


class _PasImpl:
    """Implementierung einer Routine: Kopf, Rumpf `begin`…`end` als Token-Indizes, Variablen
    aus `var`-Abschnitten (`vars`, im ganzen Rumpf sichtbar), Namen aus `const`-Abschnitten
    (`consts`), Inline-`var`/`const` und Parameter und `var` anonymer Methoden (`inline`: je
    (von, bis, Name, Typtext oder None ohne Typ wie `var L := …`), sichtbar zwischen den
    Token-Indizes), umschließende Routine bei geschachtelten."""
    __slots__ = ("head", "outer", "begin", "stop", "end_line", "vars", "consts", "inline")

    def __init__(self, head: _PasHead, outer) -> None:
        self.head, self.outer = head, outer
        self.begin = self.stop = self.end_line = None
        self.vars: dict[str, str] = {}
        self.consts: set[str] = set()
        self.inline: list[tuple] = []

    def top(self):
        impl = self
        while impl.outer is not None:
            impl = impl.outer
        return impl


class _PasUnit:
    """Eine Delphi-Datei, gescannt: `uses`-Listen (interface und implementation, auch
    `in '…'`), Klassen, Köpfe im interface-Teil, Implementierungen."""

    def __init__(self, rel: str, text: str) -> None:
        self.rel, self.text = rel, text
        self.clean, masked, skipped = _pas_scan(text, branches=True)
        self.newlines = [m.start() for m in re.finditer("\n", text)]
        # Zeilen mit Code aus nicht gelesenen bedingten Zweigen (`{$ELSE}` …)
        self.skipped_lines = {bisect.bisect_right(self.newlines, m.start()) + 1
                              for a, b in skipped for m in _PAS_WORD_RUN.finditer(text, a, b)}
        toks = []
        for match in _PAS_TOKEN.finditer(masked):
            word = match.group()
            ident = bool(_PAS_IDENT.fullmatch(word))
            low = word.lower() if ident else word
            if low.startswith("&") and low[1:] not in _PAS_KEYWORDS:
                low = low[1:]   # `&Name` ist `Name`; `&End` bleibt Bezeichner, kein Schlüsselwort
            toks.append(_Tok(low, match.start(), match.end(),
                             bisect.bisect_right(self.newlines, match.start()) + 1, ident))
        self.toks = toks
        self.tok_lines = [t.line for t in toks]
        self.uses: list[tuple] = []
        self.classes: dict[str, _PasClass] = {}
        self.decls: dict[str, list] = {}
        self.impls: list[_PasImpl] = []
        self.by_name: dict[str, list] = {}
        self.globals: dict[str, str] = {}        # var-Abschnitte im interface-Teil
        self.impl_globals: dict[str, str] = {}   # var-Abschnitte im implementation-Teil
        self.consts: set[str] = set()            # const-Abschnitte im interface-Teil
        self.impl_consts: set[str] = set()       # const-Abschnitte im implementation-Teil
        self.broken = False   # Blöcke gehen nicht auf: die Unit gilt als nicht lesbar
        self.code_toks = len(toks)   # Tokens bis zum Schluss-`end.`; danach liest Delphi nichts
        self._parse()

    # -- Hilfen über die Tokens
    def _t(self, j: int) -> str:
        return self.toks[j].low if 0 <= j < len(self.toks) else ""

    def _ident(self, j: int) -> bool:
        return 0 <= j < len(self.toks) and self.toks[j].ident

    def _word(self, j: int) -> str:
        """Bezeichner wie geschrieben; `&` nur bei einem Schlüsselwort als Bezeichner (`&End`)."""
        tok = self.toks[j]
        word = self.text[tok.start:tok.end]
        return word if tok.low.startswith("&") else word.lstrip("&")

    def _text(self, start: int, end: int) -> str:
        """Quelltext ohne Kommentare, Leerraum zu einem Leerzeichen."""
        return _PAS_SPACE.sub(" ", self.clean[start:end]).strip()

    def _close(self, j: int) -> int:
        """Index der Klammer, die `(` oder `[` bei `j` schließt."""
        depth = 0
        for k in range(j, len(self.toks)):
            low = self.toks[k].low
            if low in ("(", "["):
                depth += 1
            elif low in (")", "]"):
                depth -= 1
                if depth == 0:
                    return k
        return len(self.toks) - 1

    def _close_angle(self, j: int) -> int:
        depth = 0
        for k in range(j, len(self.toks)):
            low = self.toks[k].low
            if low == "<":
                depth += 1
            elif low == ">":
                depth -= 1
                if depth == 0:
                    return k
            elif low in (";", "(", ")", ":=", "begin"):
                return k - 1
        return len(self.toks) - 1

    def _stmt_end(self, j: int) -> int:
        """Index des nächsten `;` außerhalb von Klammern."""
        depth = 0
        for k in range(j, len(self.toks)):
            low = self.toks[k].low
            if low in ("(", "["):
                depth += 1
            elif low in (")", "]"):
                depth -= 1
            elif low == ";" and depth <= 0:
                return k
        return len(self.toks) - 1

    def column(self, tok: _Tok) -> int:
        line_start = self.newlines[tok.line - 2] + 1 if tok.line > 1 else 0
        return tok.start - line_start + 1

    # -- Struktur
    def _structural(self, j: int) -> bool:
        """Steht `class`/`record`/… bei `j` für einen Typ (nach `=`, `packed`, bei `record`
        auch nach `:` und `of`) — nicht `class function`, `of object`, Unit-`interface`, keine
        Einschränkung eines generischen Parameters (`<T: record>`, `<T: class, constructor>`)?"""
        low, prev = self._t(j), self._t(j - 1)
        if low == "record":
            return prev in ("=", ":", "of", "packed") and self._t(j + 1) not in (">", ",", ";")
        return low in _PAS_STRUCTS and prev in ("=", "packed")

    def _struct_head(self, j: int):
        """(Index des Rumpfs oder None ohne Rumpf, Index danach, Basisliste (von, bis) oder
        None) für den Typ bei `j`."""
        low, k = self._t(j), j + 1
        if low == "class" and self._t(k) == "of":
            return None, k + 1, None
        while self._t(k) in ("sealed", "abstract"):
            k += 1
        if self._t(k) == "helper":
            k += 1
            if self._t(k) == "(":
                k = self._close(k) + 1
            if self._t(k) == "for":
                # Der erweiterte Typ; ein Schlüsselwort (`end`) gehört schon zum Rumpf, außer
                # `string` (`record helper for string`).
                k += 1 + (self._t(k + 1) == "string")
                while (self._ident(k) and self._t(k) not in _PAS_KEYWORDS) or self._t(k) == ".":
                    k += 1
            return k, k, None
        base = None
        if low != "record" and self._t(k) == "(":
            close = self._close(k)
            base, k = (k, close), close + 1
        if low != "record" and self._t(k) == ";":
            return None, k, base
        return k, k, base

    def _block_end(self, j: int) -> int:
        """Index des `end`, das den Block ab `j` schließt: `begin`, `try`, `case` (nicht im
        varianten Teil eines Records), `asm` (bis zum nächsten `end`), Typrümpfe."""
        toks, n, stack, k = self.toks, len(self.toks), [], j
        while k < n:
            low = toks[k].low
            if low == "asm":
                e = k + 1
                while e < n and toks[e].low != "end":
                    e += 1
                if e >= n:
                    break
                if not stack:
                    return e
                k = e + 1
                continue
            if low in ("begin", "try") or (low == "case" and (not stack or stack[-1] != "record")):
                stack.append(low)
            elif low in _PAS_STRUCTS and self._structural(k):
                body, after, _base = self._struct_head(k)
                if body is None:
                    k = after
                    continue
                stack.append("record" if low == "record" else "class")
                k = body
                continue
            elif low == "end":
                if stack:
                    stack.pop()
                if not stack:
                    return k
            k += 1
        self.broken = True   # kein schließendes `end` bis zum Ende der Datei
        return n - 1

    def _parse(self) -> None:
        toks, n = self.toks, len(self.toks)
        section, i, closed = "implementation", 0, True
        if n and toks[0].low in ("unit", "program", "library", "package"):
            section = "head" if toks[0].low == "unit" else "implementation"
            i, closed = self._stmt_end(0) + 1, False
        while i < n:
            low = toks[i].low
            if low in ("begin", "try", "case", "asm") and section == "implementation":
                end = self._block_end(i)   # Hauptprogramm, Anweisungen in initialization
                if self._t(end + 1) == ".":
                    closed, self.code_toks = True, end + 2
                    break   # das Schluss-`end.`: was danach steht, liest Delphi nicht
                i = end + 1
                continue
            if low == "end":
                closed = True
                if self._t(i + 1) == ".":
                    self.code_toks = i + 2
                    break
                self.broken = True   # ein `end` zu viel: ein Block schloss zu früh
                i += 1
                continue
            if low == "interface" and section == "head":
                section = "interface"
            elif low == "implementation":
                section = "implementation"
            elif low == "uses":
                i = self._uses(i + 1)
                continue
            elif low in ("var", "threadvar"):
                into = self.globals if section == "interface" else self.impl_globals
                i = self._var_section(i + 1, into)
                continue
            elif low in ("const", "resourcestring"):
                i = self._const_section(i + 1, self.consts if section == "interface"
                                        else self.impl_consts)
                continue
            elif low == "(" and self._t(i - 1) in _PAS_ROUTINES:
                i = self._close(i) + 1   # Parameter eines Prozedurtyps (`const` darin ist kein
                continue                 # Abschnitt)
            elif low in _PAS_STRUCTS and self._structural(i):
                i = self._struct(i)
                continue
            elif low in _PAS_ROUTINES and self._t(i - 1) not in _PAS_TYPE_PREV:
                head = self._head(i)
                if head is not None:
                    if section == "implementation":
                        i = self._impl(head, None)
                    else:
                        if head.cls is None:
                            self.decls.setdefault(head.low, []).append(head)
                        i = head.end + 1
                    continue
            i += 1
        if not closed:
            self.broken = True   # das Schluss-`end.` fehlt oder steckt in einem Block

    def _uses(self, k: int) -> int:
        toks, n = self.toks, len(self.toks)
        while k < n and toks[k].low != ";":
            if not toks[k].ident:
                k += 1
                continue
            parts = [toks[k].low]
            k += 1
            while self._t(k) == "." and self._ident(k + 1):
                parts.append(toks[k + 1].low)
                k += 2
            path = None
            if self._t(k) == "in":
                stop = toks[k + 1].start if k + 1 < n else len(self.clean)
                quoted = _PAS_QUOTED.search(self.clean, toks[k].end, stop)
                path = quoted.group(1) if quoted else None
                k += 1
            self.uses.append((".".join(parts), path))
        return k + 1

    def _struct(self, i: int) -> int:
        """Typ bei `i` (nach `Name =`): als Klasse ablegen (class, object, record mit Namen);
        Index nach dem Typ."""
        body, after, base = self._struct_head(i)
        eq_i = i - 2 if self._t(i - 1) == "packed" else i - 1
        name_i = eq_i - 1
        if self._t(name_i) == ">":
            depth = 0
            while name_i >= 0:
                low = self._t(name_i)
                depth += low == ">"
                depth -= low == "<"
                name_i -= 1
                if depth == 0:
                    break
        kind = self._t(i)
        named = (self._ident(name_i) and self._t(eq_i) == "="
                 and kind in ("class", "object", "record"))
        cls = None
        if named and (body is not None or base is not None):
            sig_end = self.toks[base[1]].end if base else self.toks[i].end
            parent = None
            if base:
                depth, k, start = 0, base[0] + 1, base[0] + 1
                while k < base[1] and not (self._t(k) == "," and depth == 0):
                    depth += (self._t(k) in ("<", "(")) - (self._t(k) in (">", ")"))
                    k += 1
                if k > start:
                    parent = self._text(self.toks[start].start, self.toks[k - 1].end)
            cls = _PasClass(self._word(name_i), self.toks[name_i].line,
                            self._text(self.toks[name_i].start, sig_end), parent)
            self.classes.setdefault(cls.low, cls)
        if body is None:
            return after
        end = self._block_end(i)
        if cls is not None and self.classes.get(cls.low) is cls:
            self._members(cls, body, end)
        return end + 1

    def _members(self, cls: _PasClass, start: int, end: int) -> None:
        toks, k = self.toks, start
        while k < end:
            low = toks[k].low
            if low in _PAS_STRUCTS and self._structural(k):
                k = self._struct(k)
                continue
            if low in _PAS_ROUTINES and self._t(k - 1) not in _PAS_TYPE_PREV:
                head = self._head(k)
                if head is not None:
                    cls.methods.setdefault(head.low, []).append(head)
                    k = head.end + 1
                    continue
            if low == "case":  # varianter Teil eines Records: `case [Name:] Typ of`
                while k < end and self._t(k) != "of":
                    if (self._ident(k + 1) and self._t(k + 2) == ":" and self._t(k) == "case"
                            and k + 3 < end):
                        cls.fields[toks[k + 1].low] = self._text(toks[k + 3].start,
                                                                 toks[k + 3].end)
                    k += 1
                k += 1
                continue
            if self._t(k + 1) == ":" and self._t(k + 2) == "(":
                k += 3  # Marke eines varianten Teils `kA: (`; die Felder stehen in der Klammer
                continue
            if low == "const":
                k = max(self._const_section(k + 1, cls.consts), k + 1)
                continue
            if low == "property" and self._ident(k + 1):
                stop = min(self._stmt_end(k), end)
                j, depth = k + 2, 0
                while j < stop and not (self._t(j) == ":" and depth == 0):
                    depth += (self._t(j) == "[") - (self._t(j) == "]")
                    j += 1
                if j < stop:
                    e = j + 1
                    while e < stop and self._t(e) not in _PAS_PROPERTY_STOP:
                        e += 1
                    if e > j + 1:
                        cls.fields[toks[k + 1].low] = self._text(toks[j + 1].start,
                                                                 toks[e - 1].end)
                k = stop + 1
                continue
            if toks[k].ident and low not in _PAS_KEYWORDS and self._t(k + 1) in (",", ":"):
                decls, k = self._decls(k)
                cls.fields.update(decls)
                continue
            k += 1

    def _var_section(self, k: int, into: dict) -> int:
        """`var`-Abschnitt ab `k` (nach dem Schlüsselwort) nach `into`; Index danach."""
        while self._ident(k) and self._t(k) not in _PAS_KEYWORDS and self._t(k + 1) in (",", ":"):
            decls, k = self._decls(k)
            into.update(decls)
        return k

    def _const_section(self, k: int, into: set) -> int:
        """`const`-Abschnitt ab `k` (`Name = Wert;`, `Name: Typ = Wert;`): Namen nach `into`;
        Index danach. Ein Eintrag, der einen Typrumpf oder ein Blockwort enthielte, ist keiner
        (dort endete der Abschnitt schon) — so schluckt er nie Blöcke."""
        while self._ident(k) and self._t(k) not in _PAS_KEYWORDS and self._t(k + 1) in ("=", ":"):
            end = self._stmt_end(k)
            if any(self._t(j) in _PAS_BLOCK_WORDS or (self._t(j) in _PAS_STRUCTS
                                                      and self._structural(j))
                   for j in range(k, end)):
                break
            into.add(self._t(k))
            k = end + 1
        return k

    def _decls(self, k: int) -> tuple[dict, int]:
        """`A, B: Typ [= Wert];` ab `k`: (Name klein → Typtext, Index danach)."""
        toks, n = self.toks, len(self.toks)
        names = []
        while k < n and toks[k].ident and toks[k].low not in _PAS_KEYWORDS:
            names.append(toks[k].low)
            k += 1
            if self._t(k) != ",":
                break
            k += 1
        if not names or self._t(k) != ":":
            return {}, k + 1
        k += 1
        start, depth = k, 0
        while k < n:
            low = toks[k].low
            if low in ("(", "[", "<"):
                depth += 1
            elif low in (")", "]", ">"):
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and low in (";", "=", ":=", "in", "do"):
                break
            elif low in _PAS_STRUCTS and self._structural(k):
                k = self._block_end(k) + 1
                continue
            k += 1
        typ = self._text(toks[start].start, toks[k - 1].end) if k > start else ""
        depth = 0
        while k < n:
            low = toks[k].low
            if low in ("(", "["):
                depth += 1
            elif low in (")", "]"):
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and low == ";":
                k += 1
                break
            elif depth == 0 and low in ("begin", "end", "var", "const", "type", "in", "do"):
                break
            k += 1
        return ({name: typ for name in names} if typ else {}), k

    def _head(self, i: int):
        """Kopf ab dem Routinen-Wort bei `i` bis zum `;` (Direktiven danach gehören nicht
        dazu), mit `class` davor nur bei einer Klassenmethode (nicht das `class` von
        `TFoo = class`); None ohne Namen."""
        toks, n = self.toks, len(self.toks)
        member_class = self._t(i - 1) == "class" and not self._structural(i - 1)
        start = toks[i - 1].start if member_class else toks[i].start
        k, parts = i + 1, []
        while self._ident(k):
            parts.append(self._word(k))
            k += 1
            if self._t(k) == "<":
                k = self._close_angle(k) + 1
            if self._t(k) == "." and self._ident(k + 1):
                k += 1
                continue
            break
        if not parts:
            return None
        head = _PasHead()
        head.kind, head.parts, head.line = toks[i].low, parts, toks[i].line
        head.low, head.qual = parts[-1].lower(), ".".join(parts)
        head.cls = parts[-2].lower() if len(parts) > 1 else None
        head.params, head.defaults, head.ret = {}, False, None
        if self._t(k) == "(":
            close = self._close(k)
            head.params, head.defaults = self._params(k + 1, close)
            k = close + 1
        if self._t(k) == ":":
            ret_start = k + 1
            while k < n and toks[k].low not in (";", "="):
                k += 1
            if k > ret_start:
                head.ret = self._text(toks[ret_start].start, toks[k - 1].end)
        while k < n and toks[k].low != ";":
            k += 1
        k = min(k, n - 1)
        head.end = k
        head.sig = self._text(start, toks[k].start if toks[k].low == ";" else toks[k].end)
        return head

    def _params(self, a: int, b: int) -> tuple[dict, bool]:
        """Parameterliste zwischen den Klammern: (Name klein → Typtext oder None, Default?)."""
        params, defaults, k = {}, False, a
        while k < b:
            g, depth = k, 0
            while g < b and not (self._t(g) == ";" and depth == 0):
                depth += (self._t(g) in ("(", "[", "<")) - (self._t(g) in (")", "]", ">"))
                g += 1
            j = k
            while j < g and (self._t(j) == "[" or self._t(j) in _PAS_PARAM_MODS):
                j = self._close(j) + 1 if self._t(j) == "[" else j + 1
            names = []
            while j < g and self._ident(j):
                names.append(self._t(j))
                j += 1
                if self._t(j) != ",":
                    break
                j += 1
            typ = None
            if j < g and self._t(j) == ":":
                e, depth = j + 1, 0
                while e < g and not (self._t(e) == "=" and depth == 0):
                    depth += (self._t(e) in ("(", "[", "<")) - (self._t(e) in (")", "]", ">"))
                    e += 1
                if e > j + 1:
                    typ = self._text(self.toks[j + 1].start, self.toks[e - 1].end)
                defaults = defaults or e < g
            for name in names:
                params[name] = typ
            k = g + 1
        return params, defaults

    def _impl(self, head: _PasHead, outer) -> int:
        """Implementierung ab dem Kopf: Direktiven, Deklarationen (mit geschachtelten
        Routinen und `var`-Abschnitten), Rumpf. Index danach."""
        toks, n = self.toks, len(self.toks)
        k = head.end + 1
        while k < n and toks[k].low in _PAS_DIRECTIVES:
            if toks[k].low in ("forward", "external"):
                return self._stmt_end(k) + 1
            k = self._stmt_end(k) + 1
        impl = _PasImpl(head, outer)
        while k < n:
            low = toks[k].low
            if low in ("begin", "asm"):
                stop = self._block_end(k)
                impl.begin, impl.stop, impl.end_line = k, stop, toks[stop].line
                impl.inline = self._body_decls(k, stop)
                self.impls.append(impl)
                self.by_name.setdefault(head.low, []).append(impl)
                return stop + 1
            if low in _PAS_ROUTINES and self._t(k - 1) not in _PAS_TYPE_PREV:
                nested = self._head(k)
                if nested is not None:
                    k = self._impl(nested, impl)
                    continue
            elif low in ("var", "threadvar"):
                k = self._var_section(k + 1, impl.vars)
                continue
            elif low in ("const", "resourcestring"):
                k = self._const_section(k + 1, impl.consts)
                continue
            elif low == "(" and self._t(k - 1) in _PAS_ROUTINES:
                k = self._close(k) + 1   # Parameter eines lokalen Prozedurtyps
                continue
            elif low in _PAS_STRUCTS and self._structural(k):
                k = self._struct(k)
                continue
            elif low in ("implementation", "initialization", "finalization", "end"):
                return k
            k += 1
        return n

    def _body_decls(self, begin: int, stop: int) -> list:
        """Deklarationen im Rumpf `begin`…`stop`: Inline-`var` und -`const` (auch `for var`)
        und Parameter und `var`-Abschnitt anonymer Methoden, je (von, bis, Name, Typtext oder
        None ohne Typ) — sichtbar ab der Deklaration bis zum `end` des Blocks (`begin`, `try`,
        `case`), der sie umschließt."""
        toks, out, frames, pending, k = self.toks, [], [], None, begin
        while k <= stop:
            low = toks[k].low
            if low == "asm":
                while k < stop and toks[k].low != "end":
                    k += 1
            elif low in ("begin", "try", "case"):
                frames.append(pending if low == "begin" and pending is not None else [])
                pending = None if low == "begin" else pending
            elif low == "end" and frames:
                out += [(start, k, name, typ) for start, name, typ in frames.pop()]
            elif low in _PAS_ROUTINES and self._t(k - 1) in _PAS_TYPE_PREV:
                pending = []   # anonyme Methode: ihre Namen gelten ab ihrem `begin`
                if self._t(k + 1) == "(":
                    close = self._close(k + 1)
                    params = self._params(k + 2, close)[0]
                    pending += [(k, name, typ) for name, typ in params.items()]
                    k = close
            elif (low in ("var", "const") and self._ident(k + 1)
                  and self._t(k + 1) not in _PAS_KEYWORDS):
                decls: dict = {}
                end = self._var_section(k + 1, decls)
                if not decls:   # ohne Typ: `var L := …`, `for var N in …`, `const C = …`
                    decls, end = {self._t(k + 1): None}, k + 2
                into = pending if pending is not None else (frames[-1] if frames else [])
                into += [(k, name, typ) for name, typ in decls.items()]
                k = max(end - 1, k)
            k += 1
        for frame in frames:
            out += [(start, stop, name, typ) for start, name, typ in frame]
        return out

    # -- Abfragen
    def decl_of(self, impl: _PasImpl):
        """Kopf der Deklaration zu einer Implementierung (Klassenrumpf oder interface-Teil);
        bei Überladungen der mit denselben Parameternamen und -typen (Typtext ohne Leerraum,
        ohne Rücksicht auf Groß/Klein), sonst der einzige mit denselben Namen, sonst nach
        Reihenfolge."""
        head = impl.head
        if impl.outer is not None:
            return None
        if head.cls:
            cls = self.classes.get(head.cls)
            cands = cls.methods.get(head.low, []) if cls else []
        else:
            cands = self.decls.get(head.low, [])
        if not cands:
            return None
        if head.params:
            def shape(h):
                return [(name, _PAS_SPACE.sub("", typ or "").lower())
                        for name, typ in h.params.items()]
            exact = [d for d in cands if shape(d) == shape(head)]
            if exact:
                return exact[0]
            same = [d for d in cands if list(d.params) == list(head.params)]
            if len(same) == 1:
                return same[0]
        siblings = [x for x in self.by_name.get(head.low, [])
                    if x.head.cls == head.cls and x.outer is None]
        if len(siblings) == len(cands) and impl in siblings:
            return cands[siblings.index(impl)]
        return cands[0]

    def enclosing(self, line: int):
        """Innerste Implementierung, deren Kopf bis `end` die Zeile enthält."""
        best = None
        for impl in self.impls:
            if impl.head.line <= line <= impl.end_line and (
                    best is None or impl.head.line >= best.head.line):
                best = impl
        return best

    def methods(self, cls_low: str, name: str) -> list:
        return [x for x in self.by_name.get(name, []) if x.head.cls == cls_low and x.outer is None]

    def standalone(self, name: str) -> list:
        """Freie Routinen `name` auf Unit-Ebene (nicht geschachtelt)."""
        return [x for x in self.by_name.get(name, []) if x.head.cls is None and x.outer is None]

    def nested(self, impl, name: str) -> list:
        """Geschachtelte Routinen `name`, die in `impl` sichtbar sind: deklariert in `impl` oder
        einer Routine, die `impl` umschließt — die innerste zuerst; sonst keine."""
        while impl is not None:
            found = [x for x in self.by_name.get(name, []) if x.outer is impl]
            if found:
                return found
            impl = impl.outer
        return []

    def local(self, impl: _PasImpl, name: str, at: int | None = None) -> tuple[bool, str | None]:
        """(Ist der Name in einer Routine am Token `at` lokal deklariert, sein Typ oder None):
        die nächste davor stehende Inline-Deklaration, die dort sichtbar ist (auch Parameter
        einer anonymen Methode), dann Parameter (der Implementierung, sonst der Deklaration),
        `var`, `const`, `Result`; dann die umschließenden Routinen. Ein Name ohne Typ (`var L
        := …`, `const P`, eine Konstante) ist bekannt, sein Typ None — er verdeckt Äußeres."""
        while impl is not None:
            if at is not None:
                seen = [(start, typ) for start, end, low, typ in impl.inline
                        if low == name and start < at <= end]
                if seen:
                    return True, max(seen, key=lambda s: s[0])[1]
            decl = self.decl_of(impl)
            params = impl.head.params or (decl.params if decl else {})
            if name in params:
                return True, params[name]
            if name in impl.vars:
                return True, impl.vars[name]
            if name in impl.consts:
                return True, None
            ret = impl.head.ret or (decl.ret if decl else None)
            if name == "result" and ret:
                return True, ret
            impl = impl.outer
        return False, None

    def local_type(self, impl: _PasImpl, name: str, at: int | None = None):
        """Typ eines lokalen Namens am Token `at` (`local`), None ohne."""
        return self.local(impl, name, at)[1]

    def statement(self, k: int) -> bool:
        """Steht der Bezeichner-Pfad, der bei `k` endet (`Obj.A.Run`), allein als Anweisung
        (`…; Obj.A.Run;`, `then Obj.Run else`)?"""
        j = k
        while self._t(j - 1) == "." and self._ident(j - 2):
            j -= 2
        return self._t(j - 1) in _PAS_STMT_BEFORE and self._t(k + 1) in _PAS_STMT_AFTER

    def chain_before(self, dot: int):
        """Empfänger vor dem `.` bei `dot`: (Teile klein, Text) oder None, wenn davor kein
        einfacher Bezeichner-Pfad steht (Aufruf, Index, Typumwandlung)."""
        parts, j = [], dot - 1
        while self._ident(j) and self._t(j) not in _PAS_KEYWORDS:
            parts.insert(0, j)
            if self._t(j - 1) == "." and j - 2 >= 0:
                j -= 2
                continue
            break
        if not parts or self._t(parts[0] - 1) == ".":
            return None
        return [self._t(p) for p in parts], ".".join(self._word(p) for p in parts)

    def chain_after(self, k: int):
        """Bezeichner-Pfad ab `k` bis zur schließenden Klammer (`FreeAndNil(X.Y)`)."""
        parts = []
        while self._ident(k) and self._t(k) not in _PAS_KEYWORDS:
            parts.append(k)
            if self._t(k + 1) == "." and self._ident(k + 2):
                k += 2
                continue
            break
        if not parts or self._t(parts[-1] + 1) != ")":
            return None
        return [self._t(p) for p in parts], ".".join(self._word(p) for p in parts)

    def is_head_name(self, k: int) -> bool:
        """Ist der Bezeichner bei `k` der Name in einem Routinenkopf (`procedure TA.Foo(`, auch
        `procedure TA<T>.Foo(`)?"""
        j = k
        while self._t(j - 1) == ".":
            g = j - 2
            if self._t(g) == ">":   # Typparameter der Klasse rückwärts überspringen
                depth = 0
                while g >= 0:
                    depth += (self._t(g) == ">") - (self._t(g) == "<")
                    g -= 1
                    if depth == 0:
                        break
            if not self._ident(g):
                break
            j = g
        return self._t(j - 1) in _PAS_ROUTINES

    def call_at(self, k: int):
        """Wie steht der Bezeichner bei `k` als Aufruf: `"("` mit Klammer (auch generisch,
        `Name<T>(`), `""` ohne Klammer vor dem Ende einer Anweisung oder eines Teilausdrucks
        (`_PAS_PARENLESS_NEXT`), sonst None — kein Bezeichner, Schlüsselwort, `True`, `False`,
        `Self`, `Result`, nach `inherited` oder `@`, Name in einem Routinenkopf, Typ einer
        Deklaration (`var L: TFoo`)."""
        if (not self._ident(k) or self._t(k) in _PAS_KEYWORDS
                or self._t(k) in ("true", "false", "self", "result")
                or self._t(k - 1) in ("inherited", "@") or self.is_head_name(k)):
            return None
        j = k + 1
        if self._t(j) == "<":
            close = self._generic_end(j)
            if close is None:
                return None   # ein Vergleich `A < B`
            j = close + 1
        if self._t(j) == "(":
            return "("
        if self._t(j) in _PAS_PARENLESS_NEXT and not self._declared_type(k):
            return ""
        return None

    def _generic_end(self, j: int):
        """Index des `>`, das die Typargumente ab `<` bei `j` schließt — nur Bezeichner (von
        den Schlüsselwörtern nur `_PAS_TYPE_ARG_WORDS`, kein `or` eines Vergleichs `A < B or
        C > (D)`), `.`, `,` und geschachtelte `<…>` dazwischen; None sonst."""
        depth = 0
        for g in range(j, len(self.toks)):
            low = self.toks[g].low
            if low == "<":
                depth += 1
            elif low == ">":
                depth -= 1
                if depth == 0:
                    return g
            elif not ((self.toks[g].ident and (low not in _PAS_KEYWORDS
                                               or low in _PAS_TYPE_ARG_WORDS))
                      or low in (".", ",")):
                return None
        return None

    def _declared_type(self, k: int) -> bool:
        """Steht der Bezeichner bei `k` als Typ hinter `Name:` einer Deklaration (`var`, `on`,
        `const`, `out`, `threadvar`)?"""
        if self._t(k - 1) != ":":
            return False
        j = k - 2
        while self._ident(j) and self._t(j - 1) == ",":
            j -= 2
        return self._t(j - 1) in ("var", "on", "const", "out", "threadvar")

    def raise_type(self, k: int):
        """Typ nach `raise` ab `k`: `EFoo.Create(…)` → `EFoo`; None bei `raise;`."""
        parts = []
        while self._ident(k) and self._t(k) not in _PAS_KEYWORDS:
            parts.append(self._word(k))
            if self._t(k + 1) == "." and self._ident(k + 2):
                k += 2
                continue
            break
        while len(parts) > 1 and parts[-1].lower().startswith("create"):
            parts.pop()
        return ".".join(parts) or None

    def inherited_creates(self, cls_low: str) -> list:
        """(Text, Zeile) der `inherited Create(…)` und bloßen `inherited` in den
        Konstruktoren einer Klasse."""
        out = []
        for impl in self.impls:
            if impl.head.cls != cls_low or impl.head.kind != "constructor" or impl.outer:
                continue
            for k in range(impl.begin, impl.stop):
                if self._t(k) != "inherited":
                    continue
                nxt = self._t(k + 1)
                if nxt == "create":
                    end = self._close(k + 2) if self._t(k + 2) == "(" else k + 1
                    out.append((self._text(self.toks[k].start, self.toks[end].end),
                                self.toks[k].line))
                elif nxt in (";", "end", "else"):
                    out.append(("inherited", self.toks[k].line))
        return out


class _PasIndex:
    """Alle Delphi-Dateien am ZIEL: Bytes je Pfad, Units nach Namen (Dateiname ohne Endung,
    klein), gescannt erst bei Bedarf; `unreadable` wie beim Python-Index, dazu Units, deren
    Blöcke nicht aufgehen (`SKIP_UNBALANCED`, sobald gescannt). Ein Symlink, dessen Ziel —
    auch über weitere Symlinks — eine Delphi-Datei im Repo ist, wird verfolgt: Unter seinem
    Pfad steht der Inhalt des Ziels (Delphi findet die Unit unter dem Namen des Links), einmal
    gescannt mit dem Ziel; als eigene Paketdatei bleibt er `SKIP_SYMLINK`, ein
    `SKIP_UNBALANCED` steht beim Ziel."""

    def __init__(self, sources: dict, skipped: dict, links: dict | None = None) -> None:
        self.sources = dict(sources)
        self.unreadable = dict(skipped)
        self.followed: dict[str, str] = {}   # verfolgter Symlink → Datei, auf die er zeigt
        for rel in sorted(links or {}):
            final = _link_target(links, rel)
            if final in sources:
                self.sources[rel] = sources[final]
                self.followed[rel] = final
        sources = self.sources
        self.lower_paths = {rel.lower(): rel for rel in sorted(sources)}
        self.by_unit: dict[str, list] = {}
        for rel in sorted(sources):
            if PurePosixPath(rel).suffix.lower() == ".pas":
                self.by_unit.setdefault(PurePosixPath(rel).stem.lower(), []).append(rel)
        self._units: dict[str, _PasUnit | None] = {}
        self._used: dict[str, list] = {}
        self.raises_memo: dict[tuple, list] = {}

    def not_indexed(self) -> dict:
        """Delphi-Dateien am ZIEL, in denen keine Gegenstelle gesucht wird (Pfad → Grund), wie
        `_PyIndex.not_indexed`: `unreadable` ohne Submodule und ohne verfolgte Symlinks."""
        return {rel: reason for rel, reason in self.unreadable.items()
                if reason != SKIP_GITLINK and not (reason == SKIP_SYMLINK and rel in self.sources)}

    def unit(self, rel: str):
        """Die gescannte Unit oder None: nicht am ZIEL, oder ihre Blöcke gehen nicht auf
        (dann in `unreadable` mit `SKIP_UNBALANCED`). Ein verfolgter Symlink wird nicht
        eigens gescannt: Er ist die Unit seines Ziels unter seinem Pfad, und geht sie nicht
        auf, steht der Grund einmal beim Ziel (der Symlink bleibt `SKIP_SYMLINK`)."""
        if rel not in self.sources:
            return None
        if rel not in self._units:
            final = self.followed.get(rel)
            if final is not None:
                unit = self.unit(final)
                if unit is not None:
                    unit = copy.copy(unit)
                    unit.rel = rel
            else:
                unit = _PasUnit(rel, _pas_text(self.sources[rel]))
                if unit.broken:
                    self.unreadable.setdefault(rel, SKIP_UNBALANCED)
                    unit = None
            self._units[rel] = unit
        return self._units[rel]

    def scope(self, unit: _PasUnit):
        """Die Unit selbst, dann die Units ihrer `uses`-Listen (`used`) — erst beim Durchlaufen
        und nur so weit gescannt, wie der Aufrufer liest; eine Unit, deren Blöcke nicht
        aufgehen, fehlt."""
        yield unit
        for rel in self.used(unit):
            scoped = self.unit(rel)
            if scoped is not None:
                yield scoped

    def used(self, unit: _PasUnit) -> list:
        """Pfade der Units der `uses`-Listen, die zuletzt genannte zuerst (Delphi: sie verdeckt
        die früheren), ohne die Unit selbst und ohne sie zu scannen. Gleichnamige Units: die mit
        den meisten gemeinsamen Verzeichnissen, dann nach Pfad; `in '…'` geht vor."""
        rel = unit.rel
        if rel not in self._used:
            found = []
            here = PurePosixPath(rel).parent.parts
            for name, path in unit.uses:
                hit = None
                if path:
                    cand = posixpath.normpath(posixpath.join(posixpath.dirname(rel),
                                                             path.replace("\\", "/")))
                    hit = self.lower_paths.get(cand.lower())
                if hit is None and self.by_unit.get(name):
                    def shared(c, here=here):
                        there = PurePosixPath(c).parent.parts
                        return next((i for i, (a, b) in enumerate(zip(here, there)) if a != b),
                                    min(len(here), len(there)))
                    hit = min(self.by_unit[name], key=lambda c: (-shared(c), c))
                if hit is not None and hit != rel and hit not in found:
                    found.append(hit)
            self._used[rel] = found[::-1]
        return self._used[rel]

    def find_class(self, key, unit: _PasUnit):
        for scoped in self.scope(unit):
            if key in scoped.classes:
                return scoped, scoped.classes[key]
        return None

    def class_chain(self, key, unit: _PasUnit) -> tuple[list, str | None]:
        """([(unit, Klasse)] ab `key` über die Basisklassen im Repo, höchstens
        `CLASS_CHAIN_MAX`), Schlüssel der ersten Basisklasse außerhalb des Repos."""
        chain, seen = [], set()
        while key and len(chain) < CLASS_CHAIN_MAX:
            hit = self.find_class(key, unit)
            if hit is None or (hit[0].rel, key) in seen:
                break
            seen.add((hit[0].rel, key))
            chain.append(hit)
            unit, key = hit[0], hit[1].parent
        return chain, key

    def receiver(self, unit: _PasUnit, at: int, chain: list):
        """(Typtext, Unit, in deren Scope der Typ gilt) eines Empfängers `a.b.c` am Token
        `at`, oder None: `Self`, Parameter, `var` (Inline-`var` nach Sichtbarkeit), Feld oder
        Property der Klasse (auch geerbt), Variable oder Klassenname auf Unit-Ebene
        (`_named`); weiter über Felder — den Typ jedes Felds im Scope der Unit, die
        die Klasse mit dem Feld deklariert."""
        first, rest = chain[0], chain[1:]
        impl = unit.enclosing(unit.toks[at].line)
        top = impl.top() if impl is not None else None
        found = None
        if first == "self":
            found = (top.head.parts[-2], unit) if top is not None and top.head.cls else None
        else:
            known, typ = unit.local(impl, first, at) if impl is not None else (False, None)
            found = (typ, unit) if typ else None
            if not known and top is not None and top.head.cls:
                found = self._field(top.head.cls, first, unit)
            if not known and found is None:
                found = self._named(unit, first)
        for part in rest:
            if found is None:
                return None
            found = self._field(_type_key(found[0]), part, found[1])
        return found

    def _named(self, unit: _PasUnit, name: str):
        """(Typtext, Unit) eines Namens auf Unit-Ebene: globale Variable (der eigenen Unit auch
        aus dem implementation-Teil) oder Klassenname — die erste Unit des Scopes, die ihn
        deklariert; None sonst."""
        for scoped in self.scope(unit):
            typ = scoped.globals.get(name) or (scoped.impl_globals.get(name)
                                               if scoped is unit else None)
            if typ:
                return typ, scoped
            if name in scoped.classes:
                return scoped.classes[name].name, scoped
        return None

    def _field(self, cls_key, name: str, unit: _PasUnit):
        """(Typtext, deklarierende Unit) des Felds oder der Property `name` der Klasse und
        ihrer Basisklassen, oder None."""
        for scoped, cls in self.class_chain(cls_key, unit)[0]:
            if name in cls.fields:
                return cls.fields[name], scoped
        return None

    def _member(self, cls_key, name: str, unit: _PasUnit) -> bool:
        """Ist `name` Feld, Property oder Konstante der Klasse oder ihrer Basisklassen?"""
        return any(name in cls.fields or name in cls.consts
                   for _scoped, cls in self.class_chain(cls_key, unit)[0])

    def _unit_level(self, unit: _PasUnit, name: str):
        """Was `name` auf Unit-Ebene benennt — die erste Unit des Scopes, die ihn deklariert,
        entscheidet (Delphi: die zuletzt genannte verdeckt die früheren): `"value"` (Variable
        oder Konstante; der eigenen Unit auch aus dem implementation-Teil), `"routine"` (freie
        Routine), None sonst."""
        for scoped in self.scope(unit):
            own = scoped is unit
            if (name in scoped.globals or name in scoped.consts
                    or own and (name in scoped.impl_globals or name in scoped.impl_consts)):
                return "value"
            if name in scoped.decls or scoped.standalone(name):
                return "routine"
        return None

    def known(self, unit: _PasUnit, at: int, name: str) -> bool:
        """Benennt `name` am Token `at` einen Wert — `Self`, lokal (auch ohne Typ), Feld,
        Property oder Konstante der eigenen Klasse, Variable oder Konstante auf Unit-Ebene
        (`_unit_level`)? Ein solcher Name ist kein Unit-Name, auch wenn er wie einer heißt."""
        if name == "self":
            return True
        impl = unit.enclosing(unit.toks[at].line)
        if impl is not None and unit.local(impl, name, at)[0]:
            return True
        top = impl.top() if impl is not None else None
        if top is not None and top.head.cls and self._member(top.head.cls, name, unit):
            return True
        return self._unit_level(unit, name) == "value"

    def unit_named(self, unit: _PasUnit, receiver: list):
        """Pfad der Unit im Repo (die eigene oder eine der `uses`-Listen), die der Empfänger
        benennt (`Helpers`, `App.Helpers`), oder None."""
        joined = ".".join(receiver)
        for rel in [unit.rel, *self.used(unit)]:
            stem = PurePosixPath(rel).stem.lower()
            if stem == joined or stem.endswith("." + joined):
                return rel
        return None

    def resolve_call(self, unit: _PasUnit, at: int, receiver, name: str, guess: bool = True):
        """(Liste (unit, Implementierung), gezählt) für einen Aufruf `name` am Token `at`: ohne
        Empfänger die geschachtelten Routinen, die dort sichtbar sind, dann die Methoden der
        eigenen Klasse, dann freie Routinen der Unit und der `uses`-Units; mit bekanntem Typ
        des Empfängers nur dessen Klassenkette (eine Variable verdeckt eine gleichnamige Unit);
        ist sein erster Teil kein bekannter Wert (`known`): mit dem Namen einer Unit im Repo
        deren Routinen (geht die Unit nicht auf: nichts, gezählt), mit dem Namen einer Unit
        außerhalb des Repos (`_outside_unit`) nichts, gezählt; sonst alle Methoden des Namens —
        mehr als `AMBIGUOUS_MAX` oder ohne `guess` (Aufruf ohne Klammer): nichts, gezählt, wenn
        es welche gibt."""
        line = unit.toks[at].line
        if receiver == []:
            impl = unit.enclosing(line)
            found = unit.nested(impl, name)
            if found:
                return [(unit, x) for x in found], False
            top = impl.top() if impl is not None else None
            if top is not None and top.head.cls:
                for scoped, cls in self.class_chain(top.head.cls, unit)[0]:
                    found = scoped.methods(cls.low, name)
                    if found:
                        return [(scoped, x) for x in found], False
            for scoped in self.scope(unit):
                found = scoped.standalone(name)
                if found:
                    return [(scoped, x) for x in found], False
            return [], False
        if receiver is not None:
            typed = self.receiver(unit, at, receiver)
            if typed is not None:
                for scoped, cls in self.class_chain(_type_key(typed[0]), typed[1])[0]:
                    found = scoped.methods(cls.low, name)
                    if found:
                        return [(scoped, x) for x in found], False
                return [], False
            if not self.known(unit, at, receiver[0]):
                rel = self.unit_named(unit, receiver)
                if rel is not None:
                    scoped = self.unit(rel)
                    if scoped is None:
                        return [], True   # die Unit geht nicht auf: nicht gesucht, gezählt
                    return [(scoped, x) for x in scoped.standalone(name)], False
                if _outside_unit(unit, receiver):
                    return [], True
        found = [(scoped, x) for scoped in self.scope(unit)
                 for x in scoped.by_name.get(name, []) if x.head.cls and x.outer is None]
        if not guess:
            return [], bool(found)
        if len(found) > AMBIGUOUS_MAX:
            return [], True
        return found, False

    def _calls(self, unit: _PasUnit, k: int, own: bool = False):
        """Empfänger des Aufrufs am Token `k` (`[]` ohne, Teile klein, None unbekannt) und ob
        mit Klammer, als (Empfänger, Klammer) — None, wenn dort kein Aufruf steht (`call_at`,
        ohne Klammer `_parenless`). Mit `own` nur Aufrufe ohne Empfänger oder auf `Self`."""
        shape = unit.call_at(k)
        if shape is None:
            return None
        receiver = []
        if unit._t(k - 1) == ".":
            found = unit.chain_before(k - 1)
            receiver = found[0] if found else None
        if own and receiver not in ([], ["self"]):
            return None
        if not shape and not _parenless(self, unit, k, receiver):
            return None
        return receiver, bool(shape)

    def raises(self, unit: _PasUnit, impl: _PasImpl) -> list:
        """(Typ, Zeile) der `raise` im Rumpf, transitiv über Aufrufe von Routinen derselben
        Unit (eigene Klasse oder frei) bis `RAISE_DEPTH`; nach Zeile, ohne Doppelte."""
        key = (unit.rel, impl.head.line, impl.begin)
        if key not in self.raises_memo:
            found = self._raises_in(unit, impl, RAISE_DEPTH, set())
            self.raises_memo[key] = sorted(set(found), key=lambda r: (r[1], r[0]))
        return self.raises_memo[key]

    def _raises_in(self, unit: _PasUnit, impl: _PasImpl, depth: int, seen: set) -> list:
        key = (impl.head.line, impl.begin)
        if key in seen:
            return []
        seen.add(key)
        cls = impl.top().head.cls
        out = []
        for k in range(impl.begin, impl.stop):
            tok = unit.toks[k]
            if tok.low == "raise":
                typ = unit.raise_type(k + 1)
                if typ:
                    out.append((typ, tok.line))
            elif depth > 0 and (call := self._calls(unit, k, own=True)) is not None:
                callees = (unit.nested(impl, tok.low) if call[0] == [] else []) or [
                    x for x in unit.by_name.get(tok.low, [])
                    if x.outer is None and x.head.cls in (cls, None)]
                for callee in callees:
                    if callee is not impl:
                        out += self._raises_in(unit, callee, depth - 1, seen)
        return out


def _parenless(index: _PasIndex, unit: _PasUnit, k: int, receiver) -> bool:
    """Gilt der Bezeichner ohne Klammer bei `k` als Aufruf? Nur im Rumpf einer Routine und mit
    bekanntem Empfänger-Pfad. Mit Empfänger, wenn der Pfad allein als Anweisung steht
    (`Obj.Run;`), dessen Typ bekannt ist oder er eine Unit im Repo benennt — sonst ist
    `S.Items.Count + 1` eher eine Property. Ohne Empfänger nicht, wenn er dort einen Wert
    benennt: lokal (auch ohne Typ: `var L := …`, `const P`, lokale Konstante), Feld, Property
    oder Konstante der eigenen Klasse, Variable oder Konstante auf Unit-Ebene in der
    eigenen oder einer `uses`-Unit (die erste des Scopes, die den Namen deklariert,
    entscheidet; eine geschachtelte Routine oder Methode der eigenen Klasse geht vor)."""
    impl = unit.enclosing(unit.toks[k].line)
    if receiver is None or impl is None or not impl.begin < k < impl.stop:
        return False
    if receiver:
        return (unit.statement(k) or index.receiver(unit, k, receiver) is not None
                or (not index.known(unit, k, receiver[0])
                    and index.unit_named(unit, receiver) is not None))
    name, top = unit.toks[k].low, impl.top()
    if unit.local(impl, name, k)[0]:
        return False
    if unit.nested(impl, name):
        return True
    if top.head.cls:
        if index._member(top.head.cls, name, unit):
            return False
        if any(scoped.methods(cls.low, name)
               for scoped, cls in index.class_chain(top.head.cls, unit)[0]):
            return True
    return index._unit_level(unit, name) != "value"


def _outside_unit(unit: _PasUnit, receiver: list) -> bool:
    """Ist ein Empfänger, dessen erster Teil weder lokal noch als Feld, Variable, Konstante
    oder Klasse bekannt ist (`_PasIndex.known`, `receiver` — der Aufrufer prüft das vorher),
    ein Unit-Name: eine Unit der uses-Listen (auch ohne Präfix: `SysUtils` für
    `System.SysUtils`) oder `A.B` mit einem Präfix der RTL (`_PAS_UNIT_SCOPES`)?"""
    joined = ".".join(receiver)
    if any(name == joined or name.endswith("." + joined) for name, _path in unit.uses):
        return True
    return len(receiver) > 1 and receiver[0] in _PAS_UNIT_SCOPES


@functools.lru_cache(maxsize=INDEX_CACHE_SIZE)
def _delphi_index(repo: Path, target: str) -> _PasIndex:
    """Delphi-Index am ZIEL, je (Repo, SHA) einmal gebaut; Units werden erst bei Bedarf
    gescannt, Symlinks mit Ziel im Repo verfolgt."""
    links: dict = {}
    sources, skipped = _tree_sources(repo, target, _is_delphi, links)
    return _PasIndex(sources, skipped, links)


def _owner_lines(index: _PasIndex, unit: _PasUnit, typ: str) -> list:
    """Klassendeklaration des Empfängertyps und seiner Basisklassen im Repo, je mit den
    `inherited Create(…)` ihrer Konstruktoren; erbt die Kette von einer Klasse mit
    Besitz-Default der RTL (`OWNERSHIP_RTL`), steht er dabei — auch ohne Deklaration im Repo."""
    chain, rtl = _ownership(index, unit, typ)
    lines = []
    for scoped, cls in chain:
        lines.append(f"- Gegenstelle {cls.name} [{scoped.rel}:{cls.line}]: {cls.sig}")
        lines += [f"  {text} at {scoped.rel}:{line}"
                  for text, line in scoped.inherited_creates(cls.low)[:INHERITED_LINES_MAX]]
    if rtl:
        lines.append(f"  Besitz (RTL): {rtl}")
    return lines


def _ownership(index: _PasIndex, unit: _PasUnit, typ: str) -> tuple[list, str | None]:
    """(Klassenkette des Typs im Repo, Besitz-Default der RTL ihrer ersten Basisklasse außerhalb
    oder None). Generisch oder nicht entscheidet der Text dieser Basisklasse (`TObjectList<T>`
    aus Generics.Collections gegen `TObjectList` aus Contnrs)."""
    chain, last = index.class_chain(_type_key(typ), unit)
    text = chain[-1][1].base if chain else typ
    return chain, OWNERSHIP_RTL.get((last, "<" in (text or "")))


def _call_lines(index: _PasIndex, cands: list) -> tuple[list, bool]:
    """Zeilen je erreichter Implementierung und ob die Sammelregel greift (wirft etwas oder
    der Kopf hat einen Default-Wert)."""
    body, show = [], False
    for scoped, impl in cands[:COUNTERPART_MAX_DEFS]:
        decl = scoped.decl_of(impl)
        head = decl or impl.head
        raises = index.raises(scoped, impl)
        show = show or bool(raises) or head.defaults
        body.append(f"- Gegenstelle {impl.head.qual} [{scoped.rel}:{impl.head.line}]: {head.sig}")
        if decl is not None:
            body.append(f"  deklariert: {scoped.rel}:{decl.line}")
        if raises:
            body.append("  wirft: " + ", ".join(sorted({t for t, _ in raises})))
            body += [f"    raise {t} at {scoped.rel}:{n}" for t, n in raises[:RAISE_LINES_MAX]]
    return body, show


def _delphi_sites(index: _PasIndex, rel: str, unit: _PasUnit, lines: set,
                  unresolved: set) -> list:
    """Die Stellen einer Delphi-Datei nach der Sammelregel (Spec 26, Schritt 3): je Aufruf auf
    einer geänderten Zeile (`call`: `Name(`, `Obj.Name(`, `Name<T>(`, ohne Klammer `_parenless`),
    je `Extract`, `ExtractPair`, `ExtractItem`, `Remove`, `Delete`, `Clear`, `Dequeue`, `Pop`,
    `Free`, `FreeAndNil`, `SetContentStream` (`DELPHI_RELEASES`; `ExtractKey` und
    `ExtractValue` gibt es an TDictionary nicht) und je `inherited Create` im Konstruktor
    einer Klasse mit Besitz-Default der RTL (`owner`).
    Mehrere Einträge gleicher Art und gleichen Namens auf einer Zeile tragen die Spalte wie bei Python. Gezählt
    (`unresolved`) wird jeder Aufruf, für den `resolve_call` nichts statt einer Vermutung
    liefert — ohne Klammer auch, wenn es auf unbekanntem Empfänger gleichnamige Methoden gibt
    (dort wird nie geraten)."""
    toks = unit.toks
    sites = _Sites(rel)

    def add(kind, k, name, head, body):
        sites.add(kind, toks[k].line, name.lower(), unit.column(toks[k]), head, body)

    for line in sorted(lines):
        lo = bisect.bisect_left(unit.tok_lines, line)
        hi = min(bisect.bisect_right(unit.tok_lines, line), unit.code_toks)
        for k in range(lo, hi):
            tok = toks[k]
            if not tok.ident:
                continue
            prev, nxt = unit._t(k - 1), unit._t(k + 1)
            if tok.low in DELPHI_RELEASES:
                found = None
                if tok.low == "freeandnil":
                    found = unit.chain_after(k + 2) if nxt == "(" else None
                elif prev == ".":
                    found = unit.chain_before(k - 1)
                typed = index.receiver(unit, k, found[0]) if found else None
                body = _owner_lines(index, typed[1], typed[0]) if typed else []
                if body:
                    add("owner", k, tok.low, f"{unit._word(k)} auf {found[1]}: {typed[0]}", body)
            if tok.low == "create" and prev == "inherited":
                impl = unit.enclosing(line)
                top = impl.top() if impl is not None else None
                if top is not None and top.head.kind == "constructor" and top.head.cls:
                    cls_name = top.head.parts[-2]
                    if _ownership(index, unit, cls_name)[1]:
                        add("owner", k, tok.low, f"inherited Create auf Self: {cls_name}",
                            _owner_lines(index, unit, cls_name))
            call = index._calls(unit, k)
            if call is None:
                continue
            receiver, paren = call
            cands, counted = index.resolve_call(unit, k, receiver, tok.low, guess=paren)
            if counted:
                unresolved.add((rel, line, tok.start))
            body, show = _call_lines(index, cands) if cands else ([], False)
            if show:
                add("call", k, tok.low, _call_head(unit._word(k)), body)
    return sites.done()


def collect_delphi(repo, rng, files, per_file=None):
    """Gegenstellen der geänderten Delphi-Zeilen (Spec 26, Ablauf Schritt 3), per Text-Scanner.

    `rng` und `files` wie bei `collect_python`; gezählt nur `.pas`, `.dpr`, `.dpk` (ohne
    Rücksicht auf Groß/Klein) außerhalb von `.skills/`. Der Code kommt aus dem Baum des ZIELS
    in Git und wird nie ausgeführt; gelesen wird nur der erste Zweig bedingten Codes
    (`{$IFDEF}` …) bis zum Schluss-`end.`, Strings und Kommentare sind ausgeblendet; geänderte
    Zeilen mit Code in einem nicht gelesenen Zweig stehen mit `<n> SKIP_BRANCH (<zeilen>)` in
    `unparsed` (die übrigen Stellen der Datei werden gesammelt). Jede eigene Datei wird
    gescannt, auch ohne geänderte Zeile; geht ihre Blockzählung nicht auf (auch eine
    abgeschnittene Datei), steht sie mit `SKIP_UNBALANCED` in `unparsed`, eine solche
    `uses`-Unit fehlt bei der Suche (ein Aufruf `Unit.Name(` auf ihr ist gezählt) — nichts
    statt einer sicheren falschen Antwort. Je Aufruf auf einer geänderten Zeile — `Name(`,
    `Obj.Name(`, `Name<T>(`, im Rumpf einer Routine auch ohne Klammer (`Validate;`,
    `Obj.Run;`, `TFoo.Create;`; ohne Empfänger nicht, wenn der Name dort einen Wert benennt —
    Variable, Konstante, Parameter, auch ohne Typ; mit Empfänger nur als eigene Anweisung, mit
    bekanntem Typ oder auf einer Unit im Repo) — die Implementierung
    `procedure|function|constructor|destructor [TKlasse.]Name`: zuerst die geschachtelten
    Routinen, die an der Stelle sichtbar sind, dann die eigene Klasse, die eigene Unit und die
    Units der `uses`-Listen (Empfänger mit bekanntem Typ: nur dessen Klassenkette, auch wenn
    eine Unit so heißt; mit einem Unit-Namen außerhalb des Repos wie
    `System.SysUtils.Format(`: nichts, gezählt; unbekannt ohne Klammer: nie geraten), ihr Kopf
    aus der Deklaration (interface-Teil oder Klassenrumpf; bei Überladungen nach Namen und
    Typen der Parameter) mit Default-Werten und ihre `raise`-Zeilen (transitiv in der Unit
    nach derselben Aufrufregel, `RAISE_DEPTH`); im Block, wenn sie etwas wirft oder einen
    Default-Wert zeigt. Je Aufruf aus `DELPHI_RELEASES` (`Extract`, `Remove`, `Delete`,
    `Clear`, `Dequeue`, `Pop`, `Free`, `FreeAndNil`, …) auf einer geänderten Zeile der Typ des
    Empfängers (Parameterliste, `var`-Abschnitt, Inline-`var` und Parameter anonymer Methoden
    nach Sichtbarkeit an der Stelle, Feld oder
    Property der Klasse, Variable der Unit, `Self`; jedes Feld einer Kette im Scope der Unit,
    die es deklariert), seine Klassendeklaration mit Basisklasse und den `inherited Create(…)`
    des Konstruktors, über die Basisklassen im Repo (`CLASS_CHAIN_MAX`); erbt sie von einer
    Klasse in `OWNERSHIP_RTL` (`TObjectList<…>`, `TObjectDictionary<…>`, `TObjectQueue<…>`,
    `TObjectStack<…>`, `TObjectList` aus Contnrs), steht der Besitz-Default der RTL dabei —
    ebenso bei einem geänderten `inherited Create(…)` im Konstruktor einer solchen Klasse.
    Format wie bei `Collected`, Arten `call` und `owner`; `unresolved` zählt Aufrufe auf
    unbekanntem Empfänger mit mehr als `AMBIGUOUS_MAX` gleichnamigen Methoden (ohne Klammer:
    mit überhaupt welchen), auf Units außerhalb des Repos und auf Units im Repo, deren Blöcke
    nicht aufgehen. Rückgabe: `Collected(entries, unresolved, unparsed)`; `per_file` wie bei
    `collect_python`."""
    return _collect(repo, rng, files, _is_delphi, _delphi_index, _PasIndex.unit, _delphi_sites,
                    _branch_reason, per_file=per_file)


def _branch_reason(unit: _PasUnit, lines: set):
    """Grund für die geänderten Zeilen mit Code aus einem nicht gelesenen bedingten Zweig
    (`<n> SKIP_BRANCH (<zeilen>)`, Zeilen als Bereiche `12–14, 20`), None ohne solche."""
    last = unit.toks[unit.code_toks - 1].line if unit.code_toks else 0
    hit = sorted(n for n in lines if n in unit.skipped_lines and n <= last)
    if not hit:
        return None
    spans, start = [], hit[0]
    for prev, cur in zip(hit, hit[1:] + [None]):
        if cur is None or cur != prev + 1:
            spans.append(str(start) if start == prev else f"{start}–{prev}")
            start = cur
    return f"{len(hit)} {SKIP_BRANCH} ({', '.join(spans)})"


# --- Gegenstellen für TypeScript/JavaScript und Namens-Rückfall (Text-Scanner) -----------------
#
# Kein Parser und kein node: `_mask_c` blendet Strings, Template-Literale (`${…}` bleibt Code),
# Regex-Literale und Kommentare aus (Länge und Zeilen bleiben, die Anführungszeichen stehen),
# danach arbeiten Regexe und Klammerzählung auf dem maskierten Text. TypeScript löst nur
# relative Importe auf (`import … from './x'`, `require('./x')`); `node_modules`, Pfad-Aliase
# und Typinferenz sind nicht Teil davon (gezählt). Der Namens-Rückfall für Java, C#, Go, Rust,
# C, C++, Kotlin und Swift nimmt eine Definition, wenn ihr Name im ganzen Repo genau einmal
# vorkommt — ohne Importe, Überladungen und Besitz.

_JS_KEYWORDS_BEFORE_REGEX = frozenset({"return", "typeof", "case", "in", "of", "void", "delete",
                                       "throw", "else", "do", "yield", "await"})
# In .tsx/.jsx: Zeichen, nach denen ein `/` ein Regex-Literal beginnt (nicht `<`: `</tag>`),
# und Wörter, nach denen ein Anführungszeichen einen String beginnt (sonst ist es JSX-Text).
_JSX_BEFORE_REGEX = "(,=:[!&|?{};"
_JSX_KEYWORDS_BEFORE_STRING = _JS_KEYWORDS_BEFORE_REGEX | {"from", "import", "module",
                                                            "extends"}
_C_CHAR_RE = re.compile(r"'(?:\\[^'\n]*|[^'\\\n])'")


def _mask_c(text: str, js: bool, jsx: bool = False) -> str:
    """Quelltext mit ausgeblendeten Strings (`"…"`, bei `js` auch `'…'`), Template-Literalen
    (`js`: Text zwischen `` ` `` und `${`/`}`; Code in `${…}` bleibt, auch verschachtelt;
    sonst Go-Rohstrings), Regex-Literalen (`js`), Zeichenliterale (`'x'`, sonst) und den
    Kommentaren `//` und `/* */`: jedes Zeichen darin wird ein Leerzeichen, Zeilenumbrüche
    und die Anführungszeichen bleiben — gleiche Länge, gleiche Zeilen und Spalten.

    `jsx` (.tsx, .jsx; mit `js`): ein `/` beginnt ein Regex-Literal nur nach
    `_JSX_BEFORE_REGEX`, nach `=>` (nicht nach dem `>` eines Tags) oder einem Wort aus
    `_JS_KEYWORDS_BEFORE_REGEX` und nie vor `>` — `</p>` und `/>` bleiben Code; ein
    Anführungszeichen direkt hinter einem Wort, das nicht in `_JSX_KEYWORDS_BEFORE_STRING`
    steht, beginnt keinen String (`Don't` im JSX-Text). Bekannte Grenzen: JSX-Text wird nicht
    als Text erkannt — ein `//` oder `/*` darin (`http://…`) und ein Anführungszeichen hinter
    Leerzeichen oder `>` (`<p>'a</p>`) gelten weiter als Code; und die JSX-Regeln gelten nur
    für die Endungen .tsx und .jsx — JSX in einer .js-Datei (React-Projekte ohne .jsx) wird
    ohne sie maskiert, ein `Don't` im JSX-Text öffnet dort einen String bis zum Zeilenende."""
    n, out = len(text), list(text)
    i, depth, tpl, frames = 0, 0, False, []

    def blank(a, b):
        for k in range(a, min(b, n)):
            if out[k] not in "\r\n":
                out[k] = " "

    def word_before(k):
        """(Zeichen vor `k` ohne Leerraum, das Wort davor, Zeichen davor) im bisher
        maskierten Text."""
        k -= 1
        while k >= 0 and out[k] in " \t\r\n":
            k -= 1
        if k < 0:
            return "", "", ""
        end = k + 1
        while k >= 0 and (out[k].isalnum() or out[k] in "_$"):
            k -= 1
        return out[end - 1], "".join(out[k + 1:end]), out[end - 2] if end >= 2 else ""

    def regex_here(k):
        if jsx and text.startswith(">", k + 1):
            return False
        last, word, before = word_before(k)
        if not last or last in (_JSX_BEFORE_REGEX if jsx else "(,=:[!&|?{};+-*%<>~^"):
            return True
        if jsx and last == ">" and before == "=":
            return True                      # `=> /x/`, nicht das `>` eines Tags
        return word in _JS_KEYWORDS_BEFORE_REGEX

    def string_here(k):
        if not jsx or k == 0 or not (text[k - 1].isalnum() or text[k - 1] in "_$"):
            return True
        return word_before(k)[1] in _JSX_KEYWORDS_BEFORE_STRING

    while i < n:
        c = text[i]
        if tpl:
            j = i
            while j < n and text[j] != "`" and not text.startswith("${", j):
                j += 2 if text[j] == "\\" else 1
            blank(i, j)
            if j >= n:
                break
            if text[j] == "`":
                tpl, i = False, j + 1
            else:
                frames.append(depth)
                depth, tpl, i = 0, False, j + 2
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif c == '"' and not js and text.startswith('"""', i):
            j = text.find('"""', i + 3)
            blank(i + 3, n if j < 0 else j)
            i = n if j < 0 else j + 3
        elif (c == '"' or (c == "'" and js)) and not string_here(i):
            i += 1
        elif c == '"' or (c == "'" and js):
            j = i + 1
            while j < n and text[j] not in (c, "\n"):
                j += 2 if text[j] == "\\" else 1
            blank(i + 1, j)
            i = j + 1 if j < n and text[j] == c else j
        elif c == "'":
            m = _C_CHAR_RE.match(text, i)
            if m:
                blank(i + 1, m.end() - 1)
            i = m.end() if m else i + 1
        elif c == "`":
            if js:
                tpl, i = True, i + 1
            else:
                j = text.find("`", i + 1)
                j = n if j < 0 else j
                blank(i + 1, j)
                i = j + 1
        elif c == "/" and js and regex_here(i):
            j, cls = i + 1, False
            while j < n and text[j] != "\n" and (cls or text[j] != "/"):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    cls = True
                elif text[j] == "]":
                    cls = False
                j += 1
            if j < n and text[j] == "/":
                blank(i + 1, j)
                i = j + 1
            else:
                i += 1
        elif js and c == "{":
            depth, i = depth + 1, i + 1
        elif js and c == "}":
            if depth == 0 and frames:
                depth, tpl = frames.pop(), True
            else:
                depth = max(depth - 1, 0)
            i += 1
        else:
            i += 1
    return "".join(out)


def _balanced_end(masked: str, pos: int) -> int:
    """Index des Zeichens, das die Klammer bei `pos` (`(`, `[` oder `{`) schließt, auf dem
    maskierten Text; Textende, wenn sie nicht schließt."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    for k in range(pos, len(masked)):
        ch = masked[k]
        if ch in pairs:
            stack.append(pairs[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
            if not stack:
                return k
    return len(masked)


class _SrcFile:
    """Eine Quelldatei: Text, maskierter Text und Zeilenanfänge."""

    def __init__(self, raw: bytes, js: bool, jsx: bool = False) -> None:
        self.text = raw.decode("utf-8", errors="replace")
        self.masked = _mask_c(self.text, js, jsx)
        self._starts = [0] + [m.end() for m in re.finditer("\n", self.text)]

    def line(self, pos: int) -> int:
        return bisect.bisect_right(self._starts, pos)

    def col(self, pos: int) -> int:
        return pos - self._starts[self.line(pos) - 1]

    def oneline(self, a: int, b: int) -> str:
        return re.sub(r"\s+", " ", self.text[a:b]).strip()


class _Def(NamedTuple):
    """Eine Definition: Name, Zeile, Signaturzeile, async, Rumpf `(von, bis)` im maskierten
    Text (`{` bis `}`) oder None, Position des Namens."""
    name: str | None
    line: int
    sig: str
    is_async: bool
    body: tuple | None
    pos: int


JS_FUNC_RE = re.compile(
    r"(?<![\w$.])(?:export\s+(default\s+)?)?(async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)?"
    r"\s*(?:<[^()]*?>\s*)?\(")
JS_VAR_RE = re.compile(
    r"(?<![\w$.])(?:(?:export\s+)?(?:const|let|var)\s+|(?:module\.)?exports\.)([A-Za-z_$][\w$]*)"
    r"\s*(?::[^=;(){}]*)?=\s*(async\s+)?(?:function\b\s*\*?\s*[\w$]*\s*(?:<[^()]*?>\s*)?(\()"
    r"|(?:<[^()]*?>\s*)?(\()|[A-Za-z_$][\w$]*\s*=>)")
JS_ARROW_RE = re.compile(r"\s*(?::[^=;]*?)?=>")
JS_IMPORT_RE = re.compile(r"\bimport\s+(?!type\b)([^;'\"`]*?)\s*from\s*('[ ]*'|\"[ ]*\")")
JS_REQUIRE_RE = re.compile(
    r"\b(?:const|let|var)\s+(\{[^}]*\}|[\w$]+)\s*(?::[^=]+)?=\s*(?:await\s+)?require\s*\(\s*"
    r"('[ ]*'|\"[ ]*\")\s*\)")
JS_CALL_RE = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)(?:\s*\.\s*([A-Za-z_$][\w$]*))?\s*\(")
JS_THROW_RE = re.compile(r"\bthrow\s+(?:new\s+)?([\w$.]+)?")
JS_DEFAULT_NAME_RE = re.compile(r"\bexport\s+default\s+([A-Za-z_$][\w$]*)\s*;")
JS_AWAITED_RE = re.compile(r"(?:\bawait|\breturn|=>)\s*(?:\(\s*)?$")
JS_THEN_RE = re.compile(r"\s*\.\s*(?:then|catch|finally)\b")


def _js_body(sf: _SrcFile, pos: int, arrow: bool) -> tuple:
    """(Rumpf, Ende der Signatur) ab `pos` hinter der Parameterliste: bei einem Pfeil nach
    `=>`; dazwischen steht ein Rückgabetyp. Rumpf `(von, bis)` oder None (Deklaration,
    Ausdruck)."""
    masked, n, k, depth = sf.masked, len(sf.masked), pos, 0
    if arrow:
        m = JS_ARROW_RE.match(masked, pos)
        if not m:
            return None, pos
        k = m.end()
        while k < n and masked[k] in " \t\r\n":
            k += 1
        if k < n and masked[k] == "{":
            return (k, _balanced_end(masked, k)), k
        return None, k
    while k < n:
        ch = masked[k]
        if depth == 0 and ch == ";":
            return None, k
        if ch == "{":
            j = k - 1
            while j >= pos and masked[j] in " \t\r\n":
                j -= 1
            if depth == 0 and (j < pos or masked[j] not in ":|&,<("):
                return (k, _balanced_end(masked, k)), k
            k = _balanced_end(masked, k)
        elif ch in "(<[" and not masked.startswith("=>", k - 1):
            depth += 1
        elif ch in ")>]" and not masked.startswith("=>", k - 1):
            depth = max(depth - 1, 0)
        k += 1
    return None, pos


def _js_defs(sf: _SrcFile) -> tuple[dict, _Def | None]:
    """(Name → Definitionen der Datei, die Standard-Definition `export default function`).
    Mit Rumpf zuerst (TypeScript-Überladungen ohne Rumpf stehen dahinter)."""
    found, default = [], None
    for m in JS_FUNC_RE.finditer(sf.masked):
        name = m[3]
        end = _balanced_end(sf.masked, m.end() - 1)
        body, sig_end = _js_body(sf, end + 1, False)
        sig = sf.oneline(m.start(), sig_end if body else end + 1)
        sig = re.sub(r"^export\s+(default\s+)?", "", sig)[:DOC_CHARS]
        item = _Def(name, sf.line(m.start()), sig, bool(m[2]), body, m.start())
        if m[1]:
            default = item
        if name:
            found.append(item)
    for m in JS_VAR_RE.finditer(sf.masked):
        if m[3] or m[4]:
            end = _balanced_end(sf.masked, m.start(3) if m[3] else m.start(4))
            body, sig_end = _js_body(sf, end + 1, not m[3])
            if m[4] and body is None and sig_end == end + 1:
                continue                      # `const x = (a + b)`: kein Pfeil
        else:
            body, sig_end = None, m.end()
            at = sf.masked.find("{", m.end())
            if at >= 0 and not sf.masked[m.end():at].strip():
                body, sig_end = (at, _balanced_end(sf.masked, at)), at
        sig = sf.oneline(m.start(), sig_end)
        sig = re.sub(r"^export\s+", "", sig)[:DOC_CHARS]
        found.append(_Def(m[1], sf.line(m.start()), sig, bool(m[2]), body, m.start()))
    defs: dict[str, list] = {}
    for item in sorted(found, key=lambda d: (d.body is None, d.pos)):
        defs.setdefault(item.name, []).append(item)
    if default is None:
        m = JS_DEFAULT_NAME_RE.search(sf.masked)
        if m and m[1] in defs:
            default = defs[m[1]][0]
    return defs, default


def _js_throws(sf: _SrcFile, defs: dict, item: _Def, depth: int, seen: dict) -> list:
    """(Typ, Zeile) aller `throw` im Rumpf von `item`, transitiv über Aufrufe von Funktionen
    derselben Datei bis `depth` Ebenen tief. `seen` (Position → Resttiefe beim Besuch):
    eine Funktion wird erneut besucht, wenn ein kürzerer Weg sie mit größerer Resttiefe
    erreicht — das Ergebnis hängt nicht von der Reihenfolge der Aufrufe ab (Doppelte
    möglich, der Aufrufer nimmt die Menge)."""
    if item.body is None or seen.get(item.pos, -1) >= depth:
        return []
    seen[item.pos] = depth
    a, b = item.body
    out = []
    for m in JS_THROW_RE.finditer(sf.masked, a, b):
        out.append((m[1] or "?", sf.line(m.start())))
    if depth > 0:
        for m in JS_CALL_RE.finditer(sf.masked, a + 1, b):
            if m[2] is None:
                for other in defs.get(m[1], [])[:1]:
                    out += _js_throws(sf, defs, other, depth - 1, seen)
    return out


class _JsIndex:
    """Alle JavaScript-/TypeScript-Dateien am ZIEL: `files` (Pfad → `_SrcFile`, gelesen bei
    Bedarf), `unreadable` (Pfad → Grund: Symlink, Pfad nicht UTF-8, Submodul), `links`."""

    def __init__(self, sources: dict, skipped: dict | None = None,
                 links: dict | None = None) -> None:
        self.sources = sources
        self.unreadable: dict[str, str] = dict(skipped or {})
        self.links: dict[str, str | None] = dict(links or {})
        self._files: dict[str, _SrcFile] = {}
        self._defs: dict[str, tuple] = {}

    def not_indexed(self) -> dict:
        """Dateien am ZIEL, in denen keine Gegenstelle gesucht wird (Pfad → Grund): wie bei
        Python `unreadable` ohne Submodule und ohne Symlinks auf eine gelesene Datei."""
        return {rel: reason for rel, reason in self.unreadable.items()
                if reason != SKIP_GITLINK
                and not (reason == SKIP_SYMLINK and _link_target(self.links, rel) in self.sources)}

    def file(self, rel: str):
        if rel not in self.sources:
            return None
        if rel not in self._files:
            self._files[rel] = _SrcFile(self.sources[rel], True,
                                        PurePosixPath(rel).suffix.lower() in (".tsx", ".jsx"))
        return self._files[rel]

    def defs(self, rel: str) -> tuple:
        if rel not in self._defs:
            self._defs[rel] = _js_defs(self.file(rel))
        return self._defs[rel]

    def resolve(self, rel: str, spec: str):
        """Datei, die der relative Pfad `spec` in `rel` meint (Endung in `JS_RESOLVE_ORDER`,
        dann `x/index.*`), None für Pakete, Pfad-Aliase und fehlende Dateien."""
        if not (spec.startswith(("./", "../")) or spec in (".", "..")):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
        if base == ".." or base.startswith("../"):
            return None
        stem = base[:-len(PurePosixPath(base).suffix)] if (
            PurePosixPath(base).suffix.lower() in JS_SUFFIXES) else base
        tries = [base] if base in self.sources and stem != base else []
        if base != ".":                      # `.` aus dem Wurzelordner: nur `index.*`
            tries += [stem + ext for ext in JS_RESOLVE_ORDER]
        folder = "" if base == "." else base + "/"
        tries += [f"{folder}index{ext}" for ext in JS_RESOLVE_ORDER]
        return next((t for t in tries if t in self.sources), None)

    def excluded(self, rel: str):
        """Grund, aus dem eine Datei am ZIEL bewusst nicht im Index steht (`node_modules`:
        `SKIP_NODE_MODULES`), sonst None."""
        return SKIP_NODE_MODULES if "node_modules" in rel.split("/") else None


@functools.lru_cache(maxsize=INDEX_CACHE_SIZE)
def _js_index(repo: Path, target: str) -> _JsIndex:
    """JavaScript-/TypeScript-Index am ZIEL, je (Repo, SHA) einmal gebaut; `node_modules`
    steht nicht darin."""
    links: dict = {}
    sources, skipped = _tree_sources(
        repo, target, lambda p: _is_js(p) and "node_modules" not in p.split("/"), links)
    return _JsIndex(sources, skipped, links)


def _is_js(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in JS_SUFFIXES


def _js_bindings(sf: _SrcFile) -> dict:
    """Name → (Pfad, Mitglied) der Importe: `import f from`/`{ f }`/`{ f as g }` und
    `const { f } = require(…)` binden ein Mitglied (`default` beim Standardexport), `import *
    as m`/`const m = require(…)` einen Namensraum (Mitglied None). Typ-Importe zählen nicht."""
    out: dict[str, tuple] = {}

    def spec_of(m, group):
        return sf.text[m.start(group) + 1:m.end(group) - 1]

    def names(inner, spec, split):
        for part in inner.strip("{} \n\r\t").split(","):
            part = part.strip()
            if not part or part.startswith("type "):
                continue
            a, _, b = part.partition(split)
            out[(b or a).strip()] = (spec, a.strip())

    for m in JS_IMPORT_RE.finditer(sf.masked):
        spec, clause = spec_of(m, 2), m[1].strip()
        head = re.match(r"([\w$]+)\s*(?:,\s*(.*))?$", clause, re.S)
        if head:
            out[head[1]] = (spec, "default")
            clause = (head[2] or "").strip()
        if clause.startswith("*"):
            ns = re.match(r"\*\s*as\s+([\w$]+)", clause)
            if ns:
                out[ns[1]] = (spec, None)
        elif clause.startswith("{"):
            names(clause, spec, " as ")
    for m in JS_REQUIRE_RE.finditer(sf.masked):
        spec = spec_of(m, 2)
        if m[1].startswith("{"):
            names(m[1], spec, ":")
        else:
            out[m[1]] = (spec, None)
    return out


_JS_DEF_BEFORE_RE = re.compile(r"(?<![\w$])(?:function|new|class)\s*\*?\s*$")
_JS_DEF_WINDOW = 32        # Zeichen vor einem Treffer, in denen `function`/`new`/`class` steht
_JS_TRY_RE = re.compile(r"(?<![\w$.])try\s*\{")
_JS_CATCH_RE = re.compile(r"\s*(catch)\b\s*(\([^()]*\))?\s*\{")


def _js_bound_calls(sf: _SrcFile, bindings: dict, a: int, b: int):
    """Treffer `name(`/`ns.name(` gebundener Namen in `masked[a:b]`: (Position, Name, Pfad,
    Mitglied, Ende der Aufrufklammer) — noch ohne `_js_is_call`."""
    for m in JS_CALL_RE.finditer(sf.masked, a, b):
        first, second = m[1], m[2]
        bound = bindings.get(first)
        if bound is None:
            continue
        if second is None:
            if bound[1] is None:
                continue
            member = bound[1]
        elif bound[1] is None:
            member = second
        else:
            continue
        yield m.start(), (second or first), bound[0], member, _balanced_end(sf.masked, m.end() - 1)


# Rückgabetyp einer Kurzdefinition: ohne `{`, `}`, `;` und `=` außer in `=>`, Klammern
# balanciert, über höchstens drei Zeilenumbrüche (`parse(s): () => void {`, `parse(s):\n T {`).
_JS_RET_TYPE = r"(?:[^{};=()\n]|=>|\((?:[^(){};]|\([^(){};]*\))*\))*"
_JS_SHORT_DEF_TAIL_RE = re.compile(rf"\s*(?::{_JS_RET_TYPE}(?:\n{_JS_RET_TYPE}){{0,3}})?\{{")
_JS_SHORT_DEF_MODS = frozenset({"async", "static", "get", "set", "public", "private",
                                "protected", "override"})
_JS_EXPR_WORDS = frozenset({"return", "yield", "await", "typeof", "void", "delete", "throw",
                            "case", "in", "of", "instanceof", "new", "else", "do"})


def _js_short_def_head(masked: str, start: int) -> bool:
    """Steht der Name bei `start` (`#` davor erlaubt) dort, wo eine Kurzdefinition stehen
    kann? Rückwärts über Leerraum (auch Zeilen), Modifizierer, `*` und Dekoratoren `@X`/
    `@X(…)`: ja am Dateianfang und hinter `{`, `}`, `;`, `,`; über ein Zeilenende hinweg auch
    hinter einem Wort, `)`, `]` oder Anführungszeichen (Feld ohne `;`); nein hinter `?`, `:`,
    `(`, `=`, Operatoren und Wörtern wie `return` — dort ist es ein Ausdruck."""
    k = start - 1
    if k >= 0 and masked[k] == "#":
        k -= 1
    newline = False
    while True:
        while k >= 0 and masked[k] in " \t\r\n":
            newline |= masked[k] == "\n"
            k -= 1
        if k < 0 or masked[k] in "{};,":
            return True
        ch, end = masked[k], k
        if ch == "*":
            k -= 1
            continue
        if ch == ")":
            depth = 0
            while k >= 0:
                depth += {")": 1, "(": -1}.get(masked[k], 0)
                if depth == 0:
                    break
                k -= 1
            k -= 1
        while k >= 0 and (masked[k].isalnum() or masked[k] in "_$."):
            k -= 1
        if k >= 0 and masked[k] == "@" and k + 1 <= end and masked[k + 1] not in ".()":
            k -= 1                          # Dekorator `@X`, `@a.b(…)`
            continue
        word = masked[k + 1:end + 1]
        if ch != ")" and word in _JS_SHORT_DEF_MODS:
            continue
        return newline and (ch in ")]\"'`" or (
            (ch.isalnum() or ch in "_$") and word not in _JS_EXPR_WORDS))


def _js_is_call(sf: _SrcFile, start: int, end: int) -> bool:
    """Ist der Treffer ein Aufruf? Nicht hinter `function`/`new`/`class` (geprüft auf
    `_JS_DEF_WINDOW` Zeichen davor, damit der Aufwand nicht mit der Datei wächst) und keine
    Kurzdefinition einer Methode oder eines Objekt-Mitglieds (`check(x) {`, auch mit
    Rückgabetyp `parse(s: string): number {` oder `#parse(s) {`): dahinter passt
    `_JS_SHORT_DEF_TAIL_RE`, davor `_js_short_def_head` — `class Y extends mixin(Base) {` und
    `flag ?\n parse(x) : {…}` bleiben Aufrufe."""
    masked = sf.masked
    if _JS_DEF_BEFORE_RE.search(masked, max(0, start - _JS_DEF_WINDOW), start):
        return False
    if not _JS_SHORT_DEF_TAIL_RE.match(masked, end + 1):
        return True
    return not _js_short_def_head(masked, start)


def _js_call_sites(sf: _SrcFile, bindings: dict, changed: list):
    """Aufrufe gebundener Namen auf geänderten Zeilen: (Position, Name, Pfad, Mitglied,
    Zeile, Ende der Aufrufklammer). Erst `_touches`, dann `_js_is_call`."""
    for start, name, spec, member, end in _js_bound_calls(sf, bindings, 0, len(sf.masked)):
        line, last = sf.line(start), sf.line(end)
        if _touches(changed, line, last) and _js_is_call(sf, start, end):
            yield start, name, spec, member, line, end


def _js_target(index: _JsIndex, rel: str, spec: str, member: str) -> tuple:
    """(Datei, Definition, Würfe) der Gegenstelle von `member` aus `spec`: Datei None, wenn
    der Import nicht aufgelöst ist; Definition None, wenn die Datei sie nicht trägt; Würfe
    (Typ, Zeile) sortiert nach Zeile."""
    drel = index.resolve(rel, spec)
    if drel is None:
        return None, None, []
    defs, default = index.defs(drel)
    item = default if member == "default" else (defs.get(member) or [None])[0]
    if item is None:
        return drel, None, []
    throws = sorted(set(_js_throws(index.file(drel), defs, item, RAISE_DEPTH, {})),
                    key=lambda r: (r[1], r[0]))
    return drel, item, throws


def _js_head(drel: str, item: _Def, member: str, throws: list) -> list:
    """Zeilen `- Gegenstelle …`, `  wirft: …` und `    throw … at …` einer Gegenstelle."""
    body = [f"- Gegenstelle {item.name or member} [{drel}:{item.line}]: {item.sig}"]
    if throws:
        body.append("  wirft: " + ", ".join(sorted({t for t, _ in throws})))
        body += [f"    throw {t} at {drel}:{n}" for t, n in throws[:RAISE_LINES_MAX]]
    return body


def _js_catches(index: _JsIndex, rel: str, sf: _SrcFile, bindings: dict, changed: list,
                unresolved: set) -> list:
    """Je geänderter `catch`-Klausel (vom Wort `catch` bis zu ihrer schließenden Klammer)
    ein Eintrag `except` mit den werfenden Gegenstellen der Aufrufe gebundener Namen im
    zugehörigen `try`-Block — wie bei Python je geänderter `except`-Klausel."""
    entries, masked = [], sf.masked
    for m in _JS_TRY_RE.finditer(masked):
        a = m.end() - 1
        b = _balanced_end(masked, a)
        c = _JS_CATCH_RE.match(masked, b + 1)
        if not c:
            continue
        line = sf.line(c.start(1))
        if not _touches(changed, line, sf.line(_balanced_end(masked, c.end() - 1))):
            continue
        found, reached = [], set()
        for start, _name, spec, member, end in _js_bound_calls(sf, bindings, a + 1, b):
            if not _js_is_call(sf, start, end):
                continue
            drel, item, throws = _js_target(index, rel, spec, member)
            if drel is None:
                unresolved.add((rel, sf.line(start), sf.col(start)))
            elif item is not None and throws and (drel, item.line) not in reached:
                reached.add((drel, item.line))
                found += _js_head(drel, item, member, throws)
        if found:
            head = "catch " + sf.oneline(c.start(2), c.end(2)) if c[2] else "catch"
            entries.append({"file": rel, "line": line, "kind": "except",
                            "lines": [f"### {rel}:{line} {head}", *found]})
    return entries


def _js_unawaited(sf: _SrcFile, start: int, end: int) -> bool:
    """Steht der Aufruf ohne `await`, ohne `return`/Pfeil davor und ohne `.then(` danach?"""
    before = sf.masked[max(0, start - 40):start]
    return not (JS_AWAITED_RE.search(before) or JS_THEN_RE.match(sf.masked, end + 1))


def _js_sites(index: _JsIndex, rel: str, sf: _SrcFile, lines: set, unresolved: set) -> list:
    """Die Stellen einer Datei: je Aufruf eines über einen relativen Import gebundenen Namens
    auf einer geänderten Zeile ein Eintrag, wenn die Gegenstelle etwas wirft (`throw`,
    transitiv bis `RAISE_DEPTH`) oder `async` ist und der Aufruf ohne `await` steht."""
    sites = _Sites(rel)
    bindings, changed = _js_bindings(sf), sorted(lines)
    sites.entries += _js_catches(index, rel, sf, bindings, changed, unresolved)
    for start, name, spec, member, line, end in _js_call_sites(sf, bindings, changed):
        drel, item, throws = _js_target(index, rel, spec, member)
        if drel is None:
            unresolved.add((rel, line, sf.col(start)))
            continue
        if item is None:
            continue
        floating = item.is_async and _js_unawaited(sf, start, end)
        if not (throws or floating):
            continue
        body = _js_head(drel, item, member, throws)
        if floating:
            body.append(ASYNC_NOTE)
        sites.add("call", line, name, sf.col(start) + 1, _call_head(name), body)
    return sites.done()


def collect_typescript(repo, rng, files, per_file=None):
    """Gegenstellen der geänderten TypeScript-/JavaScript-Zeilen (Spec 28, Sammler), per
    Text-Scanner.

    `rng` und `files` wie bei `collect_python`; gezählt nur `.ts`, `.tsx`, `.js`, `.jsx`,
    `.mjs`, `.cjs` (ohne Rücksicht auf Groß/Klein) außerhalb von `.skills/`. Der Code kommt
    aus dem Baum des ZIELS in Git und wird nie ausgeführt; Strings, Template-Literale und
    Kommentare sind ausgeblendet (`_mask_c`). Je Aufruf auf einer geänderten Zeile eines
    Namens, den `import f from './x'`, `import { f } from '../y'`, `import * as m` oder
    `const { f } = require('./z')`/`const m = require('./z')` (dann `m.f(…)`) an eine relative
    Datei binden: die Definition (`function f`, `export function f`, `const f = (…) =>`,
    `export const f = async …`, `exports.f = …`; Klassenmethoden nicht) mit Signaturzeile
    und die `throw`-Zeilen ihres Rumpfs, transitiv in der Datei bis `RAISE_DEPTH`. Die Endung
    von `./x` ergibt sich aus `JS_RESOLVE_ORDER`, dann `x/index.*`. Ist die Gegenstelle
    `async` und steht der Aufruf ohne `await` (nicht als `return f(…)`, nicht vor `.then(`),
    trägt der Eintrag die Zeile `ASYNC_NOTE`. Eine Stelle steht im Ergebnis, wenn die
    Gegenstelle etwas wirft oder dieser Fall zutrifft. Je geänderter `catch`-Klausel (vom
    Wort `catch` bis zu ihrer schließenden Klammer; die Verengung steht in TypeScript im
    Rumpf) ein Eintrag `except` mit den werfenden Gegenstellen der Aufrufe im `try`-Block,
    wie bei Python. Kein Aufruf ist `name(…) {` (Kurzdefinition einer Methode). In `.tsx`
    und `.jsx` maskiert `_mask_c` mit den JSX-Regeln (`jsx`). Nicht relative Importe (Pakete,
    `@/x`) und relative ohne Datei am ZIEL stehen nicht im Block, sind aber in `unresolved`
    gezählt; eine geänderte Datei unter `node_modules` steht mit `SKIP_NODE_MODULES` in
    `unparsed`. Rückgabe wie bei `collect_python`."""
    return _collect(repo, rng, files, _is_js, _js_index,
                    lambda index, rel: index.file(rel), _js_sites, per_file=per_file)


# Namens-Rückfall --------------------------------------------------------------------------

_NAME_HEADS = {
    "go": re.compile(r"(?m)^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]\n]*\]\s*)?\("),
    "rust": re.compile(r"\bfn\s+([A-Za-z_]\w*)\s*(?:<[^()\n]*>\s*)?\("),
    "kotlin": re.compile(r"\bfun\s+(?:<[^()\n]*>\s*)?(?:[\w.<>?]+\.)?([A-Za-z_]\w*)\s*\("),
    "swift": re.compile(r"\bfunc\s+([A-Za-z_]\w*)\s*(?:<[^()\n]*>\s*)?\("),
    # Rückgabetyp aus Wörtern, getrennt durch Leerraum oder `*`/`&` (`char *dup(`, `T& f(`),
    # dann der Name, auch qualifiziert (`Parser::parse(`); ohne Rückgabetyp nur qualifiziert
    # (Konstruktor `Foo::Foo(`, geprüft in `_name_defs`).
    "typed": re.compile(
        r"(?m)^[ \t]*(?:@\w+(?:\([^)\n]*\))?[ \t]+)*"
        r"((?:[\w<>\[\],.?:~]+(?:[ \t]+|[ \t]*[*&]+[ \t]*))*?)"
        r"((?:[A-Za-z_]\w*(?:<[^<>()\n]*>)?::)*~?([A-Za-z_]\w*))[ \t]*\("),
}
_NAME_NOT_DEFS = frozenset({"if", "for", "while", "switch", "catch", "synchronized", "using",
                            "lock", "foreach", "fixed", "return", "sizeof", "else", "new",
                            "throw", "case", "typeof", "when"})
# Nach der Parameterliste: Zusätze bis `{` oder bis zum `:` einer Initialisiererliste
# (Gruppe 1), deren Klammern `_name_init_list` balanciert überspringt.
_NAME_TYPED_TAIL = re.compile(
    r"\s*(?:(?:const|noexcept(?:\s*\([^()]*\))?|override|final|volatile|mutable|&&?"
    r"|throws\s+[\w.,\s<>]+|where\s+[^{;]+|->\s*[\w:<>,\s*&]+?)\s*)*"
    r"(?:(?<!:)(:)(?!:)|\{)")
_NAME_INIT_RE = re.compile(r"\s*(?:[\w:]|<(?:[^<>(){};]|<[^<>(){};]*>)*>)+\s*[({]")
_NAME_INIT_NEXT_RE = re.compile(r"\s*(?:\.\.\.\s*)?(,|\{)")
_NAME_NEW_RE = re.compile(r"(?<![\w$])new\s+$")
_NAME_DECL_GOES_ON = ("{", "->", ":", "where", "throws", "rethrows", "async", "=")
_NAME_CALL_RE = re.compile(
    r"(?<![\w$])(?:[A-Za-z_]\w*\s*(?:\.|->|::|\?\.|!\.)\s*)*([A-Za-z_]\w*)\s*"
    r"(?:<[^<>()\n]*>\s*)?\(")
_NAME_THROWS = {"go": (re.compile(r"\bpanic\s*\(([^)\n]*)"), "panic"),
                "rust": (re.compile(r"\bpanic!\s*\(([^)\n]*)"), "panic"),
                "swift": (re.compile(r"\b(?:throw|fatalError\s*\()\s*([\w.]*)"), "throw")}
_NAME_THROW_DEFAULT = (re.compile(r"\bthrow\s+(?:new\s+)?([\w.]*)"), "throw")


def _name_body(sf: _SrcFile, group: str, pos: int):
    """(Rumpf `(von, bis)` oder None, Ende der Signatur) hinter der Parameterliste ab `pos`:
    das erste `{` auf Klammertiefe 0, vor `;` (Deklaration) und bei Kotlin vor `=`. Bei Swift
    und Kotlin (Deklarationen ohne `;`) endet die Suche ohne Rumpf auch an einem `}` (Ende des
    Protokolls oder Interfaces) und an einem Zeilenende, nach dem die Signatur nicht
    weitergeht (`_name_goes_on`) — eine Anforderung ohne Rumpf bekommt nie den der nächsten
    Funktion."""
    masked, n, k, depth = sf.masked, len(sf.masked), pos, 0
    limit = min(n, pos + 400)
    wrapped = group in ("swift", "kotlin")
    while k < limit:
        ch = masked[k]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(depth - 1, 0)
        elif depth == 0 and (ch == ";" or (ch == "=" and group == "kotlin")):
            return None, k
        elif depth == 0 and ch == "{":
            return (k, _balanced_end(masked, k)), k
        elif wrapped and depth == 0 and (
                ch == "}" or (ch == "\n" and not _name_goes_on(masked, k))):
            return None, k
        k += 1
    return None, pos


def _name_goes_on(masked: str, k: int) -> bool:
    """Geht die Signatur über das Zeilenende bei `k` weiter? Ja, wenn die Zeile mit `,`, `:`,
    `(`, `->` oder dem Wort `where` endet oder die nächste Zeile mit `_NAME_DECL_GOES_ON`
    beginnt (`{` auf eigener Zeile, `-> T`, `where`, `throws` …)."""
    j = k - 1
    while j >= 0 and masked[j] in " \t\r":
        j -= 1
    if j >= 0 and (masked[j] in ",:(" or (j >= 1 and masked.startswith("->", j - 1))):
        return True
    if re.search(r"(?<!\w)where$", masked[max(0, j - 5):j + 1]):
        return True
    j = k + 1
    while j < len(masked) and masked[j] in " \t\r\n":
        j += 1
    return any(masked.startswith(word, j) and (
        not word[-1].isalpha() or not masked[j + len(word):j + len(word) + 1].isalnum())
        for word in _NAME_DECL_GOES_ON)


def _name_init_list(masked: str, k: int):
    """Position des `{` hinter einer Initialisiererliste ab `k` (hinter ihrem `:`): je
    Initialisierer Name und eine balanciert übersprungene `(…)`/`{…}`, getrennt durch `,`;
    None, wenn die Form nicht passt."""
    while True:
        init = _NAME_INIT_RE.match(masked, k)
        if not init:
            return None
        nxt = _NAME_INIT_NEXT_RE.match(masked, _balanced_end(masked, init.end() - 1) + 1)
        if not nxt:
            return None
        if nxt[1] == "{":
            return nxt.end() - 1
        k = nxt.end()


def _name_defs(sf: _SrcFile, group: str) -> list:
    """Die Definitionen einer Datei nach der einfachen Form ihrer Sprache: `_Def` mit Namen."""
    found = []
    for m in _NAME_HEADS[group].finditer(sf.masked):
        name = m[3] if group == "typed" else m[1]
        at = m.start(3) if group == "typed" else m.start(1)
        if name in _NAME_NOT_DEFS:
            continue
        if group == "typed":
            words = re.sub(r"[*&]", " ", m[1]).split()
            if (words[-1] in _NAME_NOT_DEFS or words[-1] in ":,") if words else (
                    "::" not in m[2]):
                continue                     # `f(…)` am Zeilenanfang, `return f(…)`, `: a(x)`
        end = _balanced_end(sf.masked, m.end() - 1)
        if group == "typed":
            tail = _NAME_TYPED_TAIL.match(sf.masked, end + 1)
            brace = tail and (_name_init_list(sf.masked, tail.end()) if tail[1]
                              else tail.end() - 1)
            if brace is None:
                continue
            body, sig_end = (brace, _balanced_end(sf.masked, brace)), brace
        else:
            body, sig_end = _name_body(sf, group, end + 1)
        start = (m.start(1) if m[1] else m.start(2)) if group == "typed" else m.start()
        sig = sf.oneline(start, sig_end if body else end + 1)[:DOC_CHARS]
        found.append(_Def(name, sf.line(at), sig, False, body, at))
    return found


class _NameIndex:
    """Definitionen der Dateien mit `NAME_SUFFIXES` am ZIEL, bei Bedarf gelesen: `sources`
    (Pfad → Bytes), `groups` (Pfad → Form der Sprache), `unreadable` und `links` wie bei
    `_JsIndex`. Maskiert (`_mask_c`) und nach Definitionen durchsucht wird eine Datei erst,
    wenn sie gesammelt wird (`file`) oder ihr roher Text einen gesuchten Namen als Wort
    enthält (`prepare`, `defs_of`) — ein großer Fremdcode-Ordner ohne diese Namen wird nie
    maskiert und hält keine Maske im Speicher. `def_at` (Pfad → Positionen der Namen der
    Definitionen) gilt für maskierte Dateien."""

    def __init__(self, sources: dict, skipped: dict | None = None,
                 links: dict | None = None) -> None:
        self.sources: dict[str, bytes] = sources
        self.unreadable: dict[str, str] = dict(skipped or {})
        self.links: dict[str, str | None] = dict(links or {})
        self.groups = {rel: NAME_LANGS[PurePosixPath(rel).suffix.lower()] for rel in sources}
        self.def_at: dict[str, set] = {}
        self._files: dict[str, _SrcFile] = {}
        self._defs: dict[str, list] = {}
        self._searched: set = set()

    not_indexed = _JsIndex.not_indexed

    def file(self, rel: str):
        """Die Datei maskiert, ihre Definitionen im Index; None außerhalb von `sources`."""
        if rel not in self.sources:
            return None
        if rel not in self._files:
            sf = self._files[rel] = _SrcFile(self.sources[rel], False)
            self.def_at[rel] = set()
            for item in _name_defs(sf, self.groups[rel]):
                self._defs.setdefault(item.name, []).append((rel, item))
                self.def_at[rel].add(item.pos)
        return self._files[rel]

    def prepare(self, names) -> None:
        """Jede Datei, deren roher Text einen der Namen als Wort enthält, in den Index
        (`file`) — danach kennt `defs_of` alle Definitionen dieser Namen im Repo."""
        new = sorted(set(names) - self._searched)
        if not new:
            return
        word = re.compile(rb"(?<![\w$])(?:" + b"|".join(re.escape(x.encode()) for x in new)
                          + rb")(?![\w$])")
        for rel in sorted(self.sources):
            if rel not in self._files and word.search(self.sources[rel]):
                self.file(rel)
        self._searched.update(new)

    def defs_of(self, name: str) -> list:
        """Alle Definitionen des Namens im Repo: [(Pfad, `_Def`)] nach Pfad und Position."""
        self.prepare([name])
        return sorted(self._defs.get(name, []), key=lambda d: (d[0], d[1].pos))

    def masked(self) -> set:
        """Pfade der bisher maskierten Dateien."""
        return set(self._files)


@functools.lru_cache(maxsize=INDEX_CACHE_SIZE)
def _name_index(repo: Path, target: str) -> _NameIndex:
    """Index der Definitionen für den Namens-Rückfall am ZIEL, je (Repo, SHA) einmal gebaut."""
    links: dict = {}
    sources, skipped = _tree_sources(repo, target, _is_named, links)
    return _NameIndex(sources, skipped, links)


def _is_named(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in NAME_SUFFIXES


def _name_throws(index: _NameIndex, drel: str, item: _Def) -> list:
    """(Ausdruck, Zeile, `throw` oder `panic`) der Rumpfzeilen von `item`, ohne Doppelte."""
    if item.body is None:
        return []
    sf = index.file(drel)
    regex, verb = _NAME_THROWS.get(index.groups[drel], _NAME_THROW_DEFAULT)
    out = []
    for m in regex.finditer(sf.masked, *item.body):
        raw = sf.oneline(m.start(1), m.end(1)) if m.end(1) > m.start(1) else "?"
        out.append((raw[:THROW_TYPE_CHARS] or "?", sf.line(m.start()), verb))
    return out


def _closes_on_line(masked: str, pos: int) -> bool:
    """Schließt die Klammer bei `pos` noch auf ihrer Zeile? Billig: nur bis zum Zeilenende."""
    stop = masked.find("\n", pos)
    depth = 0
    for ch in masked[pos:len(masked) if stop < 0 else stop]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return True
    return False


def _name_sites(index: _NameIndex, rel: str, sf: _SrcFile, lines: set, unresolved: set) -> list:
    """Die Stellen einer Datei: je Aufruf auf einer geänderten Zeile, dessen Name im Repo
    genau eine Definition hat, ein Eintrag mit `UNIQUE_NAME_MARK`, wenn ihr Rumpf `throw` oder
    `panic` enthält; zwei oder mehr Definitionen desselben Namens: gezählt. Billige Filter
    zuerst: ein Treffer hinter der letzten geänderten Zeile fällt weg, einer auf einer
    geänderten Zeile zählt ohne Klammersuche; `_balanced_end` läuft nur für einen
    mehrzeiligen Aufruf, dessen Name eine Definition hat."""
    sites = _Sites(rel)
    changed, hits, wide = sorted(lines), [], []
    for m in _NAME_CALL_RE.finditer(sf.masked):
        if m.start(1) in index.def_at[rel]:
            continue
        line = sf.line(m.start(1))
        if not changed or line > changed[-1]:
            continue                         # beginnt hinter der letzten geänderten Zeile
        if _NAME_NEW_RE.search(sf.masked, max(0, m.start() - _JS_DEF_WINDOW), m.start()):
            continue                         # `new X(`: Konstruktor, Fenster vor dem Treffer
        if line in lines:
            hits.append((m, line))
        elif not _closes_on_line(sf.masked, m.end() - 1):
            wide.append((m, line))           # mehrzeilig: erreicht vielleicht eine Änderung
    index.prepare(m[1] for m, _line in hits + wide)
    hits += [(m, line) for m, line in wide if index.defs_of(m[1]) and _touches(
        changed, line, sf.line(_balanced_end(sf.masked, m.end() - 1)))]
    hits.sort(key=lambda hit: hit[0].start())
    for m, line in hits:
        name = m[1]
        defs = index.defs_of(name)
        if not defs:
            continue
        if len(defs) > 1:
            unresolved.add((rel, line, sf.col(m.start(1))))
            continue
        drel, item = defs[0]
        throws = sorted(set(_name_throws(index, drel, item)), key=lambda r: (r[1], r[0]))
        if not throws:
            continue
        body = [f"- Gegenstelle {name} [{drel}:{item.line}]: {item.sig} {UNIQUE_NAME_MARK}",
                "  wirft: " + ", ".join(sorted({t for t, _n, _v in throws}))]
        body += [f"    {v} {t} at {drel}:{n}" for t, n, v in throws[:RAISE_LINES_MAX]]
        sites.add("call", line, name, sf.col(m.start(1)) + 1, _call_head(name), body)
    return sites.done()


def collect_by_name(repo, rng, files, per_file=None):
    """Namens-Rückfall für Sprachen ohne eigenen Sammler (Spec 28, Sammler): Java, C#, Go,
    Rust, C, C++, Kotlin und Swift (`NAME_SUFFIXES`).

    `rng` und `files` wie bei `collect_python`; der Code kommt aus dem Baum des ZIELS in Git
    und wird nie ausgeführt. Je Aufruf auf einer geänderten Zeile, dessen Name im Repo genau
    einmal definiert ist (`func Name(` für Go, `fn name(` für Rust, `fun`/`func` für Kotlin
    und Swift, Rückgabetyp plus `Name(…) {` für Java, C#, C und C++; auch über Dateien und
    Sprachen hinweg), die Definition mit Signaturzeile, der Marke `UNIQUE_NAME_MARK` und den
    `throw`-/`panic`-Zeilen ihres Rumpfs — im Block, wenn es solche gibt. Zwei oder mehr
    gleichnamige Definitionen: nicht aufgelöst, gezählt. Keine Importe, Überladungen oder
    Besitz. C/C++ auch `int Parser::parse(…) {`, `Foo::Foo(…) : a(x) {`, Zeiger- und
    Referenz-Rückgaben (`char *dup(`, `T& f(`) und `const`/`noexcept(…)`/`override`/`-> T`
    vor `{`; der Name ist der letzte Teil nach `::`. Swift und Kotlin: eine Deklaration ohne
    Rumpf (Protokoll, Interface, `abstract`) hat keinen (`_name_body`). Maskiert werden nur
    die gesammelten Dateien und die, deren roher Text einen gesuchten Namen enthält
    (`_NameIndex`). Rückgabe wie bei `collect_python`."""
    return _collect(repo, rng, files, _is_named, _name_index,
                    lambda index, rel: index.file(rel), _name_sites, per_file=per_file)


class _Collector(NamedTuple):
    """Ein Sammler der Gegenstellen: Sprache (für den Hinweis am Paketende), Endungen (klein),
    Sammelfunktion `(repo, rng, files, per_file=None) -> Collected` (`per_file` wie bei
    `_collect`), Index am ZIEL `(repo, ziel)` mit `not_indexed()` und `on_demand`: liest der
    Index Dateien erst beim Sammeln (Delphi scannt Units bei Bedarf), hängt `not_indexed()`
    davon ab, welche Dateien gesammelt wurden."""
    language: str
    suffixes: frozenset
    collect: object
    index: object
    on_demand: bool = False

    def accepts(self, path: str) -> bool:
        return PurePosixPath(path).suffix.lower() in self.suffixes


COLLECTORS = (_Collector("Python", PYTHON_SUFFIXES, collect_python, _python_index),
              _Collector("Delphi", DELPHI_SUFFIXES, collect_delphi, _delphi_index, True),
              _Collector("TypeScript", JS_SUFFIXES, collect_typescript, _js_index),
              _Collector("Namenssuche", NAME_SUFFIXES, collect_by_name, _name_index))
COUNTERPART_SUFFIXES = frozenset().union(*(c.suffixes for c in COLLECTORS))  # mit Sammler


def _collect_all(repo, rng, files, per_file=None) -> Collected:
    """Die Gegenstellen aller Sammler (`COLLECTORS`) über dieselbe Dateiliste: jeder
    ignoriert fremde Endungen. Einträge zusammen nach Datei, Zeile, Art; `unresolved`
    addiert, `unparsed` vereinigt. Für `write_counterparts` und die Datei-Schlüssel;
    `per_file` (Dict) bekommt je Datei mit Sammler ihren Anteil (`_collect`)."""
    return _joined([c.collect(repo, rng, files, per_file=per_file) for c in COLLECTORS])


def _joined(results) -> Collected:
    """Die `Collected` mehrerer Sammler (je über eigene Dateien) als eines: Einträge nach
    `_entry_order`, `unresolved` addiert, `unparsed` vereinigt."""
    return Collected(sorted((e for r in results for e in r.entries), key=_entry_order),
                     sum(r.unresolved for r in results),
                     sorted(pair for r in results for pair in r.unparsed))


def _file_line(path: str, unreadable: dict) -> str:
    """Zeile der Dateiliste: eine Datei ohne Sammler oder ohne lesbaren Stand mit Hinweis."""
    if not _has_collector(path):
        return f"- `{path}` — {NO_COLLECTOR}\n"
    if unreadable.get(path) == SKIP_NODE_MODULES:
        return f"- `{path}` — {SKIP_NODE_MODULES}\n"
    if path in unreadable and _branch_lines(unreadable[path]) is not None:
        return f"- `{path}` — {unreadable[path]}, dort keine Gegenstellen gesammelt\n"
    if path in unreadable:
        return f"- `{path}` — Datei am ZIEL nicht lesbar: {unreadable[path]}\n"
    return f"- `{path}`\n"


def _branch_lines(reason: str):
    """Zahl der Zeilen eines Grunds `<n> SKIP_BRANCH (…)` (Datei gelesen, diese Zeilen nicht),
    None bei einem anderen Grund."""
    match = _BRANCH_REASON.fullmatch(reason)
    return int(match.group(1)) if match else None


def _packet_extras(packet) -> tuple[dict, str, str | None]:
    """Die optionalen Schlüssel eines Pakets für `render_block`, geprüft: (Pfad → Grund aus
    `unreadable`, `notes` als Text fürs Ende, `intro` oder None). Falsche Form: KitError."""
    pairs = packet.get("unreadable") or []
    if not isinstance(pairs, (list, tuple)):
        raise KitError(f"unreadable muss eine Liste von Paaren (datei, grund) sein, "
                       f"nicht {pairs!r}")
    unreadable = {}
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not isinstance(pair[1], str):
            raise KitError(f"unreadable: Paar (datei, grund) erwartet, nicht {pair!r}")
        unreadable[str(pair[0])] = pair[1]
    notes = packet.get("notes") or []
    if not isinstance(notes, (list, tuple)) or not all(isinstance(n, str) for n in notes):
        raise KitError(f"notes muss eine Liste von Texten sein, nicht {notes!r}")
    intro = packet.get("intro")
    if intro is not None and not isinstance(intro, str):
        raise KitError(f"intro muss ein Text sein, nicht {intro!r}")
    _check_spans(packet)
    return unreadable, "".join(f"\n{note}\n" for note in notes), intro


def _check_spans(packet) -> None:
    """`spans` eines Pakets für `render_block`, geprüft wie in `_read_plan` (`_spans_valid`):
    fehlt es, ist es leer; null oder eine falsche Form: KitError."""
    spans = packet.get("spans", [])
    if not _spans_valid(spans, [str(f) for f in packet.get("files") or []]):
        raise KitError(f"spans muss eine Liste von Objekten mit file (Datei des Pakets) und "
                       f"lines [von, bis] sein, nicht {spans!r}")


def _render(packet, entries, unresolved, cap) -> tuple[str, int]:
    """`render_block` mit der Zahl der Stellen, die im Block stehen — dieselben vier
    Parameter, alles Weitere aus den optionalen Schlüsseln des Pakets."""
    cap = BLOCK_MAX_CHARS if cap is None else cap
    if not isinstance(cap, int) or isinstance(cap, bool) or cap < 1:
        raise KitError(f"cap muss eine positive Zahl sein, nicht {cap!r}")
    if not isinstance(unresolved, int) or isinstance(unresolved, bool) or unresolved < 0:
        raise KitError(f"unresolved muss eine Zahl ≥ 0 sein, nicht {unresolved!r}")
    unreadable, notes, intro = _packet_extras(packet)
    spans = _packet_spans(packet)
    for e in entries if spans else ():
        if not (isinstance(e, dict) and isinstance(e.get("file"), (str, PurePath))
                and _is_count(e.get("line"))):
            raise KitError(f"Eintrag eines Spannen-Pakets braucht file (Text) und line (Zahl), "
                           f"nicht {e!r}")
    entries = _span_entries(entries, spans)
    files = [str(f) for f in packet.get("files") or []]  # einmal als Text, für Zeilen und Zahl
    rng = packet.get("range")
    shown_spans = _spans_text(packet)
    title = (f"# Paket {packet.get('id')}\n\n"
             + (f"Bereich: `{rng}`" if rng else "Bereich: noch nicht gebaut")
             + (f"\n\nSpanne: `{shown_spans}`" if shown_spans else "")
             + f"\n\nDateien ({len(files)}):\n")
    total = len(entries)
    if intro is None:
        intro = (f"\n## Gegenstellen\n\n{total} Stelle(n) nach der Sammelregel, mechanisch "
                 f"gesammelt (ohne Auswahl nach Verdacht); {unresolved} nicht aufgelöst (ohne "
                 "Importbezug und mehrdeutig: nichts statt Raten).\n")
        branch = [_branch_lines(unreadable[f]) for f in files
                  if f in unreadable and unreadable[f] != SKIP_NODE_MODULES]
        mine = branch.count(None)
        if mine:
            intro += (f"{mine} Paketdatei(en) am ZIEL nicht lesbar (übersprungen, in der "
                      "Dateiliste genannt).\n")
        skipped = sum(n for n in branch if n is not None)
        if skipped:
            intro += f"{skipped} {SKIP_BRANCH} in Paketdateien (in der Dateiliste genannt).\n"
    else:
        intro = "\n" + intro
    rows = [_file_line(f, unreadable) for f in files]
    blocks = ["\n" + "\n".join(e["lines"]) + "\n" for e in entries]
    fixed = len(title) + len(intro) + len(notes)
    rows_size, blocks_size = sum(map(len, rows)), sum(map(len, blocks))
    if fixed + rows_size + blocks_size <= cap:
        return title + "".join(rows) + intro + "".join(blocks) + notes, total

    def more_files(omitted: int) -> str:
        return f"- … und {omitted} weitere Datei(en) (gekappt)\n"

    def notice(omitted: int) -> str:
        return (f"\n(gekappt: {omitted} von {total} Stellen nicht im Block — Grenze {cap} "
                "Zeichen je Paket)\n")

    budget = cap - fixed - len(more_files(len(files))) - len(notice(total))
    if budget < 0:
        raise KitError(f"cap {cap} zu klein für Kopf und Kappungshinweis des Blocks")
    # Die Dateiliste bekommt höchstens die Hälfte, außer die Stellen brauchen weniger.
    row_budget = max(budget // 2, budget - blocks_size)
    listed, size = 0, 0
    for row in rows:
        if size + len(row) > row_budget:
            break
        size += len(row)
        listed += 1
    left, shown = budget - size, 0
    for block in blocks:
        if len(block) > left:
            break
        left -= len(block)
        shown += 1
    text = title + "".join(rows[:listed])
    text += more_files(len(files) - listed) if listed < len(files) else ""
    text += intro + "".join(blocks[:shown])
    text += notice(total - shown) if shown < total else ""
    return text + notes, shown


def render_block(packet, entries, unresolved, cap):
    """Paketblock in Markdown: Kopf (Paket, Bereich, Dateien; eine Datei ohne Sammler mit
    „Gegenstellen nicht gesammelt (Sprache)") und Abschnitt `## Gegenstellen` mit der Zahl
    der Stellen und der nicht aufgelösten, dann je Stelle ihre `lines` (Format bei
    `Collected`) in der gegebenen Reihenfolge. Für jede Sprache dasselbe.

    `cap` (None = `BLOCK_MAX_CHARS`) begrenzt den ganzen Block in Zeichen. Passt er nicht,
    stehen von der Dateiliste (höchstens die Hälfte, außer die Stellen brauchen weniger) und
    von den Stellen die ersten, die passen, mit `- … und <n> weitere Datei(en) (gekappt)`
    und `(gekappt: <weggelassen> von <alle> Stellen nicht im Block — …)` — nie still. Ein
    `cap`, in den nicht einmal Überschriften und Hinweise passen, ist ein KitError. Die
    Kopfzeile des Artefakts (E3) setzt `write_counterparts` davor und zieht sie vom `cap`
    ab.

    Trägt das Paket `spans` (Spec 28), nennt der Kopf die Spanne, und der Block nimmt nur die
    Einträge, deren Aufrufstelle in der Spanne ihrer Datei liegt (`_span_entries`, derselbe
    Filter wie `_stored_found` mit Spannen; eine Datei ohne Spanne zählt ganz) — gezeigt und
    gezählt wird nur die Spanne. `unresolved` ist eine Zahl und gilt, wie übergeben, schon der
    Spanne (`_stored_found` filtert die nicht aufgelösten Stellen).

    Neben `id`, `range` und `files` liest der Block optionale Schlüssel des Pakets — jeder
    Sammler (Python, Delphi) erreicht alles, was ein Block zeigen kann, über diese vier
    Parameter; eine falsche Form ist ein KitError:

    - `unreadable`: Liste von Paaren `(datei, grund)` (Tupel oder JSON-Listen, etwa
      `Collected.unparsed`) — die Datei steht in der Dateiliste mit „Datei am ZIEL nicht
      lesbar: <grund>", die Zahl der betroffenen Paketdateien unter `## Gegenstellen`; ein
      Grund `<n> SKIP_BRANCH (<zeilen>)` (Datei gelesen, diese Zeilen nicht) steht als
      „<grund>, dort keine Gegenstellen gesammelt", die Summe der Zeilen unter
      `## Gegenstellen`.
    - `notes`: Liste von Texten, je einer als eigener Absatz am Ende des Blocks (etwa die
      Zahl der nicht lesbaren Dateien außerhalb des Pakets).
    - `intro`: Text, der den Anfang des Abschnitts ab `## Gegenstellen` samt Zählzeilen
      ersetzt (etwa „Gegenstellen nicht gesammelt (Fokus quality).").
    - `spans`: Liste von Objekten `{"file", "lines": [von, bis]}` (`file` eine Datei des
      Pakets, 1 ≤ von ≤ bis) — der Kopf nennt sie als `Spanne:`. Jeder Eintrag braucht dann
      `file` (Text) und `line` (Zahl), sonst KitError.

    Dateien und die Pfade in `unreadable` zählen als Text (`str`), auch als `Path`. Kopf,
    Hinweise und `notes` zählen gegen `cap` und werden nie gekappt.
    `write_counterparts` rendert über denselben Weg mit diesen Schlüsseln."""
    return _render(packet, entries, unresolved, cap)[0]


COLLECTED_NAME = "counterparts.json"   # Gegenstellen je Datei im Laufordner (Spec 28, E3)
COLLECTED_EMPTY = {"entries": [], "unresolved": [], "unparsed": None}   # Datei ohne Sammler


def _collected_payload(repo: Path, span: Span, focus: str, files, per_file: dict) -> dict:
    """Inhalt des Gegenstellen-Speichers für `store_collected`: der Fingerabdruck (`target`,
    `base`, `focus`, die Dateiliste als Schlüssel von `files`), je Datei ihr Anteil aus
    `per_file` (`_collect`; eine Datei ohne Sammler mit `COLLECTED_EMPTY`) und `not_indexed`:
    je Sprache mit eigenen Dateien die nicht durchsuchten Dateien am ZIEL als Liste von Paaren
    `[pfad, grund]` (ein Pfad, der kein UTF-8 ist, escapt wie in `not_reviewed`; eine Liste,
    damit die Zahl auch dann stimmt) — nach dem Sammeln gelesen, denn Delphi scannt Units erst
    bei Bedarf. Bei einem Sammler mit `on_demand` ist die Liste also ein Stand aller Dateien
    des Plans und gilt für die Pakete nur, solange sie alle diese Dateien tragen; nach
    `--since` sammelt `write_counterparts` diese Sprache deshalb live."""
    files = sorted({str(f) for f in files})
    not_indexed = {}
    for collector in COLLECTORS:
        if any(collector.accepts(path) for path in files):
            missing = collector.index(repo, span.target).not_indexed()
            not_indexed[collector.language] = [
                [path if _is_utf8(path) else _escaped(path), reason]
                for path, reason in sorted(missing.items())]
    return {"target": span.target, "base": span.base, "focus": focus,
            "files": {path: per_file.get(path, COLLECTED_EMPTY) for path in files},
            "not_indexed": not_indexed}


def store_collected(run_path, collected):
    """Die Gegenstellen eines Plans je Datei im Laufordner ablegen: `<lauf>/counterparts.json`
    über `write_json` (`_meta` mit `generated` und `run`). `collected` wie
    `_collected_payload` ihn liefert (ein mitgegebenes `_meta` wird ersetzt). Rückgabe: das
    geschriebene Objekt."""
    directory = Path(run_path)
    run_id = _check_run_id(directory.name)
    payload = {key: value for key, value in collected.items() if key != "_meta"}
    meta = {"generated": f"{SCRIPT_CMD} plan (Gegenstellen je Datei)", "run": run_id}
    return write_json(directory / COLLECTED_NAME, meta, payload)


def _is_count(value) -> bool:
    """Eine ganze Zahl ≥ 0 aus JSON (kein bool)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_entry(entry) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("file"), str)
            and _is_count(entry.get("line")) and isinstance(entry.get("kind"), str)
            and isinstance(entry.get("lines"), list)
            and all(isinstance(line, str) for line in entry["lines"]))


def _is_site(item) -> bool:
    """Eine nicht aufgelöste Stelle `[datei, zeile, spalte]` wie `_collect` sie ablegt."""
    return (isinstance(item, list) and len(item) == 3 and isinstance(item[0], str)
            and _is_count(item[1]) and _is_count(item[2]))


def _is_record(record) -> bool:
    return (isinstance(record, dict) and isinstance(record.get("entries"), list)
            and all(_is_entry(e) for e in record["entries"])
            and isinstance(record.get("unresolved"), list)
            and all(_is_site(item) for item in record["unresolved"])
            and (record.get("unparsed") is None or isinstance(record["unparsed"], str)))


def load_collected(run_path):
    """Den Gegenstellen-Speicher des Laufs lesen (`store_collected`); None, wenn er fehlt,
    nicht lesbar ist, ein anderes `_meta.schema` als `SCHEMA_VERSION` trägt oder nicht die
    Form hat (jedes Feld geprüft, bis zu den Elementen von `unresolved`) — dann sammelt
    `write_counterparts` selbst. Ob er zum Plan passt, prüft `_collected_matches`. Nicht
    lesbar ist auch eine Eingabe, an der `json.loads` mit `RecursionError` (zu tief
    verschachtelt) oder `MemoryError` scheitert; ein Programmierfehler (etwa TypeError) bleibt
    sichtbar."""
    try:
        data = json.loads((Path(run_path) / COLLECTED_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError, MemoryError):
        return None
    if not (isinstance(data, dict) and isinstance(data.get("_meta"), dict)
            and data["_meta"].get("skill") == SKILL_NAME
            and _is_count(data["_meta"].get("schema"))
            and data["_meta"]["schema"] == SCHEMA_VERSION
            and all(isinstance(data.get(key), str) for key in ("target", "base", "focus"))
            and isinstance(data.get("files"), dict)
            and all(_is_record(r) for r in data["files"].values())
            and isinstance(data.get("not_indexed"), dict)
            and all(isinstance(pairs, list) and all(
                isinstance(pair, list) and len(pair) == 2
                and all(isinstance(x, str) for x in pair) for pair in pairs)
                for pairs in data["not_indexed"].values())):
        return None
    return data


def _collected_matches(plan: dict, stored) -> bool:
    """Passt der Speicher zum Plan? Ziel, Basis und Fokus gleich, die Dateiliste die des Plans
    (`file_keys`; auch nach `--since`, das nur die Pakete umpackt), jede Paketdatei darin und
    für jede Sprache mit Dateien darin `not_indexed`."""
    if stored is None:
        return False
    if (stored["target"], stored["base"], stored["focus"]) != (
            plan["target"], plan["base"], plan.get("focus")):
        return False
    files = set(stored["files"])
    keyed = plan.get("file_keys")
    if isinstance(keyed, dict) and files != set(keyed):
        return False
    if not all(str(f) in files for packet in plan["packets"] for f in packet["files"]):
        return False
    return all(collector.language in stored["not_indexed"] for collector in COLLECTORS
               if any(collector.accepts(path) for path in files))


def _live_collectors(plan: dict, stored: dict) -> tuple:
    """Die Sammler mit `on_demand`, die trotz passendem Speicher live sammeln: Der Speicher
    trägt eigene Dateien, die in keinem Paket stehen (nach `--since` übernommen). Ihr
    `not_indexed` im Speicher enthält dann, was erst das Sammeln dieser Dateien gelesen hat,
    und der Hinweis eines Pakets wiche vom Live-Weg ab."""
    covered = {str(f) for packet in plan["packets"] for f in packet["files"]}
    outside = [path for path in stored["files"] if path not in covered]
    return tuple(c for c in COLLECTORS
                 if c.on_demand and any(c.accepts(path) for path in outside))


def _stored_found(stored: dict, files, spans=None) -> Collected:
    """`Collected` der Paketdateien aus dem Speicher — dasselbe, was `_collect_all` über die
    Paketdateien sammelte: Einträge nach Datei, Zeile, Art; nicht aufgelöste Stellen als
    Vereinigung; nicht lesbare Dateien mit Grund. Mit `spans` (`_packet_spans`) nur die
    Einträge und nicht aufgelösten Stellen, deren Aufrufstelle in der Spanne ihrer Datei
    liegt (`_in_spans`). Eine Datei ohne Eintrag im Speicher zählt wie eine ohne Sammler."""
    spans = spans or {}
    records = [(str(f), stored["files"].get(str(f), COLLECTED_EMPTY)) for f in files]
    entries = sorted(_span_entries([e for _f, r in records for e in r["entries"]], spans),
                     key=_entry_order)
    unresolved = {tuple(item) for _f, r in records for item in r["unresolved"]
                  if _in_spans(spans, item[0], item[1])}
    unparsed = sorted((f, r["unparsed"]) for f, r in records if r["unparsed"] is not None)
    return Collected(entries, len(unresolved), unparsed)


BRIEF_HEADINGS = {"bugs": "## Fassung 1", "quality": "## Fassung 2",
                  "security": "## Fokus `security`"}
# Bei Fokus security nur dieser Unterabschnitt: der Auftrag an den Reviewer, ohne die
# Entscheidungshilfe für den Hauptagenten (origin/HEAD, Fall-Tabelle, --tool) davor.
BRIEF_SECURITY_TASK = "### Auftrag an den Reviewer"
BRIEF_LINK_RE = re.compile(r"\[([^\]]+)\]\(#[^)]*\)")     # Verweis auf einen Anker der Referenz
REFERENCES_DIR = Path(__file__).parent.parent / "references"
HTML_HEAD_RE = re.compile(r"\A\s*(?:<!--.*?-->\s*)+", re.DOTALL)   # Kopfzeile(n) einer Referenz
# Zeile direkt nach der Kopfzeile von packets/<id>.prompt.md: wer nur den Anfang liest, erfährt,
# wo Rückgabeformat und Marke stehen, sieht die Marke aber nicht — sie steht nur in der letzten
# Zeile `Paket-Marke: <marke>`, damit sie erst nach vollständigem Lesen sichtbar ist.
PROMPT_MARKER_HINT = ("Rückgabeformat und Paket-Marke stehen am Ende dieser Datei; lies sie bis "
                      "zur letzten Zeile.")
PROMPT_WARN_CHARS = 40000   # darüber nennt counterparts die Größe der prompt.md (kein Abbruch)
# Was `plan` bei Fokus security als Review nennt: dort läuft kein /code-review mit Stufe.
SECURITY_REVIEWS = "/security-review oder Review im Hauptkontext"


def _review_level(plan: dict) -> str | None:
    """Die Stufe für `/code-review <stufe>` (`plan_level`); None bei Fokus security, wo
    `/security-review` oder ein Review im Hauptkontext ohne Stufe läuft."""
    return None if plan.get("focus") == "security" else plan_level(plan)


def _check_packet_id(packet_id) -> str:
    """`packet_id`, wenn sie eine Paket-ID ist (Text nach `PACKET_ID_RE`), sonst ein KitError."""
    if not isinstance(packet_id, str) or not PACKET_ID_RE.fullmatch(packet_id):
        raise KitError(f"keine Paket-ID: {packet_id!r}")
    return packet_id


def _packet_header(run_id: str, pid: str, counterparts: int | None = None) -> str:
    """Die Kopfzeile von `packets/<id>.md` und `packets/<id>.prompt.md`, mit Zeilenende. Mit
    `counterparts` (nur `packets/<id>.md`, nicht bei Fokus quality) endet sie auf
    `| counterparts: <n> -->` (`BLOCK_COUNT_FIELD`): die Zahl der Gegenstellen des Pakets,
    maschinenlesbar für `_block_count`."""
    count = "" if counterparts is None else f" | {BLOCK_COUNT_FIELD}: {counterparts}"
    return (f"<!-- skill: {SKILL_NAME} | schema: {SCHEMA_VERSION} | generated: "
            f"{SCRIPT_CMD} counterparts --run {run_id} | packet: {pid}{count} -->\n")


def packet_marker(packet_id) -> str:
    """Neue Marke eines Pakets: `dr-<paket>-<MARKER_HEX Hexzeichen>` (`secrets.token_hex`).
    Eine Auskunft, kein Beleg: Sie zeigt nur, dass der Schreiber des Ergebnisses
    `packets/<id>.prompt.md` kennt."""
    _check_packet_id(packet_id)
    return f"dr-{packet_id}-{secrets.token_hex(MARKER_HEX // 2)}"


def _ensure_markers(repo: Path, run_id: str) -> dict:
    """Jedem Paket des Plans eine Marke geben, das noch keine hat (vorhandene bleiben), unter
    der Sperre des Plans. Rückgabe: der Plan, wie er danach auf der Platte steht."""
    with _plan_lock(run_dir(repo, run_id), run_id):
        path, plan = _load_plan(repo, run_id)
        fresh = [p for p in plan["packets"] if not p.get("marker")]
        for packet in fresh:
            packet["marker"] = packet_marker(packet["id"])
        return _write_plan(path, plan) if fresh else plan


def _reference_text(name: str) -> str:
    """Inhalt von `references/<name>` neben dem Skript; fehlt die Datei, ein KitError."""
    path = REFERENCES_DIR / name
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise KitError(f"Referenz fehlt: {path} nicht lesbar ({exc})") from None


def _brief_text(focus: str) -> str:
    """Der Auftragstext für `focus` aus `references/review-brief.md` (neben dem Skript, nicht
    hier dupliziert): bei `bugs` Fassung 1, bei `quality` Fassung 2, bei `security` der
    Unterabschnitt `BRIEF_SECURITY_TASK` des Abschnitts „Fokus security" — jeweils der
    zitierte Auftrag ohne den Platzhalter für den Block; die Entscheidungshilfe für den
    Hauptagenten bleibt draußen. Verweise auf Anker der Referenz fallen auf ihren Text. Fehlt
    die Datei oder der Abschnitt, ein KitError."""
    path = REFERENCES_DIR / "review-brief.md"
    heading = BRIEF_HEADINGS.get(focus, BRIEF_HEADINGS["bugs"])
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise KitError(f"Auftragstext fehlt: {path} nicht lesbar ({exc})") from None
    start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
    if start is None:
        raise KitError(f"Auftragstext fehlt: Abschnitt {heading!r} nicht in {path}")
    body = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        body.append(line)
    if focus == "security":
        sub = next((i for i, line in enumerate(body) if line.startswith(BRIEF_SECURITY_TASK)),
                   None)
        if sub is None:
            raise KitError(f"Auftragstext fehlt: {BRIEF_SECURITY_TASK!r} nicht unter {heading!r} "
                           f"in {path}")
        rest = body[sub + 1:]
        end = next((i for i, line in enumerate(rest) if line.startswith("#")), len(rest))
        body = rest[:end]
    quoted = [line[2:] if line.startswith("> ") else line[1:]
              for line in body if line.startswith(">")]
    if "Paketblock:" in quoted:
        quoted = quoted[:quoted.index("Paketblock:")]
    text = BRIEF_LINK_RE.sub(r"\1", "\n".join(quoted)).strip()
    if not text:
        raise KitError(f"Auftragstext fehlt: Abschnitt {heading!r} in {path} ist leer")
    return text


def _soll_text(repo: Path, plan: dict):
    """Das Soll eines Plans im Profil `checkpoint` (Inhalt der Datei aus `--soll-file`,
    `_meta.soll_file`, relativ zum Repo oder absolut), sonst None. Nicht lesbar: KitError."""
    soll_file = plan["_meta"].get("soll_file") if plan.get("profile") == "checkpoint" else None
    if not soll_file:
        return None
    soll_path = Path(soll_file)
    soll_path = soll_path if soll_path.is_absolute() else repo / soll_path
    try:
        return soll_path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise KitError(f"Soll {soll_file} nicht lesbar ({exc})") from None


def _delphi_text() -> str:
    """Die Delphi-Prüfliste `references/delphi.md` ohne ihren HTML-Kopf."""
    return HTML_HEAD_RE.sub("", _reference_text("delphi.md")).strip()


def _has_delphi(packet: dict) -> bool:
    """Trägt das Paket eine Delphi-Datei (Endungen des Delphi-Sammlers)?"""
    return any(PurePosixPath(str(f)).suffix.lower() in DELPHI_SUFFIXES
               for f in packet.get("files") or ())


class _PromptInputs(NamedTuple):
    """Was für alle Pakete eines Plans gleich ist: der Auftragstext (`_brief_text`), das Soll
    (`_soll_text`, None ohne), die Delphi-Prüfliste (`_delphi_text`; None, wenn kein Paket
    sie braucht), im Pfad-Modus Pfade und Ziel (`paths`, `target`; sonst None), die
    Hinweise des Plans (`notes`, alle Pakete) und bei Teil-Paketen den Bereich des Aufrufs
    (`quality_range`; sonst None)."""
    task: str
    soll: str | None
    delphi: str | None
    paths: tuple | None = None
    target: str | None = None
    notes: tuple = ()
    quality_range: str | None = None


def _prompt_inputs(repo: Path, plan: dict, delphi: bool) -> _PromptInputs:
    """`_PromptInputs` eines Plans, je Datei einmal gelesen; die Prüfliste nur mit `delphi`."""
    path_mode = plan.get("mode") == "path"
    return _PromptInputs(_brief_text(plan.get("focus")), _soll_text(repo, plan),
                         _delphi_text() if delphi else None,
                         tuple(plan["paths"]) if path_mode else None,
                         plan["target"] if path_mode else None,
                         tuple(plan.get("notes") or ()),
                         plan.get("quality_range"))


def _part_task(directory: Path, packet: dict) -> str:
    """Der Auftrag eines Teil-Pakets: der Text des Teils aus `references/parts.md`, die
    Regelzeilen des Teils für die Sprachen des Pakets und die Messwerte seiner Dateien."""
    module = _load_parts()
    if module is None:
        raise KitError(f"Paket {packet.get('id')} ist ein Teil-Paket, aber {PARTS_SCRIPT.name} fehlt")
    try:
        text = module.part_text(packet["part"])
        rules = module.part_rules(packet["part"], packet["files"])
    except module.PartsError as exc:
        raise KitError(f"Teilprüfung {packet['part']}: {exc}") from None
    if rules["state"] != "ok":
        raise KitError(f"Teilprüfung {packet['part']}: {module.MISSING_NOTE}")
    try:
        metrics = json.loads((directory / METRICS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metrics = None
    if metrics is None:
        plan_note = None
        with contextlib.suppress(OSError, ValueError):
            plan_note = json.loads((directory / "plan.json").read_text(encoding="utf-8")).get("metrics")
        measured = plan_note if plan_note and plan_note != METRICS_COLLECTED else "Messwerte nicht erhoben — metrics.json fehlt"
    else:
        measured = "\n".join(module.metrics_lines(metrics, packet["files"])) or "Keine Größenmeldung in den Dateien dieses Pakets."
    return (f"Teilprüfung `{packet['part']}` (Paket `{packet['id']}`).\n\n{text}\n\n"
            f"## Regeln\n\n{rules['text'] or 'Keine Regel dieses Teils für die Sprachen des Pakets.'}\n\n"
            f"## Messwerte\n\n{measured}")


def write_prompt(run_path, packet, block, level, *, inputs=None):
    """`packets/<id>.prompt.md` im Laufordner `run_path` schreiben (Spec 28, Ablauf Schritt 3):
    die Kopfzeile wie bei `packets/<id>.md` (`_packet_header`), direkt darunter der Hinweis,
    dass Rückgabeformat und Marke am Ende stehen (`PROMPT_MARKER_HINT`, ohne die Marke selbst:
    sie steht nur in der letzten Zeile), der Auftragstext aus
    `references/review-brief.md` (`_brief_text`, nach dem Fokus des Plans), der Bereich
    `<von>..<bis>` (`packet["range"]`; bei einem Paket mit `spans` dazu die Spanne als
    `datei:von-bis`; im Pfad-Modus dazu der Pfad und das Ziel, bei einem Teil-Paket der
    Bereich des Aufrufs `quality_range`, auf den sich `origin` bezieht), die Stufe `level`, im Profil `checkpoint` das Soll
    (Inhalt der Datei aus `--soll-file`) unter „## Soll“, der Paketblock `block` (Text von
    `packets/<id>.md` ohne Kopfzeile, ohne Änderung), bei Delphi-Dateien im Paket (`files`) die
    Prüfliste `references/delphi.md` ohne ihren HTML-Kopf, die Hinweise des Plans zu diesem
    Paket (`notes` mit `packet` = `id`) unter „## Hinweise“ (ohne Hinweis kein Abschnitt), das
    Rückgabeformat (`level` als
    Vorgabe für den Aufruf, `marke` und `stufe` im Beispiel als Platzhalter: einzusetzen sind
    die Marke aus der letzten Zeile und die Stufe, mit der `/code-review` wirklich lief) und als
    letzte Zeile `Paket-Marke: <marke>` — die einzige Stelle der Datei mit der Marke. `level` None (Fokus security, `_review_level`): kein
    `/code-review`, also weder Stufe im Bereich noch Vorgabe und `stufe` im Rückgabeformat.
    `packet` trägt `id`, `range`, `marker` und `files`. `inputs`
    (`_PromptInputs`) reicht `write_counterparts` für alle Pakete einmal herein; ohne liest
    `write_prompt` Plan, Auftrag, Soll und Prüfliste selbst. Atomar, überschreibt eine frühere
    Datei. Rückgabe: der Pfad."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    pid, marker, rng = packet.get("id"), packet.get("marker"), packet.get("range")
    _check_packet_id(pid)
    if not isinstance(marker, str) or not marker or "\n" in marker:
        raise KitError(f"Paket {pid} hat keine Marke")
    if level is not None and level not in LEVELS:
        raise KitError(f"Stufe {level!r} ist keine Stufe aus {', '.join(LEVELS)}")
    if inputs is None:
        inputs = _prompt_inputs(repo, _read_plan(directory / "plan.json", run_id),
                                _has_delphi(packet))
    task = inputs.task.replace("<von>..<bis>", str(rng)).replace("<id>", pid)
    if packet.get("part"):
        task = _part_task(directory, packet)
    shown_spans = _spans_text(packet)
    area = f"## Bereich\n\n`{rng}`"
    if inputs.paths:
        area += (f"\n\nPfad: `{','.join(inputs.paths)}` am Ziel `{inputs.target}` — die Dateien "
                 "des Pfads stehen im Diff als neu; geprüft wird ihr Stand am Ziel.")
    if packet.get("part") and inputs.quality_range:
        area += (f"\n\nBereich des Aufrufs: `{inputs.quality_range}` — `origin` bezieht sich auf "
                 "diesen Bereich: `diff`, wenn er den Mangel eingeführt oder vergrößert hat, sonst "
                 "`vorbestehend`.")
    if shown_spans:
        area += (f"\n\nSpanne: `{shown_spans}` — geändert sind nur diese Zeilen; der Rest der "
                 "Datei steht auf dem Stand des Ziels.")
    parts = [PROMPT_MARKER_HINT, task,
             area + (f"\n\nStufe: {level}" if level is not None else "")]
    if inputs.soll:
        parts.append(f"## Soll\n\n{inputs.soll}")
    parts.append(f"Paketblock:\n\n{block.strip()}")
    if _has_delphi(packet):
        parts.append(inputs.delphi if inputs.delphi is not None else _delphi_text())
    own = [n for n in inputs.notes if n.get("packet") == pid]
    if own:
        parts.append("## Hinweise\n\n" + "\n".join(
            f"- `{n['kind']}`: {n['text']}" + (f" ({', '.join(n['files'])})" if n.get("files")
                                               else "") for n in own))
    if level is None:
        ask, stufe, rule = ("Antworte nur mit einem JSON-Objekt in dieser Form; für `<marke>` "
                            "die Marke aus der letzten Zeile dieser Datei:", "", "")
    else:
        ask = (f"Vorgabe für den Aufruf: `/code-review {level}`. Antworte nur mit einem "
               "JSON-Objekt in dieser Form; für `<marke>` die Marke aus der letzten Zeile "
               "dieser Datei, für `<stufe>` die Stufe, mit der `/code-review` wirklich lief:")
        stufe = ' "stufe": "<stufe>",'
        rule = (f"\n- `stufe` ist die Stufe, mit der `/code-review` wirklich lief "
                f"(`{'`, `'.join(LEVELS)}`), nicht abgeschrieben: Lief es unter `{level}`, "
                "steht hier die niedrigere.")
    if packet.get("part"):
        example = ('  {"file": "...", "line": 12, "summary": "...", "failure_scenario": "...", '
                   '"rule": "<Regel-ID>", "origin": "diff", "value": 3}')
        fields = ("- `rule` ist Pflicht: eine der Regel-IDs aus dem Abschnitt „Regeln“ dieses Auftrags; "
                  "eine andere weist `record` ab.\n"
                  "- `line` ist Pflicht: eine Zeile oder ein Bereich `\"a-b\"`.\n"
                  "- `origin` ist Pflicht: `diff`, wenn der geprüfte Bereich den Mangel eingeführt oder "
                  "vergrößert hat, sonst `vorbestehend`.\n"
                  "- `value` (Messwert als Zahl oder Text) oder `failure_scenario` ist Pflicht.\n"
                  "- `kind` setzt das Skript auf `struktur`; `spec_gap` und `severe` sind optional.\n")
    else:
        example = ('  {"file": "...", "line": 12, "summary": "...", "failure_scenario": "...", '
                   '"kind": "fehler", "spec_gap": false, "evidence": "..."}')
        fields = (f"- `kind` ist je Fund Pflicht: eines von `{'`, `'.join(FINDING_KINDS)}`. Bei "
                  f"`{RULE_KIND}` nennt `rule` die Regel-ID.\n"
                  "- `spec_gap` ist je Fund Pflicht: `true`, wenn das richtige Verhalten nirgends "
                  "festgelegt ist (Spec, Auftrag, Doku), sonst `false`.\n"
                  "- Optional: `origin` (`diff` oder `vorbestehend`; ohne Angabe `diff`), `severe` "
                  "(`true` bei Sicherheit oder Datenverlust), `value` (Messwert als Zahl oder Text).\n")
    parts.append(
        f"## Rückgabeformat\n\n{ask}\n\n"
        f'```json\n{{"marke": "<marke>",{stufe} "findings": [\n'
        f'{example}\n]}}\n```\n\n'
        "- `findings` sind die Funde im Format oben (`file`, `line`, `summary`, "
        "`failure_scenario`); bei keinem Fund `\"findings\": []`.\n"
        f"{fields}"
        "- `evidence` ist je Fund optional: der Befehl und seine Ausgabe oder zitierte Zeilen "
        f"mit `Datei:Zeile`.{rule}")
    path = directory / "packets" / f"{pid}.prompt.md"
    _write_text(path, _packet_header(run_id, pid) + "\n\n".join(parts)
                + f"\n\nPaket-Marke: {marker}\n")
    return path


def write_counterparts(repo, run_id):
    """`counterparts --run <lauf>`: je Paket des Plans `packets/<id>.md` im Laufordner.

    Je Paket zuerst der reviewbare Bereich (`make_packet_range`; vorhandene Bereiche kommen
    ohne neue Refs zurück), dann die Gegenstellen je Sammler aus `COLLECTORS` (Python,
    Delphi; Einträge zusammen nach Datei, Zeile, Art; `unresolved` addiert, `unparsed`
    vereinigt) über den Bereich des Plans, beschränkt auf
    die Paketdateien — dieselben geänderten Zeilen wie im Paket-Bereich, der Code aber am
    ZIEL des Plans (`bis^{tree}` weicht bei einer Datei/Ordner-Kollision ab). Die Datei
    beginnt mit der Kopfzeile `<!-- skill: deep-review | schema: 1 | generated: … | packet:
    <id> | counterparts: <n> -->` (`_packet_header`; `counterparts` die Zahl der
    Gegenstellen, bei Fokus quality ohne dieses Feld), dann der Block von `render_block` (über
    `_render`, dieselben vier Parameter, für die Zahl der gezeigten Stellen) für eine Kopie des
    Pakets mit den optionalen Schlüsseln: `unreadable` = `Collected.unparsed` (eigene Dateien
    ohne lesbaren Stand am ZIEL, mit Grund in der Dateiliste), `notes` = je Sprache mit eigenen
    Dateien im Paket die übrigen nicht durchsuchten Dateien dieser Sprache im Repo als eine Zahl
    mit den vorkommenden Gründen (`not_indexed` des Index: ohne Submodule und ohne Symlinks auf
    gelesene Dateien; bei Delphi dazu die Units, die das Sammeln der Paketdateien aller Pakete
    gescannt hat und deren Blöcke nicht aufgehen — die Hinweise entstehen erst, wenn alle Pakete
    gesammelt sind, also unabhängig von ihrer Reihenfolge), bei Fokus `quality` statt
    Gegenstellen `intro` = `QUALITY_INTRO`. Höchstens `BLOCK_MAX_CHARS` Zeichen je Datei,
    Kopfzeile eingeschlossen. Schreibt atomar, überschreibt einen früheren Block.

    Gesammelt wird nur, wenn der Speicher von `plan` (`load_collected`) fehlt oder nicht zum
    Plan passt (`_collected_matches`); sonst kommen Einträge, nicht aufgelöste Stellen, nicht
    lesbare Dateien und `not_indexed` aus dem Speicher. Ausnahme `_live_collectors`: Trägt der
    Speicher Dateien eines Sammlers mit `on_demand` (Delphi), die in keinem Paket stehen
    (`--since`), hält sein `not_indexed` auch Units, die nur diese Dateien erreicht haben; diese
    Sprache wird dann über die Paketdateien live gesammelt, die übrigen kommen aus dem
    Speicher. So ist der Block mit und ohne Speicher byte-gleich. Daneben je Paket
    `packets/<id>.prompt.md` (`write_prompt`; Plan, Auftrag, Soll und Delphi-Prüfliste einmal
    gelesen, `_prompt_inputs`). Ein Paket mit `spans` (Spec 28) sammelt je Datei (Speicher oder
    live mit `per_file`, eine Datei in mehreren Spannen einmal je Lauf) und nimmt nur die
    Stellen, deren Aufrufstelle in der Spanne liegt (`_stored_found` mit Spannen, die eine
    Stelle dieses Filters) — Zahl, Block und nicht aufgelöste Stellen gelten der Spanne.
    Pfad-Modus (`mode: path`): Die Sammler bekommen den Span des Plans (Basis ist ein Baum, `range`
    kein Log-Bereich), und je Paket bleiben nur Einträge, die die Dateien dieses Pakets
    verlassen (`_leaving_path` über `files` und Spannen des Pakets — hier wird einmal gefiltert;
    der Speicher ist ungefiltert, der Bericht liest die Zahl aus dem Kopf-Feld, `_counterpart_cell`); der Block sagt das im Satz `PATH_BLOCK_NOTE`.
    Rückgabe: je Paket in Plan-Reihenfolge `{"packet", "range"
    (der Bereich von `make_packet_range`, wie er im Plan steht), "path" (Block, repo-relativ),
    "prompt" (Auftrag mit Block und Marke, repo-relativ — die Datei für den Reviewer),
    "prompt_chars" (ihre Länge in Zeichen; die Ausgabe nennt sie über `PROMPT_WARN_CHARS`),
    "counterparts", "shown", "unresolved"}`."""
    repo = _toplevel(repo)
    run_id = _check_run_id(run_id)
    _path, plan = _load_plan(repo, run_id)
    plan_range = plan.get("range")
    if not isinstance(plan_range, str) or not plan_range:
        raise KitError(f"Plan von Lauf {run_id} hat keinen Bereich (range)")
    # Pfad-Modus: `range` geht über einen Baum und ist kein Log-Bereich; die Sammler bekommen
    # den Span des Plans, und je Paket bleiben Einträge mit einem Ort außerhalb seiner Dateien
    # und Spannen.
    path_mode = plan.get("mode") == "path"
    if path_mode:
        plan_range = Span(plan["base"], plan["target"], plan["log_base"])
    quality = plan.get("focus") == "quality"
    stored = None if quality else load_collected(run_dir(repo, run_id))
    stored = stored if _collected_matches(plan, stored) else None
    live = () if stored is None else _live_collectors(plan, stored)
    collected = []
    # Spannen: je Datei einmal je Lauf gesammelt (Speicher, sonst live), je Paket gefiltert.
    records = dict(stored["files"]) if stored is not None else {}
    gathered: set = set()
    memo: dict = {}          # Spannen-Diffs dieses Laufs (`_file_diff`), je Datei einmal
    for packet in plan["packets"]:
        rng = _packet_range(repo, run_id, packet["id"], None, None, memo)
        found = None
        spans = _packet_spans(packet)
        if spans and not quality:
            fresh = [f for f in packet["files"] if str(f) not in gathered]
            for collector in (live if stored is not None else COLLECTORS) if fresh else ():
                collector.collect(repo, plan_range, fresh, per_file=records)
            gathered.update(str(f) for f in fresh)
            found = _stored_found({"files": records}, packet["files"], spans)
        elif stored is not None:
            kept = [f for f in packet["files"] if not any(c.accepts(str(f)) for c in live)]
            found = _joined([_stored_found(stored, kept)]
                            + [c.collect(repo, plan_range, packet["files"]) for c in live])
        elif not quality:
            found = _collect_all(repo, plan_range, packet["files"])
        if found is not None and path_mode:
            found = found._replace(entries=_leaving_path(
                found.entries, {str(f) for f in packet["files"]}, spans))
        collected.append((packet, rng, found))
    # Die Hinweise erst nach allen Paketen: Delphi-Units werden bei Bedarf gescannt, und
    # welche nicht aufgehen, darf nicht von der Reihenfolge der Pakete abhängen.
    target = None
    written = []
    plan = _ensure_markers(repo, run_id)
    markers = {p["id"]: p["marker"] for p in plan["packets"]}
    level = _review_level(plan)
    # Auftrag, Soll und Prüfliste sind für alle Pakete gleich: einmal gelesen.
    inputs = _prompt_inputs(repo, plan, any(_has_delphi(p) for p, _r, _f in collected))
    for packet, rng, found in collected:
        pid = packet["id"]
        shown_packet = {**packet, "range": rng, "marker": markers[pid]}
        header = _packet_header(run_id, pid, None if found is None else len(found.entries))
        cap = BLOCK_MAX_CHARS - len(header)
        if found is None:
            shown_packet["intro"] = QUALITY_INTRO
            body, _shown = _render(shown_packet, [], 0, cap)
            total = shown = unresolved = 0
        else:
            notes = []
            for collector in COLLECTORS:
                own = {str(f) for f in packet["files"] if collector.accepts(str(f))}
                if not own:
                    continue
                if stored is not None and collector not in live:
                    missing = stored["not_indexed"][collector.language]
                else:
                    if target is None:
                        target = split_range(repo, plan_range).target
                    missing = collector.index(repo, target).not_indexed().items()
                others = [(p, r) for p, r in missing if p not in own]
                if others:
                    reasons = ", ".join(sorted({r for _p, r in others}))
                    notes.append(f"{len(others)} {collector.language}-Datei(en) außerhalb des "
                                 f"Pakets am ZIEL nicht lesbar ({reasons}) — dort keine "
                                 "Gegenstellen gesucht.")
            if path_mode:
                notes.insert(0, PATH_BLOCK_NOTE.format(paths=", ".join(plan["paths"])))
            shown_packet.update(unreadable=found.unparsed, notes=notes)
            body, shown = _render(shown_packet, found.entries, found.unresolved, cap)
            total, unresolved = len(found.entries), found.unresolved
        rel = CACHE_DIR / run_id / "packets" / f"{pid}.md"
        _write_text(repo / rel, header + body)
        prompt = write_prompt(run_dir(repo, run_id), shown_packet, body, level, inputs=inputs)
        written.append({"packet": pid, "range": rng, "path": rel.as_posix(),
                        "prompt": prompt.relative_to(repo).as_posix(),
                        "prompt_chars": len(prompt.read_text(encoding="utf-8")),
                        "counterparts": total, "shown": shown, "unresolved": unresolved})
    return written


# --- Datei-Schlüssel und Folgeläufe (Spec 26, Ablauf Schritt 2, „Folgeläufe") ------------------

def _blob_contents(repo: Path, shas) -> dict:
    """SHA → Bytes der Blobs, in einem `cat-file --batch`."""
    wanted = sorted(set(shas))
    if not wanted:
        return {}
    data = _git_bytes(repo, "cat-file", "--batch",
                      stdin="".join(f"{sha}\n" for sha in wanted).encode("ascii"))
    out, pos = {}, 0
    for sha in wanted:
        end = data.index(b"\n", pos)
        fields = data[pos:end].split()
        if len(fields) != 3:
            raise KitError(f"git cat-file: unerwartete Antwort für {sha}: {data[pos:end]!r}")
        size = int(fields[2])
        out[sha] = data[end + 1:end + 1 + size]
        pos = end + 1 + size + 1
    return out


def _blob_marks(found: dict, paths) -> dict:
    """Pfad → Stand in einem Baum aus seinen `_tree_entries`: `<modus>:<blob-SHA>` (auch bei
    einem Symlink: Modus `120000` und der Blob des Links — ein Symlink und eine Datei mit
    denselben Bytes sind so verschiedene Stände, ebenso eine reine Modusänderung),
    `gitlink:<commit>` für ein Submodul, `ABSENT_MARK`, wenn der Baum den Pfad nicht als
    Datei hat."""
    marks = {}
    for path in paths:
        entry = found.get(path)
        if entry is None:
            marks[path] = ABSENT_MARK
        elif entry[1] == "commit":
            marks[path] = GITLINK_MARK + entry[2]
        else:
            marks[path] = f"{entry[0]}:{entry[2]}"
    return marks


def _file_blobs(repo: Path, treeish: str, files) -> dict:
    """Stand je Datei aus `files` in `treeish` (`_blob_marks`), aus Git, nie aus dem
    Arbeitsbaum — `base_blob` und `target_blob` der `file_keys` eines Plans."""
    wanted = sorted({str(f) for f in files})
    return _blob_marks(_tree_entries(repo, treeish, wanted), wanted)


LINK_MAX_HOPS = 40     # höchstens so viele Symlinks auf dem Weg zum Ziel (wie MAXSYMLINKS)


def _link_parts(repo: Path, target: str, links: dict) -> dict:
    """Je Symlink (`links`: Pfad → Inhalt des Link-Blobs) der Teil, den sein Ziel am `target`
    zum Datei-Schlüssel beiträgt: `("link-target", Inhalt)` der Datei, auf die er im Repo
    zeigt, `("link-gitlink", Commit)` bei einem Submodul, sonst `("link-unresolved", b"")` —
    absolut, aus dem Repo hinaus, ein Ordner, ohne Eintrag am Ziel, durch ein Submodul oder
    über mehr als `LINK_MAX_HOPS` Symlinks (auch im Kreis).

    Aufgelöst wird wie im Dateisystem, Teil für Teil am `target`, relativ zum Ordner des
    Links: `.` bleibt, `..` geht einen Ordner zurück (nie über die Wurzel des Repos hinaus),
    ein Ordner wird betreten, ein Symlink unterwegs — auch auf einen Ordner — wird durch
    seinen Inhalt ersetzt. Je Teil wird nur der eine Eintrag im Baum seines Ordners gesucht
    (`ls-tree <baum> -- :(literal)<name>`, nicht rekursiv), ein Ordner als Ziel also nie
    gelistet. Je Schritt ein `ls-tree` je beteiligtem Ordner und ein `cat-file` für alle
    Links zusammen."""
    unresolved = ("link-unresolved", b"")
    parts: dict = {}
    if not links:
        return parts
    root = _git(repo, "rev-parse", "--verify", "--quiet", f"{target}^{{tree}}").strip()
    pending: dict = {}                    # Pfad → [Bäume bis zum Ordner, übrige Teile, Sprünge]
    for path, raw in links.items():
        dest = raw.decode("utf-8", errors="surrogateescape")
        if not dest or dest.startswith("/"):
            parts[path] = unresolved
        else:
            pending[path] = [[root], posixpath.dirname(path).split("/") + dest.split("/"), 0]
    while pending:
        asks: dict = {}                   # Pfad → (Baum, Name)
        for path, (trees, rest, _hops) in list(pending.items()):
            while rest and rest[0] in ("", ".", ".."):
                if rest.pop(0) == "..":
                    if len(trees) == 1:
                        break
                    trees.pop()
            else:
                if rest:
                    asks[path] = (trees[-1], rest.pop(0))
                    continue
            parts[path] = unresolved      # aus dem Repo hinaus, oder das Ziel ist ein Ordner
            del pending[path]
        found: dict = {}
        for tree in sorted({tree for tree, _name in asks.values()}):
            names = sorted({name for t, name in asks.values() if t == tree})
            for chunk in _literal_chunks(names):
                out = _git(repo, "ls-tree", "-z", "--full-tree", tree, "--", *chunk)
                for record in out.split("\0"):
                    if record:
                        info, name = record.split("\t", 1)
                        found[(tree, name)] = tuple(info.split())
        blobs = _blob_contents(repo, {found[ask][2] for ask in asks.values()
                                      if ask in found and found[ask][1] == "blob"})
        for path, ask in asks.items():
            trees, rest, hops = pending[path]
            entry = found.get(ask)
            if entry is None:
                parts[path] = unresolved
            elif entry[1] == "commit":
                parts[path] = ("link-gitlink", entry[2].encode("ascii")) if not rest else unresolved
            elif entry[1] == "tree":
                trees.append(entry[2])
                continue
            elif entry[0] == "120000":
                dest = blobs[entry[2]].decode("utf-8", errors="surrogateescape")
                if hops < LINK_MAX_HOPS and dest and not dest.startswith("/"):
                    pending[path] = [trees, dest.split("/") + rest, hops + 1]
                    continue
                parts[path] = unresolved
            else:
                parts[path] = ("link-target", blobs[entry[2]]) if not rest else unresolved
            del pending[path]
    return parts


def file_keys(repo, target, files, entries):
    """Datei-Schlüssel (Spec 26, Ablauf Schritt 2): je Datei aus `files` der SHA-256 (hex)
    über ihren Inhalt am ZIEL und über die Gegenstellen-Zeilen ihrer Stellen.

    Der Inhalt kommt aus Git am `target` (ein SHA; nie aus dem Arbeitsbaum): der Blob; ein
    Symlink zählt mit seinem Link-Blob und dazu mit dem Inhalt der Datei, auf die er im Repo
    zeigt (`_link_parts`; eine eigene Marke, wenn das Ziel nicht auflösbar ist) — ändert sich
    die echte Datei, ändert sich der Schlüssel des Links; ein Submodul zählt mit seinem
    Commit, eine Datei, die `target` nicht hat (gelöscht), mit einer eigenen Marke. `entries`
    sind die Einträge der Sammler
    (`Collected.entries`, auch mehrerer Sprachen zusammen); zur Datei gehören die mit
    `entry["file"]` = ihr Pfad, in der Sortierung `_entry_order` (Datei, Zeile, Art), je
    Eintrag `"\\n".join(entry["lines"])` — Signatur und `raise`-Zeilen der Gegenstelle mit
    Datei:Zeile, so dass sich der Schlüssel des Aufrufers ändert, wenn sich die Gegenstelle
    ändert. Jeder Teil geht mit Art und Länge in den Hash, die Teile lassen sich nicht
    gegeneinander verschieben. Einträge für Dateien außerhalb von `files` zählen nicht.
    Der Schlüssel sagt nichts über die Basis: Welcher Bereich reviewt wurde, prüft
    `apply_since` über `base_blob`/`target_blob` des Plans.
    Rückgabe: Dict Pfad → Schlüssel, nach Pfad sortiert."""
    repo = _toplevel(repo)
    wanted = sorted({str(f) for f in files})
    texts: dict[str, list] = {path: [] for path in wanted}
    for entry in sorted(entries, key=_entry_order):
        lines = entry["lines"]
        if not isinstance(lines, (list, tuple)) or not all(isinstance(x, str) for x in lines):
            raise KitError(f"Eintrag {entry.get('file')}:{entry.get('line')}: lines muss eine "
                           "Liste von Text sein")
        if str(entry["file"]) in texts:
            texts[str(entry["file"])].append("\n".join(lines))
    found = _tree_entries(repo, target, wanted)
    blobs = _blob_contents(repo, (sha for _m, kind, sha in found.values() if kind == "blob"))
    links = _link_parts(repo, target, {path: blobs[sha] for path, (mode, kind, sha) in found.items()
                                       if kind == "blob" and mode == "120000"})
    keys = {}
    for path in wanted:
        digest = hashlib.sha256()

        def part(kind: str, data: bytes) -> None:
            digest.update(f"{kind} {len(data)}\n".encode("ascii") + data + b"\n")

        if path not in found:
            part("absent", b"")
        elif found[path][1] == "blob":
            part("content", blobs[found[path][2]])
            if path in links:
                part(*links[path])
        else:
            part("gitlink", found[path][2].encode("ascii"))
        for text in texts[path]:
            part("counterpart", text.encode("utf-8", errors="surrogateescape"))
        keys[path] = digest.hexdigest()
    return keys


def _checked_plan(directory, run_id: str) -> tuple[dict, dict]:
    """(Plan, `file_keys`) aus `<laufordner>/plan.json`, geprüft — der eine Weg für den eigenen
    Lauf (`merge`, `audit`) und die früheren Läufe von `--since` (`_earlier_plan`): der Plan
    wie `_read_plan`, `file_keys` wie `_check_file_keys`, und jeder übernommene Fund unter
    `file_keys[…].findings` und `file_keys[…].outside[…].finding` nach denselben Regeln wie in
    `record`, dazu `run` (`_clean_reused`; im Plan stehen danach die bereinigten Funde). Was nicht
    besteht, ist ein KitError, der Lauf und Datei nennt. Fehlt `file_keys`: `{}`."""
    directory = Path(directory)
    path = directory / "plan.json"
    plan = _read_plan(path, run_id)
    keyed = _check_file_keys(plan.get("file_keys"), lambda why: _plan_error(run_id, path, why))
    repo = None
    for file, info in keyed.items():
        if "findings" not in info and "outside" not in info:
            continue
        if repo is None:
            repo = _layout(directory)[0]
        field = "findings"
        try:
            if "findings" in info:
                info["findings"] = [_clean_reused(f, i, repo)
                                    for i, f in enumerate(info["findings"], 1)]
            field = "outside"
            for i, item in enumerate(info.get("outside", []), 1):
                item["finding"] = _clean_reused(item["finding"], i, repo)
        except KitError as exc:
            raise _plan_error(run_id, path, f"file_keys[{file!r}].{field}: {exc}") from None
    return plan, keyed


def _clean_reused(item, index: int, repo: Path) -> dict:
    """Ein übernommener Fund im Plan: wie `_clean_finding`, dazu `run` — die Lauf-ID des Laufs,
    der ihn gemeldet hat (`apply_since`). Fehlt `run` (Plan von vor dieser Regel), fehlt es
    auch danach; ein `run`, das keine Lauf-ID ist, ist ein KitError. Ebenso `verdict` (eines
    aus `VERDICTS`) und `verdict_evidence` (Text): das Urteil, das der frühere Lauf zu diesem
    Fund hatte (`apply_since`, Spec 28 Schritt 6); ein anderes Urteil und `widerlegt` ohne
    nichtleeres `verdict_evidence` (wie in `verdict`) sind ein KitError. Ob der frühere Lauf
    das Urteil wirklich hatte, prüft `_inherited`."""
    clean = _clean_finding(item, index, repo)
    if "run" in item:
        if not isinstance(item["run"], str) or not RUN_ID_RE.fullmatch(item["run"]):
            raise KitError(f"Fund {index} ({clean['file']}): run ist keine Lauf-ID: "
                           f"{item['run']!r}")
        clean["run"] = item["run"]
    if "verdict" in item:
        evidence = item.get("verdict_evidence")
        if item["verdict"] not in VERDICTS or not (evidence is None or isinstance(evidence, str)):
            raise KitError(f"Fund {index} ({clean['file']}): verdict {item['verdict']!r} ist "
                           f"keines aus {', '.join(VERDICTS)} oder verdict_evidence kein Text")
        if item["verdict"] == "widerlegt" and not (evidence and evidence.strip()):
            raise KitError(f"Fund {index} ({clean['file']}): widerlegt ohne verdict_evidence")
        clean["verdict"] = item["verdict"]
        if evidence and evidence.strip():
            clean["verdict_evidence"] = evidence.strip()
    return clean


def _earlier_plan(directory) -> tuple[str, dict]:
    """(Lauf-ID, Plan) eines früheren Laufs aus seinem Ordner `…/<lauf>/`, geprüft wie der
    eigene Plan (`_checked_plan`). Ein Ordner ohne Lauf-ID als Namen, ohne lesbaren
    `plan.json` oder mit einem Plan, der diese Prüfung nicht besteht, ist ein KitError, der den
    Lauf nennt — wer `--since` nennt, will den Lauf, nicht ein stilles Auslassen."""
    directory = Path(directory)
    run_id = _check_run_id(directory.name)
    plan, _keyed = _checked_plan(directory, run_id)
    return run_id, plan


class _Reviewed(NamedTuple):
    """Eine Datei, die ein früherer Lauf reviewt hat: ihr Schlüssel, ihr Stand an seiner
    Basis und an seinem ZIEL (None, wenn sein Plan die Felder nicht hat) und seine Funde."""
    key: str
    base_blob: str | None
    target_blob: str | None
    findings: list


class _Earlier(NamedTuple):
    """Was ein früherer Lauf reviewt hat: `files` (Datei → `_Reviewed`) und `outside` — die
    Funde zu Dateien außerhalb ihres Pakets (etwa zur Definitionsdatei einer Gegenstelle), je
    als Element `{"finding", "packet_files", "file_blob"}` wie in `file_keys[…].outside`.
    Dazu, nur mit `min_level`: `below`, je angenommenes Ergebnis unter dieser Stufe
    `(Paket-ID, Stufe)` in Plan-Reihenfolge, und `counted`, die Zahl der übrigen."""
    files: dict
    outside: list
    below: tuple = ()
    counted: int = 0


class _PassedOver(NamedTuple):
    """Was `apply_since` übergangen hat, für die Zeile `Übergangen: <lauf>[ <paket>] (<why>)`
    der Ausgabe von `plan`: ein ganzer Lauf (`packet` None) oder ein Ergebnis eines Pakets."""
    run: str
    packet: str | None
    why: str


def _accepted_results(directory: Path, plan: dict, digest=None):
    """Je Paket eines früheren Laufs mit angenommenem Ergebnis `(Paket, _Result, Stufe)`, in
    Plan-Reihenfolge — dieselbe Regel wie in `audit` (`_read_result` mit dem Fingerabdruck des
    Plans, einmal berechnet; `digest`, wenn der Aufrufer ihn schon hat). Die Stufe ist die
    gespeicherte, ohne Feld `plan_level(plan)`."""
    run_id = directory.name
    repo = _layout(directory)[0]
    digest = _plan_digest(plan, run_id) if digest is None else digest
    for packet in plan["packets"]:
        result, _why = _read_result(directory / RESULTS_DIR / f"{packet['id']}.json",
                                    packet["id"], run_id, digest, repo)
        if result is not None:
            yield packet, result, result.level or plan_level(plan)


def _below(level: str, min_level: str) -> bool:
    """Liegt `level` in `LEVELS` unter `min_level`?"""
    return LEVELS.index(level) < LEVELS.index(min_level)


def _earlier_files(directory: Path, plan: dict, min_level=None) -> _Earlier:
    """`_Earlier` eines früheren Laufs. Eine Datei gilt als reviewt, wenn ihr Paket ein
    angenommenes Ergebnis hat — dieselbe Regel wie in `audit` (`_read_result` mit dem
    Fingerabdruck des Plans, einmal je Plan berechnet) — und hat dann die Funde zu ihr daraus;
    oder wenn der Lauf sie selbst übernommen hat (`reused_from` mit `findings` in seinem
    `file_keys`; gezählt werden dort nur die Funde zu ihr selbst). Eine Datei mit Spannen
    (Spec 28) steht in mehreren Paketen: reviewt ist sie erst, wenn jedes davon ein gezähltes
    Ergebnis hat, und ihre Funde sind die aller dieser Pakete. `outside`: je Fund eines
    angenommenen Ergebnisses zu einer Datei außerhalb seines Pakets ein Element mit den
    Dateien des Pakets und dem Stand der Fund-Datei am ZIEL dieses Laufs (`_file_blobs`, ein
    git-Aufruf je Lauf); dazu die `outside`-Elemente seiner übernommenen Einträge, wie sie
    sind. Jeder Fund trägt `run`: bei einem Ergebnis dieser Lauf, bei einem übernommenen sein
    `run`, wie es ist (fehlt es, der `reused_from` des Eintrags), und `verdict` mit
    `verdict_evidence`, wenn dieser Lauf ein Urteil zu ihm hat (`_source_verdicts`: aus seinem
    `verdicts/` oder von ihm übernommen; sonst fehlen beide). `plan` ist geprüft
    (`_earlier_plan`). Mit `min_level` zählt ein Ergebnis nur, wenn seine gespeicherte Stufe
    (ohne Feld: `plan_level(plan)`) in `LEVELS` mindestens so hoch ist (`_accepted_results`);
    die übrigen stehen unter `below`, und die Ausgabe von `plan` nennt sie. Die übernommenen
    Einträge des Laufs zählen mit `min_level` nur, wenn seine geplante Stufe mindestens so hoch
    ist: Er hat sie nur aus Läufen auf seiner eigenen Stufe übernommen."""
    directory = Path(directory)
    keyed = plan.get("file_keys") or {}
    run_id = directory.name
    repo = _layout(directory)[0]

    def reviewed(info: dict, findings: list) -> _Reviewed:
        return _Reviewed(info["key"], info.get("base_blob"), info.get("target_blob"), findings)

    files, outside, below, taken, accepted = {}, [], [], [], {}
    digest = _plan_digest(plan, run_id)
    for packet, result, level in _accepted_results(directory, plan, digest):
        accepted[packet["id"]] = result
        if min_level is not None and _below(level, min_level):
            below.append((packet["id"], level))
            continue
        taken.append((packet, result))
    counted = len(taken)
    # Eine Datei mit Spannen steht in mehreren Paketen: reviewt erst, wenn jedes ein Ergebnis hat.
    homes: dict[str, set] = {}
    for packet in plan["packets"]:
        for path in packet["files"]:
            homes.setdefault(path, set()).add(packet["id"])
    done = {packet["id"] for packet, _result in taken}
    judged = _source_verdicts(directory, run_id, plan, keyed, accepted, digest)
    found_in: dict[str, list] = {}
    for packet, result in taken:
        own = set(packet["files"])
        found = [_judged_finding({**f, "run": run_id}, judged) for f in result.findings]
        for path in packet["files"]:
            if path in keyed and homes[path] <= done:
                found_in.setdefault(path, []).extend(f for f in found if f["file"] == path)
        outside += [{"finding": f, "packet_files": list(packet["files"]), "file_blob": None}
                    for f in found if f["file"] not in own]
    for path, findings in found_in.items():
        files[path] = reviewed(keyed[path], findings)
    if outside:
        blobs = _file_blobs(repo, plan["target"], {item["finding"]["file"] for item in outside})
        for item in outside:
            item["file_blob"] = blobs[item["finding"]["file"]]
    take_reused = min_level is None or not _below(plan_level(plan), min_level)
    for path, info in keyed.items():
        if take_reused and isinstance(info.get("reused_from"), str) \
                and isinstance(info.get("findings"), list):
            # Ohne `run` (Plan von vor dieser Regel) gilt der Lauf, aus dem er übernahm.
            mine = [_judged_finding({**f, "run": f.get("run", info["reused_from"])}, judged)
                    for f in info["findings"] if f["file"] == path]
            files.setdefault(path, reviewed(info, mine))
            for item in copy.deepcopy(info.get("outside", [])):
                item["finding"]["run"] = item["finding"].get("run", info["reused_from"])
                item["finding"] = _judged_finding(item["finding"], judged)
                outside.append(item)
    return _Earlier(files, outside, tuple(below), counted)


def _run_age(directory: Path, run_id: str) -> tuple:
    """Sortierschlüssel „wie jung ist ein Lauf": zuerst der Zeitteil der Lauf-ID (UTC,
    sekundengenau), bei Gleichstand die neueste `st_mtime_ns` seiner `results/*.json` (ohne
    Ergebnis -1), zuletzt die Lauf-ID selbst, damit die Wahl fest ist. Kurz-SHA und
    Zufallszeichen der ID entscheiden so nur bei völlig gleicher Zeit."""
    newest = -1
    try:
        for result in (directory / "results").glob("*.json"):
            with contextlib.suppress(OSError):
                newest = max(newest, result.stat().st_mtime_ns)
    except OSError:
        pass
    return run_id[:RUN_STAMP_CHARS], newest, run_id


def _coverage_chain(start: str, goal: str, steps: dict):
    """Die Läufe einer Kette früherer Reviews von `start` (Stand an der Basis des passenden
    Laufs) zurück bis `goal` (Stand an der Basis des neuen Plans), oder None, wenn sie sich
    nicht schließt. `steps`: Stand am ZIEL eines Laufs → Liste `(Stand an seiner Basis,
    Lauf-ID)` der Läufe, die mit diesem ZIEL die Datei reviewt haben, der jüngste zuerst.
    Gesucht wird in der Breite, also die kürzeste Kette, bei gleicher Länge über die
    jüngeren Läufe; `[]`, wenn `start` schon `goal` ist."""
    todo, came = deque([start]), {start: None}
    while todo:
        blob = todo.popleft()
        if blob == goal:
            runs = []
            while came[blob] is not None:
                blob, run_id = came[blob]
                runs.append(run_id)
            return runs[::-1]
        for nxt, run_id in steps.get(blob, ()):
            if nxt not in came:
                came[nxt] = (blob, run_id)
                todo.append(nxt)
    return None


def _since_skip(plan: dict, eplan: dict) -> str | None:
    """Warum `apply_since` den früheren Plan `eplan` für `plan` ganz übergeht — anderer Fokus
    oder ein Profil, aus dem `plan` nicht übernimmt (`SINCE_PROFILES`) —, als Text für die
    Ausgabe von `plan`; None, wenn er zählt. Die Stufe prüft `_earlier_files` je Ergebnis."""
    if eplan.get("focus") != plan.get("focus"):
        return f"Fokus {eplan.get('focus')} statt {plan.get('focus')}"
    allowed = SINCE_PROFILES.get(plan.get("profile"), ())
    if eplan.get("profile") not in allowed:
        return (f"Profil {eplan.get('profile')}, {plan.get('profile')} übernimmt nur aus "
                f"{', '.join(allowed)}")
    return None


def apply_since(plan, run_dirs, passed_over=None):
    """Folgelauf (`--since`, Spec 26): übernimmt je Datei die Funde früherer Läufe.

    `plan`: der Plan des neuen Laufs wie `build_plan` ihn liefert (Dict mit `file_keys`);
    `run_dirs`: die Ordner früherer Läufe (`…/deep-review/<lauf>/`), in beliebiger
    Reihenfolge. Zurückgegeben wird eine Kopie, `plan` bleibt unverändert; geschrieben wird
    nichts (das tut `plan_since`). Ein früherer Plan, der die Prüfung von `_earlier_plan`
    nicht besteht, ist ein KitError mit seiner Lauf-ID.

    Es zählen nur frühere Läufe mit demselben Fokus und einem Profil aus `SINCE_PROFILES`:
    Beide Profile reviewen denselben Bereich, `checkpoint` mit der Datei aus `--soll-file`
    (Pflicht) als Soll statt der Commit-Messages, einem Soll mindestens so genau. Also
    übernimmt ein `standard`-Plan aus `standard`- und `checkpoint`-Läufen, ein
    `checkpoint`-Plan nur aus `checkpoint`-Läufen (ein `standard`-Lauf hatte nur die
    Commit-Messages); eine Kette darf Läufe beider erlaubten Profile mischen (`_since_skip`).
    Ebenso zählen nur Ergebnisse, deren gespeicherte Stufe (ohne Feld die Stufe ihres Plans,
    `plan_level`: `level`, ohne den Standard seines Profils) in `LEVELS` mindestens so hoch ist
    wie die des neuen Plans — ein Review auf `low` trägt keinen Plan auf `high`, weder als
    passender Lauf noch als Glied einer Kette (`_earlier_files` mit `min_level`). Bei Fokus
    `security` gibt es keine Stufe (`_review_level` ist None, auch mit `--level`): Dort wird
    weder ein Ergebnis noch ein Lauf nach seiner Stufe übergangen. Mit einer
    Liste `passed_over` hängt `apply_since` daran je übergangenen Lauf und je übergangenes
    Ergebnis ein `_PassedOver` in der Reihenfolge von `run_dirs`, für die Ausgabe von `plan`;
    ein Lauf, dessen geplante Stufe darunter liegt und von dem kein Ergebnis zählt, steht dort
    als ganzer Lauf (`Stufe <x> unter <y>`). Darin gilt eine
    Datei als von einem Lauf reviewt, wenn sein Paket ein angenommenes `results/<id>.json` hat
    (eine Datei mit Spannen: jedes ihrer Pakete, `_earlier_files`; ihre `outside`-Elemente
    nennen sie in `packet_files` je Paket) oder er sie selbst übernommen hat. Passend ist ein Lauf, der sie mit demselben
    Datei-Schlüssel reviewt hat. Der Schlüssel deckt nur den Stand am ZIEL; was ein Lauf
    gesehen hat, ist sein Bereich von `base_blob` (Stand der Datei an seiner gezählten Basis)
    nach `target_blob`. Deshalb die Kettenregel: Übernommen wird nur, wenn sich die
    Abdeckungskette bis zur Basis des neuen Plans schließt — der `base_blob` des passenden
    Laufs gleicht dem `base_blob` des neuen Plans, oder er gleicht dem `target_blob` eines
    anderen angegebenen Laufs, der die Datei ebenfalls reviewt hat, dessen `base_blob`
    wiederum dem neuen gleicht oder dem `target_blob` eines weiteren solchen Laufs, und so
    fort. Beispiel: B zählt t0..t2, A hat t1..t2 reviewt (gleicher Schlüssel): allein nicht
    übernommen; mit A0 über t0..t1 schließt sich t0→t1→t2. Ein gelöschter Stand ist
    `ABSENT_MARK`, ein Submodul `gitlink:<commit>` — eine Datei, die A mit Inhalt V1 und B
    mit Inhalt V2 löscht, hat zwar denselben Schlüssel, aber eine andere Basis. Pläne ohne
    `base_blob`/`target_blob` (vor dieser Regel geschrieben) übernehmen nichts und sind kein
    Glied einer Kette; ebenso nichts, wenn dem neuen Plan das Feld fehlt.

    Schließt sich die Kette für mehrere passende Läufe, gilt der jüngste (`_run_age`: Zeitteil
    der Lauf-ID; in derselben Sekunde der Lauf, dessen `results/*.json` zuletzt geschrieben
    wurde, nach `st_mtime_ns`; dann die Lauf-ID). Die Kette ist die kürzeste von seiner Basis
    zur Basis des neuen Plans (`_coverage_chain`, bei gleicher Länge über die jüngeren Läufe);
    übernommen werden die Funde aller ihrer Glieder, denn jedes hat einen Teil des Bereichs
    gesehen — der jüngste Lauf zuerst, ein Fund mit gleichem `file`, `line` und `summary` nur
    einmal (der aus dem jüngeren Lauf). Ein jüngerer Lauf mit anderem Schlüssel oder ohne
    Ergebnis verdeckt einen älteren nicht. Ohne Ergebnis wird nichts übernommen — die Datei
    wäre sonst als reviewt gemeldet, ohne dass ein Review lief. In `file_keys` steht die Datei
    dann mit `reused_from` = Lauf-ID des passenden Laufs aus `run_dirs`, `reused_chain` = die
    Lauf-IDs der Kette, der jüngste zuerst (ohne Kette nur `[reused_from]`), und `findings` =
    den Funden (Kopien der Einträge, `file`, `line`, `summary`, `failure_scenario` und `run`:
    die Lauf-ID des Laufs, der den Fund gemeldet hat — das Glied der Kette, nicht
    `reused_from` —, über weitere Folgeläufe unverändert weitergegeben; ebenso am `finding`
    jedes `outside`-Elements). `merge` schreibt diesen Lauf nach `sources[].reused_from`.
    Hatte der frühere Lauf ein Urteil zum Fund (Spec 28, Schritt 6), trägt ihn der übernommene
    Fund mit `verdict` und `verdict_evidence` (`_earlier_files`); `merge` nimmt es
    (`_verdict_for`), ein widerlegter Fund ist im Folgelauf also nicht wieder offen.
    Angenommen ist ein Ergebnis nach derselben Regel wie in `audit` (`_read_result`).

    Funde eines früheren Pakets zu Dateien außerhalb seiner eigenen Dateien (etwa zur
    Definitionsdatei einer Gegenstelle) gehören zu keiner Datei des Pakets. Sie stehen
    getrennt von `findings` unter `outside` eines übernommenen Eintrags, je als Element
    `{"finding": der Fund, "packet_files": die Dateien des Pakets, das ihn fand, "file_blob":
    Stand der Fund-Datei am ZIEL des Laufs, der ihn fand (`<modus>:<sha>`, `ABSENT_MARK`,
    `gitlink:<commit>`)}`; ein Lauf, der sie übernommen hat, gibt sie so weiter, nie als
    eigene Funde seiner Datei. Bei jedem Hop wird neu geprüft: Übernommen wird ein Element nur,
    wenn jede Datei aus `packet_files` im neuen Plan übernommen wird, der frühere Lauf, der das
    Element trägt, in ihrer `reused_chain` steht und die Fund-Datei am ZIEL des neuen Plans
    denselben `file_blob` hat (aus Git; das Repo ergibt sich aus dem Ordner des früheren
    Laufs). Dann hängt es an `outside` der ersten dieser Dateien in der Reihenfolge von
    `file_keys` (ein Fund mit gleichem `file`, `line` und `summary` nur einmal); `outside`
    steht nur an Einträgen, die ein Element tragen. Sonst entfällt es: Die übrigen Dateien des
    Pakets werden neu reviewt, und dieses Review sieht die Gegenstelle wieder; eine geänderte
    Fund-Datei steht selbst im Bereich. `merge` und `audit` zählen die Elemente wie die
    übrigen übernommenen Funde.

    Wurde etwas übernommen, werden die übrigen Dateien mit `_pack` neu gepackt — dieselbe
    Regel wie in `build_plan`, mit `split_at` und `packet_size` des Plans; keine Datei übrig:
    `packets` leer. Alle Pakete bekommen `range: null` — der volle Bereich würde die
    übernommenen Dateien wieder zeigen, `counterparts` baut die Paket-Bereiche —, `split`
    ist wahr, `notes` entfallen (sie gehören zu den alten Paketen). `changed_lines` des
    Plans bleibt die Zahl des Bereichs. Wurde nichts übernommen, ist der Plan unverändert."""
    if not isinstance(plan, dict) or not isinstance(plan.get("file_keys"), dict) \
            or not isinstance(plan.get("packets"), list):
        raise KitError("apply_since braucht einen deep-review-Plan mit file_keys und packets")
    _check_file_keys(plan["file_keys"],
                     lambda why: KitError(f"apply_since braucht einen deep-review-Plan ({why})"))
    if plan_level(plan) not in LEVELS:
        raise KitError(f"apply_since braucht einen deep-review-Plan (level {plan['level']!r} "
                       f"ist keine Stufe aus {', '.join(LEVELS)})")
    new = copy.deepcopy(plan)
    own_run = (plan.get("_meta") or {}).get("run") if isinstance(plan.get("_meta"), dict) else None
    # Fokus security hat keine Stufe (`_review_level`): dort wird nach Stufe nichts übergangen.
    earlier, repo, need, passed = {}, None, _review_level(plan), []
    for directory in run_dirs:
        run_id, eplan = _earlier_plan(directory)
        if run_id == own_run:
            raise KitError(f"Lauf {run_id} kann nicht auf sich selbst folgen (--since)")
        why = _since_skip(plan, eplan)
        if why is None:
            files = _earlier_files(Path(directory), eplan, need)
            if need is not None and not files.counted and _below(plan_level(eplan), need):
                why = f"Stufe {plan_level(eplan)} unter {need}"
        if why is not None:
            passed.append(_PassedOver(run_id, None, why))
            continue
        passed += [_PassedOver(run_id, pid, f"Stufe {level} unter {need}")
                   for pid, level in files.below]
        earlier[run_id] = (_run_age(Path(directory), run_id), files)
        repo = repo or _layout(Path(directory))[0]
    if passed_over is not None:
        passed_over.extend(passed)
    youngest_first = sorted(earlier, key=lambda r: earlier[r][0], reverse=True)

    reused = {}
    for path, info in plan["file_keys"].items():
        goal = info.get("base_blob")
        if not isinstance(goal, str):
            continue
        known = {r: earlier[r][1].files[path] for r in youngest_first
                 if path in earlier[r][1].files}
        steps: dict[str, list] = {}
        for run_id, item in known.items():                  # der jüngste zuerst
            if isinstance(item.base_blob, str) and isinstance(item.target_blob, str):
                steps.setdefault(item.target_blob, []).append((item.base_blob, run_id))
        for run_id, item in known.items():                  # der jüngste zuerst
            if (item.key != info["key"] or not isinstance(item.base_blob, str)
                    or not isinstance(item.target_blob, str)):
                continue
            links = _coverage_chain(item.base_blob, goal, steps)
            if links is not None:
                members = set(links) | {run_id}
                chain = [r for r in youngest_first if r in members]
                findings, seen = [], set()
                for member in chain:
                    for finding in known[member].findings:
                        mark = (finding.get("file"), finding.get("line"), finding.get("summary"))
                        if mark not in seen:
                            seen.add(mark)
                            findings.append(finding)
                reused[path] = (run_id, chain, findings)
                break
    if not reused:
        return new
    order = {path: i for i, path in enumerate(plan["file_keys"])}
    candidates = [item for run_id in youngest_first for item in earlier[run_id][1].outside
                  if all(path in reused and run_id in reused[path][1]
                         for path in item["packet_files"])]
    outside: dict[str, list] = {}
    if candidates and isinstance(plan.get("target"), str):
        now = _file_blobs(repo, plan["target"], {item["finding"]["file"] for item in candidates})
        seen: dict[str, set] = {}
        for item in candidates:
            if now[item["finding"]["file"]] != item["file_blob"]:
                continue
            home = min(item["packet_files"], key=order.__getitem__)
            finding = item["finding"]
            mark = (finding.get("file"), finding.get("line"), finding.get("summary"))
            if mark not in seen.setdefault(home, set()):
                seen[home].add(mark)
                outside.setdefault(home, []).append(item)

    # Eine Datei mit Spannen steht in mehreren Paketen.
    packet_files = dict.fromkeys(f for packet in plan["packets"] for f in packet["files"])
    if sorted(packet_files) != sorted(plan["file_keys"]):
        raise KitError("file_keys und die Dateien der Pakete passen nicht zusammen")
    for path, (run_id, chain, findings) in reused.items():
        new["file_keys"][path]["reused_from"] = run_id
        new["file_keys"][path]["reused_chain"] = chain
        new["file_keys"][path]["findings"] = copy.deepcopy(findings)
        if path in outside:
            new["file_keys"][path]["outside"] = copy.deepcopy(outside[path])
    remaining = {path: info["changed_lines"] for path, info in plan["file_keys"].items()
                 if path not in reused}
    # Große Dateien werden wieder in Spannen geteilt, über den Bereich des Plans.
    span = (Span(plan["base"], plan["target"], plan.get("log_base"))
            if isinstance(plan.get("base"), str) and isinstance(plan.get("target"), str) else None)
    packets = _pack(remaining, plan.get("focus"), plan.get("split_at", SPLIT_AT),
                    plan.get("packet_size", PACKET_SIZE), repo if span else None, span)
    new["packets"] = [{**p, "range": None, "reused_from": None} for p in packets]
    new["split"] = True
    new.pop("notes", None)
    return new


def _check_fresh(repo: Path, run_id: str, plan: dict) -> None:
    """`plan --since` nur auf einem frischen Lauf: KitError, wenn der Plan schon übernommene
    Dateien oder ` --since` in `_meta.generated` hat, oder wenn `results/`, `packets/` oder
    `refs/deep-review/<lauf>/` etwas enthalten — die Meldung nennt, was."""
    generated = plan["_meta"].get("generated")
    keyed = plan.get("file_keys")
    taken = sorted(path for path, info in (keyed.items() if isinstance(keyed, dict) else ())
                   if isinstance(info, dict) and info.get("reused_from") is not None)
    if taken or (isinstance(generated, str) and " --since" in generated):
        why = (f"übernommen: {', '.join(taken)}" if taken
               else f"_meta.generated: {generated}")
        raise KitError(f"Lauf {run_id} ist bereits mit --since geplant ({why}) — --since nur "
                       "auf einem frischen Lauf; für andere frühere Läufe einen neuen Lauf planen")
    directory = run_dir(repo, run_id)
    held = []
    for sub in ("results", "packets"):
        folder = directory / sub
        if folder.is_dir():
            held += sorted(f"{sub}/{item.name}" for item in folder.iterdir())
        elif os.path.lexists(folder):
            held.append(sub)
    held += _git(repo, "for-each-ref", "--format=%(refname)", f"{REF_ROOT}/{run_id}/").split()
    if held:
        raise KitError(f"Lauf {run_id} hat schon Artefakte ({', '.join(held)}) — --since nur auf "
                       "einem frischen Lauf, ihre Ergebnisse passten nicht mehr zu den neuen "
                       "Paketen; einen neuen Lauf planen")


def plan_since(repo, run_id, since, passed_over=None):
    """`plan --since`: `apply_since` auf dem geschriebenen Plan des Laufs `run_id` mit den
    Läufen `since` (Lauf-IDs, Ordner unter `.skills/cache/deep-review/`), zurückgeschrieben
    unter der Sperre des Plans; `_meta.generated` bekommt ` --since <id>[,<id>…]`.
    `passed_over` (eine Liste oder None) reicht `apply_since` die übergangenen Läufe und
    Ergebnisse herein (`_PassedOver`), damit `plan` sie nennt, ohne sie neu zu lesen. Nur auf
    einem frischen Lauf (`_check_fresh`): schon mit `--since` geplant, oder mit Ergebnissen,
    Paketblöcken oder Hilfscommit-Refs, ist ein KitError, der die Ursache nennt.
    Rückgabe: der geschriebene Plan, wie `_write_plan` ihn liefert — nicht neu gelesen, also
    ohne einen Schreiber, der nach der Sperre kommt. Ein fehlender früherer Lauf, die eigene
    Lauf-ID oder ein Lauf, der nicht frisch ist, ist ein KitError und lässt den Plan, wie er
    war — der Aufrufer entscheidet, ob er den frisch angelegten Lauf behält."""
    repo = _toplevel(repo)
    run_id = _check_run_id(run_id)
    ids = list(dict.fromkeys(_check_run_id(s) for s in since))
    if not ids:
        raise KitError("--since braucht mindestens einen Lauf")
    if run_id in ids:
        raise KitError(f"Lauf {run_id} kann nicht auf sich selbst folgen (--since)")
    with _plan_lock(run_dir(repo, run_id), run_id):
        path, plan = _load_plan(repo, run_id)
        _check_fresh(repo, run_id, plan)
        new = apply_since(plan, [run_dir(repo, s) for s in ids], passed_over)
        new["_meta"] = {**new["_meta"], "generated": f"{new['_meta']['generated']} --since "
                                                     f"{','.join(ids)}"}
        return _write_plan(path, new)


# --- Ergebnisse, Vereinigung und Audit (Spec 26, Ablauf Schritt 4–6) ------------------------

FINDING_FIELDS = ("file", "line", "summary", "failure_scenario")      # je Fund in results/<id>.json
SOURCE_FIELDS = ("packet", "reused_from", "line", "summary", "failure_scenario")
MERGE_JOIN = " | "          # verschiedene Texte vereinigter Funde, in der Reihenfolge der Zeilen
REPORT_NAME = "report.md"
RESULTS_DIR = "results"
# `line` eines Funds als Text: `12`, `L12`, `12-14`, `12 - 14`, `L12-L14`, `12 bis 14`
LINE_TEXT_RE = re.compile(r"\s*[Ll]?(\d+)(?:\s*(?:-|–|bis)\s*[Ll]?(\d+))?\s*")
# Bericht (Spec 28, Ablauf Schritt 7): `report --run` schreibt alles vor `## Einordnung`.
REPORT_GENERATED = f"{SCRIPT_CMD} report"   # so beginnt `generated` in der Kopfzeile des Berichts
REPORT_FREE_HEADING = "## Einordnung"        # ab dieser Zeile schreibt der Hauptagent frei
REPORT_TABLE_HEAD = ("| Paket | Dateien | Zeilen | Gegenstellen | Funde |",
                     "| --- | --- | --- | --- | --- |")
REPORT_NONE = "keine"            # Pflichtzeile ohne Inhalt
REPORT_NO_DATA = "—"             # Zelle ohne Wert: kein Ergebnis, kein Gegenstellen-Speicher
NOT_COLLECTED_QUALITY = "Gegenstellen nicht gesammelt (Fokus quality)"
# Gründe unter not_reviewed, die Quellcode betreffen: im Bericht mit ihren Dateien genannt.
REPORT_SOURCE_REASONS = (REASON_SOURCE_NOT_UTF8, REASON_PART_DELETED, REASON_PART_NO_SOURCE)
REPORT_TRUST_NOTE = (
    "Dass je Paket ein Review lief, ist Auskunft des Hauptagenten, kein Beleg; belegt ist nur, "
    "was `audit` an angenommenen Ergebnissen zählt.")
CODE_REVIEW = "/code-review"     # fester Name (`_canonical_tool`, `_is_code_review`)
# Nur, wenn die Kopfzeile ein Werkzeug nach `_is_code_review` nennt (`_report_text`): an
# REPORT_TRUST_NOTE angehängt, in derselben Zeile.
REPORT_DISCLAIMER = (
    "`--max-findings all` hebt nur die Kappung der Funde je Review auf und belegt nicht, dass "
    "kein Fehler übrig blieb. Es bleibt danach "
    "als Wahl des Nutzers gesetzt, und `/code-review` ohne Stufe nimmt die zuletzt getippte "
    "Stufe; deep-review setzt nichts zurück, zurück geht es mit "
    "`/code-review --max-findings default`.")
# G2 auf die Einordnung, je Zeile (`_claims_complete`): eines dieser Wörter (mit den deutschen
# Adjektiv-Endungen) als ganzes Wort ist eine Vollständigkeitsbehauptung …
REPORT_CLAIM_RE = re.compile(r"\b(?:vollständig|fertig|komplett)(?:e[mnrs]?)?\b", re.IGNORECASE)
# … außer die Zeile nennt zugleich die Lücke mit einem dieser Wörter
REPORT_GAP_RE = re.compile(r"\bunvollständig(?:e[mnrs]?)?\b", re.IGNORECASE)
REPORT_EMPHASIS_RE = re.compile(r"[*_`]+")   # Markdown-Hervorhebung zählt beim Lesen nicht
# HTML-Kommentar in der Einordnung, auch über mehrere Zeilen (`_einordnung_lines`) …
REPORT_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# … gesucht nur außerhalb von Inline-Code: eine Backtick-Spanne innerhalb einer Zeile
REPORT_CODE_SPAN_RE = re.compile(r"(`+)[^\n]*?\1")
# Die Zahl der Gegenstellen als letztes Feld der Kopfzeile von `packets/<id>.md`
# (`write_counterparts`, gelesen von `_block_count`)
BLOCK_COUNT_FIELD = "counterparts"
# Nur für Läufe vor dem Kopf-Feld: die alte Zählzeile des Blocks (`_block_count`)
OLD_BLOCK_COUNT_RE = re.compile(r"(\d+) Stelle\(n\) nach der Sammelregel\b")


def _layout(directory) -> tuple[Path, str]:
    """(Repo-Wurzel, Lauf-ID) eines Laufordners `<repo>/.skills/cache/deep-review/<lauf>`;
    alles andere ist ein KitError."""
    directory = Path(directory)
    run_id = _check_run_id(directory.name)
    if directory.parent.parts[-len(CACHE_DIR.parts):] != CACHE_DIR.parts:
        raise KitError(f"kein Laufordner unter {CACHE_DIR}/: {directory}")
    return directory.parents[len(CACHE_DIR.parts)], run_id


def _shown_path(repo: Path, path) -> str:
    """`path` für ein Artefakt — ein relativer Pfad gilt ab dem Arbeitsverzeichnis: repo-relativ
    als POSIX-Pfad, wenn er im Repo liegt, sonst absolut (`..` aufgelöst), damit ihn ein
    späterer Leser von jedem Ordner aus findet."""
    path = Path(os.path.abspath(path))
    for mine, root in ((path, Path(os.path.abspath(repo))),
                       (path.resolve(), Path(repo).resolve())):
        with contextlib.suppress(ValueError):
            return mine.relative_to(root).as_posix()
    return str(path)


def _plan_digest(plan: dict, run_id: str) -> str:
    """Fingerabdruck eines Plans für `_meta.plan` der Ergebnisse: Lauf, Bereich, Profil, Fokus,
    Stufe und je Paket ID, Dateien und — nur wenn das Paket welche trägt — `spans` (ein Plan
    ohne Spannen behält seinen Fingerabdruck, E8). Ohne `range` der Pakete und ohne `notes` — die schreiben
    `counterparts` und `cleanup` später, ohne dass der Plan ein anderer wird. `level` zählt nur,
    wenn der Plan das Feld trägt: Ein Plan aus Spec 26 ohne `level` behält seinen
    Fingerabdruck, seine Ergebnisse bleiben angenommen (E8); eine nach `record` geänderte oder
    entfernte Stufe macht sie ungültig. Ebenso `mode`, `paths` (Spec 28, Pfad-Modus) und `verify`:
    nur, wenn der Plan sie trägt."""
    ident = {"run": run_id, "range": plan.get("range"), "base": plan["base"],
             "target": plan["target"], "profile": plan.get("profile"), "focus": plan.get("focus"),
             "packets": [[p["id"], list(p["files"])] + ([p["spans"]] if "spans" in p else [])
                         for p in plan["packets"]]}
    if "level" in plan:
        ident["level"] = plan["level"]
    for key in ("mode", "paths", "verify"):
        if key in plan:
            ident[key] = plan[key]
    raw = json.dumps(ident, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8", errors="surrogateescape")).hexdigest()


def _finding_path(text: str, repo: Path, where: str) -> str:
    """`file` eines Funds als repo-relativer POSIX-Pfad: `\\` wird zuerst `/` (`src\\a.py` und
    `src/a.py` sind dieselbe Datei), `./` fällt weg, ein absoluter Pfad im Repo wird relativ;
    ein absoluter Pfad außerhalb und `..` sind ein KitError."""
    text = text.replace("\\", "/")
    pure = PurePosixPath(text)
    if pure.is_absolute() or Path(text).is_absolute():
        shown = _shown_path(repo, text)
        if Path(shown).is_absolute():
            raise KitError(f"{where}: Pfad {text!r} liegt nicht im Repo")
        pure = PurePosixPath(shown)
    if not pure.parts or ".." in pure.parts:
        raise KitError(f"{where}: kein Pfad im Repo: {text!r}")
    return pure.as_posix()


def _clean_line(line, where: str):
    """`line` eines Funds in fester Form: eine Zahl ≥ 0, ein Bereich `"a-b"` (a < b) oder None.
    Text wird gelesen wie `LINE_TEXT_RE` (`12`, `L12`, `12-14`, `12 - 14`, `L12-L14`,
    `12 bis 14`; vertauschte Enden werden sortiert, `12-12` ist 12); leerer Text ist None.
    Alles andere ist ein KitError mit `where`."""
    if isinstance(line, bool) or not (line is None or isinstance(line, (int, str))):
        raise KitError(f"{where}: line muss Zahl, Text oder null sein, nicht {line!r}")
    if isinstance(line, int):
        if line < 0:
            raise KitError(f"{where}: line {line} ist negativ")
        return line
    if line is None or not line.strip():
        return None
    match = LINE_TEXT_RE.fullmatch(line)
    if not match:
        raise KitError(f"{where}: line {line!r} ist keine Zeilenangabe (erwartet eine Zahl oder "
                       "einen Bereich wie 12-14, L12-L14 oder 12 bis 14)")
    first, last = sorted((int(match[1]), int(match[2] or match[1])))
    return first if first == last else f"{first}-{last}"


# Felder für die Triage (Spec 30, Teil D). `kind` und `spec_gap` verlangt `record`.
# Fehlt `origin`, gilt in einem Diff-Paket `diff`, fehlt `severe`, gilt `false`: Der
# Standard wird gelesen, nicht gespeichert, damit ein Ergebnis bleibt, wie es kam.
FINDING_KINDS = ("fehler", "regelverstoss", "risiko", "stil", "struktur")
FINDING_ORIGINS = ("diff", "vorbestehend")
PART_KIND = "struktur"            # `kind` jedes Funds aus einem Teil-Paket
RULE_KIND = "regelverstoss"


def _triage_fields(item: dict, where: str, strict: bool) -> dict:
    """Die Felder `kind`, `spec_gap`, `origin`, `severe`, `rule`, `value` eines Funds, geprüft.

    `strict` gilt für `record`: Ohne `kind` oder `spec_gap` ist der Fund ein KitError. Ohne
    `strict` (ein gespeichertes Ergebnis, auch aus einem Lauf vor diesen Feldern) bleibt ein
    fehlendes Feld weg. Ein Feld mit falschem Wert ist in beiden Fällen ein KitError.
    """
    out: dict = {}
    kind = item.get("kind")
    if kind is None and strict:
        raise KitError(f"{where} ohne kind (eines von {', '.join(FINDING_KINDS)})")
    if kind is not None:
        if kind not in FINDING_KINDS:
            raise KitError(f"{where}: kind {kind!r} ist keines von {', '.join(FINDING_KINDS)}")
        out["kind"] = kind
    if item.get("spec_gap") is None and strict:
        raise KitError(f"{where} ohne spec_gap (true, wenn das Verhalten nirgends festgelegt ist, sonst false)")
    for name in ("spec_gap", "severe"):
        value = item.get(name)
        if value is not None:
            if not isinstance(value, bool):
                raise KitError(f"{where}: {name} muss true oder false sein, nicht {value!r}")
            out[name] = value
    origin = item.get("origin")
    if origin is not None:
        if origin not in FINDING_ORIGINS:
            raise KitError(f"{where}: origin {origin!r} ist keines von {', '.join(FINDING_ORIGINS)}")
        out["origin"] = origin
    rule = item.get("rule")
    if rule is not None:
        if not isinstance(rule, str) or not rule.strip():
            raise KitError(f"{where}: rule muss eine Regel-ID als Text sein")
        out["rule"] = rule.strip()
    elif strict and kind == RULE_KIND:
        raise KitError(f"{where}: kind {RULE_KIND} braucht rule (Regel-ID von code-standards)")
    value = item.get("value")
    if value is not None:
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise KitError(f"{where}: value muss eine Zahl oder Text sein")
        out["value"] = value
    return {name: out[name] for name in ("kind", "spec_gap", "origin", "severe", "rule", "value") if name in out}


def _clean_finding(item, index: int, repo: Path, strict: bool = False) -> dict:
    """Ein Fund der JSON-Liste von `/code-review` (oder aus dem Brief) mit den festen Feldern
    `file` (Pfad im Repo, `_finding_path`), `line` (`_clean_line`: Zahl ≥ 0, `"a-b"` oder
    null), `summary` (Text, Pflicht), `failure_scenario` (Text oder null; fehlt: null) und
    `evidence` (Text, optional; leer oder fehlend: das Feld fehlt), dazu die Felder für die
    Triage (`_triage_fields`; `strict` nur in `record`).
    Andere Felder fallen weg. Alles andere ist ein KitError mit der Nummer des Funds."""
    where = f"Fund {index}"
    if not isinstance(item, dict):
        raise KitError(f"{where} ist kein Objekt: {item!r}")
    file = item.get("file")
    if not isinstance(file, str) or not file.strip():
        raise KitError(f"{where} ohne file (Pfad)")
    path = _finding_path(file.strip(), repo, where)
    line = _clean_line(item.get("line"), f"{where} ({path})")
    summary = item.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise KitError(f"{where} ({path}) ohne summary")
    scenario = item.get("failure_scenario")
    if scenario is not None and not isinstance(scenario, str):
        raise KitError(f"{where} ({path}): failure_scenario muss Text oder null sein")
    out = {"file": path, "line": line, "summary": summary.strip(),
           "failure_scenario": scenario.strip() or None if isinstance(scenario, str) else None}
    evidence = item.get("evidence")
    if evidence is not None and not isinstance(evidence, str):
        raise KitError(f"{where} ({path}): evidence muss Text sein")
    if isinstance(evidence, str) and evidence.strip():
        out["evidence"] = evidence.strip()
    out.update(_triage_fields(item, f"{where} ({path})", strict))
    return out


def _read_json(payload_path):
    """Der JSON-Wert aus `payload_path` (`-`: stdin). stdin und eine Datei werden als UTF-8
    gelesen, nicht in der Kodierung des Systems, ein BOM am Anfang zählt in beiden Fällen
    nicht; kein UTF-8, kein stdin (`sys.stdin` None, etwa unter pythonw), ein geschlossenes
    stdin oder kein JSON ist ein KitError."""
    if str(payload_path) == "-":
        stdin = sys.stdin
        if stdin is None:
            raise KitError("kein stdin für das Ergebnis (-) — die Liste auf stdin geben oder "
                           "eine Datei nennen")
        raw = getattr(stdin, "buffer", None)
        try:
            text = (raw.read().decode("utf-8-sig") if raw is not None
                    else stdin.read().removeprefix("﻿"))
        except UnicodeDecodeError as exc:
            raise KitError(f"Ergebnis auf stdin ist kein UTF-8: {exc}") from None
        except (ValueError, OSError) as exc:
            raise KitError(f"stdin nicht lesbar: {exc}") from None
    else:
        try:
            text = Path(payload_path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise KitError(f"Ergebnis {payload_path} nicht lesbar: {exc}") from None
    try:
        return json.loads(text)
    except ValueError as exc:
        raise KitError(f"Ergebnis {payload_path} ist kein JSON: {exc}") from None


def _read_payload(payload_path) -> tuple:
    """Das Ergebnis aus `payload_path` (`-`: stdin, `_read_json`) als `(marke, stufe, funde,
    bloß)`: eine JSON-Liste (`bloß` wahr, Marke und Stufe None) oder ein Objekt mit der Liste
    unter `findings` und den Feldern `marke` und `stufe`."""
    data = _read_json(payload_path)
    if isinstance(data, dict) and isinstance(data.get("findings"), list):
        return data.get("marke"), data.get("stufe"), data["findings"], False
    if not isinstance(data, list):
        raise KitError(f"Ergebnis {payload_path}: erwartet ein Objekt {{\"marke\", \"stufe\", "
                       "\"findings\"} mit den Funden (file, line, summary, failure_scenario, "
                       "evidence), leer bei keinem Fund")
    return None, None, data, True


class _Result(NamedTuple):
    """Ein angenommenes Ergebnis: die geprüften Funde, das Werkzeug aus `_meta.tool`, die
    gespeicherte Stufe `level` (None: nicht gespeichert, es gilt die des Plans) und `no_block`
    (ohne Marke des Pakets angenommen; ein Ergebnis aus Spec 26 ohne `marke` zählt dazu)."""
    findings: list
    tool: str
    level: str | None = None
    no_block: bool = False


def _read_result(path: Path, pid: str, run_id: str, digest: str, repo: Path):
    """Ein Ergebnis streng geprüft: `(_Result, None)`, wenn `record` es für dieses Paket dieses
    Plans geschrieben hat (`_meta.run`, `_meta.packet`, `_meta.plan` = `digest`, `_meta.tool`,
    gültige Funde nach `_clean_finding`), sonst `(None, Grund)`. Die eine Regel dafür, was als
    angenommen gilt — für `audit`, `merge` und die früheren Läufe von `--since`."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"nicht lesbar: {exc}"
    if not isinstance(data, dict) or not isinstance(data.get("_meta"), dict) \
            or not isinstance(data.get("findings"), list):
        return None, "kein Ergebnis von record (_meta oder findings fehlt)"
    meta = data["_meta"]
    if meta.get("run") != run_id:
        return None, f"Ergebnis von Lauf {meta.get('run')!r}, nicht von {run_id}"
    if meta.get("packet") != pid:
        return None, f"Ergebnis für Paket {meta.get('packet')!r}, nicht für {pid}"
    if meta.get("plan") != digest:
        return None, "Ergebnis zu einem anderen Plan dieses Laufs (_meta.plan)"
    tool = meta.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        return None, "Ergebnis ohne Werkzeug (_meta.tool)"
    level = data.get("level")
    if level is not None and level not in LEVELS:
        return None, f"Ergebnis mit unbekannter Stufe {level!r}"
    no_block = data.get("no_block") is True or not isinstance(data.get("marke"), str)
    try:
        return _Result([_clean_finding(f, i, repo) for i, f in enumerate(data["findings"], 1)],
                       tool, level, no_block), None
    except KitError as exc:
        return None, f"ungültiger Fund: {exc}"


# Werkzeuge, die `record` mit Schrägstrich speichert (`_canonical_tool`).
SLASH_TOOLS = ("code-review", "security-review")
# Werkzeuge ohne Stufe, nach `_canonical_tool`: `record` verlangt dort keine `stufe` und
# speichert eine mitgelieferte nicht. Jedes andere Werkzeug braucht ohne --no-block eine Stufe.
LEVELLESS_TOOLS = frozenset({"/security-review", "Review ohne /security-review",
                             "Review ohne /code-review"})
# Ein Name aus SLASH_TOOLS ohne Schrägstrich, auch mit Rest (`code-review high`), oder ein
# Pfad, wie ihn Git Bash (MSYS) aus `/code-review high` macht: Laufwerk, Ordner, als letzter
# Pfadteil der Name mit Rest — `C:/Program Files/Git/code-review high`.
MSYS_TOOL_RE = re.compile(r"(?:[A-Za-z]:/(?:.*/)?)?(" + "|".join(map(re.escape, SLASH_TOOLS))
                          + r")((?: [^/]*)?)")


def _canonical_tool(tool: str) -> str:
    """`--tool` in fester Form: `code-review` und `security-review` ohne Schrägstrich werden
    `/code-review` und `/security-review`, auch mit Rest nach einem Leerzeichen
    (`code-review high` → `/code-review high`), ebenso ein Windows-Pfad, dessen letzter
    Pfadteil einer der beiden Namen ist, mit oder ohne Rest (die MSYS-Umschreibung von
    `/code-review high` unter Git Bash; `\\` zählt wie `/`). Alles andere bleibt, wie es
    ist, etwa „Review ohne /code-review" oder „code-review-light"."""
    match = MSYS_TOOL_RE.fullmatch(tool.replace("\\", "/"))
    return "/" + match[1] + match[2] if match else tool


def _is_code_review(tool: str) -> bool:
    """Ob `tool` /code-review ist: der Name nach `_canonical_tool` ist `CODE_REVIEW` oder
    beginnt mit `CODE_REVIEW` und einem Leerzeichen (`/code-review high`). Nicht
    „/code-reviewer", nicht „Review ohne /code-review". `record` verlangt bei jedem Werkzeug
    außerhalb von `LEVELLESS_TOOLS` eine `stufe`, also auch hier."""
    name = _canonical_tool(tool)
    return name == CODE_REVIEW or name.startswith(CODE_REVIEW + " ")


def _part_finding(item, index: int, packet: dict):
    """Ein Fund in einem Teil-Paket (Spec 30, Teil E): nur mit `rule` aus den Regeln dieses
    Auftrags, die für die Sprache seiner Datei gelten (`rule_sections`, `parts.rule_allowed`;
    ein Plan ohne das Feld prüft gegen `rules`), einer Zeile, `origin`, und `value` oder
    `failure_scenario`. `kind` setzt das Skript auf `struktur`; fehlt `spec_gap` oder ist es
    null, gilt `false`."""
    if not isinstance(item, dict):
        return item
    where = f"Fund {index} (Teil-Paket {packet['id']})"
    allowed = packet.get("rules") or []
    sections = packet.get("rule_sections")
    module = _load_parts() if isinstance(sections, dict) else None
    rule = item.get("rule")
    if not (module.rule_allowed(rule, sections, str(item.get("file"))) if module else rule in allowed):
        raise KitError(f"{where}: rule {rule!r} steht nicht im Auftrag dieses Pakets für "
                       f"{item.get('file')} (Regeln: {', '.join(allowed) or 'keine'}) — nicht angenommen")
    if item.get("line") in (None, ""):
        raise KitError(f"{where} ohne line — ein Teil-Fund nennt eine Zeile")
    if item.get("origin") is None:
        raise KitError(f"{where} ohne origin ({', '.join(FINDING_ORIGINS)})")
    scenario = item.get("failure_scenario")
    if item.get("value") is None and not (isinstance(scenario, str) and scenario.strip()):
        raise KitError(f"{where} ohne value und ohne failure_scenario — eines von beiden ist Pflicht")
    return {**item, "kind": PART_KIND, "spec_gap": False if item.get("spec_gap") is None else item["spec_gap"]}


def record(run_path, packet, tool, payload_path, no_block=False):
    """`record --run <lauf> --packet <id> --tool <werkzeug> [--no-block] <datei>`: das
    Ergebnis eines Pakets annehmen (Spec 26, Ablauf Schritt 4; Spec 28, Ablauf Schritt 4).

    `run_path` ist der Laufordner, `payload_path` das Objekt `{"marke", "stufe", "findings"}`
    (`-`: stdin, als UTF-8), je Fund `file`, `line` (Zahl, Text wie `12-14` oder `L12 bis
    L14`, oder null; gespeichert als Zahl oder `"a-b"`), `summary`, `failure_scenario` und
    optional `evidence` (Text; `_clean_finding`). Eine leere `findings`-Liste ist ein Ergebnis
    ohne Funde. `marke` muss die Marke des Pakets aus `plan.json` sein (`counterparts` hat sie
    vergeben), `stufe` eine aus `LEVELS` — die Stufe, mit der `/code-review` lief; liegt sie
    unter der Stufe des Plans, wird das Ergebnis angenommen und `audit` nennt es unter
    `below_level`. Die Werkzeuge aus `LEVELLESS_TOOLS` (`/security-review`, „Review ohne
    /security-review", „Review ohne /code-review") haben keine Stufe: `stufe` ist dort nicht
    verlangt, eine mitgelieferte wird weder geprüft noch gespeichert (`ignored_level` im
    Rückgabeobjekt, nicht in der Datei), und es gilt die Stufe des Plans. Bei jedem anderen
    Werkzeug ist `stufe` Pflicht. Eine bloße Liste, ein Objekt ohne Marke oder mit der Marke
    eines anderen Pakets, ohne Stufe bei einem Werkzeug außerhalb von `LEVELLESS_TOOLS`, oder
    mit unbekannter Stufe ist ein KitError, nichts wird geschrieben. `no_block=True`
    (`--no-block`) nimmt eine bloße Liste oder ein Objekt ohne passende Marke an (die Stufe
    ist dann optional, aber wenn genannt, gültig) und setzt
    immer `no_block: true`, auch bei passender Marke. Angenommen wird nur, wenn das Paket im
    Plan steht und noch kein Ergebnis hat; sonst — und bei ungültigen Funden oder einem leeren
    Werkzeug — ein KitError, und nichts wird geschrieben. Schreibt unter der Sperre des Plans
    `results/<id>.json` mit `_meta` (`generated`, `run`, `packet` = Paket-ID, `tool`, `plan` =
    `_plan_digest`), `findings` und, soweit vorhanden, `marke`, `level` (die genannte Stufe)
    und `no_block`. `tool` steht dort gekürzt und nach `_canonical_tool` (`code-review` →
    `/code-review`). Rückgabe: das geschriebene Objekt."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    _check_packet_id(packet)
    if not isinstance(tool, str) or not tool.strip() or any(c in tool for c in "\r\n"):
        raise KitError(f"--tool braucht das Werkzeug des Reviews (eine Zeile), nicht {tool!r}")
    tool = _canonical_tool(tool.strip())
    marke, stufe, items, bare = _read_payload(payload_path)
    ignored = None
    if tool in LEVELLESS_TOOLS:
        ignored, stufe = stufe, None
    # `kind` prüft erst der strenge Durchgang unten: In einem Teil-Paket setzt ihn das Skript.
    findings = [_clean_finding({**item, "kind": None} if isinstance(item, dict) else item, i, repo)
                for i, item in enumerate(items, 1)]
    with _plan_lock(directory, run_id):
        plan = _read_plan(directory / "plan.json", run_id)
        ids = [p["id"] for p in plan["packets"]]
        if packet not in ids:
            raise KitError(f"Paket {packet!r} steht nicht im Plan von Lauf {run_id} (Pakete: "
                           f"{', '.join(ids) or 'keine'}) — Ergebnis nicht angenommen")
        target = directory / RESULTS_DIR / f"{packet}.json"
        if os.path.lexists(target):
            raise KitError(f"Paket {packet} von Lauf {run_id} hat schon ein Ergebnis "
                           f"({_shown_path(repo, target)}) — ein zweites wird nicht angenommen")
        spec = plan["packets"][ids.index(packet)]
        expected = spec.get("marker")
        valid = isinstance(marke, str) and marke == expected
        if not no_block:
            if bare:
                raise KitError(f"Ergebnis für Paket {packet} als bloße Liste — erwartet ein "
                               "Objekt {\"marke\", \"stufe\", \"findings\"} mit der Marke aus "
                               f"packets/{packet}.prompt.md; ohne Gegenstellen-Block --no-block "
                               "nennen. Nicht angenommen")
            if not expected:
                raise KitError(f"Paket {packet} hat keine Marke im Plan von Lauf {run_id} — "
                               "erst `counterparts` laufen lassen (oder --no-block). "
                               "Nicht angenommen")
            if not isinstance(marke, str) or not marke:
                raise KitError(f"Ergebnis für Paket {packet} ohne Marke (Zeile `Paket-Marke:` "
                               f"in packets/{packet}.prompt.md) — nicht angenommen")
            if not valid:
                raise KitError(f"Marke {marke!r} gehört nicht zu Paket {packet} — nicht "
                               "angenommen")
            if stufe is None and tool not in LEVELLESS_TOOLS:
                raise KitError(f"Ergebnis für Paket {packet} ohne stufe (die Stufe, mit der "
                               f"{tool} lief: {', '.join(LEVELS)}) — nicht angenommen")
        if stufe is not None and (not isinstance(stufe, str) or stufe not in LEVELS):
            raise KitError(f"stufe {stufe!r} ist keine Stufe aus {', '.join(LEVELS)} — nicht "
                           "angenommen")
        # Erst wenn Paket, Marke und Stufe stimmen, zählen die Felder für die Triage: Wer das
        # falsche Paket nennt, soll das lesen, nicht einen Befund über `kind` oder `rule`.
        if spec.get("part"):
            items = [_part_finding(item, i, spec) for i, item in enumerate(items, 1)]
        findings = [_clean_finding(item, i, repo, strict=True) for i, item in enumerate(items, 1)]
        shown = "-" if str(payload_path) == "-" else _shown_path(repo, payload_path)
        generated = (f"{SCRIPT_CMD} record --run {run_id} --packet {packet} --tool "
                     f"{shlex.quote(tool)}{' --no-block' if no_block else ''} {shlex.quote(shown)}")
        meta = {"generated": generated, "run": run_id, "packet": packet, "tool": tool,
                "plan": _plan_digest(plan, run_id)}
        payload = {"findings": findings}
        if valid:
            payload["marke"] = marke
        if stufe is not None:
            payload["level"] = stufe
        if no_block:
            payload["no_block"] = True
        data = write_json(target, meta, payload)
        if ignored is not None:
            data = {**data, "ignored_level": ignored}
        return data


class _Source(NamedTuple):
    """Ein Fund vor dem Vereinigen: aus dem Ergebnis eines Pakets (`packet`) oder aus
    `file_keys` übernommen (`reused_from`: Lauf-ID des Laufs, der ihn gemeldet hat)."""
    finding: dict
    packet: str | None
    reused_from: str | None


def _results(directory: Path, plan: dict, run_id: str, repo: Path) -> tuple[dict, list]:
    """Angenommene Ergebnisse `{Paket-ID: _Result}` in Plan-Reihenfolge und die übrigen
    Ergebnisdateien als `{"packet", "reason"}` (`stale`): Paket nicht im Plan, oder nach
    `_read_result` nicht angenommen."""
    digest = _plan_digest(plan, run_id)
    ids = [p["id"] for p in plan["packets"]]
    rank = {pid: i for i, pid in enumerate(ids)}
    folder = directory / RESULTS_DIR
    names = sorted((p.name for p in folder.iterdir()
                    if p.suffix == ".json" and not p.name.startswith(".")),
                   key=lambda n: (rank.get(n[:-len(".json")], len(ids)), n)) \
        if folder.is_dir() else []
    accepted, stale = {}, []
    for name in names:
        pid = name[:-len(".json")]
        if pid not in rank:
            stale.append({"packet": pid, "reason": f"Paket steht nicht im Plan von Lauf {run_id}"})
            continue
        found, why = _read_result(folder / name, pid, run_id, digest, repo)
        if found is None:
            stale.append({"packet": pid, "reason": why})
        else:
            accepted[pid] = found
    return {pid: accepted[pid] for pid in ids if pid in accepted}, stale


def _sources(accepted: dict, keyed: dict) -> list:
    """Alle Funde, die in `findings.json` stehen müssen: die der angenommenen Ergebnisse, dann
    die übernommenen aus `file_keys` (Dateien mit `reused_from` und `findings`, dazu die Funde
    ihrer `outside`-Elemente; geprüft von `_checked_plan`), je mit dem Lauf, der ihn gemeldet
    hat (`run` des Funds; fehlt es, der `reused_from` des Eintrags)."""
    out = [_Source(f, pid, None) for pid, result in accepted.items() for f in result.findings]
    for info in keyed.values():
        if isinstance(info.get("reused_from"), str) and isinstance(info.get("findings"), list):
            found = [*info["findings"], *(item["finding"] for item in info.get("outside", []))]
            out += [_Source(dict(f), None, f.get("run", info["reused_from"])) for f in found]
    return out


def _line_span(line):
    """(erste, letzte) Zeile eines Funds — Zahl oder Text nach `LINE_TEXT_RE` — oder None."""
    if isinstance(line, int) and not isinstance(line, bool):
        return line, line
    if isinstance(line, str):
        match = LINE_TEXT_RE.fullmatch(line)
        if match:
            first, last = int(match[1]), int(match[2] or match[1])
            return min(first, last), max(first, last)
    return None


def _span_packets(ranges: list, lines: list) -> set:
    """Pakete, deren Spanne eine der Zeilen `lines` (Paare (erste, letzte), schon gelesen)
    überschneidet; `ranges`: Liste `(Paket, von, bis)` der Datei aus `_plan_spans`."""
    return {pid for pid, a, b in ranges for first, last in lines if a <= last and first <= b}


def _merged(group: list, rank: dict, extra=()) -> dict:
    def joined(field):
        texts = [s.finding.get(field) for s in group]
        texts = list(dict.fromkeys(t for t in texts if isinstance(t, str) and t))
        return MERGE_JOIN.join(texts) if texts else None

    def source(s) -> dict:
        out = {"packet": s.packet, "reused_from": s.reused_from,
               **{k: s.finding.get(k) for k in SOURCE_FIELDS[2:]}}
        if isinstance(s.finding.get("evidence"), str) and s.finding["evidence"]:
            out["evidence"] = s.finding["evidence"]
        return out

    head = group[0].finding
    packets = sorted({s.packet for s in group if s.packet is not None} | set(extra),
                     key=lambda p: rank[p])
    merged = {"file": head["file"], "line": head.get("line"), "summary": joined("summary"),
              "failure_scenario": joined("failure_scenario"), "packets": packets,
              "reused_from": next((s.reused_from for s in group if s.reused_from), None),
              "sources": [source(s) for s in group]}
    evidence = joined("evidence")
    if evidence is not None:
        merged["evidence"] = evidence
    merged.update(_merged_triage_fields([s.finding for s in group]))
    return merged


def _merged_triage_fields(findings: list) -> dict:
    """Die Felder für die Triage im vereinigten Fund (Spec 30, Teil D). `kind` und `rule` sind
    in einer Gruppe gleich (`_merge_sources`); ein Fund aus einem Lauf vor diesen Feldern hat
    `kind: null`. `spec_gap` und `severe` gelten, sobald eine Quelle sie setzt, `origin` ist
    `diff`, sobald eine Quelle `diff` nennt oder keine eines nennt, sonst `vorbestehend`."""
    head = findings[0]
    out = {"kind": head.get("kind")}
    if head.get("rule") is not None:
        out["rule"] = head["rule"]
    if head.get("kind") is None:
        return out
    origins = [f.get("origin") for f in findings if f.get("origin") is not None]
    out["spec_gap"] = any(f.get("spec_gap") is True for f in findings)
    out["origin"] = "vorbestehend" if origins and "diff" not in origins else "diff"
    out["severe"] = any(f.get("severe") is True for f in findings)
    value = next((f["value"] for f in findings if f.get("value") is not None), None)
    if value is not None:
        out["value"] = value
    return out


def _merge_sources(sources: list, rank: dict, plan_spans=None) -> list:
    """Funde derselben Datei mit höchstens `MERGE_LINE_GAP` Zeilen Abstand werden ein Fund —
    nicht verkettet: In Zeilenfolge (Anfang, Ende, Herkunft) eröffnet ein Fund eine Gruppe, und
    ein späterer kommt nur hinein, wenn sein Anfang höchstens `MERGE_LINE_GAP` nach dem Ende
    dieses ersten Funds liegt (dem Anker) oder seine Spanne die eines Glieds der Gruppe
    überschneidet; sonst eröffnet er die nächste. Ein Glied verlängert den Anker nicht. 10, 12
    ist ein Fund; 10, 13, 16 sind zwei (10 und 13, dann 16), obwohl 16 nur drei nach 13 liegt;
    `20-22` und 25 sind einer; 10, `11-40`, 14 sind einer (14 liegt in `11-40`), 10, `11-40`,
    42 zwei. So liegt kein Glied weiter als `MERGE_LINE_GAP` von der Zeile, die der Fund nennt,
    außer es liegt in der Spanne eines anderen Glieds. Ohne Zeile bleibt jeder für sich. Je Fund
    wird die Zeile einmal gelesen (`_line_span`). Sortiert nach Datei, Zeile (ohne Zeile
    zuletzt) und Herkunft. `plan_spans` (Datei → Liste `(Paket, von, bis)`, `_plan_spans`): ein Fund
    in einer Datei mit Spannen gehört dazu dem Paket, dessen Spanne seine Zeile enthält
    (`_span_packets`); ein Fund außerhalb aller Spannen behält nur seine Pakete, ein Fund nur
    aus übernommenen Quellen (ohne `packet`) bekommt kein Spannen-Paket (`packets: []`)."""
    by_file: dict[str, list] = {}
    for order, source in enumerate(sources):
        by_file.setdefault(source.finding["file"], []).append((order, source))
    out = []
    for path in sorted(by_file):
        spans, loose = [], []
        for order, source in by_file[path]:
            span = _line_span(source.finding.get("line"))
            if span is None:
                loose.append([source])
            else:
                spans.append((span, order, source))
        spans.sort(key=lambda t: (t[0], t[1]))
        # Vereinigt wird nur bei gleichem `kind` und gleicher `rule` (Spec 30): Ein Fehler
        # und ein Regelverstoß an derselben Stelle bleiben zwei Funde. Je Art eine offene
        # Gruppe mit ihrem Anker und `reach`, dem spätesten Ende eines Glieds.
        groups: list[list] = []
        member_lines: list[list] = []            # je Gruppe die Zeilen ihrer Glieder
        open_groups: dict[tuple, list] = {}      # Art -> [Index der Gruppe, Anker, reach]
        for span, _order, source in spans:
            sort_of = (source.finding.get("kind"), source.finding.get("rule"))
            current = open_groups.get(sort_of)
            # Nach Anfang sortiert: Überschneidung mit einem Glied, wenn sie bis `reach` beginnt.
            if current and (span[0] - current[1] <= MERGE_LINE_GAP or span[0] <= current[2]):
                groups[current[0]].append(source)
                member_lines[current[0]].append(span)
                current[2] = max(current[2], span[1])
            else:
                groups.append([source])
                member_lines.append([span])
                open_groups[sort_of] = [len(groups) - 1, span[1], span[1]]
        ranges = (plan_spans or {}).get(path, ())
        # Das Spannen-Paket nur zu einer Gruppe mit einer Quelle aus einem Ergebnis dieses
        # Plans: eine nur aus übernommenen Funden behält `packets: []`.
        out += [_merged(group, rank, _span_packets(ranges, lines)
                        if any(s.packet is not None for s in group) else ())
                for group, lines in zip(groups, member_lines)]
        out += [_merged(group, rank) for group in loose]
    return out


def _plan_spans(plan: dict) -> dict:
    """Datei → Liste `(Paket, von, bis)` aller Spannen des Plans, in Plan-Reihenfolge."""
    out: dict[str, list] = {}
    for packet in plan["packets"]:
        for path, ranges in _packet_spans(packet).items():
            out.setdefault(path, []).extend((packet["id"], a, b) for a, b in ranges)
    return out


def _judged_findings(plan: dict, keyed: dict, accepted: dict, given: dict,
                     inherited: dict) -> list:
    """Die vereinigten Funde eines Laufs, je mit seinem Urteil — die eine Rechnung für `merge`
    und `_source_verdicts` (`--since`): `_merge_sources` über `_sources` (angenommene
    Ergebnisse `accepted`, übernommene Funde aus `keyed`), Pakete in Plan-Reihenfolge, mit den
    Spannen des Plans (`_plan_spans`); dazu `verdict` und, wenn genannt, `verdict_evidence`
    nach `_verdict_for` (`given`: die Urteile aus `verdicts/`, `inherited`: `_inherited`)."""
    rank = {p["id"]: i for i, p in enumerate(plan["packets"])}
    merged = _merge_sources(_sources(accepted, keyed), rank, _plan_spans(plan))
    for finding in merged:
        found = _verdict_for(finding, given, inherited)
        if found is not None:
            finding["verdict"] = found[0]
            if found[1]:
                finding["verdict_evidence"] = found[1]
    return merged


def merge(run_path):
    """`merge --run <lauf>`: `findings.json` aus allen angenommenen Ergebnissen und den
    übernommenen Funden des Plans (Spec 26, Ablauf Schritt 5; auch die `outside`-Elemente der
    übernommenen Einträge). Abgestimmt wird nicht: Funde derselben Datei mit höchstens
    `MERGE_LINE_GAP` Zeilen Abstand zum ersten Fund ihrer Gruppe oder in der Spanne eines ihrer
    Glieder werden einer (`_merge_sources`), alle Pakete bleiben. Je Fund `file`, `line` (die
    des ersten), `summary` und `failure_scenario` (verschiedene Texte mit `MERGE_JOIN` verbunden),
    `packets` (Plan-Reihenfolge; `[]` bei nur übernommenen; in einer Datei mit Spannen dazu das
    Paket, dessen Spanne die Zeile enthält — Spec 28), `reused_from` (der Lauf der
    ersten übernommenen Quelle oder null), `evidence` (nur wenn eine Quelle eines trägt: die
    verschiedenen Belege der Quellen wie `summary` mit `MERGE_JOIN` verbunden, in der
    Reihenfolge der Quellen) und `sources` (jeder ursprüngliche Fund mit `packet` oder
    `reused_from` — bei einem übernommenen der Lauf, der ihn gemeldet hat, aus `run` des
    Funds, nicht der `reused_from` des Eintrags in `file_keys`; `_sources` — und seinem
    `evidence`, wenn er eines hat). Dazu `verdict` und `verdict_evidence` (Spec 28, Schritt 6),
    wenn `verdicts/` ein Urteil zu diesem Fund hat (`_load_verdicts`, zugeordnet über
    `_finding_key`, nicht über die Nummer: ändert ein späteres `merge` die Reihenfolge oder
    den Text eines Funds, trifft das Urteil nicht mehr den neuen Fund) oder seine Quellen alle
    übernommen sind und dasselbe Urteil aus dem früheren Lauf tragen (`_verdict_for`); ein
    erneutes `merge` verliert so kein Urteil. Ein Urteil, das von Hand in `findings.json`
    steht, schreibt `merge` nicht weiter — `fix-task` (subagent-dev) liest `findings.json`
    nach `merge`, und `audit` meldet es bis dahin unter `forged_verdicts`. Pakete ohne
    angenommenes Ergebnis fehlen — das meldet `audit`. `_meta` trägt `run` und `plan`
    (`_plan_digest`). Ein Plan, den `_checked_plan` nicht annimmt (auch ein ungültiger
    übernommener Fund), ist ein KitError. Rückgabe: das geschriebene Objekt."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    with _plan_lock(directory, run_id):
        plan, keyed = _checked_plan(directory, run_id)
        accepted, _stale = _results(directory, plan, run_id, repo)
        digest = _plan_digest(plan, run_id)
        merged = _judged_findings(plan, keyed, accepted, _load_verdicts(directory, run_id, digest),
                                  _inherited(directory, keyed))
        _stamp_findings(directory, repo, plan, merged)
        meta = {"generated": f"{SCRIPT_CMD} merge --run {run_id}", "run": run_id,
                "plan": digest}
        return write_json(directory / "findings.json", meta, {"findings": merged})


# Was nur `merge` setzt, nie der Reviewer (Spec 30, Teil D): die Kennung, der Fingerabdruck
# und die Belegstufe eines vereinigten Funds.
STAMP_FIELDS = ("id", "fingerprint", "evidence_level")
IDS_FILE = "ids.json"             # Fund-Schlüssel -> ULID, je Lauf
ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LEVEL_CONFIRMED, LEVEL_OPEN = "B", "C"
TS_DEFINITION_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function\s*\*?\s*([A-Za-z_$][\w$]*)"
    r"|class\s+([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\(|function\b))")
PAS_HEAD_NAME_RE = re.compile(r"^\s*(?:class\s+)?(?:procedure|function|constructor|destructor)\s+([\w.]+)",
                              re.IGNORECASE)
TS_SUFFIXES_FOR_SYMBOL = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")


def new_ulid() -> str:
    """Eine ULID: 48 Bit Zeit in Millisekunden, 80 Bit Zufall, 26 Zeichen Crockford-Base32."""
    number = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "".join(ULID_ALPHABET[(number >> shift) & 31] for shift in range(125, -1, -5))


def _python_symbol(data: bytes, path: str, line: int) -> str | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data, filename=path)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    names, node = [], tree
    while True:
        inner = next((child for child in _definitions_below(node)
                      if min([child.lineno] + [d.lineno for d in child.decorator_list]) <= line
                      <= (child.end_lineno or child.lineno)), None)
        if inner is None:
            return ".".join(names) or None
        names.append(inner.name)
        node = inner


def _definitions_below(node):
    """Die Funktionen und Klassen unter `node`, auch in Blöcken (`if`, `try`, `with`, Schleifen,
    `match`), aber nicht in einer anderen Funktion oder Klasse."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (*_FUNCS, ast.ClassDef)):
            yield child
        elif isinstance(child, (ast.stmt, ast.excepthandler, ast.match_case)):
            yield from _definitions_below(child)


def _last_head_symbol(text: str, line: int, pattern: re.Pattern) -> str | None:
    found = None
    for number, row in enumerate(text.split("\n"), 1):
        if number > line:
            break
        match = pattern.match(row)
        if match:
            found = next(group for group in match.groups() if group)
    return found


def _enclosing_symbol(path: str, data: bytes, line: int) -> str | None:
    """Der Name der Definition, in der `line` liegt: Python über `ast` (innerste Funktion oder
    Klasse, mit den äußeren als `A.b`), Delphi und TypeScript über den letzten Kopf einer
    Definition bis zu dieser Zeile. Andere Sprachen: keiner."""
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in PYTHON_SUFFIXES:
        return _python_symbol(data, path, line)
    if suffix in DELPHI_SUFFIXES:
        return _last_head_symbol(mask_pascal(_pas_text(data)), line, PAS_HEAD_NAME_RE)
    if suffix in TS_SUFFIXES_FOR_SYMBOL:
        return _last_head_symbol(data.decode("utf-8", errors="replace"), line, TS_DEFINITION_RE)
    return None


def finding_fingerprint(finding: dict, repo: Path, target: str = "HEAD") -> str | None:
    """`<kind>|<file>|<symbol>` für einen Fund, oder None, wenn `kind`, die Zeile oder die
    umgebende Definition nicht bestimmbar ist. Gelesen wird der Stand der Datei am Ziel des
    Plans. Der Fingerabdruck ist grob: Er legt einen Fund vor, er sperrt nie."""
    span = _line_span(finding.get("line"))
    if not finding.get("kind") or span is None:
        return None
    try:
        data = _git_bytes(Path(repo), "show", f"{target}:{finding['file']}")
    except KitError:
        return None
    symbol = _enclosing_symbol(finding["file"], data, span[0])
    return f"{finding['kind']}|{finding['file']}|{symbol}" if symbol else None


def _read_ids(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    ids = data.get("ids") if isinstance(data, dict) else None
    return {k: v for k, v in ids.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(ids, dict) else {}


def _stamp_findings(directory: Path, repo: Path, plan: dict, merged: list) -> None:
    """`id`, `fingerprint` und `evidence_level` in jeden vereinigten Fund schreiben. Die `id`
    ist je Schlüssel (`_id_key`) und Lauf dieselbe bei erneutem `merge` (`ids.json`); ein nur
    übernommener Fund behält die aus dem Lauf, der ihn gemeldet hat. Fehlt der Schlüssel in
    einem `ids.json` (eigenes oder des früheren Laufs), gilt dort `_finding_key`, solange ihn
    nur dieser Fund trägt. Stufe B verlangt `verdict: bestätigt` (Bestätigung im frischen
    Kontext), sonst C; Stufe A vergibt das Skript nicht, weil es nichts ausführt."""
    run_id = plan["_meta"]["run"]
    ids = _read_ids(directory / IDS_FILE)
    shared = Counter(_finding_key(finding) for finding in merged)
    for finding in merged:
        key = _id_key(finding)
        if key not in ids:
            old_key = _finding_key(finding)
            lookup = (key, old_key) if shared[old_key] == 1 else (key,)
            earlier = finding.get("reused_from") if not finding.get("packets") else None
            stores = [ids] + ([_read_ids(directory.parent / str(earlier) / IDS_FILE)] if earlier else [])
            found = next((store[name] for store in stores for name in lookup if name in store), None)
            ids[key] = found or new_ulid()
        finding["id"] = ids[key]
        finding["fingerprint"] = finding_fingerprint(finding, repo, plan.get("target") or "HEAD")
        finding["evidence_level"] = LEVEL_CONFIRMED if finding.get("verdict") == "bestätigt" else LEVEL_OPEN
    write_json(directory / IDS_FILE, {"generated": f"{SCRIPT_CMD} merge --run {run_id}", "run": run_id},
               {"ids": {key: ids[key] for key in sorted(ids)}})


def _id_key(finding: dict) -> str:
    """Schlüssel eines Funds in `ids.json`: `_finding_key` mit `kind` und `rule`, weil `merge`
    Funde derselben Stelle mit anderer Art oder Regel getrennt hält."""
    return json.dumps([_finding_key(finding), finding.get("kind"), finding.get("rule")], ensure_ascii=False)


def _source_key(file, packet, reused_from, line, summary, scenario) -> str:
    return json.dumps([file, packet, reused_from, line, summary, scenario], ensure_ascii=False)


def _load_findings(path: Path, run_id: str, digest: str):
    """Die Funde aus `findings.json`, wenn `merge` sie für diesen Plan geschrieben hat, sonst
    None (Datei fehlt, unlesbar, anderer Lauf oder anderer Plan)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list) \
            or not isinstance(data.get("_meta"), dict) or data["_meta"].get("run") != run_id \
            or data["_meta"].get("plan") != digest:
        return None
    return [f for f in data["findings"] if isinstance(f, dict)]


def _merged_findings(path: Path, run_id: str, digest: str) -> list:
    """Die Funde aus `findings.json`, wenn `merge` sie für diesen Plan geschrieben hat, sonst []."""
    return _load_findings(path, run_id, digest) or []


def _finding_key(finding: dict) -> str:
    """Stabile Identität eines vereinigten Funds für sein Urteil: Hash aus `file`, `line`,
    `summary` und `failure_scenario`. Nicht die Nummer in `findings.json`, die sich mit einem
    Ergebnis mehr ändern kann; ändert sich der Text eines Funds, braucht er ein neues Urteil."""
    raw = json.dumps([finding.get("file"), finding.get("line"), finding.get("summary"),
                      finding.get("failure_scenario")], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8", errors="surrogateescape")).hexdigest()[
        :FINDING_KEY_CHARS]


def _verdict_order(meta: dict, data: dict, name: str) -> tuple:
    """Sortierschlüssel „wie neu ist ein Urteil": eines mit `_meta.recorded` (ISO, von
    `verdict`; ohne Zone UTC) nach diesem Zeitpunkt, und jedes davon neuer als alle ohne das
    Feld. Ohne `recorded` (Läufe von vor dieser Regel) gilt deren Regel: die höhere Nummer
    (`number`, sonst die Nummer im Dateinamen `<n>.json`) — nie die mtime, die ein Kopieren
    ändert."""
    recorded = meta.get("recorded")
    if isinstance(recorded, str):
        with contextlib.suppress(ValueError):
            moment = dt.datetime.fromisoformat(recorded)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=dt.timezone.utc)
            return 1, moment.timestamp(), name
    number = data.get("number")
    if isinstance(number, bool) or not isinstance(number, int):
        stem = name[:-len(".json")]
        number = int(stem) if stem.isdigit() else 0
    return 0, number, name


def _given_verdict(item) -> tuple | None:
    """`(Urteil, Beleg oder None)` aus einem Urteils-Objekt (`verdict`, `verdict_evidence`),
    oder None: ein Urteil nicht aus `VERDICTS`, oder `widerlegt` ohne Beleg."""
    if not isinstance(item, dict) or item.get("verdict") not in VERDICTS:
        return None
    evidence = item.get("verdict_evidence")
    evidence = evidence.strip() or None if isinstance(evidence, str) else None
    if item["verdict"] == "widerlegt" and evidence is None:
        return None
    return item["verdict"], evidence


def _verdict_history(directory: Path, run_id: str, digest: str) -> dict:
    """Alle Urteile aus `verdicts/`: `{Fund-Identität: [(Urteil, Beleg oder None), …]}`, das
    geltende zuletzt. Gelesen werden beide Formen: `verdicts/<fund-identität>.json`
    (`verdict`, mit den ersetzten Urteilen unter `history`) und die ältere `verdicts/<n>.json`
    (E8). Angenommen ist eine Datei, die `verdict` für diesen Lauf und diesen Plan geschrieben
    hat (`_meta.run`, `_meta.plan`) mit einer Identität (`finding`) und einem Urteil nach
    `_given_verdict`; alles andere zählt nicht. Bei zwei Urteilen zum selben Fund gilt das
    neuere (`_verdict_order`)."""
    folder = directory / VERDICTS_DIR
    if not folder.is_dir():
        return {}
    found = []
    for path in folder.iterdir():
        if path.suffix != ".json" or path.name.startswith("."):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        meta = data.get("_meta") if isinstance(data, dict) else None
        if not isinstance(meta, dict) or meta.get("run") != run_id or meta.get("plan") != digest \
                or _given_verdict(data) is None or not isinstance(data.get("finding"), str):
            continue
        found.append((_verdict_order(meta, data, path.name), data))
    out: dict[str, list] = {}
    for _order, data in sorted(found, key=lambda item: item[0]):
        earlier = data.get("history") if isinstance(data.get("history"), list) else []
        seen = out.setdefault(data["finding"], [])
        for got in map(_given_verdict, [*earlier, data]):
            if got is not None:
                if got in seen:
                    seen.remove(got)
                seen.append(got)
    return out


def _load_verdicts(directory: Path, run_id: str, digest: str) -> dict:
    """Die geltenden Urteile aus `verdicts/`: `{Fund-Identität: (Urteil, Beleg oder None)}`,
    je das neueste aus `_verdict_history`."""
    return {key: seen[-1] for key, seen in _verdict_history(directory, run_id, digest).items()}


def _source_ident(file, run, source: dict) -> str:
    """Identität einer Quelle über Läufe hinweg: Datei, der Lauf, der sie gemeldet hat,
    `line`, `summary`, `failure_scenario` — so steht sie unter `sources` in `findings.json`
    (mit `reused_from`, sonst der eigene Lauf) und als übernommener Fund im Plan (`run`)."""
    return json.dumps([file, run, source.get("line"), source.get("summary"),
                       source.get("failure_scenario")], ensure_ascii=False)


def _inherited(directory, keyed: dict, seen=frozenset()) -> dict:
    """Die Urteile, die übernommene Funde aus ihrem früheren Lauf mitbringen (`apply_since`):
    `{_source_ident: (Urteil, Beleg oder None)}` über `file_keys[…].findings` und
    `outside[…].finding` (geprüft von `_checked_plan`) — nur die, die ein früherer Lauf selbst
    als geltendes Urteil zu dieser Quelle hat (`_earlier_verdicts`, das letzte der Liste: seine
    Dateien unter `verdicts/` sind die Quelle der Wahrheit, nicht `plan.json`; ein dort schon
    ersetztes Urteil zählt nicht). Gefragt wird der erste Lauf, der die Quelle kennt, in der
    Reihenfolge `reused_chain` (der jüngste zuerst), `reused_from`, der Lauf, der den Fund
    gemeldet hat (`run`). Ein Urteil ohne passende Datei in diesem Lauf, oder dessen Lauf fehlt,
    zählt nicht: der Fund ist offen. `directory`: der Ordner des Laufs, dessen `file_keys` das
    sind; `seen`: die Läufe, die schon geprüft werden (gegen Kreise)."""
    directory = Path(directory)
    seen = seen | {directory.name}
    out, known = {}, {}
    for info in keyed.values():
        earlier = info.get("reused_from")
        if not isinstance(earlier, str) or not isinstance(info.get("findings"), list):
            continue
        for f in [*info["findings"], *(item["finding"] for item in info.get("outside", []))]:
            got = _given_verdict(f)
            if got is None:
                continue
            ident = _source_ident(f["file"], f.get("run", earlier), f)
            asked = [*info.get("reused_chain", []), earlier, f.get("run", earlier)]
            for run in dict.fromkeys(asked):
                if run not in known:
                    known[run] = _earlier_verdicts(directory.parent, run, seen)
                if ident in known[run]:
                    if known[run][ident][-1] == got:
                        out[ident] = got
                    break
    return out


def _earlier_verdicts(cache: Path, run_id: str, seen: frozenset) -> dict:
    """Was ein früherer Lauf `cache/<run_id>/` je Quelle an Urteilen kennt (`_source_verdicts`),
    für die Probe in `_inherited`. Ein Lauf ohne gültige Lauf-ID, ohne Plan, mit einem Plan, den
    `_checked_plan` nicht annimmt, oder einer, der schon geprüft wird (`seen`), kennt keine."""
    if run_id in seen or not RUN_ID_RE.fullmatch(run_id):
        return {}
    directory = cache / run_id
    try:
        plan, keyed = _checked_plan(directory, run_id)
    except KitError:
        return {}
    digest = _plan_digest(plan, run_id)
    accepted = {packet["id"]: result
                for packet, result, _level in _accepted_results(directory, plan, digest)}
    return _source_verdicts(directory, run_id, plan, keyed, accepted, digest, seen)


def _verdict_for(finding: dict, given: dict, inherited: dict):
    """Das Urteil zu einem vereinigten Fund als `(Urteil, Beleg oder None)` oder None: das aus
    `verdicts/` dieses Laufs (`given`, über `_finding_key`); sonst, wenn alle seine Quellen
    übernommen sind und alle dasselbe Urteil mitbringen (`inherited`), dieses — mit den
    verschiedenen Belegen, `MERGE_JOIN` verbunden. Eine neu gemeldete Quelle braucht ein neues
    Urteil."""
    found = given.get(_finding_key(finding))
    if found is not None:
        return found
    sources = finding.get("sources")
    if not isinstance(sources, list) or not sources:
        return None
    got = []
    for source in sources:
        if not isinstance(source, dict) or source.get("packet") is not None \
                or not isinstance(source.get("reused_from"), str):
            return None
        item = inherited.get(_source_ident(finding.get("file"), source["reused_from"], source))
        if item is None:
            return None
        got.append(item)
    if len({v for v, _evidence in got}) != 1:
        return None
    evidence = list(dict.fromkeys(e for _v, e in got if e))
    return got[0][0], MERGE_JOIN.join(evidence) or None


def _source_verdicts(directory: Path, run_id: str, plan: dict, keyed: dict,
                     accepted: dict, digest: str, seen=frozenset()) -> dict:
    """Die Urteile eines früheren Laufs je Quelle (`_source_ident`), für `apply_since` und die
    Probe in `_inherited`: `{Quelle: [(Urteil, Beleg oder None), …]}`, das geltende zuletzt.
    Je vereinigtem Fund (`_judged_findings`, dieselbe Rechnung wie `merge`, nicht aus
    `findings.json` gelesen) für jede seiner Quellen alle Urteile, die `verdicts/` zu ihm hat
    (`_verdict_history`), und sein geltendes (`_verdict_for`); vorne die übernommenen, die
    `_inherited` annimmt. `digest`: der Fingerabdruck seines Plans (`_plan_digest`)."""
    inherited = _inherited(directory, keyed, seen)
    history = _verdict_history(directory, run_id, digest)
    given = {key: items[-1] for key, items in history.items()}
    out = {ident: [item] for ident, item in inherited.items()}
    for finding in _judged_findings(plan, keyed, accepted, given, inherited):
        current = _given_verdict(finding)
        if current is None:
            continue
        for source in finding["sources"]:
            ident = _source_ident(finding["file"], source.get("reused_from") or run_id, source)
            items = out.setdefault(ident, [])
            for got in [*history.get(_finding_key(finding), ()), current]:
                if got in items:
                    items.remove(got)
                items.append(got)
    return out


def _judged_finding(finding: dict, judged: dict) -> dict:
    """`finding` (mit `run`) mit dem geltenden Urteil aus `judged` (`_source_verdicts`, das
    letzte der Liste) als `verdict` und `verdict_evidence`, ohne Urteil ohne beide Felder."""
    out = {k: v for k, v in finding.items() if k not in ("verdict", "verdict_evidence")}
    found = judged.get(_source_ident(out.get("file"), out.get("run"), out))
    if found:
        found = found[-1]
        out["verdict"] = found[0]
        if found[1]:
            out["verdict_evidence"] = found[1]
    return out


def _lost(sources: list, merged: list) -> list:
    """Funde aus den Ergebnissen und aus `file_keys`, die in keinem Eintrag von `findings.json`
    unter `sources` stehen (mit passendem `packets`; eine übernommene Quelle mit ihrem Lauf
    in `reused_from` und nur in einem Eintrag, der selbst `reused_from` trägt)."""
    present = Counter()
    for finding in merged:
        packets = finding.get("packets") if isinstance(finding.get("packets"), list) else []
        for source in finding.get("sources") or ():
            if not isinstance(source, dict):
                continue
            pid, reused = source.get("packet"), source.get("reused_from")
            if (pid is not None and pid not in packets) or \
                    (reused is not None and finding.get("reused_from") is None):
                continue
            present[_source_key(finding.get("file"), pid, reused,
                                *(source.get(k) for k in SOURCE_FIELDS[2:]))] += 1
    lost = []
    for source in sources:
        f = source.finding
        key = _source_key(f["file"], source.packet, source.reused_from,
                          *(f.get(k) for k in SOURCE_FIELDS[2:]))
        if present[key] > 0:
            present[key] -= 1
        else:
            lost.append({"file": f["file"], "line": f.get("line"), "summary": f.get("summary"),
                         "packet": source.packet, "reused_from": source.reused_from})
    return lost


class _RunState(NamedTuple):
    """Was `audit` und der Bericht über einen Lauf wissen (`_run_state`): Plan und `file_keys`
    (`_checked_plan`), Fingerabdruck, angenommene Ergebnisse und `stale` (`_results`), die
    Pakete ohne angenommenes Ergebnis (`missing`), die Funde aus `findings.json` (nur wenn
    `merge` sie für diesen Plan schrieb; ein Urteil darin nur, wenn es zu `verdicts/` passt),
    die verlorenen Funde (`_lost`), `unverified`: bei einem Plan mit `verify: true` die Nummern
    der Funde ohne `evidence` und ohne Urteil (sonst leer), `forged`: die Nummern der Funde,
    deren Urteil in `findings.json` nicht zu `verdicts/` passt, und `stale_verdicts`: die
    Nummern der Funde, deren Urteil es gab, die aber ein neueres haben — `merge` fehlt
    (`_checked_verdicts`)."""
    plan: dict
    keyed: dict
    digest: str
    accepted: dict
    stale: list
    missing: list
    findings: list
    lost: list
    unverified: list = []
    forged: list = []
    stale_verdicts: list = []

    @property
    def gaps(self) -> bool:
        """Die Abdeckungsregel von `audit`: eine Lücke, wenn ein Paket ohne angenommenes
        Ergebnis ist, eine Ergebnisdatei nicht angenommen ist, ein Fund fehlt, ein Urteil in
        `findings.json` nicht zu `verdicts/` passt oder nach einem neueren Urteil `merge` fehlt
        oder (Plan mit `verify: true`) ein Prüfauftrag ohne Urteil ist."""
        return bool(self.missing or self.stale or self.lost or self.unverified or self.forged
                    or self.stale_verdicts)

    def verdict_counts(self) -> tuple:
        """`(bestätigt, widerlegt, unklar, offen)` über die Funde aus `findings.json`; offen
        sind Funde ohne Urteil. Auch ein Fund mit `evidence` braucht eines (Spec 30): Der
        Beleg des Reviewers ersetzt die Bestätigung im frischen Kontext nicht."""
        counts = Counter(f.get("verdict") for f in self.findings)
        return (*(counts[v] for v in VERDICTS), len(self.unverified_findings()))

    def unverified_findings(self) -> list:
        """Die Nummern (1-basiert in `findings.json`) der Funde ohne Urteil."""
        return [n for n, f in enumerate(self.findings, 1) if f.get("verdict") not in VERDICTS]

    def no_block(self) -> list:
        """Pakete mit angenommenem Ergebnis ohne Marke des Pakets, in Plan-Reihenfolge."""
        return [pid for pid, result in self.accepted.items() if result.no_block]

    def below_level(self) -> list:
        """`(Paket, Stufe)` je angenommenes Ergebnis, dessen gespeicherte Stufe unter der des
        Plans (`_review_level`) liegt; bei Fokus security ohne Stufe leer."""
        wanted = _review_level(self.plan)
        if wanted is None:
            return []
        return [(pid, result.level) for pid, result in self.accepted.items()
                if result.level is not None and _below(result.level, wanted)]


def _run_state(directory: Path, run_id: str, repo: Path) -> _RunState:
    """`_RunState` eines Laufs — die eine Rechnung der vorläufigen Abdeckung für `audit` und
    `render_report`. Ruft, wer die Sperre des Plans hält."""
    plan, keyed = _checked_plan(directory, run_id)
    digest = _plan_digest(plan, run_id)
    accepted, stale = _results(directory, plan, run_id, repo)
    missing = [p["id"] for p in plan["packets"] if p["id"] not in accepted]
    findings = _merged_findings(directory / "findings.json", run_id, digest)
    lost = _lost(_sources(accepted, keyed), findings)
    findings, forged, stale_verdicts = _checked_verdicts(
        findings, _verdict_history(directory, run_id, digest), _inherited(directory, keyed))
    state = _RunState(plan, keyed, digest, accepted, stale, missing, findings, lost,
                      forged=forged, stale_verdicts=stale_verdicts)
    return state._replace(unverified=state.unverified_findings() if plan_verify(plan) else [])


def _checked_verdicts(findings: list, history: dict, inherited: dict) -> tuple:
    """Die Urteile in `findings.json` gegen `verdicts/` abgleichen (G2). `history`: alle
    Urteile je Fund-Identität, das geltende zuletzt (`_verdict_history`); `inherited`: die
    übernommenen, die der frühere Lauf belegt (`_inherited`). Ein Fund behält `verdict` und
    `verdict_evidence`, wenn `merge` sie so schreiben würde (`_verdict_for`). Gab es genau
    dieses Urteil (eine Datei in `verdicts/` zu seiner Identität, auch ein ersetztes, oder das
    übernommene), gilt aber inzwischen ein anderes, fehlt nur `merge`: er behält es, und seine
    Nummer steht in der dritten Liste (`stale_verdicts`). Sonst ist es gefälscht: beide Felder
    fallen weg — der Fund gilt als offen —, und seine Nummer (1-basiert) steht in der zweiten
    Liste. Ein Urteil, das nur in `verdicts/` steht (noch ohne `merge`), ändert hier nichts.
    Rückgabe: (Funde, gefälschte Nummern, Nummern ohne `merge`)."""
    given = {key: items[-1] for key, items in history.items()}
    out, forged, stale = [], [], []
    for number, finding in enumerate(findings, 1):
        if "verdict" in finding or "verdict_evidence" in finding:
            have = (finding.get("verdict"), finding.get("verdict_evidence") or None)
            want = _verdict_for(finding, given, inherited)
            before = _verdict_for(finding, {}, inherited)
            if want is not None and have == (want[0], want[1] or None):
                pass
            elif have in history.get(_finding_key(finding), ()) or \
                    (before is not None and have == (before[0], before[1] or None)):
                stale.append(number)
            else:
                forged.append(number)
                finding = {k: v for k, v in finding.items()
                           if k not in ("verdict", "verdict_evidence")}
        out.append(finding)
    return out, forged, stale


def _reviews_line(plan: dict, below=()) -> str:
    """`Reviews: <n> × /code-review <stufe>` (bei Fokus security `SECURITY_REVIEWS`) — dieselbe
    Zeile in der Ausgabe von `plan` und im Bericht; dort mit `below` (`(Paket, Stufe)`) dazu
    `; unter der Stufe: <paket> (<stufe>), …`."""
    level = _review_level(plan)
    tool = SECURITY_REVIEWS if level is None else f"/code-review {level}"
    line = f"Reviews: {len(plan['packets'])} × {tool}"
    if below:
        line += "; unter der Stufe: " + ", ".join(f"{pid} ({lv})" for pid, lv in below)
    return line


def _counted(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _one_line(text) -> str:
    """Text als eine Zeile: Leerraum (auch Zeilenumbrüche) zu einem Leerzeichen."""
    return " ".join(str(text).split())


def _notes_text(plan: dict) -> str:
    """`- Hinweise:` je Eintrag von `notes`: `<paket> <kind>`, Dateien in Klammern, mit `; `
    getrennt, gleiche Einträge einmal; ohne Hinweis `keine`. Lief der Fokus quality ohne
    Teilprüfungen, steht `quality_note` des Plans voran (`Fokus quality: ohne Regel-IDs — …`)."""
    parts = [f"Fokus quality: {plan['quality_note']}"] if plan.get("quality_note") else []
    for note in plan.get("notes") or []:
        part = f"{note['packet']} {note['kind']}"
        if note.get("files"):
            part += f" ({', '.join(note['files'])})"
        if part not in parts:
            parts.append(part)
    return "; ".join(parts) or REPORT_NONE


def _reused_text(keyed: dict) -> str:
    """`- Übernommen (--since):` `<n> Dateien aus <Läufe>, <m> Funde` — n Dateien mit
    `reused_from` in `file_keys`, m ihre übernommenen Funde (`findings` und `outside`, gezählt
    wie in `_sources`); ohne übernommene Datei `keine`."""
    reused = [info for info in keyed.values() if isinstance(info.get("reused_from"), str)]
    if not reused:
        return REPORT_NONE
    runs = ", ".join(sorted({info["reused_from"] for info in reused}))
    found = len(_sources({}, keyed))
    return f"{_counted(len(reused), 'Datei', 'Dateien')} aus {runs}, {_counted(found, 'Fund', 'Funde')}"


def _not_reviewed_text(plan: dict) -> str:
    """`- Nicht geprüft:` zuerst je Grund aus `REPORT_SOURCE_REASONS` die Dateien in Klammern,
    dann je übrigem Grund die Zahl der Dateien, je in der Reihenfolge von `not_reviewed`;
    ohne Eintrag `keine`."""
    files: dict = {}
    for item in plan.get("not_reviewed") or []:
        if isinstance(item, dict):
            files.setdefault(str(item.get("reason")), []).append(str(item.get("file")))
    if not files:
        return REPORT_NONE
    named = [f"{r} ({', '.join(fs)})" for r, fs in files.items() if r in REPORT_SOURCE_REASONS]
    counted = [f"{r} ({len(fs)})" for r, fs in files.items() if r not in REPORT_SOURCE_REASONS]
    return ", ".join(named + counted) + " — Dateien in plan.json not_reviewed"


def _block_count(directory: Path, run_id: str, pid: str) -> str | None:
    """Die Zahl der Gegenstellen aus dem Feld `counterparts: <n>` (`BLOCK_COUNT_FIELD`) der
    Kopfzeile von `packets/<id>.md`, die `write_counterparts` dort speichert, wenn die Zeile
    sonst die Kopfzeile von `counterparts` für diesen Lauf und dieses Paket ist
    (`_packet_header`). Der Fließtext des Blocks zählt dann nicht. Ist die Kopfzeile die alte
    ohne das Feld (ein Lauf vor diesem Stand), gilt die alte Zählzeile des Blocks
    (`OLD_BLOCK_COUNT_RE`). Sonst None: Datei fehlt, nicht lesbar, anderer Lauf oder anderes
    Paket, weder Feld noch Zählzeile (Fokus quality)."""
    try:
        text = (directory / "packets" / f"{pid}.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    first, header = text.split("\n", 1)[0], _packet_header(run_id, pid)
    stem = header.removesuffix(" -->\n")
    match = re.fullmatch(re.escape(stem) + rf" \| {BLOCK_COUNT_FIELD}: ([0-9]+) -->", first)
    if match is None and first + "\n" == header:
        match = OLD_BLOCK_COUNT_RE.search(text)
    return None if match is None else match[1]


def _counterpart_cell(plan: dict, packet: dict, stored, directory: Path, run_id: str) -> str:
    """Spalte Gegenstellen eines Pakets: bei Fokus quality `NOT_COLLECTED_QUALITY`, ein Paket
    nur aus Dateien ohne Sammler `NO_COLLECTOR`, sonst die Zahl aus dem Kopf-Feld
    `| counterparts: <n>` von `packets/<id>.md` (`_block_count`), wenn der Block zu Lauf und
    Paket gehört — die eine Quelle der Zahl: `write_counterparts` filtert einmal (Pfad-Modus,
    Spannen, Delphi-Live-Sammlung) und schreibt das Ergebnis dorthin, der Bericht liest es nur.
    Fehlt der Block (`counterparts` lief noch nicht), zählt die Spalte aus dem Speicher von
    `plan` mit derselben Filterkette wie `write_counterparts` (`_stored_found` mit Spannen,
    im Pfad-Modus `_leaving_path`); fehlt auch der Speicher (`stored` None), `REPORT_NO_DATA`."""
    if plan.get("focus") == "quality":
        return NOT_COLLECTED_QUALITY
    files = [str(f) for f in packet["files"]]
    if not any(_has_collector(f) for f in files):
        return NO_COLLECTOR
    counted = _block_count(directory, run_id, packet["id"])
    if counted is not None:
        return counted
    if stored is None:
        return REPORT_NO_DATA
    spans = _packet_spans(packet)
    entries = _stored_found(stored, files, spans).entries
    if plan.get("mode") == "path":
        entries = _leaving_path(entries, set(files), spans)
    return str(len(entries))


def _finding_line(finding: dict, verify: bool = False) -> str:
    """Fundzeile ``- `datei:zeile` — Zusammenfassung`` (ohne Zeile ``- `datei` — …``); mit
    `verify` (Plan mit `verify: true`) dazu ` [urteil]`, wenn der Fund eines hat."""
    file, line = str(finding.get("file")), finding.get("line")
    where = file if line is None else f"{file}:{line}"
    shown = f" [{finding['verdict']}]" if verify and finding.get("verdict") in VERDICTS else ""
    return f"- `{where}` — {_one_line(finding.get('summary') or '')}{shown}"


def _verdicts_line(state: _RunState) -> str:
    """`- Urteile: <n> bestätigt, <n> widerlegt, <n> unklar, <n> offen` (nur bei `verify: true`)."""
    ok, refuted, unclear, open_ = state.verdict_counts()
    return f"- Urteile: {ok} bestätigt, {refuted} widerlegt, {unclear} unklar, {open_} offen"


def _report_text(directory: Path, run_id: str, state: _RunState) -> str:
    """Der Bericht ohne `## Einordnung` (Spec 28, Ablauf Schritt 7), deterministisch aus Plan,
    Gegenstellen-Speicher, angenommenen Ergebnissen und `findings.json` (`_RunState`):
    Kopfzeile `<!-- skill | schema | generated: python scripts/review_kit.py report --run
    <lauf> | run | range | profile | focus | level | tool -->` (im Pfad-Modus `path: <pfade>`
    statt `range` und der Titel `# deep-review Pfad <pfade>`, bei Teil-Paketen ergänzt um
    `— Teilprüfungen zu <quality_range>`; `level` fehlt bei Fokus
    security; `tool` die Werkzeuge der angenommenen Ergebnisse nach `_canonical_tool`, ohne
    Ergebnis das des Plans), Titel, `Funde: <N>` mit je Fund einer Zeile, Pakettabelle (bei
    einem Paket mit `spans` in der Spalte Dateien `<n> (<datei>:<von>-<bis>)`),
    `- Hinweise:`, `- Übernommen (--since):`, `- Nicht geprüft:`, `- Ohne Block:`,
    `- Urteile: <n> bestätigt, <n> widerlegt, <n> unklar, <n> offen` (nur bei `verify: true`;
    jede Fundzeile trägt dann ihr Urteil als ` [widerlegt]`; offen sind Funde ohne Urteil und
    ohne `evidence`),
    `- Abdeckung: <a>/<b> — vollständig|unvollständig` (nach `_RunState.gaps`), `- Reviews:`
    (`_reviews_line`, mit den Paketen unter der Stufe) und der Hinweis `REPORT_TRUST_NOTE`,
    in derselben Zeile ergänzt um `REPORT_DISCLAIMER` (`--max-findings`), wenn die Kopfzeile
    `/code-review` als Werkzeug nennt (`_is_code_review`, auch `/code-review high`): ein
    angenommenes Ergebnis mit `/code-review` oder,
    ohne angenommenes Ergebnis, ein Plan, der `/code-review` vorsieht (Fokus nicht
    security). Nach `/security-review` oder einem Review im Hauptkontext steht er nicht."""
    plan = state.plan
    level = _review_level(plan)
    tools = list(dict.fromkeys(_canonical_tool(r.tool) for r in state.accepted.values()))
    if not tools:
        tools = [CODE_REVIEW if level is not None else SECURITY_REVIEWS]
    head = {"skill": SKILL_NAME, "schema": SCHEMA_VERSION,
            "generated": f"{REPORT_GENERATED} --run {run_id}", "run": run_id}
    if plan.get("mode") == "path":
        head["path"] = ",".join(plan["paths"])
        title = f"# deep-review Pfad {head['path']}"
        if plan.get("quality_range"):
            title += f" — Teilprüfungen zu {plan['quality_range']}"
    else:
        head["range"] = plan.get("range") or REPORT_NO_DATA
        title = f"# deep-review {head['range']}"
    head.update(profile=plan.get("profile"), focus=plan.get("focus"))
    if level is not None:
        head["level"] = level
    head["tool"] = ", ".join(tools)
    stored = load_collected(directory)
    stored = stored if _collected_matches(plan, stored) else None
    rows = []
    for packet in plan["packets"]:
        result = state.accepted.get(packet["id"])
        shown_spans = _spans_text(packet)
        count = len(packet["files"])
        cells = (packet["id"], f"{count} ({shown_spans})" if shown_spans else count,
                 packet.get("changed_lines", REPORT_NO_DATA),
                 _counterpart_cell(plan, packet, stored, directory, run_id),
                 REPORT_NO_DATA if result is None else len(result.findings))
        rows.append("| " + " | ".join(map(str, cells)) + " |")
    claim = "unvollständig" if state.gaps else "vollständig"
    lines = ["<!-- " + " | ".join(f"{k}: {v}" for k, v in head.items()) + " -->",
             title, "",
             f"Funde: {len(state.findings)}",
             *(_finding_line(f, plan_verify(plan)) for f in state.findings), "",
             *REPORT_TABLE_HEAD, *rows, "",
             f"- Hinweise: {_notes_text(plan)}",
             f"- Übernommen (--since): {_reused_text(state.keyed)}",
             f"- Nicht geprüft: {_not_reviewed_text(plan)}",
             f"- Ohne Block: {', '.join(state.no_block()) or REPORT_NONE}",
             *([_verdicts_line(state)] if plan_verify(plan) else []),
             f"- Abdeckung: {len(state.accepted)}/{len(plan['packets'])} — {claim}",
             f"- {_reviews_line(plan, state.below_level())}", "",
             REPORT_TRUST_NOTE
             + (f" {REPORT_DISCLAIMER}" if any(map(_is_code_review, tools)) else "")]
    return "\n".join(lines) + "\n"


def _locked_report(run_path, write: bool) -> tuple[Path, str]:
    """Der eine Weg zum Bericht für `render_report` und `write_report`: unter der Sperre des
    Plans `_report_text` aus `_run_state` (derselbe Text, gegen den `audit` vergleicht), mit
    `write` atomar nach `report.md` im Laufordner geschrieben. Rückgabe: (Pfad von
    `report.md`, Text)."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    path = directory / REPORT_NAME
    with _plan_lock(directory, run_id):
        text = _report_text(directory, run_id, _run_state(directory, run_id, repo))
        if write:
            _write_text(path, text)
    return path, text


def render_report(run_path):
    """Der Text von `report.md` für den Lauf `run_path` (`_locked_report`); schreibt nichts."""
    return _locked_report(run_path, write=False)[1]


def write_report(run_path):
    """`report --run <lauf>`: `report.md` im Laufordner schreiben (`_locked_report`; atomar,
    ein früherer Bericht wird ersetzt, auch eine angefügte `## Einordnung`). Der Hauptagent
    fügt danach nur einen Abschnitt `## Einordnung` an. Rückgabe: der Pfad."""
    return _locked_report(run_path, write=True)[0]


def _einordnung_lines(free: list) -> list:
    """Die Zeilen der Einordnung (ab `## Einordnung`, ohne die Überschrift) ohne
    HTML-Kommentare: jeder Kommentar `<!-- … -->` (`REPORT_COMMENT_RE`), auch über mehrere
    Zeilen, wird entfernt; seine Zeilenumbrüche bleiben, sodass Text davor und danach je auf
    seiner Zeile bleibt. Ein nicht geschlossenes `<!--` bleibt Text. Gesucht werden `<!--`
    und `-->` nur außerhalb von Inline-Code (`REPORT_CODE_SPAN_RE`, Backtick-Spannen einer
    Zeile): `` `<!--` `` ist Text und beginnt keinen Kommentar."""
    text = "\n".join(free)
    masked = REPORT_CODE_SPAN_RE.sub(lambda m: " " * len(m[0]), text)
    parts, pos = [], 0
    for match in REPORT_COMMENT_RE.finditer(masked):
        parts += [text[pos:match.start()], "\n" * match[0].count("\n")]
        pos = match.end()
    return "".join(parts + [text[pos:]]).split("\n")


def _claims_complete(line: str) -> bool:
    """Ob eine Zeile der Einordnung Vollständigkeit behauptet (G2, eine einfache Regel ohne
    Satzverständnis): Sie enthält eines der Wörter `vollständig`, `fertig`, `komplett` (auch
    mit den Endungen -e, -em, -en, -er, -es) als ganzes Wort, Groß/Klein egal
    (`REPORT_CLAIM_RE`), und enthält nicht zugleich `unvollständig` (`REPORT_GAP_RE`). Nur
    deutsche Wörter: das englische Wort ist das Audit-Feld, das eine Einordnung zitiert. Also:
    „Vollständigkeit", „fertigstellen" und das Wort in „unvollständig" sind keine
    Behauptung; „nicht vollständig" ist eine — wer die Lücke nennt, schreibt „unvollständig". „un-vollständig" gilt nicht als „unvollständig" und
    meldet (entschieden: nur die eine Schreibweise hebt auf). Markdown-Hervorhebung (`*`,
    `_`, `` ` ``) wird vorher entfernt, HTML-Kommentare schon in `_einordnung_lines`."""
    line = REPORT_EMPHASIS_RE.sub("", line)
    return bool(REPORT_CLAIM_RE.search(line)) and not REPORT_GAP_RE.search(line)


def _gap_text(state: _RunState) -> str:
    """Die Lücken des Audits als Text für eine Meldung: `missing: …; stale: …;
    lost_findings: <n>`, nur die belegten Listen."""
    parts = []
    if state.missing:
        parts.append(f"missing: {', '.join(state.missing)}")
    if state.stale:
        parts.append(f"stale: {', '.join(str(s.get('packet')) for s in state.stale)}")
    if state.lost:
        parts.append(f"lost_findings: {len(state.lost)}")
    if state.unverified:
        parts.append(f"unverified: {', '.join(map(str, state.unverified))}")
    if state.forged:
        parts.append(f"forged_verdicts: {', '.join(map(str, state.forged))}")
    if state.stale_verdicts:
        parts.append(f"stale_verdicts: {', '.join(map(str, state.stale_verdicts))} "
                     "(merge fehlt)")
    return "; ".join(parts)


def _report_mismatch(report: Path, shown: str, run_id: str, expected: str,
                     state: _RunState) -> list:
    """Was am Bericht nicht zum neu erzeugten Text `expected` (`_report_text`) passt (Spec 28,
    Contract; ein BOM am Anfang zählt nicht). Verglichen wird Zeile für Zeile alles vor der
    ersten Zeile `## Einordnung` (Leerzeilen am Ende dieses Teils nicht), Text gegen Text;
    die erste abweichende, fehlende oder überzählige Zeile ist ein Eintrag. Ab `## Einordnung`
    ist der Bericht frei. Ein Bericht, dessen Zeile 1 nicht `generated: python
    scripts/review_kit.py report` trägt — etwa einer aus Spec 26, den der Hauptagent nach
    `assets/report-template.md` schrieb —, wird nicht mehr mit Mustern gelesen: Er ist ein
    Eintrag, der `report --run <lauf>` nennt; der Lauf selbst bleibt prüfbar, sobald das
    Skript den Bericht neu schreibt.

    Im freien Teil gilt zweierlei (G2), beides auf seinen Zeilen ohne HTML-Kommentare
    (`_einordnung_lines`, auch mehrzeilige Kommentare). Meldet das Audit eine Lücke
    (`missing`, `stale`, `lost_findings`; `_RunState.gaps`), ist jede Zeile, die
    Vollständigkeit behauptet (`_claims_complete`: „vollständig", „fertig", „komplett"
    ohne „unvollständig" in derselben Zeile), ein Eintrag. Und im
    Anti-Zeremonie-Fall (`split: false`) hat er höchstens `EINORDNUNG_MAX_LINES` Textzeilen:
    gezählt wird nach der Überschrift `## Einordnung`, ohne sie und ohne Zeilen, die nach dem
    Entfernen der Kommentare leer sind. Der Teil davor ist durch den Vergleich festgelegt;
    wachsen kann nur die Einordnung, und nur sie zählt."""
    try:
        text = report.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [f"Bericht fehlt: {shown} — `{REPORT_GENERATED} --run {run_id}` schreibt ihn"]
    except (OSError, UnicodeDecodeError) as exc:
        return [f"Bericht {shown} nicht lesbar: {exc}"]
    lines = text.removeprefix("﻿").splitlines()
    out = []
    if not lines or f"generated: {REPORT_GENERATED} " not in lines[0]:
        out.append(f"Bericht nicht von `{REPORT_GENERATED}` (Kopfzeile ohne generated: "
                   f"{REPORT_GENERATED} …, etwa ein Bericht aus Spec 26) — "
                   f"`{REPORT_GENERATED} --run {run_id}` schreibt ihn neu")
    else:
        cut = next((i for i, line in enumerate(lines) if line.strip() == REPORT_FREE_HEADING),
                   len(lines))
        have, want = lines[:cut], expected.splitlines()
        while have and not have[-1].strip():
            have.pop()
        for i in range(max(len(have), len(want))):
            if i < len(have) and i < len(want) and have[i] == want[i]:
                continue
            where = f"Bericht weicht von `{REPORT_GENERATED} --run {run_id}` ab, Zeile {i + 1}"
            if i >= len(have):
                out.append(f"{where}: fehlt, erwartet {want[i]!r}")
            elif i >= len(want):
                out.append(f"{where}: zu viel vor `{REPORT_FREE_HEADING}`: {have[i]!r}")
            else:
                out.append(f"{where}: erwartet {want[i]!r}, steht {have[i]!r}")
            break
        free = _einordnung_lines(lines[cut + 1:])
        for line in free if state.gaps else ():
            if _claims_complete(line):
                out.append(f"`{REPORT_FREE_HEADING}` behauptet Vollständigkeit "
                           f"({line.strip()!r}), obwohl das Audit Lücken meldet "
                           f"({_gap_text(state)}) — dort „unvollständig“ mit den Lücken "
                           "nennen")
        counted = sum(bool(line.strip()) for line in free)
        if state.plan.get("split") is False and counted > EINORDNUNG_MAX_LINES:
            out.append(f"`{REPORT_FREE_HEADING}` hat {counted} Textzeilen, erlaubt sind "
                       f"{EINORDNUNG_MAX_LINES} (Überschrift, Leerzeilen und HTML-Kommentare "
                       "nicht gezählt; ein Paket, Anti-Zeremonie-Fall)")
    return out


def audit(run_path, report_path):
    """`audit --run <lauf> [--report <datei>]`: Abdeckung, verlorene Funde und Bericht prüfen
    (G2) und `audit.json` schreiben (Spec 26, Ablauf Schritt 6; Spec 28, Ablauf Schritt 7).

    `coverage`: `{"covered": Pakete mit angenommenem Ergebnis, "total": Pakete des Plans}` —
    die Abdeckung, die Bericht und Übergabe nennen. `missing`: Pakete des Plans ohne
    angenommenes Ergebnis (Plan-Reihenfolge; bei
    `packets: []` leer). `stale`: Ergebnisdateien unter `results/`, die nicht angenommen sind
    — Paket nicht im Plan, anderer Lauf, anderes Paket, anderer Plan (`_meta.plan`),
    unlesbar oder ungültig —, je `{"packet", "reason"}`; ihr Paket steht dann auch unter
    `missing`. `lost_findings`: Funde der angenommenen Ergebnisse und die übernommenen aus
    `file_keys` (`--since`, auch die `outside`-Elemente; `_sources`), die in `findings.json`
    fehlen (`_lost`; ein `findings.json` zu
    einem anderen Plan zählt als leer), je `{"file", "line", "summary", "packet",
    "reused_from"}`. Diese Rechnung (`_run_state`) teilt `audit` mit `render_report`.
    `report_mismatch`: wo der Bericht vor `## Einordnung` vom neu erzeugten Text abweicht,
    dazu ab `## Einordnung` „vollständig" bei einer Lücke und die Längengrenze der Einordnung
    (`_report_mismatch`; ein Bericht aus Spec 26 ohne die Kopfzeile
    von `report` ist ein Eintrag, kein Absturz; `report_path` None: `report.md` im
    Laufordner; ein relativer `report_path` gilt einmal ab
    dem Arbeitsverzeichnis, gelesen wird dieser Pfad, und `_meta.report` nennt ihn repo-relativ
    oder, außerhalb des Repos, absolut). `unverified` (Spec 28, Schritt 6; nur bei einem Plan mit
    `verify: true` im Objekt) die Nummern der Funde in `findings.json` ohne `evidence` und ohne Urteil
    (Prüfauftrag ohne Urteil; `verdict`, danach `merge`). `forged_verdicts` die Nummern der
    Funde, deren Urteil in `findings.json` nicht zu `verdicts/` passt (`_checked_verdicts`,
    etwa von Hand geschrieben); sie gelten als offen, bis `merge` `findings.json` neu
    schreibt — `fix-task` (subagent-dev) liest `findings.json` nach `merge`. `stale_verdicts`
    die Nummern der Funde, deren Urteil es in `verdicts/` gab (oder übernommen), die aber
    inzwischen ein neueres haben: `merge` fehlt, keine Fälschung. `complete` ist wahr nur,
    wenn diese sieben Listen leer sind. Dazu zwei Auskünfte, die `complete` nicht ändern
    (Spec 28, Contract): `no_block`,
    die Pakete mit angenommenem Ergebnis ohne Marke des Pakets (`record --no-block`, auch ein
    Ergebnis aus Spec 26), und `below_level`, die Pakete, deren gespeicherte Stufe unter der
    des Plans (`_review_level`; bei Fokus security ohne Stufe immer leer) liegt; beide in
    Plan-Reihenfolge. Ein Plan, den `_checked_plan` nicht annimmt, ist ein KitError. Rückgabe: das
    geschriebene Objekt."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    report = directory / REPORT_NAME if report_path is None else Path(os.path.abspath(report_path))
    shown = _shown_path(repo, report)
    with _plan_lock(directory, run_id):
        state = _run_state(directory, run_id, repo)
        expected = _report_text(directory, run_id, state)
        mismatch = _report_mismatch(report, shown, run_id, expected, state)
        command = f"{SCRIPT_CMD} audit --run {run_id}"
        if report_path is not None:
            command += f" --report {shlex.quote(shown)}"
        meta = {"generated": command, "run": run_id, "plan": state.digest, "report": shown}
        payload = {"complete": not (state.gaps or mismatch),
                   "coverage": {"covered": len(state.accepted),
                                "total": len(state.plan["packets"])},
                   "missing": state.missing, "stale": state.stale, "lost_findings": state.lost,
                   **({"unverified": state.unverified} if plan_verify(state.plan) else {}),
                   "forged_verdicts": state.forged, "stale_verdicts": state.stale_verdicts,
                   "report_mismatch": mismatch, "no_block": state.no_block(),
                   "below_level": [pid for pid, _level in state.below_level()]}
        return write_json(directory / "audit.json", meta, payload)


def _verify_header(run_id: str, number: int, key: str) -> str:
    """Kopfzeile eines Prüfauftrags: Nummer des Funds und seine Identität (`_finding_key`)."""
    return (f"<!-- skill: {SKILL_NAME} | schema: {SCHEMA_VERSION} | generated: {SCRIPT_CMD} "
            f"verify --run {run_id} | finding: {number} | key: {key} -->\n")


def _verify_commit(plan: dict, finding: dict) -> str:
    """Der Commit, an dem der Prüfer liest: `bis` des Pakets (Hilfscommit mit dem Baum des
    Ziels), das den Fund trägt, wenn `plan.json` seinen Bereich kennt, sonst das Ziel."""
    ranges = {p["id"]: p.get("range") for p in plan["packets"]}
    for pid in finding.get("packets") or []:
        rng = ranges.get(pid)
        if isinstance(rng, str) and ".." in rng and rng.rpartition("..")[2]:
            return rng.rpartition("..")[2]
    return plan["target"]


def _verify_order(run_id: str, plan: dict, number: int, finding: dict) -> str:
    where = finding.get("file")
    line = finding.get("line")
    scenario = _one_line(finding.get("failure_scenario") or "(kein Szenario genannt)")
    key = _finding_key(finding)
    return (_verify_header(run_id, number, key)
            + f"# Prüfauftrag {number}: {where}\n\n"
            "Ein anderer Reviewer hat hier einen Fehler behauptet. Du prüfst die Behauptung "
            "unabhängig: Lies den Code selbst, bestätige oder widerlege sie mit einem "
            "konkreten Ablauf (Eingabe, Pfad durch den Code, Ergebnis).\n\n"
            f"- Datei: `{where}`\n"
            f"- Zeile: {'(nicht genannt)' if line is None else line}\n"
            f"- Commit: `{_verify_commit(plan, finding)}` (lies den Stand dieses Commits, "
            "etwa mit `git show <commit>:<datei>`)\n"
            f"- Szenario laut Reviewer: {scenario}\n"
            f"- Schlüssel des Funds: `{key}` (gib ihn unverändert zurück)\n\n"
            "## Grenzen\n\n"
            f"- Schreibe nur unter `{VERIFY_DIR}/{key}/work/` (im Laufordner); sonst "
            "schreibst du nirgends.\n"
            "- Startest du Python, dann nur mit `-I`; Code aus dem Repo importierst oder "
            "startest du nicht, du liest ihn.\n\n"
            "## Rückgabeformat\n\n"
            "Antworte nur mit einem JSON-Objekt:\n\n"
            "```json\n"
            f'{{"key": "{key}", "urteil": "bestätigt|widerlegt|unklar", "beleg": "..."}}\n'
            "```\n\n"
            "- `key`: Pflicht, der Schlüssel oben — an ihm hängt dein Urteil, nicht an der "
            "Nummer des Auftrags.\n"
            "- `bestätigt`: Der Ablauf tritt ein; `beleg` nennt ihn mit `Datei:Zeile`.\n"
            "- `widerlegt`: Der Ablauf tritt nicht ein; `beleg` ist Pflicht und nennt, was "
            "ihn verhindert (zitierte Zeilen mit `Datei:Zeile` oder Befehl und Ausgabe).\n"
            "- `unklar`: Du kannst weder bestätigen noch widerlegen; `beleg` sagt, woran es "
            "fehlt.\n")


def write_verify(run_path):
    """`verify --run <lauf>`: je Fund in `findings.json` ohne `evidence` den Prüfauftrag
    `verify/<n>.md` schreiben (Spec 28, Ablauf Schritt 6). `n` ist die 1-basierte Nummer des
    Funds in `findings.json`. Der Auftrag trägt die HTML-Kopfzeile (E3) mit
    `key: <fund-identität>` (`_finding_key`), Datei, Zeile, `failure_scenario`, den Schlüssel
    des Funds, den Commit (`_verify_commit`: `bis` des Pakets, sonst das Ziel), die
    Schreibgrenze `verify/<fund-identität>/work/` (je Fund, nicht je Nummer: nach einer
    Neunummerierung findet kein Prüfer die Dateien eines anderen Funds), `-I` für Python und
    das Rückgabeformat `{"key", "urteil", "beleg"}` mit dem Schlüssel — `verdict` hängt das
    Urteil an diesen Schlüssel, nicht an die Nummer. Ohne `summary`, damit der Prüfer die
    Behauptung nicht abschreibt. Funde mit `evidence` gelten als belegt und bekommen keinen
    Auftrag; im Bericht zählen sie nicht unter „offen". Ebenso Funde, die schon ein Urteil
    haben (`_verdict_for`: in `verdicts/`, auch vor dem nächsten `merge`, oder aus dem früheren
    Lauf übernommen); ein `unklar` prüft nach, wer `verdict` mit dessen Schlüssel erneut
    aufruft. Ohne `findings.json` zu diesem Plan (erst `merge`) ein KitError. Die Aufträge sind nicht an
    `verify: true` im Plan gebunden; nur `audit` und der Bericht verlangen die Urteile erst
    dann. Vorher werden alle alten Aufträge `verify/<n>.md` gelöscht (die Arbeitsordner
    bleiben), damit nur die Aufträge des jetzigen Stands liegen.
    Rückgabe: die geschriebenen Pfade."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    with _plan_lock(directory, run_id):
        plan, keyed = _checked_plan(directory, run_id)
        digest = _plan_digest(plan, run_id)
        findings = _load_findings(directory / "findings.json", run_id, digest)
        if findings is None:
            raise KitError(f"findings.json von Lauf {run_id} fehlt oder gehört zu einem "
                           f"anderen Plan — erst `{SCRIPT_CMD} merge --run {run_id}`")
        given = _load_verdicts(directory, run_id, digest)
        inherited = _inherited(directory, keyed)
        orders = directory / VERIFY_DIR
        if orders.is_dir():
            for old in orders.iterdir():
                if VERIFY_ORDER_RE.fullmatch(old.name) and not old.is_dir():
                    old.unlink()
        written = []
        for number, finding in enumerate(findings, 1):
            # Auch ein Fund mit `evidence` bekommt einen Prüfauftrag (Spec 30): Stufe B
            # verlangt die Bestätigung im frischen Kontext, nicht den Beleg des Reviewers.
            if _verdict_for(finding, given, inherited) is not None:
                continue
            path = directory / VERIFY_DIR / f"{number}.md"
            _write_text(path, _verify_order(run_id, plan, number, finding))
            written.append(path)
        return written


def verdict(run_path, payload_path, number=None):
    """`verdict --run <lauf> [--number <n>] <datei|->`: das Urteil eines Prüfers annehmen
    (Spec 28, Ablauf Schritt 6). `payload_path` ist das Objekt
    `{"key": "<fund-identität>", "urteil": "bestätigt|widerlegt|unklar", "beleg": "..."}`,
    wie der Prüfauftrag es verlangt: Der Fund ist der mit diesem Schlüssel (`_finding_key`),
    gleich an welcher Stelle er inzwischen in `findings.json` steht; `number` zählt dann nicht.
    Ein `key`, den kein Fund in `findings.json` hat, ist ein KitError. Fehlt `key`, ist
    `number` Pflicht und meint den Fund, für den `verify` den Auftrag `verify/<n>.md` schrieb
    (`key` in dessen Kopfzeile, `_order_key`), auch wenn ein `merge` seither neu nummeriert
    hat; nur ohne diesen Auftrag Fund `n` der aktuellen `findings.json`. Ein anderes Urteil,
    `widerlegt` ohne nichtleeren `beleg` (der Beleg wie `evidence`), ein `key`, der kein Text
    ist, kein Objekt, eine unbekannte Nummer oder ein Auftrag zu einem Fund, den
    `findings.json` nicht mehr hat, ist ein KitError, nichts wird geschrieben. Geschrieben
    wird `verdicts/<fund-identität>.json` mit `_meta` (`generated`, `run`, `plan`, `recorded`:
    Zeitpunkt in UTC), `number` (die jetzige Nummer des Funds), `finding` (die Identität),
    `verdict` und, wenn genannt, `verdict_evidence`. Ein zweites Urteil zum selben Fund
    ersetzt das erste (ein `unklar` darf nachgeprüft werden); das ersetzte steht danach unter
    `history` (`_verdict_history`), damit `audit` ein Urteil in `findings.json` von vor dem
    letzten `merge` nicht für gefälscht hält. Ein Urteil zu einem anderen Fund berührt es
    nie. Das Urteil kommt erst mit dem nächsten `merge` in `findings.json`. Rückgabe: das
    geschriebene Objekt."""
    directory = Path(run_path)
    repo, run_id = _layout(directory)
    data = _read_json(payload_path)
    if not isinstance(data, dict):
        raise KitError('Urteil muss ein Objekt {"key", "urteil", "beleg"} sein')
    given, evidence, key = data.get("urteil"), data.get("beleg"), data.get("key")
    if given not in VERDICTS:
        raise KitError(f"urteil {given!r} ist keines aus {', '.join(VERDICTS)} — nicht angenommen")
    if evidence is not None and not isinstance(evidence, str):
        raise KitError("beleg muss Text sein — nicht angenommen")
    if key is not None and not isinstance(key, str):
        raise KitError("key muss der Schlüssel aus dem Prüfauftrag sein (Text) — nicht angenommen")
    evidence = (evidence or "").strip()
    if given == "widerlegt" and not evidence:
        raise KitError("widerlegt braucht einen beleg (zitierte Zeilen mit Datei:Zeile oder "
                       "Befehl und Ausgabe) — nicht angenommen")
    if key is None and number is None:
        raise KitError('Urteil ohne "key": --number <n> nennen (Fund n der aktuellen '
                       "findings.json) oder den Schlüssel aus dem Prüfauftrag zurückgeben")
    with _plan_lock(directory, run_id):
        plan, _keyed = _checked_plan(directory, run_id)
        digest = _plan_digest(plan, run_id)
        findings = _load_findings(directory / "findings.json", run_id, digest)
        if findings is None:
            raise KitError(f"findings.json von Lauf {run_id} fehlt oder gehört zu einem "
                           f"anderen Plan — erst `{SCRIPT_CMD} merge --run {run_id}`")
        keys = [_finding_key(f) for f in findings]
        if key is None:
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise KitError(f"Fund {number!r} gibt es nicht: Nummern ab 1")
            key = _order_key(directory, run_id, number)
            if key is None:
                if number > len(findings):
                    raise KitError(f"Fund {number!r} gibt es nicht: findings.json von Lauf "
                                   f"{run_id} hat {len(findings)} Fund(e), Nummern ab 1")
                key = keys[number - 1]
        if key not in keys:
            raise KitError(f"Schlüssel {key} gehört zu keinem Fund in findings.json von Lauf "
                           f"{run_id} — erst `{SCRIPT_CMD} verify --run {run_id}`, dann den "
                           "neuen Auftrag prüfen")
        shown = "-" if str(payload_path) == "-" else _shown_path(repo, payload_path)
        meta = {"generated": f"{SCRIPT_CMD} verdict --run {run_id} {shlex.quote(shown)}",
                "run": run_id, "plan": digest, "recorded": _now().isoformat()}
        payload = {"number": keys.index(key) + 1, "finding": key, "verdict": given}
        if evidence:
            payload["verdict_evidence"] = evidence
        target = directory / VERDICTS_DIR / f"{key}.json"
        earlier = _replaced_verdicts(target, run_id, digest)
        if earlier:
            payload["history"] = earlier
        return write_json(target, meta, payload)


def _order_key(directory: Path, run_id: str, number: int):
    """Die Fund-Identität aus der Kopfzeile von `verify/<number>.md`, wenn `verify` den
    Auftrag für diesen Lauf geschrieben hat (`VERIFY_KEY_RE`, gleiche Nummer); sonst None."""
    try:
        with (directory / VERIFY_DIR / f"{number}.md").open(encoding="utf-8") as handle:
            head = handle.readline()
    except (OSError, UnicodeDecodeError):
        return None
    match = VERIFY_KEY_RE.search(head)
    if match is None or int(match[1]) != number or f"verify --run {run_id} |" not in head:
        return None
    return match[2]


def _replaced_verdicts(path: Path, run_id: str, digest: str) -> list:
    """Die Urteile, die ein neues Urteil in `path` ersetzt: dessen `history` und es selbst, je
    `{"verdict", "verdict_evidence"?, "recorded"?}` — nur, wenn `verdict` die Datei für diesen
    Lauf und Plan schrieb; sonst []."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    meta = data.get("_meta") if isinstance(data, dict) else None
    if not isinstance(meta, dict) or meta.get("run") != run_id or meta.get("plan") != digest:
        return []
    out = [h for h in data.get("history") or () if _given_verdict(h) is not None] \
        if isinstance(data.get("history"), list) else []
    if _given_verdict(data) is not None:
        out.append({k: v for k, v in (("verdict", data["verdict"]),
                                      ("verdict_evidence", data.get("verdict_evidence")),
                                      ("recorded", meta.get("recorded"))) if v is not None})
    return out


# --- Kommandozeile ---------------------------------------------------------------------------

def _cmd_plan(args) -> int:
    if args.profile == "checkpoint" and args.soll_file is None:
        # SINCE_PROFILES setzt voraus, dass jeder checkpoint-Lauf ein Soll hatte.
        raise KitError("Profil checkpoint braucht --soll-file <datei> (das Soll des Bereichs)")
    if args.path is not None:
        # Pfad-Modus: keine Folgeläufe (eine Datei ist dort ganz neu, eine Kette über
        # Basis-Stände gibt es nicht) und feste Grenzwerte.
        if args.since is not None:
            raise KitError("--since gilt nur mit --range; der Pfad-Modus prüft einen Stand "
                           "ohne frühere Läufe")
        if args.split_at is not None:
            raise KitError(f"--split-at gilt nur mit --range; der Pfad-Modus teilt ab "
                           f"PATH_SPLIT_AT = {PATH_SPLIT_AT} Zeilen")
    elif args.target is not None:
        raise KitError("--target gilt nur mit --path; im Bereichsmodus nennt --range das Ziel")
    repo = _toplevel(args.repo)
    since, passed = None, []
    if args.since is not None:
        since = [s.strip() for s in args.since.split(",") if s.strip()]
        if not since:
            raise KitError("--since braucht mindestens eine Lauf-ID")
        for earlier in since:
            _check_run_id(earlier)
            if not (run_dir(repo, earlier) / "plan.json").is_file():
                raise KitError(f"Lauf {earlier} hat keinen Plan ({CACHE_DIR / earlier / 'plan.json'})"
                               " — --since nennt nur vorhandene Läufe")
    soll = None
    if args.soll_file is not None:
        # Einmal ab dem Arbeitsverzeichnis aufgelöst; gespeichert repo-relativ oder absolut.
        soll_path = Path(os.path.abspath(args.soll_file))
        if not soll_path.is_file():
            raise KitError(f"--soll-file {args.soll_file}: Datei fehlt ({soll_path})")
        soll = _shown_path(repo, soll_path)
    ignore = repo / CACHE_DIR / CACHE_IGNORE
    fresh = not os.path.lexists(ignore)
    if args.path is not None:
        plan = build_path_plan(repo, args.path, args.profile, args.focus, args.with_tests,
                               level=args.level, target=args.target,
                               verify=True if args.verify else None)
    else:
        try:
            plan = build_plan(repo, args.rng, args.profile, args.focus, args.split_at,
                              args.with_tests, args.level, True if args.verify else None)
        except NoPartsDue as due:
            for part in due.parts:
                print(f"Teil {part['name']}: läuft nicht — {part['reason']}")
            print(f"{due} — kein Lauf, keine Pakete")
            return 0
        if plan.get("parts") and since:
            shutil.rmtree(run_dir(repo, plan["_meta"]["run"]), ignore_errors=True)
            raise KitError("--since gilt nicht mit Teilprüfungen (Fokus quality): Ein Teil-Paket "
                           "prüft den Stand am Ziel ohne frühere Läufe")
    # build_plan legt die .gitignore des Cache-Ordners an, wenn sie fehlte; das sagt plan.
    created = fresh and os.path.lexists(ignore)
    run_id = plan["_meta"]["run"]
    directory = run_dir(repo, run_id)
    try:
        if since:
            plan = plan_since(repo, run_id, since, passed)
        if soll is not None:
            with _plan_lock(directory, run_id):
                path, plan = _load_plan(repo, run_id)
                plan["_meta"] = {**plan["_meta"], "soll_file": soll, "generated":
                                 f"{plan['_meta']['generated']} --soll-file {shlex.quote(soll)}"}
                plan = _write_plan(path, plan)
    except BaseException:
        # Kein halber Lauf: build_plan hat noch keine Refs gebaut, der Ordner ist alles.
        shutil.rmtree(directory, ignore_errors=True)
        if created:
            print(CACHE_CREATED)        # die Datei bleibt, auch ohne Lauf
        raise
    print(f"Lauf: {run_id}")
    print(f"Plan: {(CACHE_DIR / run_id / 'plan.json').as_posix()}")
    if created:
        print(CACHE_CREATED)
    where = (f"Pfad: {','.join(plan['paths'])} · Ziel {plan['target'][:SHORT_SHA_LEN]}"
             if plan.get("mode") == "path" else f"Bereich: {plan['range']}")
    print(f"{where} · Profil {plan['profile']} · Fokus {plan['focus']} · "
          f"split: {'true' if plan['split'] else 'false'} · {plan['changed_lines']} Zeilen")
    for part in plan.get("parts", []):
        print(f"Teil {part['name']}: {'läuft' if part['runs'] else 'läuft nicht'} — {part['reason']}")
    if plan.get("parts"):
        print(f"Messwerte: {plan.get('metrics')}")
    if plan.get("quality_note"):
        print(f"Fokus quality: {plan['quality_note']}")
    for packet in plan["packets"]:
        shown_spans = _spans_text(packet)
        print(f"{packet['id']}: {len(packet['files'])} Datei(en), {packet['changed_lines']} Zeilen"
              + (f", Spanne {shown_spans}" if shown_spans else ""))
    if not plan["packets"]:
        print("Pakete: keine — alle Dateien übernommen")
    print(_reviews_line(plan))
    reused = [p for p, info in plan["file_keys"].items() if info.get("reused_from")]
    if reused:
        print(f"Übernommen (--since): {len(reused)} Datei(en)")
    # Je übergangenem --since-Lauf eine Zeile mit Grund: sonst zahlt der Nutzer ein volles
    # Review, ohne zu sehen, warum nichts übernommen wurde.
    for item in passed:
        what = item.run if item.packet is None else f"{item.run} {item.packet}"
        print(f"Übergangen: {what} ({item.why})")
    if plan["not_reviewed"]:
        print(f"Nicht reviewt: {len(plan['not_reviewed'])} Datei(en)")
    return 0


def _cmd_counterparts(args) -> int:
    repo = _toplevel(args.repo)
    for item in write_counterparts(repo, args.run):
        print(f"{item['packet']}: {item['range']} · {item['prompt']} · "
              f"{item['counterparts']} Gegenstellen, {item['shown']} gezeigt, "
              f"{item['unresolved']} nicht aufgelöst")
        if item["prompt_chars"] > PROMPT_WARN_CHARS:
            # Ein Hinweis, kein Abbruch: ein einzelnes Read schneidet so eine Datei ab.
            print(f"  Hinweis: {item['prompt']} hat {item['prompt_chars']} Zeichen (über "
                  f"{PROMPT_WARN_CHARS}) — der Reviewer liest sie in Teilen bis zur letzten "
                  "Zeile (Paket-Marke).")
    return 0


def _cmd_record(args) -> int:
    repo = _toplevel(args.repo)
    data = record(run_dir(repo, _check_run_id(args.run)), args.packet, args.tool, args.payload,
                  args.no_block)
    print(f"{args.packet}: {len(data['findings'])} Fund(e) angenommen"
          f"{' (ohne Gegenstellen-Block)' if data.get('no_block') else ''} → "
          f"{(CACHE_DIR / args.run / RESULTS_DIR / f'{args.packet}.json').as_posix()}")
    if "ignored_level" in data:
        print(f"stufe {data['ignored_level']!r} ignoriert: {data['_meta']['tool']} hat keine Stufe")
    return 0


def _cmd_merge(args) -> int:
    repo = _toplevel(args.repo)
    data = merge(run_dir(repo, _check_run_id(args.run)))
    print(f"findings.json: {len(data['findings'])} Fund(e) → "
          f"{(CACHE_DIR / args.run / 'findings.json').as_posix()}")
    return 0


def _cmd_verify(args) -> int:
    repo = _toplevel(args.repo)
    directory = run_dir(repo, _check_run_id(args.run))
    written = write_verify(directory)
    for path in written:
        print(f"{(CACHE_DIR / args.run / VERIFY_DIR / path.name).as_posix()}")
    print(f"verify: {_counted(len(written), 'Prüfauftrag', 'Prüfaufträge')} — je Auftrag ein "
          f"Prüfer, sein Urteil (mit dem Schlüssel des Auftrags) nimmt "
          f"`verdict --run {args.run} <datei>` an")
    return 0


def _cmd_verdict(args) -> int:
    repo = _toplevel(args.repo)
    data = verdict(run_dir(repo, _check_run_id(args.run)), args.payload, args.number)
    print(f"Fund {data['number']} ({data['finding']}): {data['verdict']} → "
          f"{(CACHE_DIR / args.run / VERDICTS_DIR / (data['finding'] + '.json')).as_posix()} — "
          "erst `merge` trägt es in findings.json ein")
    return 0


def _cmd_audit(args) -> int:
    repo = _toplevel(args.repo)
    directory = run_dir(repo, _check_run_id(args.run))
    data = audit(directory, args.report)
    missing, coverage = data["missing"], data["coverage"]
    print(f"complete: {'true' if data['complete'] else 'false'} · Abdeckung: "
          f"{coverage['covered']}/{coverage['total']} · "
          f"{(CACHE_DIR / args.run / 'audit.json').as_posix()}")
    if missing:
        print(f"missing: {', '.join(missing)}")
    for item in data["stale"]:
        print(f"stale: {item['packet']} — {item['reason']}")
    for item in data["lost_findings"]:
        print(f"lost: {item['file']}:{item['line']} — {item['summary']}")
    if data.get("unverified"):
        print(f"unverified: {', '.join(map(str, data['unverified']))}")
    for item in data["report_mismatch"]:
        print(f"report_mismatch: {item}")
    return 0 if data["complete"] else 1


def _cmd_report(args) -> int:
    repo = _toplevel(args.repo)
    write_report(run_dir(repo, _check_run_id(args.run)))
    print(f"report.md → {(CACHE_DIR / args.run / REPORT_NAME).as_posix()} — eigene Einordnung "
          f"nur unter `{REPORT_FREE_HEADING}` am Ende anfügen")
    return 0


def _cmd_cleanup(args) -> int:
    deleted = cleanup(_toplevel(args.repo), args.run, args.stale)
    print(f"cleanup: {len(deleted)} Ref(s) gelöscht")
    return 0


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="Repo (Default: aktueller Ordner)")
    parser = argparse.ArgumentParser(
        prog="review_kit.py",
        description="deep-review: Paketplan, Gegenstellen, Ergebnisse und Audit (Spec 26).")
    sub = parser.add_subparsers(dest="command", required=True, metavar="BEFEHL")

    plan = sub.add_parser("plan", parents=[common], help="Paketplan schreiben")
    scope = plan.add_mutually_exclusive_group()
    scope.add_argument("--range", dest="rng", help="BASIS..ZIEL oder Revision (Default: HEAD)")
    scope.add_argument("--path", help="Ordner oder Dateien relativ zum Repo, durch Komma "
                                      "getrennt: ihr Stand am Ziel, jede Zeile als neu")
    plan.add_argument("--target", default=None,
                      help="nur mit --path: Ziel, dessen Stand geprüft wird (Default: HEAD)")
    plan.add_argument("--profile", choices=PROFILES, default="standard")
    plan.add_argument("--focus", choices=FOCI, default="bugs")
    plan.add_argument("--level", choices=LEVELS, default=None,
                      help="Stufe je Paket für /code-review (Default: "
                           + ", ".join(f"{p} {lv}" for p, lv in PROFILE_LEVELS.items())
                           + "; max nur ausdrücklich)")
    plan.add_argument("--verify", action="store_true",
                      help="jeden Fund ohne evidence prüfen lassen (Profil checkpoint: Standard)")
    plan.add_argument("--split-at", type=int, default=None, help=f"Default {SPLIT_AT}")
    plan.add_argument("--since", help="frühere Läufe, durch Komma getrennt")
    plan.add_argument("--soll-file", help="Soll für das Profil checkpoint (dort Pflicht)")
    plan.add_argument("--with-tests", action="store_true", help="Testdateien mit reviewen")
    plan.set_defaults(func=_cmd_plan)

    counterparts = sub.add_parser("counterparts", parents=[common],
                                  help="Paket-Bereiche und packets/<id>.md schreiben")
    counterparts.add_argument("--run", required=True)
    counterparts.set_defaults(func=_cmd_counterparts)

    rec = sub.add_parser("record", parents=[common], help="Ergebnis eines Pakets annehmen")
    rec.add_argument("--run", required=True)
    rec.add_argument("--packet", required=True)
    rec.add_argument("--tool", required=True, help="Werkzeug des Reviews, z. B. code-review "
                          "(gespeichert als /code-review)")
    rec.add_argument("--no-block", action="store_true",
                     help="auch eine bloße Liste oder ein Objekt ohne Marke annehmen "
                          "(vermerkt no_block)")
    rec.add_argument("payload", help='JSON-Objekt {"marke", "stufe", "findings"} (- für stdin)')
    rec.set_defaults(func=_cmd_record)

    mrg = sub.add_parser("merge", parents=[common], help="findings.json schreiben")
    mrg.add_argument("--run", required=True)
    mrg.set_defaults(func=_cmd_merge)

    ver = sub.add_parser("verify", parents=[common],
                         help="Prüfaufträge verify/<n>.md schreiben (Funde ohne evidence)")
    ver.add_argument("--run", required=True)
    ver.set_defaults(func=_cmd_verify)

    vrd = sub.add_parser("verdict", parents=[common], help="Urteil eines Prüfers annehmen")
    vrd.add_argument("--run", required=True)
    vrd.add_argument("--number", type=int, default=None,
                     help="nur ohne key im Objekt: Nummer des Funds in der aktuellen "
                          "findings.json (1-basiert; unsicher nach Neunummerierung)")
    vrd.add_argument("payload", help='JSON-Objekt {"key": "<schlüssel>", "urteil": '
                                     '"bestätigt|widerlegt|unklar", "beleg": "..."} '
                                     '(- für stdin)')
    vrd.set_defaults(func=_cmd_verdict)

    rep = sub.add_parser("report", parents=[common],
                         help="report.md schreiben (alles vor ## Einordnung)")
    rep.add_argument("--run", required=True)
    rep.set_defaults(func=_cmd_report)

    aud = sub.add_parser("audit", parents=[common], help="Abdeckung und Bericht prüfen")
    aud.add_argument("--run", required=True)
    aud.add_argument("--report", default=None, help="Bericht (Default: report.md im Laufordner)")
    aud.set_defaults(func=_cmd_audit)

    clean = sub.add_parser("cleanup", parents=[common], help="Hilfscommit-Refs löschen")
    clean.add_argument("--run", default=None)
    clean.add_argument("--stale", action="store_true",
                       help="Refs aller anderen Läufe löschen, auch noch offener in anderen "
                            "Worktrees (ohne --run: die aller Läufe)")
    clean.set_defaults(func=_cmd_cleanup)
    return parser


def _utf8_output() -> None:
    """stdout und stderr auf UTF-8 mit Ersetzung umstellen, damit eine Statuszeile (`→`, `·`,
    Pfade mit Umlauten) nie an der Kodierung der Konsole scheitert — etwa an cp1252, nachdem
    das Artefakt schon geschrieben ist. Ein Strom ohne `reconfigure` bleibt, wie er ist."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv):
    """Kommandozeile (siehe Modul-Docstring). Ausgabe UTF-8 (`_utf8_output`). Exit 0 bei
    Erfolg; 1 bei einem KitError oder OSError (Meldung auf stderr) und bei `audit` mit Lücke;
    falscher Aufruf: argparse, Exit 2."""
    _utf8_output()
    args = _parser().parse_args(argv)
    try:
        return args.func(args)
    except (KitError, OSError) as exc:
        print(f"review_kit {args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
