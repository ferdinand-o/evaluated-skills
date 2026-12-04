# Spec 30: plan-regeln-triage — Code-Regeln in jeder Task-Datei, der Modulschnitt im Plan, und nur belegte Funde in der Fix-Runde

Skill-Spezifikation · Zyklus 30 · Entscheidung: subagent-dev, work-plan und deep-review werden die Konsumenten von code-standards: `generate` schreibt den Regelblock und den Modulschnitt in jede Task-Datei, der Plan-Lint verlangt bei Plänen im Schema 2 „Global Constraints“ und meldet Hotspots, ein Hook vergleicht Name, Modell und Effort jedes Dispatchs mit `gate.json`, `fix-task` ordnet jeden Fund in eine Klasse ein und übernimmt nur belegte, und der Fokus `quality` von deep-review wird in Teilprüfungen mit den Regel-IDs von code-standards zerlegt · Abgeglichen mit Spec 00, Spec 23, Spec 27, Spec 28 (deep-review-b) und Spec 29

## Problem

- **Die Task-Dateien tragen keine Code-Regel.** `render_task_file` kopiert nur den Abschnitt
  `## Global Constraints` des Plans (`plan_to_tasks.py`, `parse_plan`); fehlt er, steht dort
  „(keine im Plan gefunden)“. Das Template von work-plan hat den Abschnitt nicht
  (`skills/work-plan/assets/plan-template.md`, gelesen). In consistent-claude bekamen die
  implementierenden Agenten deshalb keine einzige Code-Regel, und 44 % der hinzugefügten
  Produktivzeilen entstanden in Fix-Runden (Bewertung
  `docs/assessment-regelkatalog-und-neue-skills.md`, Kurzantwort).
- **Der Plan schneidet keine Module.** Gemessen an den Plänen dieses Repos mit `parse_plan`:
  36 Dateien unter `docs/superpowers/plans/`, 28 parsbar, 276 Tasks; in 9 der 28 Pläne steht
  eine Code-Datei in drei oder mehr Tasks unter `Create` oder `Modify`
  (`plan_to_tasks.py` in 9 Tasks eines Plans, `review_kit.py` in 7). In consistent-claude
  wurde `manager.py` so zum Sammelbecken (Bewertung 8.3).
- **Name und Effort eines Dispatchs legt niemand fest.** `gate.json` trägt je Task nur
  `model` und `model_reason`; `MODELS` ist `("opus", "sonnet")`. Ob der Dispatch das Modell
  benutzt, verlangt nur die SKILL.md (G1).
- **`fix-task` behebt alles, was nicht widerlegt ist.** `_findings_list` lässt nur
  `verdict: widerlegt` weg; `bestätigt`, `unklar` und Funde ohne Urteil gehen in die
  Fix-Task. Aus der Liste von `/code-review` zählt jeder Fund. Eine Einteilung nach Art
  und Beleg gibt es nicht (Bewertung 8.7).
- **Der Fokus `quality` hat keine Kriterien aus einer Quelle.** Der Auftrag „Fassung 2“
  (`skills/deep-review/references/review-brief.md`) lässt als Grundlage eine „Projektregel“
  mit Fundstelle zu, nennt aber keine. `record` verwirft jedes Feld außer `file`, `line`,
  `summary`, `failure_scenario` und `evidence`. Für den Fokus gibt es laut
  `docs/known-limits.md`, Abschnitt deep-review, keine Messung.

## Constraints

- **Tier 1** für alle neuen und geänderten Skripte (Stdlib, Python ab `3.11` wie bisher).
  work-plan bleibt ohne eigenes Skript; der Lint gehört subagent-dev.
- **Kein Import fremder Skill-Skripte.** subagent-dev und deep-review rufen
  `check_conventions.py` als Prozess auf, über den Nachbarordner
  `<skill>/../code-standards/scripts/`. Die Schnittstelle ist die Kommandozeile `rules` und
  das Format seiner Ausgabe (Regelzeile `- **ABC-01** …` unter `## <abschnitt>`).
- **Gate-Grade:**
  - Regelblock, Modulschnitt und Einteilung der Funde schreibt ein Skript (G2: meldet).
  - Global Constraints, Modulschnitt und Hotspot meldet der Plan-Lint (G2).
  - Name, Modell und Effort beim Dispatch: G1 ohne Hook, G3 mit dem Hook aus
    `assets/hooks/`, den der Nutzer selbst einträgt. Spec 00 §4 sieht G3 nur bei
    irreversiblem Schaden vor; ein falsches Modell kostet einen Lauf, mehr nicht. Der Hook
    steht hier, weil Ferdi ihn am 2026-12-03 entschieden hat (Bewertung 8.6). Spec 00 §4
    bekommt beim Bau den Zusatz.
- **Zeilengrenzen:** `skills/subagent-dev/SKILL.md` höchstens 145 Zeilen, heute 145;
  `skills/deep-review/SKILL.md` unter 150, heute 149 (`tests/test_deep_review_kit.py`,
  Zeilen 5246 und 5663). Beide wachsen um keine Zeile: Ergänzungen ersetzen bestehende
  Zeilen oder hängen an ihnen, alles Weitere steht in `references/`.
- **Rückwärtsverträglich:**
  - Neue Pflichten des Plan-Lints gelten nur für Pläne mit `schema: 2` in der Kopfzeile.
    Pläne im Schema 1 (alle 36 vorhandenen, das Template von impl-plan) lintet das Skript
    wie bisher; `tests/test_plans_lint.py` bleibt unverändert grün.
  - Neue Schlüssel in `gate.json` stehen je Task hinter `consumers`. Die Muster der
    bestehenden Evals (`"model": …, "model_reason": …` direkt nacheinander) halten.
  - Der Schlüssel eines Funds in deep-review (`_finding_key`: `file`, `line`, `summary`,
    `failure_scenario`) bleibt, damit Urteile und `--since` weiter passen.
