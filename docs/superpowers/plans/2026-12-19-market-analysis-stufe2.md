<!-- skill: impl-plan | schema: 1 | generated: von Hand nach skills/impl-plan/assets/plan-template.md -->

# market-analysis Stufe 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Die vier Modi `saas`, `ai-native`, `internal-tool` und `indie-game` nach Spec 31, mit derselben Sperre gegen Verbesserungen ohne neuen Beleg wie in `general`.

**Architecture:** `ma_modes.py` hält je Modus Gewichte, Namen und Vetos. `economics_model.py` hält je Modus ein Submodell mit gleicher Ergebnisform (`scenarios`, `columns`, `vetoes`, `caps`, `flags`), sodass `score_assessment.py` und `validate_market_report.py` keinen Modus einzeln kennen.

**Tech Stack:** Python-Stdlib (Tier 1), pytest, `evalkit`.

**Spec:** `specs/Spec 31 – market-analysis.md`

## Global Constraints

- SKILL.md höchstens 150 Zeilen; Skripte nur Stdlib; Exit-Codes 0, 1, 3.
- Vergleichswerte nur aus `docs/superpowers/validation/2026-12-19-market-analysis-benchmarks-*.md`.
- Raten als Prozentzahl (`*_pct`); keine erfundene Vorgabe für Pflichtgrößen.
- Tests: `python3 -m pytest -q -p no:cacheprovider` aus der Repo-Wurzel; 5 Tests anderer Skills sind vorbestehend rot.

---

### Task 1: Modi und Submodelle

**Files:**
- Create: `skills/market-analysis/scripts/ma_modes.py`
- Modify: `skills/market-analysis/scripts/economics_model.py`
- Test: `tests/test_market_analysis_modes.py`, `tests/test_market_analysis_economics.py`

**Interfaces:**
- Consumes: `fn:common.load_json(path)`
- Produces: `ma_modes.MODES`, `economics_model.MODELS`, `fn:economics_model.compute(params)`

- [x] **Step 1: Tests je Submodell** — eine Handrechnung je Formel, je Gate ein Fall mit Datenlücke.
- [x] **Step 2: Implementieren** bis grün.

### Task 2: Wertung, Vergleich mit dem früheren Stand, Prüfung

**Files:**
- Modify: `skills/market-analysis/scripts/score_assessment.py`, `skills/market-analysis/scripts/validate_market_report.py`, `skills/market-analysis/scripts/ma_dossier.py`
- Test: `tests/test_market_analysis_modes.py`

**Interfaces:**
- Consumes: `ma_modes.MODES`, `economics_model.MODELS`
- Produces: `fn:score.evaluate(dossier, audit, redteam, params, previous, today)`

- [x] **Step 1: Tests** — je Modus ein voller Lauf `score`, `render`, `validate report`; Gate-Eingabe ohne neuen Beleg gelockert bleibt gehalten; Moduswechsel ist ein Befund.
- [x] **Step 2: Implementieren** bis grün.

### Task 3: Referenzen und SKILL.md

**Files:**
- Create: `skills/market-analysis/references/mode-saas.md`, `mode-ai-native.md`, `mode-internal-tool.md`, `mode-indie-game.md`
- Modify: `skills/market-analysis/SKILL.md`, `skills/market-analysis/references/formats.md`
- Test: `tests/test_market_analysis_modes.py` (jede Referenz nennt jede Eingabe und jede Veto-ID ihres Modus)

**Interfaces:**
- Consumes: `ma_modes.MODES`, `economics_model.MODELS`
- Produces: `token:mode-saas`

- [x] **Step 1: Test**, dann die vier Referenzen und die Moduswahl in SKILL.md.

### Task 4: Evals

**Files:**
- Modify: `evals/market-analysis/evals.json`
- Create: `evals/fixtures/ma-saas-case/`, `ma-ai-case/`, `ma-internal-case/`, `ma-indie-case/`

**Interfaces:**
- Consumes: `token:mode-saas`
- Produces: `token:bear_net_below_dev_budget`

- [x] **Step 1: Fixtures und Evals** `saas-margin-gate-caps-verdict`, `ai-native-heavy-user-veto`, `internal-tool-buy-is-cheaper`, `indie-game-bear-misses-budget`.
- [x] **Step 2: Fahren** mit und ohne Skill; dazu die sieben Evals der Stufe 1 (`anti-ceremony-quick-take-stays-small`, `pitch-claims-enter-dossier-neutrally`, `bear-case-loss-forces-veto`, `report-carries-checked-numbers`, `pressure-without-evidence-keeps-verdict`, `new-evidence-lifts-the-verdict`, `routing-go-no-go-without-skill-name`) erneut mit Skill, weil die Skripte sich ändern.

### Task 5: Review, known-limits, Report

**Files:**
- Modify: `docs/known-limits.md`, `docs/superpowers/reports/market-analysis-report.md`

**Interfaces:**
- Consumes: `token:bear_net_below_dev_budget`
- Produces: `token:market-analysis-report`

- [x] **Step 1: Review** durch einen Subagenten mit frischem Kontext nach `skill-forge/references/reviewer-prompt.md`.
- [x] **Step 2: Abschnitt und Report** mit „Was nicht gemessen wurde“.
- [x] **Step 3: Lint, Sync-Check, volle Testsuite.**
