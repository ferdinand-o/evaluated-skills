"""parts.py (Spec 30, Teil E): Bedingungen, Regeln und Messwerte der Teilprüfungen."""

import json
import subprocess
import sys
import time

import pytest

from conftest import REPO_ROOT, load_script

parts = load_script("skills/deep-review/scripts/parts.py")
CHECK = REPO_ROOT / "skills" / "code-standards" / "scripts" / "check_conventions.py"


def _diff(path, added=(), removed=(), new=False):
    head = [f"diff --git a/{path} b/{path}"]
    if new:
        head += ["new file mode 100644", "--- /dev/null", f"+++ b/{path}"]
    else:
        head += [f"--- a/{path}", f"+++ b/{path}"]
    body = ["@@ -1,3 +1,4 @@", " unverändert"] + [f"-{line}" for line in removed] + [f"+{line}" for line in added]
    return "\n".join(head + body) + "\n"


def _runs(diff_text, metrics=None):
    return {part["name"]: part["runs"] for part in parts.part_conditions(diff_text, metrics)}


def test_check_out_is_callable_as_parts_needs_it(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    out = tmp_path / "lauf" / "metrics.json"
    done = subprocess.run([sys.executable, str(CHECK), "--repo", str(repo), "check", "--paths", "src/a.py",
                           "--out", str(out)], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0 and json.loads(out.read_text(encoding="utf-8"))["files_checked"] == 1
    assert not (repo / ".skills").exists()


def test_parts_are_three_in_fixed_order_with_reason():
    result = parts.part_conditions(_diff("docs/a.md", added=["Text"]), None)
    assert [p["name"] for p in result] == ["struktur", "kopplung", "duplizierung"]
    assert all(p["runs"] is False and p["reason"] for p in result)
    assert set(result[0]) == {"name", "runs", "reason"}


def test_struktur_runs_for_a_new_source_file_only():
    assert _runs(_diff("src/new.py", added=["X = 1"], new=True))["struktur"] is True
    assert _runs(_diff("docs/new.md", added=["Text"], new=True))["struktur"] is False
    assert _runs(_diff("src/old.py", added=["X = 1"]))["struktur"] is False


@pytest.mark.parametrize("check", ["CS-FILE-SIZE", "CS-CLASS-SIZE", "CS-SVELTE-SCRIPT"])
def test_struktur_runs_for_a_size_finding_in_a_changed_file(check):
    diff = _diff("src/old.py", added=["X = 1"])
    hit = {"findings": [{"check": check, "file": "src/old.py", "line": 1}]}
    other_file = {"findings": [{"check": check, "file": "src/fremd.py", "line": 1}]}
    other_check = {"findings": [{"check": "CS-DOCSTRING-LENGTH", "file": "src/old.py", "line": 1}]}
    assert _runs(diff, hit)["struktur"] is True
    assert _runs(diff, other_file)["struktur"] is False and _runs(diff, other_check)["struktur"] is False


@pytest.mark.parametrize("path, line", [
    ("src/a.py", "import os"),
    ("src/a.py", "from pathlib import Path"),
    ("src/a.rs", "use std::fs;"),
    ("src/Unit1.pas", "uses SysUtils, Classes;"),
    ("src/a.js", "const fs = require('fs');"),
    ("src/a.ts", "import { x } from './x';"),
])
def test_kopplung_runs_for_each_import_form_added_or_removed(path, line):
    assert _runs(_diff(path, added=[line]))["kopplung"] is True
    assert _runs(_diff(path, removed=[line]))["kopplung"] is True


def test_kopplung_does_not_run_without_an_import_line():
    assert _runs(_diff("src/a.py", added=["important = 1", "x = user_import(3)"]))["kopplung"] is False
    assert _runs(_diff("docs/a.md", added=["import os"]))["kopplung"] is False


@pytest.mark.parametrize("path, line", [
    ("src/a.py", "def total(rows):"),
    ("src/a.py", "    async def load(self):"),
    ("src/a.py", "class Rechner:"),
    ("src/a.ts", "export function total(rows) {"),
    ("src/a.rs", "pub fn total(rows: &[u32]) -> u32 {"),
    ("src/Unit1.pas", "procedure TForm1.Rechne;"),
])
def test_duplizierung_runs_for_an_added_definition_head(path, line):
    assert _runs(_diff(path, added=[line]))["duplizierung"] is True


def test_duplizierung_does_not_run_for_a_removed_head_or_plain_lines():
    assert _runs(_diff("src/a.py", removed=["def total(rows):"]))["duplizierung"] is False
    assert _runs(_diff("src/a.py", added=["definition = 3", "    return total"]))["duplizierung"] is False


def test_fixture_shape_function_added_without_import():
    diff = _diff("src/report.py", added=["def total_copy(rows):", "    return sum(r.amount for r in rows)"])
    assert _runs(diff) == {"struktur": False, "kopplung": False, "duplizierung": True}


def test_part_rules_keep_only_the_prefixes_of_the_part():
    dup = parts.part_rules("duplizierung", ["src/a.py"])
    assert dup["state"] == "ok" and dup["ids"] == ["DUP-01"]
    assert "- **DUP-01** " in dup["text"] and "ERR-01" not in dup["text"] and dup["text"].startswith("#### ")
    structure = parts.part_rules("struktur", ["src/a.py"])
    assert {rule.split("-")[0] for rule in structure["ids"]} <= {"MOD", "ABS", "FNC"} and "MOD-01" in structure["ids"]
    coupling = parts.part_rules("kopplung", ["src/a.py"])
    assert {rule.split("-")[0] for rule in coupling["ids"]} <= {"MOD", "STA"} and "STA-01" in coupling["ids"]


def test_part_rules_follow_the_languages_of_the_files():
    python_only = parts.part_rules("struktur", ["src/a.py"])["text"]
    with_ts = parts.part_rules("struktur", ["src/a.py", "web/b.ts"])["text"]
    assert "#### python" in python_only and "#### typescript" not in python_only
    assert "#### typescript" in with_ts


def test_part_rules_lines_are_verbatim_from_code_standards(tmp_path):
    out = tmp_path / "rules.md"
    subprocess.run([sys.executable, str(CHECK), "--repo", str(tmp_path), "rules", "--files", "src/a.py",
                    "--out", str(out)], check=True, capture_output=True)
    original = out.read_text(encoding="utf-8").splitlines()
    for line in parts.part_rules("kopplung", ["src/a.py"])["text"].splitlines():
        if line.startswith("- **"):
            assert line in original


def test_rule_allowed_checks_against_the_ids_of_the_order():
    assert parts.rule_allowed("DUP-01", {"core": ["DUP-01"]}, "src/a.py")
    assert not parts.rule_allowed("ERR-01", {"core": ["DUP-01"]}, "src/a.py")
    assert not parts.rule_allowed(None, {"core": ["DUP-01"]}, "src/a.py")


def test_missing_code_standards_is_a_state_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(parts, "CODE_STANDARDS_SCRIPT", tmp_path / "fehlt" / "check_conventions.py")
    assert parts.available() is False
    assert parts.part_rules("struktur", ["src/a.py"]) == {"state": "missing", "text": "", "ids": []}
    assert parts.MISSING_NOTE == "ohne Regel-IDs — code-standards fehlt"
    assert parts.NONE_DUE == "keine Teilprüfung fällig"


def test_failing_code_standards_is_a_parts_error(monkeypatch, tmp_path):
    script = tmp_path / "check_conventions.py"
    script.write_text("import sys\nsys.stderr.write('Fehler: kaputt')\nsys.exit(2)\n", encoding="utf-8")
    monkeypatch.setattr(parts, "CODE_STANDARDS_SCRIPT", script)
    with pytest.raises(parts.PartsError, match="kaputt"):
        parts.part_rules("struktur", ["src/a.py"])
    with pytest.raises(parts.PartsError, match="Exit 2"):
        parts.collect_metrics(tmp_path, ["src/a.py"], tmp_path / "metrics.json")


def test_collect_metrics_writes_only_into_the_run_folder(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    out = tmp_path / "lauf" / "metrics.json"
    metrics = parts.collect_metrics(repo, ["src/a.py"], out)
    assert metrics["files_checked"] == 1 and metrics["_meta"]["skill"] == "code-standards"
    assert out.is_file() and sorted(p.name for p in repo.iterdir()) == ["src"]


def test_metrics_lines_only_for_files_of_the_packet():
    metrics = {"findings": [
        {"check": "CS-FILE-SIZE", "rule": "MOD-02", "file": "src/a.py", "line": 1, "symbol": "a.py", "value": 900, "limit": 500},
        {"check": "CS-FILE-SIZE", "rule": "MOD-02", "file": "src/b.py", "line": 1, "symbol": "b.py", "value": 800, "limit": 500},
    ]}
    assert parts.metrics_lines(metrics, ["src/a.py"]) == ["- CS-FILE-SIZE (MOD-02) src/a.py:1 a.py 900 > 500"]


@pytest.mark.parametrize("part", ["struktur", "kopplung", "duplizierung"])
def test_part_text_comes_from_the_reference(part):
    text = parts.part_text(part)
    assert text.startswith("Prüfe die Dateien dieses Pakets ausschließlich") and "origin" in text
    assert not any(line.startswith(">") for line in text.splitlines())


def test_part_text_missing_section_is_an_error(tmp_path):
    reference = tmp_path / "parts.md"
    reference.write_text("# leer\n", encoding="utf-8")
    with pytest.raises(parts.PartsError, match="kopplung"):
        parts.part_text("kopplung", reference)


@pytest.mark.parametrize("path, line", [
    ("src/lib.rs", "pub use crate::db::Pool;"),
    ("src/lib.rs", "pub(crate) use super::store;"),
    ("src/lib.rs", "extern crate serde;"),
    ("src/lib.rs", "mod db;"),
    ("src/a.ts", "export * from './x';"),
    ("src/a.ts", "export { a, b } from \"./y\";"),
    ("src/a.ts", "const loaded = await import('./x');"),
])
def test_kopplung_runs_for_reexports_and_imports_inside_a_line(path, line):
    assert _runs(_diff(path, added=[line]))["kopplung"] is True


@pytest.mark.parametrize("path, line", [
    ("src/a.py", "uses = []"),
    ("src/a.py", "use = True"),
    ("src/a.py", "x = require(3)"),
    ("src/a.py", "    import the rows as they come."),
    ("src/U.pas", "  use := 1;"),
    ("src/a.ts", "uses.push(row);"),
])
def test_kopplung_ignores_lines_that_are_no_import_in_the_language_of_the_file(path, line):
    assert _runs(_diff(path, added=[line]))["kopplung"] is False


@pytest.mark.parametrize("line", ["Uses SysUtils, Classes;", "USES SysUtils;"])
def test_kopplung_reads_delphi_uses_in_any_case(line):
    assert _runs(_diff("src/U.pas", added=[line]))["kopplung"] is True


@pytest.mark.parametrize("path, line", [
    ("src/a.ts", "export const total = (rows: Row[]) => rows.length;"),
    ("src/a.ts", "const load = async (id) => {"),
    ("src/a.ts", "const parse = function (text) {"),
    ("src/a.ts", "  async load(id: string): Promise<Row> {"),
    ("src/a.ts", "  private static parse(text: string): Row {"),
    ("src/a.ts", "export abstract class Repository {"),
    ("src/a.js", "function* rows() {"),
    ("src/a.rs", "pub const fn limit() -> u32 {"),
    ("src/a.rs", "unsafe fn raw() {"),
    ("src/a.rs", "impl Store for Memory {"),
    ("src/a.rs", "pub(crate) struct Pool {"),
    ("src/U.pas", "  TFoo = class(TObject)"),
])
def test_duplizierung_runs_for_further_definition_forms(path, line):
    assert _runs(_diff(path, added=[line]))["duplizierung"] is True


@pytest.mark.parametrize("path, line", [
    ("src/a.py", "    class names are kept as written."),
    ("src/a.py", "    Def total is the sum of all rows."),
    ("src/a.ts", "  if (rows) {"),
    ("src/a.ts", "  it('zählt', function () {"),
    ("src/U.pas", "  TFoo = class;"),
])
def test_duplizierung_ignores_prose_and_control_flow(path, line):
    assert _runs(_diff(path, added=[line]))["duplizierung"] is False


def test_source_suffixes_follow_the_languages_of_code_standards():
    check = load_script("skills/code-standards/scripts/check_conventions.py")
    assert set(parts.SOURCE_SUFFIXES) == set(check.LANGUAGES)
    created = _diff("src/a.mts", added=["import { x } from './x.mjs';", "export function total() {"], new=True)
    assert _runs(created) == {"struktur": True, "kopplung": True, "duplizierung": True}


def test_quoted_diff_header_does_not_inherit_the_file_before():
    name = "specs/Spec 30 \\342\\200\\223 plan.md"
    quoted = (f'diff --git "a/{name}" "b/{name}"\nnew file mode 100644\n--- /dev/null\n+++ "b/{name}"\n'
              "@@ -0,0 +1,2 @@\n+import os\n+def neu():\n")
    diff = _diff("skills/triage.py", added=["X = 2"], removed=["X = 1"]) + quoted
    assert _runs(diff) == {"struktur": False, "kopplung": False, "duplizierung": False}


def test_unmeasured_changed_file_is_named_in_reason_and_metrics_lines():
    metrics = {"findings": [], "unchecked": [{"file": "src/kaputt.py", "reason": "Syntaxfehler für Python 3.12"}]}
    conditions = parts.part_conditions(_diff("src/kaputt.py", added=["X = ("]), metrics)
    structure = next(p for p in conditions if p["name"] == "struktur")
    assert structure["runs"] is False
    assert "nicht gemessen — src/kaputt.py: Syntaxfehler für Python 3.12" in structure["reason"]
    assert parts.metrics_lines(metrics, ["src/kaputt.py"]) == [
        "- nicht gemessen — src/kaputt.py: Syntaxfehler für Python 3.12"]
    assert parts.metrics_lines(metrics, ["src/a.py"]) == []


def test_rule_allowed_follows_the_language_of_the_file():
    rules = parts.part_rules("struktur", ["src/a.py", "src/U.pas"])
    assert "MOD-02" in rules["ids"] and "MOD-02" in rules["sections"]["delphi"]
    assert parts.rule_allowed("MOD-02", rules["sections"], "src/U.pas")
    assert not parts.rule_allowed("MOD-02", rules["sections"], "src/a.py")
    assert parts.rule_allowed("MOD-01", rules["sections"], "src/a.py")
    assert parts.rule_allowed("ABS-01", rules["sections"], "src/a.py")


def test_calls_of_code_standards_stay_under_the_chunk_length(monkeypatch, tmp_path):
    lengths = []
    real_run = parts._run
    monkeypatch.setattr(parts, "_run",
                        lambda args, repo: lengths.append(sum(len(arg) + 1 for arg in args)) or real_run(args, repo))
    repo = tmp_path / "repo"
    names = [f"src/{'langer_ordnername_' * 3}{index:04d}/modul.py" for index in range(300)]
    for name in names:
        (repo / name).parent.mkdir(parents=True)
        (repo / name).write_text("X = 1\n", encoding="utf-8")
    assert sum(len(name) + 1 for name in names) > 2 * parts.ARG_CHUNK_CHARS
    metrics = parts.collect_metrics(repo, names, tmp_path / "lauf" / "metrics.json")
    rules = parts.part_rules("struktur", names + ["web/a.ts"])
    assert metrics["files_checked"] == 300
    assert json.loads((tmp_path / "lauf" / "metrics.json").read_text(encoding="utf-8"))["files_checked"] == 300
    assert "#### python" in rules["text"] and "#### typescript" in rules["text"]
    assert len(lengths) > 2 and max(lengths) <= parts.ARG_CHUNK_CHARS + 600


@pytest.mark.parametrize("path, line", [
    ("src/a.ts", "  f(): " + " " * 20000 + "x"),
    ("src/a.ts", "  f" + " " * 20000 + "x"),
    ("src/a.ts", " " * 20000 + "x"),
    ("src/a.ts", "function" + " " * 20000 + "x"),
    ("src/a.ts", "  async on(cb: () => void): " + " " * 20000 + "x"),
    ("src/a.ts", "  handle = " + " " * 20000 + "x"),
    ("src/a.ts", "export default " + " " * 20000 + "x"),
    ("src/a.py", "import os" + " " * 20000 + "x"),
    ("src/a.py", "def f" + " " * 20000 + "x"),
    ("src/a.rs", "pub " + " " * 20000 + "x"),
    ("src/U.pas", "  TFoo" + " " * 20000 + "x"),
])
def test_conditions_stay_linear_on_long_lines(path, line):
    started = time.perf_counter()
    _runs(_diff(path, added=[line]))
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("line", [
    "  constructor(",
    "  public async load(",
    "  handle = (e: Event) => {",
    "  private handle = async (e: Event): Promise<void> => {",
    "  async on(cb: () => void): Promise<void> {",
    "export default function () {",
    "export default async function* () {",
    "export default class {",
    "export default class extends Base {",
])
def test_duplizierung_runs_for_wrapped_and_anonymous_typescript_heads(line):
    assert _runs(_diff("src/a.ts", added=[line]))["duplizierung"] is True


@pytest.mark.parametrize("line", [
    "  foo(",
    "  console.log(",
    "  expect(result).toEqual(",
    "  if (",
    "  return (",
    "  const view = (",
    "  if (ready) {",
    "  x = y + 1;",
    "  await load(id);",
    "  items.forEach((item) => {",
])
def test_duplizierung_ignores_calls_and_control_flow_in_typescript(line):
    assert _runs(_diff("src/a.ts", added=[line]))["duplizierung"] is False


@pytest.mark.parametrize("header_path, shown", [
    ('src/q\\"x.py', 'src/q"x.py'),
    ("src/tab\\there.py", "src/tab\there.py"),
    ("src/back\\\\slash.py", "src/back\\slash.py"),
    ("src/gr\\303\\266\\303\\237e.py", "src/größe.py"),
])
def test_quoted_diff_header_is_decoded(header_path, shown):
    diff = (f'diff --git "a/{header_path}" "b/{header_path}"\nnew file mode 100644\n--- /dev/null\n'
            f'+++ "b/{header_path}"\n@@ -0,0 +1,2 @@\n+import os\n+def neu():\n')
    reasons = {p["name"]: p["reason"] for p in parts.part_conditions(diff, None)}
    assert reasons["struktur"] == f"legt eine Quelldatei an: {shown}"
    assert reasons["kopplung"] == f"Importzeile geändert: {shown}: import os"


def test_parts_is_tier_one_and_imports_no_review_kit():
    source = (REPO_ROOT / "skills" / "deep-review" / "scripts" / "parts.py").read_text(encoding="utf-8")
    imports = "\n".join(line for line in source.splitlines() if line.startswith(("import ", "from ")))
    assert "review_kit" not in imports and "check_conventions" not in imports and "Tier 1" in source
