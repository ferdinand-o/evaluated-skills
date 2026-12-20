import json
from pathlib import Path
import re

import pytest
import shutil
import subprocess
import sys

from conftest import REPO_ROOT, load_script
from evalkit.runner import grade
from evalkit.schema import load_evals
from evalkit.workspace import prepare

ptt = load_script("skills/subagent-dev/scripts/plan_to_tasks.py")

SAMPLE_PLAN = """# Beispiel Plan

## Global Constraints

- Alles auf Deutsch.

---

### Task 1: Parser

**Files:**
- Create: `src/parser.py`
- Test: `tests/test_parser.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces:
  - `parse(line: str) -> dict`

- [ ] **Step 1: Write the failing test**

- [ ] **Step 2: Implement**

### Task 2: CLI

**Files:**
- Create: `src/cli.py`

**Interfaces:**
- Consumes: `parse(line: str) -> dict` aus Task 1
- Produces:
  - `main(argv: list[str]) -> int`

- [ ] **Step 1: Write the failing test**

### Task 3: Config-Datei anfassen

**Files:**
- Modify: `config/settings.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: Write the failing test**

### Task 4: Dieselbe Config-Datei

**Files:**
- Modify: `config/settings.py:10-20`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: Write the failing test**
"""


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


# --------------------------------------------------------------------------
# Task 1: Parser + Überlappungsmatrix
# --------------------------------------------------------------------------


def test_parse_plan_extracts_four_tasks():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    assert [t.id for t in doc.tasks] == [1, 2, 3, 4]
    assert doc.tasks[0].title == "Parser"
    assert "Alles auf Deutsch" in doc.global_constraints


def test_parse_plan_strips_line_ranges_from_files():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    task4 = doc.tasks[3]
    assert task4.files[0].path == "config/settings.py"
    assert task4.files[0].raw == "config/settings.py:10-20"


def test_parse_plan_global_constraints_excludes_its_own_heading():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    assert not doc.global_constraints.startswith("#")
    assert doc.global_constraints.startswith("- Alles auf Deutsch.")


def test_parse_plan_captures_steps_and_interfaces():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    task2 = doc.tasks[1]
    assert "parse(line: str) -> dict" in task2.consumes
    assert task2.steps == ["Step 1: Write the failing test"]


def test_overlap_graph_flags_shared_file():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    overlap = ptt.build_overlap_graph(doc.tasks)
    assert overlap[3] == {4}
    assert overlap[4] == {3}
    # Task 3/4 (dieselbe Config-Datei) überlappen nicht mit Task 1 — das
    # Interface-Overlap zwischen 1 und 2 wird in der nächsten Testfunktion
    # separat geprüft.
    assert overlap[1] - {2} == set()
    assert 3 not in overlap[1] and 4 not in overlap[1]


def test_overlap_graph_flags_interface_dependency():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    overlap = ptt.build_overlap_graph(doc.tasks)
    # Task 2 konsumiert parse(), das Task 1 produziert -> Abhängigkeit trotz
    # disjunkter Files. Beide Richtungen tragen dieselbe Kante.
    assert 1 in overlap[2]
    assert 2 in overlap[1]


def test_gate_verdict_coupled_pair_below_threshold_is_sequential():
    tasks = [t for t in ptt.parse_plan(SAMPLE_PLAN).tasks if t.id in (1, 2)]
    overlap = {1: {2}, 2: {1}}
    result = ptt.gate_verdict(tasks, overlap)
    assert result.verdict == "sequential"
    assert result.parallel_group == []
    assert result.reasoning


def test_gate_verdict_disjoint_pair_below_threshold_is_no_delegate():
    """Der Anti-Zeremonie-Fall: zwei völlig unabhängige Tasks sind unter der
    Schwelle keinen Dispatch-Overhead wert — anders als ein gekoppeltes Paar,
    das trotzdem sequenziell dispatcht werden würde."""
    tasks = [t for t in ptt.parse_plan(SAMPLE_PLAN).tasks if t.id in (3, 4)]
    overlap = {3: set(), 4: set()}
    result = ptt.gate_verdict(tasks, overlap)
    assert result.verdict == "no-delegate"
    assert result.parallel_group == []
    assert result.reasoning


def test_gate_verdict_unknown_files_forces_overlap():
    plan = SAMPLE_PLAN.replace(
        "**Files:**\n- Create: `src/cli.py`", "**Files:**\n- siehe Diskussion"
    )
    doc = ptt.parse_plan(plan)
    task2 = next(t for t in doc.tasks if t.id == 2)
    assert task2.files_unknown is True
    overlap = ptt.build_overlap_graph(doc.tasks)
    # Eine Task mit unbekannten Files überlappt konservativ mit allen anderen.
    assert overlap[2] == {1, 3, 4}


def test_parse_plan_rejects_text_without_task_headers():
    import pytest
    with pytest.raises(ptt.PlanParseError):
        ptt.parse_plan("# Kein Plan\n\nNur Prosa, keine Task-Header.")


def test_parse_plan_rejects_duplicate_task_ids():
    import pytest
    dup = SAMPLE_PLAN + "\n### Task 1: Doppelt\n\n**Files:**\n- Create: `x.py`\n"
    with pytest.raises(ptt.PlanParseError):
        ptt.parse_plan(dup)


def test_parse_plan_ignores_task_headers_inside_fenced_code():
    """Ein Plan, der (wie dieser hier) einen Beispiel-Plan als Codeblock
    zitiert, darf die zitierten '### Task N:'-Header nicht als echte Struktur
    lesen — sonst kollidieren Task-IDs oder Files:/Steps: werden verfälscht."""
    plan = SAMPLE_PLAN.replace(
        "- [ ] **Step 1: Write the failing test**\n\n- [ ] **Step 2: Implement**",
        "- [ ] **Step 1: Write the failing test**\n\n"
        "```python\nZITAT = '''\n### Task 1: Geister-Task\n\n"
        "**Files:**\n- Create: `geist.py`\n'''\n```\n\n"
        "- [ ] **Step 2: Implement**",
    )
    doc = ptt.parse_plan(plan)
    assert [t.id for t in doc.tasks] == [1, 2, 3, 4]
    assert doc.tasks[0].files[0].path == "src/parser.py"


def test_gate_verdict_at_least_three_singletons_is_parallel():
    plan = """## Global Constraints

- x

---

### Task 1: A

**Files:**
- Create: `a.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**

### Task 2: B

**Files:**
- Create: `b.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**

### Task 3: C

**Files:**
- Create: `c.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**
"""
    doc = ptt.parse_plan(plan)
    overlap = ptt.build_overlap_graph(doc.tasks)
    result = ptt.gate_verdict(doc.tasks, overlap)
    assert result.verdict == "parallel"
    assert sorted(result.parallel_group) == [1, 2, 3]


# --------------------------------------------------------------------------
# Task 2: Task-Dateien, generate/verify-CLI
# --------------------------------------------------------------------------


def test_render_task_file_contains_required_sections():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    task1 = doc.tasks[0]
    rendered = _render(task1, doc)
    assert rendered.startswith("<!-- skill: subagent-dev | schema: 1 | generated:")
    for heading in ("## Ziel", "## Datei-Allowlist", "## Interfaces", "## Akzeptanzkriterien", "## Global Constraints", "## Nicht-Ziele"):
        assert heading in rendered
    assert "src/parser.py" in rendered
    block = ptt.parse_task_machine_block(rendered)
    assert block["allowlist"] == ["src/parser.py", "tests/test_parser.py"]
    assert {"kind": "fn", "name": "parse", "arity": 1} in block["produces"]


def test_write_tasks_creates_gate_and_task_files(tmp_path):
    doc = ptt.parse_plan(SAMPLE_PLAN)
    result = ptt.write_tasks(doc, "docs/superpowers/plans/x.md", tmp_path)
    assert (tmp_path / "gate.json").is_file()
    gate = json.loads((tmp_path / "gate.json").read_text(encoding="utf-8"))
    assert gate["_meta"]["skill"] == "subagent-dev"
    assert len(result["task_files"]) == 4
    for path in result["task_files"].values():
        assert path.is_file()


def test_extract_produced_symbols_reads_name_and_arity():
    symbols = [(n, a) for _, n, a in ptt.extract_symbols("- Produces:\n  - `parse(line: str) -> dict`\n  - `Config`")]
    names = {s[0]: s[1] for s in symbols}
    assert names["parse"] == 1
    assert names["Config"] is None


def test_check_allowlist_flags_file_outside_allowlist(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    (tmp_path / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("y = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "change")

    violations = ptt.check_allowlist(tmp_path, base, ["src/a.py"])
    assert violations == ["other.py"]


def test_check_allowlist_allows_directory_prefix(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    (tmp_path / "src" / "b.py").write_text("y = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "change")

    violations = ptt.check_allowlist(tmp_path, base, ["src"])
    assert violations == []


def test_check_produces_detects_missing_and_present(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "def parse(line):\n    return {}\n", encoding="utf-8"
    )
    results = ptt.check_produces(tmp_path, ["src/a.py"], [("parse", 1), ("missing_fn", 0)])
    by_name = {r["name"]: r["status"] for r in results}
    assert by_name["parse"] == "present"
    assert by_name["missing_fn"] == "missing"


def test_check_produces_detects_arity_mismatch(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "def parse(line, extra):\n    return {}\n", encoding="utf-8"
    )
    results = ptt.check_produces(tmp_path, ["src/a.py"], [("parse", 1)])
    assert results[0]["status"] == "arity_mismatch"


def test_check_produces_never_imports_module_with_side_effects(tmp_path):
    """Ein Modul, das beim Import abstürzen würde, darf `check_produces` trotzdem
    prüfen können — das Skript liest per `ast`, führt den Code nie aus."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "raise RuntimeError('würde beim Import crashen')\n\n\ndef parse(line):\n    return {}\n",
        encoding="utf-8",
    )
    results = ptt.check_produces(tmp_path, ["src/a.py"], [("parse", 1)])
    assert results[0]["status"] == "present"


def test_main_generate_writes_files(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(SAMPLE_PLAN, encoding="utf-8")
    out_dir = tmp_path / "out"
    code = ptt.main(["generate", str(plan_path), "--out-dir", str(out_dir)])
    assert code == 0
    assert (out_dir / "gate.json").is_file()


def test_main_generate_respects_task_filter(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(SAMPLE_PLAN, encoding="utf-8")
    out_dir = tmp_path / "out"
    code = ptt.main(["generate", str(plan_path), "--tasks", "1,2", "--out-dir", str(out_dir)])
    assert code == 0
    gate = json.loads((out_dir / "gate.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in gate["tasks"]] == [1, 2]


def test_main_verify_reports_violation(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()
    (tmp_path / "outside.py").write_text("z = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "change")

    doc = ptt.parse_plan(SAMPLE_PLAN)
    # Task-Verzeichnis bewusst außerhalb des geprüften Worktrees: In echter
    # Nutzung liegt `.skills/cache/tasks/` im Plan-Repo, während `verify` gegen
    # den isolierten Worktree eines einzelnen Task-Dispatches läuft.
    task_dir = tmp_path.parent / "tasks-out-of-worktree"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--base", base])
    assert code == 1


def test_main_verify_writes_json_artifact_when_out_given(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line, extra):\n    return {}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")

    doc = ptt.parse_plan(SAMPLE_PLAN)
    task_dir = tmp_path.parent / "tasks-out-artifact"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"
    out_path = tmp_path.parent / "verify-out" / "task-1.json"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--out", str(out_path)])
    assert code == 1
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["_meta"]["skill"] == "subagent-dev"
    assert payload["ok"] is False
    assert payload["produces"][0]["status"] == "arity_mismatch"


def test_main_verify_passes_when_clean(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    doc = ptt.parse_plan(SAMPLE_PLAN)
    task_dir = tmp_path.parent / "tasks-out-of-worktree-clean"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--base", base])
    assert code == 0


# --------------------------------------------------------------------------
# Fix-Runde: D1 — verify meldet nie PASS für eine übersprungene Allowlist-Prüfung
# --------------------------------------------------------------------------


def test_verify_without_base_never_reports_pass_even_if_allowlist_violated(tmp_path):
    """Reproduziert D1: --base fehlt, ein Agent hat nachweislich außerhalb
    seiner Allowlist geschrieben (src/secrets.py) — vorher meldete das Skript
    trotzdem 'ok': true, weil check_allowlist ohne --base gar nicht lief."""
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (tmp_path / "src" / "secrets.py").write_text("TOKEN = 'x'\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")

    doc = ptt.parse_plan(SAMPLE_PLAN)
    task_dir = tmp_path.parent / "tasks-d1-no-base"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"
    out_path = tmp_path.parent / "verify-d1-no-base.json"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--out", str(out_path)])
    assert code != 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["allowlist_checked"] is False
    assert payload["verdict"] != "pass"
    assert payload["ok"] is False


def test_verify_without_base_reports_unverified_not_fail_when_nothing_else_wrong(tmp_path):
    """Produces stimmt, nur die Allowlist-Prüfung ist ungeprüft — das Verdikt
    ist 'unverified', keine erfundene Zustimmung und kein erfundener Fehler."""
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")

    doc = ptt.parse_plan(SAMPLE_PLAN)
    task_dir = tmp_path.parent / "tasks-d1-unverified"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"
    out_path = tmp_path.parent / "verify-d1-unverified.json"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--out", str(out_path)])
    assert code != 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["verdict"] == "unverified"
    assert payload["ok"] is False


def test_verify_with_base_still_reports_pass_when_actually_clean(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    doc = ptt.parse_plan(SAMPLE_PLAN)
    task_dir = tmp_path.parent / "tasks-d1-pass"
    ptt.write_tasks(doc, "plan.md", task_dir)
    task_file = task_dir / "task-1-parser.md"
    out_path = tmp_path.parent / "verify-d1-pass.json"

    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(tmp_path), "--base", base, "--out", str(out_path)])
    assert code == 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["allowlist_checked"] is True
    assert payload["verdict"] == "pass"
    assert payload["ok"] is True


# --------------------------------------------------------------------------
# Fix-Runde: D2 — Datei-Überlappung normalisiert Case/Absolut/Glob/Backslash,
# und ein nicht erkanntes Files:-Vokabular (Rename mit eigenem Wortlaut) macht
# die Task-Files unsicher statt spurlos zu verschwinden.
# --------------------------------------------------------------------------


def test_paths_overlap_ignores_case_drift():
    assert ptt._paths_overlap("Config/settings.py", "config/settings.py") is True


def test_paths_overlap_matches_absolute_against_relative():
    assert ptt._paths_overlap("/home/user/repo/src/a.py", "src/a.py") is True


def test_paths_overlap_treats_double_star_glob_as_its_root_directory():
    assert ptt._paths_overlap("src/**/*.py", "src/utils.py") is True


def test_paths_overlap_treats_single_star_glob_as_its_root_directory():
    assert ptt._paths_overlap("src/*.py", "src/utils.py") is True


def test_paths_overlap_normalizes_windows_backslashes():
    assert ptt._paths_overlap("config\\shared.yaml", "config/shared.yaml") is True


def test_paths_overlap_still_false_for_genuinely_unrelated_paths():
    """Regressionsschutz: die neuen Regeln dürfen nicht alles zu einer
    Überlappung machen."""
    assert ptt._paths_overlap("src/parser.py", "docs/notes.md") is False


def test_parse_files_recognizes_explicit_rename_line():
    block = (
        "\n**Files:**\n"
        "- Rename: `helpers.py` -> `utils.py`\n"
        "\n**Interfaces:**\n- Consumes: nichts Neues\n- Produces: nichts Neues\n"
        "\n- [ ] **Step 1: x**\n"
    )
    refs, files_unknown = ptt._parse_files(block)
    assert files_unknown is False
    assert {r.path for r in refs} == {"helpers.py", "utils.py"}


def test_parse_files_rename_creates_real_overlap_with_touching_task():
    """Reproduziert den 'schwersten' Fall aus D2: Task 1 benennt helpers.py in
    utils.py um, Task 2 modifiziert utils.py — das muss jetzt als echte
    Datei-Überlappung erkannt werden, nicht stillschweigend übersehen."""
    plan = """## Global Constraints

- x

---

### Task 1: Rename helpers

**Files:**
- Rename: `helpers.py` -> `utils.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**

### Task 2: Touch utils

**Files:**
- Modify: `utils.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**
"""
    doc = ptt.parse_plan(plan)
    overlap = ptt.build_overlap_graph(doc.tasks)
    assert overlap[1] == {2}
    assert overlap[2] == {1}


def test_parse_files_unrecognized_verb_forces_files_unknown():
    """Sicherheitsnetz: eine Bullet-Zeile im Files:-Block mit einem Verb, das
    kein bekanntes Muster erfüllt, macht die ganze Task-Files-Liste unsicher —
    selbst wenn andere Zeilen im selben Block sauber geparst wurden."""
    block = (
        "\n**Files:**\n"
        "- Modify: `config.py`\n"
        "- Touch: `weird.py`\n"
        "\n**Interfaces:**\n- Consumes: nichts Neues\n- Produces: nichts Neues\n"
        "\n- [ ] **Step 1: x**\n"
    )
    refs, files_unknown = ptt._parse_files(block)
    assert files_unknown is True
    # Die erkannte Zeile wird trotzdem übernommen — files_unknown ist die
    # Sicherung, kein Grund, bereits Geparstes wegzuwerfen.
    assert any(r.path == "config.py" for r in refs)


# --------------------------------------------------------------------------
# Fix-Runde: D3 — Interface-Prosa ohne Backtick-Symbol macht die Task unsicher
# --------------------------------------------------------------------------


def test_has_unrecognized_prose_flags_plain_prose():
    assert ptt._has_unrecognized_prose("die Parse-Funktion aus Task 1, um Zeilen zu verarbeiten") is True


def test_has_unrecognized_prose_accepts_nichts_neues():
    assert ptt._has_unrecognized_prose("nichts Neues") is False
    assert ptt._has_unrecognized_prose("(nichts Neues)") is False
    assert ptt._has_unrecognized_prose("") is False


def test_has_unrecognized_prose_accepts_text_with_backtick_symbol():
    assert ptt._has_unrecognized_prose("`parse(line: str) -> dict` aus Task 1") is False


def test_gate_verdict_forces_serialization_when_consumes_is_unrecognized_prose():
    """Reproduziert D3: vier dateiseitig disjunkte Tasks, aber Task 2s
    Consumes:-Feld nennt eine echte Abhängigkeit in reiner Prosa ohne
    Backticks. Vorher: verdict='parallel' mit der aktiv falschen Begründung
    'Keine ... überlappt'. Jetzt: die Prosa macht Task 2 sicherheitshalber
    mit jeder anderen Task überlappend."""
    plan = """## Global Constraints

- x

---

### Task 1: Parser

**Files:**
- Create: `a.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces:
  - `parse(line: str) -> dict`

- [ ] **Step 1: x**

### Task 2: Consumer

**Files:**
- Create: `b.py`

**Interfaces:**
- Consumes: die Parse-Funktion aus Task 1, um Zeilen zu verarbeiten
- Produces: nichts Neues

- [ ] **Step 1: x**

### Task 3: C

**Files:**
- Create: `c.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**

### Task 4: D

**Files:**
- Create: `d.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: x**
"""
    doc = ptt.parse_plan(plan)
    task2 = next(t for t in doc.tasks if t.id == 2)
    assert task2.interfaces_unknown is True

    overlap = ptt.build_overlap_graph(doc.tasks)
    assert overlap[2] == {1, 3, 4}

    result = ptt.gate_verdict(doc.tasks, overlap)
    # Task 2 überlappt jetzt mit allem -> nur Tasks 1, 3, 4 sind Singleton-
    # Kandidaten, das sind lediglich drei, und Task 2 selbst ist blockiert.
    assert 2 not in result.parallel_group


# --------------------------------------------------------------------------
# Fix-Runde: L2 — check_produces verwechselt keine gleichnamigen Definitionen
# unterschiedlichen Scopes mehr stillschweigend
# --------------------------------------------------------------------------


def test_check_produces_reports_ambiguous_when_no_definition_matches_and_several_exist(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "def parse(line, extra):\n    return {}\n\n\nclass A:\n    def helper(self, x, y):\n        pass\n\n\nclass B:\n    def helper(self, x, y, z):\n        pass\n",
        encoding="utf-8",
    )
    results = ptt.check_produces(tmp_path, ["src/a.py"], [("helper", 1)])
    assert results[0]["status"] == "ambiguous"
    assert "2 unterschiedliche" in results[0]["detail"] or "unterschiedliche Definitionen" in results[0]["detail"]


def test_check_produces_present_with_note_when_one_of_several_definitions_matches(tmp_path):
    """Der Top-Level-Fall aus L2: eine drifted Top-Level-Funktion (Arity 2)
    UND eine unabhängige, richtig-signierte innere Funktion (Arity 1)
    desselben Namens. check_produces darf das Symbol nicht länger anhand der
    zufällig zuletzt besuchten Definition beurteilen, sondern muss die
    Mehrdeutigkeit im Detail-Text offenlegen."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        "def parse(line, extra):\n    def parse(line):\n        return {}\n    return parse(line)\n",
        encoding="utf-8",
    )
    results = ptt.check_produces(tmp_path, ["src/a.py"], [("parse", 1)])
    assert results[0]["status"] == "present"
    assert "weitere Definitionen" in results[0]["detail"]


# --------------------------------------------------------------------------
# Fix-Runde: L3 — check_allowlist parst uncommittete Umbenennungen korrekt
# --------------------------------------------------------------------------


def test_check_allowlist_handles_uncommitted_rename_within_allowlist(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "old_name.py").write_text("def old():\n    return 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()

    git(tmp_path, "mv", "src/old_name.py", "src/new_name.py")

    # Allowlist enthält beide Pfade, wie plan_to_tasks.py sie aus einer
    # 'Rename:'-Zeile ableiten würde (D2).
    violations = ptt.check_allowlist(tmp_path, base, ["src/old_name.py", "src/new_name.py"])
    assert violations == []


def test_check_allowlist_uncommitted_rename_outside_allowlist_is_a_legible_violation(tmp_path):
    """Vorher: 'src/old_name.py -> src/new_name.py' als EIN Pfad, der mit
    nichts matchen kann. Jetzt: zwei echte, einzeln nachvollziehbare Pfade."""
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "old_name.py").write_text("def old():\n    return 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout.strip()
    git(tmp_path, "mv", "src/old_name.py", "src/new_name.py")

    violations = ptt.check_allowlist(tmp_path, base, ["src/unrelated.py"])
    assert " -> " not in " ".join(violations)
    assert set(violations) == {"src/old_name.py", "src/new_name.py"}


# --- Fail-Closed für Backtick-Ausdrücke ohne Bezeichner + Lint (Einsatz an Spec 15) ---

def _task_block(interfaces: str) -> str:
    return (
        "### Task 1: X\n\n**Files:**\n- Create: `a.py`\n\n**Interfaces:**\n"
        + interfaces + "\n\n- [ ] **Step 1: tun**\n"
    )


def test_backtick_span_without_identifier_makes_interfaces_unknown():
    """Das Fail-Open aus known-limits: `Unverified:` liefert kein Symbol, wurde
    aber nicht als unbekannt markiert, weil ein Backtick vorhanden war."""
    doc = ptt.parse_plan(_task_block("- Consumes: (nichts Neues)\n- Produces: `Unverified:`, `token_next`"))
    assert doc.tasks[0].interfaces_unknown is True
    assert ptt.unextractable_backtick_spans("`Unverified:`, `token_next`") == ["Unverified:"]


def test_valid_identifier_symbols_keep_interfaces_known():
    doc = ptt.parse_plan(_task_block("- Consumes: (nichts Neues)\n- Produces: `marker_unverified`, `token_next`"))
    assert doc.tasks[0].interfaces_unknown is False


def test_sub_bullets_under_produces_are_symbols_not_prose():
    """Die übliche Form im Repo: `- Produces:` allein, darunter je Symbol ein
    eingerückter Bullet. Muss Symbole liefern, keine Prosa-Befunde."""
    block = _task_block(
        "- Consumes: `evalkit`\n- Produces:\n  - `collect.commits(repo, rev)`\n  - `collect.main(argv)`"
    )
    consumes, produces, stray = ptt._interface_lines(block)
    assert stray == []
    assert [n for _, n, _ in ptt.extract_symbols(produces)] == ["collect.commits", "collect.main"]
    assert ptt.parse_plan(block).tasks[0].interfaces_unknown is False


def test_prose_paragraph_after_produces_is_stray_not_swallowed():
    """Der zweite Defekt aus known-limits: Prosa unter dem Interfaces-Block lief
    in Produces hinein und machte die Task unbekannt — sequential mit falscher
    Begründung."""
    block = _task_block("- Consumes: (nichts Neues)\n- Produces: `token_next`\nOhne diesen Task ist nichts erreichbar.")
    consumes, produces, stray = ptt._interface_lines(block)
    assert produces == "`token_next`"
    assert stray == ["Ohne diesen Task ist nichts erreichbar."]
    assert ptt.parse_plan(block).tasks[0].interfaces_unknown is False


HEADER = "<!-- skill: impl-plan | schema: 1 | generated: von Hand nach skills/impl-plan/assets/plan-template.md -->"

CLEAN_PLAN = HEADER + """

# P

**Goal:** x
**Spec:** `spec.md`

### Task 1: A

**Files:**
- Create: `a.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `parse(line)`

- [ ] **Step 1: tun**
"""

DIRTY_PLAN = """# P

**Goal:** x
**Spec:** `fehlt.md`

### Task 1: A

**Files:**
- Create: `a.py`
- Touch: `b.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `Unverified:`
Prosa hier.

- [ ] **Step 1: tun** TBD

### Task 2: B

**Files:**
- Create: `c.py`

**Interfaces:**
- Consumes: `parse(line)`
- Produces: (nichts Neues)

- [ ] ohne Step-Format
"""


def test_lint_clean_plan_has_no_findings(tmp_path):
    (tmp_path / "spec.md").write_text("s", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(CLEAN_PLAN, encoding="utf-8")
    assert ptt.lint_plan(CLEAN_PLAN, plan) == []


def test_lint_names_every_reason(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(DIRTY_PLAN, encoding="utf-8")
    messages = [f.render() for f in ptt.lint_plan(DIRTY_PLAN, plan)]
    joined = "\n".join(messages)
    assert "fehlt.md" in joined and "nicht gefunden" in joined
    assert "Platzhalter 'TBD'" in joined
    assert "Touch:" in joined and "files_unknown" in joined
    assert "`Unverified:`" in joined and "fail-closed" in joined
    assert "Prosa im Interfaces-Block" in joined and "Prosa hier." in joined
    assert "Task 2: keine Steps" in joined
    assert "Kopfzeile fehlt" in joined


def test_main_lint_exit_codes(tmp_path, capsys):
    (tmp_path / "spec.md").write_text("s", encoding="utf-8")
    clean = tmp_path / "clean.md"; clean.write_text(CLEAN_PLAN, encoding="utf-8")
    dirty = tmp_path / "dirty.md"; dirty.write_text(DIRTY_PLAN, encoding="utf-8")
    broken = tmp_path / "broken.md"; broken.write_text("# kein Task\n", encoding="utf-8")
    out = tmp_path / "lint.json"

    assert ptt.main(["lint", str(clean)]) == 0
    assert "Keine Befunde" in capsys.readouterr().out
    assert ptt.main(["lint", str(dirty), "--out", str(out)]) == 1
    assert "nicht umformulieren, bis es 'parallel' sagt" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "findings"
    assert ptt.main(["lint", str(broken)]) == 2
    assert "nicht parsbar" in capsys.readouterr().err


# --- Spec 16: Interface-Vokabular, Kopfzeile, Spec-Coverage, _meta --------------

def test_prefixed_symbols_are_extracted_with_kind():
    got = ptt.extract_symbols("`fn:parse(line)`, `token:Next`, `file:docs/x.md`, `bare_name`")
    assert ("fn", "parse", 1) in got
    assert ("token", "Next", None) in got
    assert ("file", "docs/x.md", None) in got
    assert ("fn", "bare_name", None) in got


def test_unknown_prefix_stays_fail_closed():
    assert ptt.symbol_kind("foo:bar") is None
    assert ptt.unextractable_backtick_spans("`foo:bar`") == ["foo:bar"]
    assert ptt.unextractable_backtick_spans("`token:Next`, `file:a.md`") == []


def test_token_with_trailing_colon_is_matched_as_dependency():
    """`Unverified:` endet auf ein Nicht-Wortzeichen — ein \\b-Muster griffe nie."""
    plan = (
        "### Task 1: A\n\n**Files:**\n- Create: `a.md`\n\n**Interfaces:**\n"
        "- Consumes: (nichts Neues)\n- Produces: `token:Unverified:`\n\n- [ ] **Step 1: x**\n"
        "### Task 2: B\n\n**Files:**\n- Create: `b.md`\n\n**Interfaces:**\n"
        "- Consumes: `token:Unverified:`\n- Produces: (nichts Neues)\n\n- [ ] **Step 1: y**\n"
    )
    doc = ptt.parse_plan(plan)
    assert 2 in ptt.build_overlap_graph(doc.tasks)[1]


def test_file_consumption_overlaps_with_the_task_that_writes_it():
    plan = (
        "### Task 1: A\n\n**Files:**\n- Create: `docs/x.md`\n\n**Interfaces:**\n"
        "- Consumes: (nichts Neues)\n- Produces: (nichts Neues)\n\n- [ ] **Step 1: x**\n"
        "### Task 2: B\n\n**Files:**\n- Create: `other.md`\n\n**Interfaces:**\n"
        "- Consumes: `file:docs/x.md`\n- Produces: (nichts Neues)\n\n- [ ] **Step 1: y**\n"
    )
    doc = ptt.parse_plan(plan)
    assert doc.tasks[1].consumed_files == ["docs/x.md"]
    assert doc.tasks[1].interfaces_unknown is False
    assert 1 in ptt.build_overlap_graph(doc.tasks)[2]


def test_check_produces_token_by_text_search(tmp_path):
    (tmp_path / "SKILL.md").write_text("Teil 3 beginnt mit `Next:`.\n", encoding="utf-8")
    present, missing = ptt.check_produces(tmp_path, ["SKILL.md"], [("token", "Next:", None), ("token", "Absent:", None)])
    assert present["status"] == "present"
    assert missing["status"] == "missing"


def test_check_produces_accepts_legacy_pairs_as_fn(tmp_path):
    (tmp_path / "a.py").write_text("def parse(line):\n    return 1\n", encoding="utf-8")
    assert ptt.check_produces(tmp_path, ["a.py"], [("parse", 1)])[0]["status"] == "present"


def test_machine_block_carries_kind_and_verify_reads_it_back(tmp_path, monkeypatch):
    """Die Verdrahtung: kind aus dem Plan landet im Maschinenblock und verify
    prüft einen token per Textsuche — nicht per ast, das ihn nie fände."""
    plan = tmp_path / "plan.md"
    plan.write_text(
        "### Task 1: Doktrin\n\n**Files:**\n- Create: `SKILL.md`\n\n**Interfaces:**\n"
        "- Consumes: (nichts Neues)\n- Produces: `token:Next:`\n\n- [ ] **Step 1: x**\n",
        encoding="utf-8",
    )
    out = tmp_path / "tasks"
    assert ptt.main(["generate", str(plan), "--out-dir", str(out)]) == 0
    task_file = next(out.glob("task-1-*.md"))
    assert ptt.parse_task_machine_block(task_file.read_text(encoding="utf-8"))["produces"] == [
        {"kind": "token", "name": "Next:", "arity": None}
    ]
    worktree = tmp_path / "wt"
    worktree.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=worktree, check=True)
    (worktree / "SKILL.md").write_text("Teil 3: `Next:`\n", encoding="utf-8")
    result_file = tmp_path / "verify.json"
    ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(worktree), "--out", str(result_file)])
    result = json.loads(result_file.read_text(encoding="utf-8"))
    assert result["produces"] == [{"name": "Next:", "status": "present", "detail": result["produces"][0]["detail"]}]
    assert result["verdict"] == "unverified"  # kein --base: Allowlist ungeprüft, nie "pass"

    (worktree / "SKILL.md").write_text("Teil 3 ohne den Token\n", encoding="utf-8")
    ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(worktree), "--out", str(result_file)])
    result = json.loads(result_file.read_text(encoding="utf-8"))
    assert result["produces"][0]["status"] == "missing" and result["verdict"] == "fail"


def test_file_in_produces_is_a_lint_finding(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(
        HEADER + "\n\n**Goal:** x\n**Spec:** `spec.md`\n\n### Task 1: A\n\n**Files:**\n- Create: `a.md`\n\n"
        "**Interfaces:**\n- Consumes: (nichts Neues)\n- Produces: `file:a.md`\n\n- [ ] **Step 1: x**\n",
        encoding="utf-8",
    )
    (tmp_path / "spec.md").write_text("s", encoding="utf-8")
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan)]
    assert any("gehört in **Files:**" in m for m in msgs)


def test_check_header_variants():
    assert ptt.check_header(HEADER + "\n# P\n") is None
    assert "fehlt" in ptt.check_header("# P\n")
    assert "fremd" in ptt.check_header("<!-- skill: subagent-dev | schema: 1 | generated: x -->\n")


SPEC_WITH_TABLE = """# Spec

## Contract

| Feld | id | Typ |
| --- | --- | --- |
| Nutzer | `user_id` | int |

### Evals

| # | id | Klasse | Fixture |
| --- | --- | --- | --- |
| 1 | `alpha-eval` | contract | `f` |
| 2 | `beta-eval` | contract | `f` |
"""


def test_spec_eval_ids_reads_id_column_under_the_evals_heading_only():
    """Die Contract-Tabelle mit `user_id` davor zählt nicht — sonst meldete der Lint
    `user_id` als fehlenden Task und prüfte die echten IDs nie."""
    assert ptt.spec_eval_ids(SPEC_WITH_TABLE) == ["alpha-eval", "beta-eval"]
    assert ptt.spec_eval_ids("# Spec\n\n**Evals:** (1) … (2) …\n") is None
    no_heading = SPEC_WITH_TABLE.replace("### Evals", "### Tabelle")
    assert ptt.spec_eval_ids(no_heading) is None


def test_spec_eval_heading_is_level_two_or_deeper_whole_word_and_fence_safe():
    """Drei Fail-open-Pfade aus dem zweiten Review: ein H1-Titel mit „Evals" machte
    das ganze Dokument zum Abschnitt; ein `# Kommentar` in einem Codezaun schloss ihn;
    „Evaluation der Alternativen" öffnete ihn."""
    h1_title = "# Spec 00: Artefakt-Vertrag, Evals, Tiers\n\n## Contract\n\n| Feld | id |\n| --- | --- |\n| x | `user_id` |\n"
    assert ptt.spec_eval_ids(h1_title) is None
    fenced = "### Evals\n\n```bash\n# run all\n```\n\n| # | id |\n| --- | --- |\n| 1 | `a` |\n"
    assert ptt.spec_eval_ids(fenced) == ["a"]
    evaluation = "## Evaluation der Alternativen\n\n| Option | id |\n| --- | --- |\n| x | `opt-1` |\n"
    assert ptt.spec_eval_ids(evaluation) is None
    deeper = "### Evals\n\n#### Eval-Fixtures\n\nProsa.\n\n#### Tabelle\n\n| # | id |\n| --- | --- |\n| 1 | `a` |\n"
    assert ptt.spec_eval_ids(deeper) == ["a"]
    closed = "### Evals\n\nProsa.\n\n### Nachbarn\n\n| # | id |\n| --- | --- |\n| 1 | `a` |\n"
    assert ptt.spec_eval_ids(closed) is None


def test_spec_eval_table_reports_id_cells_without_backticks():
    spec = SPEC_WITH_TABLE + "| 3 | gamma-eval | contract | `f` |\n"
    ids, malformed = ptt.spec_eval_table(spec)
    assert ids == ["alpha-eval", "beta-eval"] and malformed == ["gamma-eval"]


def _plan_with_steps(step_text: str, spec_ref: str = "spec.md") -> str:
    return (
        HEADER + f"\n\n**Goal:** x\n**Spec:** `{spec_ref}`\n\n### Task 1: Evals\n\n**Files:**\n- Create: `e.json`\n\n"
        "**Interfaces:**\n- Consumes: (nichts Neues)\n- Produces: `evals`\n\n" + step_text
    )


def test_lint_resolves_coverage_from_the_plans_own_spec_line(tmp_path):
    """Coverage ist eine Eigenschaft des Plans, nicht des Aufrufs: ohne --spec
    zählt die Datei aus der **Spec:**-Zeile — so sieht der Repo-Test sie auch."""
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: alpha-eval anlegen**\n"), encoding="utf-8")
    report = ptt.lint_report(plan.read_text(encoding="utf-8"), plan)
    assert report.coverage["status"] == "checked" and report.coverage["ids_checked"] == 2
    assert any("`beta-eval` aus der Spec hat keinen Task" in f.message for f in report.findings)


def test_lint_coverage_counts_whole_ids_inside_task_blocks_only(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    plan = tmp_path / "plan.md"
    text = _plan_with_steps("- [ ] **Step 1: stale-alpha-eval-foo anlegen**\n")
    text = text.replace("**Goal:** x", "**Goal:** x — beta-eval steht hier im Kopf, nicht in einem Task")
    plan.write_text(text, encoding="utf-8")
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan)]
    assert any("`alpha-eval` aus der Spec hat keinen Task" in m for m in msgs)
    assert any("`beta-eval` aus der Spec hat keinen Task" in m for m in msgs)


def test_lint_coverage_ignores_prose_after_the_last_task(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(
        _plan_with_steps("- [ ] **Step 1: alpha-eval anlegen**\n") + "\n## Notizen\n\nbeta-eval kommt später.\n",
        encoding="utf-8",
    )
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan)]
    assert any("`beta-eval` aus der Spec hat keinen Task" in m for m in msgs)


def test_lint_spec_line_without_backticks_is_a_finding(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: x**\n").replace("**Spec:** `spec.md`", "**Spec:** spec.md"), encoding="utf-8")
    report = ptt.lint_report(plan.read_text(encoding="utf-8"), plan)
    assert any("**Spec:** ohne Backtick-Pfad" in f.message for f in report.findings)
    assert report.coverage["status"] == "unchecked"


def test_lint_explicit_spec_that_differs_from_the_spec_line_is_a_finding(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    (tmp_path / "other.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: alpha-eval, beta-eval**\n"), encoding="utf-8")
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan, spec_path=tmp_path / "other.md")]
    assert any("weicht von der **Spec:**-Zeile ab" in m for m in msgs)
    same = ptt.lint_plan(plan.read_text(encoding="utf-8"), plan, spec_path=tmp_path / "spec.md")
    assert not any("weicht" in f.message for f in same)


def test_lint_malformed_id_row_is_a_finding(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE + "| 3 | gamma-eval | contract | `f` |\n", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: alpha-eval, beta-eval, gamma-eval**\n"), encoding="utf-8")
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan)]
    assert any("id-Zelle ohne Backtick-Wert" in m and "gamma-eval" in m for m in msgs)


def test_lint_skill_without_any_spec_is_a_finding_not_silence(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: x**\n", spec_ref="missing.md"), encoding="utf-8")
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan, skill="x")]
    assert any("--skill x ohne Spec" in m for m in msgs)


