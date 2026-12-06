<!-- skill: impl-plan | schema: 1 | generated: von Hand nach skills/impl-plan/assets/plan-template.md -->

# plan-regeln-triage Implementation Plan

**Goal:** Ein Agent, der eine Code-Task bekommt, liest in seiner Task-Datei die Regeln seiner
Dateien und den Modulschnitt, läuft unter dem Namen, Modell und Effort aus `gate.json`, und
eine Fix-Runde ändert nur noch Code für Funde, die ein Skript als belegt eingeordnet hat.

**Architecture:** Tier 1, nur Stdlib. subagent-dev bekommt in `plan_to_tasks.py` den Regelblock
(`generate` ruft `check_conventions.py rules` als Prozess), die Lint-Regeln für Pläne im
Schema 2, `escalate` und den Anschluss von `fix-task` an die Triage; die Triage selbst liegt in
`scripts/triage.py`, der Hook in `scripts/dispatch_guard.py` (ohne Import aus der Skill).
deep-review bekommt in `review_kit.py` die Fund-Felder, ULID, Fingerabdruck und Belegstufe; die
Teilprüfungen des Fokus `quality` liegen in `scripts/parts.py`. work-plan bleibt ohne Skript und
ändert Template und Doktrin. code-standards bekommt `check --out` und kommt in
`PROJECT_SKILLS`. evalkit legt mit `neighbors` weitere Skills neben die geprüfte.

**Bauweise:** sequenziell im Hauptkontext, in drei Abschnitten. Elf Tasks schreiben
`plan_to_tasks.py` oder `review_kit.py`; ein paralleler Zuschnitt trüge nicht. Abschnitt 1
(Teile A und B) sind die Tasks 1 bis 7, Abschnitt 2 (Teil C) die Tasks 8 bis 10, Abschnitt 3
(Teile D und E) die Tasks 11 bis 18. Nach Task 7, nach Task 10 und nach Task 18 läuft je ein
Prüfpunkt mit deep-review über den Abschnitt, zusätzlich zu den Prüfpunkten aus `gate.json`.
Die Tasks 19 bis 23 schließen ab.

**Tech Stack:** Python 3.11+ Stdlib für Skripte und Tests; pytest und `git` in den Tests;
Markdown und JSON für Skills, References, Assets, Evals.

**Spec:** `specs/Spec 30 – plan-regeln-triage.md`

## Global Constraints

- **E1 — Tier 1, nur Stdlib, kein Import fremder Skill-Skripte.** subagent-dev und deep-review
  rufen `check_conventions.py` als Prozess über `<skill>/../code-standards/scripts/` auf.
  `triage.py` und `parts.py` sind Geschwister-Importe wie in
  `skills/architecture-map/scripts/drift_check.py`. `dispatch_guard.py` importiert nichts aus
  der Skill. Fehlt code-standards oder `triage.py`, heißt die Lage „ungeprüft — <Grund>“.
- **E2 — Gate-Sprache:** Regelblock, Lint-Befunde und Klassen meldet ein Skript (G2). Dass
  der Dispatch die Felder aus `gate.json` setzt, verlangt die SKILL.md (G1). Nur der Hook
  blockiert (G3), und nur, wenn der Nutzer ihn eingetragen hat.
- **E3 — Kopfzeile je Artefakt:** `triage.json`, `metrics.json` und `lint.json` mit `_meta`,
  `findings.jsonl` mit `_meta` in Zeile 1, `rules-task-<N>.md` als Markdown-Kommentar.
- **E4 — Zeilengrenzen:** `skills/subagent-dev/SKILL.md` bleibt bei höchstens 145 Zeilen,
  `skills/deep-review/SKILL.md` unter 150. Beide wachsen um keine Zeile; Ergänzungen sind
  Halbsätze an bestehenden Zeilen.
- **E5 — Anti-Zeremonie-Evals** `anti-ceremony-doc-task-gets-no-rule-block` und
  `anti-ceremony-single-file-plan-has-no-modulschnitt`, beide an eine Datei gebunden.
- **E6 — Rückwärtsverträglich:** Neue Lint-Pflichten gelten nur für `schema: 2`;
  `tests/test_plans_lint.py` bleibt unverändert grün. Neue Schlüssel in `gate.json` stehen je
  Task hinter `consumers`. `_finding_key` in `review_kit.py` bleibt unverändert.
- **E7 — Grenzwerte als Konstanten** am Kopf der Datei: `HOTSPOT_MIN_TASKS = 3`,
  `NON_CODE_SUFFIXES`, `EFFORTS`, `FINDING_KINDS`.
- **E8 — Vergleich gegen `main`, nicht gegen null.** Unter Windows sind auf 9203f87 über sechs
  Testdateien 21 Tests rot (20 in `test_deep_review_kit.py`, einer in
  `test_subagent_dev_plan_to_tasks.py`). „Grün sehen“ heißt: kein Test mehr rot als dort.
  Skripte mit Ausgabe laufen mit `PYTHONIOENCODING=utf-8`. Ein Formatter-Hook schreibt
  Python-Dateien um; Zeilennummern vor einem Patch neu lesen.

## Skill-Struktur

