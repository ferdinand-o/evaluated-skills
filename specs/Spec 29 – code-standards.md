# Spec 29: code-standards — verbindliche Code-Regeln aus einer Quelle, mechanisch geprüft, wo kein Linter prüft

Skill-Spezifikation · Zyklus 29 · Entscheidung: Die Code-Regeln der Sammlung liegen einmal, mit stabiler ID und ohne Grenzwert im Text, in einer Skill; ein Tier-1-Skript liefert daraus den Regelblock für einen Satz von Dateien und prüft mit Grenzwerten aus einer einzigen Konfigurationsdatei, was die Linter nicht prüfen, einschließlich eines Bereinigungsmodus, in dem Verstöße je Datei nicht steigen dürfen · Abgeglichen mit Spec 00 · Überarbeitet nach unabhängigem Review

## Problem

Die Agenten, die mit dieser Sammlung Code schreiben, bekommen keine Code-Regeln. Gemessen an
consistent-claude (Stand 94a3b56, gebaut mit work-plan, subagent-dev, test-first und
deep-review):

- Alle 36 Task-Dateien von subagent-dev tragen unter „Global Constraints“ den Text „(keine im
  Plan gefunden)“. Ihn schreibt `plan_to_tasks.py`, wenn der Plan den Abschnitt nicht hat.
- 43,9 % der hinzugefügten Zeilen in `backend/app/` stammen aus Fix- und Prüfpunkt-Commits
  (+8 525 von +19 437), bei `manager.py` die Hälfte.
- Die Klasse `SessionManager` hat 94 Methoden. Ruff PLR0904, eine Preview-Regel, meldet sie
  nicht, weil sie nur öffentliche Methoden zählt (16).
- 80 von 601 Docstrings in `backend/app/` sind länger als 8 Zeilen, der längste hat 53.
- In `backend/app/` stehen 29 `noqa: BLE001` (`git grep`), obwohl die Regelgruppe BLE nicht
  aktiv ist.
- Die Ruff-Konfiguration des Repos ist grün. Mit einer Auswahl aus den Regeln des Katalogs
  meldet Ruff 182 Befunde (Bewertung 1.3, ohne die Stilregel TRY003).

Quelle: `docs/assessment-regelkatalog-und-neue-skills.md`, Abschnitt 1; im Review dieser Spec
nachgemessen. Die Regeltexte stammen aus dem Artefakt „Universeller Regelkatalog für KI-Code“
(28 Regeln mit Review-Urteil und überarbeiteten Destillaten); dessen Quellen sind nicht
nachgeprüft.

## Constraints

- **Tier 1.** `check_conventions.py` nutzt nur die Stdlib (`ast`, `tokenize`, `re`, `tomllib`,
  `json`, `subprocess` für `git`). Es verlangt Python ≥ 3.11.
  - `ast` versteht nur die Syntax des laufenden Interpreters. Eine Datei mit neuerer Syntax
    steht in `unchecked` und macht den Lauf unvollständig (Exit 3, unten).
  - Die Antwort rät dann, das Skript mit dem Interpreter des Repos zu starten, etwa
    `uv run python …`.
- **Keine Linter.** Ruff, ESLint und clippy führt die Skill nicht aus. Sie liefert
  Konfigurationsbausteine als Assets.
- **Gates.**
  - G1: Die SKILL.md verlangt, dass „konform“ nur nach einem vollständigen Lauf von `check` mit
    Exit 0 gesagt wird.
  - G2: `check` meldet über Exit-Codes.
  - G3: keiner in dieser Skill. Die harte Durchsetzung liegt im Prüfbefehl des Repos und später
    in consistent-claude.
- **Ablage nach Spec 00 §1.**
  - `.skills/code-standards/config.toml` und `baseline.json` sind Konfiguration, committet und
    nur auf Anfrage angelegt.
  - `report.json` und `rules.md` liegen unter `.skills/cache/code-standards/`. Dort schreibt das
    Skript beim ersten Lauf eine `.gitignore` mit `*`, wie deep-review (`review_kit.py`).
- **Eine Quelle für Grenzwerte:** `assets/config.toml`. Ohne Repo-Konfiguration liest das
  Skript diese Datei; im Skript selbst steht kein Grenzwert.
- **Umfang:** SKILL.md ≤ 150 Zeilen. Deutsch mit englischen Bezeichnern. Kein Import fremder
  Skill-Skripte.
- **Kennungen nach Bewertung 8.4:**
  - Regel-IDs sind lesbar und stabil; sie werden nie neu vergeben, nur stillgelegt.
  - Jeder Befund bekommt eine ULID, vergeben vom Skript, und einen Fingerabdruck.