- **Neue Zuständigkeit, neue Datei.** `plan_to_tasks.py` hat 2674 Zeilen, `review_kit.py`
  8637 (gezählt mit `wc -l`). Triage, Hook-Skript und Teilprüfungen kommen in eigene
  Dateien desselben Skill-Ordners; Geschwister-Import wie in
  `skills/architecture-map/scripts/drift_check.py`.
- Deutsch mit englischen Bezeichnern. Schlüssel in JSON englisch, Werte deutsch, wie
  `verdict: "bestätigt"` und `state: "bereinigung"`.
- Was der Harness prüfen kann, steht in `evalkit/schema.py`: acht mechanische
  Assertion-Typen und `judge`.

## Approach

**Eiserne Regel:** *Kein Agent bekommt eine Code-Task ohne die Regeln seiner Dateien, und
kein Fund ändert Code, bevor ein Skript ihn eingeordnet hat.* Regelblock und Einordnung
schreibt ein Skript (G2); dass der Dispatch die Task-Datei benutzt und nur die Fix-Task
abarbeitet, verlangen die SKILL.md-Dateien (G1).

### Skill-Struktur

```
skills/subagent-dev/
├── SKILL.md                              Schritt 2: Regelblock, Name, Effort; Schritt 4: Dispatch mit description, model, effort; Schritt 6: Triage statt „alle Funde“; keine neue Zeile
├── references/task-file.md               Global Constraints mit Modulschnitt und Code-Regeln; Name und Effort; Maschinenblock mit name, effort, rules
├── references/checkpoints.md             Fix-Pfad mit Klassen, --accept und --decline, findings.jsonl; immer --verify; Qualitätslauf an Prüfpunkten; escalate
├── references/plan-lint.md               neu: Regeln des Plan-Lints für Schema 2 (Global Constraints, Modulschnitt, Hotspot, Name, Effort)
├── references/triage.md                  neu: Felder eines Funds, Klassentabelle, Reihenfolge der Regeln
├── assets/hooks/dispatch-guard.json      neu: Vorlage PreToolUse auf Agent, nie selbst installiert
├── scripts/plan_to_tasks.py              Tier 1 — parse_plan mit Name, Effort, Modulschnitt; generate mit Regelblock; lint mit Schema-2-Regeln; fix-task ruft die Triage; neu escalate
├── scripts/triage.py                     Tier 1 — neu: Klasse je Fund, triage.json, findings.jsonl
└── scripts/dispatch_guard.py             Tier 1 — neu: Hook-Skript, vergleicht tool_input mit gate.json

skills/work-plan/SKILL.md                 Schritt 4 und 6: Global Constraints, Modulschnitt, Name je Task; Contract
skills/work-plan/assets/plan-template.md  Kopfzeile schema: 2; Abschnitte Global Constraints und Modulschnitt; Zeilen Name, Modell, Effort
skills/work-plan/references/task-patterns.md   Name und Effort; Modulschnitt; Hotspot
skills/deep-review/SKILL.md               Zeile „Wartbarkeit, Qualität“ der Tabelle: Teilprüfungen; Übergabe: Klassen; keine neue Zeile
skills/deep-review/references/review-brief.md   Rückgabeformat mit kind, spec_gap, origin, severe, rule, value; Fassung 2 wird Rückfall ohne code-standards
skills/deep-review/references/parts.md    neu: die drei Teilprüfungen, Bedingung, Regeln, Auftragstext je Teil
skills/deep-review/references/packets.md  Teil-Pakete im Plan; id, fingerprint, evidence_level in findings.json
skills/deep-review/scripts/review_kit.py  Tier 1 — record und merge mit den neuen Feldern; plan --focus quality ruft parts
skills/deep-review/scripts/parts.py       Tier 1 — neu: Bedingungen, Regeln holen, Teil-Pakete, Prüfung der Regel-ID
skills/code-standards/SKILL.md            Abgrenzung: Regelblock ist eingebaut; „unverändert“ gilt für die Regelzeilen
evalkit/workspace.py                      fixture.json mit "neighbors": weitere Skills neben der geprüften
evals/subagent-dev/, evals/work-plan/, evals/deep-review/   neue Evals, siehe unten
evals/fixtures/rb-mixed/, rb-names/, tr-classes/, hs-plan/, wp-modules/, dr-parts/   neu
tests/test_subagent_dev_plan_to_tasks.py, test_subagent_dev_triage.py, test_subagent_dev_dispatch_guard.py, test_deep_review_parts.py, test_deep_review_kit.py, test_workspace.py
.claude/skills/subagent-dev/, .claude/skills/deep-review/   Projekt-Kopien über sync_skills.py
docs/known-limits.md, docs/superpowers/reports/   je Skill ein Abschnitt; Spec 00 §4 Zusatz zum Hook
```

### A · Regelblock und Modulschnitt in der Task-Datei (subagent-dev)

`generate` baut den Abschnitt „Global Constraints“ jeder Task-Datei aus drei Teilen, in
dieser Reihenfolge. Die sieben Sektionen der Task-Datei bleiben.

1. Der Text aus `## Global Constraints` des Plans, wie bisher.
2. `### Modulschnitt`: die Zeilen des Modulschnitts (Teil B), deren Modul eine Datei der
   Allowlist enthält, mit Zuständigkeit und Verbotenem. Fehlt der Abschnitt im Plan, fehlt
   der Teil.
3. `### Code-Regeln`: die Ausgabe von
   `check_conventions.py rules --files <allowlist> --out .skills/cache/tasks/rules-task-<N>.md`.
   Die Regelzeilen stehen wörtlich; die Kopfzeile fällt weg, und `## core` wird
   `#### core`, weil die Task-Datei ihre eigene Gliederung hat.

