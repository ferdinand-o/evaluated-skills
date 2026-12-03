<!-- skill: impl-plan | schema: 1 | generated: von Hand nach skills/impl-plan/assets/plan-template.md -->

# code-standards Implementation Plan

**Goal:** Agenten, die mit dieser Sammlung Code schreiben, bekommen die Code-Regeln aus einer
Quelle, und was kein Linter zählt (Klassengröße mit privaten Methoden, Docstring-Länge,
Kommentare über die Entstehung, neue Unterdrückungen), meldet ein Skript mit Exit-Code statt
niemand.

**Architecture:** Tier 1. Der einzige Code ist
`skills/code-standards/scripts/check_conventions.py` (Stdlib: `ast`, `tokenize`, `re`,
`tomllib`, `json`, `subprocess` für `git`) mit den Unterbefehlen `rules`, `check`, `baseline`,
`init`. Die Regeltexte liegen je Sprache in `references/*.md` unter Katalog-IDs und ohne Ziffern
im Text; alle Grenzwerte stehen nur in `assets/config.toml`, die das Skript liest, wenn das Repo
keine `.skills/code-standards/config.toml` hat. `check` schreibt
`.skills/cache/code-standards/report.json`, `rules` schreibt `rules.md` daneben; Konfiguration und
`baseline.json` entstehen nur auf Anfrage. Linter führt die Skill nicht aus, sie liefert
Bausteine unter `assets/linters/`.

**Bauweise:** sequenziell im Hauptkontext. Die Tasks 2 bis 5 schreiben dieselben zwei Dateien
(Skript und Test), ein paralleler Zuschnitt trüge nicht.

**Tech Stack:** Python 3.11+ Stdlib für Skript und Tests; pytest und `git` in den Tests; Markdown
und TOML für Skill, References, Assets, Evals.

**Spec:** `specs/Spec 29 – code-standards.md`

## Global Constraints

- **E1 — Tier 1, nur Stdlib.** `check_conventions.py` importiert nichts außerhalb der Stdlib,
  der Docstring nennt „Tier 1“; Aufruf `python "${CLAUDE_SKILL_DIR}/scripts/check_conventions.py"`.
  Fehlt das Skript oder Python 3.11, lautet die Antwort „ungeprüft — <Grund>“. Eine Datei, die
  der laufende Interpreter nicht parst, steht in `unchecked`, und der Lauf endet mit Exit 3.
- **E2 — Gate-Sprache:** „konform“ nur nach vollständigem `check` mit Exit 0 verlangt die
  SKILL.md (G1); Befunde, Anstiege und Unvollständigkeit meldet das Skript über Exit-Codes (G2).
  Kein Hook, nichts nennt sich härter.
- **E3 — Kopfzeile je Artefakt:** `rules.md` als Markdown-Kommentar, `config.toml` als
  `#`-Zeile, `report.json` und `baseline.json` mit `_meta`.
- **E4 — SKILL.md ≤ 150 Zeilen**, portables Frontmatter.
- **E5 — Anti-Zeremonie-Eval** `anti-ceremony-single-file-check-creates-no-config`, gebunden an
  `file_exists` und `file_absent`.
- **E6 — Kein Grenzwert im Skript und keiner im Regeltext.** Ein Repo-Test prüft
  `references/*.md` auf Ziffern außerhalb von IDs und Code-Spans; das Skript liest jede Zahl
  aus der Konfiguration.
- **E7 — Eval-Muster an echter Ausgabe messen.** Ein Test führt `check` und `rules` auf jeder
  Fixture aus und prüft die Muster der `evals.json` an den geschriebenen Dateien.
- **E8 — Die Skill ändert keinen Code** und legt ohne Anfrage weder Konfiguration noch Baseline
  an.

## Skill-Struktur