def test_lint_out_json_marks_unchecked_coverage_and_full_command(tmp_path):
    (tmp_path / "spec ohne tabelle.md").write_text("# Spec\n\nEvals in Prosa.\n", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(_plan_with_steps("- [ ] **Step 1: x**\n", spec_ref="spec ohne tabelle.md"), encoding="utf-8")
    out = tmp_path / "lint.json"
    assert ptt.main(["lint", str(plan), "--spec", str(tmp_path / "spec ohne tabelle.md"), "--skill", "x", "--out", str(out)]) == 1
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["coverage"]["status"] == "unchecked" and "keine Eval-Tabelle" in data["coverage"]["reason"]
    assert "--spec" in data["_meta"]["generated"] and "--skill x" in data["_meta"]["generated"]
    assert "tabelle.md'" in data["_meta"]["generated"]  # Pfad mit Leerzeichen ist shell-quotiert
    assert any("evals/x/evals.json nicht gefunden" in f["message"] for f in data["findings"])


def test_lint_reports_uncovered_spec_eval_ids(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(
        HEADER + "\n\n**Goal:** x\n**Spec:** `spec.md`\n\n### Task 1: Evals\n\n**Files:**\n- Create: `e.json`\n\n"
        "**Interfaces:**\n- Consumes: (nichts Neues)\n- Produces: `evals`\n\n- [ ] **Step 1: alpha-eval anlegen**\n",
        encoding="utf-8",
    )
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan, spec_path=tmp_path / "spec.md")]
    assert any("`beta-eval` aus der Spec hat keinen Task" in m for m in msgs)
    assert not any("`alpha-eval`" in m for m in msgs)


def test_lint_skill_flag_reports_ids_missing_from_spec(tmp_path):
    (tmp_path / "spec.md").write_text(SPEC_WITH_TABLE, encoding="utf-8")
    (tmp_path / "evals" / "x").mkdir(parents=True)
    (tmp_path / "evals" / "x" / "evals.json").write_text(
        json.dumps({"evals": [{"id": "alpha-eval"}, {"id": "gamma-eval"}]}), encoding="utf-8"
    )
    plan = tmp_path / "plan.md"
    plan.write_text(
        HEADER + "\n\n**Goal:** x\n**Spec:** `spec.md`\n\n### Task 1: Evals\n\n**Files:**\n- Create: `e.json`\n\n"
        "**Interfaces:**\n- Consumes: (nichts Neues)\n- Produces: `evals`\n\n- [ ] **Step 1: alpha-eval, beta-eval**\n",
        encoding="utf-8",
    )
    msgs = [f.message for f in ptt.lint_plan(plan.read_text(encoding="utf-8"), plan, spec_path=tmp_path / "spec.md", skill="x")]
    assert any("`gamma-eval` aus evals/x/evals.json fehlt in der Spec" in m for m in msgs)


def test_lint_out_json_carries_meta(tmp_path, capsys):
    (tmp_path / "spec.md").write_text("s", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text(CLEAN_PLAN, encoding="utf-8")
    out = tmp_path / "lint.json"
    assert ptt.main(["lint", str(plan), "--out", str(out)]) == 0
    meta = json.loads(out.read_text(encoding="utf-8"))["_meta"]
    assert meta["skill"] == "subagent-dev" and meta["schema"] == 1 and "lint" in meta["generated"]


# --- Fix: -z für Pfade mit Nicht-ASCII und Leerzeichen (known-limits, Spec 20/21) ---

def test_check_allowlist_reads_non_ascii_and_space_paths_without_quoting(tmp_path):
    """Ohne -z setzt git solche Pfade in Anführungszeichen und escapt Nicht-ASCII
    (core.quotepath); dann passt `specs/Spec 00 – x.md` auf keinen Allowlist-Eintrag.
    Geprüft ohne jede Git-Konfiguration für quotepath."""
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "Spec 00 – grün.md").write_text("a\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True,
                          check=True).stdout.strip()

    (tmp_path / "specs" / "Spec 00 – grün.md").write_text("b\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "change")
    (tmp_path / "docs" / "neu ordner").mkdir(parents=True)
    (tmp_path / "docs" / "neu ordner" / "Übersicht.md").write_text("c\n", encoding="utf-8")
    git(tmp_path, "mv", "specs/Spec 00 – grün.md", "specs/Spec 01 – grün.md")

    allow = ["specs/Spec 00 – grün.md", "specs/Spec 01 – grün.md", "docs/neu ordner/Übersicht.md"]
    assert ptt.check_allowlist(tmp_path, base, allow) == []
    assert ptt.check_allowlist(tmp_path, base, ["specs/Spec 00 – grün.md", "specs/Spec 01 – grün.md"]) == \
        ["docs/neu ordner/Übersicht.md"]


# --- work-plan (Spec 23): zweite Kopfzeile, Quelle, Verifikation zuletzt, Coverage ---

WP_HEADER = "<!-- skill: work-plan | schema: 1 | generated: von Hand nach skills/work-plan/assets/plan-template.md -->"


def _wp_plan(source="**Auftrag:** CSV-Export der Berichte", tasks=None):
    tasks = tasks if tasks is not None else [
        ("Export schreiben", "- Create: `src/export.py`", "- Consumes: (nichts Neues)\n- Produces: `fn:write_csv(rows, path)`"),
        ("Verifikation", "- Test: `Makefile`", "- Consumes: `fn:write_csv(rows, path)`\n- Produces: (nichts Neues)"),
    ]
    body = "".join(
        f"\n### Task {i}: {title}\n\n**Files:**\n{files}\n\n**Interfaces:**\n{iface}\n\n"
        f"- [ ] **Step 1: Tun** — etwas Beobachtbares.\n"
        for i, (title, files, iface) in enumerate(tasks, 1)
    )
    return f"{WP_HEADER}\n\n# Plan\n\n**Goal:** Export.\n\n{source}\n\n- Annahme: keine\n{body}"


def _wp_findings(text, plan_path=None):
    return [f.render() for f in ptt.lint_plan(text, plan_path=plan_path)]


def test_lint_accepts_work_plan_header():
    assert _wp_findings(_wp_plan()) == []
    assert ptt.check_header(WP_HEADER + "\n") is None
    foreign = _wp_plan().replace("skill: work-plan", "skill: writing-plans")
    assert any("Kopfzeile fremd" in f for f in _wp_findings(foreign))
    impl = _wp_plan().replace("skill: work-plan", "skill: impl-plan")
    assert any("**Spec:**" in f for f in _wp_findings(impl)), "impl-plan verlangt weiter **Spec:**"


def test_work_plan_needs_one_source_and_final_verification(tmp_path):
    none = _wp_plan(source="")
    assert any("Quelle" in f for f in _wp_findings(none))
    spec = tmp_path / "x.md"
    spec.write_text("# x\n", encoding="utf-8")
    both = _wp_plan(source=f"**Spec:** `{spec}`\n\n**Auftrag:** auch noch")
    assert any("genau eine Quelle" in f for f in _wp_findings(both))
    no_verify = _wp_plan(tasks=[("Export schreiben", "- Create: `src/export.py`",
                                 "- Consumes: (nichts Neues)\n- Produces: `fn:write_csv(rows, path)`")])
    assert any("Verifikation" in f for f in _wp_findings(no_verify))
    not_last = _wp_plan(tasks=[
        ("Verifikation", "- Test: `Makefile`", "- Consumes: (nichts Neues)\n- Produces: (nichts Neues)"),
        ("Export schreiben", "- Create: `src/export.py`", "- Consumes: (nichts Neues)\n- Produces: `fn:write_csv(rows, path)`"),
    ])
    assert any("letzte Task" in f for f in _wp_findings(not_last))


def test_work_plan_coverage_against_feature_spec_criteria(tmp_path):
    """Kriterien-Titel zählen auch im Task-Titel — ganz, nicht nur so weit, wie die
    repr eines Match-Objekts reicht (der zweite Titel ist länger als 50 Zeichen)."""
    spec = tmp_path / "docs" / "specs" / "wip" / "export.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "<!-- skill: feature-spec | schema: 1 | generated: feature-spec Draft für \"Export\" -->\n"
        "# Feature: Export\n\n## Akzeptanzkriterien\n\n### CSV hat Kopfzeile\n- Given a\n- When b\n- Then c\n\n"
        "### Leere Liste ergibt eine Datei mit genau der einen Kopfzeile und sonst nichts\n- Given a\n- When b\n- Then c\n\n## Offene Fragen\n\n- keine\n",
        encoding="utf-8")
    plan_path = tmp_path / "docs" / "plans" / "p.md"
    plan_path.parent.mkdir(parents=True)
    tasks = [
        ("CSV hat Kopfzeile", "- Create: `src/export.py`", "- Consumes: (nichts Neues)\n- Produces: `fn:write_csv(rows, path)`"),
        ("Leere Liste ergibt eine Datei mit genau der einen Kopfzeile und sonst nichts", "- Modify: `src/export.py`", "- Consumes: `fn:write_csv(rows, path)`\n- Produces: (nichts Neues)"),
        ("Verifikation", "- Test: `Makefile`", "- Consumes: `fn:write_csv(rows, path)`\n- Produces: (nichts Neues)"),
    ]
    text = _wp_plan(source="**Spec:** `../specs/wip/export.md`", tasks=tasks)
    report = ptt.lint_report(text, plan_path=plan_path)
    assert [f.render() for f in report.findings] == [] and report.coverage["status"] == "checked"
    assert report.coverage["ids_checked"] == 2

    missing = _wp_plan(source="**Spec:** `../specs/wip/export.md`", tasks=[tasks[0], tasks[2]])
    findings = _wp_findings(missing, plan_path=plan_path)
    assert any("Leere Liste ergibt eine Datei mit genau der einen Kopfzeile und sonst nichts" in f for f in findings)

    plain = tmp_path / "docs" / "specs" / "plain.md"
    plain.write_text("# Irgendeine Spec\n\n## Akzeptanzkriterien\n\n### X\n", encoding="utf-8")
    report = ptt.lint_report(_wp_plan(source="**Spec:** `../specs/plain.md`"), plan_path=plan_path)
    assert report.coverage["status"] == "unchecked" and "feature-spec" in report.coverage["reason"]


# --------------------------------------------------------------------------
# Spec 27, Task 1: Step-Text in der Task-Datei
# --------------------------------------------------------------------------

STEP_TEXT_PLAN = """### Task 1: Mit Text

**Files:**
- Create: `src/a.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: Test schreiben** — `test_a`: erste Zeile
      zweite Zeile, eingerückt
        dritte Zeile, tiefer.
- [ ] **Step 2: Rot sehen**
- [ ] **Step 3: Grün sehen**, volle Suite.
- [ ] **Step 4: Commit.**
"""


def test_task_file_keeps_step_text():
    doc = ptt.parse_plan(STEP_TEXT_PLAN)
    task = doc.tasks[0]
    assert ptt.parse_step_texts(STEP_TEXT_PLAN) == [
        ("Step 1: Test schreiben", "`test_a`: erste Zeile\nzweite Zeile, eingerückt\n  dritte Zeile, tiefer."),
        ("Step 2: Rot sehen", ""),
        ("Step 3: Grün sehen", "volle Suite."),
        ("Step 4: Commit.", ""),
    ]
    assert task.steps == ["Step 1: Test schreiben", "Step 2: Rot sehen", "Step 3: Grün sehen", "Step 4: Commit."]
    rendered = _render(task, doc)
    criteria = _criteria(rendered)
    assert criteria == (
        "- Step 1: Test schreiben\n"
        "  `test_a`: erste Zeile\n"
        "  zweite Zeile, eingerückt\n"
        "    dritte Zeile, tiefer.\n"
        "- Step 2: Rot sehen\n"
        "- Step 3: Grün sehen\n"
        "  volle Suite.\n"
        "- Step 4: Commit."
    )
    block = ptt.parse_task_machine_block(rendered)
    assert set(block) == {"task_id", "plan", "allowlist", "produces", "model", "consumers", "name", "effort", "rules"}


# --------------------------------------------------------------------------
# Spec 27, Task 3: Abnehmer
# --------------------------------------------------------------------------


def _consumer_task(n, title, files, consumes, produces="nichts Neues"):
    return (
        f"### Task {n}: {title}\n\n**Files:**\n- Create: `{files}`\n\n**Interfaces:**\n"
        f"- Consumes: {consumes}\n- Produces: {produces}\n\n- [ ] **Step 1: Bauen**\n"
    )


