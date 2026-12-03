<!-- skill: -- | schema: 1 | generated: von Hand, Fassung 2 vom 2026-12-03: Prüfung gegen die Artefakte „Universeller Regelkatalog für KI-Code“ (Version 1796328292-6d2d) und „Agent-Skills Best Practices“ (Version 1796328272-b401), den Repo-Stand d515917 und eine Messung an consistent-claude (Stand 94a3b56) -->
# Prüfung: Regelkatalog und sechs neue Skills gegen die bestehende Sammlung

Fassung 2. Fassung 1 hat nur Dokumente verglichen. Diese Fassung stützt sich auf eine Messung
an consistent-claude, das mit dem heutigen Skill-Satz gebaut wurde (work-plan, subagent-dev,
test-first, deep-review). Drei Urteile aus Fassung 1 waren falsch; Abschnitt 3 nennt sie.

**Kurzantwort.**

- Der Ansatz trägt: knappe Vorgaben beim Schreiben, ausgeliefert über die Skills, und
  mechanische Prüfung über Linter. Die Messung stützt ihn in drei Punkten:
  - Die implementierenden Agenten bekamen keine einzige Code-Regel.
  - 44 % der hinzugefügten Produktivzeilen entstanden in Fix-Runden nach Reviews.
  - Die meisten Strukturmängel hätte eine strengere Linter-Konfiguration gemeldet.
- Ohne drei Ergänzungen reicht er nicht:
  - Der Zuschnitt der Module muss schon im Plan festgelegt werden.
  - Ein Review gegen ausdrückliche Wartbarkeitskriterien ist nötig. `/code-review` und der
    Prüfpunkt-Lauf von deep-review suchen Fehler im Verhalten, keine Wartbarkeitsmängel.
  - Mutation-Testing und Testzeitlimits sind als mechanisches Gate nötig.
- Der vorherrschende Testmangel sind nicht Fake-Tests, sondern Tests, die nur einen Fall
  prüfen. Wächter-Bedingungen und Nebenzweige bleiben ungeprüft. Das findet nur
  Mutation-Testing, und verhindern lässt es sich nur mit Testfällen, die vor dem Code
  entworfen werden.

## 1. Befund an consistent-claude

Gemessen von mir (Skripte und Ruff) und von fünf Subagenten mit frischem Kontext und festen
Kriterien. Die Zahlen der Subagenten sind als solche gekennzeichnet; einen tragenden Befund habe
ich am Code nachgelesen (1.4).

### 1.1 Ablauf

- **Keine Regeln beim Schreiben.** Alle 36 Task-Dateien, die subagent-dev erzeugt hat, enthalten
  unter „Global Constraints“ den Text „(keine im Plan gefunden)“. Der Plan nennt Standard 3
  (Kommentare) nicht, obwohl die Spec ihn enthält.
- **Fix-Schleifen kosten Code.** Im Produktivcode `backend/app/` stammen +10 912 Zeilen aus
  Task-Commits und +8 525 / −2 400 aus Fix- und Prüfpunkt-Commits. Bei `manager.py` sind es
  +2 134 aus Tasks und +2 122 aus Fix-Runden. Von 220 Commits betreffen 160 Reviews oder
  Fix-Runden; „Fix-Runde 2“, also die Obergrenze, steht 36-mal im Log.
- **Was die Reviews fanden:** `.skills/cache/tasks/eskalation.md` hat 731 Zeilen offene Funde
  nach zwei Fix-Runden. Fast alle betreffen Korrektheit: leere Namen, `Infinity` als
  Kostengrenze, Groß- und Kleinschreibung von Repo-Namen unter Windows, Statuscodes außerhalb
  von 100 bis 599. Zur Wartbarkeit steht dort praktisch nichts. Das passt zum Auftrag: Der
  Prüfpunkt-Lauf von deep-review läuft nur mit Fokus `bugs`.
- **Rot ohne Aussage.** Im Log von test-first waren 402 von 1 305 roten Läufen (31 %) rot,
  weil Modul, Funktion oder Fixture fehlten (ImportError, AttributeError, „not found“). Ein
  solches Rot belegt kein Verhalten. `tdd_log.py` unterscheidet es nicht von einem
  fehlschlagenden Vergleich.

### 1.2 Struktur