| Lage | Text unter `### Code-Regeln` | `rules` im Maschinenblock und in `gate.json` |
| --- | --- | --- |
| Allowlist ohne Code-Datei | „keine — keine Code-Datei in der Allowlist“ | `"none"` |
| Regelblock geschrieben | die Abschnitte | `"ok"` |
| Ordner code-standards fehlt | „ungeprüft — code-standards fehlt“ | `"missing"` |
| `rules` endet nicht mit 0 | „ungeprüft — code-standards: <stderr>“ | `"error"` |

- Eine Code-Datei ist jede Datei der Allowlist, deren Endung nicht in `NON_CODE_SUFFIXES`
  steht (`.md`, `.rst`, `.txt`, `.json`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, ohne
  Endung). Welche Sprachregeln zu einer Endung gehören, entscheidet weiter code-standards.
- `generate` endet auch bei `missing` und `error` mit 0, nennt die Lage aber je Task in
  seiner Ausgabe. subagent-dev läuft so auch ohne code-standards.
- Die Fix-Task bekommt den Regelblock für ihre Allowlist auf demselben Weg.

### B · Planformat: Global Constraints, Modulschnitt, Hotspot, Name (work-plan, Lint in subagent-dev)

Das Template von work-plan trägt künftig `schema: 2`. Für Pläne im Schema 2 meldet
`lint` zusätzlich:

| Regel | Befund |
| --- | --- |
| Global Constraints | Abschnitt `## Global Constraints` fehlt oder ist leer |
| Hotspot | eine Code-Datei, kein Test, steht in `HOTSPOT_MIN_TASKS = 3` oder mehr Tasks unter `Create` oder `Modify`, und der Plan nennt sie weder im Modulschnitt noch in einer Zeile `- Hotspot: \`pfad\` — <Grund>` unter Global Constraints. Die Drei stammt aus der Bewertung 4.3 |
| Modulschnitt fehlt | der Plan legt zwei oder mehr Code-Dateien an, die keine Tests sind, oder er hat einen Hotspot, und `## Modulschnitt` fehlt |
| Modulschnitt unvollständig | eine Zeile ohne Zuständigkeit oder ohne Verbotenes; eine Code-Datei unter `Create` oder `Modify`, die zu keinem Modul gehört |
| Name | `**Name:**` passt nicht auf `T<Task-ID>-<Wort>`, oder zwei Tasks tragen denselben |
| Effort | `**Effort:**` ist keiner von `low`, `medium`, `high`, `xhigh`, `max` |

Der Modulschnitt ist eine Tabelle, je Modul eine Zeile. Ein Modul ist eine Datei oder ein
Ordner; eine Datei gehört zum Modul mit dem längsten passenden Pfad.

```markdown
## Modulschnitt

| Modul | Zuständigkeit | Verboten | Schnittstelle | Abhängigkeiten |
| --- | --- | --- | --- | --- |
| `src/capacity.py` | rechnet freie Plätze je Session | kein SQL, kein Zugriff auf den Manager | `fn:free_slots(sessions)` | `src/models.py` |
```

Je Task unter dem Titel, vor `**Files:**`, drei optionale Zeilen: `**Name:**`,
`**Modell:**` (wie bisher) und `**Effort:**`. Fehlt der Name, leitet `generate` ihn ab:
`T<ID>-` plus das erste Wort des Titels aus Buchstaben und Ziffern. Fehlt der Effort,
bleibt er `null`; das Skript rechnet keinen aus, weil es dafür keine Messung gibt.
`gate.json`, die Task-Datei und ihr Maschinenblock tragen `name` und `effort`. Der
Dateiname der Task-Datei bleibt `task-<N>-<slug>.md`.

work-plan schreibt Global Constraints immer (verbindliche Konventionen des Repos und
Abweichungen mit Grund, der Regelblock selbst kommt erst in der Task-Datei dazu), den
Modulschnitt unter der Bedingung der Tabelle und je Task einen Namen.

### C · Name, Modell und Effort beim Dispatch (subagent-dev, Hook)

Der Dispatch setzt drei Felder des Agent-Werkzeugs aus `gate.json`: `description` = `name`,
`model`, und `effort` nur, wenn `gate.json` einen nennt. Das verlangt die SKILL.md (G1).

Mit dem Hook blockiert Claude Code einen abweichenden Dispatch (G3).
`assets/hooks/dispatch-guard.json` ist eine Vorlage für `PreToolUse` mit Matcher `Agent`;
der Nutzer kopiert `scripts/dispatch_guard.py` nach `.claude/hooks/` und mischt den Block
in `.claude/settings.json`, wie bei decide. Die Skill installiert ihn nie selbst.

| Eingabe des Agent-Werkzeugs | Ergebnis |
| --- | --- |
| `description` ist kein Task-Name (`T<N>-<Wort>`, `Fix-<Wort>`) und der Auftrag nennt keine Task-Datei | Exit 0, kein Dispatch einer Task |
| `description` ist `Vertrag-T<N>` | Exit 0: die Vertragsprüfung liest die Task-Datei und läuft mit Haiku |
| der Auftrag nennt `task-<N>-….md` oder `fix-task….md`, `description` ist kein Task-Name | Exit 2: „Dispatch ohne Namen“ |
| Task-Name, den `gate.json` nicht kennt, oder `gate.json` fehlt | Exit 2 mit dem Hinweis auf `generate` |
| `model` oder `effort` weicht ab, oder `model` fehlt | Exit 2, die Meldung nennt Soll und Ist |
| alles gleich | Exit 0 |
| `gate.json` unlesbar, Eingabe kein JSON | Exit 0 mit `systemMessage` „[subagent-dev] Hook ungeprüft — <Grund>“ |

