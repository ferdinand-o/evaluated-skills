from evalkit.schema import load_evals

from conftest import REPO_ROOT


def test_evals_load_and_fixtures_exist():
    for folder, fixtures in (("evals", "evals/fixtures"), ("evals-templates", "evals-templates/fixtures")):
        evals = load_evals(REPO_ROOT / folder / "market-analysis" / "evals.json")
        assert evals
        for ev in evals:
            assert (REPO_ROOT / fixtures / ev.fixture / "fixture.json").is_file(), ev.id