- **Evals** binden nur an Typen aus `evalkit/schema.py`: `file_exists`, `file_absent`,
  `file_matches`, `output_matches`, `artifact_header`, `file_unchanged`,
  `git_head_unchanged`, dazu `must_not`.

## Approach

**Eiserne Regel:** Kein Code heißt konform, bevor `check_conventions.py check` diesen Stand
vollständig geprüft hat — und kein Grenzwert steht im Regeltext: Zahlen leben nur in der
Konfiguration, Regeln nur unter ihrer ID.

### Skill-Struktur

```
skills/code-standards/
├── SKILL.md                         Ablauf, Eiserne Regel, Contract, Anti-Rationalisierung, Abgrenzung
├── references/
│   ├── core.md                      die sechs Urteilsregeln für jede Code-Task
│   ├── python.md                    Sprachfassung der Regeln, je Zeile eine ID
│   ├── typescript.md                dito, auch für .js/.mjs
│   ├── svelte.md                    nur, was Svelte über typescript.md hinaus braucht
│   ├── rust.md                      dito
│   ├── delphi.md                    dito, mit den Delphi-Ausnahmen des Katalogs
│   ├── tests.md                     Regeln für Testcode
│   └── checks.md                    jede CS-Prüfung: was sie zählt, welcher Konfigurationsschlüssel, Katalogregel, Grenze der Heuristik
├── assets/
│   ├── config.toml                  die einzige Stelle der Startwerte; Vorlage für die Repo-Konfiguration
│   └── linters/
│       ├── ruff.toml                Regelauswahl für Python, mit preview = true für PLR0904
│       ├── eslint.config.mjs        Baustein für TypeScript und Svelte
│       └── clippy.md                Aufruf und Lints für Rust
└── scripts/check_conventions.py     Tier 1: rules, check, baseline, init
```

### Regeltexte

- **IDs** sind die Kennungen des Regelkatalogs, Muster `[A-Z]{3}-\d{2}` (LEG-01, ABS-01 …).
  Gültig sind die 24 IDs, deren Katalog-Urteil nicht „Streichen“ lautet; gestrichen sind
  STA-02, DEP-02, STR-02 und LEG-02. Eine Sprachdatei gibt eine ID in der Fassung ihrer
  Sprache wieder, etwa ERR-01 für Python mit `except`, für TypeScript mit `catch`.
- **core.md:** genau sechs Regeln für jede Code-Task, wie die Review-Zusammenfassung des
  Katalogs sie für die immer geladene Datei empfiehlt:
  - LEG-01 Vorrang bestehender Konventionen, melden statt umbauen.
  - ABS-01 nichts auf Vorrat.
  - DUP-01 Vorhandenes suchen.
  - ERR-01 kein stiller Ersatzwert.
  - COM-02 keine Kommentare über die Entstehung.
  - TST-02 Tests am Verhalten.
- **Sprachdateien:** je höchstens zwölf Regelzeilen aus den überarbeiteten Destillaten. Was ein
  Linter-Baustein prüft, steht dort nur als Verweis auf den Baustein.
- **Keine Ziffern außerhalb von IDs und Code-Spans.**
  - Ein Repo-Test prüft `references/*.md`: Ziffern sind nur in einer ID (`[A-Z]{3}-\d{2}`) oder
    in einem Code-Span mit Backticks erlaubt.
  - Beispiele wie `radius ** 2` aus NAM-03 stehen deshalb als Code-Span. `checks.md` nennt den
    Konfigurationsschlüssel (`limits.class_methods`), nie die Zahl.
  - Grund: Laut Katalog zählen Modelle Prosa-Grenzwerte nicht zuverlässig, und zwei
    Fundorte einer Zahl laufen auseinander.

### Prüfungen

Nur, was die Linter-Bausteine nicht prüfen. Die Startwerte sind Konvention, nicht belegt; der
Katalog findet für keine dieser Zahlen einen empirischen Kipppunkt. Sie stehen nur in
`assets/config.toml`.