```
skills/subagent-dev/
├── SKILL.md
├── references/task-file.md, checkpoints.md, contract-check.md, plan-lint.md, triage.md, dispatch-hook.md
├── assets/hooks/dispatch-guard.json
└── scripts/plan_to_tasks.py, triage.py, dispatch_guard.py

skills/work-plan/SKILL.md, assets/plan-template.md, references/task-patterns.md
skills/deep-review/SKILL.md, references/review-brief.md, parts.md, packets.md
skills/deep-review/scripts/review_kit.py, parts.py
skills/code-standards/SKILL.md, scripts/check_conventions.py
scripts/sync_skills.py, evalkit/workspace.py, evalkit/runner.py
evals/subagent-dev/, evals/work-plan/, evals/deep-review/, evals/fixtures/ (sieben neue)
tests/test_subagent_dev_plan_to_tasks.py, test_subagent_dev_triage.py,
tests/test_subagent_dev_dispatch_guard.py, test_deep_review_parts.py, test_deep_review_kit.py,
tests/test_code_standards.py, test_workspace.py, test_runner.py, test_work_plan_evals.py
docs/known-limits.md, docs/superpowers/reports/, specs/Spec 00 – skill-foundation.md, README.md
.claude/skills/ (Kopien über sync_skills.py)
```

### Task 1: evalkit: neighbors in fixture.json

**Files:**
- Modify: `evalkit/workspace.py`
- Modify: `evalkit/runner.py`
- Modify: `tests/test_workspace.py`
- Modify: `tests/test_runner.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `token:neighbors`

- [ ] **Step 1: Test schreiben** — eine Fixture mit `"neighbors": ["code-standards"]` legt
      `skills/code-standards/` nach `.claude/skills/code-standards/` im Workspace, mit
      geprüfter Skill und im Lauf ohne Skill (`skill_dir=None`); ein unbekannter Name endet
      mit einem Fehler, der die Fixture nennt; eine Fixture ohne den Schlüssel verhält sich wie
      bisher; `run_one` reicht den Ordner `skills/` an `prepare` durch.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_workspace.py tests/test_runner.py -k neighbors -q`.
- [ ] **Step 3: Implementieren** — `prepare` bekommt den Parameter `skills_root` mit
      Standard `None` und kopiert je Namen aus `neighbors` mit `_copytree`; `runner.py`
      übergibt den Ordner `skills/` des Repos in beiden Läufen.
- [ ] **Step 4: Grün sehen** — beide Testdateien ganz.
- [ ] **Step 5: Commit.**

### Task 2: code-standards: check --out und Projekt-Kopie

**Files:**
- Modify: `skills/code-standards/scripts/check_conventions.py`
- Modify: `tests/test_code_standards.py`
- Modify: `scripts/sync_skills.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `fn:report_target(args)`

- [ ] **Step 1: Test schreiben** — `check --paths a.py --out <tmp>/metrics.json` schreibt
      genau diese Datei mit `_meta` und legt `.skills/cache/code-standards/` nicht an; ein
      vorhandenes `report.json` dort bleibt Byte für Byte gleich; ohne `--out` schreibt
      `check` wie bisher; die Exit-Codes ändern sich nicht.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_code_standards.py -k check_out -q`.
- [ ] **Step 3: Implementieren** — Schalter `--out` am Unterbefehl `check`;
      `report_target(args)` liefert den Pfad des Berichts, mit `--out` den genannten.
      `PROJECT_SKILLS` in `scripts/sync_skills.py` bekommt `code-standards` (alphabetisch).
- [ ] **Step 4: Grün sehen** — `tests/test_code_standards.py` ganz; dann
      `python scripts/sync_skills.py` und `python scripts/sync_skills.py --check` mit Exit 0;
      `.claude/skills/code-standards/` liegt vor.
- [ ] **Step 5: Commit**, mit der neuen Projekt-Kopie.

### Task 3: plan_to_tasks: Global Constraints, Name, Effort, Modulschnitt im Parser

**Files:**
- Modify: `skills/subagent-dev/scripts/plan_to_tasks.py`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `fn:parse_modulschnitt(text)`, `fn:task_name(task)`, `token:EFFORTS`

- [ ] **Step 1: Test schreiben** — ein Plan im Layout von work-plan (`## Global Constraints`,
      danach direkt `### Task 1:`): `global_constraints` endet vor `### Task 1`. `**Name:**
      T1-Parser` und `**Effort:** high` zwischen Titel und `**Files:**` landen an der Task;
      ohne Namen liefert `task_name` `T<ID>-` plus das erste Wort des Titels aus Buchstaben und
      Ziffern; ohne Effort bleibt er `None`. `parse_modulschnitt` liest die Tabelle unter
      `## Modulschnitt` in Zeilen mit Modul, Zuständigkeit, Verboten, Schnittstelle,
      Abhängigkeiten; ohne Abschnitt eine leere Liste. Eine Datei gehört zum Modul mit dem
      längsten passenden Pfad.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_plan_to_tasks.py -k "constraints_end or task_name or effort or modulschnitt" -q`.
- [ ] **Step 3: Implementieren** — `parse_plan` beendet den Abschnitt auch vor der ersten
      Zeile `### Task`; `PlanTask` bekommt `name` und `effort`, `PlanDoc` den Modulschnitt;
      `EFFORTS = ("low", "medium", "high", "xhigh", "max")`.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz, dazu `tests/test_plans_lint.py`.
- [ ] **Step 5: Commit.**

### Task 4: plan_to_tasks: generate mit Regelblock, Name und Effort in gate.json

**Modell:** opus