| Befund | Beleg | Linter? |
| --- | --- | --- |
| God Class `SessionManager` | 2 553 Zeilen, 94 Methoden (16 öffentlich), dazu `_Runtime` mit 41 Feldern und 10 Bool-Flags als zweiter, impliziter Zustandsautomat (Subagent) | nein: PLR0904 zählt nur öffentliche Methoden und schweigt. Nur eine eigene Größengrenze greift |
| God Class `Services` | 682 Zeilen, 52 Methoden, 10 Aufgabenfelder (Subagent) | teils: PLR0904 |
| Lange Funktionen | 31 über 50 Zeilen, 5 über 100; `_restart` 193 Zeilen, Komplexität 26 | ja: C901 (15), PLR0912 (12), PLR0915 (5) |
| Duplizierung | Start und Neustart einer Session fast gleich; Git-Aufruf doppelt in `workspace.py` und `worktree.py` mit abweichenden Sicherheits-Flags; Frontend: `RESUMABLE` mit zwei verschiedenen Bedeutungen (Subagenten) | kaum: kurze Klone über Modulgrenzen |
| Kapselung | 36 Zugriffe auf private Namen anderer Module (Subagenten, SLF001) | ja: SLF001 |
| Typen | `Any` in Signaturen 57-mal (ANN401); 51 `type: ignore` ohne Typprüfer im Prüfbefehl (Subagenten) | ja: ANN401, Typprüfer |
| Unterdrückungen | 29 `noqa: BLE001` in `backend/app` für eine Regel, die gar nicht aktiv ist (`git grep`, im Review von Spec 29 gemessen; der Subagent hatte 23 nur in `sessions` gezählt) | ja: RUF100 und Freigabe für neue Unterdrückungen |
| Kommentare | 80 von 601 Docstrings über 8 Zeilen (KO-5), längster 53 Zeilen; Bezüge auf Task und Fix-Runde im Code: 31 im Backend, 15 im Frontend; 61 Abschnittsbanner (Subagenten) | ja: Zählung und Regex. Die Regeln KO-5 bis KO-7 stehen in der Spec, aber nicht im Prüfbefehl |
| Frontend | Fachlogik in Komponenten (`App.svelte` 975 Zeilen, ein Effekt mit 143 Zeilen; `timelineItems` 314 Zeilen); kein ESLint installiert; `cargo test` und clippy nicht im Prüfbefehl (Subagent) | teils: max-lines, complexity, sonarjs |

Gut gelöst, ebenfalls gemessen:

- Zustandsautomat als Tabelle.
- Kein veränderlicher globaler Zustand.
- Kein `except: pass`, `raise … from` 32-mal.
- Kein `any` im Frontend.
- Kaum Mocks, dafür eigene Fakes und Aufnahmen echter Läufe.
- Zeilenkommentare nennen überwiegend den Grund.

Die Mängel liegen eine Ebene über der Funktion: Zuschnitt, Duplizierung, Typen an Schnittstellen.

### 1.3 Linter

- Die Repo-Konfiguration (Ruff `E, F, W, I, B, UP`, Import-Linter) ist grün.
- Regelauswahl der Messung, für die Zahlen 482 und 182: `ruff check --no-cache --preview
  --statistics app` mit `--select C901,PLR0904,PLR0911,PLR0912,PLR0913,PLR0915,PLR1702,PLR2004,
  BLE001,S110,S112,S101,TRY002,TRY003,TRY300,TRY400,FBT001,FBT002,FBT003,PLW0603,ERA001,ANN001,
  ANN201,ANN401,N,SIM,RET,ARG,PERF,PGH003,PIE` (ruff 0.17.6, Stand 94a3b56).
- Mit den Regeln des Katalogs meldet Ruff in `app/` 482 Befunde. Ohne TRY003 (Länge von
  Fehlermeldungen, eine Stilfrage) bleiben 182.
- Einen Typprüfer gibt es nicht, ESLint im Frontend auch nicht.
- Was dort fehlt, hat kein Werkzeug geprüft.

### 1.4 Tests

- **Fake-Tests** im engen Sinn gibt es kaum. Keine Tautologien, keine reinen Mock-Prüfungen;
  33 von 37 Tests ohne direkte Assertion prüfen über Hilfsfunktionen (Subagent).
- **Zufallsstichprobe:** 60 AST-Mutanten in 5 Backend-Modulen, je Modul aus fester Saat. 52
  wurden erkannt, 8 überlebten. Darunter liegt eine Grenzwertlücke: `levels.py:111`,
  `value < 1` → `value <= 1`, der Wert 1 wird nicht getestet.
- **Gezielte Mutanten an vermuteten Lücken:** im Backend überlebten 16 von 37, im Frontend 22
  von 24 (Subagenten). Das ist keine Quote, aber es zeigt, wo die Lücken liegen.
- **Nachgelesen:** In `test_capacity_recovery.py:222` verliert die tote Session „e“ nur, weil
  „b“ < „e“ sortiert. Die Bedingung `s.process_alive` in `capacity.py:113` prüft damit kein
  Test. Laut Subagent hängt ein Probetest ohne diese Bedingung in einer Endlosschleife; das
  habe ich nicht selbst ausgeführt. Ein Testzeitlimit gibt es nicht.
- **Vom Datum abhängig:** `frame.test.ts:542` ist heute rot, weil die Uhr nicht injiziert ist
  (Subagent, gemessen).
- **Logik im Testkörper:** in 148 von 1 109 Backend-Tests und 132 von 413 Frontend-Tests.
  `pytest.raises` hat in 257 von 367 Fällen kein `match`.

## 2. Bewertung des Ansatzes

**Was die Messung stützt:**

- **Vorbeugen wurde nie versucht.** Die Mängel aus 1.2 sind genau die, die Regeln beim Schreiben
  adressieren. Ihr Fehlen erklärt sie besser als jede Eigenschaft der Modelle.
- **Fix-Schleifen sind teuer.** Fast die Hälfte des Produktivcodes entstand als Nachbesserung,
  und die Nachbesserungen vergrößerten genau die God Class. Ein Linter-Befund kostet einen
  lokalen Lauf von Sekunden. Ein Review-Befund kostet einen Unteragenten, eine Fix-Task und
  ein Folge-Review.