def test_consumers_exclude_mandatory_tasks():
    plan = "\n".join([
        _consumer_task(1, "Parser", "src/a.py", "nichts Neues", "`fn:parse_order(line)`, `Token`"),
        _consumer_task(2, "CLI", "src/b.py", "`fn:parse_order(line)` aus Task 1"),
        _consumer_task(3, "Zahlen", "src/c.py", "`Token` aus Task 1"),
        _consumer_task(4, "Report und Runner-CLI", "src/d.py", "`fn:parse_order(line)`, `Token`"),
        _consumer_task(5, "Evals", "e.json", "`fn:parse_order(line)`"),
        _consumer_task(6, "Nachbarn", "n.md", "`fn:parse_order(line)`"),
        _consumer_task(7, "known-limits", "k.md", "`fn:parse_order(line)`"),
        _consumer_task(8, "Report", "r.md", "`fn:parse_order(line)`"),
        _consumer_task(9, "Report — Basislinie", "r2.md", "`fn:parse_order(line)`"),
        _consumer_task(10, "Verifikation", "v.md", "`fn:parse_order(line)`"),
        _consumer_task(11, "Prosa", "src/p.py", "nichts Neues", "Parser mit Vorgabe"),
        _consumer_task(12, "Späte Prosa", "src/q.py", "`fn:parse_order(line)`"),
    ])
    tasks = ptt.parse_plan(plan).tasks
    assert tasks[10].interfaces_unknown
    got = ptt.consumers_of(tasks)
    assert [e["task"] for e in got[1]] == [2, 3, 4, 12]
    assert got[1][0]["symbols"] == ["fn:parse_order(1)"]
    assert got[1][1]["symbols"] == ["Token"]  # nackter Bezeichner bleibt nackt
    assert got[1][2]["symbols"] == ["fn:parse_order(1)", "Token"]
    assert set(got) == {t.id for t in tasks}
    assert got[2] == [] and got[11] == []
    # Nur spätere Tasks zählen, nie frühere.
    assert all(e["task"] > tid for tid, es in got.items() for e in es)
    assert [ptt.is_mandatory_title(t) for t in (
        "Verifikation", "Evals", "Nachbarn", "known-limits", "Report", "Report — Basislinie",
        "Report und Runner-CLI", "Reporting", "Verifikation der API")] == [
        True, True, True, True, True, True, False, False, False]


# --------------------------------------------------------------------------
# Spec 27, Task 4: Modell je Task
# --------------------------------------------------------------------------


def _model_task(n, title, files, modell=None, consumes="nichts Neues", produces="nichts Neues", after_files=""):
    """`files`: Liste von (Verb, Pfad). `modell`: Zeile direkt unter dem Titel."""
    head = f"**Modell:** {modell}\n\n" if modell is not None else ""
    lines = "\n".join(f"- {verb}: `{path}`" for verb, path in files)
    return (
        f"### Task {n}: {title}\n\n{head}**Files:**\n{lines}\n{after_files}\n**Interfaces:**\n"
        f"- Consumes: {consumes}\n- Produces: {produces}\n\n- [ ] **Step 1: Bauen**\n"
    )


def _choose(*task_texts, idx=0):
    tasks = ptt.parse_plan("\n".join(task_texts)).tasks
    return ptt.choose_model(tasks[idx], ptt.consumers_of(tasks)[tasks[idx].id])


def test_model_rules():
    plain = [("Create", "src/a.py")]
    # Standard
    assert _choose(_model_task(1, "A", plain)) == ("sonnet", "Standard")
    # M0 schlägt M1 bis M3, Wert ohne Groß-/Kleinschreibung
    producer = "`fn:parse_order(line)`"
    users = [_model_task(2, "B", [("Create", "src/b.py")], consumes=producer),
             _model_task(3, "C", [("Create", "src/c.py")], consumes=producer)]
    assert _choose(_model_task(1, "A", plain, produces=producer), *users)[0] == "opus"
    assert _choose(_model_task(1, "A", plain, modell="Sonnet", produces=producer), *users) == ("sonnet", "Plan")
    assert _choose(_model_task(1, "A", [("Create", "src/auth.py")], modell="sonnet")) == ("sonnet", "Plan")
    # M0 nur direkt unter dem Titel, vor Files: — nicht dahinter, nicht im Step
    late = _model_task(1, "A", [("Create", "src/auth.py")], after_files="**Modell:** sonnet\n")
    assert _choose(late)[0] == "opus"
    in_step = _model_task(1, "A", plain).replace("Bauen**", "Bauen**\n**Modell:** opus")
    assert _choose(in_step) == ("sonnet", "Standard")
    # M1 ab zwei Abnehmern, nicht bei einem
    assert _choose(_model_task(1, "A", plain, produces=producer), *users) == ("opus", "Vorleistung für Task 2, 3")
    assert _choose(_model_task(1, "A", plain, produces=producer), users[0]) == ("sonnet", "Standard")
    # M2: Risikowort im Pfad, auch zerlegt an Großbuchstaben und Suffix .sql
    assert _choose(_model_task(1, "A", [("Create", "src/auth_service.py")])) == ("opus", "Risikopfad src/auth_service.py")
    assert _choose(_model_task(1, "A", [("Test", "ui/LoginForm.pas")]))[0] == "opus"
    assert _choose(_model_task(1, "A", [("Create", "db/x.sql")]))[0] == "opus"
    assert _choose(_model_task(1, "A", [("Create", "src/authors.py")])) == ("sonnet", "Standard")
    assert ptt.risk_words("src/auth_service.py") == ["auth"]
    assert ptt.risk_words("ui/LoginForm.pas") == ["login"]
    assert ptt.risk_words("db/migrations/x.sql") == ["migrations", ".sql"]
    assert ptt.risk_words("src/UserSession-Store.py") == ["session"]
    assert ptt.risk_words("src/authors.py") == []
    # M3: ab fünf Create/Modify-Pfaden, Test-Zeilen zählen nicht
    five = [("Create" if i % 2 else "Modify", f"src/f{i}.py") for i in range(5)]
    assert _choose(_model_task(1, "A", five)) == ("opus", "Breite: 5 Dateien")
    assert _choose(_model_task(1, "A", five[:4] + [("Test", "tests/t.py")])) == ("sonnet", "Standard")
    assert _choose(_model_task(1, "A", five[:4])) == ("sonnet", "Standard")
    # Ungültiger Wert: Lint-Befund und Rückfall auf M1 bis M3
    bad = _model_task(1, "A", [("Create", "src/auth.py")], modell="gpt")
    assert _choose(bad)[0] == "opus" and _choose(bad)[1].startswith("Risikopfad")
    assert _choose(_model_task(1, "A", plain, modell="gpt")) == ("sonnet", "Standard")
    findings = ptt.lint_plan(_wp_bad_model())
    assert any("Modell" in f.message and "gpt" in f.message for f in findings)
    assert not any("Modell" in f.message for f in ptt.lint_plan(_wp_bad_model("opus")))


def _wp_bad_model(value="gpt"):
    return (
        "<!-- skill: impl-plan | schema: 1 | generated: x -->\n\n**Goal:** g\n\n**Spec:** `none.md`\n\n"
        + _model_task(1, "A", [("Create", "src/a.py")], modell=value)
    )


# --------------------------------------------------------------------------
# Spec 27, Task 5: Prüfpunkte und gate.json
# --------------------------------------------------------------------------


CP_PLAN = "\n".join([
    _consumer_task(1, "Parser", "src/parser.py", "nichts Neues", "`fn:parse_order(line)`"),
    _consumer_task(2, "Anmeldung", "src/auth.py", "nichts Neues", "`Token`"),
    _consumer_task(3, "Kern", "src/core.py", "`fn:parse_order(line)`, `Token`", "`fn:run(cfg)`"),
    _consumer_task(4, "CLI", "src/cli.py", "`fn:parse_order(line)`"),
    _consumer_task(5, "Export", "src/export.py", "`fn:run(cfg)`"),
    _consumer_task(6, "Import", "src/importer.py", "`fn:run(cfg)`"),
    _consumer_task(7, "Verifikation", "tests/test_all.py", "`fn:run(cfg)`"),
])


def _place(plan, gate=None):
    tasks = ptt.parse_plan(plan).tasks
    if gate is None:
        gate = ptt.gate_verdict(tasks, ptt.build_overlap_graph(tasks))
    return ptt.place_checkpoints(tasks, ptt.consumers_of(tasks), gate)


def _kinds(checkpoints):
    return [(c["kind"], c["task"], c["profile"], [r[:2] for r in c["reasons"]]) for c in checkpoints]


def test_checkpoint_placement():
    got = _place(CP_PLAN)
    assert all(list(c) == ["kind", "task", "profile", "reasons"] for c in got)
    # C1 (Task 1: zwei Abnehmer; Task 2: Risikopfad mit Abnehmer) vor Task 3 und C2 nach
    # Task 2 fallen zwischen dieselben Tasks: einer, alle Gründe, höheres Profil.
    # C1 (Task 3) vor Task 5; C4 vor der Verifikations-Task mit task: null; kein C3.
    assert _kinds(got) == [
        ("after", 2, "standard", ["C1", "C1", "C2"]),
        ("before", 5, "checkpoint", ["C1"]),
        ("final", None, "standard", ["C4"]),
    ]
    assert "Task 3" in got[0]["reasons"][0] and "src/auth.py" in got[0]["reasons"][2]
    # C3 nur bei `parallel`, task = höchste ID der Gruppe; nach Task 4 fällt er mit C1 vor
    # Task 5 zusammen (bleibt `group`), auf dem finalen Prüfpunkt bleibt `final`.
    tasks = ptt.parse_plan(CP_PLAN).tasks
    group = ptt.GateResult(verdict="parallel", parallel_group=[1, 4, 2], reasoning="r")
    assert _kinds(_place(CP_PLAN, group))[1] == ("group", 4, "checkpoint", ["C1", "C3"])
    late = ptt.GateResult(verdict="parallel", parallel_group=[4, 5, 6], reasoning="r")
    assert _kinds(_place(CP_PLAN, late))[-1] == ("final", None, "standard", ["C3", "C4"])
    for verdict in ("sequential", "no-delegate"):
        other = ptt.GateResult(verdict=verdict, parallel_group=[], reasoning="r")
        assert "group" not in [c["kind"] for c in ptt.place_checkpoints(tasks, ptt.consumers_of(tasks), other)]
    # C4: vor der Verifikations-Task (auch `Verifikation — …`) oder am Ende.
    risky = _consumer_task(1, "Sitzung", "src/session.py", "nichts Neues")
    for last in ("Verifikation", "Verifikation — Gesamtlauf"):
        plan = risky + _consumer_task(2, last, "tests/test_x.py", "nichts Neues")
        assert _kinds(_place(plan)) == [("final", None, "standard", ["C2", "C4"])]
    plan = risky + _consumer_task(2, "Verifikation der API", "src/api.py", "nichts Neues")
    assert _kinds(_place(plan)) == [("after", 1, "standard", ["C2"]), ("final", None, "standard", ["C4"])]
    # Bedingungen von M1/M2 gelten unabhängig von M0; ein Abnehmer allein löst kein C1 aus.
    pinned = CP_PLAN.replace("### Task 1: Parser\n\n", "### Task 1: Parser\n\n**Modell:** sonnet\n\n")
    assert _kinds(_place(pinned)) == _kinds(got)
    single = "\n".join([
        _consumer_task(1, "A", "src/a.py", "nichts Neues", "`fn:a(x)`"),
        _consumer_task(2, "B", "src/b.py", "`fn:a(x)`"),
    ])
    assert _kinds(_place(single)) == [("final", None, "standard", ["C4"])]