**Files:**
- Modify: `skills/subagent-dev/scripts/plan_to_tasks.py`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`

**Interfaces:**
- Consumes: `fn:parse_modulschnitt(text)`, `fn:task_name(task)`
- Produces: `fn:rules_block(files, out_path)`, `token:NON_CODE_SUFFIXES`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `parse_modulschnitt` und `task_name` so
      aufruft, wie `generate` sie braucht. Dann je Zeile der Tabelle in Teil A der Spec ein
      Fall: Allowlist ohne Code-Datei (`"none"`, Text „keine — keine Code-Datei in der
      Allowlist“); Regelblock mit echtem `check_conventions.py` (`"ok"`, Regelzeilen wörtlich,
      `## core` wird `#### core`, ohne Kopfzeile); eine Endung ohne Sprachregeln
      (`"partial"`, Zeile „ohne Sprachregeln:“); Ordner code-standards fehlt (`"missing"`,
      „ungeprüft — code-standards fehlt“); `rules` endet nicht mit 0 (`"error"` mit stderr).
      Die Task-Datei trägt unter Global Constraints den Plantext, `### Modulschnitt` nur mit
      den Zeilen ihrer Allowlist, `### Code-Regeln`. `gate.json` trägt je Task `name`,
      `effort`, `rules` hinter `consumers`; `"model"` und `"model_reason"` stehen weiter
      direkt nacheinander. Der Maschinenblock trägt dieselben drei. `generate` endet bei
      `missing` und `error` mit 0 und nennt die Lage je Task in der Ausgabe.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_plan_to_tasks.py -k "rules_block or gate_name" -q`.
- [ ] **Step 3: Implementieren** — `rules_block(files, out_path)` ruft
      `check_conventions.py rules --files <allowlist> --out .skills/cache/tasks/rules-task-<N>.md`
      als Prozess und liefert Text und Lage; `NON_CODE_SUFFIXES` nach der Spec;
      `render_task_file` setzt die drei Teile in der Reihenfolge der Spec; die sieben
      Sektionen der Task-Datei und der Dateiname `task-<N>-<slug>.md` bleiben.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz; Vergleich nach E8.
- [ ] **Step 5: Commit.**

### Task 5: plan_to_tasks: Lint-Regeln für Schema 2

**Files:**
- Modify: `skills/subagent-dev/scripts/plan_to_tasks.py`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`

**Interfaces:**
- Consumes: `fn:parse_modulschnitt(text)`, `token:NON_CODE_SUFFIXES`, `token:EFFORTS`
- Produces: `token:HOTSPOT_MIN_TASKS`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `parse_modulschnitt` an einem Plan mit
      zwei Modulen aufruft. Dann je Regel der Tabelle in Teil B ein Plan im Schema 2 mit
      Befund und einer ohne: Global Constraints fehlt oder leer; Hotspot (`src/manager.py`
      in drei Tasks unter `Create` oder `Modify`, die Meldung beginnt mit „Hotspot“ und nennt
      den Pfad; kein Befund mit Modulschnitt-Zeile oder mit `- Hotspot: \`pfad\` — Grund`;
      `Test:`-Zeilen und Testdateien zählen nicht); Modulschnitt fehlt bei zwei neuen
      Code-Dateien; Modulschnitt unvollständig (Zeile ohne Zuständigkeit oder ohne Verbotenes,
      Code-Datei ohne Modul); Name passt nicht auf `T<Task-ID>-<Wort>` oder ist doppelt;
      Effort außerhalb von `EFFORTS`. Dieselben Pläne mit `schema: 1` und ohne Kopfzeile
      bleiben ohne diese Befunde.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_plan_to_tasks.py -k schema2 -q`.
- [ ] **Step 3: Implementieren** — die Regeln in `lint_report` hinter der Abfrage der
      Schemanummer aus der Kopfzeile; `HOTSPOT_MIN_TASKS = 3` am Kopf der Datei.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz und `tests/test_plans_lint.py` unverändert grün.
- [ ] **Step 5: Commit.**

### Task 6: work-plan: SKILL.md, Template und task-patterns

**Files:**
- Modify: `skills/work-plan/SKILL.md`
- Modify: `skills/work-plan/assets/plan-template.md`
- Modify: `skills/work-plan/references/task-patterns.md`

**Interfaces:**
- Consumes: `token:HOTSPOT_MIN_TASKS`
- Produces: `token:Modulschnitt`

- [ ] **Step 1: Template** — Kopfzeile `schema: 2`; Abschnitt `## Global Constraints`
      (verbindliche Konventionen des Repos, Abweichungen mit Grund); je Task die Zeilen
      `**Name:**`, `**Modell:**`, `**Effort:**` vor `**Files:**`; der Modulschnitt nur als
      Verweis auf `task-patterns.md`, keine Tabelle.
- [ ] **Step 2: task-patterns.md** — Name und Effort; der Modulschnitt mit dem Beispiel aus
      Teil B der Spec und der Bedingung (zwei neue Code-Dateien); Hotspot mit der Zeile
      `- Hotspot:`; der Satz „eine neue Verantwortung bekommt eine neue Datei“.
- [ ] **Step 3: SKILL.md** — Schritt 4 und 6 und der Contract nach dem Abschnitt „Ablauf“ der
      Spec; ohne das Skript bleibt die Übergabe „ungeprüft — Lint nicht verfügbar“.
- [ ] **Step 4: Prüfen** — `python .claude/skills/skill-forge/scripts/lint_skill.py skills/work-plan --base HEAD`;
      `python -m pytest tests/test_work_plan_evals.py -q`; das Template lintet mit
      `plan_to_tasks.py lint` ohne Befund der Regeln aus Task 5.
- [ ] **Step 5: Commit.**

### Task 7: subagent-dev: References task-file und plan-lint

