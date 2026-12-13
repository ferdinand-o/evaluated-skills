#!/usr/bin/env python3
"""code-standards: Regelblock und Zählprüfungen, die kein Linter liefert. Tier 1: nur Stdlib.

Unterbefehle: `rules --files P…`, `check [--diff REV] [--paths P…]`, `baseline [--lower]`,
`init`, je mit `--repo` (Default: aktueller Ordner). Zielcode wird gelesen, nie importiert
oder geändert. Grenzwerte stehen nur in der Konfiguration (`assets/config.toml` oder
`.skills/code-standards/config.toml`), nie hier. Exit 0 sauber, 1 Befund oder Anstieg,
2 Bedienfehler, 3 unvollständig geprüft.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
import time
import tokenize
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SKILL = "code-standards"
SCHEMA = 1
SCRIPT_CMD = "python scripts/check_conventions.py"
SKILL_DIR = Path(__file__).resolve().parent.parent
ASSET_CONFIG = SKILL_DIR / "assets" / "config.toml"
REFERENCES_DIR = SKILL_DIR / "references"
CONFIG_PATH = PurePosixPath(".skills/code-standards/config.toml")
BASELINE_PATH = PurePosixPath(".skills/code-standards/baseline.json")
CACHE_DIR = PurePosixPath(".skills/cache/code-standards")
DEFAULT_CONFIG_LABEL = "Startwerte — keine Konfiguration"

EXIT_OK, EXIT_FINDINGS, EXIT_USAGE, EXIT_INCOMPLETE = range(4)

LANGUAGES = {
    ".py": "python",
    ".ts": "typescript", ".tsx": "typescript", ".js": "typescript", ".mjs": "typescript",
    ".jsx": "typescript", ".cjs": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".svelte": "svelte",
    ".rs": "rust",
    ".pas": "delphi", ".dpr": "delphi",
}
RULE_FILES = ("python", "typescript", "svelte", "rust", "delphi")
# Eine Komponente bekommt die TypeScript-Regeln mit; svelte.md nennt nur, was darüber hinausgeht.
IMPLIED_RULE_FILES = {"svelte": ("typescript",)}
RULE_LINE_RE = re.compile(r"^- \*\*([A-Z]{3}-\d{2})\*\* \S")

CHECK_RULES = {
    "CS-FILE-SIZE": "MOD-03",
    "CS-CLASS-SIZE": "MOD-03",
    "CS-DOCSTRING": "COM-01",
    "CS-COMMENT-BLOCK": "COM-01",
    "CS-COMMENT-HISTORY": "COM-02",
    "CS-COMMENT-BANNER": "COM-01",
    "CS-SUPPRESS": "TYP-01",
    "CS-SVELTE-SCRIPT": "MOD-03",
}
LIMIT_KEYS = ("file_code_lines", "test_file_code_lines", "class_methods", "class_attributes",
              "docstring_lines", "comment_block_lines", "svelte_script_lines")
STATES = ("aus", "bereinigung", "aktiv")
# Im Diff-Modus zählen diese Prüfungen im Zustand `aktiv` nur, was auf hinzugefügten Zeilen liegt.
ADDED_LINE_CHECKS = frozenset({"CS-DOCSTRING", "CS-COMMENT-BLOCK", "CS-COMMENT-HISTORY",
                               "CS-COMMENT-BANNER", "CS-SUPPRESS"})

SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "dist", "build", "target"})
ALWAYS_EXCLUDED_PARTS = frozenset({".claude", ".skills"})
GENERATED_MARK = "@generated"
GENERATED_HEAD = slice(0, 5)
TEST_DIRS = frozenset({"tests", "test", "__tests__"})

BANNER_RE = re.compile(r"^\s*([-=#*~_])\1{2,}|([-=#*~_])\2{2,}\s*$")
SUPPRESS_PYTHON_RE = re.compile(r"\bnoqa\b|\btype:\s*ignore\b|\bpyright:\s*ignore\b")
SUPPRESS_LINE_RES = {
    "typescript": re.compile(r"eslint-disable|@ts-ignore|@ts-expect-error"),
    "svelte": re.compile(r"eslint-disable|@ts-ignore|@ts-expect-error|svelte-ignore"),
    "rust": re.compile(r"#!?\[allow\("),
    "delphi": re.compile(r"\{\$WARN", re.IGNORECASE),
}
HEADER_RE = re.compile(r"^#\s*skill:\s*code-standards\s*\|\s*schema:\s*(\d+)\s*\|")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
STDOUT_LINES_PER_CHECK = 10


class UsageError(Exception):
    """Bedienfehler: endet mit Exit 2 und dem Grund auf stderr."""


@dataclass(frozen=True)
class Config:
    label: str
    limits: dict
    states: dict
    history: tuple
    exclude: tuple


@dataclass
class Item:
    """Eine Fundstelle vor der Einordnung nach Zustand und Modus."""
    check: str
    line: int
    symbol: str
    value: int
    limit: int
    text: str = ""
    lines: tuple = ()


@dataclass
class FileResult:
    items: list = field(default_factory=list)
    suppress_lines: list = field(default_factory=list)


def load_config(repo: Path) -> Config:
    """Die Repo-Konfiguration, sonst das Asset. Ein Schlüssel ohne Wert ist ein Bedienfehler."""
    try:
        import tomllib
    except ModuleNotFoundError as exc:
        raise UsageError("ungeprüft — Python ≥ 3.11 nötig (tomllib fehlt)") from exc
    repo_config = Path(repo) / CONFIG_PATH
    source, label = (repo_config, CONFIG_PATH.as_posix()) if repo_config.is_file() else (ASSET_CONFIG, DEFAULT_CONFIG_LABEL)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"Konfiguration nicht lesbar: {source}: {exc}") from exc
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    header = HEADER_RE.match(first_line)
    if header is None:
        raise UsageError(f"{label}: Kopfzeile `# skill: code-standards | schema: … | generated: …` fehlt")
    if int(header.group(1)) != SCHEMA:
        raise UsageError(f"{label}: schema {SCHEMA} erwartet, {header.group(1)} gefunden")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise UsageError(f"{label}: kein gültiges TOML: {exc}") from exc
    return _validated_config(data, label)


def _validated_config(data: dict, label: str) -> Config:
    limits = data.get("limits", {})
    for key in LIMIT_KEYS:
        if not isinstance(limits.get(key), int) or isinstance(limits.get(key), bool):
            raise UsageError(f"{label}: [limits] {key} fehlt oder ist keine ganze Zahl")
    states = data.get("states", {})
    for check in CHECK_RULES:
        if states.get(check) not in STATES:
            raise UsageError(f"{label}: [states] {check} fehlt oder ist nicht eines von {', '.join(STATES)}")
    patterns = data.get("history", {}).get("patterns")
    if not isinstance(patterns, list):
        raise UsageError(f"{label}: [history] patterns fehlt oder ist keine Liste")
    try:
        history = tuple(re.compile(pattern) for pattern in patterns)
    except re.error as exc:
        raise UsageError(f"{label}: [history] patterns: ungültiger Ausdruck: {exc}") from exc
    exclude = data.get("paths", {}).get("exclude", [])
    if not isinstance(exclude, list):
        raise UsageError(f"{label}: [paths] exclude ist keine Liste")
    return Config(label, dict(limits), dict(states), history, tuple(exclude))


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)


def is_git_repo(repo: Path) -> bool:
    try:
        return _git(repo, "rev-parse", "--is-inside-work-tree").returncode == 0
    except OSError:
        return False


def is_test_path(path: str) -> bool:
    posix = PurePosixPath(path)
    name = posix.name
    if TEST_DIRS.intersection(posix.parts[:-1]):
        return True
    if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
        return True
    return ".test." in name or ".spec." in name


def _listed_files(repo: Path) -> list[str]:
    if is_git_repo(repo):
        done = _git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if done.returncode != 0:
            raise UsageError(f"git ls-files fehlgeschlagen: {done.stderr.strip()}")
        return sorted({name for name in done.stdout.split("\0") if name})
    found = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found.extend((Path(root) / name).relative_to(repo).as_posix() for name in files)
    return sorted(found)


def _is_excluded(path: str, exclude: tuple) -> bool:
    posix = PurePosixPath(path)
    if ALWAYS_EXCLUDED_PARTS.intersection(posix.parts):
        return True
    if posix.name.endswith(".d.ts"):
        return True
    return any(fnmatch.fnmatch(path, pattern) for pattern in exclude)


def _under(path: str, scopes: list[str]) -> bool:
    return any(path == scope or path.startswith(scope.rstrip("/") + "/") or scope in (".", "")
               for scope in scopes)


def select_files(repo: Path, paths: list[str] | None, exclude: tuple = ()) -> list[str]:
    """Pfade ab der Repo-Wurzel, sortiert: was Git kennt oder der Ordner enthält, ohne die
    festen und die konfigurierten Ausschlüsse. Generierte Dateien fallen beim Lesen weg."""
    repo = Path(repo)
    scopes = None
    if paths:
        scopes = []
        for raw in paths:
            absolute = (repo / raw).resolve()
            try:
                scopes.append(absolute.relative_to(repo.resolve()).as_posix())
            except ValueError as exc:
                raise UsageError(f"Pfad liegt außerhalb des Repos: {raw}") from exc
            if not absolute.exists():
                raise UsageError(f"Pfad nicht gefunden: {raw}")
    return [path for path in _listed_files(repo)
            if (repo / path).is_file()
            and not _is_excluded(path, exclude)
            and (scopes is None or _under(path, scopes))]


def requested_but_skipped(repo: Path, paths: list[str] | None, selected: list[str]) -> list[str]:
    """Ausdrücklich genannte Dateien, die die Auswahl nicht enthält (ausgeschlossen, ignoriert)."""
    repo = Path(repo)
    named = [(repo / raw).resolve() for raw in paths or []]
    files = [path.relative_to(repo.resolve()).as_posix() for path in named if path.is_file()]
    return sorted(set(files) - set(selected))


def new_ulid() -> str:
    """ULID: 48 Bit Zeit in Millisekunden, 80 Bit Zufall, Crockford-Base32."""
    number = (int(time.time() * 1000) << 80) | int.from_bytes(os.urandom(10), "big")
    return "".join(CROCKFORD[(number >> shift) & 31] for shift in range(125, -1, -5))


def rule_sections(files: list[str]) -> list[str]:
    languages = {LANGUAGES.get(PurePosixPath(path.replace("\\", "/")).suffix.lower()) for path in files}
    for language in list(languages):
        languages.update(IMPLIED_RULE_FILES.get(language, ()))
    sections = ["core"] + [name for name in RULE_FILES if name in languages]
    if any(is_test_path(path.replace("\\", "/")) for path in files):
        sections.append("tests")
    return sections


def render_rules(files: list[str], command: str) -> str:
    """Der Regelblock: Kopfzeile, dann je Quelldatei `## <name>` mit ihren Regelzeilen."""
    parts = [f"<!-- skill: {SKILL} | schema: {SCHEMA} | generated: {command} -->", ""]
    for name in rule_sections(files):
        source = REFERENCES_DIR / f"{name}.md"
        lines = [line for line in source.read_text(encoding="utf-8").splitlines() if RULE_LINE_RE.match(line)]
        if not lines:
            raise UsageError(f"references/{name}.md enthält keine Regelzeile")
        parts.extend([f"## {name}", "", *lines, ""])
    return "\n".join(parts)


_NON_CODE_TOKENS = frozenset({tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                              tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER})


def _docstring_nodes(tree: ast.Module) -> list[tuple[str, ast.Constant]]:
    """(qualifizierter Name, String-Knoten) für jeden Docstring der Datei."""
    found = []

    def visit(node: ast.AST, prefix: str) -> None:
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                found.append((prefix or "<module>", first.value))
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, f"{prefix}.{child.name}" if prefix else child.name)
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def _class_attributes(node: ast.ClassDef) -> set[str]:
    names = {stmt.target.id for stmt in node.body
             if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)}
    for method in node.body:
        if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for inner in ast.walk(method):
            targets = []
            if isinstance(inner, ast.Assign):
                targets = inner.targets
            elif isinstance(inner, (ast.AnnAssign, ast.AugAssign)):
                targets = [inner.target]
            for target in targets:
                for leaf in ast.walk(target):
                    if (isinstance(leaf, ast.Attribute) and isinstance(leaf.ctx, ast.Store)
                            and isinstance(leaf.value, ast.Name) and leaf.value.id == "self"):
                        names.add(leaf.attr)
    return names


def _comment_blocks(comment_lines: dict[int, str], first_code_line: int | None) -> list[list[int]]:
    """Zusammenhängende reine Kommentarzeilen; Blöcke vor dem ersten Code entfallen (Shebang,
    Lizenzkopf)."""
    blocks, current = [], []
    for line in sorted(comment_lines):
        if current and line != current[-1] + 1:
            blocks.append(current)
            current = []
        current.append(line)
    if current:
        blocks.append(current)
    return [block for block in blocks if first_code_line is not None and block[0] > first_code_line]


def _comment_items(standalone: dict[int, str], comments: dict[int, str], first_code_line: int | None,
                   config: Config) -> list[Item]:
    """Block-, Banner- und Entstehungsbefunde aus den Kommentaren einer Datei."""
    items = []
    limit = config.limits["comment_block_lines"]
    for block in _comment_blocks(standalone, first_code_line):
        if len(block) > limit:
            items.append(Item("CS-COMMENT-BLOCK", block[0], "", len(block), limit,
                              standalone[block[0]].strip(), tuple(block)))
    for line, text in sorted(comments.items()):
        if line in standalone and BANNER_RE.search(text):
            items.append(Item("CS-COMMENT-BANNER", line, "", 1, 0, text.strip(), (line,)))
        if any(pattern.search(text) for pattern in config.history):
            items.append(Item("CS-COMMENT-HISTORY", line, "", 1, 0, text.strip(), (line,)))
    return items


def _size_item(path: str, code_lines: int, config: Config) -> list[Item]:
    key = "test_file_code_lines" if is_test_path(path) else "file_code_lines"
    limit = config.limits[key]
    return [Item("CS-FILE-SIZE", 1, "", code_lines, limit)] if code_lines > limit else []


def check_python(path: str, text: str, config: Config) -> FileResult:
    """Alle Prüfungen für eine Python-Datei. Wirft SyntaxError, wenn der Interpreter sie nicht liest."""
    tree = ast.parse(text)
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    result = FileResult()

    docstrings = _docstring_nodes(tree)
    docstring_lines = set()
    for _, node in docstrings:
        docstring_lines.update(range(node.lineno, node.end_lineno + 1))

    code_lines, comments, standalone = set(), {}, {}
    for token in tokens:
        if token.type == tokenize.COMMENT:
            comments[token.start[0]] = token.string[1:]
            if token.line.lstrip().startswith("#"):
                standalone[token.start[0]] = token.string[1:]
        elif token.type not in _NON_CODE_TOKENS:
            code_lines.update(range(token.start[0], token.end[0] + 1))
    first_code_line = min(code_lines) if code_lines else None
    result.items.extend(_size_item(path, len(code_lines - docstring_lines), config))

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        methods = sum(isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) for stmt in node.body)
        attributes = len(_class_attributes(node))
        for metric, value, key in (("methods", methods, "class_methods"),
                                   ("attributes", attributes, "class_attributes")):
            if value > config.limits[key]:
                result.items.append(Item("CS-CLASS-SIZE", node.lineno, f"{node.name}:{metric}", value, config.limits[key]))

    limit = config.limits["docstring_lines"]
    source_lines = text.splitlines()
    for name, node in docstrings:
        length = node.end_lineno - node.lineno + 1
        span = tuple(range(node.lineno, node.end_lineno + 1))
        if length > limit:
            result.items.append(Item("CS-DOCSTRING", node.lineno, name, length, limit, lines=span))
        for line in span:
            content = source_lines[line - 1]
            if any(pattern.search(content) for pattern in config.history):
                result.items.append(Item("CS-COMMENT-HISTORY", line, name, 1, 0, content.strip(), (line,)))

    result.items.extend(_comment_items(standalone, comments, first_code_line, config))
    result.suppress_lines = sorted(line for line, comment in comments.items() if SUPPRESS_PYTHON_RE.search(comment))
    return result


@dataclass(frozen=True)
class Syntax:
    line: tuple
    blocks: tuple
    quotes: str
    code_prefixes: tuple = ()


C_LIKE = Syntax(("//",), (("/*", "*/"),), "\"'`")
SYNTAXES = {
    "typescript": C_LIKE,
    "rust": Syntax(("//",), (("/*", "*/"),), "\""),
    # `{$…}` ist eine Compiler-Direktive, kein Kommentar.
    "delphi": Syntax(("//",), (("{", "}"), ("(*", "*)")), "'", ("{$",)),
    "markup": Syntax((), (("<!--", "-->"),), ""),
    "style": Syntax((), (("/*", "*/"),), ""),
}
SCRIPT_OPEN_RE = re.compile(r"<script\b[^>]*>", re.IGNORECASE)
SCRIPT_CLOSE_RE = re.compile(r"</script\s*>", re.IGNORECASE)
STYLE_OPEN_RE = re.compile(r"<style\b[^>]*>", re.IGNORECASE)
STYLE_CLOSE_RE = re.compile(r"</style\s*>", re.IGNORECASE)


def _scan_line(line: str, syntax: Syntax, open_block: str | None) -> tuple[bool, str | None, str | None]:
    """Eine Zeile zerlegen: (hat Code, Kommentartext oder None, noch offener Blockschluss)."""
    has_code, comment, index = False, None, 0
    while index < len(line):
        if open_block is not None:
            end = line.find(open_block, index)
            if end < 0:
                comment = (comment or "") + line[index:]
                return has_code, comment, open_block
            comment = (comment or "") + line[index:end]
            index, open_block = end + len(open_block), None
            continue
        rest = line[index:]
        if any(rest.startswith(prefix) for prefix in syntax.code_prefixes):
            has_code, index = True, index + 2
            continue
        if any(rest.startswith(marker) for marker in syntax.line):
            return has_code, (comment or "") + rest[2:], None
        opened = next((pair for pair in syntax.blocks if rest.startswith(pair[0])), None)
        if opened is not None:
            index, open_block = index + len(opened[0]), opened[1]
            comment = comment or ""
            continue
        char = line[index]
        if char in syntax.quotes:
            # Ein String endet spätestens am Zeilenende; mehrzeilige Literale kennt der Scanner nicht.
            end = index + 1
            while end < len(line) and line[end] != char:
                end += 2 if line[end] == "\\" else 1
            has_code, index = True, end + 1
            continue
        if not char.isspace():
            has_code = True
        index += 1
    return has_code, comment, open_block


def _svelte_regions(lines: list[str]) -> tuple[list[str], list[list[int]]]:
    """Je Zeile die Region (`markup`, `script`, `style`) und die Zeilen je Script-Block."""
    regions, blocks, region = [], [], "markup"
    for number, line in enumerate(lines, start=1):
        if region == "markup" and SCRIPT_OPEN_RE.search(line) and not SCRIPT_CLOSE_RE.search(line):
            regions.append("markup")
            region = "script"
            blocks.append([])
            continue
        if region == "markup" and STYLE_OPEN_RE.search(line) and not STYLE_CLOSE_RE.search(line):
            regions.append("markup")
            region = "style"
            continue
        if region == "script" and SCRIPT_CLOSE_RE.search(line):
            regions.append("markup")
            region = "markup"
            continue
        if region == "style" and STYLE_CLOSE_RE.search(line):
            regions.append("markup")
            region = "markup"
            continue
        regions.append(region)
        if region == "script":
            blocks[-1].append(number)
    return regions, blocks


def check_lines(path: str, text: str, config: Config) -> FileResult:
    """Alle Prüfungen für eine Datei ohne Parser: TypeScript, Svelte, Rust, Delphi."""
    language = LANGUAGES[PurePosixPath(path).suffix.lower()]
    lines = text.splitlines()
    result = FileResult()
    if language == "svelte":
        regions, script_blocks = _svelte_regions(lines)
    else:
        regions, script_blocks = [language] * len(lines), []

    code_lines, comments, standalone = set(), {}, {}
    open_block, previous_region = None, None
    for number, line in enumerate(lines, start=1):
        region = regions[number - 1]
        if region != previous_region:
            open_block, previous_region = None, region
        syntax = SYNTAXES["typescript" if region == "script" else region]
        has_code, comment, open_block = _scan_line(line, syntax, open_block)
        if has_code:
            code_lines.add(number)
        if comment is not None:
            comments[number] = comment
            if not has_code:
                standalone[number] = comment

    result.items.extend(_size_item(path, len(code_lines), config))
    limit = config.limits["svelte_script_lines"]
    for index, block in enumerate(script_blocks, start=1):
        size = len(code_lines.intersection(block))
        if size > limit:
            result.items.append(Item("CS-SVELTE-SCRIPT", block[0], f"script-{index}", size, limit))
    first_code_line = min(code_lines) if code_lines else None
    result.items.extend(_comment_items(standalone, comments, first_code_line, config))
    pattern = SUPPRESS_LINE_RES[language]
    result.suppress_lines = [number for number, line in enumerate(lines, start=1) if pattern.search(line)]
    return result


def _read_text(target: Path, language: str) -> str:
    """UTF-8 mit oder ohne BOM; Delphi-Bestände liegen oft in cp1252."""
    data = target.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if language != "delphi":
            raise
        return data.decode("cp1252")


def _read_checked(repo: Path, path: str, config: Config) -> tuple[FileResult | None, str | None, bool]:
    """(Ergebnis, Grund für `unchecked`, ob der Grund den Lauf unvollständig macht)."""
    language = LANGUAGES.get(PurePosixPath(path).suffix.lower())
    if language is None:
        return None, "Endung nicht unterstützt", False
    try:
        text = _read_text(repo / path, language)
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"nicht lesbar: {exc}", True
    if any(GENERATED_MARK in line for line in text.splitlines()[GENERATED_HEAD]):
        return None, None, False
    if language != "python":
        return check_lines(path, text, config), None, False
    try:
        return check_python(path, text, config), None, False
    except (SyntaxError, ValueError, tokenize.TokenError) as exc:
        version = ".".join(map(str, sys.version_info[:2]))
        return None, (f"Syntaxfehler für Python {version}: {exc} — nutzt die Datei neuere Syntax, "
                      "das Skript mit dem Interpreter des Repos starten, etwa `uv run python`"), True


def added_lines(repo: Path, rev: str) -> dict[str, set[int] | None]:
    """Geänderte Dateien gegen `rev` mit ihren hinzugefügten Zeilen; `None` heißt: ganze Datei neu."""
    if not is_git_repo(repo):
        raise UsageError("--diff braucht ein Git-Repo")
    if _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").returncode != 0:
        raise UsageError(f"unbekannte Revision: {rev}")
    done = _git(repo, "-c", "core.quotepath=off", "diff", "--unified=0", "--no-color", "-M",
                "--no-ext-diff", "--relative", "--diff-filter=ACMR", rev, "--")
    if done.returncode != 0:
        raise UsageError(f"git diff fehlgeschlagen: {done.stderr.strip()}")
    changed: dict[str, set[int] | None] = {}
    current = None
    for line in done.stdout.splitlines():
        if line.startswith("+++ "):
            current = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
            if current is not None:
                changed[current] = set()
            continue
        hunk = HUNK_RE.match(line)
        if hunk and current is not None:
            start, count = int(hunk.group(1)), int(hunk.group(2) or "1")
            changed[current].update(range(start, start + count))
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    for name in untracked.stdout.split("\0"):
        if name:
            changed[name] = None
    return changed


def _items_with_suppress(result: FileResult) -> list[Item]:
    return result.items + [Item("CS-SUPPRESS", line, "", 1, 0, lines=(line,)) for line in result.suppress_lines]


def _counts(items: list[Item]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item.check] = counts.get(item.check, 0) + 1
    return counts


def measure(repo: Path, files: list[str], config: Config) -> tuple[dict, list, int]:
    """Je Datei die Fundstellen; dazu `unchecked` als (Datei, Grund, blockierend) und die Zahl
    der geprüften Dateien."""
    per_file, unchecked, checked = {}, [], 0
    for path in files:
        result, reason, blocking = _read_checked(repo, path, config)
        if result is not None:
            per_file[path] = _items_with_suppress(result)
            checked += 1
        elif reason is not None:
            unchecked.append((path, reason, blocking))
    return per_file, unchecked, checked


def load_baseline(repo: Path) -> dict | None:
    path = Path(repo) / BASELINE_PATH
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        meta, counts = data["_meta"], data["counts"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UsageError(f"{BASELINE_PATH}: nicht lesbar oder ohne `_meta` und `counts`: {exc}") from exc
    if not isinstance(meta, dict) or meta.get("skill") != SKILL or meta.get("schema") != SCHEMA:
        raise UsageError(f"{BASELINE_PATH}: skill {SKILL}, schema {SCHEMA} erwartet")
    well_formed = isinstance(counts, dict) and all(
        isinstance(files, dict) and all(isinstance(count, int) for count in files.values())
        for files in counts.values())
    if not well_formed:
        raise UsageError(f"{BASELINE_PATH}: `counts` muss je Prüfung Pfade auf ganze Zahlen abbilden")
    return counts


def _meta(command: str) -> dict:
    return {"skill": SKILL, "schema": SCHEMA, "generated": command}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def ensure_cache(repo: Path) -> str | None:
    """Den Cache-Ordner anlegen; eine neu geschriebene `.gitignore` wird als Meldung zurückgegeben."""
    cache = Path(repo) / CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    ignore = cache / ".gitignore"
    if ignore.exists():
        return None
    ignore.write_text("*\n", encoding="utf-8", newline="\n")
    return f"Angelegt: {(CACHE_DIR / '.gitignore').as_posix()} (ignoriert den Cache)"


def build_report(repo: Path, paths: list[str] | None, diff_rev: str | None, command: str) -> tuple[dict, int]:
    """Den Bericht bauen und den Exit-Code bestimmen; geschrieben wird hier nichts."""
    repo = Path(repo)
    config = load_config(repo)
    in_cleanup = [check for check, state in config.states.items() if state == "bereinigung"]
    baseline = load_baseline(repo)
    if in_cleanup and baseline is None:
        raise UsageError(f"{', '.join(in_cleanup)} im Zustand bereinigung, aber {BASELINE_PATH} fehlt — "
                         "zuerst `baseline` ausführen")
    for check in in_cleanup:
        if check not in baseline:
            raise UsageError(f"{check} fehlt in {BASELINE_PATH} (war beim Anlegen `aus`) — die Datei "
                             "löschen und `baseline` neu ausführen ist eine Entscheidung des Nutzers")
    files = select_files(repo, paths, config.exclude)
    added = None
    if diff_rev is not None:
        added = added_lines(repo, diff_rev)
        files = [path for path in files if path in added]
    per_file, unchecked, checked = measure(repo, files, config)
    named = {(repo / raw).resolve() for raw in paths or []}
    unchecked = [(path, reason, blocking or (repo / path).resolve() in named) for path, reason, blocking in unchecked]
    unchecked.extend((path, "ausgeschlossen oder von Git ignoriert", True)
                     for path in requested_but_skipped(repo, paths, select_files(repo, paths, config.exclude)))

    findings, increased, decreased = [], [], []
    totals = {check: 0 for check in CHECK_RULES}
    for path in sorted(per_file):
        items = per_file[path]
        counts = _counts(items)
        for check in in_cleanup:
            base, now = baseline[check].get(path, 0), counts.get(check, 0)
            if now != base:
                (increased if now > base else decreased).append(
                    {"check": check, "file": path, "baseline": base, "now": now})
        ordinal: dict[tuple, int] = {}
        for item in sorted(items, key=lambda entry: (entry.check, entry.line)):
            totals[item.check] += 1
            state = config.states[item.check]
            key = (item.check, item.symbol)
            ordinal[key] = ordinal.get(key, 0) + 1
            if state == "aus" or not _counts_as_finding(item, state, added, path):
                continue
            findings.append({
                "id": new_ulid(), "check": item.check, "rule": CHECK_RULES[item.check], "file": path,
                "line": item.line, "symbol": item.symbol, "value": item.value, "limit": item.limit,
                "fingerprint": f"{item.check}|{path}|{item.symbol}|{ordinal[key]}", "state": state,
                **({"text": item.text} if item.text else {}),
            })
    whole_repo = paths is None and diff_rev is None
    if whole_repo:
        for check in in_cleanup:
            for path, base in sorted(baseline[check].items()):
                if path not in per_file and base > 0:
                    decreased.append({"check": check, "file": path, "baseline": base, "now": 0})
    can_activate = [check for check in in_cleanup if whole_repo and totals[check] == 0]

    report = {
        "_meta": _meta(command),
        "mode": "diff" if diff_rev is not None else "full",
        "config": config.label,
        "states": dict(config.states),
        "files_checked": checked,
        "findings": findings,
        "increased": increased,
        "decreased": decreased,
        "unchecked": [{"file": path, "reason": reason} for path, reason, _ in unchecked],
        "can_activate": can_activate,
    }
    if checked == 0 or any(blocking for _, _, blocking in unchecked):
        code = EXIT_INCOMPLETE
    elif increased or any(finding["state"] == "aktiv" for finding in findings):
        code = EXIT_FINDINGS
    else:
        code = EXIT_OK
    return report, code


def _counts_as_finding(item: Item, state: str, added: dict | None, path: str) -> bool:
    """Ob eine Fundstelle im Bericht steht. Im Vollmodus ist eine Unterdrückung im Zustand `aktiv`
    kein Befund; im Diff-Modus zählt bei den Zeilenprüfungen nur, was hinzugefügte Zeilen berührt."""
    if state == "bereinigung":
        return True
    if added is None:
        return item.check != "CS-SUPPRESS"
    if item.check not in ADDED_LINE_CHECKS or added[path] is None:
        return True
    return bool(added[path].intersection(item.lines))


def report_target(args: argparse.Namespace) -> Path:
    """Wohin `check` den Bericht schreibt: mit `--out` dorthin, sonst in den Cache (relativ zum Repo)."""
    out = getattr(args, "out", None)
    return Path(out) if out else Path(CACHE_DIR / "report.json")


def run_check(repo: Path, paths: list[str] | None, diff_rev: str | None, command: str | None = None,
              out: str | None = None) -> tuple[dict, int, list[str]]:
    """`check` ausführen: Bericht schreiben, (Bericht, Exit-Code, Zeilen für stdout) liefern.

    Mit `out` entsteht nur diese Datei: kein Cache-Ordner, und ein Bericht des Nutzers
    unter dem Cache bleibt, wie er ist.
    """
    repo = Path(repo)
    report, code = build_report(repo, paths, diff_rev, command or f"{SCRIPT_CMD} check")
    lines = []
    if out is None:
        created = ensure_cache(repo)
        lines.extend([created] if created else [])
        target = repo / CACHE_DIR / "report.json"
    else:
        target = repo / out
    try:
        _write_json(target, report)
    except OSError as exc:
        flag = "--out: " if out is not None else ""
        raise UsageError(f"{flag}Bericht nicht schreibbar nach {target}: {exc}") from exc
    shown = target.relative_to(repo).as_posix() if target.is_relative_to(repo) else str(target)
    lines.extend(summary_lines(report, code, shown))
    return report, code, lines


def summary_lines(report: dict, code: int, target: str | None = None) -> list[str]:
    lines = [f"code-standards check — Modus {report['mode']}, Konfiguration: {report['config']}"]
    reasons: dict[str, int] = {}
    for entry in report["unchecked"]:
        reason = entry["reason"].split(":")[0]
        reasons[reason] = reasons.get(reason, 0) + 1
    detail = ", ".join(f"{count} {reason}" for reason, count in sorted(reasons.items()))
    lines.append(f"Geprüft: {report['files_checked']} Datei(en); ungeprüft: {len(report['unchecked'])}"
                 + (f" ({detail})" if detail else ""))
    shown: dict[str, int] = {}
    for finding in report["findings"]:
        shown[finding["check"]] = shown.get(finding["check"], 0) + 1
        if shown[finding["check"]] > STDOUT_LINES_PER_CHECK:
            continue
        numbers = f"{finding['value']} > {finding['limit']}" if finding["limit"] else finding.get("text", "")
        lines.append(f"{finding['check']} ({finding['rule']}, {finding['state']}) {finding['file']}:{finding['line']} "
                     f"{finding['symbol']} {numbers}".rstrip())
    for check, count in sorted(shown.items()):
        if count > STDOUT_LINES_PER_CHECK:
            lines.append(f"{check}: {count - STDOUT_LINES_PER_CHECK} weitere im Bericht (gesamt {count})")
    for entry in report["increased"]:
        lines.append(f"Anstieg: {entry['check']} {entry['file']} {entry['baseline']} → {entry['now']}")
    for entry in report["decreased"]:
        lines.append(f"Gesunken: {entry['check']} {entry['file']} {entry['baseline']} → {entry['now']} "
                     "(`baseline --lower` übernimmt den Stand)")
    for check in report["can_activate"]:
        lines.append(f"{check}: Zählung null in allen Dateien — kann aktiv geschaltet werden")
    lines.append(f"Bericht: {target or (CACHE_DIR / 'report.json').as_posix()}")
    old = sum(finding["state"] == "bereinigung" for finding in report["findings"])
    states = report["states"]
    off = sorted(check for check, state in states.items() if state == "aus")
    if "bereinigung" in states.values():
        clean = f"keine Verschlechterung, {old} Altbefunde in Bereinigung"
    else:
        clean = "konform"
    if off:
        clean = ("kein Befund in den laufenden Prüfungen" if clean == "konform" else clean) + f"; aus: {', '.join(off)}"
    verdict = {
        EXIT_OK: clean,
        EXIT_FINDINGS: "Befunde oder Anstiege",
        EXIT_INCOMPLETE: "unvollständig geprüft — " + ("keine Datei geprüft" if report["files_checked"] == 0
                                                        else "Dateien in `unchecked`"),
    }[code]
    lines.append(f"Ergebnis: {verdict} (Exit {code})")
    return lines


def write_baseline(repo: Path, lower: bool, command: str | None = None) -> list[str]:
    """`baseline`: die Zählungen je Prüfung und Datei festhalten. `lower` senkt nur."""
    repo = Path(repo)
    config = load_config(repo)
    target = repo / BASELINE_PATH
    existing = load_baseline(repo)
    if existing is not None and not lower:
        raise UsageError("baseline.json existiert — `--lower` senkt die Zählungen, anheben nur durch "
                         "Löschen der Datei")
    if existing is None and lower:
        raise UsageError(f"{BASELINE_PATH} fehlt — `baseline` ohne `--lower` legt sie an")
    per_file, unchecked, _ = measure(repo, select_files(repo, None, config.exclude), config)
    blocking = [path for path, _, is_blocking in unchecked if is_blocking]
    if blocking:
        raise UsageError("Baseline nicht geschrieben — nicht prüfbar: " + ", ".join(blocking))
    measured: dict[str, dict[str, int]] = {check: {} for check, state in config.states.items() if state != "aus"}
    for path, items in per_file.items():
        for check, count in _counts(items).items():
            if check in measured:
                measured[check][path] = count
    if lower:
        counts = {check: (files if check not in measured else
                          {path: min(old, measured[check].get(path, 0)) for path, old in files.items()
                           if min(old, measured[check].get(path, 0)) > 0})
                  for check, files in existing.items()}
    else:
        counts = measured
    counts = {check: dict(sorted(files.items())) for check, files in sorted(counts.items())}
    _write_json(target, {"_meta": _meta(command or f"{SCRIPT_CMD} baseline"), "counts": counts})
    total = sum(sum(files.values()) for files in counts.values())
    verb = "Gesenkt" if lower else "Angelegt"
    return [f"{verb}: {BASELINE_PATH.as_posix()} ({total} Fundstellen in {len(counts)} Prüfungen)"]


def init_config(repo: Path) -> list[str]:
    target = Path(repo) / CONFIG_PATH
    if target.exists():
        raise UsageError(f"{CONFIG_PATH} existiert — nicht überschrieben")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(ASSET_CONFIG.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    return [f"Angelegt: {CONFIG_PATH.as_posix()} — Zustände und Grenzwerte dort setzen"]


def write_rules(repo: Path, files: list[str], out: str | None, command: str) -> list[str]:
    text = render_rules(files, command)
    lines = []
    if out is None:
        created = ensure_cache(repo)
        lines.extend([created] if created else [])
        target = Path(repo) / CACHE_DIR / "rules.md"
    else:
        target = Path(repo) / out
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    unknown = [path for path in files if PurePosixPath(path.replace("\\", "/")).suffix.lower() not in LANGUAGES]
    if unknown:
        lines.append("Ohne Sprachregeln (Endung nicht unterstützt): " + ", ".join(unknown))
    lines.append(f"Regelblock: {target.relative_to(repo).as_posix() if target.is_relative_to(repo) else target} "
                 f"({', '.join(rule_sections(files))})")
    return lines


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="check_conventions.py", description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="Wurzel des geprüften Repos (Default: aktueller Ordner)")
    commands = parser.add_subparsers(dest="command", required=True)
    rules = commands.add_parser("rules", help="Regelblock für einen Satz von Dateien")
    rules.add_argument("--files", nargs="+", required=True)
    rules.add_argument("--out")
    check = commands.add_parser("check", help="Zählprüfungen ausführen und report.json schreiben")
    check.add_argument("--diff", metavar="REV")
    check.add_argument("--paths", nargs="+")
    check.add_argument("--out", metavar="DATEI", help="Bericht nur dorthin schreiben, kein Cache")
    baseline = commands.add_parser("baseline", help="Zählungen für die Bereinigung festhalten")
    baseline.add_argument("--lower", action="store_true")
    commands.add_parser("init", help="Konfiguration aus der Vorlage anlegen")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    repo = Path(args.repo).resolve()
    visible = [part for index, part in enumerate(argv)
               if part != "--repo" and not part.startswith("--repo=")
               and (index == 0 or argv[index - 1] != "--repo")]
    command = " ".join([SCRIPT_CMD, *visible])
    code = EXIT_OK
    try:
        if not repo.is_dir():
            raise UsageError(f"--repo ist kein Ordner: {repo}")
        if args.command == "rules":
            lines = write_rules(repo, args.files, args.out, command)
        elif args.command == "check":
            out = str(report_target(args)) if args.out else None
            _, code, lines = run_check(repo, args.paths, args.diff, command, out)
        elif args.command == "baseline":
            lines = write_baseline(repo, args.lower, command)
        else:
            lines = init_config(repo)
    except UsageError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