```
skills/code-standards/
├── SKILL.md
├── references/core.md, python.md, typescript.md, svelte.md, rust.md, delphi.md, tests.md, checks.md
├── assets/config.toml
├── assets/linters/ruff.toml, eslint.config.mjs, clippy.md
└── scripts/check_conventions.py

evals/code-standards/evals.json
evals/fixtures/cs-clean/, cs-god-class/, cs-history/, cs-bereinigung/, cs-suppress/
tests/test_code_standards.py, tests/test_code_standards_evals_schema.py
```

### Task 1: Regeltexte je Sprache

Sieben Referenzen aus den überarbeiteten Destillaten des Regelkatalogs. Der Test steht zuerst,
weil er die zwei mechanischen Zusagen trägt: keine Ziffer außerhalb von ID und Code-Span, jede
ID gültig und je Datei eindeutig.

**Files:**
- Create: `skills/code-standards/references/core.md`
- Create: `skills/code-standards/references/python.md`
- Create: `skills/code-standards/references/typescript.md`
- Create: `skills/code-standards/references/svelte.md`
- Create: `skills/code-standards/references/rust.md`
- Create: `skills/code-standards/references/delphi.md`
- Create: `skills/code-standards/references/tests.md`
- Create: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: (nichts Neues)
- Produces: `token:LEG-01`

- [ ] **Step 1: Test schreiben** — für jede Datei unter `references/`: keine Ziffer außerhalb
      von `[A-Z]{3}-\d{2}` und Code-Spans; jede Regelzeile hat die Form `- **<ID>** <Text>`; jede
      ID ist eine der 24 gültigen; keine ID doppelt je Datei; `core.md` hat genau die sechs IDs
      LEG-01, ABS-01, DUP-01, ERR-01, COM-02, TST-02; Sprachdateien höchstens zwölf Regelzeilen.
- [ ] **Step 2: Rot sehen** — `pytest tests/test_code_standards.py -k references`.
- [ ] **Step 3: Schreiben** — `core.md` und die sechs weiteren Dateien; was ein Linter-Baustein
      prüft, steht nur als Verweis auf den Baustein; Delphi mit den Ausnahmen des Katalogs.
- [ ] **Step 4: Grün sehen** — derselbe Aufruf.
- [ ] **Step 5: Commit.**

### Task 2: check_conventions.py — Konfiguration, Dateiauswahl, ULID, rules, init

Das Gerüst des Skripts und alles, was keine Prüfung braucht.

**Modell:** opus

**Files:**
- Create: `skills/code-standards/scripts/check_conventions.py`
- Create: `skills/code-standards/assets/config.toml`
- Modify: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: `token:LEG-01`
- Produces: `fn:load_config(repo)`, `fn:select_files(repo, paths)`, `fn:new_ulid()`, `fn:render_rules(files, command)`, `fn:is_test_path(path)`

- [ ] **Step 1: Test schreiben** — `load_config` liest ohne Repo-Konfiguration das Asset und
      meldet „Startwerte — keine Konfiguration“; unbekanntes `schema` ist Exit 2. `select_files`
      schließt `.venv`, `.claude/`, `.skills/`, `*.d.ts` und `@generated` aus, mit und ohne Git.
      ULID: 26 Zeichen Crockford-Base32, eindeutig über 1 000 Erzeugungen. `rules` ist
      deterministisch, setzt `## tests` nur bei Testpfaden und `## typescript` nur bei passenden
      Endungen, schreibt die Kopfzeile. `init` legt die Konfiguration an und nennt den Pfad;
      besteht sie, Exit 2. Im Skript steht kein Startwert (Suche nach den Zahlen des Assets).
- [ ] **Step 2: Rot sehen** — `pytest tests/test_code_standards.py -k "config or select or ulid or rules or init"`.
- [ ] **Step 3: Implementieren** — `assets/config.toml` mit `[limits]`, `[states]`, `[history]`,
      `[paths]`; im Skript `load_config`, `select_files`, `is_test_path`, `new_ulid`,
      `render_rules`, `main` mit `rules` und `init`; der Cache-Ordner bekommt beim ersten
      Schreiben eine `.gitignore` mit `*`.
- [ ] **Step 4: Grün sehen**, volle Suite.
- [ ] **Step 5: Commit.**

