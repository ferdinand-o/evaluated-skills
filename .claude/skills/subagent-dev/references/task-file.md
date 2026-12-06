# Task-Datei — Schema und Beispiel

Jede Task-Datei ist das, was ein delegierter Agent bekommt — **statt**
Konversationshistorie oder des ganzen Plans. `plan_to_tasks.py generate`
schreibt sie nach `.skills/cache/tasks/task-<id>-<slug>.md` (Ephemera, Spec 00
§1: jederzeit aus dem Plan neu erzeugbar, deshalb gitignored).

## Sieben Sektionen, immer in dieser Reihenfolge

1. **Ziel** — der Task-Titel aus dem Plan.
2. **Datei-Allowlist** — aus dem `Files:`-Block des Tasks (`Create`/`Modify`/
   `Test`/`Delete`, Zeilenbereiche abgeschnitten). Außerhalb dieser Dateien
   schreibt der Agent nicht; `verify` prüft das mechanisch.
3. **Interfaces** — `Consumes:`/`Produces:` wörtlich aus dem Plan. So kennt
   der Agent seine Nachbarn (Namen, Signaturen), ohne ihre Tasks zu sehen.
4. **Modell und Abnehmer** — der Name, unter dem die Task dispatcht wird
   (`**Name:**` des Plans, sonst `T<ID>-` plus das erste Wort des Titels), das
   Modell für den Dispatch (`opus`/`sonnet`) mit
   Grund nach M0–M3 (Spec 27), der Effort (`**Effort:**` des Plans, sonst
   „keiner") und die Abnehmer: spätere Tasks, deren `Consumes`
   ein `Produces`-Symbol dieser Task nennt, je mit den Symbolen (`name(arity)`,
   wenn der Abnehmer eine Arity erwartet). Beides rechnet `generate` über den
   ganzen Plan, auch mit `--tasks` — dieselbe Task bekommt bei jedem Aufruf
   dasselbe Modell. Pflicht-Tasks (Verifikation, Evals, Nachbarn, known-limits,
   Report) sind keine Abnehmer.
5. **Akzeptanzkriterien** — die `- [ ] **Step N: ...**`-Zeilen des Plans, als
   Liste: je Step der Titel und darunter eingerückt der Text bis zum nächsten
   Step (auch über mehrere eingerückte Zeilen). Ein Step ohne Text bleibt eine
   Zeile. Der Titel allein sagt nicht, was zu bauen ist — der Text ist es.
6. **Global Constraints** — drei Teile in dieser Reihenfolge (Spec 30, Teil A):
   der `## Global Constraints`-Abschnitt des Plans, wörtlich kopiert (ohne die
   eigene Überschrift; er endet am nächsten `## `, an `---` oder vor der ersten
   Task); `### Modulschnitt` mit den Zeilen des Modulschnitts, deren Modul eine
   Datei der Allowlist enthält (fehlt der Abschnitt im Plan, fehlt der Teil);
   `### Code-Regeln` mit den Regeln von code-standards für die Allowlist, siehe
   unten. Jeder Task-Vertrag schließt sie implizit ein.
7. **Nicht-Ziele** — alles außerhalb der Allowlist, plus die Titel der übrigen
   Tasks dieses Plans (damit ein Agent weiß, wessen Arbeit er nicht mit
   erledigen soll). Darunter steht in jeder Task-Datei wörtlich der feste Satz
   für Subagenten (Spec 28, Ablauf 5; Konstante `SUBAGENT_QUESTIONS_SENTENCE`):
   „Eigene Fragen mit zwei Lesarten und teuer umkehrbare Schritte, die nicht in
   dieser Task stehen, entscheidest und trägst du nicht selbst ein; nenn sie in
   deinem Bericht mit Frage, Optionen, Folgen und Empfehlung. Der Hauptagent
   ordnet sie ein." Er nennt keine Skill, weil subagent-dev auch ohne decide
   läuft; eingeordnet wird beim Hauptagenten.

Danach folgt ein eingebetteter ` ```json `-Block — die maschinenlesbare
Fassung, die `verify` zurückliest (`task_id`, `plan`, `allowlist`, `produces`
mit `kind`/`name`/`arity`, `model`, `consumers` als Liste von `task`/`symbols`,
dahinter `name`, `effort` und `rules`). Menschen lesen die Prosa oben, `verify` liest nur den
JSON-Block; beide stammen aus demselben Render-Schritt und können nicht
auseinanderlaufen.

## Code-Regeln

`generate` ruft für die Code-Dateien der Allowlist
`check_conventions.py rules --files <dateien> --out .skills/cache/tasks/rules-task-<N>.md`
aus dem Nachbarordner code-standards als Prozess auf. Die Regelzeilen stehen wörtlich in
der Task-Datei; die Kopfzeile fällt weg, und `## core` wird `#### core`, weil die
Task-Datei ihre eigene Gliederung hat. Eine Code-Datei ist jede Datei, deren Endung nicht
in `NON_CODE_SUFFIXES` steht.

| Lage | Text unter `### Code-Regeln` | `rules` im Maschinenblock und in `gate.json` |
| --- | --- | --- |
| Allowlist ohne Code-Datei | „keine — keine Code-Datei in der Allowlist" | `"none"` |
| Regelblock geschrieben | die Abschnitte | `"ok"` |
| Regelblock geschrieben, eine Endung ohne Sprachregeln | die Abschnitte, darunter „ohne Sprachregeln: <dateien>" | `"partial"` |
| Ordner code-standards fehlt | „ungeprüft — code-standards fehlt" | `"missing"` |
| `rules` endet nicht mit 0 | „ungeprüft — code-standards: <stderr>" | `"error"` |

`generate` endet auch bei `missing` und `error` mit 0 und nennt die Lage je Task in seiner
Ausgabe (`Code-Regeln: <lage>`). Die Übergabe sagt dann „Code-Regeln ungeprüft — <Grund>".
Die Fix-Task bekommt den Regelblock für ihre Allowlist auf demselben Weg
(`rules-fix-task.md`). Regeltexte und Regel-IDs gehören code-standards; subagent-dev
zählt und formuliert nichts selbst.

## Name und Effort

`gate.json` trägt je Task hinter `consumers` die Schlüssel `name`, `effort` und `rules`.
Der Dispatch setzt `description` auf `name`, `model` wie bisher und `effort` nur, wenn
`gate.json` einen nennt (`null` heißt: keiner). Fehlt `**Effort:**` im Plan, rechnet das
Skript keinen aus. Der Dateiname der Task-Datei bleibt `task-<N>-<slug>.md`.

## Kopfzeile

Erste Zeile nach `docs/artifact-header.md`:

```
<!-- skill: subagent-dev | schema: 1 | generated: python skills/subagent-dev/scripts/plan_to_tasks.py generate <plan> -->
```

## Beispiel

Aus einem Mini-Plan mit `### Task 1: Parser`, `Files: Create src/parser.py,
Test tests/test_parser.py`, `Produces: parse(line: str) -> dict`:

```markdown
<!-- skill: subagent-dev | schema: 1 | generated: python skills/subagent-dev/scripts/plan_to_tasks.py generate docs/superpowers/plans/x.md -->

# Task 1: Parser

## Ziel

Parser

## Datei-Allowlist

Außerhalb dieser Dateien wird nicht geschrieben:

- `src/parser.py`
- `tests/test_parser.py`

## Interfaces

- Consumes: nichts Neues
- Produces:
  - `parse(line: str) -> dict`

## Modell und Abnehmer

- Name: `T1-Parser`
- Modell: `sonnet` — Standard
- Effort: keiner
- Abnehmer: Task 2 (`parse(1)`)

## Akzeptanzkriterien

- Step 1: Write the failing test
  `test_parse` prüft eine gültige und eine leere Zeile.
- Step 2: Implement

## Global Constraints

- Alles auf Deutsch.

### Code-Regeln

#### core

- **LEG-01** Bestehender Code geht vor allen anderen Regeln: …

#### python

- **NAM-01** Benenne Bezeichner mit ausgeschriebenen Begriffen der Fachdomäne; …

## Nicht-Ziele

Alles außerhalb der Datei-Allowlist oben. Andere Tasks dieses Plans gehören
nicht hierher:

- Task 2 – CLI

Eigene Fragen mit zwei Lesarten und teuer umkehrbare Schritte, die nicht in dieser Task stehen, entscheidest und trägst du nicht selbst ein; nenn sie in deinem Bericht mit Frage, Optionen, Folgen und Empfehlung. Der Hauptagent ordnet sie ein.

```json
{
  "task_id": 1,
  "plan": "docs/superpowers/plans/x.md",
  "allowlist": ["src/parser.py", "tests/test_parser.py"],
  "produces": [{"kind": "fn", "name": "parse", "arity": 1}],
  "model": "sonnet",
  "consumers": [{"task": 2, "symbols": ["fn:parse(1)"]}],
  "name": "T1-Parser",
  "effort": null,
  "rules": "ok"
}
```
```

## Grenzen

- Die Überlappungs- und Interface-Erkennung ist textbasiert (Backtick-Symbole
  in `Produces:`/`Consumes:`), keine semantische Analyse. Ein Symbol, das
  ohne Backticks oder in freier Prosa erwähnt wird, wird nicht als *dasselbe*
  Symbol erkannt wie ein Backtick-Vorkommen anderswo — aber die konservative
  Regel greift trotzdem automatisch: `Consumes:`/`Produces:`-Text ohne
  Backtick und ohne den Leerfall „nichts Neues" macht die Task
  `interfaces_unknown` und damit überlappend mit jeder anderen Task (Fix D3).
  Was das nicht auffängt: zwei Backtick-Symbole mit *unterschiedlichem*
  Wortlaut, die dieselbe Sache meinen (z. B. `parse()` vs. `parse_line()`) —
  dort bleibt ein Mensch nötig, der die Files:/Interfaces:-Blöcke selbst noch
  einmal liest, bevor er dem Gate-Verdikt „parallel" folgt.
- Analog für `Files:`: Jede Bullet-Zeile im Block, die keinem bekannten Verb
  (`Create`/`Modify`/`Test`/`Delete`/`Rename`) entspricht, macht die ganze
  Task `files_unknown` — auch wenn andere Zeilen im selben Block sauber
  geparst wurden. Eine `Rename: \`alt.py\` -> \`neu.py\``-Zeile wird erkannt
  und trägt **beide** Pfade in die Allowlist.
- Arity-Vergleich ist kein Typ-Check. `verify` prüft Namen und Parameteranzahl
  per `ast`, nie Typen — dafür müsste importiert werden, was diese Skill
  bewusst nie tut (Vorab-Entscheidung A3). `ast.walk` kennt außerdem keinen
  Scope: zwei gleichnamige, unabhängige Definitionen (Top-Level-Funktion +
  Hilfsfunktion, oder zwei Klassenmethoden) werden nicht auseinandergehalten
  — passt keine der gefundenen Arities zur erwarteten und gibt es mehrere
  unterschiedliche, meldet `check_produces` `ambiguous` statt eines geratenen
  Ergebnisses; passt mindestens eine, meldet es `present` mit einem Hinweis
  auf die weiteren Definitionen im Detail-Text.