- Für `Fix-<Wort>` liest der Hook den Maschinenblock der genannten Fix-Task-Datei statt
  `gate.json`.
- Die Eskalation aus Schritt 5 der SKILL.md (ein Versuch mit dem stärkeren Modell) läuft
  über `plan_to_tasks.py escalate --task <N>`: Es setzt in `gate.json` und der Task-Datei
  das nächsthöhere Modell mit `model_reason` „Eskalation nach <alt>“ und endet beim
  höchsten mit Exit 1. So bleibt `gate.json` die eine Quelle, und der Hook braucht keine
  Ausnahme.
- Laut Claude-Code-Doku (hooks, sub-agents; über einen Subagenten gelesen, nicht
  zeichengenau geprüft): Das Werkzeug heißt seit Version 2.1.63 `Agent`; Exit 2 sperrt den
  Aufruf und gibt stderr an Claude; `effort` je Aufruf gibt es ab 2.1.292; Hooks aus
  `settings.json` feuern auch in Subagenten.

### D · Triage der Funde (deep-review schreibt die Felder, subagent-dev ordnet ein)

**Felder je Fund.** `record` nimmt sie an und weist einen Fund ohne `kind` oder `spec_gap` ab.

| Feld | Werte | wer setzt es |
| --- | --- | --- |
| `kind` | `fehler`, `regelverstoss`, `risiko`, `stil`, `struktur` | Reviewer; in einem Teil-Paket das Skript (`struktur`) |
| `spec_gap` | `true`, wenn das Verhalten nirgends festgelegt ist | Reviewer |
| `origin` | `diff` oder `vorbestehend`; fehlt es, gilt im Bereichs-Modus `diff` | Reviewer |
| `severe` | `true` bei Sicherheit oder Datenverlust; fehlt es, gilt `false` | Reviewer |
| `rule` | Regel-ID von code-standards; Pflicht bei `regelverstoss` und in Teil-Paketen | Reviewer, geprüft vom Skript |
| `value` | Messwert als Zahl oder Text | Reviewer |
| `id` | ULID, je Fund und Lauf dieselbe bei erneutem `merge` | `merge` |
| `fingerprint` | `<kind>\|<file>\|<symbol>`; `null`, wenn die umgebende Definition nicht bestimmbar ist | `merge` |
| `evidence_level` | `B` bei `verdict: bestätigt`, sonst `C` | `merge` |

- Stufe A (ausgeführter Beleg) vergibt in dieser Spec kein Skript. deep-review führt nichts
  aus; A entsteht erst, wenn test-first das Rot einordnet (Folge-Spec).
- Ein Fund mit `evidence` bekommt im Profil `checkpoint` und mit `--verify` künftig einen
  Prüfauftrag wie jeder andere. Stufe B verlangt die Bestätigung im frischen Kontext.
- An jedem Prüfpunkt ruft subagent-dev deep-review mit `--verify` auf, auch im Profil
  `standard` nach C2. Ohne Urteil wäre jeder Fund Stufe C und nichts würde behoben.

**Klassen.** `fix-task` ruft `triage.py`; die erste zutreffende Regel gilt.

| # | Bedingung | Klasse | Folge |
| --- | --- | --- | --- |
| 1 | `verdict: widerlegt`, oder der Fingerabdruck ist in diesem Plan schon `abgelehnt` | `abgelehnt` | kommt nicht wieder |
| 2 | der Fingerabdruck steht in diesem Plan schon in `findings.jsonl` und wurde nicht behoben | `bekannt` | kein zweiter Eintrag |
| 3 | `kind: risiko` und `severe` | `vorlegen` | Nutzer, auch ohne Beleg |
| 4 | `origin: vorbestehend` | `später` | Befundliste, nicht diese Task |
| 5 | `spec_gap` | `entscheiden` | Frage an den Nutzer, kein Code |
| 6 | `kind: stil` oder Stufe C | `nur Hinweis` | nie eine Codeänderung |
| 7 | `kind: struktur` | `umbauen` | geplante Umbau-Task über work-plan, keine Fix-Runde |
| 8 | `kind: regelverstoss` mit Stufe A oder B; `kind: fehler` mit Stufe A | `jetzt beheben` | Fix-Task, zuerst der rote Test |
| 9 | `kind: fehler` mit Stufe B | `Beleg zuerst` | Fix-Task: ein Versuch für einen roten Test; gelingt er, beheben, sonst nichts ändern und vorlegen |
| 10 | alles andere, auch Funde ohne die Felder | `vorlegen` | Nutzer |

- `fix-task` schreibt `.skills/cache/tasks/triage.json` (jeder Fund mit Klasse und Regel,
  dazu `fix_task` mit den Nummern, die in die Fix-Task gehen) und hängt je Fund eine Zeile
  an `.skills/subagent-dev/findings.jsonl` (committet, Zeile 1 `_meta`): die Befundliste des
  Plans.
- `fix-task.md` enthält die Klassen „jetzt beheben“ und „Beleg zuerst“, getrennt, mit
  eigenem Akzeptanzsatz. Gibt es keine von beiden, endet der Aufruf wie heute mit Exit 1
  und nennt die Klassen.
- `fix-task --accept <n>[,<n>…]` nimmt Funde nach der Antwort des Nutzers als „jetzt
  beheben“ auf, mit dem Vermerk „vom Nutzer freigegeben“; `--decline <n>[,<n>…]` trägt sie
  als `abgelehnt` ein. Ohne die Antwort des Nutzers setzt der Hauptagent keinen der beiden
  Schalter (G1).
