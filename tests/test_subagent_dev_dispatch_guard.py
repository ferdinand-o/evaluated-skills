"""dispatch_guard.py (Spec 30, Teil C): vergleicht einen Agent-Aufruf mit gate.json."""

import json
import shutil
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, load_script

SCRIPT = REPO_ROOT / "skills" / "subagent-dev" / "scripts" / "dispatch_guard.py"
TEMPLATE = REPO_ROOT / "skills" / "subagent-dev" / "assets" / "hooks" / "dispatch-guard.json"
guard = load_script("skills/subagent-dev/scripts/dispatch_guard.py")

TASK_FILE = ".skills/cache/tasks/task-1-parser.md"
FIX_FILE = ".skills/cache/tasks/fix-task.md"
UNCHECKED = "[subagent-dev] Hook ungeprüft — "


def _tasks_dir(tmp_path, tasks=None):
    tasks_dir = tmp_path / ".skills" / "cache" / "tasks"
    tasks_dir.mkdir(parents=True)
    if tasks is not None:
        (tasks_dir / "gate.json").write_text(json.dumps({"tasks": tasks}), encoding="utf-8")
    return tasks_dir


GATE = [
    {"id": 1, "model": "opus", "name": "T1-Parser", "effort": "high"},
    {"id": 2, "model": "sonnet", "name": "T2-Log", "effort": None},
]


def _payload(description, prompt="", **tool_input):
    return {"tool_name": "Agent", "tool_input": {"description": description, "prompt": prompt, **tool_input}}


def _fix_task(tasks_dir, name="fix-task.md", block=None):
    block = {"task_id": 0, "model": "opus", "name": "Fix-Funde", "effort": None} if block is None else block
    text = f"# Task 0: Funde des Prüfpunkts beheben\n\n```json\n{json.dumps(block, indent=2)}\n```\n"
    (tasks_dir / name).write_text(text, encoding="utf-8")


def test_fix_task_block_carries_the_fixed_name(tmp_path):
    tasks_dir = _tasks_dir(tmp_path)
    _fix_task(tasks_dir)
    payload = _payload("Fix-Funde", f"Arbeite {FIX_FILE} ab.", model="opus")
    assert guard.check_dispatch(payload, tasks_dir) == (0, "")