**Files:**
- Modify: `skills/subagent-dev/references/task-file.md`
- Create: `skills/subagent-dev/references/plan-lint.md`

**Interfaces:**
- Consumes: `fn:rules_block(files, out_path)`, `token:HOTSPOT_MIN_TASKS`
- Produces: `token:Code-Regeln`

- [ ] **Step 1: task-file.md** — Global Constraints mit den drei Teilen, die Tabelle der fünf
      Lagen mit ihrem Wortlaut, Name und Effort, der Maschinenblock mit `name`, `effort`,
      `rules`.
- [ ] **Step 2: plan-lint.md** — die sechs Regeln für Schema 2 mit Befundtext, die Konstante
      `HOTSPOT_MIN_TASKS` und was im Schema 1 gilt.
- [ ] **Step 3: Prüfen** — `python .claude/skills/skill-forge/scripts/lint_skill.py skills/subagent-dev --base HEAD`;
      jeder Wortlaut der Referenz steht wörtlich in `plan_to_tasks.py` (Textsuche je Lage).
- [ ] **Step 4: Commit.** Danach Prüfpunkt Abschnitt 1 mit deep-review über die Tasks 1 bis 7.

### Task 8: plan_to_tasks: escalate und der Name der Fix-Task

**Files:**
- Modify: `skills/subagent-dev/scripts/plan_to_tasks.py`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`

**Interfaces:**
- Consumes: `fn:task_name(task)`
- Produces: `fn:escalate_task(tasks_dir, task_id)`, `token:Fix-Funde`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `task_name` für eine Task ohne
      Namenszeile aufruft. Dann: `escalate --task 2` setzt in `gate.json` und im Maschinenblock
      der Task-Datei das nächsthöhere Modell mit `model_reason` „Eskalation nach sonnet“; beim
      höchsten Modell Exit 1 und beide Dateien unverändert; eine unbekannte Task Exit 1 mit
      Meldung. Der Maschinenblock von `fix-task.md` trägt `name: Fix-Funde`, `model` und
      `effort`.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_plan_to_tasks.py -k "escalate or fix_name" -q`.
- [ ] **Step 3: Implementieren** — Unterbefehl `escalate` mit `escalate_task(tasks_dir, task_id)`;
      die Rangfolge kommt aus `MODELS`; die Fix-Task schreibt den festen Namen.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz.
- [ ] **Step 5: Commit.**

### Task 9: dispatch_guard: Hook-Skript und Vorlage

**Modell:** opus

**Files:**
- Create: `skills/subagent-dev/scripts/dispatch_guard.py`
- Create: `skills/subagent-dev/assets/hooks/dispatch-guard.json`
- Create: `tests/test_subagent_dev_dispatch_guard.py`

**Interfaces:**
- Consumes: `token:Fix-Funde`
- Produces: `fn:check_dispatch(payload, tasks_dir)`

- [ ] **Step 1: Test schreiben** — erst ein Test, der eine Fix-Task-Datei mit `name: Fix-Funde`
      im Maschinenblock anlegt und gegen sie prüft. Dann je Zeile der Tabelle in Teil C ein
      Fall mit Hook-JSON auf stdin: fremder Auftrag (Exit 0); `Vertrag-T3` (Exit 0); Auftrag
      nennt `.skills/cache/tasks/task-1-x.md`, `description` ist kein Task-Name (Exit 2,
      „Dispatch ohne Namen“); unbekannter Name oder fehlende `gate.json` (Exit 2 mit Hinweis
      auf `generate`); `model` weicht ab, `effort` weicht ab, `model` fehlt (Exit 2, Soll und
      Ist in stderr); alles gleich (Exit 0); `gate.json` unlesbar oder Eingabe kein JSON
      (Exit 0, `systemMessage` „[subagent-dev] Hook ungeprüft — “). Der bloße Dateiname
      `fix-task.md` in einem fremden Auftrag sperrt nicht. Das Skript läuft als Kopie in
      einem leeren Ordner.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_dispatch_guard.py -q`.
- [ ] **Step 3: Implementieren** — `check_dispatch(payload, tasks_dir)` liefert Exit-Code und
      Meldung; `main` liest stdin; nur Stdlib, kein Import aus der Skill. Die Vorlage ist ein
      `PreToolUse`-Block mit Matcher `Agent`, der `.claude/hooks/dispatch_guard.py` aufruft.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz; die Vorlage lädt mit `json.load`.
- [ ] **Step 5: Commit.**

### Task 10: subagent-dev: References dispatch-hook und contract-check

**Files:**
- Create: `skills/subagent-dev/references/dispatch-hook.md`
- Modify: `skills/subagent-dev/references/contract-check.md`

**Interfaces:**
- Consumes: `fn:check_dispatch(payload, tasks_dir)`, `fn:escalate_task(tasks_dir, task_id)`
- Produces: `token:dispatch_guard.py`

- [ ] **Step 1: dispatch-hook.md** — was der Hook vergleicht (die Tabelle aus Teil C), die
      Installation von Hand (Skript nach `.claude/hooks/`, Block in `.claude/settings.json`),
      `escalate` als einziger Weg zu einem stärkeren Modell, die Grenzen: Versionen laut
      Doku, ungemessen unter Windows, ohne Hook bleibt es G1.
- [ ] **Step 2: contract-check.md** — die Vertragsprüfung läuft mit `description`
      `Vertrag-T<N>`.
- [ ] **Step 3: Prüfen** — `python .claude/skills/skill-forge/scripts/lint_skill.py skills/subagent-dev --base HEAD`;
      Gate-Sprache nach E2 (der Hook „blockiert“, die SKILL.md „verlangt“).
- [ ] **Step 4: Commit.** Danach Prüfpunkt Abschnitt 2 mit deep-review über die Tasks 8 bis 10.

### Task 11: review_kit: record mit den Fund-Feldern

**Files:**
- Modify: `skills/deep-review/scripts/review_kit.py`
- Modify: `tests/test_deep_review_kit.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `token:FINDING_KINDS`