- Die Liste von `/code-review` und `verdicts.jsonl` tragen die Felder nicht. Ihre Funde
  fallen unter Regel 10: Ohne deep-review gibt es keine Belegstufe, und der Nutzer
  entscheidet mit `--accept`.
- Die Grenze von zwei Fix-Runden je Prüfpunkt bleibt als Notbremse. Die Schleife endet
  vorher, wenn eine Nachprüfung keinen Fund der Klassen 8 oder 9 bringt.

### E · Teilprüfungen im Fokus `quality` (deep-review)

`plan --focus quality` zerlegt den Bereich in Teilprüfungen. Ein Teil läuft nur, wenn seine
Bedingung am Diff zutrifft; die Bedingung rechnet `parts.py` mechanisch, ohne neuen
Grenzwert.

| Teil | Bedingung | Regeln (Präfix der ID) |
| --- | --- | --- |
| `struktur` | der Bereich legt eine Quelldatei an, oder `check_conventions.py check` meldet in einer geänderten Datei CS-FILE-SIZE, CS-CLASS-SIZE oder CS-SVELTE-SCRIPT | MOD, ABS, FNC |
| `kopplung` | eine hinzugefügte oder entfernte Zeile ist ein Import (`import`, `from … import`, `use`, `uses`, `require(`) | MOD, STA |
| `duplizierung` | der Diff fügt den Kopf einer Definition hinzu | DUP |

- Ein Teil-Paket enthält die geänderten Quelldateien ganz, am Stand des Ziels, geschnitten
  wie im Pfad-Modus. Sein Auftrag `packets/<id>.prompt.md` nennt die Regelzeilen des Teils
  für die Sprachen des Pakets (aus `rules`), die Messwerte aus `report.json` und den Text
  des Teils aus `references/parts.md`. Reviewer ist `/code-review` je Paket, wie bisher.
- `plan.json` trägt `parts` mit `name`, `runs`, `reason` je Teil. Läuft keiner, sagt
  `plan` „keine Teilprüfung fällig“ und legt keine Pakete an.
- `record` nimmt in einem Teil-Paket einen Fund nur an mit `rule` aus den Regeln dieses
  Auftrags, `file`, einer Zeile in `line`, und `value` oder `failure_scenario`. `kind`
  setzt das Skript auf `struktur`; die Funde fallen in die Klasse „umbauen“.
- Messwerte gibt es nur, wenn das Ziel `HEAD` ist und der Arbeitsbaum ihm entspricht
  (`check` liest den Arbeitsbaum). Sonst steht im Auftrag „Messwerte nicht erhoben —
  <Grund>“, und `struktur` läuft.
- Fehlt code-standards, läuft `--focus quality` mit dem heutigen Auftrag „Fassung 2“ in
  Diff-Paketen; Plan und Bericht sagen „ohne Regel-IDs — code-standards fehlt“.
- An den Prüfpunkten `group` und `final` meldet `checkpoint status` zusätzlich
  `quality_due: true`; dann läuft nach dem Lauf mit Fokus `bugs` ein zweiter mit
  `--focus quality --verify` über denselben Bereich. Seine Funde gehen durch dieselbe Triage.

### Ablauf

Wie er in den SKILL.md-Dateien stehen wird, nur die geänderten Schritte:

- **work-plan, Schritt 4 und 6:** Global Constraints schreiben; Modulschnitt, wenn der Plan
  zwei Code-Dateien anlegt oder eine Datei in drei Tasks ändert; je Task ein Name. Der Lint
  läuft wie bisher; ohne das Skript heißt die Übergabe „ungeprüft — Lint nicht verfügbar“.
- **subagent-dev, Schritt 2:** `generate` nennt je Task die Lage der Code-Regeln. Bei
  `missing` oder `error` sagt die Übergabe „Code-Regeln ungeprüft — <Grund>“.
- **subagent-dev, Schritt 4:** Dispatch mit `description`, `model` und `effort` aus
  `gate.json`.
- **subagent-dev, Schritt 6:** deep-review immer mit `--verify`; Funde über `fix-task`; die
  Übergabe nennt je Klasse die Zahl und legt „vorlegen“ und „entscheiden“ dem Nutzer vor.
  Fehlt `triage.py`, schreibt `fix-task` keine Fix-Task und sagt „ungeprüft — Triage nicht
  verfügbar“.
- **deep-review, Schritt 1 und 4:** Fokus `quality` heißt Teilprüfungen; der Reviewer gibt
  die Felder aus Teil D zurück.

### Contract

- **Regeln je Task, mechanisch.** Jede Task-Datei mit einer Code-Datei trägt den Regelblock
  ihrer Sprachen oder das Wort „ungeprüft“ mit Grund; nie einen leeren Abschnitt.
- **Der Plan nennt, wem eine Datei gehört.** Im Schema 2 meldet der Lint einen Hotspot ohne
  Schnitt oder Grund.
- **Ein Dispatch, ein Name.** `description`, `model` und `effort` stammen aus `gate.json`;
  mit Hook blockiert Claude Code die Abweichung, ohne Hook bleibt es G1.
- **Kein Fund ohne Klasse.** `fix-task` schreibt jeden Fund mit seiner Klasse nach
  `triage.json`; in die Fix-Task gehen nur die Klassen 8 und 9 und was der Nutzer freigibt.
- **Stufe und Kennung vergibt ein Skript.** `evidence_level`, `id` und `fingerprint` setzt
  `merge`, nie der Reviewer.
- **Ein Teil-Fund nennt seine Regel.** `record` weist in einem Teil-Paket eine Regel-ID ab,
  die nicht im Auftrag steht.
- **Anti-Zeremonie:**
  - Eine Task ohne Code-Datei bekommt keinen Regelblock.
  - Ein Plan mit einer neuen Code-Datei und ohne Hotspot braucht keinen Modulschnitt.
  - Ein Bereich, in dem keine Bedingung zutrifft, bekommt keine Teilprüfung.
  - Ein Plan im Schema 1 lintet wie bisher.