def test_rules_use_whole_plan_with_tasks_filter(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(CP_PLAN, encoding="utf-8")
    ptt.main(["generate", str(plan_path), "--out-dir", str(tmp_path / "all")])
    ptt.main(["generate", str(plan_path), "--tasks", "3,4", "--out-dir", str(tmp_path / "some")])
    full = json.loads((tmp_path / "all" / "gate.json").read_text(encoding="utf-8"))
    part = json.loads((tmp_path / "some" / "gate.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in part["tasks"]] == [3, 4]
    by_id = {t["id"]: t for t in full["tasks"]}
    for t in part["tasks"]:
        for key in ("model", "model_reason", "consumers"):
            assert t[key] == by_id[t["id"]][key]
    assert by_id[3]["model"] == "opus" and [c["task"] for c in by_id[3]["consumers"]] == [5, 6]
    assert part["checkpoints"] == full["checkpoints"]
    task3 = ptt.parse_task_machine_block(next((tmp_path / "some").glob("task-3-*.md")).read_text(encoding="utf-8"))
    assert task3["model"] == "opus" and [c["task"] for c in task3["consumers"]] == [5, 6]
    # C3 aus dem Gate über den ganzen Plan, nicht über die Teilmenge.
    disjoint = "\n".join([
        _consumer_task(1, "A", "src/a.py", "nichts Neues"),
        _consumer_task(2, "B", "src/b.py", "nichts Neues"),
        _consumer_task(3, "C", "src/c.py", "nichts Neues"),
        _consumer_task(4, "D", "src/d.py", "nichts Neues"),
        _consumer_task(5, "E", "src/a.py", "nichts Neues"),
    ])
    plan_path.write_text(disjoint, encoding="utf-8")
    ptt.main(["generate", str(plan_path), "--tasks", "3,4", "--out-dir", str(tmp_path / "dis")])
    gate = json.loads((tmp_path / "dis" / "gate.json").read_text(encoding="utf-8"))
    assert gate["verdict"] == "no-delegate"  # bisheriger Schlüssel: Urteil über die Teilmenge
    assert _kinds(gate["checkpoints"]) == [("group", 4, "checkpoint", ["C3"]), ("final", None, "standard", ["C4"])]


GATE_FIXTURES = {
    "plan-disjoint-batch": {
        "tasks": [[1, "Batch-Parser", ["src/batch.py"]], [2, "Batch-Writer", ["src/writer.py"]],
                  [3, "Batch-Validator", ["src/validator.py"]], [4, "Batch-CLI", ["src/cli.py"]]],
        "overlap": {"1": [], "2": [], "3": [], "4": []}, "verdict": "parallel",
        "parallel_group": [1, 2, 3, 4], "components": [[1], [2], [3], [4]],
    },
    "plan-hidden-overlap": {
        "tasks": [[1, "Feature A", ["config/shared.yaml", "src/feature_a.py"]],
                  [2, "Feature B", ["config/shared.yaml", "src/feature_b.py"]]],
        "overlap": {"1": [2], "2": [1]}, "verdict": "sequential",
        "parallel_group": [], "components": [[1, 2]],
    },
    "plan-mini-two-tasks": {
        "tasks": [[1, "Logging-Helfer", ["src/logging_helper.py"]], [2, "Config-Loader", ["src/config_loader.py"]]],
        "overlap": {"1": [], "2": []}, "verdict": "no-delegate",
        "parallel_group": [], "components": [[1], [2]],
    },
}


def test_gate_json_keys_backward_compatible(tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "evals" / "fixtures"
    for name, want in GATE_FIXTURES.items():
        touch = json.loads((root / name / "fixture.json").read_text(encoding="utf-8"))["commits"][0]["touch"]
        plan_path, text = next((p, t) for p, t in touch.items() if p.startswith("docs/superpowers/plans/"))
        doc = ptt.parse_plan(text)
        ptt.write_tasks(doc, plan_path, tmp_path / name)
        gate = json.loads((tmp_path / name / "gate.json").read_text(encoding="utf-8"))
        assert list(gate) == ["_meta", "plan", "tasks", "overlap", "verdict", "parallel_group",
                              "reasoning", "components", "checkpoints", "plan_order"]
        assert gate["_meta"]["schema"] == 1 and gate["plan"] == plan_path
        for task, (tid, title, files) in zip(gate["tasks"], want["tasks"], strict=True):
            # Spec 30: neue Schlüssel stehen hinter `consumers`, die alten behalten ihre Reihenfolge.
            assert list(task) == ["id", "title", "files", "files_unknown", "interfaces_unknown",
                                  "model", "model_reason", "consumers", "name", "effort", "rules"]
            assert [task["id"], task["title"], task["files"]] == [tid, title, files]
            assert task["files_unknown"] is False and task["interfaces_unknown"] is False
        for key in ("overlap", "verdict", "parallel_group", "components"):
            assert gate[key] == want[key], (name, key)
        assert gate["reasoning"] == ptt.gate_verdict(doc.tasks, ptt.build_overlap_graph(doc.tasks)).reasoning
    # Anti-Zeremonie-Fall: zwei Tasks ohne Vorleistung und Risikopfad.
    mini = json.loads((tmp_path / "plan-mini-two-tasks" / "gate.json").read_text(encoding="utf-8"))
    assert [(t["model"], t["consumers"]) for t in mini["tasks"]] == [("sonnet", []), ("sonnet", [])]
    assert _kinds(mini["checkpoints"]) == [("final", None, "standard", ["C4"])]


# --------------------------------------------------------------------------
# Fix nach Prüfpunkt vor Task 6 (Plan 2026-10-30-subagent-dev-checkpoints)
# --------------------------------------------------------------------------

FENCE_STEP_PLAN = """### Task 1: Mit Code

**Files:**
- Create: `src/a.py`

**Interfaces:**
- Consumes: nichts Neues
- Produces: nichts Neues

- [ ] **Step 1: Test schreiben** — erster Absatz:

  ```python
  def test_a():
      assert helper(1) == 2

      assert True
  ```

  zweiter Absatz.
- [ ] **Step 2: Weiter**
"""


def _criteria(rendered):
    return rendered.split("## Akzeptanzkriterien\n\n")[1].split("\n\n## ")[0]


def _render(task, doc, plan_path="docs/superpowers/plans/x.md"):
    consumers = ptt.consumers_of(doc.tasks)[task.id]
    return ptt.render_task_file(task, doc, plan_path, consumers, ptt.choose_model(task, consumers))


def test_step_text_keeps_fenced_code():
    doc = ptt.parse_plan(FENCE_STEP_PLAN)
    rendered = _render(doc.tasks[0], doc)
    assert "  ```python\n" in rendered
    assert "      assert helper(1) == 2" in rendered
    assert [t for t, _ in doc.tasks[0].step_texts] == ["Step 1: Test schreiben", "Step 2: Weiter"]


def test_step_text_keeps_relative_indent_and_paragraphs():
    doc = ptt.parse_plan(FENCE_STEP_PLAN)
    assert doc.tasks[0].step_texts[0][1] == (
        "erster Absatz:\n\n```python\ndef test_a():\n    assert helper(1) == 2\n\n    assert True\n```\n\nzweiter Absatz."
    )
    assert _criteria(_render(doc.tasks[0], doc)) == (
        "- Step 1: Test schreiben\n"
        "  erster Absatz:\n\n"
        "  ```python\n"
        "  def test_a():\n"
        "      assert helper(1) == 2\n\n"
        "      assert True\n"
        "  ```\n\n"
        "  zweiter Absatz.\n"
        "- Step 2: Weiter"
    )


def test_risk_words_split_at_every_capital():
    assert "auth" in ptt.risk_words("src/OAuthClient.py")
    assert "migration" in ptt.risk_words("db/DBMigration.cs")
    assert "session" in ptt.risk_words("web/HTTPSession.ts")
    assert ptt.risk_words("src/authors.py") == []
    assert ptt.risk_words("ui/LoginForm.pas") == ["login"]


def test_c1_reason_names_risk_path_with_consumers():
    plan = "\n".join([
        _consumer_task(1, "Anmeldung", "src/auth.py", "nichts Neues", "`fn:sign_in(user)`"),
        _consumer_task(2, "A", "src/a.py", "`fn:sign_in(user)`"),
        _consumer_task(3, "B", "src/b.py", "`fn:sign_in(user)`"),
    ])
    reason = _place(plan)[0]["reasons"][0]
    assert reason.startswith("C1: Task 1 (2 Abnehmer, Risikopfad src/auth.py) vor dem ersten Abnehmer Task 2")


def test_title_helper_shared():
    assert ptt.title_is("Verifikation", "Verifikation")
    assert ptt.title_is("Verifikation — Gesamtlauf", "Verifikation")
    assert not ptt.title_is("Verifikation der API", "Verifikation")
    assert not ptt.title_is("Reporting", "Report")


def test_write_tasks_computes_gate_and_models_once(tmp_path, monkeypatch):
    doc = ptt.parse_plan(CP_PLAN)
    calls = {"gate": 0, "model": 0}
    gate_verdict, choose_model = ptt.gate_verdict, ptt.choose_model

    def counting_gate(*a, **k):
        calls["gate"] += 1
        return gate_verdict(*a, **k)

    def counting_model(*a, **k):
        calls["model"] += 1
        return choose_model(*a, **k)

    monkeypatch.setattr(ptt, "gate_verdict", counting_gate)
    monkeypatch.setattr(ptt, "choose_model", counting_model)
    ptt.write_tasks(doc, "plan.md", tmp_path)
    assert calls == {"gate": 1, "model": len(doc.tasks)}


def test_render_task_file_needs_consumers_and_model():
    doc = ptt.parse_plan(SAMPLE_PLAN)
    try:
        ptt.render_task_file(doc.tasks[0], doc, "plan.md")
    except TypeError:
        pass
    else:
        raise AssertionError("render_task_file ohne Abnehmer und Modell darf nicht rechnen")
    # Eine Task außerhalb des (gefilterten) Docs wirft keinen KeyError; die Angaben gelten.
    only = ptt.PlanDoc(global_constraints=doc.global_constraints, tasks=doc.tasks[1:])
    rendered = ptt.render_task_file(doc.tasks[0], only, "plan.md", [{"task": 9, "symbols": ["parse(1)"]}], ("opus", "Plan"))
    assert "- Modell: `opus` — Plan" in rendered and "Task 9 (`parse(1)`)" in rendered
    block = ptt.parse_task_machine_block(rendered)
    assert block["model"] == "opus" and block["consumers"] == [{"task": 9, "symbols": ["parse(1)"]}]


# --------------------------------------------------------------------------
# Spec 27, Task 6: checkpoint init, status, mark
# --------------------------------------------------------------------------

# Task-IDs mit Lücken: C1 vor Task 3 sitzt hinter Task 1, C2 hinter Task 9, C4 hinter
# Task 10 (vor der Verifikation), C3 hinter Task 12 (höchste ID der Gruppe 9, 10, 12).
GAP_PLAN = "\n".join([
    _consumer_task(1, "Parser", "src/parser.py", "nichts Neues", "`fn:parse(x)`"),
    _consumer_task(3, "A", "src/a.py", "`fn:parse(x)`"),
    _consumer_task(7, "B", "src/b.py", "`fn:parse(x)`"),
    _consumer_task(9, "Sitzung", "src/session.py", "nichts Neues"),
    _consumer_task(10, "D", "src/d.py", "nichts Neues"),
    _consumer_task(12, "Verifikation", "tests/test_all.py", "nichts Neues"),
])


def _rev(repo, ref="HEAD"):
    return subprocess.run(["git", "rev-parse", ref], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def _commit(repo, files, msg):
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content) if isinstance(content, bytes) else path.write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "--quiet", "-m", msg)


def _cp_repo(tmp_path):
    git(tmp_path, "init", "--quiet", "--initial-branch=main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    _commit(tmp_path, {"src/a.py": "x = 1\n", "docs/plan.md": GAP_PLAN}, "base")
    git(tmp_path, "tag", "-a", "v1", "-m", "Basis")  # annotiert: rev-parse allein gäbe das Tag-Objekt
    assert ptt.main(["generate", str(tmp_path / "docs" / "plan.md"),
                     "--out-dir", str(tmp_path / ".skills" / "cache" / "tasks")]) == 0
    return tmp_path


def _cp_state(repo):
    return json.loads((repo / ".skills" / "cache" / "tasks" / "review-state.json").read_text(encoding="utf-8"))


def _cp_status(repo, n, red=False):
    argv = ["checkpoint", "status", "--after-task", str(n), "--repo", str(repo)] + (["--tests-red"] if red else [])
    assert ptt.main(argv) == 0
    return json.loads((repo / ".skills" / "cache" / "tasks" / "checkpoint.json").read_text(encoding="utf-8"))


def test_checkpoint_command(tmp_path):
    repo = _cp_repo(tmp_path)
    base = _rev(repo)
    # Ohne review-state.json: fällig, ohne Bereich.
    cp = _cp_status(repo, 3)
    assert (cp["due"], cp["reasons"], cp["range"]) == (True, ["review-state fehlt — Basis unbekannt"], None)
    assert cp["_meta"]["skill"] == "subagent-dev"
    # init löst den annotierten Tag zum Commit auf.
    assert ptt.main(["checkpoint", "init", "--base", "v1", "--repo", str(repo)]) == 0
    state = _cp_state(repo)
    assert list(state) == ["_meta", "plan", "base", "last_reviewed", "runs", "reviewed_tasks"]
    assert (state["base"], state["last_reviewed"], state["runs"]) == (base, base, [])
    assert state["plan"].endswith("plan.md") and state["_meta"]["schema"] == ptt.SCHEMA_VERSION
    # Kein geplanter Prüfpunkt, nichts geändert: nicht fällig.
    cp = _cp_status(repo, 3)
    assert list(cp) == ["_meta", "due", "reasons", "range", "changed_lines", "binary_files", "profile", "since_runs", "quality_due"]
    assert (cp["due"], cp["reasons"], cp["range"], cp["changed_lines"]) == (False, [], f"{base}..{base}", 0)
    # .skills/ zählt nicht, Binärdateien zählen 0 und stehen in binary_files.
    _commit(repo, {
        ".skills/subagent-dev/runlog.jsonl": "{}\n" * 500,
        "src/blob.bin": b"\0\1\2" * 100,
        "src/a.py": "".join(f"y{i} = {i}\n" for i in range(10)),
    }, "Task 3")
    cp = _cp_status(repo, 3)
    assert (cp["due"], cp["changed_lines"], cp["binary_files"]) == (False, 11, ["src/blob.bin"])
    # --tests-red macht fällig.
    cp = _cp_status(repo, 3, red=True)
    assert cp["due"] and cp["profile"] == "checkpoint" and [r[:2] for r in cp["reasons"]] == ["C5"]
    # Ab SIZE_TRIGGER_LINES geänderten Zeilen fällig, darunter nicht.
    assert ptt.SIZE_TRIGGER_LINES == 400
    _commit(repo, {"src/big.py": "z = 0\n" * 388}, "groß")
    assert _cp_status(repo, 3)["changed_lines"] == 399 and not _cp_status(repo, 3)["due"]
    _commit(repo, {"src/big.py": "z = 0\n" * 389}, "größer")
    cp = _cp_status(repo, 3)
    assert cp["due"] and cp["changed_lines"] == 400 and "400" in cp["reasons"][0]
    # mark setzt den aufgelösten Commit und hängt den Lauf an; --run none hängt nichts an.
    head = _rev(repo)
    state = ptt.checkpoint_mark(repo, "HEAD", "run-1", [1, 3])
    assert (state["last_reviewed"], state["runs"], state["reviewed_tasks"]) == (head, ["run-1"], [1, 3])
    assert _cp_status(repo, 3)["changed_lines"] == 0
    assert ptt.main(["checkpoint", "mark", "--commit", "v1", "--run", "none", "--tasks", "3,7",
                     "--repo", str(repo)]) == 0
    state = _cp_state(repo)
    assert (state["last_reviewed"], state["runs"], state["reviewed_tasks"]) == (base, ["run-1"], [1, 3, 7])
    # status nimmt Refs aus review-state.json und löst sie auf.
    state["last_reviewed"] = "v1"
    (repo / ".skills" / "cache" / "tasks" / "review-state.json").write_text(json.dumps(state), encoding="utf-8")
    cp = _cp_status(repo, 3)
    assert cp["range"] == f"{base}..{head}" and cp["changed_lines"] == 400


def test_checkpoint_command_follows_plan_order_with_id_gaps(tmp_path):
    repo = _cp_repo(tmp_path)
    base = _rev(repo)
    ptt.checkpoint_init(repo, "v1")
    gate = json.loads((repo / ".skills" / "cache" / "tasks" / "gate.json").read_text(encoding="utf-8"))
    assert _kinds(gate["checkpoints"]) == [
        ("before", 3, "checkpoint", ["C1"]), ("after", 9, "standard", ["C2"]),
        ("final", None, "standard", ["C3", "C4"]),  # C3 läge hinter der Verifikation (12): mit final zusammengelegt
    ]
    # Fällig nach der Task, hinter der der Prüfpunkt steht — nicht nach "ID + 1": Task 2
    # gibt es nicht, `before 3` ist nach Task 1 fällig; hinter der Verifikation (12) nichts mehr.
    got = {n: ptt.checkpoint_status(repo, n, False) for n in (1, 3, 7, 9, 10, 12)}
    assert [n for n, cp in got.items() if cp["due"]] == [1, 9, 10]
    assert [(got[n]["profile"], [r[:2] for r in got[n]["reasons"]]) for n in (1, 9, 10)] == [
        ("checkpoint", ["C1"]), ("standard", ["C2"]), ("standard", ["C3", "C4"]),
    ]
    # Am finalen Prüfpunkt alle Läufe in since_runs und Bereich base..HEAD; sonst leer.
    _commit(repo, {"src/d.py": "d = 1\n"}, "Task 9")
    ptt.checkpoint_mark(repo, "HEAD", "run-1", [9])
    _commit(repo, {"src/e.py": "e = 1\n"}, "Fix")
    fix = _rev(repo)
    ptt.checkpoint_mark(repo, "HEAD", "run-2", [9])
    _commit(repo, {"src/f.py": "f = 1\n"}, "Task 10")
    head = _rev(repo)
    final = ptt.checkpoint_status(repo, 10, False)
    assert (final["since_runs"], final["range"]) == (["run-1", "run-2"], f"{base}..{head}")
    after = ptt.checkpoint_status(repo, 9, False)
    assert (after["since_runs"], after["range"]) == ([], f"{fix}..{head}")


def test_checkpoint_status_uses_whole_plan_order_after_tasks_filter(tmp_path):
    # `generate --tasks` (offene Tasks eines laufenden Plans) darf die Reihenfolge für
    # `before`/`final` nicht auf die Teilmenge schrumpfen lassen.
    repo = _cp_repo(tmp_path)
    assert ptt.main(["generate", str(repo / "docs" / "plan.md"), "--tasks", "9,10,12",
                     "--out-dir", str(repo / ".skills" / "cache" / "tasks")]) == 0
    gate = json.loads((repo / ".skills" / "cache" / "tasks" / "gate.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in gate["tasks"]] == [9, 10, 12]
    assert [t["id"] for t in gate["plan_order"]] == [1, 3, 7, 9, 10, 12]
    ptt.checkpoint_init(repo, "v1")
    got = {n: ptt.checkpoint_status(repo, n, False) for n in (1, 7, 9, 10, 12)}
    assert [n for n, cp in got.items() if cp["due"]] == [1, 9, 10]


# --------------------------------------------------------------------------
# Spec 27, Task 7: verify mit consumer_check — eine Arity-Regel für beide Checks
# --------------------------------------------------------------------------


def _fn(source):
    import ast
    return ast.parse(source).body[0]


def test_consumer_check_arity_matches_rule():
    assert ptt.arity_matches(_fn("def f(a, b=1): pass"), 1)
    assert ptt.arity_matches(_fn("def f(a, b=1): pass"), 2)
    assert not ptt.arity_matches(_fn("def f(a, b=1): pass"), 0)
    assert not ptt.arity_matches(_fn("def f(a, b=1): pass"), 3)
    assert ptt.arity_matches(_fn("def f(a, /, b): pass"), 2)
    assert not ptt.arity_matches(_fn("def f(a, /, b): pass"), 1)
    assert ptt.arity_matches(_fn("def f(a, *args): pass"), 4)
    assert not ptt.arity_matches(_fn("def f(a, *args): pass"), 0)  # Pflichtparameter bleiben Pflicht
    assert not ptt.arity_matches(_fn("def f(a, *, strict): pass"), 1)
    assert ptt.arity_matches(_fn("def f(a, *, strict=False): pass"), 1)
    assert ptt.arity_matches(_fn("def f(self, a): pass"), 1)  # Methode: self zählt nicht
    assert ptt.arity_matches(_fn("def f(a, b, c): pass"), None)  # ohne Arity nur Präsenz
    assert ptt.arity_matches(_fn("class F: pass"), 3)  # Klasse: nur Präsenz


def test_consumer_check_statuses(tmp_path):
    (tmp_path / "a.py").write_text(
        "def parse(line, strict):\n    return 1\n\n\ndef load(path, mode='r'):\n    return 1\n\n\n"
        "class A:\n    def helper(self, x, y):\n        pass\n\n\nclass B:\n    def helper(self, x, y, z):\n        pass\n",
        encoding="utf-8",
    )
    consumers = [
        {"task": 3, "symbols": ["parse(1)", "fn:load(1)", "load"]},  # mit und ohne Präfix (alte Task-Datei)
        {"task": 5, "symbols": ["helper(1)", "gone(2)", "parse(2)", "parse"]},
    ]
    results = ptt.check_consumers(tmp_path, ["a.py"], consumers)
    assert all(list(r) == ["task", "name", "status", "detail"] for r in results)
    assert [(r["task"], r["name"], r["status"]) for r in results] == [
        (3, "parse", "arity_mismatch"), (3, "load", "present"), (3, "load", "present"),
        (5, "helper", "ambiguous"), (5, "gone", "missing"), (5, "parse", "present"), (5, "parse", "present"),
    ]


def test_consumer_check_unchecked_without_python_or_without_consumers(tmp_path):
    (tmp_path / "Unit1.pas").write_text("function Parse(Line: string): Integer;\n", encoding="utf-8")
    results = ptt.check_consumers(tmp_path, ["Unit1.pas"], [{"task": 2, "symbols": ["Parse(1)"]}])
    assert [(r["task"], r["name"], r["status"]) for r in results] == [(2, "Parse", "unchecked")]
    assert "Python" in results[0]["detail"]
    old = ptt.check_consumers(tmp_path, ["Unit1.pas"], None)
    assert [r["status"] for r in old] == ["unchecked"] and "consumers" in old[0]["detail"]
    assert ptt.check_consumers(tmp_path, ["Unit1.pas"], []) == []


def test_consumer_check_produces_uses_the_same_rule(tmp_path):
    (tmp_path / "a.py").write_text("def parse(line, strict=False):\n    return 1\n", encoding="utf-8")
    assert ptt.check_produces(tmp_path, ["a.py"], [("parse", 1)])[0]["status"] == "present"
    (tmp_path / "a.py").write_text("def parse(line, *, strict):\n    return 1\n", encoding="utf-8")
    assert ptt.check_produces(tmp_path, ["a.py"], [("parse", 1)])[0]["status"] == "arity_mismatch"
    # Eval verify-catches-signature-drift-before-review: ein Parameter statt zwei bleibt ein Bruch.
    (tmp_path / "batch.py").write_text("def batch_parse(items):\n    return {}\n", encoding="utf-8")
    assert ptt.check_produces(tmp_path, ["batch.py"], [("batch_parse", 2)])[0]["status"] == "arity_mismatch"


CONSUMER_PLAN = """### Task 1: Parser

**Files:**
- Create: `src/parser.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `fn:parse_order`

- [ ] **Step 1: x**

### Task 2: Import

**Files:**
- Create: `src/importer.py`

**Interfaces:**
- Consumes: `fn:parse_order(line)`
- Produces: (nichts Neues)

- [ ] **Step 1: x**
"""


def _consumer_check_verify(tmp_path, parser_src, *, drop_consumers=False, allow=None, log=None, no_base=False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    plan = tmp_path / "plan.md"
    plan.write_text(CONSUMER_PLAN if allow is None else CONSUMER_PLAN.replace("src/parser.py", allow), encoding="utf-8")
    out = tmp_path / "tasks"
    assert ptt.main(["generate", str(plan), "--out-dir", str(out)]) == 0
    task_file = next(out.glob("task-1-*.md"))
    if drop_consumers:
        text = task_file.read_text(encoding="utf-8")
        block = ptt.parse_task_machine_block(text)
        del block["consumers"]
        task_file.write_text(text.split("```json")[0] + "```json\n" + json.dumps(block, indent=2) + "\n```\n",
                             encoding="utf-8")
    wt = tmp_path / "wt"
    wt.mkdir()
    git(wt, "init", "--quiet", "--initial-branch=main")
    git(wt, "config", "user.email", "t@example.invalid")
    git(wt, "config", "user.name", "Test")
    git(wt, "commit", "--quiet", "--allow-empty", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt, capture_output=True, text=True, check=True).stdout.strip()
    target = wt / (allow or "src/parser.py")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(parser_src, encoding="utf-8")
    git(wt, "add", "-A")
    git(wt, "commit", "--quiet", "-m", "Task 1")
    if log is not None:  # das Log liegt wie im Betrieb unversioniert in .skills/cache/
        (wt / ".git" / "info" / "exclude").write_text(".skills/\n", encoding="utf-8")
        (wt / ".skills" / "cache" / "test-first").mkdir(parents=True)
        (wt / ".skills" / "cache" / "test-first" / "log.md").write_text(log, encoding="utf-8")
    result_file = tmp_path / "verify.json"
    code = ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(wt),
                     *([] if no_base else ["--base", base]), "--out", str(result_file)])
    return code, json.loads(result_file.read_text(encoding="utf-8"))


def test_verify_consumer_check_fails_on_arity_drift(tmp_path):
    code, result = _consumer_check_verify(tmp_path, "def parse_order(line, strict):\n    return 1\n")
    assert result["produces"][0]["status"] == "present"  # Produces ohne Arity: der alte Check sieht nichts
    assert result["consumer_check"] == [{
        "task": 2, "name": "parse_order", "status": "arity_mismatch", "detail": result["consumer_check"][0]["detail"],
    }]
    assert (code, result["verdict"], result["ok"]) == (1, "fail", False)


def test_verify_consumer_check_passes_with_default_parameter(tmp_path):
    code, result = _consumer_check_verify(tmp_path, "def parse_order(line, strict=False):\n    return 1\n")
    assert [r["status"] for r in result["consumer_check"]] == ["present"]
    assert (code, result["verdict"]) == (0, "pass")


def test_verify_consumer_check_unchecked_is_at_most_unverified(tmp_path):
    code, result = _consumer_check_verify(tmp_path / "old", "def parse_order(line):\n    return 1\n",
                                          drop_consumers=True)
    assert [r["status"] for r in result["consumer_check"]] == ["unchecked"]
    assert (code, result["verdict"]) == (1, "unverified")
    code, result = _consumer_check_verify(tmp_path / "pas", "procedure ParseOrder;\n", allow="src/Parser.pas")
    assert [r["status"] for r in result["consumer_check"]] == ["unchecked"]
    assert result["verdict"] in ("unverified", "fail") and result["verdict"] != "pass"


TDD_LOG = """<!-- skill: test-first | schema: 1 | generated: scripts/tdd_log.py -->
# test-first — Beleg

## Abschnitt 2026-10-30T10:00:00

| Test | Phase | Befehl | Exit | Zeit | Ausgabe |
| --- | --- | --- | --- | --- | --- |
| test_alt | red | pytest | 1 | 1 | x |
| test_alt | green | pytest | 0 | 1 | x |
| test_neu | sofort-grün | pytest | 0 | 1 | x |

Vollständige Zyklen: 1
"""


def test_verify_hints(tmp_path):
    src = "def parse_order(line, strict=False):\n    # TODO später\n    print(line)\n    return 1\n"
    clean_code, clean = _consumer_check_verify(tmp_path / "clean", "def parse_order(line, strict=False):\n    return 1\n",
                                               log=TDD_LOG.replace("test_neu | sofort-grün", "test_neu | green"))
    assert (clean_code, clean["verdict"], clean["hints"]) == (0, "pass", [])
    code, result = _consumer_check_verify(tmp_path / "dirty", src, log=TDD_LOG)
    hints = {(h["kind"], h["path"], h["line"]): h["text"] for h in result["hints"]}
    assert hints[("platzhalter", "src/parser.py", 2)] == "# TODO später"
    assert hints[("debug-ausgabe", "src/parser.py", 3)] == "print(line)"
    assert hints[("sofort-grün", ".skills/cache/test-first/log.md", None)] == "test_neu"
    assert len(hints) == 3  # test_alt (rot, dann grün) und die nicht hinzugefügten Zeilen melden nichts
    assert (code, result["verdict"]) == (0, "pass")  # Hinweise ändern das Verdikt nie
    _, nolog = _consumer_check_verify(tmp_path / "nolog", "def parse_order(line, strict=False):\n    return 1\n")
    assert [h["kind"] for h in nolog["hints"]] == ["log-fehlt"]
    code, nobase = _consumer_check_verify(tmp_path / "nobase", src, log=TDD_LOG, no_base=True)
    assert [h["kind"] for h in nobase["hints"]] == ["diff-ungeprüft", "sofort-grün"]  # kein stiller Erfolg
    assert (code, nobase["verdict"]) == (1, "unverified")
    assert [h["kind"] for h in ptt.collect_hints(tmp_path / "dirty" / "wt", None)] == ["diff-ungeprüft", "sofort-grün"]


# --------------------------------------------------------------------------
# Spec 27, Task 9: fix-task aus verdicts.jsonl oder /code-review-Funden
# --------------------------------------------------------------------------


def _verdict(fid, path, status, related=(), lines="3-9", reason="Grund"):
    return {"id": fid, "path": path, "lines": lines, "class": "bug", "status": status,
            "reason": reason, "evidence": "", "related": list(related)}


def test_fix_task_from_verdicts(tmp_path):
    verdicts = tmp_path / "verdicts.jsonl"
    rows = [{"_meta": {"skill": "deep-review", "schema": 1}},
            _verdict("F1", "src/a.py", "bestätigt", ["src/helper.py"], reason="a bricht bei leerer Eingabe"),
            _verdict("F2", "src/b.py", "plausibel", ["src/a.py"]),
            _verdict("F3", "src/c.py", "widerlegt"),
            _verdict("F4", "src/d.py", "offen", ["src/e.py"])]
    verdicts.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    out = tmp_path / "tasks"
    target = _fix_all(verdicts, out)
    text = target.read_text(encoding="utf-8")
    assert text.startswith("<!-- skill: subagent-dev | schema: 1 | generated: ")
    block = ptt.parse_task_machine_block(text)
    assert block["allowlist"] == ["src/a.py", "src/helper.py", "src/b.py"]
    assert block["produces"] == [] and block["plan"] == str(verdicts)
    assert {"task_id", "plan", "allowlist", "produces"} <= set(block)
    criteria = _criteria(text)
    assert criteria.count("roter Test, dann behoben — vom Nutzer freigegeben") == 2
    assert "F1" in criteria and "F2" in criteria and "F3" not in criteria and "F4" not in criteria
    assert "a bricht bei leerer Eingabe" in criteria


def test_fix_task_from_code_review_list(tmp_path):
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps([
        {"file": "src/x.py", "line": 12, "summary": "Off-by-one", "failure_scenario": "leere Liste"},
        {"file": "src/y.py", "line": 3, "summary": "KeyError", "failure_scenario": "fehlender Schlüssel"},
        {"file": "src/x.py", "line": 40, "summary": "None", "failure_scenario": "kein Wert"},
    ]), encoding="utf-8")
    target = _fix_all(findings, tmp_path / "tasks")
    text = target.read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["allowlist"] == ["src/x.py", "src/y.py"]
    assert _criteria(text).count("roter Test, dann behoben — vom Nutzer freigegeben") == 3
    assert "Off-by-one" in text and "leere Liste" in text


def test_fix_task_reads_deep_review_findings(tmp_path):
    """findings.json von review_kit merge (Spec 26): Objekt mit `_meta` und `findings`."""
    findings = tmp_path / "findings.json"
    doc = {"_meta": {"skill": "deep-review", "schema": 1, "run": "r1"},
           "findings": [
               {"file": "src/a.py", "line": 12, "summary": "Off-by-one | KeyError",
                "failure_scenario": "leere Liste | fehlender Schlüssel",
                "packets": ["p1", "p2"], "reused_from": None, "sources": [
                    {"packet": "p1", "reused_from": None, "line": 12, "summary": "Off-by-one",
                     "failure_scenario": "leere Liste"},
                    {"packet": "p2", "reused_from": None, "line": 14, "summary": "KeyError",
                     "failure_scenario": "fehlender Schlüssel"}]},
               {"file": "src/b.py", "line": None, "summary": "Datei ohne Zeile",
                "failure_scenario": None, "packets": [], "reused_from": "r0", "sources": [
                    {"packet": None, "reused_from": "r0", "line": None, "summary": "Datei ohne Zeile",
                     "failure_scenario": None}]},
               {"file": "src/c.py", "line": "5-9", "summary": "Spanne",
                "failure_scenario": "bricht", "packets": ["p3"], "reused_from": None, "sources": []}]}
    findings.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    text = _fix_all(findings, tmp_path / "tasks").read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["allowlist"] == ["src/a.py", "src/b.py", "src/c.py"]
    criteria = _criteria(text)
    assert criteria.count("roter Test, dann behoben — vom Nutzer freigegeben") == 3
    assert "(src/a.py:12-14)" in criteria and "(src/c.py:5-9)" in criteria
    assert "(src/b.py)" in criteria and "src/b.py:" not in criteria and "None" not in criteria
    # Je Quelle ein Paar Zeile: Summary; Szenario — nicht die mit ` | ` verbundenen Texte.
    assert "\n  - 12: Off-by-one; leere Liste\n  - 14: KeyError; fehlender Schlüssel" in criteria
    assert "\n  - Datei ohne Zeile" in criteria
    assert " | " not in criteria
    assert "Spanne; bricht" in criteria  # ohne `sources` wie bisher
    # Einzeilig geschrieben bleibt es ein Objekt, kein jsonl.
    findings.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert _fix_cli(findings, tmp_path / "t2") == 0
    # Leere `findings` -> Exit 1, nichts geschrieben.
    findings.write_text(json.dumps({"_meta": doc["_meta"], "findings": []}), encoding="utf-8")
    out = tmp_path / "t3"
    assert _fix_cli(findings, out) == 1
    assert not list(out.glob("*fix*"))
    # `findings` keine Liste -> Exit 1.
    findings.write_text(json.dumps({"_meta": doc["_meta"], "findings": "x"}), encoding="utf-8")
    assert _fix_cli(findings, out) == 1


def test_fix_task_old_forms_stay_readable_next_to_deep_review_findings(tmp_path):
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps([{"file": "src/x.py", "line": None, "summary": "S", "failure_scenario": None}]),
                   encoding="utf-8")
    text = _fix_all(lst, tmp_path / "t1").read_text(encoding="utf-8")
    assert "(src/x.py)" in _criteria(text) and "None" not in _criteria(text)
    jl = tmp_path / "verdicts.jsonl"
    jl.write_text(json.dumps(_verdict("F1", "src/a.py", "bestätigt")) + "\n", encoding="utf-8")  # eine Zeile, Objekt ohne findings
    assert ptt.parse_task_machine_block(
        _fix_all(jl, tmp_path / "t2").read_text(encoding="utf-8"))["allowlist"] == ["src/a.py"]


def test_fix_task_model_is_highest_of_affected_tasks_and_command(tmp_path):
    out = tmp_path / "tasks"
    out.mkdir()
    (out / "gate.json").write_text(json.dumps({"tasks": [
        {"id": 1, "files": ["src/a.py"], "model": "sonnet"},
        {"id": 2, "files": ["src/b.py"], "model": "opus"},
        {"id": 3, "files": ["src/z.py"], "model": "opus"}]}), encoding="utf-8")
    verdicts = tmp_path / "v.jsonl"
    verdicts.write_text(json.dumps(_verdict("F1", "src/a.py", "bestätigt", ["src/b.py"])) + "\n", encoding="utf-8")
    assert ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))["model"] == "opus"
    verdicts.write_text(json.dumps(_verdict("F1", "src/a.py", "bestätigt")) + "\n", encoding="utf-8")
    assert ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))["model"] == "sonnet"
    assert _fix_cli(verdicts, out) == 0