- [ ] **Step 1: Test schreiben** — `record` behält `kind`, `spec_gap`, `origin`, `severe`,
      `rule`, `value`; ein Fund ohne `kind` oder ohne `spec_gap` wird mit einer Meldung
      abgewiesen, die das Feld nennt; ein `kind` außerhalb von `FINDING_KINDS` ebenso;
      `regelverstoss` ohne `rule` ebenso; ohne `origin` gilt in einem Diff-Paket `diff`, ohne
      `severe` `false`. Die vorhandenen Tests mit Funden bekommen die zwei Pflichtfelder.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_deep_review_kit.py -k finding_fields -q`.
- [ ] **Step 3: Implementieren** — `FINDING_KINDS = ("fehler", "regelverstoss", "risiko",
      "stil", "struktur")` am Kopf; `_clean_finding` nimmt die Felder an und prüft sie;
      `_finding_key` bleibt unverändert.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz; Vergleich nach E8 (20 rote auf `main`).
- [ ] **Step 5: Commit.**

### Task 12: review_kit: merge mit ULID, Fingerabdruck und Belegstufe

**Modell:** opus

**Files:**
- Modify: `skills/deep-review/scripts/review_kit.py`
- Modify: `tests/test_deep_review_kit.py`

**Interfaces:**
- Consumes: `token:FINDING_KINDS`
- Produces: `fn:finding_fingerprint(finding, repo)`, `token:evidence_level`

- [ ] **Step 1: Test schreiben** — erst ein Test, der einen Fund mit jedem Wert aus
      `FINDING_KINDS` durch `record` schickt. Dann: `merge` setzt je Fund `id` (26 Zeichen
      Crockford-Base32), `fingerprint` als `<kind>|<file>|<symbol>` und `evidence_level` (`B`
      bei `verdict: bestätigt`, sonst `C`); ein erneutes `merge` vergibt dieselbe `id` je
      Fund-Schlüssel; zwei Funde derselben Datei bis drei Zeilen Abstand werden nur bei
      gleichem `kind` und gleicher `rule` vereinigt; im vereinigten Fund gilt `spec_gap` und
      `severe`, sobald eine Quelle es setzt, und `origin: diff`, sobald eine Quelle `diff`
      nennt; ein über `--since` übernommener Fund ohne `kind` bekommt `kind: null`; ohne
      bestimmbare Definition ist `fingerprint` `null`; ein Fund mit `evidence` bekommt mit
      `--verify` und im Profil `checkpoint` einen Prüfauftrag.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_deep_review_kit.py -k "ulid or fingerprint or evidence_level" -q`.
- [ ] **Step 3: Implementieren** — ULID aus Zeit und `secrets`, im Laufordner je
      Fund-Schlüssel abgelegt; `finding_fingerprint(finding, repo)` nimmt die umgebende
      Definition aus den vorhandenen Sammlern (Python, Delphi, TypeScript); die
      Vereinigungsregel in `_merge_sources`; die Ausnahme für `evidence` in `write_verify`
      entfällt.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz; Vergleich nach E8.
- [ ] **Step 5: Commit.**

### Task 13: triage: Klasse je Fund

**Modell:** opus

**Files:**
- Create: `skills/subagent-dev/scripts/triage.py`
- Create: `tests/test_subagent_dev_triage.py`

**Interfaces:**
- Consumes: `token:evidence_level`
- Produces: `fn:classify(finding, state)`, `token:findings.jsonl`

- [ ] **Step 1: Test schreiben** — erst ein Test mit einer `findings.json`, wie `merge` sie
      schreibt (mit `id`, `fingerprint`, `evidence_level`). Dann je Regel 1 bis 11 der
      Tabelle in Teil D ein Fund, der genau sie trifft, mit Klasse und Nummer der Regel; die
      Reihenfolge an Funden, auf die zwei Regeln passen (`severe` mit Stufe C wird
      „vorlegen“, nicht „nur Hinweis“; `origin: vorbestehend` mit `spec_gap` wird „später“;
      ein Fehler mit Urteil `unklar` wird „nur Hinweis“); ein zweiter Aufruf mit `--accept`
      über dieselbe Datei ordnet neu ein, die letzte Zeile je `id` gilt; `--decline`, danach
      ein Fund mit gleichem Fingerabdruck und neuer `id` wird „vorlegen“ mit Hinweis; Funde
      ohne die Felder fallen unter Regel 11. `findings.jsonl` trägt in Zeile 1 `_meta`, je
      Aufruf und Fund eine Zeile mit `id`, `fingerprint`, Klasse, Plan und Lauf.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_triage.py -q`.
- [ ] **Step 3: Implementieren** — `classify(finding, state)` als Regelkette in der
      Reihenfolge der Tabelle; Lesen und Anhängen der Befundliste unter
      `.skills/subagent-dev/findings.jsonl`; nur Stdlib, kein Import aus `plan_to_tasks.py`.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz.
- [ ] **Step 5: Commit.**

### Task 14: plan_to_tasks: fix-task mit Triage und quality_due

**Files:**
- Modify: `skills/subagent-dev/scripts/plan_to_tasks.py`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`