def test_foreign_dispatch_passes(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    assert guard.check_dispatch(_payload("Suche nach Importen", "Finde alle Importe."), tasks_dir) == (0, "")


def test_foreign_dispatch_passes_without_gate(tmp_path):
    assert guard.check_dispatch(_payload("Recherche", "Lies die Doku."), tmp_path / "fehlt") == (0, "")


def test_bare_file_name_in_a_foreign_prompt_does_not_block(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    payload = _payload("Doku prüfen", "Erkläre, was fix-task.md und task-1-parser.md sind.")
    assert guard.check_dispatch(payload, tasks_dir) == (0, "")


def test_contract_check_passes_with_its_own_model(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    payload = _payload("Vertrag-T1", f"Lies {TASK_FILE} und prüfe den Vertrag.", model="haiku")
    assert guard.check_dispatch(payload, tasks_dir) == (0, "")


def test_task_file_without_task_name_is_blocked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    code, message = guard.check_dispatch(_payload("Parser bauen", f"Arbeite {TASK_FILE} ab.", model="opus"), tasks_dir)
    assert code == 2 and "Dispatch ohne Namen" in message


def test_task_file_with_windows_separators_counts(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    prompt = "Arbeite C:\\repo\\.skills\\cache\\tasks\\task-1-parser.md ab."
    code, message = guard.check_dispatch(_payload("Parser bauen", prompt, model="opus"), tasks_dir)
    assert code == 2 and "Dispatch ohne Namen" in message


def test_unknown_task_name_points_to_generate(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    code, message = guard.check_dispatch(_payload("T9-Fremd", f"Arbeite {TASK_FILE} ab.", model="opus"), tasks_dir)
    assert code == 2 and "T9-Fremd" in message and "generate" in message


def test_missing_gate_points_to_generate(tmp_path):
    tasks_dir = _tasks_dir(tmp_path)
    code, message = guard.check_dispatch(_payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="opus"), tasks_dir)
    assert code == 2 and "gate.json" in message and "generate" in message


def test_model_differs_names_expected_and_actual(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    payload = _payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="sonnet", effort="high")
    code, message = guard.check_dispatch(payload, tasks_dir)
    assert code == 2 and "Soll opus" in message and "Ist sonnet" in message


def test_model_missing_is_blocked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    code, message = guard.check_dispatch(_payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", effort="high"), tasks_dir)
    assert code == 2 and "model" in message and "Soll opus" in message and "Ist keines" in message


def test_effort_differs_or_is_missing_when_the_gate_names_one(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    for extra in ({"effort": "low"}, {}):
        code, message = guard.check_dispatch(_payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="opus", **extra), tasks_dir)
        assert code == 2 and "effort" in message and "Soll high" in message


def test_everything_equal_passes(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    payload = _payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="opus", effort="high")
    assert guard.check_dispatch(payload, tasks_dir) == (0, "")
    assert guard.check_dispatch(_payload("T2-Log", "Arbeite die Task ab.", model="Sonnet"), tasks_dir) == (0, "")


def test_effort_is_not_compared_when_the_gate_names_none(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    assert guard.check_dispatch(_payload("T2-Log", "x", model="sonnet", effort="medium"), tasks_dir) == (0, "")


def test_unreadable_gate_is_unchecked_not_blocked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path)
    (tasks_dir / "gate.json").write_text("{kaputt", encoding="utf-8")
    code, message = guard.check_dispatch(_payload("T1-Parser", "x", model="opus"), tasks_dir)
    assert code == 0 and message.startswith(UNCHECKED) and "gate.json" in message


def test_gate_without_task_list_is_unchecked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path)
    (tasks_dir / "gate.json").write_text('["keine", "tasks"]', encoding="utf-8")
    code, message = guard.check_dispatch(_payload("T1-Parser", "x", model="opus"), tasks_dir)
    assert code == 0 and message.startswith(UNCHECKED)


def test_fix_task_compares_against_its_own_block(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    _fix_task(tasks_dir, "fix-task-final-1.md", {"model": "opus", "name": "Fix-Funde", "effort": "high"})
    prompt = "Arbeite .skills/cache/tasks/fix-task-final-1.md ab."
    assert guard.check_dispatch(_payload("Fix-Funde", prompt, model="opus", effort="high"), tasks_dir) == (0, "")
    code, message = guard.check_dispatch(_payload("Fix-Funde", prompt, model="sonnet", effort="high"), tasks_dir)
    assert code == 2 and "Soll opus" in message


def test_fix_task_without_a_named_file_is_blocked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    code, message = guard.check_dispatch(_payload("Fix-Funde", "Behebe die Funde.", model="opus"), tasks_dir)
    assert code == 2 and "fix-task" in message
    code, message = guard.check_dispatch(_payload("Fix-Funde", f"Arbeite {FIX_FILE} ab.", model="opus"), tasks_dir)
    assert code == 2 and "fix-task" in message


def test_fix_task_with_a_broken_block_is_unchecked(tmp_path):
    tasks_dir = _tasks_dir(tmp_path, GATE)
    (tasks_dir / "fix-task.md").write_text("# ohne Block\n", encoding="utf-8")
    code, message = guard.check_dispatch(_payload("Fix-Funde", f"Arbeite {FIX_FILE} ab.", model="opus"), tasks_dir)
    assert code == 0 and message.startswith(UNCHECKED)


@pytest.mark.parametrize("payload", [None, [], {"tool_input": "x"}, {}])
def test_malformed_payload_is_unchecked(tmp_path, payload):
    code, message = guard.check_dispatch(payload, tmp_path)
    assert code == 0 and message.startswith(UNCHECKED)


def _run(script, stdin, cwd):
    return subprocess.run([sys.executable, str(script)], input=stdin, cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8")


def test_script_runs_as_a_single_copied_file(tmp_path):
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    copy = shutil.copy(SCRIPT, hooks / "dispatch_guard.py")
    _tasks_dir(tmp_path, GATE)
    wrong = dict(_payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="sonnet", effort="high"), cwd=str(tmp_path))
    done = _run(copy, json.dumps(wrong), tmp_path)
    assert done.returncode == 2 and "Soll opus" in done.stderr and done.stdout == ""
    right = dict(_payload("T1-Parser", f"Arbeite {TASK_FILE} ab.", model="opus", effort="high"), cwd=str(tmp_path))
    done = _run(copy, json.dumps(right), tmp_path)
    assert done.returncode == 0 and done.stdout == "" and done.stderr == ""


def test_script_uses_the_cwd_of_the_payload(tmp_path):
    repo = tmp_path / "repo"
    _tasks_dir(repo, GATE)
    elsewhere = tmp_path / "anderswo"
    elsewhere.mkdir()
    payload = dict(_payload("T1-Parser", "x", model="sonnet", effort="high"), cwd=str(repo))
    assert _run(SCRIPT, json.dumps(payload), elsewhere).returncode == 2


def test_script_input_that_is_no_json_is_unchecked(tmp_path):
    done = _run(SCRIPT, "kein json", tmp_path)
    assert done.returncode == 0
    assert json.loads(done.stdout)["systemMessage"].startswith(UNCHECKED)


def test_script_imports_nothing_from_the_skill():
    source = SCRIPT.read_text(encoding="utf-8")
    imported = {line.split()[1].split(".")[0] for line in source.splitlines()
                if line.startswith(("import ", "from "))}
    assert imported == {"__future__", "json", "re", "sys", "pathlib"}
    assert "Tier 1" in source


def test_template_is_a_pretooluse_block_on_agent():
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    (entry,) = data["hooks"]["PreToolUse"]
    assert entry["matcher"] == "Agent"
    (hook,) = entry["hooks"]
    assert hook["type"] == "command" and ".claude/hooks/dispatch_guard.py" in hook["command"]
    assert "NIE automatisch installiert" in data["_comment"]