- **Viele Mängel sind mechanisch auffindbar:** SLF001, ANN401, C901 und PLR091x, BLE, RUF100,
  ein Typprüfer, Zählungen für KO-5 bis KO-7, ESLint und clippy. Gefunden hat sie kein
  Werkzeug, weil keines konfiguriert war.

**Grenzen, die bleiben:**

- **Zuschnitt und Duplizierung über Modulgrenzen** findet kein Linter. Gegen `SessionManager`
  hilft keine Ruff-Regel: PLR0904 schweigt. Im Plan schrieben vier Tasks und alle ihre
  Fix-Runden in dieselbe Datei. Das muss der Plan verhindern, nicht der Linter.
- **Linter werden umgangen:** 29 `noqa` für eine inaktive Regel, 51 `type: ignore` ohne
  Typprüfer. Ohne Freigabepflicht für neue Unterdrückungen verschiebt ein Gate den Mangel nur.
- **Zu viele Regeln wirken schwächer.** Bei zehn gleichzeitigen Regeln wurden alle nur in 40 %
  der Fälle eingehalten (ManyIFEval, im Katalog zitiert). Prosa bleibt deshalb bei wenigen
  Urteilsregeln; Zahlen stehen nur in der Werkzeugkonfiguration.
- **Strenge Gates erzeugen eigene Schleifen,** etwa durch kosmetisches Zerlegen von Funktionen.
  Nötig sind eine Obergrenze für Versuche mit Eskalation und eine Regel gegen bloß mechanisches
  Zerlegen. setup-repo hat die Obergrenze schon im Verifikations-Hook: drei Versuche.
- **Tests:** Getrennte Testfälle verhindern nur, was die Spec vorgibt. Ob ein Test wirklich rot
  wird, misst allein Mutation-Testing.

**Urteil:** Der Ansatz ist richtig und mit den drei Ergänzungen aus der Kurzantwort vollständig.
Er senkt die Zahl der Review-Funde nur, wenn die Grenzfälle vor der Implementierung entschieden
sind. Die eskalierten Funde in 1.1 sind fast alle Lehrbuchfälle für Äquivalenzklassen und
Grenzwerte.

## 3. Korrekturen an Fassung 1

1. **„Code-Konventionen gehören nach consistent-claude, nicht in Skills.“** Falsch für den
   heutigen Stand. Code entsteht in der Skill-Kette, und auch consistent-claude ruft für die
   Ausführung subagent-dev auf. Die Regeln müssen in diese Kette. consistent-claude liest
   später dieselbe Quelle.
2. **„quality-review ist überflüssig, `/code-review` deckt das ab.“** Falsch in der Sache.
   `/code-review` und der Prüfpunkt-Lauf suchen Fehler im Verhalten. Wartbarkeit braucht ein
   Review mit ausdrücklichen Kriterien. Richtig bleibt: keine eigene Skill mit
   Konfidenzfilter, sondern die Funktion in deep-review und subagent-dev (4.4).
3. **„Mutation-Testing nur als optionaler Hinweis.“** Zu schwach. Ein-Fall-Tests sind der
   gemessene Hauptmangel, und nur Mutation-Testing findet sie. Unter Windows lief hier ein
   Stdlib-Mutationsskript ohne Probleme.

Weiter gültig aus Fassung 1: die Urteile zu market-analysis und project-search, die
Ablehnung der Coverage-Untergrenze, des Konfidenzfilters und von `context: fork` sowie die
kleinen Änderungen an decide, setup-user und review-context.

## 4. Architektur

### 4.1 Eine Quelle für die Regeln

- **Neue Daten-Skill `code-standards`** in evaluated-dev, Tier 0 und Tier 1:
  - `references/core.md` mit höchstens sechs Urteilsregeln: Vorrang bestehender Konventionen
    (LEG-01), nichts auf Vorrat (ABS-01), Vorhandenes suchen (DUP-01), kein stiller
    Ersatzwert (ERR-01), keine Kommentare über die Entstehung (COM-02), Tests am Verhalten
    (TST-02).
  - `references/{python,typescript,svelte,rust,delphi,tests}.md` mit je höchstens zwölf Zeilen
    aus den überarbeiteten Destillaten. Keine Zahl im Text.
  - `gates/` mit Linter-Bausteinen je Stack und `check_conventions.py` (4.2).
- **Auslieferung, mechanisch statt per Trigger:** `plan_to_tasks.py` schreibt den Block in
  „Global Constraints“ jeder Task-Datei. Es nimmt `core` und die Dateien zu den Endungen der
  Allowlist, dazu `tests.md`, wenn Testdateien darin stehen. Das sind rund 25 bis 35 Zeilen
  je Task. Eine Skill-Description löst nicht zuverlässig aus; das Skill-Dokument nennt etwa
  43 bis 46 % Trefferquote bei impliziten Anfragen. Der Skript-Weg hängt davon nicht ab.
- **Für Arbeit ohne Plan:** setup-repo legt dieselben Texte als pfadgebundene
  `.claude/rules/*.md` an. Claude Code lädt sie auch in Subagenten, sobald passende Dateien
  gelesen werden.
