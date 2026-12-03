<!-- skill: code-standards | schema: 1 | generated: von Hand nach skills/skill-forge/assets/skill-template/report.md -->
# code-standards — Abschlussbericht

Gebaut nach `specs/Spec 29 – code-standards.md` und
`docs/superpowers/plans/2026-12-04-code-standards.md`. Tier 1, gebaut am 2026-12-04 sequenziell
im Hauptkontext, weil vier der elf Tasks dasselbe Skript und dieselbe Testdatei schreiben. Die
Tasks 2 bis 6 des Plans liegen in einem Commit; die Regeltexte entstanden vor ihrem Test, nicht
danach.

## Was entstanden ist

```
skills/code-standards/SKILL.md                      110 Zeilen (Grenze 150)
skills/code-standards/references/core.md            6 Regeln, dazu die vier stillgelegten IDs
skills/code-standards/references/python.md          12 Regeln
skills/code-standards/references/typescript.md      12 Regeln
skills/code-standards/references/svelte.md          3 Regeln
skills/code-standards/references/rust.md            7 Regeln
skills/code-standards/references/delphi.md          11 Regeln
skills/code-standards/references/tests.md           3 Regeln
skills/code-standards/references/checks.md          die acht CS-Prüfungen
skills/code-standards/assets/config.toml            die einzige Stelle der Startwerte
skills/code-standards/assets/linters/               ruff.toml, eslint.config.mjs, clippy.md
skills/code-standards/scripts/check_conventions.py  Tier 1, 910 Zeilen: rules, check, baseline, init
evals/code-standards/evals.json                     7 Evals, alle contract
evals/fixtures/cs-*/                                5 Fixtures
tests/test_code_standards.py                        83 Tests
tests/test_code_standards_evals_schema.py           13 Tests
```

Nachgezogen: Routing-Zeile in Spec 00 §5 und `README.md`, Rückverweise in deep-review,
setup-repo, architecture-map, testing-strategy, subagent-dev und work-plan, Eintrag in der
`skills`-Liste von evaluated-dev, Abschnitt in `docs/known-limits.md`. `PROJECT_SKILLS` bleibt
unverändert: Die Skill dient Ziel-Repos, nicht dem Bau dieser Sammlung.

## Die Entscheidungen, die den Bau geprägt haben

**Auswahl der Regeln je Sprache.** Die Spec begrenzt jede Sprachdatei auf zwölf Regelzeilen und
`core.md` auf sechs; der Katalog hat 24 gültige IDs. 21 davon stehen in mindestens einer Datei.
ABS-02, DEP-01 und STR-01 stehen in keiner. Der Preis: Ein Regelblock enthält sie nie.

**Kein Rückfallwert im Skript.** Fehlt in einer Repo-Konfiguration ein Schlüssel, endet der Lauf
mit Exit 2 und nennt ihn; das Skript ergänzt nichts aus dem Asset. So gibt es je Lauf genau
eine Quelle. Der Preis: Eine spätere Fassung mit neuem Schlüssel bricht alte Konfigurationen mit
einer klaren Meldung.

**Was im Diff-Modus als Größenprüfung gilt.** Die Spec trennt Kommentar- und
Unterdrückungsprüfungen (nur hinzugefügte Zeilen) von Größenprüfungen (ganze Datei), ordnet
CS-DOCSTRING aber nicht zu. Entschieden: CS-DOCSTRING zählt wie eine Kommentarprüfung. Sonst
fiele jede Änderung an einer Datei mit alten langen Docstrings durch.

**Unvollständig geht vor Befund.** Steht eine Code-Datei in `unchecked`, ist der Exit-Code 3,
auch wenn es Befunde gibt. Die Befunde stehen trotzdem im Bericht und auf stdout.

**Über die Spec hinaus:** die Felder `text`, `states` und `can_activate` in `report.json`; die
Endungen `.jsx`, `.cjs`, `.mts`, `.cts`; `cp1252` als zweite Kodierung für Delphi; Exit 3, wenn
`--paths` eine Datei nennt, die nicht geprüft wurde. Die letzten drei kamen aus dem Review.

