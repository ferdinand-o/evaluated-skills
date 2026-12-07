# Triage — welche Funde eine Fix-Runde beheben darf

`plan_to_tasks.py fix-task` ordnet jeden Fund eines Prüfpunkts in eine Klasse ein, bevor
ein Fund Code ändert (Spec 30, Teil D). Die Einordnung rechnet `scripts/triage.py`; in die
Fix-Task gehen nur „jetzt beheben" und „Beleg zuerst". Die Felder schreibt deep-review,
subagent-dev ordnet nur ein.

## Felder eines Funds

| Feld | Werte | wer setzt es |
| --- | --- | --- |
| `kind` | `fehler`, `regelverstoss`, `risiko`, `stil`, `struktur` | Reviewer; in einem Teil-Paket das Skript (`struktur`) |
| `spec_gap` | `true`, wenn das Verhalten nirgends festgelegt ist | Reviewer |
| `origin` | `diff` oder `vorbestehend`; fehlt es, gilt `diff` | Reviewer |
| `severe` | `true` bei Sicherheit oder Datenverlust; fehlt es, gilt `false` | Reviewer |
| `rule` | Regel-ID von code-standards; Pflicht bei `regelverstoss` und in Teil-Paketen | Reviewer, geprüft vom Skript |
| `value` | Messwert als Zahl oder Text | Reviewer |
| `id` | ULID, vergeben von `merge` | `merge` von deep-review |
| `fingerprint` | `<kind>|<file>|<symbol>`, oder `null` | `merge` |
| `evidence_level` | `B` bei `verdict: bestätigt`, sonst `C` | `merge` |

Stufe A (ausgeführter Beleg) vergibt noch kein Skript: deep-review führt nichts aus. Sie
entsteht erst, wenn test-first das Rot einordnet.

## Klassen

Die erste zutreffende Regel gilt.

| # | Bedingung | Klasse | Folge |
| --- | --- | --- | --- |
| 1 | `verdict: widerlegt`, oder der Nutzer hat diese `id` abgelehnt (`--decline`) | `abgelehnt` | nie eine Codeänderung |
| 2 | der Nutzer hat diese `id` freigegeben (`--accept`) | `jetzt beheben` | Fix-Task, Vermerk „vom Nutzer freigegeben" |
| 3 | `severe`, bei jeder Art | `vorlegen` | Nutzer, auch ohne Beleg |
| 4 | der Fingerabdruck gleicht einem in diesem Plan abgelehnten Fund mit anderer `id` | `vorlegen` | Nutzer, mit dem Hinweis auf den abgelehnten Fund |
| 5 | `origin: vorbestehend` | `später` | Befundliste, nicht diese Task |
| 6 | `spec_gap` | `entscheiden` | Frage an den Nutzer, kein Code |
| 7 | `kind: stil`, oder Stufe C bei einem Fund mit `kind` | `nur Hinweis` | nie eine Codeänderung |
| 8 | `kind: struktur` | `umbauen` | geplante Umbau-Task über work-plan, keine Fix-Runde |
| 9 | `kind: regelverstoss` mit Stufe A oder B; `kind: fehler` mit Stufe A | `jetzt beheben` | Fix-Task |
| 10 | `kind: fehler` mit Stufe B | `Beleg zuerst` | Fix-Task: ein Versuch für einen roten Test; gelingt er, beheben, sonst nichts ändern und vorlegen |
| 11 | alles andere, auch Funde ohne die Felder | `vorlegen` | Nutzer |

Zwei Folgen der Reihenfolge sind gewollt und hart:

- **Ein Fehler mit Urteil `unklar` ist Stufe C und wird „nur Hinweis"** (Regel 7). Er geht
  nicht in den Fix. Wer ihn beheben will, gibt ihn mit `--accept` frei.
- **`severe` schlägt jede Regel außer 1 und 2,** auch bei Stufe C.

Ein Fund ohne `kind` fällt unter Regel 11, nicht unter Regel 7, auch wenn `merge` ihm
Stufe C gegeben hat: Das betrifft Funde aus einem Lauf vor diesen Feldern (`--since`), die
Liste von `/code-review` und `verdicts.jsonl`. Ohne deep-review gibt es keine Belegstufe,
und der Nutzer entscheidet mit `--accept`.

## Identität und Befundliste

- **Identität ist die `id`, nicht der Fingerabdruck.** Ein Fund ohne `id` bekommt einen
  Schlüssel aus Datei, Zeile und Zusammenfassung (`k:…`), damit `--accept` und `--decline`
  ihn über zwei Aufrufe wiederfinden.
- **`.skills/subagent-dev/findings.jsonl`** ist die Befundliste des Plans und wird
  committet. Zeile 1 ist `_meta`; danach je Aufruf von `fix-task` und Fund eine Zeile mit
  `id`, `fingerprint`, `class`, `rule`, `decision`, `plan`, `run` und `at`. Je `id` gilt
  die letzte Zeile. Ein zweiter Aufruf über dieselbe `findings.json`, etwa mit `--accept`,
  ordnet deshalb neu ein.
- **Freigabe und Ablehnung gelten je Plan weiter.** Eine spätere Freigabe hebt eine
  Ablehnung auf und umgekehrt.
  Zurücknehmen lässt sich keine von beiden: Einen Weg zurück zur Einordnung nach den
  Regeln 3 bis 11 gibt es nicht.
- **Der Fingerabdruck sperrt nicht.** Er ist grob (Art, Datei, Definition); ein zweiter,
  anderer Fehler in derselben Funktion trüge denselben. Gleicht ein neuer Fund einem
  abgelehnten, geht er an den Nutzer (Regel 4), nie still weg. Ein Fingerabdruck `null`
  gleicht keinem.
- **Eine Befundliste, die nicht lesbar ist,** bricht `fix-task` ab. Sie darf keine
  abgelehnten Funde vergessen.

## Aufruf

```bash
python scripts/plan_to_tasks.py fix-task --verdicts <findings.json> [--accept <n>[,<n>…]] [--decline <n>[,<n>…]]
```

- `<n>` ist die Nummer des Funds in `findings.json`; bei `verdicts.jsonl` ist es die
  Position der Zeile unter den Fund-Zeilen der Datei, ohne `_meta`. `--accept` und `--decline` setzt der
  Hauptagent nur nach der Antwort des Nutzers (G1).
- `fix-task` schreibt `.skills/cache/tasks/triage.json`: jeder Fund mit `class`, `rule` und
  `note`, dazu `fix_task` mit den Nummern der Funde, die in die Fix-Task gehen, und
  `counts` je Klasse.
- `fix-task.md` führt „jetzt beheben" und „Beleg zuerst" getrennt, je mit eigenem
  Akzeptanzsatz: für einen Fehler „roter Test, dann behoben"; für einen Regelverstoß
  „behoben", mit Test nur, wenn die Regel Verhalten betrifft.
- Gibt es keinen Fund dieser Klassen, endet der Aufruf mit Exit 1 und nennt die Zahl je
  Klasse; eine Fix-Task entsteht nicht.
- Fehlt `triage.py`, schreibt `fix-task` keine Fix-Task und sagt „ungeprüft — Triage nicht
  verfügbar".

## Übergabe

Die Übergabe nennt je Klasse die Zahl. „vorlegen" und „entscheiden" legt sie dem Nutzer
mit den Funden selbst vor; „umbauen" und „später" nennt sie mit Datei und Regel. Kein Fund
verschwindet still: Jede Klasse steht in `triage.json`.