### Task 3: check — Python-Prüfungen, report.json, Exit-Codes

Alle acht Prüfungen für Python über `ast` und `tokenize`, der Vollmodus von `check` und der
Bericht.

**Modell:** opus

**Files:**
- Modify: `skills/code-standards/scripts/check_conventions.py`
- Modify: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: `fn:load_config(repo)`, `fn:select_files(repo, paths)`, `fn:new_ulid()`, `fn:is_test_path(path)`
- Produces: `fn:check_python(path, text, config)`, `fn:run_check(repo, paths, diff_rev)`

- [ ] **Step 1: Test schreiben** — ruft `load_config` und `select_files` so auf, wie `run_check`
      sie braucht. Je Prüfung ein Treffer und eine Gegenprobe; Grenzwert beidseitig (am Limit
      kein Befund, eins darüber einer); CS-CLASS-SIZE zählt private Methoden und
      Dataclass-Felder; CS-COMMENT-HISTORY trifft in Docstring und Kommentar, nicht im Satz mit
      „Review“; CS-COMMENT-BLOCK nimmt den Lizenzkopf aus; der Vollmodus meldet keinen
      CS-SUPPRESS-Befund; Exit 3 bei Syntaxfehler und bei null geprüften Dateien; Exit 1 bei
      Befund, 0 ohne; `report.json` mit `_meta`, ULID, Fingerabdruck `<check>|<datei>|<symbol>|<n>`
      und `json.dumps(indent=1)`; Prüfung im Zustand `aus` läuft nicht.
- [ ] **Step 2: Rot sehen** — `pytest tests/test_code_standards.py -k "check_python or run_check"`.
- [ ] **Step 3: Implementieren** — `check_python`, Zusammenführung der Befunde, `run_check`,
      Zusammenfassung auf stdout, Unterbefehl `check [--paths]`.
- [ ] **Step 4: Grün sehen**, volle Suite.
- [ ] **Step 5: Commit.**

### Task 4: check — zeilenbasierte Sprachen und Svelte

TypeScript, JavaScript, Svelte, Rust und Delphi ohne Parser.

**Files:**
- Modify: `skills/code-standards/scripts/check_conventions.py`
- Modify: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: `fn:run_check(repo, paths, diff_rev)`
- Produces: `fn:check_lines(path, text, config)`

- [ ] **Step 1: Test schreiben** — `run_check` auf einem Ordner mit `.ts`, `.svelte`, `.rs` und
      `.pas`: CS-FILE-SIZE zählt ohne `//`, `/* */`, `<!-- -->`, `{ }`, `(* *)`; Kommentarblock,
      Banner und Entstehungskommentar treffen je Sprache; CS-SVELTE-SCRIPT am Limit und eins
      darüber; Unterdrückungen (`eslint-disable`, `@ts-ignore`, `#[allow(`, `{$WARN`) werden
      gezählt; eine Datei mit anderer Endung steht in `unchecked`.
- [ ] **Step 2: Rot sehen** — `pytest tests/test_code_standards.py -k lines`.
- [ ] **Step 3: Implementieren** — `check_lines` mit einer Kommentarsyntax je Endung.
- [ ] **Step 4: Grün sehen**, volle Suite.
- [ ] **Step 5: Commit.**

### Task 5: Diff-Modus und Bereinigung

**Modell:** opus

**Files:**
- Modify: `skills/code-standards/scripts/check_conventions.py`
- Modify: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: `fn:run_check(repo, paths, diff_rev)`, `fn:check_python(path, text, config)`
- Produces: `fn:added_lines(repo, rev)`, `fn:write_baseline(repo, lower)`