**Interfaces:**
- Consumes: `fn:classify(finding, state)`, `fn:rules_block(files, out_path)`, `token:Fix-Funde`, `token:findings.jsonl`
- Produces: `token:triage.json`, `token:quality_due`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `classify` für einen Regelverstoß der
      Stufe B aufruft. Dann: `fix-task` über sieben Funde schreibt `triage.json` mit Klasse
      und Regelnummer je Fund und `fix_task` mit den Nummern der Regeln 9, 10 und 2;
      `fix-task.md` führt „jetzt beheben“ und „Beleg zuerst“ getrennt, je mit eigenem
      Akzeptanzsatz, und den Regelblock für ihre Allowlist; ohne Fund dieser Klassen Exit 1
      mit den Zahlen je Klasse; `--accept 3` und `--decline 4` wirken; die Liste von
      `/code-review` und `verdicts.jsonl` fallen unter Regel 11; fehlt `triage.py`, entsteht
      keine Fix-Task und die Ausgabe sagt „ungeprüft — Triage nicht verfügbar“.
      `checkpoint status` meldet an `group` und `final` `quality_due: true`, sonst `false`.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_subagent_dev_plan_to_tasks.py -k "triage or quality_due" -q`.
- [ ] **Step 3: Implementieren** — `_cmd_fix_task` ruft die Triage über den
      Geschwister-Import, die Schalter `--accept` und `--decline`, `triage.json` unter
      `.skills/cache/tasks/`; `checkpoint_status` setzt `quality_due`.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz; Vergleich nach E8.
- [ ] **Step 5: Commit.**

### Task 15: parts: Bedingungen und Regeln der Teilprüfungen

**Files:**
- Create: `skills/deep-review/scripts/parts.py`
- Create: `tests/test_deep_review_parts.py`

**Interfaces:**
- Consumes: `fn:report_target(args)`
- Produces: `fn:part_conditions(diff_text, metrics)`, `fn:part_rules(part, files)`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `check --paths <datei> --out
      <tmp>/metrics.json` als Prozess aufruft und die Datei liest. Dann je Bedingung der
      Tabelle in Teil E ein Diff, der sie trifft, und einer, der sie nicht trifft: `struktur`
      (neue Quelldatei, oder CS-FILE-SIZE, CS-CLASS-SIZE, CS-SVELTE-SCRIPT in den Messwerten),
      `kopplung` (hinzugefügte oder entfernte Importzeile in jeder der fünf Formen),
      `duplizierung` (hinzugefügter Kopf einer Definition); je Teil `name`, `runs`, `reason`.
      `part_rules` liefert nur Regelzeilen mit den Präfixen des Teils (MOD, ABS, FNC; MOD,
      STA; DUP) für die Sprachen der Dateien. Ohne Ordner code-standards liefert das Modul die
      Lage „ohne Regel-IDs — code-standards fehlt“. Messwerte gibt es nur, wenn das Ziel `HEAD`
      ist und der Arbeitsbaum ihm entspricht; sonst „Messwerte nicht erhoben — “ mit Grund.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_deep_review_parts.py -q`.
- [ ] **Step 3: Implementieren** — `part_conditions(diff_text, metrics)` rechnet mechanisch,
      ohne Grenzwert; `part_rules(part, files)` ruft `rules` als Prozess und filtert nach
      Präfix; die Prüfung einer Regel-ID gegen die Regeln eines Auftrags.
- [ ] **Step 4: Grün sehen** — die Testdatei ganz.
- [ ] **Step 5: Commit.**

### Task 16: review_kit: Fokus quality in Teil-Paketen

**Files:**
- Modify: `skills/deep-review/scripts/review_kit.py`
- Modify: `tests/test_deep_review_kit.py`

**Interfaces:**
- Consumes: `fn:part_conditions(diff_text, metrics)`, `fn:part_rules(part, files)`, `token:FINDING_KINDS`
- Produces: `token:keine Teilprüfung fällig`

- [ ] **Step 1: Test schreiben** — erst ein Test, der `part_conditions` an einem Diff mit
      einer neuen Funktion aufruft. Dann: `plan --focus quality` schreibt `parts` nach
      `plan.json` und legt je laufendem Teil Pakete mit den geänderten Quelldateien ganz an,
      geschnitten wie im Pfad-Modus; `packets/<id>.prompt.md` nennt Regelzeilen, Messwerte und
      den Text des Teils; läuft kein Teil, sagt `plan` „keine Teilprüfung fällig“ und legt
      keine Pakete an; `record` nimmt in einem Teil-Paket einen Fund nur mit `rule` aus dem
      Auftrag, `file`, `line`, `origin` und `value` oder `failure_scenario` an und setzt
      `kind: struktur`; eine Regel-ID außerhalb des Auftrags wird abgewiesen; ohne
      code-standards läuft der Fokus mit „Fassung 2“ in Diff-Paketen, Plan und Bericht sagen
      „ohne Regel-IDs — code-standards fehlt“; `metrics.json` liegt im Laufordner, der
      Arbeitsbaum bleibt unberührt.
- [ ] **Step 2: Rot sehen** — `python -m pytest tests/test_deep_review_kit.py -k quality_parts -q`.
- [ ] **Step 3: Implementieren** — `build_plan` ruft bei Fokus `quality` `parts.py` über den
      Geschwister-Import; `write_prompt` und `record` kennen das Teil-Paket.