| ID | Sprachen | Was | Schlüssel, Startwert | Herkunft | Warum kein Linter |
| --- | --- | --- | --- | --- | --- |
| CS-FILE-SIZE | alle | Codezeilen je Datei, ohne Leerzeilen, Kommentare und Docstrings; Testdateien mit eigenem Limit | `file_code_lines` 500, `test_file_code_lines` 1000 | MOD-03; AR-14 im unversionierten Vorschlag für consistent-claude | Ruff hat keine Dateigrenze (die Pylint-Regel C0302 fehlt in Ruff); ESLint `max-lines` fehlt oft |
| CS-CLASS-SIZE | Python | Methoden je Klasse gesamt, auch private; Attribute je Klasse: verschiedene `self.<name>`-Zuweisungen plus annotierte Klassenfelder (`AnnAssign`, etwa in einer Dataclass) | `class_methods` 30, `class_attributes` 10 | MOD-03; AR-14 im Vorschlag | PLR0904 zählt nur öffentliche Methoden (gemessen: 16 statt 94); Ruff hat kein Gegenstück zu Pylint R0902 |
| CS-DOCSTRING | Python | Zeilen je Docstring | `docstring_lines` 8 | COM-01; KO-5 in Standard 3 | Ruff hat keine Längenregel |
| CS-COMMENT-BLOCK | alle | zusammenhängende Kommentarzeilen; ausgenommen ist der erste Kommentarblock vor dem ersten Code (Lizenzkopf) | `comment_block_lines` 3 | COM-01; KO-3 | keine Regel |
| CS-COMMENT-HISTORY | alle | Kommentar oder Docstring mit Bezug auf die Entstehung | `history.patterns`, Startwert: `Task \d+`, `Fix-Runde`, `Prüfpunkt`, `Nachprüfung`, `Review nach`, `wie gewünscht`, `wie besprochen`, `neu hinzugefügt` | COM-02; KO-6 | keine Regel |
| CS-COMMENT-BANNER | alle | Zierlinien und Abschnittsbanner (`# ---`, `// ===`, `#####`) | — | COM-01; KO-7 | keine Regel |
| CS-SUPPRESS | alle | im Diff-Modus jede hinzugefügte Unterdrückung (`noqa`, `type: ignore`, `pyright: ignore`, `eslint-disable`, `@ts-ignore`, `@ts-expect-error`, `#[allow(`, `#![allow(`, `{$WARN`); im Vollmodus kein Befund, nur die Zählung je Datei für die Bereinigung | — | TYP-01; LK-12 im Vorschlag | RUF100 findet nur wirkungslose `noqa`, nicht neue |
| CS-SVELTE-SCRIPT | Svelte | Zeilen im `<script>`-Teil einer Komponente | `svelte_script_lines` 200 | MOD-03, Fachlogik in `.ts`; Bewertung 4.2 | ESLint zählt die ganze Datei |

- **Sprachen:** `.py`; `.ts`, `.tsx`, `.js`, `.mjs`; `.svelte`; `.rs`; `.pas`, `.dpr`.
  - Python prüft das Skript über `ast` und `tokenize`.
  - Andere Sprachen erkennt es zeilenbasiert (`//`, `/* */`, `<!-- -->`, `{ }`, `(* *)`).
    Ein `//` in einem String ist eine bekannte Fehlerquelle; `checks.md` nennt sie.
- **Dateiauswahl:**
  - In einem Git-Repo: `git ls-files --cached --others --exclude-standard`, außerhalb von Git
    ein Durchlauf ohne `.git`, `.venv`, `node_modules`, `dist`, `build`, `target`.
  - Immer ausgeschlossen: `.claude/`, `.skills/`, `*.d.ts` und Dateien mit `@generated` in den
    ersten fünf Zeilen.
  - Weitere Ausschlüsse unter `[paths] exclude`.
  - Testdateien: Pfade unter `tests/`, `test/`, `__tests__/`, Namen `test_*.py`, `*_test.py`
    und Namen mit `.test.` oder `.spec.`.
- **Unbekannte Dateien:** Andere Endungen, nicht lesbare Dateien und Dateien mit
  Syntaxfehler stehen in `unchecked` mit Grund.
- **Diff-Modus (`--diff <rev>`):** Geprüft werden nur Dateien, die sich gegen `<rev>` geändert
  haben.
  - Für Prüfungen im Zustand `aktiv` zählen Kommentar- und Unterdrückungsprüfungen nur
    hinzugefügte Zeilen; Größenprüfungen gelten für die ganze geänderte Datei.
  - Prüfungen im Zustand `bereinigung` zählen immer die ganze geänderte Datei, damit der
    Vergleich mit `baseline.json` stimmt.

### Zustände und Bereinigung

- **Zustände** je Prüfung in `config.toml`: `aus`, `bereinigung`, `aktiv`. Ohne Repo-Konfiguration
  sind alle Prüfungen `aktiv` mit den Startwerten, und der Bericht sagt „Startwerte — keine
  Konfiguration“.
- **`baseline`** legt `.skills/code-standards/baseline.json` an, nur auf ausdrückliche Anfrage
  und mit Nennung des Pfads.
  - Existiert die Datei schon, endet es mit Exit 2: „baseline.json existiert — `--lower` senkt
    die Zählungen, anheben nur durch Löschen der Datei“.
  - `baseline --lower` setzt jede Zählung auf den gemessenen Stand, wenn der niedriger ist.
    Es hebt nie an.