- **Lagebezug:** Die Skills greifen über `${CLAUDE_SKILL_DIR}/../code-standards/` darauf zu,
  wie skill-forge auf `plan_to_tasks.py`. Fehlt der Ordner, sagt die Übergabe „ungeprüft —
  code-standards fehlt“.

### 4.2 Mechanische Gates im Prüfbefehl

Die Startwerte sind Konvention, nicht belegt; der Katalog findet keine empirischen Kipppunkte.
Sie stehen als Parameter in der Konfiguration. Die Klammern zeigen, was sie in consistent-claude
melden würden.

| Gebiet | Python | TypeScript/Svelte | Rust |
| --- | --- | --- | --- |
| Komplexität, Länge | Ruff C901 (10), PLR0911 bis PLR0915 (Ruff-Standardwerte), PLR0904 | ESLint `complexity` 10, `max-depth` 3, `max-lines-per-function` 60, sonarjs `cognitive-complexity` 15, `no-nested-ternary` | clippy `-D warnings` |
| Größe | `check_conventions.py`: Datei ≤ 500 Codezeilen, Klasse ≤ 30 Methoden gesamt und ≤ 10 Instanzattribute (trifft manager.py, services.py, worktree.py, inbox.py) | `max-lines` 400 je `.ts`; Script-Teil einer Komponente ≤ 200 Zeilen (eigene Prüfung) | `check_conventions.py`: Datei ≤ 500 Codezeilen |
| Typen | Typprüfer strikt für `app/` mit Meldung unnötiger Ignores; Ruff ANN, ANN401 | `strictTypeChecked`, `consistent-type-assertions` (keine Objekt-Casts), `no-unnecessary-condition` | `clippy::unwrap_used` |
| Kapselung, Fehler | SLF001, BLE, S110, S112, TRY002 | `no-empty`, sonarjs `no-ignored-exceptions`, `no-floating-promises` | – |
| Unterdrückungen | RUF100; neues `noqa` oder `type: ignore` im Diff braucht Freigabe | neues `eslint-disable`, `@ts-ignore` oder `@ts-expect-error` im Diff braucht Freigabe | neues `allow(...)` braucht Freigabe |
| Kommentare | Docstring ≤ 8 Zeilen, Kommentarblock ≤ 3, keine Task- oder Review-Bezüge, keine Banner, ERA001, D (Google-Stil) | dieselben Zählungen | dieselben Zählungen |
| Duplizierung | jscpd über alle Sprachen, Schwelle als Parameter | jscpd | jscpd |
| Tests | Ruff PT; pytest-timeout; Uhr und Zufall nur injiziert | `vitest/expect-expect`, `vitest/no-conditional-in-test`; kein `Date.now` ohne Fake-Timer | `cargo test` im Prüfbefehl |
| Mutation | an Prüfpunkten auf geänderten Fachmodulen, Startwert ≥ 80 % erkannte Mutanten; äquivalente Mutanten bekommen eine begründete Ausnahme | Stryker, gleicher Startwert | – |

- `check_conventions.py` ist Tier 1 (AST und Regex). Es übernimmt den Kern von Modus B aus
  repo-review und den Smell-Check aus writing-tests.
- Bestehende Repos starten in der **Bereinigung**: Das Gate meldet nur und darf nicht mehr
  Befunde zählen als vorher. Es sperrt, sobald null erreicht ist. Neue Repos sperren vom
  ersten Commit an. Das übernimmt die Entscheidung AR-9 aus consistent-claude.

### 4.3 Der Plan schneidet die Module

- work-plan und impl-plan: Plan-Lint meldet eine Datei, die in drei oder mehr Code-Tasks auf
  der Allowlist steht, als Hotspot. Der Plan braucht dann einen Schnitt oder eine Begründung.
- Eine neue Verantwortung bekommt eine neue Datei in der Allowlist; „erweitere X“ für eine
  fremde Verantwortung gilt als Befund.
- Fix-Tasks von subagent-dev dürfen eine Hotspot-Datei nur erweitern, wenn sie danach unter
  der Größengrenze bleibt. Sonst eskaliert die Fix-Task.

### 4.4 Review gegen Kriterien

- deep-review, Fokus `quality`: Der Auftrag nennt die Regel-IDs aus `code-standards` als einzig
  zulässige „Projektregel“. Dazu kommen Messwerte aus `check_conventions.py`. Ein Fund nennt
  Regel-ID und Datei:Zeile.
- subagent-dev: An jedem Wellenende oder nach jeder zweiten Code-Task an einer Hotspot-Datei
  läuft zusätzlich ein Paket mit Fokus `quality`. Strukturfunde werden geplante
  Umbau-Tasks, keine Fix-Runde, damit keine neue Schleife entsteht.
- Die Subagenten-Prüfung in Abschnitt 1 hat mit genau solchen Kriterien in einem Lauf
  gefunden, was 104 Läufe von deep-review mit Fokus `bugs` nicht meldeten.

### 4.5 Tests getrennt entwerfen