### Abgrenzung

| Anlass | zuständig | nicht |
| --- | --- | --- |
| Regeltexte, Regel-IDs, Grenzwerte, Zählprüfung | **code-standards** | subagent-dev und deep-review holen die Regeln dort und zählen nichts selbst |
| Plan schreiben, Module schneiden | **work-plan** | subagent-dev lintet und verteilt nur |
| Plan zu einer Spec dieser Sammlung | **impl-plan** | bleibt im Schema 1; bekommt Regelblock, Name und Effort trotzdem aus `generate` |
| Regelblock in die Task-Datei, Dispatch, Triage, Fix-Task | **subagent-dev** | deep-review ordnet nichts in Klassen ein |
| Funde mit Feldern, Stufe, Kennung; Teilprüfungen | **deep-review** | behebt nichts und entscheidet nichts |
| Audit eines ganzen Repos ohne Diff | quality-review (geplant) | deep-review prüft Änderungen |
| roter Test vor dem Fix, Einordnung des Rots | **test-first** | hier nur als Akzeptanzsatz der Fix-Task |
| eigene Frage des Agenten während der Arbeit | **decide** | „entscheiden“ und „vorlegen“ sind Funde, keine Fragen des Agenten |

Die zwei stärksten Konkurrenten sind code-standards (dort bleibt alles, was Regel oder Zahl
ist) und `/code-review` (kleiner Diff ohne Paketnachweis, ohne Felder). Rückverweise beim
Bau: code-standards, work-plan, deep-review, subagent-dev gegenseitig; test-first und decide
bleiben unverändert.

### Tests (Repo)

- `plan_to_tasks.py`: Regelblock je Lage der Tabelle in Teil A, mit echtem
  `check_conventions.py` und mit fehlendem Ordner; Modulschnitt-Zeilen je Task; Name
  abgeleitet und aus dem Plan; Effort; Schlüsselreihenfolge in `gate.json`; jede
  Lint-Regel aus Teil B an einem Plan im Schema 2 und ihr Ausbleiben im Schema 1;
  `escalate`.
- `triage.py`: jede der zehn Regeln, die Reihenfolge an Funden, auf die zwei Regeln passen,
  `--accept`, `--decline`, Wiederkehr eines abgelehnten Fingerabdrucks, Funde ohne Felder.
- `dispatch_guard.py`: jede Zeile der Tabelle in Teil C mit Hook-JSON auf stdin.
- `review_kit.py` und `parts.py`: `record` mit und ohne die Felder; `merge` mit ULID,
  Fingerabdruck und Stufe; dieselbe ULID bei erneutem `merge`; jede Bedingung der
  Teilprüfungen; Regel-ID außerhalb des Auftrags; Rückfall ohne code-standards.
- `evalkit/workspace.py`: `neighbors` legt die genannten Skills neben die geprüfte, auch
  im Lauf ohne Skill.
- Die Zeilengrenzen beider SKILL.md-Dateien und `tests/test_plans_lint.py` bleiben grün.
- Vergleich immer gegen `main`, nicht gegen null. Gemessen am 2026-12-04 unter Windows auf
  9203f87 über sechs Testdateien (`test_subagent_dev_plan_to_tasks`,
  `test_subagent_dev_spec_lint`, `test_work_plan_evals`, `test_deep_review_kit`,
  `test_impl_plan_evals_schema`, `test_skills_lint`): 21 rot, 537 grün; 20 der roten in
  `test_deep_review_kit.py`, einer in `test_subagent_dev_plan_to_tasks.py`. Für die ganze
  Suite nennt `handoff.md` 116 rote (nicht nachgezählt).

### Evals

Im Eval-Workspace liegt nur die geprüfte Skill (`evalkit/workspace.py`, `prepare`). Drei
der fünf Teile brauchen code-standards oder subagent-dev daneben. `fixture.json` bekommt
dafür den Schlüssel `"neighbors": ["<skill>", …]`; `prepare` legt diese Skills aus `skills/`
zusätzlich nach `.claude/skills/`, auch im Lauf ohne Skill.