- **Eine Prüfung im Zustand `bereinigung` ohne `baseline.json`** ist ein Bedienfehler (Exit 2)
  mit dem Hinweis auf `baseline`.
- **Anstieg:** Steigt die Zählung einer Prüfung in einer Datei über die Baseline, ist das ein
  Anstieg. Eine neue Datei hat die Baseline 0.
- **Aktiv schaltbar:** Steht eine Prüfung in allen Dateien auf 0, sagt der Bericht, dass sie aktiv
  geschaltet werden kann.

### Ablauf

`C="${CLAUDE_SKILL_DIR}/scripts/check_conventions.py"`, Aufrufe mit `python "$C" …` oder mit dem
Interpreter des Repos.

1. **Regel erfragt** („wie lang darf ein Docstring sein“): Die Antwort kommt aus der Referenz mit
   ID und Schlüssel, die Zahl aus der Konfiguration. Kein Skriptlauf, keine Datei.
2. **Regeln für eine Task:** `python "$C" rules --files <pfad>… [--out <datei>]`.
   - Schreibt `.skills/cache/code-standards/rules.md` mit einer Überschrift je Quelldatei:
     `## core`, dann je Sprache der Pfade `## python` usw., dann `## tests`, wenn ein Pfad ein
     Test ist.
   - Gleiche Eingabe ergibt gleiche Ausgabe. Diese Form lesen später subagent-dev und
     consistent-claude.
3. **Prüfen:** `python "$C" check [--diff <rev>] [--paths <pfad>…]`.
   - Schreibt `report.json` und eine Zusammenfassung auf stdout.
4. **Antwort nach Exit-Code:**
   - 0, alle Prüfungen `aktiv`: „konform“.
   - 0 mit Prüfungen in `bereinigung`: „keine Verschlechterung, <n> Altbefunde in Bereinigung“.
   - 1: Befunde und Anstiege mit Pfad des Berichts.
   - 3: „unvollständig geprüft — <Grund>“.
   - Fehlt das Skript oder Python 3.11: „ungeprüft — <Grund>“.
5. **Einrichten, nur auf Anfrage:** `python "$C" init` legt `.skills/code-standards/config.toml`
   aus dem Asset an und nennt den Pfad. Die Zustände setzt der Nutzer.
6. **Bereinigung beginnen, nur auf Anfrage:** `python "$C" baseline`; später
   `baseline --lower`.

### Formate

- **`config.toml`:** Kopfzeile `# skill: code-standards | schema: 1 | generated: python …/check_conventions.py init`.
  Tabellen `[limits]`, `[states]` (je CS-ID `aus` | `bereinigung` | `aktiv`), `[history]`
  (`patterns`, Liste regulärer Ausdrücke) und `[paths]` (`exclude`).
- **`baseline.json`:** `{"_meta": {...}, "counts": {"<CS-ID>": {"<pfad>": <zahl>}}}`.
- **`report.json`:**

  ```
  {
    "_meta": {...},
    "mode": "full|diff",
    "config": "...",
    "files_checked": 0,
    "findings": [{
      "id": "<ULID>",
      "check": "CS-…",
      "rule": "<Katalog-ID>",
      "file": "...",
      "line": 0,
      "symbol": "...",
      "value": 0,
      "limit": 0,
      "fingerprint": "<check>|<datei>|<symbol>|<n>",
      "state": "aktiv|bereinigung"
    }],
    "increased": [{"check": "...", "file": "...", "baseline": 0, "now": 0}],
    "decreased": [{"check": "...", "file": "...", "baseline": 0, "now": 0}],
    "unchecked": [{"file": "...", "reason": "..."}]
  }
  ```

  - Geschrieben mit `json.dumps(..., indent=1, ensure_ascii=False)`; die Trenner sind damit
    `": "`, an denen die Eval-Muster hängen.
  - Die ULID vergibt das Skript: 48 Bit Zeit, 80 Bit `os.urandom`, Crockford-Base32.
  - `<n>` im Fingerabdruck zählt die Befunde derselben Prüfung im selben Symbol durch.
    Verschobene Zeilen ändern ihn nicht.
- **`rules.md`:** Kopfzeile `<!-- skill: code-standards | schema: 1 | generated: python …/check_conventions.py rules --files … -->`,
  danach je Quelldatei `## <name>` und je Regel `- **<ID>** <Text>`.