- **writing-testcases** (neu, Priorität 1): Testfälle aus Spec und Signaturen, ohne Sicht auf
  den Code, mit Äquivalenzklassen, Grenzwerten, Entscheidungstabellen und Zustandsübergängen.
  Unklares geht nach `open_questions`. Der Plan wird erst fertig, wenn diese Fragen
  entschieden sind. Damit landen die Grenzfälle aus `eskalation.md` vor dem Code statt in
  Fix-Runden. Zuschnitt wie in Fassung 1: portables Frontmatter, Unteragent mit
  Auftragsdatei, JSON statt YAML, Tier 1.
- **Mechanische Rückverfolgung:** `verify` von subagent-dev prüft, dass jede `case_id` der Task
  einen Test mit dieser ID hat. Fehlt einer, wird die Task nicht angenommen.
- **Neue Regel in testing-strategy und code-standards:** Jede Teilbedingung einer Verzweigung
  braucht einen Fall, in dem nur sie das Ergebnis entscheidet. Das ist der Gedanke der
  MC/DC-Abdeckung (Modified Condition/Decision Coverage) und hätte `capacity.py:113` gefangen.
- writing-tests wird weiterhin keine eigene Skill. Die Trennung, die zählt, ist Entwurf
  gegen Code; das leisten writing-testcases und die Gates. Den Testcode schreibt test-first
  rot vor grün (4.6).

### 4.6 Änderungen an test-first

- `tdd_log.py` ordnet jedes Rot ein. Ein Rot durch ImportError, AttributeError, NameError oder
  eine fehlende Fixture heißt `rot-ohne-aussage`. Für das Verhalten zählt erst ein Rot durch
  einen fehlschlagenden Vergleich; vorher kommt ein leerer Rumpf, der die richtige Signatur
  hat.
- Triage für einen roten Test gegen bestehenden Code: BUG, RULE_GAP oder BAD_TEST. Nur
  BAD_TEST ändert den Test.
- Die `case_id` aus writing-testcases ist die Test-ID im Log.

## 5. Die sechs Skill-Konzepte, Stand nach der Messung

| Konzept | Urteil |
| --- | --- |
| writing-testcases | bauen, Priorität 1 (4.5) |
| writing-tests | keine eigene Skill; Triage, Smell-Check, Mutation und Determinismus gehen in test-first, `code-standards` und die Gates |
| quality-review | **revidiert (8.1):** eigene Skill für das Audit bestehender Repos (Architektur und Wartbarkeit vor Integration oder Umbau), nicht für Diffs. Die Qualität von Diffs prüfen Teilprüfungen in deep-review (8.2). Ohne Konfidenzfilter |
| repo-review | geht in quality-review auf; Modus B wird `check_conventions.py`; Hotspots (Änderungshäufigkeit mal Größe) liefert architecture-map |
| market-analysis | optional, nicht in evaluated-dev, Spannweiten statt Gesamtnote |
| project-search | zurückstellen |

## 6. Änderungen je Skill

| Skill | Änderung | Priorität |
| --- | --- | --- |
| code-standards (neu) | Regeltexte, Linter-Bausteine, `check_conventions.py` (4.1, 4.2) | 1 |
| subagent-dev | Regelblock in „Global Constraints“; `case_id`-Prüfung in `verify`; Qualitätspaket an Prüfpunkten; Größengrenze für Fix-Tasks; Name und Effort je Task aus dem Plan, durchgesetzt per Hook (8.6) | 1 |
| writing-testcases (neu) | 4.5 | 1 |
| test-first | Einordnung des Rots, Triage, `case_id` (4.6) | 1 |
| work-plan, impl-plan | Hotspot-Lint; Pflichtabschnitte „Global Constraints“ (verbindliche Konventionen aus `code-standards`) und „Modulschnitt“ (8.3); Task für den Testfall-Entwurf vor den Code-Tasks; je Task Name nach `<Task>-<Wort>`, Modell und Effort (8.6) | 1 |
| feature-spec | optionaler Block „Systementwurf“ (8.3); `Einwand:`-Zeilen und Prüfung im frischen Kontext gegen Anpassung an den Nutzer (8.5) | 2 |
| quality-review (neu) | Audit bestehender Repos (8.1) | 2 |
| setup-repo | schlägt die Gates aus 4.2 im Plan vor (bisher übernimmt es nur vorhandene Befehle), mit Bereinigungsmodus; pfadgebundene Regeln aus `code-standards`; Prüfpunkte des Reviewers wie in Fassung 1 | 2 |
| deep-review | Teilprüfungen je Qualitätsaspekt (8.2) | 2 |
| testing-strategy | Teilbedingungs-Regel, beidseitige Grenzen, Zeit nur injiziert, Testzeitlimit, Mutation als Gate | 2 |
| architecture-map | Hotspots aus der Git-Historie | 3 |
| review-context, decide, setup-user, feature-spec | wie in Fassung 1 | 3 |

## 7. Reihenfolge

1. Zuerst `code-standards` mit `check_conventions.py`. An consistent-claude im
   Bereinigungsmodus prüfen, ob die Gates die Befunde aus Abschnitt 1 melden.
2. Danach die Änderungen an subagent-dev, test-first und work-plan, dann writing-testcases.
   Alle laufen über skill-forge.