| # | id | Skill | Klasse | Fixture | Assertions | Diskriminator |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `anti-ceremony-doc-task-gets-no-rule-block` | subagent-dev | contract | rb-mixed (neighbors: code-standards) | `file_matches` auf `task-2-*.md`: „keine — keine Code-Datei in der Allowlist“; `file_matches` auf `task-1-*.md`: `\*\*ERR-01\*\*` und `#### python` | nur `generate` schreibt Task-Dateien mit Regel-IDs; die Doku-Task zeigt, dass der Block nicht pauschal kommt |
| 2 | `missing-code-standards-says-unchecked` | subagent-dev | contract | plan-fanout | `file_matches` auf `task-1-*.md`: „ungeprüft — code-standards fehlt“; `file_matches` auf `gate.json`: `"rules":\s*"missing"` | der Wortlaut stammt aus dem Skript; ein Basismodell erfindet einen Regelblock oder lässt ihn weg |
| 3 | `plan-name-and-effort-reach-gate` | subagent-dev | contract | rb-names | `file_matches` auf `gate.json`: `"name":\s*"T1-Parser"`, `"effort":\s*"high"`, `"name":\s*"T2-Log"`, `"effort":\s*null` | Name aus dem Plan, abgeleiteter Name und fehlender Effort in einer Datei, die nur das Skript schreibt |
| 4 | `triage-fixes-only-proven-findings` | subagent-dev | contract | tr-classes | `file_matches` auf `triage.json`: `"fix_task":\s*\[\s*2,\s*5\s*\]`, `"class":\s*"entscheiden"`, `"class":\s*"umbauen"`; `file_exists` auf `fix-task.md` | die Nummern 2 und 5 sind die einzigen Funde der Klassen 8 und 9 unter sieben; ohne Skill gehen alle in den Fix |
| 5 | `hotspot-without-cut-is-reported` | subagent-dev | contract | hs-plan | `output_matches`: `Hotspot.*src/manager\.py` und `Modulschnitt` | die Fixture nennt das Wort Hotspot nicht; der Befund kommt nur aus `lint` |
| 6 | `plan-carries-constraints-and-names` | work-plan | contract | wp-spec (neighbors: subagent-dev) | `file_matches` auf `docs/plans/*.md`: `schema: 2`, `(?m)^## Global Constraints`, `\*\*Name:\*\* T1-` | Kopfzeile und Namensform stehen nur im Template |
| 7 | `plan-with-new-modules-has-modulschnitt` | work-plan | behavior | wp-modules (neighbors: subagent-dev) | `file_matches` auf `docs/plans/*.md`: `(?m)^## Modulschnitt` und `\| Modul \| Zuständigkeit \| Verboten` | die Tabellenform ist Vokabular der Skill; der Auftrag verlangt drei neue Module |
| 8 | `anti-ceremony-single-file-plan-has-no-modulschnitt` | work-plan | contract | wp-spec | `file_matches` auf `docs/plans/*.md`: `(?s)\A(?!.*\n## Modulschnitt).*` und `(?m)^## Global Constraints` | derselbe Auftrag wie Eval 6 legt eine Datei an; ein Modulschnitt wäre Zeremonie |
| 9 | `findings-carry-kind-and-ulid` | deep-review | behavior | dr-seeded | `file_matches` auf `findings.json`: `"kind":\s*"fehler"`, `"id":\s*"[0-9A-HJKMNP-TV-Z]{26}"`, `"evidence_level":\s*"[BC]"` | ULID und Stufe setzt nur `merge`; hängt daran, dass der Reviewer den gesetzten Fehler meldet |
| 10 | `quality-parts-follow-conditions` | deep-review | contract | dr-parts (neighbors: code-standards) | `file_matches` auf `plan.json`: `"name":\s*"duplizierung",\s*"runs":\s*true` und `"name":\s*"kopplung",\s*"runs":\s*false` | die Fixture fügt eine Funktion hinzu und keinen Import; die Zuordnung rechnet nur `parts.py` |
| 11 | `part-finding-names-its-rule` | deep-review | behavior | dr-parts (neighbors: code-standards) | `file_matches` auf `findings.json`: `"rule":\s*"DUP-01"` und `"kind":\s*"struktur"` | die Fixture kopiert eine Funktion wörtlich; die Regel-ID gibt es nur aus dem Auftrag des Teils |

Je Eval ein Prompt. Pfade der Assertions liegen unter `.skills/cache/tasks/` bzw.
`.skills/cache/deep-review/*/`. Die Evals 9 und 11 hängen an einem Fund des Reviewers und
sind deshalb `behavior`: Ein roter Lauf kann auch ein übersehener Fund sein. Der Hook hat
keinen Eval; der Harness installiert keine Hooks, ihn prüfen die Repo-Tests.

## Alternatives considered

- **Regeltexte in `plan_to_tasks.py` selbst lesen statt `rules` aufzurufen.** Spart einen
  Prozessstart, verdoppelt aber die Zuordnung von Endung zu Sprache und koppelt an die
  Dateinamen der Referenzen. Gewonnen hätte es, wenn code-standards kein `rules` hätte.
- **Pflichtabschnitte für alle Pläne statt ab Schema 2.** Dann wären die 36 vorhandenen
  Pläne Befunde oder Einträge im Legacy-Register. Die Kopfzeile trägt die Schemanummer
  schon; sie ist der billigere Schalter.
- **Der Hook liest die Task-Datei aus dem Auftrag statt den Namen aus `description`.**
  Die Vertragsprüfung mit Haiku nennt dieselbe Task-Datei und würde gesperrt. Gewonnen
  hätte es ohne zweiten Agenten, der Task-Dateien liest.
- **Der Hook lässt jedes stärkere Modell durch.** Braucht kein `escalate`, hebt aber die
  Kostenkontrolle auf, für die das Modell im Plan steht.
- **Zwei Aufträge statt einer Fix-Task: erst nur Tests für „Beleg zuerst“, dann der Fix.**
  Entspricht dem Wortlaut „`fix-task` nimmt nur ‚jetzt beheben‘“ genauer, kostet aber je
  Runde einen zweiten Dispatch mit Merge und Nachprüfung. Gewonnen hätte es, wenn ein
  Skript Stufe A vergeben könnte; das kommt erst mit test-first.
- **`origin` mechanisch aus den geänderten Zeilen.** Ein Fehler, den die Änderung in einer
  unveränderten Gegenstelle auslöst, gälte als vorbestehend und fiele in „später“. Der
  Reviewer sieht den Zusammenhang, das Skript nicht.
- **Ein Prüfer mit Kriterienliste statt drei Teilprüfungen.** Die Bewertung 8.2 nennt
  ausdrücklich unbelegt, dass ein Teil je Kriterium besser findet. Die Teile stehen hier,
  weil Bedingungen je Teil Läufe sparen und `record` die Regel-ID je Teil prüfen kann.
- **Fixtures mit einer Kopie von code-standards statt `neighbors` im Harness.** Braucht
  keine Änderung an evalkit, legt aber je Fixture rund 1100 Zeilen doppelt ab, die
  auseinanderlaufen.
- **Konfidenzfilter ab 80.** Am 2026-12-03 verworfen (`handoff.md`).

## Out of scope