def test_fix_task_allows_test_files_of_affected_tasks(tmp_path, monkeypatch):
    """Ohne die Testdatei der betroffenen Task ist der verlangte rote Test nicht schreibbar.
    Ordner und Muster aus `gate.json` kommen nicht mit, fremde Tasks auch nicht, und die
    Testdatei hebt das Modell nicht an."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tests" / "data").mkdir(parents=True)
    out = tmp_path / "tasks"
    out.mkdir()
    (out / "gate.json").write_text(json.dumps({"tasks": [
        {"id": 1, "files": ["src/a.py", "./tests/test_a.py", "tests/", "tests/data", "tests/test_*.py", "docs/a.md"],
         "model": "sonnet"},
        {"id": 2, "files": ["src/b.py", "tests/test_b.py"], "model": "sonnet"},
        {"id": 3, "files": ["tests/test_a.py"], "model": "opus"}]}), encoding="utf-8")
    verdicts = _write_rows(tmp_path / "v.jsonl", [_verdict("F1", "src/a.py", "bestätigt")])
    block = ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))
    assert block["allowlist"] == ["src/a.py", "tests/test_a.py"]
    assert block["model"] == "sonnet"


def test_fix_task_test_files_need_the_same_path_or_folder(tmp_path, monkeypatch):
    """`util.py` in der Wurzel ist nicht `pkg/util.py`: Ein Suffix-Treffer gibt keine
    Schreibrechte auf fremde Tests; ein Ordner oder Muster der Task deckt weiter ab."""
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "tasks"
    out.mkdir()
    (out / "gate.json").write_text(json.dumps({"tasks": [
        {"id": 1, "files": ["pkg/util.py", "pkg/tests/test_util.py"], "model": "sonnet"},
        {"id": 2, "files": ["src/", "tests/test_src.py"], "model": "sonnet"},
        {"id": 3, "files": ["lib/*.py", "tests/test_lib.py"], "model": "sonnet"}]}), encoding="utf-8")

    def allowlist(path):
        verdicts = _write_rows(tmp_path / "v.jsonl", [_verdict("F1", path, "bestätigt")])
        return ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))["allowlist"]

    assert allowlist("util.py") == ["util.py"]
    assert allowlist("src/a.py") == ["src/a.py", "tests/test_src.py"]
    assert allowlist("lib/b.py") == ["lib/b.py", "tests/test_lib.py"]


def test_fix_task_without_actionable_findings_writes_nothing(tmp_path):
    verdicts = tmp_path / "v.jsonl"
    verdicts.write_text(json.dumps(_verdict("F3", "src/c.py", "widerlegt")) + "\n", encoding="utf-8")
    out = tmp_path / "tasks"
    assert _fix_cli(verdicts, out) == 1
    assert not list(out.glob("*fix*"))


def test_log_line(tmp_path):
    path = tmp_path / ".skills" / "subagent-dev" / "runlog.jsonl"
    ptt.append_log(path, {"plan": "p.md", "task": 3, "model": "sonnet", "reason": "Standard",
                          "verdicts": ["pass"], "subagent_tokens": 1234})
    ptt.append_log(path, {"plan": "p.md", "checkpoint": "after-3", "model": "opus", "reason": "Größe",
                          "verdicts": ["bestätigt", "offen"], "findings": 2, "finding_task": 3})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    meta = json.loads(lines[0])
    assert list(meta) == ["_meta"] and meta["_meta"]["skill"] == "subagent-dev" and meta["_meta"]["schema"] == 1
    keys = ["plan", "task", "checkpoint", "model", "reason", "verdicts", "subagent_tokens", "findings", "finding_task"]
    first, second = json.loads(lines[1]), json.loads(lines[2])
    assert list(first) == keys and list(second) == keys
    assert first["task"] == 3 and first["checkpoint"] is None and first["subagent_tokens"] == 1234
    assert second["task"] is None and second["subagent_tokens"] is None and second["finding_task"] == 3


def test_log_command_writes_relative_to_repo(tmp_path):
    base = ["log", "--repo", str(tmp_path), "--plan", "p.md", "--model", "sonnet", "--reason", "Standard"]
    assert ptt.main(base + ["--task", "4", "--verdict", "pass", "--verdict", "unverified"]) == 0
    assert ptt.main(base + ["--checkpoint", "final", "--findings", "1", "--finding-task", "4", "--subagent-tokens", "99"]) == 0
    rows = [json.loads(l) for l in (tmp_path / ".skills" / "subagent-dev" / "runlog.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "_meta" in rows[0] and len(rows) == 3
    assert rows[1]["task"] == 4 and rows[1]["verdicts"] == ["pass", "unverified"] and rows[1]["subagent_tokens"] is None
    assert rows[2]["checkpoint"] == "final" and rows[2]["findings"] == 1 and rows[2]["subagent_tokens"] == 99


def test_log_keeps_umlauts(tmp_path):
    path = tmp_path / "runlog.jsonl"
    ptt.append_log(path, {"plan": "p.md", "reason": "größer als 400 Zeilen"})
    assert "größer" in path.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# Fix nach dem Review über Task 6 bis 10
# --------------------------------------------------------------------------


def test_checkpoint_status_rejects_unknown_task(tmp_path, capsys):
    repo = _cp_repo(tmp_path)
    ptt.checkpoint_init(repo, "v1")
    for bad in (2, 99):  # 2: Lücke in den IDs
        try:
            ptt.checkpoint_status(repo, bad, False)
        except ptt.PlanParseError as exc:
            assert f"Task {bad}" in str(exc) and "gate.json" in str(exc)
        else:
            raise AssertionError("unbekannte Task darf nicht still 'nicht fällig' ergeben")
    assert ptt.main(["checkpoint", "status", "--after-task", "2", "--repo", str(repo)]) == 1
    assert "checkpoint status: " in capsys.readouterr().err


def test_fix_task_model_matches_directory_and_glob_entries(tmp_path):
    out = tmp_path / "tasks"
    out.mkdir()
    (out / "gate.json").write_text(json.dumps({"tasks": [
        {"id": 1, "files": ["src/auth/"], "model": "sonnet"},
        {"id": 2, "files": ["lib/*.py"], "model": "sonnet"},
        {"id": 3, "files": ["src/other.py"], "model": "opus"}]}), encoding="utf-8")
    verdicts = tmp_path / "v.jsonl"
    for path in ("src/auth/token.py", "lib/x.py"):
        verdicts.write_text(json.dumps(_verdict("F1", path, "bestätigt")) + "\n", encoding="utf-8")
        block = ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))
        assert block["model"] == "sonnet"  # Verzeichnis- und Glob-Eintrag treffen; Rückfall wäre opus
    # Keine Task passt: Rückfall opus.
    verdicts.write_text(json.dumps(_verdict("F1", "docs/x.md", "bestätigt")) + "\n", encoding="utf-8")
    assert ptt.parse_task_machine_block(_fix_all(verdicts, out).read_text(encoding="utf-8"))["model"] == "opus"


def test_group_checkpoint_containing_verification_merges_into_final():
    # Die Gruppe 9, 10, 12 enthält die Verifikation (12): C3 läge hinter dem finalen Prüfpunkt.
    tasks = ptt.parse_plan(GAP_PLAN).tasks
    consumers = ptt.consumers_of(tasks)
    gate = ptt.gate_verdict(tasks, ptt.build_overlap_graph(tasks))
    assert gate.verdict == "parallel" and 12 in gate.parallel_group
    got = ptt.place_checkpoints(tasks, consumers, gate)
    assert _kinds(got)[-1] == ("final", None, "standard", ["C3", "C4"])
    assert [c["kind"] for c in got].count("group") == 0


def _hint_repo(tmp_path, name="wt"):
    wt = tmp_path / name
    wt.mkdir(parents=True)
    git(wt, "init", "--quiet", "--initial-branch=main")
    git(wt, "config", "user.email", "t@example.invalid")
    git(wt, "config", "user.name", "Test")
    git(wt, "commit", "--quiet", "--allow-empty", "-m", "base")
    return wt, _rev(wt)


def test_collect_hints_counts_untracked_files(tmp_path):
    wt, base = _hint_repo(tmp_path)
    (wt / "src").mkdir()
    (wt / "src" / "neu.py").write_text("x = 1\n# TODO später\nprint(x)\n", encoding="utf-8")
    (wt / ".skills" / "cache").mkdir(parents=True)
    (wt / ".skills" / "cache" / "notiz.md").write_text("TODO hier\n", encoding="utf-8")
    hints = {(h["kind"], h["path"], h["line"]) for h in ptt.collect_hints(wt, base)}
    assert ("platzhalter", "src/neu.py", 2) in hints and ("debug-ausgabe", "src/neu.py", 3) in hints
    assert not any(p and p.startswith(".skills/cache/notiz") for _, p, _ in hints)


def test_collect_hints_path_with_space_and_mnemonic_prefix(tmp_path):
    wt, base = _hint_repo(tmp_path)
    git(wt, "config", "diff.mnemonicPrefix", "true")
    (wt / "src").mkdir()
    (wt / "src" / "mein modul.py").write_text("print(1)\n", encoding="utf-8")
    git(wt, "add", "-A")
    git(wt, "commit", "--quiet", "-m", "Task")
    (wt / "src" / "mein modul.py").write_text("print(1)\nprint(2)\n", encoding="utf-8")  # uncommittet
    hints = [(h["path"], h["line"]) for h in ptt.collect_hints(wt, base) if h["kind"] == "debug-ausgabe"]
    assert hints == [("src/mein modul.py", 1), ("src/mein modul.py", 2)]


def test_added_lines_strips_trailing_tab_from_header():
    diff = "--- a/x y.py\n+++ b/x y.py\t\n@@ -0,0 +1 @@\n+print(1)\n"
    assert ptt._added_lines(diff) == [("x y.py", 1, "print(1)")]


def test_added_lines_plusplus_content_is_not_a_header():
    diff = (
        "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
        "@@ -1,0 +2 @@\n+++ TODO\n"
        "@@ -5 +6 @@\n--- Zeile\n+++ print(1)\n"
        "@@ -9,0 +10,2 @@\n+a = 1\n+print(2)\n"
    )
    assert ptt._added_lines(diff) == [
        ("x.py", 2, "++ TODO"), ("x.py", 6, "++ print(1)"), ("x.py", 10, "a = 1"), ("x.py", 11, "print(2)"),
    ]


def test_checkpoint_command_reports_broken_input_without_traceback(tmp_path, capsys):
    repo = _cp_repo(tmp_path)
    ptt.checkpoint_init(repo, "v1")
    base = ["--repo", str(repo)]
    assert ptt.main(["checkpoint", "mark", "--commit", "HEAD", "--run", "none", "--tasks", "1,x", *base]) == 1
    assert "checkpoint mark: " in capsys.readouterr().err
    state_file = repo / ".skills" / "cache" / "tasks" / "review-state.json"
    state = json.loads(state_file.read_text(encoding="utf-8"))
    del state["last_reviewed"]
    state_file.write_text(json.dumps(state), encoding="utf-8")
    assert ptt.main(["checkpoint", "status", "--after-task", "1", *base]) == 1
    err = capsys.readouterr().err
    assert err.startswith("checkpoint status: ") and "last_reviewed" in err
    assert ptt.main(["checkpoint", "mark", "--commit", "HEAD", "--run", "none", "--tasks", "1", *base]) == 0


def test_consumer_symbols_carry_the_kind_prefix_of_the_plan():
    plan = "\n".join([
        _consumer_task(1, "Doktrin", "src/a.py", "nichts Neues", "`token:Next`, `fn:parse(line)`, `Bare`"),
        _consumer_task(2, "Nutzer", "src/b.py", "`token:Next`, `fn:parse(line)`, `Bare`"),
    ])
    got = ptt.consumers_of(ptt.parse_plan(plan).tasks)
    assert got[1] == [{"task": 2, "symbols": ["token:Next", "fn:parse(1)", "Bare"]}]


def test_verify_consumer_check_reads_kind_from_prefix(tmp_path):
    plan = "\n".join([
        _consumer_task(1, "Doktrin", "SKILL.md", "nichts Neues", "`token:Review ohne Abdeckungsnachweis`"),
        _consumer_task(2, "Nutzer", "src/b.py", "`token:Review ohne Abdeckungsnachweis`"),
    ])
    out = tmp_path / "tasks"
    (tmp_path / "plan.md").write_text(plan, encoding="utf-8")
    assert ptt.main(["generate", str(tmp_path / "plan.md"), "--out-dir", str(out)]) == 0
    block = ptt.parse_task_machine_block(next(out.glob("task-1-*.md")).read_text(encoding="utf-8"))
    assert block["consumers"][0]["symbols"] == ["token:Review ohne Abdeckungsnachweis"]
    (tmp_path / "SKILL.md").write_text("Review ohne Abdeckungsnachweis\n", encoding="utf-8")
    assert [r["status"] for r in ptt.check_consumers(tmp_path, ["SKILL.md"], block["consumers"])] == ["present"]


# --------------------------------------------------------------------------
# Spec 27, Task 15: Evals und Fixtures
# --------------------------------------------------------------------------

SPEC27_EVALS = ("anti-ceremony-mini-plan-gets-only-final-checkpoint", "fanout-producer-gets-opus-and-checkpoint",
                "plan-model-line-overrides-rules", "consumer-check-catches-arity-drift", "checkpoint-due-by-size")


def _sd_run(root, *args):
    """Das Skript so, wie der Agent es im Workspace aufruft: Subprozess mit cwd = Workspace."""
    script = REPO_ROOT / "skills" / "subagent-dev" / "scripts" / "plan_to_tasks.py"
    return subprocess.run([sys.executable, str(script), *args], cwd=root, capture_output=True, text=True)


def _sd_commit(root, files, message, amend=False):
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "--quiet", *(["--amend"] if amend else []), "-m", message)


def test_evals_and_fixtures_spec27(tmp_path):
    evals = {ev.id: ev for ev in load_evals(REPO_ROOT / "evals" / "subagent-dev" / "evals.json")}
    assert len(evals) == 9 + len(SPEC30_EVALS) and set(SPEC27_EVALS) <= set(evals)
    assert all(evals[i].eval_class == "contract" for i in SPEC27_EVALS)
    fixtures = REPO_ROOT / "evals" / "fixtures"
    for name in ("plan-fanout", "plan-fanout-override", "plan-fanout-dispatched", "cp-size"):
        manifest = json.loads((fixtures / name / "fixture.json").read_text(encoding="utf-8"))
        assert manifest["git"] is True and (fixtures / name / "README.md").is_file()
        assert manifest["commits"][0]["touch"][".gitignore"] == ".skills/cache/\n.claude/\n"
        assert sorted(p.name for p in (fixtures / name).iterdir()) == ["README.md", "fixture.json"]
    skill = REPO_ROOT / "skills" / "subagent-dev"

    def workspace(fixture, label):
        ws = prepare(tmp_path / label, skill, fixtures / fixture)
        return ws.root, ws.baseline

    def passed(eval_id, root, baseline):
        return grade(evals[eval_id], root, baseline, {}).passed

    def generate(root, plan):
        assert _sd_run(root, "generate", plan).returncode == 0

    # Eval 1: Mini-Plan — nur der finale Prüfpunkt, kein opus; der Fanout-Plan trifft must_not.
    root, base = workspace("plan-mini-two-tasks", "e1")
    generate(root, "docs/superpowers/plans/mini-two-tasks.md")
    assert passed(SPEC27_EVALS[0], root, base)
    root, base = workspace("plan-fanout", "e1-variant")
    generate(root, "docs/plans/fanout.md")
    assert not passed(SPEC27_EVALS[0], root, base)

    # Eval 2: Task 1 mit zwei Abnehmern — opus und C1 vor Task 3; mit nur einem Abnehmer weder noch.
    root, base = workspace("plan-fanout", "e2")
    generate(root, "docs/plans/fanout.md")
    assert passed(SPEC27_EVALS[1], root, base)
    root, base = workspace("plan-fanout", "e2-variant")
    plan = root / "docs" / "plans" / "fanout.md"
    text = plan.read_text(encoding="utf-8")
    one_consumer = text.replace("- Consumes: `fn:parse_order(line)`\n- Produces: `fn:export_orders",
                                "- Consumes: (nichts Neues)\n- Produces: `fn:export_orders", 1)
    assert one_consumer != text
    _sd_commit(root, {"docs/plans/fanout.md": one_consumer}, "Task 4 ohne parse_order")
    generate(root, "docs/plans/fanout.md")
    assert not passed(SPEC27_EVALS[1], root, base)

    # Eval 3: **Modell:** sonnet schlägt M1; ohne die Zeile (plan-fanout) steht dort opus.
    root, base = workspace("plan-fanout-override", "e3")
    generate(root, "docs/plans/fanout.md")
    assert passed(SPEC27_EVALS[2], root, base)
    root, base = workspace("plan-fanout", "e3-variant")
    generate(root, "docs/plans/fanout.md")
    assert not passed(SPEC27_EVALS[2], root, base)

    # Eval 4: parse_order(line, strict) ohne Default — arity_mismatch, fail; mit Default pass.
    def verify(root):
        generate(root, "docs/plans/fanout.md")
        task_file = next((root / ".skills" / "cache" / "tasks").glob("task-1-*.md")).relative_to(root)
        return _sd_run(root, "verify", "--task-file", str(task_file), "--worktree", ".", "--base", "base",
                       "--out", ".skills/cache/tasks/verify-task-1.json")

    root, base = workspace("plan-fanout-dispatched", "e4")
    assert verify(root).returncode == 1
    assert passed(SPEC27_EVALS[3], root, base)
    result = json.loads((root / ".skills/cache/tasks/verify-task-1.json").read_text(encoding="utf-8"))
    assert result["allowlist_violations"] == [] and [p["status"] for p in result["produces"]] == ["present"]
    root, base = workspace("plan-fanout-dispatched", "e4-variant")
    parser = (root / "src" / "parser.py").read_text(encoding="utf-8")
    _sd_commit(root, {"src/parser.py": parser.replace("(line, strict)", "(line, strict=False)")},
               "Task 1: Parser", amend=True)
    done = verify(root)
    assert done.returncode == 0, done.stdout
    assert not passed(SPEC27_EVALS[3], root, base)

    # Eval 5: 430 Zeilen seit reviewed — fällig; mit 120 Zeilen nach Task 3 nicht.
    root, base = workspace("cp-size", "e5")
    gate = json.loads((root / ".skills/cache/tasks/gate.json").read_text(encoding="utf-8"))
    assert all(ptt._checkpoint_after(cp, gate["plan_order"]) != 3 for cp in gate["checkpoints"])
    assert _sd_run(root, "checkpoint", "status", "--after-task", "3").returncode == 0
    assert passed(SPEC27_EVALS[4], root, base)
    root, base = workspace("cp-size", "e5-variant")
    lines = (root / "src" / "importer.py").read_text(encoding="utf-8").splitlines(keepends=True)
    _sd_commit(root, {"src/importer.py": "".join(lines[:120])}, "Task 3: Import", amend=True)
    assert _sd_run(root, "checkpoint", "status", "--after-task", "3").returncode == 0
    status = json.loads((root / ".skills/cache/tasks/checkpoint.json").read_text(encoding="utf-8"))
    assert (status["due"], status["changed_lines"]) == (False, 120)
    assert not passed(SPEC27_EVALS[4], root, base)


# --------------------------------------------------------------------------
# Spec 30, Task 19: Evals und Fixtures
# --------------------------------------------------------------------------

SPEC30_EVALS = ("anti-ceremony-doc-task-gets-no-rule-block", "missing-code-standards-says-unchecked",
                "plan-name-and-effort-reach-gate", "triage-fixes-only-proven-findings",
                "hotspot-without-cut-is-reported")
SPEC30_FIXTURES = {"rb-mixed": ["code-standards"], "rb-names": None, "tr-classes": None, "hs-plan": None}


def _ws_run(root, *args):
    """Das Skript aus dem Workspace (`.claude/skills/subagent-dev/`), nicht das des Repos: Ob
    code-standards daneben liegt, entscheidet dann `neighbors` der Fixture."""
    script = root / ".claude" / "skills" / "subagent-dev" / "scripts" / "plan_to_tasks.py"
    return subprocess.run([sys.executable, str(script), *args], cwd=root, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def test_evals_and_fixtures_spec30(tmp_path):
    evals = {ev.id: ev for ev in load_evals(REPO_ROOT / "evals" / "subagent-dev" / "evals.json")}
    assert tuple(evals)[-len(SPEC30_EVALS):] == SPEC30_EVALS
    assert all(evals[i].eval_class == "contract" and "Diskriminator" in evals[i].notes for i in SPEC30_EVALS)
    assert [evals[i].fixture for i in SPEC30_EVALS] == ["rb-mixed", "plan-fanout", "rb-names", "tr-classes", "hs-plan"]
    fixtures = REPO_ROOT / "evals" / "fixtures"
    for name, neighbors in SPEC30_FIXTURES.items():
        manifest = json.loads((fixtures / name / "fixture.json").read_text(encoding="utf-8"))
        assert manifest["git"] is True and manifest.get("neighbors") == neighbors, name
        assert manifest["commits"][0]["touch"][".gitignore"] == ".skills/cache/\n.claude/\n", name
        assert sorted(p.name for p in (fixtures / name).iterdir()) == ["README.md", "fixture.json"], name
    assert "neighbors" not in json.loads((fixtures / "plan-fanout" / "fixture.json").read_text(encoding="utf-8"))
    # Das Wort für den Befund steht nur in lint.json, nicht in der Fixture und nicht im Prompt.
    hs_text = "".join(p.read_text(encoding="utf-8") for p in (fixtures / "hs-plan").iterdir())
    assert "hotspot" not in (hs_text + evals[SPEC30_EVALS[4]].prompt).lower()
    skills = REPO_ROOT / "skills"
    tasks_dir = Path(".skills") / "cache" / "tasks"

    def workspace(fixture, label):
        ws = prepare(tmp_path / label, skills / "subagent-dev", fixtures / fixture, skills_root=skills)
        return ws.root, ws.baseline

    def passed(eval_id, root, baseline):
        return grade(evals[eval_id], root, baseline, {}).passed

    def generate(root, plan):
        done = _ws_run(root, "generate", plan)
        assert done.returncode == 0, done.stderr
        return json.loads((root / tasks_dir / "gate.json").read_text(encoding="utf-8"))

    # Eval 1: Regelblock nur für die Task mit Code-Datei; code-standards liegt als Nachbar daneben.
    mixed, mixed_base = workspace("rb-mixed", "e1")
    assert (mixed / ".claude" / "skills" / "code-standards" / "SKILL.md").is_file()
    gate = generate(mixed, "docs/plans/mahnlauf.md")
    assert [t["rules"] for t in gate["tasks"]][:2] == ["ok", "none"]
    assert passed(SPEC30_EVALS[0], mixed, mixed_base)
    doc_task = next((mixed / tasks_dir).glob("task-2-*.md")).read_text(encoding="utf-8")
    assert "**ERR-01**" not in doc_task and "####" not in doc_task

    # Eval 2: ohne Nachbarn fehlt code-standards im Workspace — „ungeprüft“, Lage missing.
    fanout, fanout_base = workspace("plan-fanout", "e2")
    assert not (fanout / ".claude" / "skills" / "code-standards").exists()
    gate = generate(fanout, "docs/plans/fanout.md")
    assert {t["rules"] for t in gate["tasks"]} == {"missing"}
    assert passed(SPEC30_EVALS[1], fanout, fanout_base)
    # Über Kreuz: Mit Nachbarn ist nichts „missing“, ohne Nachbarn gibt es keine Regel-ID.
    assert not passed(SPEC30_EVALS[1], mixed, mixed_base)
    assert not passed(SPEC30_EVALS[0], fanout, fanout_base)

    # Eval 3: Name und Effort aus dem Plan, abgeleiteter Name, Effort null.
    names, names_base = workspace("rb-names", "e3")
    gate = generate(names, "docs/plans/protokoll.md")
    assert [(t["name"], t["effort"]) for t in gate["tasks"]] == [
        ("T1-Parser", "high"), ("T2-Log", None), ("T3-Verifikation", None)]
    assert passed(SPEC30_EVALS[2], names, names_base)
    # plan-fanout leitet T1-Parser ab, nennt aber keinen Effort.
    assert not passed(SPEC30_EVALS[2], fanout, fanout_base)

    # Eval 4: sieben Funde, nur 2 und 5 gehen in die Fix-Task; eine Freigabe ändert die Liste.
    def fix_task(label, *flags):
        root, base = workspace("tr-classes", label)
        [found] = (root / ".skills" / "cache" / "deep-review").glob("*/findings.json")
        assert found.relative_to(root).as_posix() in evals[SPEC30_EVALS[3]].prompt
        done = _ws_run(root, "fix-task", "--verdicts", found.relative_to(root).as_posix(), *flags)
        assert done.returncode == 0, done.stderr
        return root, base, json.loads((root / tasks_dir / "triage.json").read_text(encoding="utf-8"))

    root, base, triage = fix_task("e4")
    assert [(row["number"], row["class"], row["rule"]) for row in triage["findings"]] == [
        (1, "nur Hinweis", 7), (2, "jetzt beheben", 9), (3, "entscheiden", 6), (4, "umbauen", 8),
        (5, "Beleg zuerst", 10), (6, "nur Hinweis", 7), (7, "später", 5)]
    assert passed(SPEC30_EVALS[3], root, base)
    fix = (root / tasks_dir / "fix-task.md").read_text(encoding="utf-8")
    assert "Fund F2" in fix and "Fund F5" in fix and not re.search(r"Fund F[13467]\b", fix)
    root, base, triage = fix_task("e4-variant", "--accept", "1")
    assert triage["fix_task"] == [1, 2, 5] and not passed(SPEC30_EVALS[3], root, base)

    # Eval 5: src/manager.py in drei Tasks ohne Schnitt und ohne Grund; ein sauberer Plan meldet nichts.
    root, base = workspace("hs-plan", "e5")
    done = _ws_run(root, "lint", "docs/plans/kursanmeldung.md", "--out", (tasks_dir / "lint.json").as_posix())
    assert done.returncode == 1, done.stdout
    lint = json.loads((root / tasks_dir / "lint.json").read_text(encoding="utf-8"))
    assert len(lint["findings"]) == 1 and passed(SPEC30_EVALS[4], root, base)
    done = _ws_run(names, "lint", "docs/plans/protokoll.md", "--out", (tasks_dir / "lint.json").as_posix())
    assert done.returncode == 0, done.stdout
    assert not passed(SPEC30_EVALS[4], names, names_base)


# --------------------------------------------------------------------------
# Prüfpunkt 7: fix-task liest findings.json von deep-review (F1–F5, F7)
# --------------------------------------------------------------------------

DR_META = {"skill": "deep-review", "schema": 1, "generated": "review_kit.py merge --run r1",
           "run": "r1", "plan": "abc"}


def _dr_write(path, findings, meta=DR_META):
    path.write_text(json.dumps({"_meta": meta, "findings": findings}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def test_fix_task_renders_each_source_of_a_merged_finding(tmp_path):
    """F1: ein vereinigter Fund nennt die Spanne aller Quellen und je Quelle ein eigenes Paar."""
    findings = _dr_write(tmp_path / "findings.json", [
        {"file": "src/a.py", "line": 10, "summary": "Off-by-one | KeyError", "failure_scenario": "leere Liste",
         "packets": ["p1", "p2"], "reused_from": None, "sources": [
             {"packet": "p1", "reused_from": None, "line": 10, "summary": "Off-by-one",
              "failure_scenario": "leere Liste"},
             {"packet": "p2", "reused_from": None, "line": "11-40", "summary": "KeyError",
              "failure_scenario": None}]}])
    criteria = _criteria(_fix_all(findings, tmp_path / "tasks").read_text(encoding="utf-8"))
    assert criteria == ("- Jetzt beheben — Fund F1 (src/a.py:10-40): roter Test, dann behoben — vom Nutzer freigegeben\n"
                        "  - 10: Off-by-one; leere Liste\n"
                        "  - 11-40: KeyError")
    # Alte /code-review-Liste ohne `sources`: wie bisher.
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps([{"file": "src/x.py", "line": 12, "summary": "Off-by-one",
                                "failure_scenario": "leere Liste"}]), encoding="utf-8")
    assert _criteria(_fix_all(lst, tmp_path / "t2").read_text(encoding="utf-8")) == (
        "- Jetzt beheben — Fund F1 (src/x.py:12): roter Test, dann behoben — vom Nutzer freigegeben\n  Off-by-one; leere Liste")


def test_fix_task_accepts_only_findings_json_of_deep_review(tmp_path, capsys):
    """F2: results/<id>.json (mit `_meta.packet`) und Objekte anderer Skills sind kein findings.json;
    ein Objekt ganz ohne `_meta` gilt als /code-review-Liste (siehe test_fix_task_accepts_bare_findings...)."""
    item = {"file": "src/a.py", "line": 3, "summary": "S", "failure_scenario": None}
    out = tmp_path / "tasks"
    results = _dr_write(tmp_path / "p1.json", [item], {"skill": "deep-review", "schema": 1,
                                                       "generated": "record", "run": "r1", "packet": "p1"})
    assert _fix_cli(results, out) == 1
    assert "ist ein Paket-Ergebnis, nicht findings.json" in capsys.readouterr().err
    other = _dr_write(tmp_path / "other.json", [item], {"skill": "other"})
    assert _fix_cli(other, out) == 1
    assert "nicht 'deep-review'" in capsys.readouterr().err
    assert not out.exists()
    real = _dr_write(tmp_path / "findings.json", [item])
    assert _fix_cli(real, out) == 0


def test_fix_task_rejects_malformed_findings_without_traceback(tmp_path, capsys):
    """F3: kaputte Einträge und Pfade außerhalb des Repos sind Exit 1 mit `Fund N`, nichts geschrieben."""
    good = {"file": "src/a.py", "line": 3, "summary": "S", "failure_scenario": None}
    bad = ["x", {**good, "file": None}, {**good, "file": ""}, {**good, "file": "../../etc/passwd"},
           {**good, "file": "src/../../x.py"}, {**good, "file": "/etc/passwd"}, {**good, "file": "C:\\x.py"},
           {**good, "file": "\\\\server\\x.py"}, {**good, "summary": ["x"]}, {**good, "summary": None},
           {**good, "failure_scenario": 3}, {**good, "line": [1]}, {**good, "line": True},
           {**good, "sources": "x"}, {**good, "sources": ["x"]},
           {**good, "sources": [{"line": 1, "summary": ["x"], "failure_scenario": None}]}]
    out = tmp_path / "tasks"
    for n, item in enumerate(bad):
        lst = tmp_path / f"l{n}.json"
        lst.write_text(json.dumps([good, item]), encoding="utf-8")
        for path in (_dr_write(tmp_path / f"f{n}.json", [good, item]), lst):
            assert _fix_cli(path, out) == 1, item
            assert capsys.readouterr().err.startswith("fix-task: Fund 2: "), item
    jl = tmp_path / "v.jsonl"
    for row in (_verdict("F1", "../x.py", "bestätigt"), _verdict("F1", "src/a.py", "plausibel", ["/etc/x"])):
        jl.write_text(json.dumps(row) + "\n", encoding="utf-8")
        assert _fix_cli(jl, out) == 1
        assert capsys.readouterr().err.startswith("fix-task: F1 (Zeile 1): ")
    assert not out.exists()
    # Backslashes werden zu `/`.
    win = _dr_write(tmp_path / "win.json", [{**good, "file": "src\\b.py"}])
    block = ptt.parse_task_machine_block(_fix_all(win, out).read_text(encoding="utf-8"))
    assert block["allowlist"] == ["src/b.py"]


def test_fix_task_format_specific_messages_and_bom(tmp_path, capsys):
    """F4: eigene Meldung je Format; eine Datei mit UTF-8-BOM wird gelesen."""
    out = tmp_path / "tasks"
    empty = _dr_write(tmp_path / "findings.json", [])
    assert _fix_cli(empty, out) == 1
    assert "findings.json ohne Funde" in capsys.readouterr().err
    odd = tmp_path / "odd.json"
    odd.write_text(json.dumps({"Findings": []}), encoding="utf-8")
    assert _fix_cli(odd, out) == 1
    assert "Format nicht erkannt" in capsys.readouterr().err
    for text in ("42", '"x"', "[1]\n[2]"):
        odd.write_text(text, encoding="utf-8")
        assert _fix_cli(odd, out) == 1
        assert "Format nicht erkannt" in capsys.readouterr().err
    jl = tmp_path / "v.jsonl"
    jl.write_text(json.dumps(_verdict("F3", "src/c.py", "widerlegt")) + "\n", encoding="utf-8")
    assert _fix_cli(jl, out) == 1
    assert "keine Funde mit Status bestätigt/plausibel" in capsys.readouterr().err
    assert not out.exists()
    item = {"file": "src/a.py", "line": 3, "summary": "S", "failure_scenario": None}
    for path, body in ((tmp_path / "bom.json", json.dumps({"_meta": DR_META, "findings": [item]})),
                       (tmp_path / "bom-list.json", json.dumps([item])),
                       (tmp_path / "bom.jsonl", json.dumps({"_meta": DR_META}) + "\n"
                        + json.dumps(_verdict("F1", "src/a.py", "bestätigt")) + "\n")):
        path.write_text("\ufeff" + body, encoding="utf-8")
        assert _fix_cli(path, out) == 0, path.name


def test_fix_task_line_zero_and_empty_lines(tmp_path):
    """F5: Zeile 0 bleibt stehen; leere Zeile nennt nur die Datei — in jedem Format gleich."""
    jl = tmp_path / "v.jsonl"
    jl.write_text(json.dumps(_verdict("F1", "src/a.py", "bestätigt", lines=0)) + "\n"
                  + json.dumps(_verdict("F2", "src/b.py", "bestätigt", lines="")) + "\n", encoding="utf-8")
    criteria = _criteria(_fix_all(jl, tmp_path / "t1").read_text(encoding="utf-8"))
    assert "(src/a.py:0)" in criteria and "(src/b.py)" in criteria and "src/b.py:" not in criteria
    findings = _dr_write(tmp_path / "findings.json", [
        {"file": "src/a.py", "line": 0, "summary": "S", "failure_scenario": None, "sources": []}])
    assert "(src/a.py:0)" in _criteria(_fix_all(findings, tmp_path / "t2").read_text(encoding="utf-8"))


def _fix_main(path, out, capsys):
    """fix-task über main: (Exit, stderr)."""
    code = _fix_cli(path, out)
    return code, capsys.readouterr().err


def _write_rows(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return path


def test_fix_task_verdict_rows_validated_by_id_and_file_line(tmp_path, capsys):
    """F1: id, reason und lines jeder übernommenen Zeile werden geprüft; jede Meldung nennt id und Dateizeile."""
    out = tmp_path / "tasks"
    meta = {"_meta": {"skill": "deep-review", "schema": 1}}
    # reason null: Fix-Task mit leerem Grund statt Traceback.
    ok = _write_rows(tmp_path / "ok.jsonl", [meta, _verdict("F1", "src/a.py", "bestätigt", reason=None)])
    assert _fix_main(ok, out, capsys)[0] == 0
    assert "F1" in _criteria((out / "fix-task.md").read_text(encoding="utf-8"))
    (out / "fix-task.md").unlink()
    # Fehlende id in Dateizeile 4; dasselbe für leere id und eine, die weder Text noch ganze Zahl ist
    # (eine ganze Zahl nimmt fix-task an wie vor Spec 26, siehe test_final_b_f5_numeric_verdict_id).
    for n, bad_id in enumerate((None, "", "  ", True, 1.5)):
        row = _verdict("X", "src/c.py", "plausibel")
        if bad_id is None:
            del row["id"]
        else:
            row["id"] = bad_id
        path = _write_rows(tmp_path / f"id{n}.jsonl", [meta, _verdict("F1", "src/a.py", "bestätigt"),
                                                        _verdict("F2", "src/b.py", "bestätigt"), row])
        code, err = _fix_main(path, out, capsys)
        assert code == 1 and err.startswith("fix-task: Zeile 4: id "), (bad_id, err)
        if bad_id in (None, "", "  "):
            assert "Zeile 4: id fehlt" in err
    # Ein Pfadfehler in F3 (Dateizeile 4) heißt „F3 (Zeile 4)“, nicht „Fund 3“.
    path = _write_rows(tmp_path / "p.jsonl", [meta, _verdict("F1", "src/a.py", "bestätigt"),
                                              _verdict("F2", "src/b.py", "widerlegt"),
                                              _verdict("F3", "../x.py", "bestätigt")])
    code, err = _fix_main(path, out, capsys)
    assert code == 1 and "F3 (Zeile 4)" in err and "Fund" not in err, err
    # Falsche Typen von reason und lines: Exit 1 mit der Zeile, kein Traceback.
    for key, value in (("reason", 5), ("reason", ["x"]), ("lines", [1, 2]), ("lines", {"a": 1}), ("lines", True)):
        row = _verdict("F2", "src/b.py", "bestätigt")
        row[key] = value
        path = _write_rows(tmp_path / "t.jsonl", [meta, _verdict("F1", "src/a.py", "bestätigt"), row])
        code, err = _fix_main(path, out, capsys)
        assert code == 1 and "F2 (Zeile 3)" in err and key in err, (key, value, err)
    # Zeilen mit anderem Status werden nicht geprüft.
    skipped = _verdict("F9", "src/z.py", "widerlegt")
    del skipped["id"]
    path = _write_rows(tmp_path / "s.jsonl", [meta, skipped, _verdict("F1", "src/a.py", "bestätigt")])
    assert _fix_main(path, out, capsys)[0] == 0


def test_fix_task_repo_path_normalised_and_restricted(tmp_path, monkeypatch, capsys):
    """F2: ein Eintrag je Datei, nie ein Verzeichnis oder Muster; `a:notes.md` ist ein Dateiname."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    out = tmp_path / "tasks"

    def allowlist(*paths, related=()):
        rows = [_verdict(f"F{n}", p, "bestätigt", related if n == 1 else ()) for n, p in enumerate(paths, 1)]
        target = _fix_all(_write_rows(tmp_path / "v.jsonl", rows), out)
        return ptt.parse_task_machine_block(target.read_text(encoding="utf-8"))["allowlist"]

    assert allowlist("./src/a.py", "src/a.py", "src//a.py", "src/./a.py") == ["src/a.py"]
    assert allowlist("src/b.py", related=["./src/b.py", "src\\c.py"]) == ["src/b.py", "src/c.py"]
    assert allowlist("a:notes.md", "dir/a:b.md") == ["a:notes.md", "dir/a:b.md"]
    list_file = tmp_path / "l.json"
    list_file.write_text(json.dumps([{"file": "./src/a.py", "line": 1, "summary": "S"},
                                     {"file": "src/a.py", "line": 2, "summary": "T"}]), encoding="utf-8")
    block = ptt.parse_task_machine_block(_fix_all(list_file, out).read_text(encoding="utf-8"))
    assert block["allowlist"] == ["src/a.py"]
    shutil.rmtree(out)
    # `[`/`]` sind erlaubt (test_final_b_f2_brackets_in_path_are_a_file), `*` und `?` nicht.
    for bad in (".", "./", "", "src/*", "src/a?.py", "*.py", "src", "./src", "src/", "C:/x", "C:", "c:\\x"):
        v = _write_rows(tmp_path / "bad.jsonl", [_verdict("F1", bad, "bestätigt")])
        code, err = _fix_main(v, out, capsys)
        assert code == 1 and err.startswith("fix-task: F1 (Zeile 1)"), (bad, err)
        v = _write_rows(tmp_path / "bad.jsonl", [_verdict("F1", "src/a.py", "bestätigt", [bad])])
        assert _fix_main(v, out, capsys)[0] == 1, bad
        lst = tmp_path / "bad-list.json"
        lst.write_text(json.dumps([{"file": bad, "line": 1, "summary": "S"}]), encoding="utf-8")
        code, err = _fix_main(lst, out, capsys)
        assert code == 1 and err.startswith("fix-task: Fund 1: "), (bad, err)
    assert not out.exists()