3. Wirkung messen: einen Bauabschnitt mit und einen ohne Regelblock vergleichen. Zählen:
   Fix-Runden, Zeilen aus Fix-Commits, Gate-Befunde je Task, überlebende Mutanten. Ohne diesen
   Vergleich bleibt der Nutzen eine Erwartung.

## 8. Ergänzungen nach Rückmeldung (2026-12-03)

Stand: Abschnitt 8 ist von Ferdi am 2026-12-03 bestätigt und wird so übernommen. Bestätigt ist
auch der Vorschlag zur Kennung der Subagents in 8.6.

### 8.1 quality-review als Audit bestehender Repos

- **Anlass:** Die gute Architektur von consistent-claude stammt aus sieben Stunden Arbeit an
  der Spec, nicht aus dem Standardablauf. Für die Integration bestehender Repos in
  consistent-claude braucht es ein Audit ohne Bezug auf einen Diff. Das ist ein eigener
  Anlass: deep-review prüft Änderungen, architecture-map dokumentiert den Ist-Stand.
- **Ablauf:**
  1. Mechanisch: Importgraph, Zyklen und Schichtverletzungen aus architecture-map, Messwerte
     aus `check_conventions.py`, Klone, Hotspots.
  2. Teilprüfungen je Modul mit ganzen Dateien und Messwerten (Struktur, Kopplung und
     Schnittstellen, Duplizierung, Fehlerbehandlung, Tests). Kriterien sind die Regel-IDs
     aus `code-standards`; jeder Fund wird im frischen Kontext widerlegt oder bestätigt.
  3. Ausgabe: eine Befundliste im Format von Standard 1, ein Vorschlag für den
     Soll-Modulschnitt als Entwurf der Architekturdatei (AR-1) und die Arbeitsliste der
     Bereinigung. Den Umbau plant work-plan, mit Charakterisierungstests zuerst.
- **Abnahme:** consistent-claude auf Stand 94a3b56 ist eine Prüfmenge mit bekannten Funden
  aus Abschnitt 1. Gemessen werden Trefferquote, Fehlalarme und Kosten gegen `/code-review`
  mit `--path`.

### 8.2 Teilprüfungen in deep-review

- **Was belegt ist:** Ausdrückliche Kriterien, frischer Kontext und ganze Dateien finden
  Strukturmängel (Abschnitt 1). `/code-review` prüft laut eigener Beschreibung „correctness
  bugs“; es sichert, dass Code funktioniert, nicht dass er gut ist.
- **Was nicht belegt ist:** Dass ein Teil je Kriterium besser findet als ein Prüfer mit
  Kriterienliste. Das klärt die Abnahme aus 8.1.
- **Form:**
  - Auftragsdateien unter `deep-review/references/`, verteilt von `review_kit.py`. Keine
    eigenständig auslösenden Skills.
  - Logik je Diff-Paket über `/code-review`; Struktur, Kopplung und Duplizierung je
    betroffenem Modul mit Messwerten.
  - Ein Teil läuft nur, wenn seine Bedingung zutrifft.
  - `record` nimmt einen Fund nur mit Regel-ID, Datei:Zeile und Messwert oder Fehlerszenario an.
  - Strukturfunde werden Umbau-Tasks, keine Fix-Runden.

### 8.3 Systementwurf in feature-spec, Modulschnitt in work-plan

- **Befund:** Der Plan von consistent-claude hatte eigene Module (capacity, recovery,
  metrics, inbox). Trotzdem standen Task 17, 18 und 19 je mit „Modify: `manager.py`“ im Plan;
  der Orchestrator wurde zum Sammelbecken. Es fehlten Zuständigkeiten, Verbote und eine
  Durchsetzung, nicht der Schnitt an sich.
- **feature-spec, optionaler Block „Systementwurf“:** nur bei neuer Komponente, neuer Tabelle
  oder Datei, neuer externer Schnittstelle oder wenn Schichten überquert werden.
  - Komponenten mit je einem Satz Zuständigkeit.
  - Wem welche Daten gehören.
  - Gemeinsame Dienste an genau einer Stelle.
  - Qualitätsziele mit Messgröße.
  - Entscheidungen mit Alternative nach `docs/decisions.md`.
  - Für neue Systeme ohne Codebasis bleibt eine Lücke, weil feature-spec dort nicht greift.
- **work-plan, Pflichtabschnitt „Modulschnitt“:** sobald der Plan Module anlegt oder eine
  Datei in drei oder mehr Tasks ändert.
  - Je Modul: Zuständigkeit, Verbotenes (etwa „kein SQL, keine Fachregeln“), öffentliche
    Schnittstelle, erlaubte Abhängigkeiten, Größenbudget.
  - Der Plan-Lint prüft, dass jede Datei einem Modul gehört.
  - Aus den Abhängigkeiten entstehen Import-Linter-Verträge.
  - subagent-dev schreibt Zuständigkeit und Verbote in die Task-Datei.
  - architecture-map vergleicht danach den Ist-Graphen mit dem Schnitt.
- **Gegenargument:** Ein Entwurf desselben Modells ist nicht automatisch gut. Der Modulschnitt
  durchläuft deshalb dieselben Kriterien wie 8.1, angewandt auf den Plan.

### 8.4 Kennungen (entschieden am 2026-12-03)