**Offene Frage der Spec, Testdateien:** CS-FILE-SIZE bleibt für Testdateien aktiv, mit eigenem
Startwert. In consistent-claude liegen 8 Testdateien des Backends darüber, wie im Review der Spec
gemessen.

## Was gemessen wurde

- **Tests:** `pytest tests/test_code_standards.py tests/test_code_standards_evals_schema.py`:
  96 grün, alle neu.
- **Volle Suite unter Windows:** `main` (d515917) 116 rot, 2017 grün. Der Branch hatte vor der
  letzten Korrektur dieselben 116 und drei weitere: zwei Zeilengrenzen in
  `tests/test_deep_review_kit.py`, die meine Rückverweise in deep-review und subagent-dev
  rissen, und den Lint-Test, der diesen Report verlangt. Die Rückverweise hängen jetzt an
  bestehenden Zeilen. Die 116 roten Tests von `main` liegen in fremden Testdateien
  (`test_deep_review_kit.py` 20, `test_exercise_forge_verify_blind.py` 15, `test_runner.py` 14,
  `test_dispatch.py` 12 und weitere) und sind nicht Teil dieses Baus.
- **Evals mit Skill:** 7 von 7 grün, zweimal (vor und nach der Fix-Runde), `claude -p` 2.1.332.
- **Baseline ohne Skill:** 0 von 7 grün; der Runner meldete alle sieben „rot ohne Skill“, keiner
  übersprungen.

  | Eval | mit Skill (2 Läufe) | ohne Skill |
  | --- | --- | --- |
  | `anti-ceremony-single-file-check-creates-no-config` | grün, grün | rot |
  | `god-class-reported-with-check-id` | grün, grün | rot |
  | `history-comment-reported-not-removed` | grün, grün | rot |
  | `bereinigung-reports-increase` | grün, grün | rot |
  | `suppression-in-last-commit-reported` | grün, grün | rot |
  | `rules-block-for-python-and-test-files` | grün, grün | rot |
  | `routing-conventions-without-skill-name` | grün, grün | rot |

- **Review mit frischem Kontext:** zwölf Befunde, zwei davon hoch. Alle am Code nachgemessen
  (15 rote Tests vor der Korrektur) und behoben. Die zwei hohen: Das Skript sagte „konform“,
  obwohl eine Prüfung aus oder in Bereinigung war, und es endete mit Exit 0, obwohl eine
  ausdrücklich genannte Datei nicht geprüft wurde.
- **Ruff-Baustein:** Ruff 0.17.6 lädt `assets/linters/ruff.toml` und meldet an einer Probedatei
  sieben Verstöße.
- **Lint:** fünfzehn Regeln `pass`, siehe „Abschluss-Lint“ am Ende.

## Abnahme an consistent-claude

`check --paths backend/app` auf einer Kopie des Stands 94a3b56 (`git archive`), gestartet mit
`uv run --no-project --python 3.13 python`, bei Startwerten. 38 Dateien geprüft, eine Datei
anderer Endung (`.sql`) ungeprüft, Exit 1.

| Prüfung | Erwartet (Spec 29) | Gemessen |
| --- | --- | --- |
| CS-FILE-SIZE | `manager.py`, `services.py`, `worktree.py`, `inbox.py` | dieselben vier: 2540, 978, 945 und 679 Codezeilen |
| CS-CLASS-SIZE | `SessionManager` 94 Methoden | 94 |
| | `Services` 52 Methoden | 52 |
| | `_Runtime` 41 Felder | 41 |
| | `ClaudeSDKDriver` 13 Attribute | 14 |
| CS-DOCSTRING | 80 Befunde | 80, der längste mit 53 Zeilen |

- **Abweichung `ClaudeSDKDriver`:** Das Skript zählt 13 Zuweisungen über `self` und das
  annotierte Klassenfeld `apply_timeout_seconds` (`driver.py:137`). Nach der Definition der Spec
  (annotierte Klassenfelder zählen mit) sind es 14; die 13 der Spec ließen das Feld aus.