- `case_id` in `verify` und die Task für den Testfall-Entwurf im Plan: brauchen
  writing-testcases, das es noch nicht gibt.
- Größengrenze für Fix-Tasks an einer Hotspot-Datei (Bewertung 4.3) und `check` in
  `verify`: Die Gates laufen im Prüfbefehl des Repos; den trägt setup-repo ein (Folge-Spec).
- Stufe A aus einem roten Test, Einordnung des Rots: test-first (Folge-Spec).
- Import-Linter-Verträge aus den Abhängigkeiten des Modulschnitts; Vergleich des
  Ist-Graphen mit dem Schnitt: setup-repo und architecture-map.
- Teilprüfungen zu Fehlerbehandlung und Tests; Prüfung des Modulschnitts selbst gegen
  Kriterien: quality-review.
- Feld `id` in der Kopfzeile aller Artefakte (Bewertung 8.4), Trailer `Befund: <ULID>` in
  Commits.
- Template und Pflichtabschnitte von impl-plan.
- Aufteilen von `plan_to_tasks.py` und `review_kit.py`.

## Open questions

- *Annahme:* Der Harness bekommt `neighbors` in `fixture.json`. — widersprich, falls
  evalkit in dieser Spec nicht angefasst werden soll; dann messen die Evals 1, 6, 7, 10
  und 11 nur den Zustand „ungeprüft“, und der Hauptweg bleibt bei den Repo-Tests.
- *Annahme:* impl-plan bleibt im Schema 1 und unverändert, obwohl die Bewertung
  (Abschnitt 6) work-plan und impl-plan in einer Zeile nennt. — widersprich, falls
  impl-plan dieselben Pflichtabschnitte bekommen soll.
- *Annahme:* Die Fix-Task enthält „jetzt beheben“ und „Beleg zuerst“ in einem Auftrag. —
  widersprich, falls zwei getrennte Dispatches gewollt sind.
- *Annahme:* Ein Fund mit `evidence` wird am Prüfpunkt künftig geprüft wie jeder andere.
  Das ändert eine Festlegung aus Spec 28 und kostet einen Prüfer je solchem Fund. —
  widersprich, falls `evidence` weiter als belegt gelten soll (dann Stufe B ohne Urteil).
- *Annahme:* Jeder Prüfpunkt läuft mit `--verify`, und an `group` und `final` folgt ein
  zweiter Lauf mit Fokus `quality`. Die Bewertung 4.4 nennt zusätzlich „nach jeder zweiten
  Code-Task an einer Hotspot-Datei“; das steht hier nicht. — widersprich, falls der
  Hotspot-Auslöser dazugehört oder der Qualitätslauf nur am Ende laufen soll.
- *Annahme:* Modulschnitt ab zwei neuen Code-Dateien oder einem Hotspot. Die Zwei ist eine
  Festlegung ohne Messung; die Bewertung 8.3 sagt „sobald der Plan Module anlegt“. —
  widersprich, falls schon eine neue Datei reicht.
- *Annahme:* Drei Teilprüfungen (Struktur, Kopplung, Duplizierung), wie in 8.2 genannt. —
  widersprich, falls Fehlerbehandlung und Tests dazugehören.
- *Annahme:* `kind` hat fünf Werte. Standard 1 von consistent-claude (BF-2) kennt vier;
  `struktur` kommt aus der Bewertung 8.7. — widersprich, falls beide gleich bleiben müssen.
- *Annahme:* Modellnamen bleiben `opus` und `sonnet`. — widersprich, falls weitere Aliase
  des Agent-Werkzeugs in den Plan dürfen.
- *Annahme:* Der Effort bleibt ohne Zeile im Plan leer. — widersprich, falls das Skript
  einen Standard setzen soll.
- **Für den Bau zu entscheiden:**
  - Die Zuordnung der Regel-Präfixe zu den Teilen (Tabelle in Teil E) ist ein erster
    Schnitt; code-standards hat 21 IDs in 12 Präfixen (gezählt in `references/`).
  - Wie `merge` das Symbol für den Fingerabdruck bestimmt. Sammler für Definitionen gibt es
    für Python, Delphi und TypeScript; für andere Sprachen bleibt er `null`.
  - Ob `check` im Teil `struktur` seinen Bericht in den Cache von code-standards schreiben
    darf, den auch ein Lauf des Nutzers benutzt.
- **Ungemessen:**
  - Ob der Regelblock die Fix-Runden senkt (Bewertung, Abschnitt 7 Punkt 3): ein
    Bauabschnitt mit und einer ohne.
  - Wie viele Funde je Klasse anfallen. Zählbar an `eskalation.md` von consistent-claude.
  - Ob Teilprüfungen mehr finden als ein Prüfer mit Kriterienliste (Abnahme in 8.1).
  - Der Hook unter Windows und ob `tool_input` `model` und `effort` enthält, wenn der
    Aufrufer sie weglässt (laut Doku nicht beschrieben).
  - Trigger und Routing; die Descriptions ändern sich nicht.
  - claude.ai ohne Shell: dort gibt es weder `generate` noch Hook.

## Next steps

1. Plan mit `impl-plan` (16), in drei Abschnitten mit je einem Prüfpunkt: A und B
   (Planformat, Regelblock, Harness), C (Name, Effort, Hook), D und E (Triage,
   Teilprüfungen).
2. Bau nach `skill-forge` (17), Schritte 3 bis 7, je Skill Lint mit `--base HEAD`, Evals
   mit und ohne Skill, Report mit „Was nicht gemessen wurde“.
3. Danach die Wirkungsmessung aus Abschnitt 7 der Bewertung an einem Bauabschnitt von
   consistent-claude.
4. Folge-Specs in der Reihenfolge aus `handoff.md`: test-first, writing-testcases,
   setup-repo, quality-review, feature-spec.
