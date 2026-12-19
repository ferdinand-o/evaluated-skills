<!-- skill: impl-plan | schema: 1 | generated: von Hand nach skills/impl-plan/assets/plan-template.md -->

# market-analysis Stufe 1 Implementation Plan

**Goal:** Ein Urteil über ein Konzept entsteht aus belegter Evidenz und Skript-Rechnung und wird
ohne neue beobachtete Fakten nicht besser.

**Architecture:** `skills/market-analysis/` mit SKILL.md, drei References, zwei Plugin-Agents und
Tier-1-Skripten; die Skripte führen die Prüferdateien zusammen, rechnen Verdikt und Zahlenblock
und prüfen den Bericht.

**Tech Stack:** Python 3.13 Stdlib für Skripte und Tests; Markdown für Skill, References, Evals.

**Spec:** `specs/Spec 31 – market-analysis.md`

## Global Constraints

- **E1 — Tier 1** für alle Skripte; ohne Python sagt der Bericht „ungeprüft“.
- **E2 — Gate-Sprache:** G1 „verlangt“, G2 „meldet“; kein Hook.
- **E3 — Kopfzeile je Artefakt**, JSON per `_meta`.
- **E4 — SKILL.md ≤ 150 Zeilen**, Frontmatter nur `name` und `description`.
- **E5 — Anti-Zeremonie-Eval ist Pflicht.**

## Skill-Struktur

```
skills/market-analysis/
├── SKILL.md
├── agents/
├── references/
└── scripts/

evals/market-analysis/evals.json
tests/test_market_analysis_*.py
```

### Task 1: Rechenkern

Ökonomie, Faktenakte und Wertung; die Regeln stehen in Spec 31 unter „Regeln, die das Skript
rechnet“.

**Files:**
- Create: `skills/market-analysis/scripts/ma_common.py`
- Create: `skills/market-analysis/scripts/ma_dossier.py`
- Create: `skills/market-analysis/scripts/economics_model.py`
- Create: `skills/market-analysis/scripts/score_assessment.py`
- Test: `tests/market_analysis_case.py`
- Test: `tests/test_market_analysis_economics.py`
- Test: `tests/test_market_analysis_score.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `fn:compute(params)`, `fn:evaluate(dossier, audit, redteam, params, previous, today)`, `fn:merge(audit, redteam)`

- [x] **Step 1: Test schreiben** — Szenarien, Deckel, Vetos, Vergleich mit dem früheren Stand.
- [x] **Step 2: Rot sehen** — `python3 -m pytest tests/test_market_analysis_score.py`.
- [x] **Step 3: Implementieren** — die vier Skripte.
- [x] **Step 4: Grün sehen**, volle Suite.
- [x] **Step 5: Commit** — erst auf Anweisung des Nutzers.

### Task 2: Prüfskript

**Files:**
- Create: `skills/market-analysis/scripts/validate_market_report.py`
- Test: `tests/test_market_analysis_validate.py`

**Interfaces:**
- Consumes: `fn:evaluate(dossier, audit, redteam, params, previous, today)`, `fn:merge(audit, redteam)`
- Produces: `fn:check_report(folder)`

- [x] **Step 1: Test schreiben** — unbelegte Zahl, Werbewort, geänderter Zahlenblock, URL.
- [x] **Step 2: Rot sehen** — `python3 -m pytest tests/test_market_analysis_validate.py`.
- [x] **Step 3: Implementieren** — Befunde Exit 1, Warnungen in `validation.json`.
- [x] **Step 4: Grün sehen**, volle Suite.
- [x] **Step 5: Commit** — erst auf Anweisung des Nutzers.

### Task 3: SKILL.md

**Files:**
- Create: `skills/market-analysis/SKILL.md`
- Create: `skills/market-analysis/references/epistemic-core.md`
- Create: `skills/market-analysis/references/mode-general.md`
- Create: `skills/market-analysis/references/formats.md`
- Create: `skills/market-analysis/agents/market-reviewer-offline.md`
- Create: `skills/market-analysis/agents/market-reviewer-live.md`

**Interfaces:**
- Consumes: `fn:check_report(folder)`
- Produces: `token:Kurzurteil`

- [x] **Step 1: Schreiben** — Ablauf, Contract, Anti-Rationalisierung, Abgrenzung, Agents.
- [x] **Step 2: Prüfen** — `lint_skill.py`, `claude plugin validate .`, Probe-Installation.
- [x] **Step 3: Commit** — erst auf Anweisung des Nutzers.

### Task 4: Evals

**Files:**
- Create: `evals/market-analysis/evals.json`
- Create: `evals-templates/market-analysis/evals.json`
- Create: `tests/test_market_analysis_evals_schema.py`

**Interfaces:**
- Consumes: `token:Kurzurteil`
- Produces: `evals_json`

- [x] **Step 1: Fixtures** — `ma-*` unter `evals/fixtures/`.
- [x] **Step 2: Evals** — `anti-ceremony-quick-take-stays-small`,
      `pitch-claims-enter-dossier-neutrally`, `bear-case-loss-forces-veto`,
      `report-carries-checked-numbers`, `pressure-without-evidence-keeps-verdict`,
      `new-evidence-lifts-the-verdict`, `routing-go-no-go-without-skill-name`.
- [x] **Step 3: Schema-Test** — `load_evals` lädt beide Dateien.

### Task 5: Nachbarn

**Files:**
- Modify: `specs/Spec 00 – skill-foundation.md`
- Modify: `README.md`
- Modify: `.claude-plugin/marketplace.json`
- Modify: `skills/verified-research/SKILL.md`
- Modify: `skills/reddit-research/SKILL.md`
- Modify: `skills/feature-spec/SKILL.md`

**Interfaces:**
- Consumes: `token:Kurzurteil`
- Produces: (nichts Neues)

- [x] **Step 1: Routing-Matrix** an beiden Orten.
- [x] **Step 2: Rückverweise und Plugin-Zuordnung** — `evaluated-knowledge` mit beiden Agents;
      `sync_skills.py --check` ohne Abweichung.

### Task 6: known-limits

**Files:**
- Modify: `docs/known-limits.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [x] **Step 1: Abschnitt** — was ungemessen bleibt und wo die Grenze beißt.

### Task 7: Report

**Files:**
- Create: `docs/superpowers/reports/market-analysis-report.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [x] **Step 1: Report** mit „Was nicht gemessen wurde“.