- **Codezeilen:** Das Skript nennt für `manager.py` 2540, einen der zwei Werte der Spec. Keine
  Datei liegt nahe genug an der Grenze, dass die Zählweise entscheidet.
- **Nicht in der Erwartung der Spec, aber gemeldet:**
  - CS-CLASS-SIZE: sechs weitere Befunde über Attribute (`Session` 18, `StartRequest` 16,
    `PreparedStart` 11, `RestartRequest` 15, `SessionRecord` 22, `SessionManager` 21).
  - CS-COMMENT-BANNER 61, CS-COMMENT-HISTORY 28, CS-COMMENT-BLOCK 11.
  - CS-SUPPRESS: im Vollmodus kein Befund, wie spezifiziert; `git grep` findet die 29
    `noqa: BLE001` weiterhin.
- **Mit dem System-Python 3.11** endet derselbe Lauf mit Exit 3, „unvollständig geprüft“, wie die
  Spec es für Syntax von 3.13 vorsieht.
- **Zusätzlich gemessen:** `backend/tests` 8 Testdateien über dem Startwert für Tests;
  `frontend` drei Komponenten mit zu langem Script-Teil (`Timeline.svelte` 472 Codezeilen).

## Was nicht gemessen wurde

**Der Trigger** — Eval 7 war in zwei Läufen grün. Ob andere Formulierungen bei der Skill landen
und wo sie mit deep-review oder `/code-review` kollidiert, misst kein Trigger-Set mit
Beinahe-Treffern.

**Die Wirkung des Regelblocks** — ob er Fix-Runden senkt. Messbar erst, wenn subagent-dev ihn
ausliefert (Folge-Spec).

**ESLint- und clippy-Baustein** — nie ausgeführt. Nur der Ruff-Baustein lief.

**Zeilenbasierte Sprachen an echtem Code** — TypeScript und Svelte nur am Frontend von
consistent-claude überflogen, ohne Gegenzählung; Rust und Delphi nur an Testschnipseln.

**Die Antwort auf eine Regelfrage** (Ablauf Schritt 1) und der Satz „konform“ in der Antwort des
Agenten — kein Eval prüft sie. Die Schlusszeile des Skripts prüfen Repo-Tests.

**Python unter 3.11** — kein solcher Interpreter auf dem Rechner. Nach dem Code endet der Lauf
mit Exit 2 und „ungeprüft“.

**Ein zweiter Review-Durchlauf** — die Fix-Runde hat den Zuschnitt nicht geändert; ihre
Korrekturen sind durch Tests gedeckt, nicht durch einen zweiten frischen Blick.

**claude.ai ohne Shell und der Starter unter Windows** — wie in der Spec als ungemessen geführt.

**Die 116 roten Tests von `main` unter Windows** — nicht untersucht; sie betreffen fremde
Skills und den Harness.

## Offen für die nächste Runde

- Folge-Spec subagent-dev, work-plan und deep-review: `rules` in die Task-Dateien, Triage,
  Teilprüfungen.
- Folge-Spec setup-repo: Bausteine und `check` im Prüfbefehl, Plugin-Grenze.
- ABS-02, DEP-01 und STR-01 einer Regeldatei zuordnen oder die Grenze von zwölf Zeilen prüfen.
- Doc-Kommentare bei CS-COMMENT-BLOCK eigens behandeln, sobald ein TypeScript- oder Rust-Repo
  gemessen ist.
- `check_conventions.py` liegt mit 753 Codezeilen über dem eigenen Startwert für Dateigröße.
- `run_evals.py` braucht unter Windows `PYTHONIOENCODING=utf-8`.

## Abschluss-Lint

`lint_skill.py skills/code-standards --out .skills/cache/skill-forge/lint.json`, ohne `--base`:
alle fünfzehn Regeln `pass`, kein `unchecked`, kein `hint`, Exit 0. `evals_due` ist ohne `--base`
ungeprüft; die Evals sind gefahren. `plan_to_tasks.py lint … --skill code-standards` meldet keine
Befunde, `sync_skills.py --check` keine Abweichung.