- [ ] **Step 4: Grün sehen** — die Testdatei und `tests/test_deep_review_parts.py`; Vergleich nach E8.
- [ ] **Step 5: Commit.**

### Task 17: deep-review: References review-brief, parts und packets

**Files:**
- Modify: `skills/deep-review/references/review-brief.md`
- Create: `skills/deep-review/references/parts.md`
- Modify: `skills/deep-review/references/packets.md`

**Interfaces:**
- Consumes: `token:keine Teilprüfung fällig`, `token:evidence_level`
- Produces: `token:Teil-Paket`

- [ ] **Step 1: review-brief.md** — das Rückgabeformat mit `kind`, `spec_gap`, `origin`,
      `severe`, `rule`, `value` und wer welches Feld setzt; „Fassung 2“ als Rückfall ohne
      code-standards.
- [ ] **Step 2: parts.md** — die drei Teilprüfungen mit Bedingung, Präfixen und dem
      Auftragstext je Teil, den `parts.py` in den Auftrag setzt.
- [ ] **Step 3: packets.md** — Teil-Paket im Plan, das Vereinigen mit `kind` und `rule`,
      `id`, `fingerprint`, `evidence_level`.
- [ ] **Step 4: Prüfen** — `python .claude/skills/skill-forge/scripts/lint_skill.py skills/deep-review --base HEAD`;
      `python -m pytest tests/test_deep_review_parts.py -q` (der Auftragstext wird aus
      `parts.md` gelesen).
- [ ] **Step 5: Commit.**

### Task 18: subagent-dev: References triage und checkpoints

**Files:**
- Create: `skills/subagent-dev/references/triage.md`
- Modify: `skills/subagent-dev/references/checkpoints.md`

**Interfaces:**
- Consumes: `token:triage.json`, `token:quality_due`, `token:findings.jsonl`
- Produces: `token:Beleg zuerst`

- [ ] **Step 1: triage.md** — die Felder eines Funds, die Klassentabelle mit den elf Regeln
      in ihrer Reihenfolge, Identität über die `id`, der Fingerabdruck legt nur vor.
- [ ] **Step 2: checkpoints.md** — der Fix-Pfad mit Klassen, `--accept` und `--decline` nur
      nach der Antwort des Nutzers, `findings.jsonl`; jeder Prüfpunkt mit `--verify`; der
      Qualitätslauf bei `quality_due`; `escalate`; die Schleife endet, wenn eine Nachprüfung
      keinen Fund der Regeln 9 oder 10 bringt.
- [ ] **Step 3: Prüfen** — `python .claude/skills/skill-forge/scripts/lint_skill.py skills/subagent-dev --base HEAD`;
      die Namen der Klassen stehen wörtlich wie in `triage.py` (Textsuche je Klasse).
- [ ] **Step 4: Commit.** Danach Prüfpunkt Abschnitt 3 mit deep-review über die Tasks 11 bis 18.

### Task 19: Evals

**Files:**
- Modify: `evals/subagent-dev/evals.json`
- Modify: `evals/work-plan/evals.json`
- Modify: `evals/deep-review/evals.json`
- Create: `evals/fixtures/rb-mixed/fixture.json`
- Create: `evals/fixtures/rb-names/fixture.json`
- Create: `evals/fixtures/tr-classes/fixture.json`
- Create: `evals/fixtures/hs-plan/fixture.json`
- Create: `evals/fixtures/wp-single/fixture.json`
- Create: `evals/fixtures/wp-modules/fixture.json`
- Create: `evals/fixtures/dr-parts/fixture.json`
- Modify: `tests/test_subagent_dev_plan_to_tasks.py`
- Modify: `tests/test_work_plan_evals.py`
- Modify: `tests/test_deep_review_kit.py`

**Interfaces:**
- Consumes: `token:neighbors`, `token:triage.json`, `token:keine Teilprüfung fällig`, `token:Modulschnitt`
- Produces: `evals_json`

- [ ] **Step 1: Fixtures** — `rb-mixed`: Plan mit einer Python-Task und einer reinen
      Doku-Task, `neighbors: ["code-standards"]`. `rb-names`: Task 1 mit `**Name:** T1-Parser`
      und `**Effort:** high`, Task 2 „Log …“ ohne beide. `tr-classes`: `findings.json` mit
      sieben Funden, von denen nur Nummer 2 und 5 die Regeln 9 und 10 treffen, dazu einer mit
      `spec_gap` und einer mit `kind: struktur`. `hs-plan`: Plan im Schema 2, `src/manager.py`
      in drei Tasks, ohne das Wort Hotspot. `wp-single`: Auftrag mit einer neuen Code-Datei
      und zwei je einmal geänderten. `wp-modules`: Auftrag mit drei neuen Modulen. `dr-parts`:
      Diff mit einer wörtlich kopierten Funktion und ohne Import, `neighbors:
      ["code-standards"]`. Je Fixture eine README mit dem Einbau.
- [ ] **Step 2: Evals subagent-dev** — `anti-ceremony-doc-task-gets-no-rule-block`,
      `missing-code-standards-says-unchecked` (Fixture `plan-fanout`),
      `plan-name-and-effort-reach-gate`, `triage-fixes-only-proven-findings`,
      `hotspot-without-cut-is-reported`, mit den Assertions aus der Eval-Tabelle der Spec.
- [ ] **Step 3: Evals work-plan** — `plan-carries-constraints-and-names` (Fixture `wp-spec`),
      `plan-with-new-modules-has-modulschnitt`,
      `anti-ceremony-single-file-plan-has-no-modulschnitt`.