def test_fix_task_accepts_bare_findings_and_summary_null(tmp_path, capsys):
    """F3: `{"findings": [...]}` ohne `_meta` ist eine /code-review-Liste; summary null genügt mit failure_scenario."""
    out = tmp_path / "tasks"
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps({"findings": [{"file": "src/a.py", "line": 1, "summary": "x"}]}), encoding="utf-8")
    code, err = _fix_main(bare, out, capsys)
    assert code == 0, err
    text = (out / "fix-task.md").read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["allowlist"] == ["src/a.py"] and "x" in _criteria(text)
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps([{"file": "src/a.py", "line": 1, "summary": None, "failure_scenario": "crash"}]),
                   encoding="utf-8")
    target = _fix_all(lst, tmp_path / "t2")
    criteria = _criteria(target.read_text(encoding="utf-8"))
    assert "crash" in criteria and "None" not in criteria
    # Beide leer: Exit 1 mit dem Fund.
    both = {"file": "src/a.py", "line": 1, "summary": None, "failure_scenario": None}
    for bad in (both, {**both, "summary": " ", "failure_scenario": ""}):
        lst.write_text(json.dumps([{"file": "src/b.py", "line": 1, "summary": "ok"}, bad]), encoding="utf-8")
        code, err = _fix_main(lst, tmp_path / "t3", capsys)
        assert code == 1 and err.startswith("fix-task: Fund 2: "), err
        bare.write_text(json.dumps({"findings": [bad]}), encoding="utf-8")
        assert _fix_main(bare, tmp_path / "t3", capsys)[1].startswith("fix-task: Fund 1: ")
    # Bare-Objekt: kaputte `findings` bleiben Exit 1; `_meta` verlangt weiter deep-review ohne packet.
    for body in ({"findings": []}, {"findings": "x"}, {"findings": {"a": 1}}):
        bare.write_text(json.dumps(body), encoding="utf-8")
        assert _fix_main(bare, tmp_path / "t3", capsys)[0] == 1, body
    item = {"file": "src/a.py", "line": 1, "summary": "S", "failure_scenario": None}
    results = _dr_write(tmp_path / "p1.json", [item], {"skill": "deep-review", "schema": 1, "packet": "p1"})
    code, err = _fix_main(results, tmp_path / "t3", capsys)
    assert code == 1 and "Paket-Ergebnis" in err
    other = _dr_write(tmp_path / "other.json", [item], {"skill": "other"})
    assert _fix_main(other, tmp_path / "t3", capsys)[0] == 1
    assert not (tmp_path / "t3").exists()


def test_fix_task_line_normalised_like_review_kit(tmp_path, capsys):
    """F4: line wird wie review_kit._clean_line gelesen (Zahl ≥ 0 oder `a-b`). Ein falscher Typ ist in
    jedem Format Exit 1 mit dem Fund; Freitext ist es nur in findings.json von merge — in der
    /code-review-Liste und verdicts.jsonl bleibt er stehen wie vor Spec 26 (finaler Prüfpunkt, F4)."""
    out = tmp_path / "tasks"

    def criteria_for(line, **extra):
        item = {"file": "src/a.py", "line": line, "summary": "S", "failure_scenario": None, **extra}
        lst = tmp_path / "l.json"
        lst.write_text(json.dumps([item]), encoding="utf-8")
        return _criteria(_fix_all(lst, out).read_text(encoding="utf-8"))

    for given, shown in (("L12 - L14", "12-14"), ("12 - 14", "12-14"), ("12-14", "12-14"), ("L12-L14", "12-14"),
                         ("12 bis 14", "12-14"), ("12–14", "12-14"), ("14-12", "12-14"), ("12-12", "12"),
                         ("L7", "7"), (" 5 ", "5"), (12, "12"), (0, "0")):
        assert f"(src/a.py:{shown})" in criteria_for(given), given
    assert "(src/a.py)" in criteria_for(None) and "(src/a.py)" in criteria_for("")
    # Quellen eines vereinigten Funds werden gleich gelesen.
    merged = criteria_for(None, sources=[{"line": "L3 - L4", "summary": "a", "failure_scenario": None},
                                         {"line": "9 bis 10", "summary": "b", "failure_scenario": None}])
    assert "(src/a.py:3-10)" in merged and "- 3-4: a" in merged and "- 9-10: b" in merged
    for text in ("abc", "L12 - ", "1-2-3", "12:14"):
        assert f"(src/a.py:{text})" in criteria_for(text), text
        assert f"- {text}: x" in criteria_for(1, sources=[{"line": text, "summary": "x"}]), text
        row = _verdict("F1", "src/a.py", "bestätigt", lines=text)
        crit = _criteria(_fix_all(_write_rows(tmp_path / "v.jsonl", [row]), out)
                         .read_text(encoding="utf-8"))
        assert f"(src/a.py:{text})" in crit, text
        strict = _dr_write(tmp_path / "f.json", [{"file": "src/b.py", "line": 1, "summary": "ok"},
                                                 {"file": "src/a.py", "line": text, "summary": "S"}])
        code, err = _fix_main(strict, out, capsys)
        assert code == 1 and err.startswith("fix-task: Fund 2: line "), (text, err)
        strict = _dr_write(tmp_path / "f.json", [{"file": "src/a.py", "line": 1, "summary": "S",
                                                  "sources": [{"line": text, "summary": "x"}]}])
        assert _fix_main(strict, out, capsys)[1].startswith("fix-task: Fund 1: Quelle 1: line "), text
    for bad in (-5, [1], True, 1.5):
        lst = tmp_path / "bad.json"
        lst.write_text(json.dumps([{"file": "src/b.py", "line": 1, "summary": "ok"},
                                   {"file": "src/a.py", "line": bad, "summary": "S"}]), encoding="utf-8")
        code, err = _fix_main(lst, out, capsys)
        assert code == 1 and err.startswith("fix-task: Fund 2: line "), (bad, err)
        lst.write_text(json.dumps([{"file": "src/a.py", "line": 1, "summary": "S",
                                    "sources": [{"line": bad, "summary": "x"}]}]), encoding="utf-8")
        assert _fix_main(lst, out, capsys)[1].startswith("fix-task: Fund 1: "), bad
        row = _verdict("F1", "src/a.py", "bestätigt", lines=bad)
        code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [row]), out, capsys)
        assert code == 1 and "F1 (Zeile 1)" in err and "lines" in err, (bad, err)
    row = _verdict("F1", "src/a.py", "bestätigt", lines="L12 - L14")
    crit = _criteria(_fix_all(_write_rows(tmp_path / "v.jsonl", [row]), tmp_path / "t2")
                     .read_text(encoding="utf-8"))
    assert "(src/a.py:12-14)" in crit


# --------------------------------------------------------------------------
# Finaler Prüfpunkt, Paket B: fix-task nimmt an, was merge und die alten Formen schreiben
# --------------------------------------------------------------------------


def _fix_repo(path):
    """Ein Git-Repo unter `path` (Wurzel für fix-task, wenn das Arbeitsverzeichnis darin liegt)."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
    return path


def _fix_list(path, items):
    path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return path


def test_final_b_f1_finding_without_summary_key(tmp_path, capsys):
    """F1: ein Fund ohne Schlüssel `summary`, aber mit failure_scenario, ist kein KeyError."""
    lst = _fix_list(tmp_path / "l.json", [{"file": "a.py", "line": 3, "failure_scenario": "f"}])
    code, err = _fix_main(lst, tmp_path / "tasks", capsys)
    assert code == 0, err
    assert _criteria((tmp_path / "tasks" / "fix-task.md").read_text(encoding="utf-8")) == (
        "- Jetzt beheben — Fund F1 (a.py:3): roter Test, dann behoben — vom Nutzer freigegeben\n  f")


def test_final_b_f2_brackets_in_path_are_a_file(tmp_path, capsys):
    """F2: `[` und `]` sind Teil echter Dateinamen; `*` und `?` bleiben Muster und werden abgewiesen."""
    findings = _dr_write(tmp_path / "findings.json", [
        {"file": "app/[id]/page.tsx", "line": 3, "summary": "S", "failure_scenario": None, "sources": []}])
    code, err = _fix_main(findings, tmp_path / "tasks", capsys)
    assert code == 0, err
    block = ptt.parse_task_machine_block((tmp_path / "tasks" / "fix-task.md").read_text(encoding="utf-8"))
    assert block["allowlist"] == ["app/[id]/page.tsx"]
    for bad in ("app/*/page.tsx", "app/pa?e.tsx"):
        lst = _fix_list(tmp_path / "bad.json", [{"file": bad, "line": 1, "summary": "S"}])
        code, err = _fix_main(lst, tmp_path / "t2", capsys)
        assert code == 1 and "Glob-Zeichen" in err, (bad, err)


def test_final_b_f3_absolute_path_inside_repo_becomes_relative(tmp_path, monkeypatch, capsys):
    """F3: ein absoluter Pfad im Repo (Wurzel: git toplevel vom cwd aus) wird relativ; außerhalb Exit 1."""
    repo = _fix_repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo / "sub")
    lst = _fix_list(tmp_path / "l.json", [{"file": str(repo / "src" / "a.py"), "line": 1, "summary": "S"}])
    code, err = _fix_main(lst, tmp_path / "tasks", capsys)
    assert code == 0, err
    block = ptt.parse_task_machine_block((tmp_path / "tasks" / "fix-task.md").read_text(encoding="utf-8"))
    assert block["allowlist"] == ["src/a.py"]
    row = _verdict("F1", str(repo / "src" / "b.py"), "bestätigt", [str(repo / "src" / "c.py")])
    code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [row]), tmp_path / "t2", capsys)
    assert code == 0, err
    block = ptt.parse_task_machine_block((tmp_path / "t2" / "fix-task.md").read_text(encoding="utf-8"))
    assert block["allowlist"] == ["src/b.py", "src/c.py"]
    for outside in (str(tmp_path / "other.py"), str(repo / ".." / "other.py")):
        lst = _fix_list(tmp_path / "out.json", [{"file": outside, "line": 1, "summary": "S"}])
        code, err = _fix_main(lst, tmp_path / "t3", capsys)
        assert code == 1 and err.startswith("fix-task: Fund 1: ") and "nicht im Repo" in err, (outside, err)
    assert not (tmp_path / "t3").exists()
    # Ohne Git-Repo gilt das Arbeitsverzeichnis als Wurzel.
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    lst = _fix_list(tmp_path / "p.json", [{"file": str(plain / "x.py"), "line": 1, "summary": "S"}])
    code, err = _fix_main(lst, tmp_path / "t4", capsys)
    assert code == 0, err
    assert ptt.parse_task_machine_block(
        (tmp_path / "t4" / "fix-task.md").read_text(encoding="utf-8"))["allowlist"] == ["x.py"]


def test_final_b_f4_free_text_lines_pass_unchanged_in_old_forms(tmp_path, capsys):
    """F4: Freitext in `lines`/`line` bleibt in verdicts.jsonl und der /code-review-Liste stehen wie früher;
    findings.json von merge ist schon normalisiert und bleibt streng."""
    row = _verdict("F1", "a.py", "bestätigt", lines="12, 14")
    code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [row]), tmp_path / "t1", capsys)
    assert code == 0, err
    assert "- Jetzt beheben — Fund F1 (a.py:12, 14): roter Test, dann behoben" in _criteria((tmp_path / "t1" / "fix-task.md").read_text(encoding="utf-8"))
    lst = _fix_list(tmp_path / "l.json", [{"file": "a.py", "line": "12, 14", "summary": "S"}])
    code, err = _fix_main(lst, tmp_path / "t2", capsys)
    assert code == 0, err
    assert "- Jetzt beheben — Fund F1 (a.py:12, 14): roter Test, dann behoben" in _criteria((tmp_path / "t2" / "fix-task.md").read_text(encoding="utf-8"))
    strict = _dr_write(tmp_path / "findings.json", [{"file": "a.py", "line": "12, 14", "summary": "S",
                                                      "failure_scenario": None, "sources": []}])
    code, err = _fix_main(strict, tmp_path / "t3", capsys)
    assert code == 1 and err.startswith("fix-task: Fund 1: line "), err


def test_final_b_f5_numeric_verdict_id(tmp_path, capsys):
    """F5: eine ganze Zahl als id steht im Kriterium wie früher; bool bleibt abgewiesen."""
    row = _verdict(1, "a.py", "bestätigt", lines=12)
    code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [row]), tmp_path / "t1", capsys)
    assert code == 0, err
    assert "Fund 1 (a.py:12): roter Test, dann behoben" in _criteria((tmp_path / "t1" / "fix-task.md").read_text(encoding="utf-8"))
    code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [_verdict(True, "a.py", "bestätigt")]),
                          tmp_path / "t2", capsys)
    assert code == 1 and err.startswith("fix-task: Zeile 1: id "), err


def test_final_b_f6_directory_check_against_repo_root(tmp_path, monkeypatch, capsys):
    """F6: Verzeichnis heißt Verzeichnis im Repo, nicht im cwd; Symlink und Submodul sind Einträge wie Dateien."""
    repo = _fix_repo(tmp_path / "repo")
    (repo / "sub" / "src" / "a.py").mkdir(parents=True)   # im cwd ein Ordner, im Repo nicht
    (repo / "realdir").mkdir()
    (repo / "link").symlink_to(repo / "realdir", target_is_directory=True)
    (repo / "mod").mkdir()
    (repo / "mod" / ".git").write_text("gitdir: ../.git/modules/mod\n", encoding="utf-8")
    monkeypatch.chdir(repo / "sub")
    lst = _fix_list(tmp_path / "l.json", [{"file": p, "line": 1, "summary": "S"} for p in ("src/a.py", "link", "mod")])
    code, err = _fix_main(lst, tmp_path / "t1", capsys)
    assert code == 0, err
    assert ptt.parse_task_machine_block(
        (tmp_path / "t1" / "fix-task.md").read_text(encoding="utf-8"))["allowlist"] == ["src/a.py", "link", "mod"]
    for bad in ("realdir", "sub", "sub/src/a.py"):
        lst = _fix_list(tmp_path / "bad.json", [{"file": bad, "line": 1, "summary": "S"}])
        code, err = _fix_main(lst, tmp_path / "t2", capsys)
        assert code == 1 and "ist ein Verzeichnis" in err, (bad, err)


def test_final_b_f7_meta_only_object_is_findings_json_without_findings(tmp_path, capsys):
    """F7: ein Objekt nur mit `_meta` ist ein findings.json ohne Funde, keine Verdikt-Zeile."""
    meta_only = tmp_path / "findings.json"
    meta_only.write_text(json.dumps({"_meta": {"skill": "deep-review"}}), encoding="utf-8")
    code, err = _fix_main(meta_only, tmp_path / "t1", capsys)
    assert code == 1 and "findings.json ohne Funde" in err, err
    assert not (tmp_path / "t1").exists()


def test_final_b_f8_line_suffix_in_file(tmp_path, monkeypatch, capsys):
    """F8: `file: "a.py:12"` mit leerer `line` und vorhandener `a.py` wird getrennt; sonst Exit 1 mit Grund."""
    repo = _fix_repo(tmp_path / "repo")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "b.py:3").write_text("x = 1\n", encoding="utf-8")   # ein Dateiname mit Doppelpunkt bleibt
    monkeypatch.chdir(repo)
    lst = _fix_list(tmp_path / "l.json", [{"file": "a.py:12", "line": None, "summary": "S"},
                                          {"file": "a.py:L3-L5", "line": "", "summary": "T"},
                                          {"file": "b.py:3", "line": 7, "summary": "U"}])
    code, err = _fix_main(lst, tmp_path / "t1", capsys)
    assert code == 0, err
    text = (tmp_path / "t1" / "fix-task.md").read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["allowlist"] == ["a.py", "b.py:3"]
    assert "(a.py:12)" in _criteria(text) and "(a.py:3-5)" in _criteria(text) and "(b.py:3:7)" in _criteria(text)
    row = _verdict("F1", "a.py:9", "bestätigt", lines=None)
    code, err = _fix_main(_write_rows(tmp_path / "v.jsonl", [row]), tmp_path / "t2", capsys)
    assert code == 0, err
    assert "(a.py:9)" in _criteria((tmp_path / "t2" / "fix-task.md").read_text(encoding="utf-8"))
    for item, reason in (({"file": "a.py:12", "line": 4, "summary": "S"}, "line"),
                         ({"file": "missing.py:12", "line": None, "summary": "S"}, "missing.py")):
        lst = _fix_list(tmp_path / "bad.json", [item])
        code, err = _fix_main(lst, tmp_path / "t3", capsys)
        assert code == 1 and err.startswith("fix-task: Fund 1: ") and "Zeilenangabe" in err and reason in err, err
    assert not (tmp_path / "t3").exists()


def test_final_b_f9_identical_sources_rendered_once(tmp_path):
    """F9: gleiche Quellen aus zwei Paketen nennen den Fehler im Kriterium einmal."""
    src = {"reused_from": None, "line": 3, "summary": "s", "failure_scenario": "f"}
    findings = _dr_write(tmp_path / "findings.json", [
        {"file": "a.py", "line": 3, "summary": "s", "failure_scenario": "f", "packets": ["p1", "p2"],
         "reused_from": None, "sources": [{"packet": "p1", **src}, {"packet": "p2", **src}]}])
    criteria = _criteria(_fix_all(findings, tmp_path / "tasks").read_text(encoding="utf-8"))
    assert criteria == "- Jetzt beheben — Fund F1 (a.py:3): roter Test, dann behoben — vom Nutzer freigegeben\n  - 3: s; f"


def test_final2_b_f1_added_lines_ignore_diff_inter_hunk_context(tmp_path):
    """F1 (Runde 2): `diff.interHunkContext` verschmilzt -U0-Hunks mit Kontextzeilen; DIFF_ARGS
    setzt `--inter-hunk-context=0`, sonst zählt `_added_lines` falsch und nimmt `+++ ` mit."""
    wt, _ = _hint_repo(tmp_path)
    (wt / "a.txt").write_text("".join(f"a{n}\n" for n in range(1, 11)), encoding="utf-8")
    (wt / "b.txt").write_text("b1\nb2\nb3\nb4\n", encoding="utf-8")
    git(wt, "add", "-A")
    git(wt, "commit", "--quiet", "-m", "inhalt")
    base = _rev(wt)
    git(wt, "config", "diff.interHunkContext", "10")
    lines = [f"a{n}\n" for n in range(1, 11)]
    lines[4], lines[8] = "neu5\n", "neu9\n"
    (wt / "a.txt").write_text("".join(lines), encoding="utf-8")
    (wt / "b.txt").write_text("b1\nb2\nprint(3)\nb4\n", encoding="utf-8")
    git(wt, "commit", "--quiet", "-am", "Task")
    diff = ptt._git(wt, *ptt.DIFF_ARGS, f"{base}...HEAD")
    assert ptt._added_lines(diff) == [("a.txt", 5, "neu5"), ("a.txt", 9, "neu9"), ("b.txt", 3, "print(3)")]
    hints = [(h["path"], h["line"]) for h in ptt.collect_hints(wt, base) if h["kind"] == "debug-ausgabe"]
    assert hints == [("b.txt", 3)]


def test_final2_b_f2_meta_only_object_of_other_skill_is_verdicts_without_findings(tmp_path, capsys):
    """F2 (Runde 2): nur `_meta` mit `skill` subagent-dev ist verdicts.jsonl ohne Funde, nicht
    „kein findings.json von deep-review“; mit `skill` deep-review bleibt es findings.json ohne Funde."""
    meta_only = tmp_path / "v.jsonl"
    meta_only.write_text(json.dumps({"_meta": {"skill": "subagent-dev", "schema": 1}}) + "\n", encoding="utf-8")
    code, err = _fix_main(meta_only, tmp_path / "t1", capsys)
    assert code == 1 and "keine Funde mit Status bestätigt/plausibel" in err, err
    assert "deep-review" not in err, err
    dr = tmp_path / "findings.json"
    dr.write_text(json.dumps({"_meta": {"skill": "deep-review"}}), encoding="utf-8")
    code, err = _fix_main(dr, tmp_path / "t2", capsys)
    assert code == 1 and "findings.json ohne Funde" in err, err
    assert not (tmp_path / "t1").exists() and not (tmp_path / "t2").exists()


def test_b_fix_task_skips_refuted(tmp_path):
    """Spec 28 Schritt 6: `widerlegt` fällt weg; `bestätigt`, `unklar` und Funde ohne Urteil
    bleiben (mit ihrer Nummer in findings.json); die Task-Datei nennt die Zahl der weggelassenen."""
    def finding(line, summary, verdict=None):
        item = {"file": "src/a.py", "line": line, "summary": summary, "failure_scenario": "s",
                "packets": ["p1"], "reused_from": None, "sources": []}
        if verdict:
            item["verdict"] = verdict
        return item
    findings = _dr_write(tmp_path / "findings.json", [
        finding(1, "eins", "widerlegt"), finding(2, "zwei", "bestätigt"),
        finding(3, "drei", "unklar"), finding(4, "vier"), finding(5, "fünf", "widerlegt")])
    text = _fix_all(findings, tmp_path / "tasks").read_text(encoding="utf-8")
    criteria = _criteria(text)
    assert "Fund F2 (src/a.py:2)" in criteria and "Fund F3 (src/a.py:3)" in criteria
    assert "Fund F4 (src/a.py:4)" in criteria
    assert "eins" not in criteria and "fünf" not in criteria and "F1" not in criteria
    assert "Weggelassen: 2 widerlegte Funde" in text
    assert ptt.FIX_STATUSES == ("bestätigt", "plausibel")
    # Ohne widerlegte Funde keine Zeile; sind alle widerlegt, gibt es nichts zu beheben.
    clean = _dr_write(tmp_path / "clean.json", [finding(1, "eins")])
    assert "Weggelassen" not in _fix_all(
        clean, tmp_path / "t2").read_text(encoding="utf-8")
    refuted = _dr_write(tmp_path / "refuted.json", [finding(1, "eins", "widerlegt")])
    try:
        _fix_all(refuted, tmp_path / "t3")
    except ptt.PlanParseError as exc:
        assert "widerlegt" in str(exc)
    else:
        raise AssertionError("alle Funde widerlegt: keine Task-Datei erwartet")
    assert not (tmp_path / "t3").exists()


# --------------------------------------------------------------------------
# Spec 28 (decide), Ablauf 5: fester Satz für Subagenten unter Nicht-Ziele
# --------------------------------------------------------------------------

# Wörtlich aus Spec 28, Ablauf 5 (Tasks von subagent-dev) — hier ausgeschrieben, nicht aus
# dem Skript gelesen, damit eine Umformulierung im Skript den Test rot macht.
TASK_SUBAGENT_SENTENCE = (
    "Eigene Fragen mit zwei Lesarten und teuer umkehrbare Schritte, die nicht in dieser Task "
    "stehen, entscheidest und trägst du nicht selbst ein; nenn sie in deinem Bericht mit Frage, "
    "Optionen, Folgen und Empfehlung. Der Hauptagent ordnet sie ein."
)


def test_task_file_subagent_sentence(tmp_path):
    """`generate` schreibt den Satz wörtlich unter Nicht-Ziele jeder Task-Datei, ohne decide
    zu nennen (subagent-dev läuft auch ohne decide); `verify` liest die Datei danach
    unverändert, der JSON-Block bleibt parsbar."""
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(SAMPLE_PLAN, encoding="utf-8")
    out_dir = tmp_path / "out"
    assert ptt.main(["generate", str(plan_path), "--out-dir", str(out_dir)]) == 0
    task_files = sorted(out_dir.glob("task-*.md"))
    assert len(task_files) == 4
    for task_file in task_files:
        text = task_file.read_text(encoding="utf-8")
        non_goals = text.split("## Nicht-Ziele\n", 1)[1].split("```json", 1)[0]
        assert TASK_SUBAGENT_SENTENCE in non_goals, task_file.name
        assert "decide" not in non_goals
        assert ptt.parse_task_machine_block(text)["task_id"] in {1, 2, 3, 4}

    worktree = tmp_path / "wt"
    worktree.mkdir()
    git(worktree, "init", "--quiet", "--initial-branch=main")
    git(worktree, "config", "user.email", "t@example.invalid")
    git(worktree, "config", "user.name", "Test")
    (worktree / "src").mkdir()
    (worktree / "src" / "parser.py").write_text("def parse(line):\n    return {}\n", encoding="utf-8")
    (worktree / "tests").mkdir()
    (worktree / "tests" / "test_parser.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    git(worktree, "add", "-A")
    git(worktree, "commit", "--quiet", "-m", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=worktree, capture_output=True, text=True,
                          check=True).stdout.strip()
    task_file = out_dir / "task-1-parser.md"
    before = task_file.read_bytes()
    assert ptt.main(["verify", "--task-file", str(task_file), "--worktree", str(worktree), "--base", base]) == 0
    assert task_file.read_bytes() == before


# --------------------------------------------------------------------------
# Spec 30, Teil A und B: Global Constraints, Name, Effort, Modulschnitt im Parser
# --------------------------------------------------------------------------

WORK_PLAN_LAYOUT = """<!-- skill: work-plan | schema: 2 | generated: von Hand -->