- [ ] **Step 1: Test schreiben** — `run_check` mit `diff_rev` gegen ein temporäres Git-Repo: eine
      hinzugefügte Unterdrückung trifft, eine vorhandene nicht; Kommentarprüfungen zählen nur
      hinzugefügte Zeilen, Größenprüfungen die ganze geänderte Datei; unbekannte Revision ist
      Exit 2. Bereinigung: `baseline` auf bestehender Datei Exit 2; `--lower` senkt und hebt nie
      an; eine neue Datei mit Befund ist ein Anstieg (Exit 1); gleiche Zählung Exit 0 mit
      Altbefunden im Bericht; `bereinigung` ohne Baseline Exit 2; eine Prüfung mit Zählung null in
      allen Dateien meldet „kann aktiv geschaltet werden“; `decreased` nennt gesunkene Zählungen.
- [ ] **Step 2: Rot sehen** — `pytest tests/test_code_standards.py -k "diff or baseline or bereinigung"`.
- [ ] **Step 3: Implementieren** — `added_lines` über `git diff --unified=0`, `write_baseline`,
      Vergleich in `run_check`, Unterbefehl `baseline [--lower]`, Option `--diff`.
- [ ] **Step 4: Grün sehen**, volle Suite.
- [ ] **Step 5: Commit.**

### Task 6: checks.md und Linter-Bausteine

**Files:**
- Create: `skills/code-standards/references/checks.md`
- Create: `skills/code-standards/assets/linters/ruff.toml`
- Create: `skills/code-standards/assets/linters/eslint.config.mjs`
- Create: `skills/code-standards/assets/linters/clippy.md`
- Modify: `tests/test_code_standards.py`

**Interfaces:**
- Consumes: `fn:check_python(path, text, config)`, `fn:check_lines(path, text, config)`
- Produces: `token:limits.class_methods`

- [ ] **Step 1: Test schreiben** — `checks.md` nennt jede CS-ID, die das Skript kennt, und jeden
      Schlüssel aus `[limits]` des Assets als Code-Span; `ruff.toml` lädt mit `tomllib` und trägt
      `preview = true`.
- [ ] **Step 2: Schreiben** — je Prüfung: was sie zählt, Schlüssel, Katalogregel, Grenze der
      Heuristik (`//` im String); die drei Bausteine.
- [ ] **Step 3: Prüfen** — `pytest tests/test_code_standards.py`, darin der Ziffern-Test über
      `checks.md`.
- [ ] **Step 4: Commit.**

### Task 7: SKILL.md

**Files:**
- Create: `skills/code-standards/SKILL.md`

**Interfaces:**
- Consumes: `fn:run_check(repo, paths, diff_rev)`, `fn:render_rules(files, command)`, `fn:write_baseline(repo, lower)`, `token:limits.class_methods`
- Produces: `token:konform`

- [ ] **Step 1: Frontmatter** — `name`, Description mit Triggern („prüfe die Konventionen“,
      „welche Code-Regeln gelten“, „Bereinigung starten“, Regelblock für eine Task) und
      Abgrenzung gegen `/code-review` und deep-review.
- [ ] **Step 2: Body** — Eiserne Regel, Ablauf mit den sechs Schritten und der Antwort je
      Exit-Code, Contract, Anti-Rationalisierung, Abgrenzung aus der Spec.
- [ ] **Step 3: Prüfen** — `lint_skill.py skills/code-standards`; Zeilenzahl unter 150;
      Gate-Sprache nach E2.
- [ ] **Step 4: Commit.**

### Task 8: Evals

Die sieben Evals der Spec: `anti-ceremony-single-file-check-creates-no-config`,
`god-class-reported-with-check-id`, `history-comment-reported-not-removed`,
`bereinigung-reports-increase`, `suppression-in-last-commit-reported`,
`rules-block-for-python-and-test-files`, `routing-conventions-without-skill-name`.

**Files:**
- Create: `evals/code-standards/evals.json`
- Create: `evals/fixtures/cs-clean/fixture.json`
- Create: `evals/fixtures/cs-god-class/fixture.json`
- Create: `evals/fixtures/cs-history/fixture.json`
- Create: `evals/fixtures/cs-bereinigung/fixture.json`
- Create: `evals/fixtures/cs-suppress/fixture.json`
- Create: `tests/test_code_standards_evals_schema.py`