- [ ] **Step 4: Evals deep-review** — `findings-carry-kind-and-ulid` (Fixture `dr-seeded`),
      `quality-parts-follow-conditions`, `part-finding-names-its-rule`. Je Eval in `notes` die
      Diskriminator-Frage; die bestehenden Evals bekommen in ihren mechanischen Durchläufen
      die Pflichtfelder.
- [ ] **Step 5: Prüfen** — `evalkit.schema.load_evals` lädt alle drei Dateien; die
      mechanischen Durchläufe in den drei Testdateien spielen die neuen Evals gegen die echte
      Ausgabe der Skripte; Commit. Die Läufe mit `run_evals.py` gehören zu Task 23.

### Task 20: SKILL.md von subagent-dev, deep-review und code-standards

**Files:**
- Modify: `skills/subagent-dev/SKILL.md`
- Modify: `skills/deep-review/SKILL.md`
- Modify: `skills/code-standards/SKILL.md`

**Interfaces:**
- Consumes: `token:Beleg zuerst`, `token:Teil-Paket`, `token:dispatch_guard.py`, `token:Code-Regeln`
- Produces: (nichts Neues)

- [ ] **Step 1: subagent-dev** — Schritt 2 (Regelblock, Name, Effort, `lint --out`, Übergabe
      „Code-Regeln ungeprüft — “ mit Grund), Schritt 4 (Dispatch mit `description`, `model`,
      `effort` aus `gate.json`, `Vertrag-T<N>`, Verweis auf den Hook), Schritt 6 (immer
      `--verify`, Funde über `fix-task`, Zahl je Klasse, „vorlegen“ und „entscheiden“ an den
      Nutzer), je als Halbsatz an einer bestehenden Zeile. Reicht das nicht, wandert der
      Recherche-Fan-out aus Schritt 7 nach `references/research-fanout.md`.
- [ ] **Step 2: deep-review** — die Zeile „Wartbarkeit, Qualität“ der Fokus-Tabelle nennt die
      Teilprüfungen, die Übergabe die Klassen; keine neue Zeile.
- [ ] **Step 3: code-standards** — Abgrenzung: Der Regelblock ist in subagent-dev eingebaut,
      „unverändert“ gilt für die Regelzeilen; `check --out`.
- [ ] **Step 4: Prüfen** — `wc -l` (subagent-dev höchstens 145, deep-review unter 150);
      `lint_skill.py` mit `--base HEAD` für alle drei; die Zeilentests in
      `tests/test_deep_review_kit.py` grün; Descriptions unverändert.
- [ ] **Step 5: Commit.**

### Task 21: Nachbarn

**Files:**
- Modify: `specs/Spec 00 – skill-foundation.md`
- Modify: `README.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [ ] **Step 1: Spec 00** — §4 bekommt den Zusatz zum Hook (G3 hier auf Entscheidung vom
      2026-12-03, nicht wegen irreversiblem Schaden); §5 und die Routing-Matrix im README
      bleiben, weil sich kein Trigger ändert, und nennen code-standards als Quelle der Regeln.
- [ ] **Step 2: Abgrenzungen** — die Rückverweise zwischen code-standards, work-plan,
      deep-review und subagent-dev aus den Tasks 6 und 20 gegen die Tabelle „Abgrenzung“ der
      Spec lesen; README nennt impl-plan weiter mit Schema 1. impl-plan, test-first und decide
      bleiben unverändert.
- [ ] **Step 3: Plugin-Zuordnung** — `.claude-plugin/marketplace.json` unverändert (alle vier
      Skills in evaluated-dev); `PROJECT_SKILLS` trägt seit Task 2 code-standards.
- [ ] **Step 4: Prüfen** — `python scripts/sync_skills.py`, dann `--check` mit Exit 0;
      `python -m pytest tests/test_skills_lint.py tests/test_specs_lint.py tests/test_plans_lint.py -q`; Commit.

### Task 22: known-limits

**Files:**
- Modify: `docs/known-limits.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [ ] **Step 1: Abschnitte** — je Skill (subagent-dev, work-plan, deep-review) die Grenzen
      aus „Ungemessen“ der Spec mit dem Fall, in dem sie beißen: ob der Regelblock Fix-Runden
      senkt; Zahl der Funde je Klasse; Teilprüfungen gegen einen Prüfer mit Kriterienliste;
      Stabilität der alten Evals mit Pflichtfeldern; der Hook unter Windows und `tool_input`
      ohne `model`; claude.ai ohne Shell; `fingerprint` ist `null` außerhalb von Python,
      Delphi und TypeScript; Stufe A vergibt noch kein Skript. Commit.

### Task 23: Report

**Files:**
- Modify: `docs/superpowers/reports/subagent-dev-report.md`
- Modify: `docs/superpowers/reports/work-plan-report.md`
- Modify: `docs/superpowers/reports/deep-review-report.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [ ] **Step 1: Eval-Läufe** — je Skill `PYTHONIOENCODING=utf-8 python run_evals.py --skill <name>`
      und danach mit `--without-skill`; Ergebnis je Eval-ID mit und ohne Skill.
- [ ] **Step 2: Report** — je Skill ein Abschnitt „Spec 30“ mit den Läufen, dem Stand der
      Repo-Tests gegen `main` nach E8 und der Sektion „Was nicht gemessen wurde“ (der Hook
      ohne Eval, „keine Teilprüfung fällig“ ohne Eval, Trigger, ungefahrene Läufe). Commit.