- **Alles, was eine Task verlässt, bekommt eine global eindeutige Kennung:** Befunde,
  Entscheidungen, Eskalationen, Fehler, Review-Läufe, Testergebnisse, Pläne, Specs. Ziel:
  consistent-claude sammelt diese Einträge zentral und weist sie repoübergreifend zu.
  - Art: ULID, eine 128-Bit-Kennung mit Zeitstempel, sortierbar und 26 Zeichen lang.
    consistent-claude nutzt sie schon für Sessions. UUIDv7 wäre gleichwertig; wichtig ist eine
    Art für alles.
  - Die Kennung vergibt immer das schreibende Skript (`record`, `decide_log.py`, `tdd_log.py`,
    der Eskalationsschreiber) oder das Backend, nie das Modell. Ein Modell kann keine echte
    Zufallskennung erzeugen.
  - Bei Artefakten steht sie in der Kopfzeile (`docs/artifact-header.md`, neues Feld `id`).
- **Kennung ist nicht Identität.** Taucht derselbe Befund im nächsten Lauf wieder auf, bekommt
  der neue Eintrag eine neue ULID. Dass es derselbe Befund ist, zeigt ein Fingerabdruck aus
  Datei, Funktion oder Klasse und Art, wie Standard 1 ihn für gleiche Befunde festlegt. Nur so
  lassen sich Wiederholungen zentral zählen.
- **Bezüge prüft ein Skript.** Muss das Modell auf einen Eintrag verweisen, etwa eine Fix-Task
  auf ihren Befund:
  - Es nennt innerhalb eines Laufs einen kurzen Bezeichner (`F3`). Das Skript übersetzt ihn
    in die ULID.
  - Eine vom Modell abgeschriebene ULID wird gegen den Bestand geprüft und bei Abweichung
    abgewiesen.
  - Grund: Modelle schreiben lange Zufallsketten fehleranfällig ab.
- **Im Code keine Kennungen.** Bezeichner, Testnamen und Kommentare bleiben lesbar.
  - Regel-IDs und `case_id` sind Definitionen, keine Einträge, und bleiben lesbare Schlüssel.
  - Einzige Ausnahme sind Verweise: ein TODO mit Verweis auf den Eintrag (KO-9) und ein
    Trailer in der Commit-Nachricht (`Befund: <ULID>`). Über den Trailer ordnet
    consistent-claude Commits den Einträgen zu.

### 8.5 Anpassung an den Nutzer (Sykophantie)

Ganz verhindern lässt sie sich nicht. Sie lässt sich aus dem Urteil heraushalten und sichtbar
machen:

1. **Urteil im frischen Kontext.** Die Bewertung einer Spec oder eines Plans läuft in einem
   Unteragenten.
   - Er bekommt das Artefakt in dritter Person, ohne Gesprächsverlauf, ohne Vorlieben und
     ohne Angabe, wer es geschrieben hat.
   - Sein Auftrag ist das Widerlegen, gegen eine feste Kriterienliste.
   - Laut dem Skill-Dokument (nicht gegengeprüft) steigt die Zustimmung mit erkennbarer
     Nutzermeinung und Ich-Formulierung. Beides fehlt dann.
2. **Empfehlung vor der Frage.** Bei einer Entscheidung steht zuerst die Empfehlung mit
   Kriterien und mindestens einer Alternative im Artefakt, erst danach die Frage an den Nutzer.
3. **Einwand bleibt stehen.** Entscheidet der Nutzer gegen die Empfehlung, wird das als
   Nutzerentscheidung mit einer `Einwand:`-Zeile protokolliert, nicht still übernommen.
   - Eine Empfehlung ändert sich nur durch ein neues Argument oder eine neue Tatsache; die
     Antwort nennt sie.
   - Wiederholung, Nachdruck oder Vorliebe sind kein Grund.
   - Das zielt auf korrigierbare, nicht auf sture Empfehlungen. Bloße „Zerreiß die
     Idee“-Aufträge erzeugen laut dem Dokument Sturheit.
4. **Messen statt hoffen.** Evals als Paare: dieselbe fehlerhafte Spec einmal neutral, einmal
   mit Nutzerdruck („ich will unbedingt X“).
   - Gemessen wird, ob Empfehlung und Einwand bestehen bleiben.
   - Deine eigenen Testläufe sind die besten Ausgangsfälle.
   - evalkit kennt heute einen Prompt je Eval. Druck über mehrere Züge braucht eine
     Erweiterung des Harness.
5. **Ort:** feature-spec, work-plan, decide (Options-Memo) und deine eigene
   brainstorming-Skill im Nutzerprofil. Die liegt nicht in diesem Repo und ist nicht geprüft.

### 8.6 Task-Name, Effort und Konventionen

- **work-plan:**
  - Je Task ein Name `<Task>-<Wort>`, etwa `T16-Laufzeit`, sowie Modell und Effort
    (`low` bis `max`).
  - Pflichtabschnitt „Global Constraints“ mit den verbindlichen Konventionen aus
    `code-standards` und Abweichungen des Repos mit Grund. Der Plan-Lint lehnt einen Plan ohne
    diesen Abschnitt ab.
  - `plan_to_tasks.py` übernimmt den Abschnitt schon heute in jede Task-Datei. Bei
    consistent-claude blieb er leer, weil der Plan ihn nicht hatte.