**Interfaces:**
- Consumes: `token:konform`, `fn:run_check(repo, paths, diff_rev)`
- Produces: `evals_json`

- [ ] **Step 1: Fixtures** — `cs-clean` (`src/util.py`), `cs-god-class` (`app/service.py` mit
      35 Methoden, davon 30 privat, und `tests/test_service.py`), `cs-history` (`app/sync.py` mit
      „# Fix-Runde 2 nach Task 16“), `cs-bereinigung` (Konfiguration, Baseline mit Zählung 1,
      `app/models.py` mit zwei zu langen Docstrings), `cs-suppress` (Git, altes `noqa` im
      Basis-Commit, neues über `commits`).
- [ ] **Step 2: Evals** — jede ID der Spec mit Prompt und Assertions wie dort; in `notes` je
      Eval die Diskriminator-Antwort.
- [ ] **Step 3: Schema-Test** — `load_evals` lädt; IDs, Prompts und Fixtures wie in der Spec;
      nach E7 läuft das Skript auf jeder Fixture, und jedes `file_matches`-Muster trifft die
      geschriebene Datei; `cs-clean` endet mit Exit 0, und keine Fixture bringt eine Datei unter
      `.skills/cache/` mit.
- [ ] **Step 4: Läufe** — `python run_evals.py --skill code-standards`, dann `--without-skill`;
      ein Eval, der ohne Skill grün ist, wird umgebaut oder gestrichen. Commit.

### Task 9: Nachbarn

**Files:**
- Modify: `specs/Spec 00 – skill-foundation.md`
- Modify: `README.md`
- Modify: `skills/deep-review/SKILL.md`
- Modify: `skills/setup-repo/SKILL.md`
- Modify: `skills/architecture-map/SKILL.md`
- Modify: `skills/testing-strategy/SKILL.md`
- Modify: `skills/subagent-dev/SKILL.md`
- Modify: `skills/work-plan/SKILL.md`
- Modify: `.claude-plugin/marketplace.json`

**Interfaces:**
- Consumes: `token:konform`
- Produces: (nichts Neues)

- [ ] **Step 1: Routing-Matrix** an beiden Orten — Spec 00 §5 und README, code-standards in der
      Spalte „zuständig“.
- [ ] **Step 2: Rückverweise** — je ein Abgrenzungssatz in den sechs Nachbarn; je Nachbar
      `lint_skill.py skills/<nachbar> --base HEAD`, kein neuer Befund.
- [ ] **Step 3: Plugin-Zuordnung** — `./skills/code-standards` in die `skills`-Liste von
      evaluated-dev. `PROJECT_SKILLS` in `scripts/sync_skills.py` bleibt unverändert: Die Skill
      dient Ziel-Repos, nicht dem Bau dieser Sammlung.
- [ ] **Step 4: Sync und Suite** — `python scripts/sync_skills.py`, dann `--check`; `pytest`.
      Commit.

### Task 10: known-limits

**Files:**
- Modify: `docs/known-limits.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [ ] **Step 1: Abschnitt** `## code-standards` — zeilenbasierte Erkennung (`//` im String),
      Syntax neuer als der Interpreter, Startwerte ohne Beleg, Plugin-Grenze zu setup-repo,
      Trigger als Stichprobe, claude.ai ohne Shell. Commit.

### Task 11: Report

**Files:**
- Create: `docs/superpowers/reports/code-standards-report.md`

**Interfaces:**
- Consumes: `evals_json`
- Produces: (nichts Neues)

- [ ] **Step 1: Abnahme** — `check --paths backend/app` auf einer Kopie von consistent-claude,
      Stand 94a3b56, mit `uv run python`, bei Startwerten; die Funde neben die Erwartung der Spec
      stellen und jede Abweichung erklären.
- [ ] **Step 2: Report** mit der Sektion „Was nicht gemessen wurde“ — je Eval beide Läufe,
      ungemessene Trigger, übersprungene Gates; danach `lint_skill.py skills/code-standards --out`
      ganz sauber. Commit.