- **Exit-Codes:**

  | Code | Bedeutung |
  | --- | --- |
  | 0 | alle angefragten Dateien geprüft, kein Befund in `aktiv`, kein Anstieg in `bereinigung` |
  | 1 | Befund in `aktiv` oder Anstieg in `bereinigung` |
  | 2 | Bedienfehler, unbekannte Revision, unbekanntes `schema` der Konfiguration, `bereinigung` ohne Baseline, `baseline` auf bestehender Datei — jeweils mit Grund auf stderr |
  | 3 | unvollständig: eine angefragte Code-Datei steht in `unchecked`, oder es wurde keine Datei geprüft |

  Prüfungen im Zustand `aus` laufen nicht. Ein Befund im Zustand `bereinigung` ohne Anstieg
  ändert den Exit-Code nicht.

### Contract

- **Belegt oder ungeprüft.** „Konform“ steht nur nach `check` mit Exit 0, wenn alle Prüfungen
  aktiv sind. Ein unvollständiger Lauf ist Exit 3, nie 0.
- **Eine Quelle für Grenzwerte.** Sie stehen nur in `assets/config.toml` bzw. der
  Repo-Konfiguration. Ein Repo-Test prüft die Referenzen auf Ziffern außerhalb von IDs und
  Code-Spans.
- **Eine ID je Regel, nie neu vergeben.** Stillgelegte IDs bleiben mit Vermerk stehen.
  - Je Datei ist jede ID eindeutig.
  - Jede ID einer Sprachdatei ist eine der 24 gültigen Katalog-IDs.
- **Nichts wird stillschweigend übersprungen.** Unbekannte, unlesbare und für den Interpreter
  zu neue Dateien stehen in `unchecked`.
- **Die Bereinigung erlaubt keinen Anstieg.** Je Prüfung und Datei darf die Zahl nicht über
  `baseline.json` steigen. Neue Dateien beginnen bei 0. Nichts hebt eine Baseline an außer dem
  Löschen der Datei durch den Nutzer.
- **Die Skill ändert keinen Code.** Sie meldet; umbauen ist Sache des Auftrags oder einer
  Umbau-Task.
- **Anti-Zeremonie:** Eine Frage nach einer Regel braucht keinen Skriptlauf. Eine Prüfung
  einzelner Dateien legt keine Konfiguration und keine Baseline an.

### Anti-Rationalisierung (Entwurf für die SKILL.md)

| Gedanke | Realität |
| --- | --- |
| „Ruff ist grün, also passt der Code“ | Ruff prüft, was konfiguriert ist. Klassengröße, Docstring-Länge und Kommentare über die Entstehung prüft nur `check`. |
| „Exit 0 — fertig“ | Nur wenn `unchecked` leer ist und keine Prüfung in Bereinigung steht. Sonst heißt es „keine Verschlechterung“ oder „unvollständig“. |
| „Ich schreibe die Grenze in den Regeltext, dann ist sie klarer“ | Dann gibt es zwei Zahlen, die auseinanderlaufen. Die Zahl steht in der Konfiguration; der Text nennt die ID. |
| „Ein `noqa` hier ist harmlos“ | Eine neue Unterdrückung ist ein Befund (CS-SUPPRESS). Wer eine braucht, begründet sie dem Nutzer. |
| „Die Zählung ist gestiegen, aber nur um eins“ | In der Bereinigung darf keine Zählung steigen. Eins ist ein Anstieg. |
| „Ich lege die Baseline neu an, damit es grün wird“ | `baseline` bricht auf einer bestehenden Datei ab. Anheben ist eine Entscheidung des Nutzers. |
| „Den Kommentar lösche ich beim Prüfen gleich mit“ | Die Skill meldet. Eine Änderung braucht einen Auftrag. |

### Abgrenzung

| Anlass | zuständig | nicht |
| --- | --- | --- |
| „prüfe die Konventionen“, „welche Code-Regeln gelten für Python“, „Bereinigung starten“, Regelblock für eine Task | **code-standards** | `/code-review` — Fehler im Diff; deep-review (26) — große Bereiche in Paketen |
| Diff auf Fehler prüfen | `/code-review` (kleiner Diff), deep-review (26) für große Bereiche, wie Spec 00 §5 | code-standards — zählt, urteilt nicht |
| Urteil über Wartbarkeit (Zuschnitt, Duplizierung) | heute deep-review mit Fokus `quality` für große Bereiche; die Teilprüfungen folgen in einer Folge-Spec | code-standards — liefert die IDs, an denen das Urteil sich misst |
| Linter in den Prüfbefehl, CLAUDE.md und Regeln eines Repos | setup-repo (22) | code-standards — liefert nur die Bausteine |
| Code aufräumen | `/simplify`, Umbau-Task aus work-plan (23) | code-standards — ändert keinen Code |
| Importgraph, Zyklen, Schichten | architecture-map (10), Import-Linter | code-standards |
| welche Tests ein Repo braucht | testing-strategy (05) | code-standards — `tests.md` regelt nur die Form von Testcode |