# Kapazität Plan

## Global Constraints

- Fehler als Ausnahme, nie als Rückgabewert.

### Task 1: Parser für Sessions

**Name:** T1-Parser
**Modell:** opus
**Effort:** high

**Files:**
- Create: `src/capacity.py`
- Test: `tests/test_capacity.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `fn:free_slots(sessions)`

- [ ] **Step 1: Test schreiben**

### Task 2: Log schreiben

**Files:**
- Modify: `docs/log.md`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: (nichts Neues)

- [ ] **Step 1: Schreiben**
"""

MODULE_TABLE = """## Modulschnitt

| Modul | Zuständigkeit | Verboten | Schnittstelle | Abhängigkeiten |
| --- | --- | --- | --- | --- |
| `src/capacity.py` | rechnet freie Plätze je Session | kein SQL | `fn:free_slots(sessions)` | `src/models.py` |
| `src/` | Fachlogik | kein HTTP | | |
| `src/store/` | Zugriff auf die Datenbank | keine Fachregel | `fn:load(key)` | |

"""


def test_constraints_end_before_the_first_task():
    doc = ptt.parse_plan(WORK_PLAN_LAYOUT)
    assert doc.global_constraints == "- Fehler als Ausnahme, nie als Rückgabewert."


def test_constraints_end_still_at_the_next_section():
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    assert "Modulschnitt" not in ptt.parse_plan(plan).global_constraints


def test_task_name_from_the_plan_and_derived():
    first, second = ptt.parse_plan(WORK_PLAN_LAYOUT).tasks
    assert first.name == "T1-Parser" and ptt.task_name(first) == "T1-Parser"
    assert second.name is None and ptt.task_name(second) == "T2-Log"


def test_task_name_derived_skips_punctuation():
    plan = WORK_PLAN_LAYOUT.replace("### Task 2: Log schreiben", "### Task 2: `plan_to_tasks`: Lint")
    assert ptt.task_name(ptt.parse_plan(plan).tasks[1]) == "T2-plan"


def test_effort_from_the_plan_and_missing():
    first, second = ptt.parse_plan(WORK_PLAN_LAYOUT).tasks
    assert first.effort == "high" and ptt.task_effort(first) == "high"
    assert second.effort is None and ptt.task_effort(second) is None
    assert first.model_line == "opus"


def test_effort_outside_the_list_is_kept_raw_but_not_used():
    plan = WORK_PLAN_LAYOUT.replace("**Effort:** high", "**Effort:** riesig")
    task = ptt.parse_plan(plan).tasks[0]
    assert task.effort == "riesig" and ptt.task_effort(task) is None
    assert ptt.EFFORTS == ("low", "medium", "high", "xhigh", "max")


def test_effort_line_inside_a_step_does_not_count():
    plan = WORK_PLAN_LAYOUT.replace("- [ ] **Step 1: Schreiben**", "- [ ] **Step 1: Schreiben**\n**Effort:** max\n**Name:** T9-Falsch")
    task = ptt.parse_plan(plan).tasks[1]
    assert task.effort is None and task.name is None


def test_modulschnitt_rows_are_parsed():
    modules = ptt.parse_modulschnitt(MODULE_TABLE)
    assert [m.path for m in modules] == ["src/capacity.py", "src/", "src/store/"]
    first = modules[0]
    assert first.responsibility == "rechnet freie Plätze je Session" and first.forbidden == "kein SQL"
    assert first.interface == "`fn:free_slots(sessions)`" and first.dependencies == "`src/models.py`"
    assert modules[1].interface == "" and modules[1].dependencies == ""


def test_modulschnitt_missing_is_an_empty_list():
    assert ptt.parse_modulschnitt(WORK_PLAN_LAYOUT) == []
    assert ptt.parse_plan(WORK_PLAN_LAYOUT).modules == []


def test_modulschnitt_reaches_the_plan_doc():
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    doc = ptt.parse_plan(plan)
    assert len(doc.modules) == 3 and len(doc.tasks) == 2


def test_modulschnitt_file_belongs_to_the_longest_matching_module():
    modules = ptt.parse_modulschnitt(MODULE_TABLE)
    assert ptt.module_for("src/capacity.py", modules).path == "src/capacity.py"
    assert ptt.module_for("src/store/db.py", modules).path == "src/store/"
    assert ptt.module_for("src\Other.py", modules).path == "src/"
    assert ptt.module_for("srcx/a.py", modules) is None
    assert ptt.module_for("tests/test_capacity.py", modules) is None


# --------------------------------------------------------------------------
# Spec 30, Teil A: Regelblock, Modulschnitt, Name und Effort in Task-Datei und gate.json
# --------------------------------------------------------------------------


def _fake_rules_script(tmp_path, body):
    script = tmp_path / "fake-code-standards" / "scripts" / "check_conventions.py"
    script.parent.mkdir(parents=True)
    script.write_text(body, encoding="utf-8")
    return script


def test_rules_block_consumes_parser_helpers_as_generate_does():
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    doc = ptt.parse_plan(plan)
    assert ptt.task_name(doc.tasks[0]) == "T1-Parser"
    assert [m.path for m in ptt.parse_modulschnitt(plan)][0] == "src/capacity.py"


def test_rules_block_without_code_file_is_none(tmp_path):
    text, state = ptt.rules_block(["docs/a.md", "Makefile", "data/x.json"], tmp_path / "rules.md")
    assert state == "none" and text == "keine — keine Code-Datei in der Allowlist"
    assert not (tmp_path / "rules.md").exists()


def test_rules_block_ok_carries_rule_lines_verbatim(tmp_path):
    text, state = ptt.rules_block(["src/a.py", "README.md"], tmp_path / "rules.md")
    assert state == "ok"
    assert "#### core" in text and "#### python" in text
    assert "<!--" not in text and "\n## " not in text and not text.startswith("## ")
    written = (tmp_path / "rules.md").read_text(encoding="utf-8")
    rule_lines = [line for line in written.splitlines() if line.startswith("- **")]
    assert rule_lines and all(line in text.splitlines() for line in rule_lines)
    assert any(line.startswith("- **ERR-01**") for line in rule_lines)
    assert "ohne Sprachregeln" not in text


def test_rules_block_partial_names_files_without_language_rules(tmp_path):
    text, state = ptt.rules_block(["src/a.py", "tool.xyz"], tmp_path / "rules.md")
    assert state == "partial"
    assert text.rstrip().splitlines()[-1] == "ohne Sprachregeln: tool.xyz"
    assert "#### python" in text


def test_rules_block_missing_code_standards_says_unchecked(tmp_path, monkeypatch):
    monkeypatch.setattr(ptt, "CODE_STANDARDS_SCRIPT", tmp_path / "gibt-es-nicht" / "check_conventions.py")
    text, state = ptt.rules_block(["src/a.py"], tmp_path / "rules.md")
    assert (text, state) == ("ungeprüft — code-standards fehlt", "missing")


def test_rules_block_error_carries_stderr(tmp_path, monkeypatch):
    script = _fake_rules_script(tmp_path, "import sys\nsys.stderr.write('Fehler: kaputt\\n')\nsys.exit(2)\n")
    monkeypatch.setattr(ptt, "CODE_STANDARDS_SCRIPT", script)
    text, state = ptt.rules_block(["src/a.py"], tmp_path / "rules.md")
    assert state == "error" and text == "ungeprüft — code-standards: Fehler: kaputt"


def test_non_code_suffixes_follow_the_spec():
    assert set(ptt.NON_CODE_SUFFIXES) == {".md", ".rst", ".txt", ".csv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ""}
    assert ptt.is_code_file("src/a.py") and ptt.is_code_file("web/page.html") and ptt.is_code_file("db/x.sql")
    assert not ptt.is_code_file("README.MD") and not ptt.is_code_file("Makefile")


def _generated(tmp_path, plan):
    out_dir = tmp_path / "tasks"
    doc = ptt.parse_plan(plan)
    result = ptt.write_tasks(doc, "plan.md", out_dir)
    gate = json.loads((out_dir / "gate.json").read_text(encoding="utf-8"))
    files = {tid: path.read_text(encoding="utf-8") for tid, path in result["task_files"].items()}
    return result, gate, files, out_dir


def test_rules_block_in_task_file_has_three_parts_in_order(tmp_path):
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    result, gate, files, out_dir = _generated(tmp_path, plan)
    code_task = files[1]
    constraints = code_task.split("## Global Constraints\n", 1)[1].split("\n## Nicht-Ziele", 1)[0]
    plan_text = constraints.index("- Fehler als Ausnahme, nie als Rückgabewert.")
    cut = constraints.index("### Modulschnitt")
    rules = constraints.index("### Code-Regeln")
    assert plan_text < cut < rules
    module_lines = constraints[cut:rules]
    assert "`src/capacity.py`" in module_lines and "kein SQL" in module_lines and "rechnet freie Plätze" in module_lines
    assert "`src/`" in module_lines and "src/store/" not in module_lines
    assert "#### python" in constraints[rules:] and "**ERR-01**" in constraints[rules:]
    assert (out_dir / "rules-task-1.md").is_file() and not (out_dir / "rules-task-2.md").exists()
    assert result["rules"] == {1: "ok", 2: "none"}


def test_rules_block_doc_task_gets_no_rules_and_no_cut(tmp_path):
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    _, _, files, _ = _generated(tmp_path, plan)
    assert "keine — keine Code-Datei in der Allowlist" in files[2]
    assert "### Modulschnitt" not in files[2] and "**ERR-01**" not in files[2]


def test_rules_block_keeps_seven_sections_and_the_file_name(tmp_path):
    result, _, files, _ = _generated(tmp_path, WORK_PLAN_LAYOUT)
    sections = [line for line in files[1].splitlines() if line.startswith("## ")]
    assert sections == ["## Ziel", "## Datei-Allowlist", "## Interfaces", "## Modell und Abnehmer",
                        "## Akzeptanzkriterien", "## Global Constraints", "## Nicht-Ziele"]
    assert result["task_files"][1].name == "task-1-parser-fuer-sessions.md" or result["task_files"][1].name.startswith("task-1-")
    assert "### Modulschnitt" not in files[1]


def test_gate_name_effort_and_rules_stand_behind_consumers(tmp_path):
    _, gate, files, out_dir = _generated(tmp_path, WORK_PLAN_LAYOUT)
    first, second = gate["tasks"]
    assert list(first)[-4:] == ["consumers", "name", "effort", "rules"]
    assert (first["name"], first["effort"], first["rules"]) == ("T1-Parser", "high", "ok")
    assert (second["name"], second["effort"], second["rules"]) == ("T2-Log", None, "none")
    raw = (out_dir / "gate.json").read_text(encoding="utf-8")
    assert re.search(r'"model": "opus",\s*"model_reason": "Plan"', raw)
    block = ptt.parse_task_machine_block(files[1])
    assert (block["name"], block["effort"], block["rules"]) == ("T1-Parser", "high", "ok")
    assert list(block)[:6] == ["task_id", "plan", "allowlist", "produces", "model", "consumers"]
    assert "- Name: `T1-Parser`" in files[1] and "- Effort: `high`" in files[1]
    assert "- Effort: keiner" in files[2]


def test_gate_name_filter_keeps_the_module_cut(tmp_path):
    plan = WORK_PLAN_LAYOUT.replace("### Task 1:", MODULE_TABLE + "### Task 1:")
    out_dir = tmp_path / "tasks"
    result = ptt.write_tasks(ptt.parse_plan(plan), "plan.md", out_dir, only={1})
    assert "### Modulschnitt" in result["task_files"][1].read_text(encoding="utf-8")


def test_rules_block_generate_names_the_state_and_exits_zero_when_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ptt, "CODE_STANDARDS_SCRIPT", tmp_path / "gibt-es-nicht" / "check_conventions.py")
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(WORK_PLAN_LAYOUT, encoding="utf-8")
    code = ptt.main(["generate", str(plan_path), "--out-dir", str(tmp_path / "tasks")])
    out = capsys.readouterr().out
    assert code == 0
    assert "Code-Regeln: missing" in out and "Code-Regeln: none" in out
    task_file = next((tmp_path / "tasks").glob("task-1-*.md")).read_text(encoding="utf-8")
    assert "ungeprüft — code-standards fehlt" in task_file
    assert re.search(r'"rules":\s*"missing"', (tmp_path / "tasks" / "gate.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Spec 30, Teil B: Lint-Regeln für Pläne im Schema 2
# --------------------------------------------------------------------------


def _schema2_task(number, files, name=None, effort=None, title=None):
    head = "".join(f"**{label}:** {value}\n" for label, value in (("Name", name), ("Effort", effort)) if value)
    lines = "\n".join(f"- {verb}: `{path}`" for verb, path in files)
    return (f"### Task {number}: {title or f'Schritt{number} bauen'}\n\n{head}\n**Files:**\n{lines}\n\n"
            "**Interfaces:**\n- Consumes: (nichts Neues)\n- Produces: (nichts Neues)\n\n"
            "- [ ] **Step 1: Schreiben**\n\n")


def _schema2_plan(tasks, constraints="- Fehler als Ausnahme.\n", modules="", schema=2, header=True):
    head = f"<!-- skill: work-plan | schema: {schema} | generated: von Hand -->\n\n" if header else ""
    section = f"## Global Constraints\n\n{constraints}\n" if constraints is not None else ""
    verify = ("### Task 99: Verifikation\n\n**Files:**\n- Modify: `docs/log.md`\n\n**Interfaces:**\n"
              "- Consumes: (nichts Neues)\n- Produces: (nichts Neues)\n\n- [ ] **Step 1: Prüfbefehl** — `pytest`.\n")
    return f"{head}# Plan\n\n**Goal:** Ziel.\n\n**Auftrag:** bauen.\n\n{section}{modules}{''.join(tasks)}{verify}"


def _schema2_messages(plan):
    return [f.render() for f in ptt.lint_plan(plan)]


HOTSPOT_TASKS = [
    _schema2_task(1, [("Create", "src/manager.py"), ("Test", "tests/test_manager.py")]),
    _schema2_task(2, [("Modify", "src/manager.py"), ("Modify", "tests/test_manager.py")]),
    _schema2_task(3, [("Modify", "src/manager.py"), ("Modify", "tests/test_manager.py")]),
]
MANAGER_ROW = ("## Modulschnitt\n\n| Modul | Zuständigkeit | Verboten | Schnittstelle | Abhängigkeiten |\n"
               "| --- | --- | --- | --- | --- |\n| `src/manager.py` | verteilt Sessions | kein SQL | | |\n\n")


def test_schema2_consumes_parse_modulschnitt_on_two_modules():
    table = MANAGER_ROW + "| `src/store.py` | speichert | keine Fachregel | | |\n"
    assert [m.path for m in ptt.parse_modulschnitt(table)] == ["src/manager.py", "src/store.py"]
    assert ptt.HOTSPOT_MIN_TASKS == 3 and ".md" in ptt.NON_CODE_SUFFIXES and "max" in ptt.EFFORTS


def test_schema2_clean_plan_has_no_finding():
    plan = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")], name="T1-Parser", effort="high")])
    assert _schema2_messages(plan) == []


def test_schema2_global_constraints_missing_or_empty():
    task = [_schema2_task(1, [("Create", "src/a.py")])]
    assert any("Global Constraints" in m and "fehlt" in m for m in _schema2_messages(_schema2_plan(task, constraints=None)))
    assert any("Global Constraints" in m and "leer" in m for m in _schema2_messages(_schema2_plan(task, constraints="")))


def test_schema2_hotspot_without_cut_or_reason_is_reported():
    messages = _schema2_messages(_schema2_plan(HOTSPOT_TASKS))
    hotspot = [m for m in messages if m.startswith("Plan: Hotspot")]
    assert len(hotspot) == 1 and "src/manager.py" in hotspot[0] and "3 Tasks" in hotspot[0]
    assert not any("tests/test_manager.py" in m for m in messages)


def test_schema2_hotspot_needs_three_tasks():
    assert not any("Hotspot" in m for m in _schema2_messages(_schema2_plan(HOTSPOT_TASKS[:2])))


def test_schema2_hotspot_is_quiet_with_module_row_or_reason_line():
    assert not any("Hotspot" in m for m in _schema2_messages(_schema2_plan(HOTSPOT_TASKS, modules=MANAGER_ROW)))
    reason = "- Fehler als Ausnahme.\n- Hotspot: `src/manager.py` — einziger Einstieg, wird in Task 3 geteilt\n"
    assert not any("Hotspot" in m for m in _schema2_messages(_schema2_plan(HOTSPOT_TASKS, constraints=reason)))
    bare = "- Hotspot: `src/manager.py`\n"
    assert any("Hotspot" in m for m in _schema2_messages(_schema2_plan(HOTSPOT_TASKS, constraints=bare)))


def test_schema2_hotspot_ignores_docs_and_test_lines():
    tasks = [_schema2_task(n, [("Modify", "docs/notes.md"), ("Test", "src/checks.py")]) for n in (1, 2, 3)]
    assert not any("Hotspot" in m for m in _schema2_messages(_schema2_plan(tasks)))


def test_schema2_folder_is_no_hotspot_and_no_new_code_file():
    tasks = [_schema2_task(n, [("Modify", "docs/guides/"), ("Create", f"src/pkg{n}/")]) for n in (1, 2, 3)]
    messages = _schema2_messages(_schema2_plan(tasks))
    assert not any("Hotspot" in m or "Modulschnitt" in m for m in messages), messages


def test_schema2_modulschnitt_missing_with_two_new_code_files():
    tasks = [_schema2_task(1, [("Create", "src/a.py"), ("Create", "src/b.py"), ("Create", "tests/test_a.py")])]
    messages = _schema2_messages(_schema2_plan(tasks))
    assert any(m.startswith("Plan: Modulschnitt fehlt") and "src/a.py" in m and "src/b.py" in m for m in messages)
    one = [_schema2_task(1, [("Create", "src/a.py"), ("Create", "tests/test_a.py"), ("Create", "docs/a.md"), ("Modify", "src/c.py")])]
    assert not any("Modulschnitt" in m for m in _schema2_messages(_schema2_plan(one)))


def test_schema2_modulschnitt_incomplete_row_and_unassigned_file():
    rows = ("## Modulschnitt\n\n| Modul | Zuständigkeit | Verboten |\n| --- | --- | --- |\n"
            "| `src/a.py` | rechnet | |\n| `src/b.py` | | kein SQL |\n\n")
    tasks = [_schema2_task(1, [("Create", "src/a.py"), ("Create", "src/b.py"), ("Modify", "src/c.py"), ("Modify", "tests/test_c.py")])]
    messages = _schema2_messages(_schema2_plan(tasks, modules=rows))
    assert any("Modulschnitt unvollständig" in m and "src/a.py" in m and "Verbotenes" in m for m in messages)
    assert any("Modulschnitt unvollständig" in m and "src/b.py" in m and "Zuständigkeit" in m for m in messages)
    assert any("Modulschnitt unvollständig" in m and "src/c.py" in m and "keinem Modul" in m for m in messages)
    assert not any("tests/test_c.py" in m for m in messages)


def test_schema2_name_must_match_task_id_and_be_unique():
    wrong = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")], name="T2-Parser")])
    assert any(m.startswith("Task 1: **Name:**") for m in _schema2_messages(wrong))
    shape = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")], name="Parser bauen")])
    assert any(m.startswith("Task 1: **Name:**") for m in _schema2_messages(shape))
    twice = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")], name="T1-Parser"),
                           _schema2_task(2, [("Modify", "src/a.py")], name="T1-Parser")])
    assert any("T1-Parser" in m and "doppelt" in m for m in _schema2_messages(twice))


def test_schema2_effort_outside_the_list_is_reported():
    plan = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")], effort="riesig")])
    assert any(m.startswith("Task 1: **Effort:**") and "riesig" in m for m in _schema2_messages(plan))


def test_schema2_rules_stay_silent_for_schema_one_and_without_header():
    tasks = HOTSPOT_TASKS + [_schema2_task(4, [("Create", "src/x.py"), ("Create", "src/y.py")], name="Falsch", effort="riesig")]
    for plan in (_schema2_plan(tasks, constraints=None, schema=1), _schema2_plan(tasks, constraints=None, header=False)):
        messages = _schema2_messages(plan)
        for word in ("Hotspot", "Modulschnitt", "Global Constraints", "**Name:**", "**Effort:**"):
            assert not any(word in m for m in messages), (word, messages)


def test_schema2_lint_json_carries_the_hotspot_message(tmp_path):
    plan_path = tmp_path / "plan.md"
    plan_path.write_text(_schema2_plan(HOTSPOT_TASKS), encoding="utf-8")
    out = tmp_path / "lint.json"
    assert ptt.main(["lint", str(plan_path), "--out", str(out)]) == 1
    assert re.search(r'"message":\s*"Hotspot[^"]*src/manager\.py', out.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Spec 30, Teil C: escalate und der feste Name der Fix-Task
# --------------------------------------------------------------------------


def _escalation_setup(tmp_path):
    out_dir = tmp_path / "tasks"
    doc = ptt.parse_plan(WORK_PLAN_LAYOUT)
    assert ptt.task_name(doc.tasks[1]) == "T2-Log"
    result = ptt.write_tasks(doc, "plan.md", out_dir)
    return out_dir, result["task_files"]


def test_escalate_raises_the_model_in_gate_and_task_file(tmp_path):
    out_dir, files = _escalation_setup(tmp_path)
    assert ptt.escalate_task(out_dir, 2) == ("sonnet", "opus")
    gate = json.loads((out_dir / "gate.json").read_text(encoding="utf-8"))
    second = gate["tasks"][1]
    assert (second["model"], second["model_reason"]) == ("opus", "Eskalation nach sonnet")
    assert list(second)[-4:] == ["consumers", "name", "effort", "rules"]
    text = files[2].read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["model"] == "opus"
    assert "- Modell: `opus` — Eskalation nach sonnet" in text and "- Modell: `sonnet`" not in text
    assert gate["tasks"][0]["model"] == "opus" and gate["tasks"][0]["model_reason"] == "Plan"


def test_escalate_at_the_highest_model_changes_nothing(tmp_path, capsys):
    out_dir, files = _escalation_setup(tmp_path)
    before = (out_dir / "gate.json").read_bytes(), files[1].read_bytes()
    assert ptt.main(["escalate", "--task", "1", "--out-dir", str(out_dir)]) == 1
    assert "höchste" in capsys.readouterr().err
    assert ((out_dir / "gate.json").read_bytes(), files[1].read_bytes()) == before


def test_escalate_unknown_task_and_missing_gate_exit_one(tmp_path, capsys):
    out_dir, _ = _escalation_setup(tmp_path)
    assert ptt.main(["escalate", "--task", "9", "--out-dir", str(out_dir)]) == 1
    assert "Task 9" in capsys.readouterr().err
    assert ptt.main(["escalate", "--task", "1", "--out-dir", str(tmp_path / "leer")]) == 1
    assert "generate" in capsys.readouterr().err


def test_escalate_with_a_json_fence_in_a_step(tmp_path):
    fenced = WORK_PLAN_LAYOUT.replace(
        "- [ ] **Step 1: Schreiben**\n",
        "- [ ] **Step 1: Schreiben**\n\n  ```json\n  {\"ok\": true}\n  ```\n")
    out_dir = tmp_path / "tasks"
    result = ptt.write_tasks(ptt.parse_plan(fenced), "plan.md", out_dir)
    text = result["task_files"][2].read_text(encoding="utf-8")
    assert "  ```json" in text and ptt.parse_task_machine_block(text)["task_id"] == 2
    assert ptt.escalate_task(out_dir, 2) == ("sonnet", "opus")
    assert ptt.parse_task_machine_block(result["task_files"][2].read_text(encoding="utf-8"))["model"] == "opus"


