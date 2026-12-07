#!/usr/bin/env python3
"""dispatch_guard.py — Hook für `PreToolUse` auf dem Werkzeug `Agent` (Spec 30, Teil C).

Tier 1: nur Stdlib, und kein Import aus der Skill, weil der Nutzer diese eine Datei
nach `.claude/hooks/` kopiert. Die Skill installiert den Hook nie selbst; die Vorlage
liegt unter `assets/hooks/dispatch-guard.json`.

Der Hook vergleicht `description`, `model` und `effort` eines Dispatchs mit
`.skills/cache/tasks/gate.json`:

    Exit 0   kein Dispatch einer Task, Vertragsprüfung, oder alles gleich
    Exit 2   Abweichung; stderr geht an Claude, der Aufruf ist gesperrt
    Exit 0   mit `systemMessage`, wenn der Hook nicht prüfen konnte

Ein Hook, der nicht prüfen konnte, sperrt nicht und meldet nie Erfolg: Er sagt
„ungeprüft" mit Grund.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

TAG = "[subagent-dev]"
TASKS_DIR = Path(".skills") / "cache" / "tasks"
FIX_NAME = "Fix-Funde"
TASK_NAME_RE = re.compile(r"T\d+-[^\W_]+")
CONTRACT_NAME_RE = re.compile(r"Vertrag-T\d+")
# Ein Pfad in den Task-Ordner, nicht der bloße Dateiname in einem anderen Zusammenhang.
TASK_FILE_RE = re.compile(r"\.skills[/\\]+cache[/\\]+tasks[/\\]+((?:task-\d+-|fix-task)[^\s/\\\"'`<>|]*\.md)")
# Der Maschinenblock ist der letzte Zaun am Zeilenanfang; Zäune in den Texten der Funde stehen eingerückt davor.
MACHINE_BLOCK_RE = re.compile(r"^```json\n(.*?)\n```$", re.DOTALL | re.MULTILINE)
TASK_FILE_ID_RE = re.compile(r"task-(\d+)-")
EXIT_OK = 0
EXIT_BLOCK = 2


class Unchecked(Exception):
    """Der Hook konnte nicht prüfen; der Aufruf läuft, die Meldung nennt den Grund."""


def _unchecked(reason: str) -> tuple[int, str]:
    return EXIT_OK, f"{TAG} Hook ungeprüft — {reason}"


def _block(reason: str) -> tuple[int, str]:
    return EXIT_BLOCK, f"{TAG} {reason}"


def _gate_task(tasks_dir: Path, name: str) -> dict | None:
    """Der Eintrag der Task mit diesem Namen; None, wenn `gate.json` fehlt oder ihn nicht kennt."""
    path = tasks_dir / "gate.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Unchecked(f"gate.json nicht lesbar: {exc}") from exc
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, list):
        raise Unchecked("gate.json ohne Liste `tasks`")
    return next((task for task in tasks if isinstance(task, dict) and task.get("name") == name), None)


def _fix_block(tasks_dir: Path, file_names: list[str]) -> dict | None:
    """Der Maschinenblock der genannten Fix-Task-Datei; None, wenn keine genannt ist oder sie fehlt."""
    name = next((item for item in file_names if item.startswith("fix-task")), None)
    if name is None or not (tasks_dir / name).is_file():
        return None
    try:
        text = (tasks_dir / name).read_text(encoding="utf-8")
        block = json.loads(MACHINE_BLOCK_RE.findall(text)[-1])
    except (OSError, ValueError, IndexError) as exc:
        raise Unchecked(f"Maschinenblock von {name} nicht lesbar: {exc}") from exc
    if not isinstance(block, dict):
        raise Unchecked(f"Maschinenblock von {name} ist kein Objekt")
    return block


def _compare(name: str, expected: dict, tool_input: dict) -> tuple[int, str]:
    want_model = str(expected.get("model") or "").lower()
    have_model = str(tool_input.get("model") or "").lower()
    if not want_model:
        raise Unchecked(f"kein Modell für {name} hinterlegt")
    if have_model != want_model:
        hint = ("Die Fix-Task läuft mit dem Modell aus ihrem Maschinenblock; scheitert sie damit, dem Nutzer vorlegen."
                if name == FIX_NAME else "Ein stärkeres Modell setzt nur `plan_to_tasks.py escalate`.")
        return _block(f"Dispatch {name}: model weicht ab — Soll {want_model}, Ist {have_model or 'keines'}. {hint}")
    want_effort = expected.get("effort")
    if want_effort:
        have_effort = str(tool_input.get("effort") or "").lower()
        if have_effort != str(want_effort).lower():
            return _block(f"Dispatch {name}: effort weicht ab — Soll {want_effort}, Ist {have_effort or 'keiner'}.")
    return EXIT_OK, ""


def check_dispatch(payload: object, tasks_dir: Path | str) -> tuple[int, str]:
    """Exit-Code und Meldung für einen Agent-Aufruf. Bei Exit 2 gehört die Meldung nach
    stderr, bei Exit 0 mit Meldung in `systemMessage`."""
    tasks_dir = Path(tasks_dir)
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    if not isinstance(tool_input, dict):
        return _unchecked("Eingabe ohne `tool_input`")
    name = str(tool_input.get("description") or "").strip()
    file_names = TASK_FILE_RE.findall(str(tool_input.get("prompt") or ""))
    if CONTRACT_NAME_RE.fullmatch(name):
        return EXIT_OK, ""
    try:
        if name == FIX_NAME:
            expected = _fix_block(tasks_dir, file_names)
            if expected is None:
                return _block(f"Dispatch {FIX_NAME} ohne Fix-Task-Datei: Der Auftrag nennt keine vorhandene "
                              f"{TASKS_DIR.as_posix()}/fix-task….md. Schreibe sie mit `plan_to_tasks.py fix-task`.")
            return _compare(name, expected, tool_input)
        # gate.json zuerst: `**Name:**` im Plan darf vom Muster T<N>-<Wort> abweichen.
        expected = _gate_task(tasks_dir, name)
        if expected is None:
            if TASK_NAME_RE.fullmatch(name):
                return _block(f"Dispatch {name}: gate.json unter {TASKS_DIR.as_posix()}/ fehlt oder kennt den Namen "
                              "nicht. Schreibe sie mit `plan_to_tasks.py generate <plan>`.")
            if file_names:
                return _block(f"Dispatch ohne Namen: Der Auftrag nennt {file_names[0]}, `description` ist {name!r}. "
                              "Setze `description` auf den `name` der Task aus gate.json.")
            return EXIT_OK, ""
        foreign = [item for item in file_names
                   if (match := TASK_FILE_ID_RE.match(item)) and int(match.group(1)) != expected.get("id")]
        if foreign:
            return _block(f"Dispatch {name}: Der Auftrag nennt {foreign[0]}, die Task {name} hat in gate.json die ID "
                          f"{expected.get('id')}. Nenne ihre Task-Datei oder den `name` der genannten Task.")
        return _compare(name, expected, tool_input)
    except Unchecked as exc:
        return _unchecked(str(exc))


def _find_tasks_dir(cwd: object) -> Path:
    """Der Task-Ordner unter `CLAUDE_PROJECT_DIR`, wenn es ihn gibt, sonst der nächste von
    `cwd` aufwärts (etwa in einem Worktree); gibt es keinen, der unter `cwd`."""
    root = os.environ.get("CLAUDE_PROJECT_DIR")
    if root and (Path(root) / TASKS_DIR).is_dir():
        return Path(root) / TASKS_DIR
    start = Path(cwd if isinstance(cwd, str) and cwd else ".").resolve()
    return next((folder / TASKS_DIR for folder in (start, *start.parents) if (folder / TASKS_DIR).is_dir()),
                start / TASKS_DIR)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except ValueError:
        code, message = _unchecked("Eingabe ist kein JSON")
    else:
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        code, message = check_dispatch(payload, _find_tasks_dir(cwd))
    if code == EXIT_BLOCK:
        print(message, file=sys.stderr)
    elif message:
        print(json.dumps({"systemMessage": message}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