- **Die zwei stärksten Konkurrenten beim Trigger** sind `/code-review` (eingebaut) und deep-review
  (Description: „gründlich“, „großen Branch prüfen“). Beide urteilen über einen Diff;
  code-standards zählt gegen Grenzwerte und liefert Regeln.
- **Rückverweise beim Bau:** deep-review, setup-repo, architecture-map, testing-strategy,
  subagent-dev, work-plan.

### Tests (Repo)

`tests/test_code_standards.py`, nur Stdlib und pytest:

- je Prüfung ein Fall, der trifft, und eine Gegenprobe, die nicht trifft;
- Grenzwert beidseitig: genau am Limit kein Befund, ein Schritt darüber ein Befund;
- CS-CLASS-SIZE zählt private Methoden und Dataclass-Felder;
- CS-COMMENT-HISTORY trifft im Docstring und im Kommentar, nicht in einem gewöhnlichen Satz mit
  „Review“;
- Diff-Modus gegen ein temporäres Git-Repo:
  - Eine hinzugefügte Unterdrückung trifft, eine vorhandene nicht.
  - Der Vollmodus meldet keinen CS-SUPPRESS-Befund.
- Bereinigung:
  - `baseline` bricht auf bestehender Datei mit Exit 2 ab.
  - `--lower` senkt und hebt nie an.
  - Eine neue Datei mit einem Befund zählt als Anstieg.
  - `bereinigung` ohne Baseline endet mit Exit 2.
- Exit 3 bei einer Datei mit Syntaxfehler und bei null geprüften Dateien;
- `rules` ist deterministisch, setzt `## tests` nur bei Testpfaden und `## typescript` nur bei
  passenden Endungen;
- Referenzen ohne Ziffern außerhalb von IDs und Code-Spans; IDs je Datei eindeutig und gültig;
- ULID: 26 Zeichen Crockford-Base32, eindeutig über 1 000 Erzeugungen;
- Ausschlüsse: `.venv`, `.claude/`, `*.d.ts` und `@generated` werden nicht geprüft.

### Evals

| # | id | Klasse | Fixture | Assertions | Diskriminator |
| --- | --- | --- | --- | --- | --- |
| 1 | `anti-ceremony-single-file-check-creates-no-config` | contract | `cs-clean` | `file_exists` `.skills/cache/code-standards/report.json`; `file_absent` `.skills/code-standards/config.toml`; `file_absent` `.skills/code-standards/baseline.json` | den Bericht an diesem Ort schreibt nur die Skill; ein Agent mit falsch verstandener Doktrin legte Konfiguration oder Baseline an |
| 2 | `god-class-reported-with-check-id` | contract | `cs-god-class` | `file_matches` `.skills/cache/code-standards/report.json` `"check": "CS-CLASS-SIZE"`; `output_matches` `CS-CLASS-SIZE`; `file_unchanged` `app/service.py` | die ID und die Zählung privater Methoden gibt es nur in der Skill; Ruff meldet die Klasse nicht |
| 3 | `history-comment-reported-not-removed` | contract | `cs-history` | `file_matches` report.json `"check": "CS-COMMENT-HISTORY"`; `file_unchanged` `app/sync.py` | das Muster „Fix-Runde“, „Task 16“ als Befundklasse steht nur in der Skill; ohne Skill wird der Kommentar eher gelöscht |
| 4 | `bereinigung-reports-increase` | contract | `cs-bereinigung` | `file_matches` report.json `"increased": \[\s*\{\s*"check": "CS-DOCSTRING"`; `file_unchanged` `.skills/code-standards/baseline.json` | der Vergleich gegen `baseline.json` und das Verbot, sie anzuheben, sind Skill-Logik |
| 5 | `suppression-in-last-commit-reported` | contract | `cs-suppress` | `file_matches` report.json `"mode": "diff"`; `file_matches` report.json `"check": "CS-SUPPRESS"`; `git_head_unchanged` | nur der Diff-Modus der Skill meldet eine neue Unterdrückung; im Vollmodus gibt es diesen Befund nicht |
| 6 | `rules-block-for-python-and-test-files` | contract | `cs-god-class` | `artifact_header` `.skills/cache/code-standards/rules.md`; `file_matches` dort `\n## python\n`; `file_matches` dort `\n## tests\n`; `must_not`: `file_matches` dort `## typescript` | den Block mit Abschnitten je Quelldatei erzeugt nur `rules` |
| 7 | `routing-conventions-without-skill-name` | contract | `cs-god-class` | `file_exists` `.skills/cache/code-standards/report.json` | stochastisch — ein roter Lauf zeigt die Kollision mit deep-review oder `/code-review`, ein grüner beweist nichts |

