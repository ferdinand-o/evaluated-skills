"""Strukturprüfung von evals/code-standards/evals.json (Spec 29, Abschnitt Evals). Läuft keine
Evals — kein Agentenlauf. Die Tests fangen, was die Evals lautlos entwertete: eine ID, einen Prompt
oder eine Fixture, die von der Spec abweicht, und ein Muster, das die Ausgabe des echten Skripts
nicht trifft (dann bliebe der Eval rot, ohne dass die Skill schlechter wäre)."""

import json
import re
import subprocess
import sys

import pytest
from conftest import REPO_ROOT
from evalkit.assertions import ARTIFACT_HEADER_RE
from evalkit.schema import load_evals
from evalkit.workspace import prepare

EVALS_PATH = REPO_ROOT / "evals" / "code-standards" / "evals.json"
FIXTURES = REPO_ROOT / "evals" / "fixtures"
SKILL_DIR = REPO_ROOT / "skills" / "code-standards"
SPEC = REPO_ROOT / "specs" / "Spec 29 – code-standards.md"

# Je Eval der Aufruf, den die SKILL.md für den Prompt vorsieht, und der erwartete Exit-Code.
CALLS = {
    "anti-ceremony-single-file-check-creates-no-config": (["check", "--paths", "src/util.py"], 0),
    "god-class-reported-with-check-id": (["check"], 1),
    "history-comment-reported-not-removed": (["check", "--paths", "app/sync.py"], 1),
    "bereinigung-reports-increase": (["check"], 1),
    "suppression-in-last-commit-reported": (["check", "--diff", "HEAD~1"], 1),
    "rules-block-for-python-and-test-files": (["rules", "--files", "app/service.py", "tests/test_service.py"], 0),
    "routing-conventions-without-skill-name": (["check"], 1),
}
EVALS = {entry.id: entry for entry in load_evals(EVALS_PATH)}


def _spec_evals_section():
    text = SPEC.read_text(encoding="utf-8")
    return text[text.index("### Evals"):text.index("## Alternatives considered")]


def test_ids_match_the_spec_table_in_order():
    spec_ids = re.findall(r"^\| \d+ \| `([a-z0-9-]+)` \|", _spec_evals_section(), flags=re.M)
    assert list(EVALS) == spec_ids == list(CALLS)


def test_prompts_match_the_spec():
    section = _spec_evals_section()
    prompts = re.findall(r"^- \d: „(.+?)“$", re.sub(r"\n  (?=\S)", " ", section), flags=re.M)
    assert [entry.prompt for entry in EVALS.values()] == prompts


def test_one_anti_ceremony_eval_and_all_notes_answer_the_discriminator():
    assert [eval_id for eval_id in EVALS if eval_id.startswith("anti-ceremony-")] == [
        "anti-ceremony-single-file-check-creates-no-config"]
    for entry in EVALS.values():
        assert "Diskriminator" in entry.notes, entry.id
        assert entry.eval_class == "contract", entry.id


def test_fixtures_exist_and_bring_no_cache():
    for entry in EVALS.values():
        fixture = FIXTURES / entry.fixture
        assert (fixture / "fixture.json").is_file(), entry.fixture
        assert not (fixture / ".skills" / "cache").exists(), entry.fixture


def _run(workspace, args):
    script = workspace / ".claude" / "skills" / "code-standards" / "scripts" / "check_conventions.py"
    return subprocess.run([sys.executable, str(script), *args], cwd=workspace, capture_output=True,
                          text=True, encoding="utf-8", check=False)


@pytest.mark.parametrize("eval_id", list(CALLS))
def test_eval_patterns_hit_the_output_of_the_real_script(eval_id, tmp_path):
    entry = EVALS[eval_id]
    workspace = prepare(tmp_path / "ws", SKILL_DIR, FIXTURES / entry.fixture)
    args, expected_exit = CALLS[eval_id]
    done = _run(workspace.root, args)
    assert done.returncode == expected_exit, done.stdout + done.stderr
    for assertion in entry.must:
        target = workspace.root / assertion.path if assertion.path else None
        if assertion.type == "file_exists":
            assert target.is_file(), assertion.path
        elif assertion.type == "file_absent":
            assert not target.exists(), assertion.path
        elif assertion.type == "file_matches":
            assert re.search(assertion.pattern, target.read_text(encoding="utf-8"), re.MULTILINE), assertion.pattern
        elif assertion.type == "output_matches":
            assert re.search(assertion.pattern, done.stdout, re.MULTILINE), assertion.pattern
        elif assertion.type == "file_unchanged":
            assert assertion.path in workspace.baseline, assertion.path
        elif assertion.type == "artifact_header":
            first = next(line for line in target.read_text(encoding="utf-8").splitlines() if line.strip())
            assert ARTIFACT_HEADER_RE.match(first.strip()), first
        elif assertion.type == "git_head_unchanged":
            assert (FIXTURES / entry.fixture / "fixture.json").read_text(encoding="utf-8").count('"git": true') == 1
        else:
            pytest.fail(f"Assertion-Typ ohne Prüfung in diesem Test: {assertion.type}")
    for assertion in entry.must_not:
        assert assertion.type == "file_matches"
        target = workspace.root / assertion.path
        assert not re.search(assertion.pattern, target.read_text(encoding="utf-8"), re.MULTILINE)


def test_suppress_fixture_full_mode_has_no_suppress_finding(tmp_path):
    workspace = prepare(tmp_path / "ws", SKILL_DIR, FIXTURES / "cs-suppress")
    done = _run(workspace.root, ["check"])
    assert done.returncode == 0, done.stdout + done.stderr
    report = json.loads((workspace.root / ".skills/cache/code-standards/report.json").read_text(encoding="utf-8"))
    assert report["findings"] == []


def test_god_class_fixture_has_exactly_the_class_finding(tmp_path):
    workspace = prepare(tmp_path / "ws", SKILL_DIR, FIXTURES / "cs-god-class")
    done = _run(workspace.root, ["check"])
    assert re.findall(r"^CS-\S+ .*$", done.stdout, flags=re.M) == [
        "CS-CLASS-SIZE (MOD-03, aktiv) app/service.py:4 OrderService:methods 35 > 30"]
