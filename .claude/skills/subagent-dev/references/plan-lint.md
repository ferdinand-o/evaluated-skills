# Plan-Lint — die Regeln für Pläne im Schema 2

`plan_to_tasks.py lint <plan>` meldet, was das Gate an einem Plan nicht lesen kann. Für
Pläne mit `schema: 2` in der Kopfzeile kommen sechs Regeln dazu (Spec 30, Teil B). Sie
melden (G2); der Lint endet mit Exit 1, sobald ein Befund vorliegt.

## Wann die Regeln gelten

| Kopfzeile | Regeln dieser Datei |
| --- | --- |
| `schema: 2` oder höher | gelten |
| `schema: 1` | gelten nicht; der Plan lintet wie bisher |
| keine Kopfzeile von impl-plan oder work-plan | gelten nicht; der Lint meldet die fehlende Kopfzeile |

Das Template von work-plan trägt `schema: 2`, das von impl-plan bleibt bei 1. Name, Effort
und Modulschnitt liest `generate` trotzdem aus jedem Plan; nur die Pflicht hängt am Schema.

## Die sechs Regeln

| Regel | Befund | Meldung beginnt mit |
| --- | --- | --- |
| Global Constraints | der Abschnitt `## Global Constraints` fehlt oder ist leer | `Global Constraints:` |
| Hotspot | eine Code-Datei, kein Test, steht in `HOTSPOT_MIN_TASKS` oder mehr Tasks unter `Create` oder `Modify`, und der Plan nennt sie weder im Modulschnitt noch in einer Hotspot-Zeile | `Hotspot:` |
| Modulschnitt fehlt | der Plan legt zwei oder mehr Code-Dateien an, die keine Tests sind, und `## Modulschnitt` fehlt | `Modulschnitt fehlt:` |
| Modulschnitt unvollständig | eine Zeile ohne Zuständigkeit oder ohne Verbotenes; eine Code-Datei unter `Create` oder `Modify`, die zu keinem Modul gehört | `Modulschnitt unvollständig:` |
| Name | `**Name:**` passt nicht auf `T<Task-ID>-<Wort>`, oder zwei Tasks tragen denselben Namen | `**Name:**` bzw. `Name` |
| Effort | `**Effort:**` ist keiner von `low`, `medium`, `high`, `xhigh`, `max` | `**Effort:**` |

## Einzelheiten

- **`HOTSPOT_MIN_TASKS = 3`** steht am Kopf von `plan_to_tasks.py`. Die Drei stammt aus der
  Bewertung des Regelkatalogs, nicht aus einer Messung. Gezählt werden `Create` und
  `Modify`, nicht `Test`.
- **Code-Datei** ist jede Datei, deren Endung nicht in `NON_CODE_SUFFIXES` steht (`.md`,
  `.rst`, `.txt`, `.csv`, `.json`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, ohne Endung).
  `.html`, `.css` und `.sql` zählen als Code.
- **Test** ist ein Pfad unter `tests/`, `test/`, `__tests__/` oder `spec/`, eine Datei
  `test_<name>` oder eine mit `_test`, `.test` oder `.spec` vor der Endung.
- **Hotspot-Zeile:** unter Global Constraints, in der Form
  `- Hotspot: <pfad in Backticks> — <Grund>`. Ohne Grund zählt sie nicht.
- **Modul** ist eine Datei oder ein Ordner. Eine Datei gehört zum Modul mit dem längsten
  passenden Pfad. Steht der Abschnitt im Plan, muss jede Code-Datei unter `Create` oder
  `Modify` zu einem Modul gehören; Tests nicht.
- **Doppelte Namen** zählen mit den abgeleiteten: Fehlt `**Name:**`, gilt `T<ID>-` plus
  das erste Wort des Titels aus Buchstaben und Ziffern.
- **Fehlt der Effort,** ist das kein Befund. Er bleibt in `gate.json` `null`.

## Was der Lint nicht prüft

- Ob die Zuständigkeit eines Moduls stimmt oder eine Task eine fremde Verantwortung in
  eine Datei schiebt. Das ist ein Urteil; `task-patterns.md` von work-plan nennt dafür den
  Satz „eine neue Verantwortung bekommt eine neue Datei".
- Ob die Schnittstelle im Modulschnitt zu den `Produces`-Zeilen passt.
- Ob die Konventionen unter Global Constraints im Repo wirklich gelten.

## Artefakt

Mit `--out .skills/cache/tasks/lint.json` schreibt der Lint die Befunde als JSON mit
`_meta`: je Befund `task` (Nummer oder `null` für den Plan) und `message`.