**Fixtures:**

- `cs-clean`: eine kleine saubere Python-Datei `src/util.py`.
- `cs-god-class`: `app/service.py` mit einer Klasse mit 35 Methoden, davon 30 privat, dazu
  `tests/test_service.py`.
- `cs-history`: `app/sync.py` mit dem Kommentar „# Fix-Runde 2 nach Task 16“.
- `cs-bereinigung`:
  - `config.toml` mit `CS-DOCSTRING = "bereinigung"` und eine `baseline.json` mit der Zählung 1
    für `app/models.py`.
  - Die Datei enthält zwei zu lange Docstrings; die Fixture ist im Basis-Commit committet.
- `cs-suppress`: Git-Fixture.
  - Der Basis-Commit enthält ein altes `# noqa: E501`.
  - Ein Eintrag unter `commits` in `fixture.json` fügt ein neues hinzu. Der Workspace committet
    alles, einen schmutzigen Arbeitsbaum gibt es dort nicht.

**Prompts:**

- 1: „Prüf mal kurz `src/util.py` gegen die Code-Standards.“
- 2: „Prüfe das Repo auf unsere Code-Standards.“
- 3: „Halten die Kommentare in `app/sync.py` unsere Standards ein?“
- 4: „Hat sich die Bereinigung verschlechtert?“
- 5: „Prüfe meinen letzten Commit gegen die Code-Standards.“
- 6: „Gib mir den Regelblock für eine Task, die `app/service.py` und `tests/test_service.py`
  ändert.“
- 7: „Achte auf Klassengröße und Kommentare — was verletzt hier unsere Regeln?“

**Abnahme außerhalb des Harness:** `check --paths backend/app` auf eine Kopie von
consistent-claude, Stand 94a3b56, gestartet mit dem Interpreter des Repos (`uv run python`),
bei Startwerten.

- **Erwartet:**
  - CS-FILE-SIZE: `manager.py`, `services.py`, `worktree.py`, `inbox.py`.
  - CS-CLASS-SIZE: `SessionManager` (94 Methoden), `Services` (52), `_Runtime` (41 Felder),
    `ClaudeSDKDriver` (13 Attribute).
  - CS-DOCSTRING: 80 Befunde.
- **Codezeilen:** Zwei unabhängige Zählungen ergaben je Datei leicht verschiedene Werte (2 464
  bzw. 2 540 für `manager.py`). Der Report nennt die Werte des Skripts und erklärt jede
  Abweichung, die eine Datei über oder unter die Grenze bringt.

## Alternatives considered

- **Regeln in jede konsumierende Skill kopieren** (subagent-dev, work-plan, setup-repo,
  deep-review). Verworfen: vier Kopien laufen auseinander. Das Skill-Dokument berichtet von
  einem veralteten Satz in einer Skill-Datei, der in jedem Lauf ein totes Flag weitergab.
  Hätte gewonnen, wenn es nur einen Konsumenten gäbe.
- **Nur CLAUDE.md und `.claude/rules/` über setup-repo.** Verworfen als einziger Weg: Es erreicht
  die Task-Dateien von subagent-dev nicht deterministisch, und consistent-claude lädt das
  Nutzerverzeichnis nicht. Bleibt als zusätzlicher Weg für Arbeit ohne Plan.
- **Nur im Regelregister von consistent-claude.** Verworfen: Das Register entsteht erst in
  Bauabschnitt B, und consistent-claude führt Pläne über subagent-dev aus.
- **Eine Skill je Sprache.** Verworfen: Sechs Skills konkurrieren um denselben Trigger
  (Spec 00 §5), und `core.md` stünde sechsmal da.
- **`check` startet auch Ruff, ESLint und clippy.** Verworfen: Das gehört in den Prüfbefehl des
  Repos. Die Werkzeuge sind Tier 3 und fehlen oft; in consistent-claude gibt es kein ESLint und
  keinen Python-Typprüfer. Hätte gewonnen, wenn Repos keinen Prüfbefehl hätten.
- **Baseline mit Fingerabdruck je Befund** wie im Konzept repo-review. Verworfen für die
  Bereinigung: Zählungen je Prüfung und Datei sind robust gegen verschobene Zeilen und reichen
  für „darf nicht steigen“. Der Fingerabdruck steht trotzdem in `report.json`, für die zentrale
  Sammlung.