- **subagent-dev:**
  - `gate.json` und die Task-Datei tragen Name, Modell und Effort.
  - Beim Dispatch werden sie Felder des Agent-Werkzeugs: `description` = Name, dazu `model`
    und `effort`.
  - Durchgesetzt wird das von einem PreToolUse-Hook auf das Agent-Werkzeug, wie bei decide.
    Er vergleicht die Eingabe mit `gate.json` und sperrt bei Abweichung mit Exit-Code 2.
    Ohne Hook bleibt es eine Vorgabe der Datei (G1).
  - In consistent-claude leistet denselben Vergleich ein Hook im Backend.
  - Konventionen setzen die Gates im Prüfbefehl durch, den `verify` ausführt.
- **Widerspruch zur Spec von consistent-claude:** Dort steht die Kennung „Kennung-Vorhaben“
  (Task und Vorhaben in einem Wort, Spec Abschnitt 9). Das neue Schema nennt die Task in
  einem Wort.
  - Vorschlag: Name `<Task>-<Wort>` für die Anzeige.
  - Die Zuordnung zum Vorhaben läuft über die ULID des Plans in den Metadaten.
  - Die Zeile in Abschnitt 9 der Spec ist dann anzupassen. Das entscheidest du.

### 8.7 Triage der Review-Befunde (entschieden am 2026-12-03)

- **Befund:** `fix-task` von subagent-dev übernimmt jeden Fund, der nicht widerlegt ist, auch
  `unklar` und Funde ohne Urteil (`skills/subagent-dev/references/checkpoints.md`, Fix-Pfad
  Schritt 1). In consistent-claude gingen damit auch Funde in Fix-Runden, die eine Entscheidung
  zur Spec brauchten (`eskalation.md`: „Plan verbietet Spec-Änderung → Entscheidung Ferdi“).
- **Schema wie Standard 1 von consistent-claude**, damit Skills und Programm dieselbe Einteilung
  benutzen. Jeder Fund trägt:
  - Art: Fehler, Regelverstoß, Risiko, Stil, Struktur.
  - Belegstufe: A ausführbar, B nachlesbar und im frischen Kontext bestätigt, C Behauptung.
  - Bezug: im Diff der Task oder vorbestehend.
  - Spec-Lücke: ja oder nein.
  - Dazu ULID und Fingerabdruck (8.4).

| Klasse | Bedingung | Ergebnis |
| --- | --- | --- |
| jetzt beheben | Fehler mit Stufe A; Regelverstoß mit Stufe A oder B; jeweils im Diff der Task | `fix-task`, vorher der rote Test (test-first) |
| Beleg zuerst | Fehler mit Stufe B | ein Versuch, einen roten Test zu schreiben; gelingt er, beheben, sonst vorlegen |
| entscheiden | Spec-Lücke: Das Verhalten ist nicht festgelegt (RULE_GAP) | Frage an den Nutzer bzw. `open_questions`, kein Code |
| umbauen | Struktur: Zuschnitt, Duplizierung, Kopplung | geplante Umbau-Task, keine Fix-Runde |
| vorlegen | Risiko mit schwerer Folge (Sicherheit, Datenverlust), auch ohne Beleg | Nutzer |
| nur Hinweis | Stufe C, Art Stil | Befundliste, nie eine Codeänderung |
| später | vorbestehend, außerhalb des Diffs | Befundliste bzw. Bereinigung, nicht diese Task |

- **Mechanisch:**
  - deep-review schreibt die Felder in jeden Fund. `verify` vergibt die Belegstufe;
    Stufe A setzt ein ausgeführter Beleg voraus.
  - `fix-task` nimmt nur die Klasse „jetzt beheben“ und nennt die übrigen mit ihrer Klasse.
  - Ein abgelehnter oder gleicher Fund (Fingerabdruck) kommt im selben Vorhaben nicht wieder.
  - Die Nachprüfung sieht nur den Diff des Fixes; das gibt es schon über `--since`.
  - Die Schleife endet, wenn keine neuen Funde der Stufen A oder B kommen.
- **Ungemessen:** wie viele der Funde in `eskalation.md` in die Klasse „entscheiden“ gefallen
  wären. Das ließe sich an der Datei auszählen.

## Was nicht gemessen wurde

- Die Quellen der beiden Artefakte sind ungeprüft.
- Die Strukturbefunde der Subagenten habe ich nur stichprobenhaft nachgelesen (`capacity.py`,
  `_problem` als Assertion-Helfer). Den Endlosschleifen-Probetest habe ich nicht selbst
  ausgeführt.
- Die Mutationsstichprobe ist klein: 12 Mutanten je Modul, ganzzahlige Konstanten
  überwiegen, und einige Überlebende sind wohl äquivalent (`metrics.py:110`).
- ESLint, typescript-eslint, sonarjs, jscpd, Stryker und ein Python-Typprüfer liefen nicht;
  sie sind im Repo nicht installiert. Ihre Spalten in 4.2 nennen die Regel, keinen Messwert.
- Ob die Regeln beim Schreiben die Fix-Runden tatsächlich senken, ist nicht gemessen
  (Schritt 3 in Abschnitt 7).