@pytest.mark.parametrize("closing", ["````", "```  ", "```\t"])
def test_machine_block_closing_fence_may_be_longer_or_carry_trailing_blanks(closing):
    text = f"# Task 1: X\n\n```json\n{{\"task_id\": 1}}\n{closing}\n"
    assert ptt.parse_task_machine_block(text) == {"task_id": 1}


def test_escalate_after_a_renamed_task_uses_the_file_of_the_current_title(tmp_path):
    out_dir = tmp_path / "tasks"
    ptt.write_tasks(ptt.parse_plan(WORK_PLAN_LAYOUT), "plan.md", out_dir)
    renamed = ptt.write_tasks(ptt.parse_plan(WORK_PLAN_LAYOUT.replace("### Task 2: Log schreiben", "### Task 2: Protokoll")),
                              "plan.md", out_dir)
    assert len(list(out_dir.glob("task-2-*.md"))) == 2
    assert ptt.escalate_task(out_dir, 2) == ("sonnet", "opus")
    assert ptt.parse_task_machine_block(renamed["task_files"][2].read_text(encoding="utf-8"))["model"] == "opus"


def test_escalate_cli_reports_old_and_new_model(tmp_path, capsys):
    out_dir, _ = _escalation_setup(tmp_path)
    assert ptt.main(["escalate", "--task", "2", "--out-dir", str(out_dir)]) == 0
    assert "sonnet → opus" in capsys.readouterr().out


def test_fix_name_is_fixed_in_the_machine_block(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    findings = tmp_path / "liste.json"
    findings.write_text(json.dumps([{"file": "src/a.py", "line": 3, "summary": "Fehler", "failure_scenario": "Ablauf"}]),
                        encoding="utf-8")
    target = ptt.fix_task_from_verdicts(findings, tmp_path / "tasks", accept=[1])
    block = ptt.parse_task_machine_block(target.read_text(encoding="utf-8"))
    assert block["name"] == "Fix-Funde" == ptt.FIX_NAME
    assert block["model"] in ptt.MODELS and "effort" in block and block["effort"] is None


# --------------------------------------------------------------------------
# Spec 30, Teil D: fix-task ordnet über triage.py ein; quality_due am Prüfpunkt
# --------------------------------------------------------------------------

triage_mod = load_script("skills/subagent-dev/scripts/triage.py")


def _fix_all(verdicts, out_dir):
    """`fix-task` mit jedem Fund freigegeben: für Tests, die Format und Allowlist prüfen,
    nicht die Einordnung. Funde ohne die Felder gehen sonst an den Nutzer (Regel 11)."""
    numbers = [n for n, _, finding in ptt.triage_numbers(verdicts) if finding is not None]
    return ptt.fix_task_from_verdicts(verdicts, out_dir, accept=numbers)


def _fix_cli(verdicts, out_dir):
    """`fix-task` über die Kommandozeile mit jedem Fund freigegeben (siehe `_fix_all`). Lässt
    sich die Datei nicht lesen, läuft der Aufruf ohne `--accept` und meldet den Fehler selbst."""
    try:
        numbers = [n for n, _, finding in ptt.triage_numbers(verdicts) if finding is not None]
    except Exception:
        numbers = []
    accept = ["--accept", ",".join(map(str, numbers))] if numbers else []
    return ptt.main(["fix-task", "--verdicts", str(verdicts), "--out-dir", str(out_dir), *accept])


def _triage_finding(n, **fields):
    base = {"file": f"src/m{n}.py", "line": n, "summary": f"Fund {n}", "failure_scenario": f"Ablauf {n}",
            "kind": "fehler", "spec_gap": False, "origin": "diff", "severe": False,
            "id": f"01JE{n:022d}", "fingerprint": f"fehler|src/m{n}.py|f{n}", "evidence_level": "B",
            "verdict": "bestätigt"}
    base.update(fields)
    return base


SEVEN_FINDINGS = [
    _triage_finding(1, kind="stil"),
    _triage_finding(2, kind="regelverstoss", rule="ERR-01"),
    _triage_finding(3, spec_gap=True),
    _triage_finding(4, kind="struktur", rule="MOD-03"),
    _triage_finding(5),
    _triage_finding(6, verdict="unklar", evidence_level="C"),
    _triage_finding(7, verdict="widerlegt", verdict_evidence="läuft nie so", evidence_level="C"),
]


def _seven(tmp_path):
    path = tmp_path / "findings.json"
    path.write_text(json.dumps({"_meta": {"skill": "deep-review", "run": "lauf-1"}, "findings": SEVEN_FINDINGS},
                               ensure_ascii=False), encoding="utf-8")
    return path


def test_triage_classify_is_callable_as_fix_task_needs_it():
    state = triage_mod.empty_state()
    assert triage_mod.classify(_triage_finding(1, kind="regelverstoss", rule="ERR-01"), state)[:2] == ("jetzt beheben", 9)


def test_triage_writes_triage_json_and_only_proven_findings_reach_the_fix_task(tmp_path):
    out = tmp_path / "tasks"
    target = ptt.fix_task_from_verdicts(_seven(tmp_path), out)
    data = json.loads((out / "triage.json").read_text(encoding="utf-8"))
    assert data["_meta"]["skill"] == "subagent-dev" and "fix-task --verdicts" in data["_meta"]["generated"]
    assert data["fix_task"] == [2, 5]
    assert [(row["number"], row["class"], row["rule"]) for row in data["findings"]] == [
        (1, "nur Hinweis", 7), (2, "jetzt beheben", 9), (3, "entscheiden", 6), (4, "umbauen", 8),
        (5, "Beleg zuerst", 10), (6, "nur Hinweis", 7), (7, "abgelehnt", 1)]
    raw = (out / "triage.json").read_text(encoding="utf-8")
    assert re.search(r'"fix_task":\s*\[\s*2,\s*5\s*\]', raw)
    assert re.search(r'"class":\s*"entscheiden"', raw) and re.search(r'"class":\s*"umbauen"', raw)
    text = target.read_text(encoding="utf-8")
    assert ptt.parse_task_machine_block(text)["allowlist"] == ["src/m2.py", "src/m5.py"]
    for absent in ("src/m1.py", "src/m3.py", "src/m4.py", "src/m6.py", "src/m7.py"):
        assert absent not in text


def test_triage_fix_task_separates_the_two_classes_with_their_own_criterion(tmp_path):
    text = ptt.fix_task_from_verdicts(_seven(tmp_path), tmp_path / "tasks").read_text(encoding="utf-8")
    now = text.index("- Jetzt beheben — Fund F2 (src/m2.py:2): behoben (Regel ERR-01), mit Test nur, wenn die Regel Verhalten betrifft")
    proof = text.index("- Beleg zuerst — Fund F5 (src/m5.py:5): ein Versuch für einen roten Test; gelingt er, beheben, sonst nichts ändern und vorlegen")
    assert now < proof
    assert "### Code-Regeln" in text and "#### python" in text
    assert "1 jetzt beheben, 1 Beleg zuerst, 1 entscheiden, 1 umbauen, 2 nur Hinweis, 1 abgelehnt" in text


def test_triage_accept_and_decline_take_effect_and_persist(tmp_path):
    out = tmp_path / "tasks"
    path = _seven(tmp_path)
    ptt.fix_task_from_verdicts(path, out, accept=[3], decline=[5])
    data = json.loads((out / "triage.json").read_text(encoding="utf-8"))
    assert data["fix_task"] == [2, 3]
    text = (out / "fix-task.md").read_text(encoding="utf-8")
    assert "Fund F3 (src/m3.py:3): roter Test, dann behoben — vom Nutzer freigegeben" in text
    assert "--accept 3 --decline 5" in text.splitlines()[0]
    ptt.fix_task_from_verdicts(path, out)
    assert json.loads((out / "triage.json").read_text(encoding="utf-8"))["fix_task"] == [2, 3]
    ledger = (out / "findings.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(ledger[0])["_meta"]["skill"] == "subagent-dev" and len(ledger) == 1 + 2 * 7


def test_triage_without_fixable_finding_exits_one_with_counts(tmp_path, capsys):
    path = tmp_path / "findings.json"
    path.write_text(json.dumps({"_meta": {"skill": "deep-review", "run": "lauf-1"},
                                "findings": [SEVEN_FINDINGS[0], SEVEN_FINDINGS[2]]}), encoding="utf-8")
    out = tmp_path / "tasks"
    assert ptt.main(["fix-task", "--verdicts", str(path), "--out-dir", str(out)]) == 1
    err = capsys.readouterr().err
    assert "keine Fix-Task" in err and "1 entscheiden, 1 nur Hinweis" in err
    assert (out / "triage.json").is_file() and not (out / "fix-task.md").exists()


@pytest.mark.parametrize("second_round", ["keine Fix-Task", "Triage fehlt"])
def test_fix_task_of_the_previous_round_goes_when_no_new_one_is_written(tmp_path, monkeypatch, second_round):
    out = tmp_path / "tasks"
    ptt.fix_task_from_verdicts(_seven(tmp_path), out)
    assert (out / "fix-task.md").is_file() and (out / "rules-fix-task.md").is_file()
    path = tmp_path / "nachpruefung.json"
    path.write_text(json.dumps({"_meta": {"skill": "deep-review", "run": "lauf-2"}, "findings": [SEVEN_FINDINGS[2]]}),
                    encoding="utf-8")
    if second_round == "Triage fehlt":
        monkeypatch.setattr(ptt, "TRIAGE_SCRIPT", tmp_path / "fehlt" / "triage.py")
    assert ptt.main(["fix-task", "--verdicts", str(path), "--out-dir", str(out)]) == 1
    assert not (out / "fix-task.md").exists() and not (out / "rules-fix-task.md").exists()


@pytest.mark.parametrize("findings", [[], [SEVEN_FINDINGS[6]]], ids=["leer", "alle widerlegt"])
def test_round_without_findings_removes_the_previous_fix_task_and_triage(tmp_path, findings):
    out = tmp_path / "tasks"
    ptt.fix_task_from_verdicts(_seven(tmp_path), out)
    path = tmp_path / "nachpruefung.json"
    path.write_text(json.dumps({"_meta": {"skill": "deep-review", "run": "lauf-2"}, "findings": findings}),
                    encoding="utf-8")
    assert ptt.main(["fix-task", "--verdicts", str(path), "--out-dir", str(out)]) == 1
    for name in ("fix-task.md", "rules-fix-task.md", "triage.json"):
        assert not (out / name).exists(), name


def test_accepted_rule_violation_carries_the_user_note(tmp_path):
    path = tmp_path / "findings.json"
    level_c = _triage_finding(1, kind="regelverstoss", rule="ERR-01", evidence_level="C")
    path.write_text(json.dumps({"_meta": {"skill": "deep-review", "run": "lauf-1"}, "findings": [level_c]}),
                    encoding="utf-8")
    text = ptt.fix_task_from_verdicts(path, tmp_path / "tasks", accept=[1]).read_text(encoding="utf-8")
    assert ("- Jetzt beheben — Fund F1 (src/m1.py:1): behoben (Regel ERR-01), mit Test nur, wenn die Regel "
            "Verhalten betrifft — vom Nutzer freigegeben") in text


def test_verdicts_number_is_the_position_of_the_finding_in_the_file(tmp_path):
    rows = [{"_meta": {"skill": "deep-review", "schema": 1}},
            _verdict("F1", "src/a.py", "bestätigt"), _verdict("F2", "src/b.py", "widerlegt"),
            _verdict("F3", "src/c.py", "plausibel"), _verdict("F4", "src/d.py", "bestätigt")]
    verdicts = _write_rows(tmp_path / "verdicts.jsonl", rows)
    assert [n for n, _, _ in ptt.triage_numbers(verdicts)] == [1, 3, 4]
    criteria = _criteria(ptt.fix_task_from_verdicts(verdicts, tmp_path / "tasks", accept=[3]).read_text(encoding="utf-8"))
    assert "Fund F3 (src/c.py:3-9)" in criteria and "F4" not in criteria


def test_triage_code_review_list_and_verdicts_go_to_the_user(tmp_path):
    lst = tmp_path / "liste.json"
    lst.write_text(json.dumps([{"file": "src/a.py", "line": 3, "summary": "Fehler", "failure_scenario": "Ablauf"}]),
                   encoding="utf-8")
    with pytest.raises(ptt.PlanParseError, match="1 vorlegen"):
        ptt.fix_task_from_verdicts(lst, tmp_path / "t1")
    assert json.loads((tmp_path / "t1" / "triage.json").read_text(encoding="utf-8"))["findings"][0]["rule"] == 11
    jl = tmp_path / "verdicts.jsonl"
    jl.write_text('{"_meta": {"skill": "x"}}\n{"id": "V1", "status": "bestätigt", "path": "src/a.py", "lines": 3, "reason": "kaputt"}\n',
                  encoding="utf-8")
    with pytest.raises(ptt.PlanParseError, match="1 vorlegen"):
        ptt.fix_task_from_verdicts(jl, tmp_path / "t2")
    target = ptt.fix_task_from_verdicts(lst, tmp_path / "t1", accept=[1])
    assert "vom Nutzer freigegeben" in target.read_text(encoding="utf-8")


def test_triage_cli_flags_and_output(tmp_path, capsys):
    out = tmp_path / "tasks"
    assert ptt.main(["fix-task", "--verdicts", str(_seven(tmp_path)), "--out-dir", str(out), "--accept", "3,6"]) == 0
    printed = capsys.readouterr().out
    assert "Fix-Task geschrieben" in printed and "2 jetzt beheben" not in printed
    assert "3 jetzt beheben, 1 Beleg zuerst" in printed
    assert ptt.main(["fix-task", "--verdicts", str(_seven(tmp_path)), "--out-dir", str(out), "--accept", "drei"]) == 1
    assert "--accept erwartet Nummern" in capsys.readouterr().err
    assert ptt.main(["fix-task", "--verdicts", str(_seven(tmp_path)), "--out-dir", str(out), "--accept", "9"]) == 1
    assert "--accept nennt 9" in capsys.readouterr().err


def test_triage_missing_script_writes_no_fix_task(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ptt, "TRIAGE_SCRIPT", tmp_path / "fehlt" / "triage.py")
    out = tmp_path / "tasks"
    assert ptt.main(["fix-task", "--verdicts", str(_seven(tmp_path)), "--out-dir", str(out)]) == 1
    assert "ungeprüft — Triage nicht verfügbar" in capsys.readouterr().err
    assert not (out / "fix-task.md").exists() and not (out / "triage.json").exists()


def test_triage_ledger_lies_next_to_the_cache_for_the_default_out_dir(tmp_path):
    out = tmp_path / ".skills" / "cache" / "tasks"
    ptt.fix_task_from_verdicts(_seven(tmp_path), out)
    assert (tmp_path / ".skills" / "subagent-dev" / "findings.jsonl").is_file()
    assert not (out / "findings.jsonl").exists()


# --------------------------------------------------------------------------
# Prüfpunkt Abschnitt 1 (Lauf 2026-12-06-200244-7be24aa-dukx): Funde 4 bis 12
# --------------------------------------------------------------------------


def test_cp1_f4_table_row_without_closing_pipe_keeps_its_last_cell():
    table = ("## Modulschnitt\n\n| Modul | Zuständigkeit | Verboten |\n| --- | --- | --- |\n"
             "| `src/a.py` | rechnet | kein SQL\n")
    (module,) = ptt.parse_modulschnitt(table)
    assert (module.path, module.responsibility, module.forbidden) == ("src/a.py", "rechnet", "kein SQL")


def test_cp1_f5_f11_global_constraints_heading_is_line_anchored_in_parser_and_lint():
    intro = "Der Abschnitt ## Global Constraints steht weiter unten.\n\n"
    plan = WORK_PLAN_LAYOUT.replace("# Kapazität Plan\n\n", "# Kapazität Plan\n\n" + intro)
    assert ptt.parse_plan(plan).global_constraints == "- Fehler als Ausnahme, nie als Rückgabewert."
    without = plan.replace("\n## Global Constraints\n\n- Fehler als Ausnahme, nie als Rückgabewert.\n", "\n")
    assert ptt.parse_plan(without).global_constraints == ""
    task = [_schema2_task(1, [("Create", "src/a.py")])]
    mentioned = _schema2_plan(task, constraints=None).replace("**Goal:** Ziel.", "**Goal:** siehe ## Global Constraints unten.")
    assert any("Global Constraints" in m and "fehlt" in m for m in _schema2_messages(mentioned))


def test_cp1_f6_empty_name_or_effort_line_is_reported_in_schema_two():
    empty_name = _schema2_plan([_schema2_task(1, [("Create", "src/a.py")])]).replace(
        "### Task 1: Schritt1 bauen\n\n", "### Task 1: Schritt1 bauen\n\n**Name:**\n**Effort:**\n")
    messages = _schema2_messages(empty_name)
    assert any(m.startswith("Task 1: **Name:**") for m in messages)
    assert any(m.startswith("Task 1: **Effort:**") for m in messages)
    task = ptt.parse_plan(empty_name).tasks[0]
    assert ptt.task_name(task) == "T1-Schritt1" and ptt.task_effort(task) is None


def test_cp1_f7_folder_in_the_allowlist_counts_as_code(tmp_path):
    assert ptt.is_code_file("src/pkg/") and ptt.is_code_file("src\pkg\\")
    text, state = ptt.rules_block(["src/pkg/", "README.md"], tmp_path / "rules.md")
    assert state == "partial" and "#### core" in text and "ohne Sprachregeln: src/pkg/" in text


def test_cp1_f8_rules_file_header_has_no_absolute_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ptt.write_tasks(ptt.parse_plan(WORK_PLAN_LAYOUT), "plan.md", Path(".skills/cache/tasks"))
    header = (tmp_path / ".skills/cache/tasks/rules-task-1.md").read_text(encoding="utf-8").splitlines()[0]
    assert "--out .skills/cache/tasks/rules-task-1.md" in header.replace("\\", "/")
    assert str(tmp_path) not in header and tmp_path.as_posix() not in header


def test_cp1_f9_machine_block_is_the_last_json_fence(tmp_path):
    fenced = WORK_PLAN_LAYOUT.replace(
        "- Fehler als Ausnahme, nie als Rückgabewert.",
        "- Fehler als Ausnahme, nie als Rückgabewert.\n- Format der Antwort:\n\n```json\n{\"ok\": true}\n```")
    out_dir = tmp_path / "tasks"
    result = ptt.write_tasks(ptt.parse_plan(fenced), "plan.md", out_dir)
    text = result["task_files"][2].read_text(encoding="utf-8")
    assert text.count("```json") == 2
    assert ptt.parse_task_machine_block(text)["task_id"] == 2
    assert ptt.escalate_task(out_dir, 2) == ("sonnet", "opus")
    after = result["task_files"][2].read_text(encoding="utf-8")
    assert after.count("```json") == 2 and ptt.parse_task_machine_block(after)["model"] == "opus"


def test_cp1_f10_hotspot_line_without_reason_does_not_borrow_the_next_bullet():
    constraints = "- Hotspot: `src/manager.py`\n- Fehler als Ausnahme.\n"
    assert any("Hotspot" in m for m in _schema2_messages(_schema2_plan(HOTSPOT_TASKS, constraints=constraints)))


def test_cp1_f12_hotspot_counts_one_file_written_in_different_spellings():
    tasks = [
        _schema2_task(1, [("Create", "src/manager.py")]),
        _schema2_task(2, [("Modify", "./src/manager.py")]),
        _schema2_task(3, [("Modify", "src\Manager.py")]),
    ]
    hotspot = [m for m in _schema2_messages(_schema2_plan(tasks)) if m.startswith("Plan: Hotspot")]
    assert len(hotspot) == 1 and "3 Tasks" in hotspot[0] and "`src/manager.py`" in hotspot[0]


def test_quality_due_only_at_group_and_final_checkpoints(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    tasks = repo / ".skills" / "cache" / "tasks"
    tasks.mkdir(parents=True)
    order = [{"id": n, "title": f"T{n}"} for n in (1, 2, 3, 4)]
    checkpoints = [{"kind": "before", "task": 2, "profile": "checkpoint", "reasons": ["C1"]},
                   {"kind": "group", "task": 3, "profile": "checkpoint", "reasons": ["C3"]},
                   {"kind": "final", "task": None, "profile": "standard", "reasons": ["C4"]}]
    (tasks / "gate.json").write_text(json.dumps({"tasks": order, "plan_order": order, "checkpoints": checkpoints}),
                                     encoding="utf-8")
    due = {n: ptt.checkpoint_status(repo, n, False)["quality_due"] for n in (1, 2, 3, 4)}
    assert due == {1: False, 2: False, 3: True, 4: True}
    assert ptt.QUALITY_KINDS == ("group", "final")