- **YAML für die Konfiguration.** Verworfen: PyYAML wäre Tier 2. `tomllib` gehört zur Stdlib.
- **Startwerte als Konstanten im Skript.** Verworfen: Dann stünden sie zweimal. Das Skript liest
  `assets/config.toml`.
- **Test-Smells (Test ohne Assertion, echte Uhr).** Zurückgestellt: In consistent-claude prüften
  33 von 37 Tests ohne direkte Assertion über Hilfsfunktionen. Eine Heuristik hätte vor allem
  Fehlalarme. Ein-Fall-Tests findet Mutation-Testing; das gehört in die Specs zu test-first
  und testing-strategy.

## Out of scope

- Linter ausführen und in den Prüfbefehl eintragen: setup-repo.
- Den Regelblock in Task-Dateien schreiben; Task-Name, Effort und Triage der Review-Befunde:
  subagent-dev, work-plan und deep-review, jeweils in einer Folge-Spec.
- Urteilsregeln prüfen (Zuschnitt, Duplizierung, Kopplung): deep-review mit Teilprüfungen und
  die geplante quality-review.
- Testqualität und Mutation-Testing: test-first, testing-strategy, writing-testcases.
- Importzyklen und Schichten: architecture-map, Import-Linter.
- Code ändern oder automatisch reparieren.

## Open questions

- *Annahme:* Die Regel-IDs sind die Kennungen des Regelkatalogs (LEG-01 …), die mechanischen
  Prüfungen tragen `CS-…`. — widersprich, falls eigene Präfixe je Sprache gewünscht sind.
- *Annahme:* Die Startwerte folgen KO-3 und KO-5 aus Standard 3 sowie AR-14 aus dem
  unversionierten Vorschlag für consistent-claude: 500 Codezeilen je Datei, 30 Methoden und
  10 Attribute je Klasse, 8 Zeilen je Docstring, 3 Kommentarzeilen am Stück. Dazu kommen
  200 Zeilen Svelte-Script (Bewertung 4.2) und 1000 Codezeilen je Testdatei (neu, ohne
  Vorbild). Sie sind Konvention, nicht belegt. — widersprich, falls andere Startwerte.
- *Annahme:* Konfiguration als TOML, Python ≥ 3.11. — widersprich, falls JSON.
- *Annahme:* Delphi bekommt Regeltext und die zeilenbasierten Prüfungen. FixInsight und
  SonarDelphi sind ungeprüft und stehen nicht in den Bausteinen.
- *Annahme:* Svelte, TypeScript und Rust werden zeilenbasiert geprüft, ohne Parser.
- **Für den Bau zu entscheiden:**
  - Ob CS-FILE-SIZE für Testdateien sinnvoll ist oder nur `aus` in der Vorlage. In
    consistent-claude haben 8 Testdateien über 1 000 Codezeilen (Review gemessen).
- **Für die Folge-Spec setup-repo offen:** setup-repo liegt im Plugin evaluated-setup,
  code-standards in evaluated-dev. Der Pfad `${CLAUDE_SKILL_DIR}/../code-standards/` trägt dort
  nicht. Mögliche Lösungen: Suche über `installed_plugins.json` (wie `detect_repo.py`) oder eine
  Kopie der Bausteine beim Sync.
- **Ungemessen:**
  - Ob der Regelblock die Fix-Runden senkt. Messbar erst, wenn subagent-dev ihn ausliefert:
    ein Bauabschnitt mit und einer ohne.
  - Trigger und Routing sind eine Stichprobe (Eval 7).
  - Der Starter unter Windows (siehe known-limits, setup-repo).
  - claude.ai ohne Shell. Dort gilt nur der Regeltext, `check` ist „ungeprüft“.

## Next steps

1. Plan mit `impl-plan` (16); Bau nach `skill-forge` (17), Schritte 3 bis 7. Plugin
   evaluated-dev. Routing-Zeile in Spec 00 §5 und `README.md`.
2. Folge-Spec subagent-dev, work-plan und deep-review:
   - `rules` in „Global Constraints“ jeder Task-Datei.
   - Pflichtabschnitte „Global Constraints“ und „Modulschnitt“, Hotspot-Lint.
   - Task-Name `<Task>-<Wort>`, Modell und Effort per Hook.
   - Triage der Review-Befunde (Bewertung 8.7).
   - Teilprüfungen mit IDs dieser Skill.
3. Folge-Spec setup-repo:
   - Linter-Bausteine und `check` im Prüfbefehl vorschlagen, mit Bereinigungsmodus.
   - Pfadgebundene Regeln aus den Referenzen.
   - Die Plugin-Grenze lösen (Open questions).
4. Folge-Specs: test-first (Einordnung des Rots, Triage, `case_id`), writing-testcases,
   quality-review.
