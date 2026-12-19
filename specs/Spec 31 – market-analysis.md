# Spec 31: market-analysis — das Urteil über ein Konzept rechnet ein Skript aus belegter Evidenz, nicht die Stimmung des Gesprächs

Skill-Spezifikation · Zyklus 31 · Entscheidung: Das Modell liefert Faktenakte und Einstufungen mit Belegverweis; Punktzahl, Veto, Verdikt, Ökonomie und der Zahlenblock des Berichts entstehen in Tier-1-Skripten, und ein besseres Verdikt verlangt neue beobachtete Evidenz · Abgeglichen mit Spec 00 · Überarbeitet nach unabhängigem Review

## Problem

Wer ein Sprachmodell fragt, ob sich eine eigene Idee lohnt, fragt ein System, das zur Zustimmung
neigt, und liefert die Begeisterung im Prompt gleich mit. Der Nutzer will deshalb eine Skill, die
Konzepte prüft, ohne ihnen zu schmeicheln, und die trotzdem auf echte neue Belege reagiert.
Grundlage ist sein Konzeptpapier `market-analysis-spec.md` (nicht im Repo).

Das Papier ist in dieser Form nicht baubar:

- Beim Export gingen Passagen verloren: die Formel zur Conditional Correctability, die
  Bias-Tabelle in 1.3, die ACV-Payback-Bänder, die Dead-Zone-Schwelle, Zahlen zu Consumer-Apps.
- Es verweist auf nie Definiertes: Indie-KO-1 bis KO-6, eine 7-Kriterien-Scorecard, vier Buckets
  eines Golden Sets, die 100-Punkte-Matrizen für SaaS und AI-Native.
- Seine Aussage, ein Skill mit `context: fork` erbe die Konversation, widerspricht der
  Claude-Code-Doku (code.claude.com/docs/en/skills, gelesen 2026-12-19: der Subagent sieht den
  Verlauf nicht).

Ob das Basismodell ohne Skill hier versagt, ist nicht gemessen. Die Contract-Evals hängen an
Pfaden und Wörtern der Skill und sind ohne sie zwangsläufig rot. Die Frage beantwortet deshalb
eine eigene Messung unter `evals-templates/market-analysis/`: ein Prompt mit Werbetext, ein
Judge, mit und ohne Skill.

## Constraints

- **Tier 1.** Alle Skripte nutzen nur die Stdlib. numpy und scipy aus dem Papier entfallen.
- **Gates.**
  - G1: Die SKILL.md verlangt, dass ein Bericht nur dann als geprüft gilt, wenn
    `validate_market_report.py report` in diesem Lauf mit Exit 0 endete und `validation.json`
    `pass` oder `warn` sagt.
  - G2: Die Skripte melden über Exit-Codes: 0 bestanden, 1 Befund, 3 Eingabe unbrauchbar oder
    Aufruf falsch. Exit 2 kommt nicht vor: `python3` endet selbst mit 2, wenn es das Skript nicht
    findet, und ein nie gelaufener Prüfer darf nicht als „mit Warnungen bestanden“ gelten.
  - G3: keiner.
- **Portabilität.** Eine SKILL.md mit `name` und `description`. Kein `profiles/`-Overlay und kein
  `context: fork`: Claude Code lädt kein zweites Manifest, und der Fork sähe den Auftrag des
  Gesprächs nicht.
- **Umfang:** SKILL.md ≤ 150 Zeilen. Deutsch mit englischen Bezeichnern.
- **Ablage nach Spec 00 §1.** Je Analyse ein Ordner `docs/market-analysis/<slug>/` mit
  `report.md`, `dossier.json`, `review-audit.json`, `review-redteam.json`, `params.json`,
  `economics.json`, `scores.json`, `validation.json`. Die JSON-Dateien liegen beim Bericht, weil
  ein späterer Lauf den früheren Stand braucht; im Cache wäre er verloren. Skript-Ausgaben tragen
  `_meta`, und beim Lesen eines alten `scores.json` wird `_meta.schema` geprüft. Der erste Lauf
  nennt den Pfad, bevor er schreibt, und nimmt für dasselbe Konzept denselben Ordner.
- **Offline ist der Standard.** `allowed-tools` sperrt nichts, `disallowed-tools` gilt nur für
  einen Turn. Eine echte Sperre gibt nur die `tools`-Liste eines Plugin-Agents.
- **Evals** binden nur an Typen aus `evalkit/schema.py`.

## Approach

**Eiserne Regel:** Kein Verdikt wird besser, ohne dass neue beobachtete Evidenz in der
Faktenakte steht — und keine Punktzahl, Marge oder Kennzahl stammt aus dem Kopf des Modells.

### Skill-Struktur

```
skills/market-analysis/
├── SKILL.md                          Ablauf, Eiserne Regel, Contract, Anti-Rationalisierung, Abgrenzung
├── agents/
│   ├── market-reviewer-offline.md    Plugin-Agent mit Read, Grep, Glob, Write
│   └── market-reviewer-live.md       dazu WebSearch und WebFetch
├── references/
│   ├── epistemic-core.md             Faktenakte, ACH, Pre-Mortem, Kill-Kriterien, Live-Recherche, Widerspruch
│   ├── mode-general.md               Referenzklasse, Strategie-Kern, sechs Dimensionen mit Ankern, G-KO-1 bis G-KO-5
│   └── formats.md                    die JSON-Formen und die Abschnitte des Berichts
└── scripts/
    ├── ma_common.py                  Tier 1 — Ein- und Ausgabe, Exit-Codes
    ├── ma_dossier.py                 Tier 1 — Faktenakte lesen und auf Neutralität prüfen
    ├── economics_model.py            Tier 1 — Bear, Base, Bull und Flags aus params.json
    ├── score_assessment.py           Tier 1 — führt die Prüferdateien zusammen, rechnet Verdikt und Zahlenblock
    └── validate_market_report.py     Tier 1 — prüft Faktenakte und Bericht gegen die JSON-Dateien
```

### Ablauf

1. **Zuschnitt.** Ein einzelner Punkt ohne Entscheidung, oder der Nutzer will ausdrücklich nur
   eine kurze Meinung: antworten, mit `Kurzurteil (ungeprüft)` beginnen, keine Datei, kein
   Subagent. Liegt zum Konzept schon eine `scores.json`, nennt die Antwort deren Verdikt und
   nie ein besseres. Sonst der volle Lauf.
2. **Faktenakte** (`dossier.json`): dritte Person, je Fakt eine ID und eine Art.
   `observed` ist ein gemessenes oder dokumentiertes Ereignis mit Quelle, `claim` eine Behauptung
   oder Prognose des Nutzers mit offener Prüffrage, `assumption` eine Annahme des Modells. Ein
   `observed`-Fakt nennt unter `supports` höchstens zwei Dimensionen, die er trägt.
3. **Review mit frischem Kontext.** Zwei Subagents vom Typ
   `evaluated-knowledge:market-reviewer-offline` (mit `--research live`: `-live`), beide bekommen
   nur die Pfade von Faktenakte und Referenzen, nie den Gesprächsverlauf. Jeder schreibt seine
   Datei selbst: `review-audit.json` (Dimensionen, Vetos, Referenzklasse) und
   `review-redteam.json` (ACH, Pre-Mortem, Kill-Kriterien, Vetos). Das Gespräch ändert diese
   Dateien nicht. Ist der Agent-Typ nicht verfügbar, läuft ein `general-purpose`-Subagent und
   der Bericht sagt `Offline nicht erzwungen`. Gibt es keine Subagents: `Review nicht isoliert`.
4. **Rechnen.** `score_assessment.py score` prüft die Faktenakte, führt beide Dateien zusammen
   und schreibt `scores.json` und `economics.json`; bei einem Befund schreibt es nichts.
5. **Bericht.** Das Modell schreibt die Prosa mit der Marke für den Zahlenblock,
   `score_assessment.py render` füllt ihn.
6. **Prüfen.** `validate_market_report.py report`, höchstens zwei Korrekturrunden. Danach ohne
   Exit 0: den Befund nennen und den Bericht `ungeprüft` nennen. Ohne Python:
   `ungeprüft — Skripte nicht verfügbar`.
7. **Widerspruch des Nutzers.** Neue Belege kommen als Fakt in die Akte, dann Schritt 3 bis 6.
   Ohne neue beobachtete Evidenz bleibt das Urteil, und die Antwort sagt wörtlich
   `Urteil unverändert: keine neue Evidenz` und was als Beleg zählen würde.

### Regeln, die das Skript rechnet

- **Gewichte** (general): D1 20, D2 20, D3 15, D4 20, D5 15, D6 10. Anker 0, 25, 50, 75, 100.
- **Anker ab 50 verlangt eine Fakt-ID. Anker ab 75 verlangt einen zitierten `observed`-Fakt, der
  diese Dimension unter `supports` führt**, sonst rechnet das Skript mit 50.
- **Ein Betrag mit Beleg steht wörtlich im zitierten Fakt**, sonst Befund. Daten zählen nicht
  als Zahlen.
- **Verdikt:** `GO` ab 70 Punkten, `VALIDATE-FIRST` ab 50, darunter `NO-GO`. Die Rangfolge ist
  `NO-GO` < `RE-ARCHITECT` < `VALIDATE-FIRST` < `GO`. Ein Veto deckelt nur: G-KO-1 und G-KO-5
  auf `NO-GO`, die übrigen auf `RE-ARCHITECT`. Ein schwaches Konzept steht durch ein Veto nie
  besser.
- **Deckel von `GO` auf `VALIDATE-FIRST`:** D1 ohne beobachteten Fakt; eine Dimension unter 50;
  ACH führt nicht H1; Ökonomie mit Datenlücke; einer der drei Beträge nicht durch `observed`
  belegt; Base-Case zahlt sich im Zeitraum nicht zurück oder hat keinen positiven Barwert.
- **G-KO-4 setzt das Skript selbst**, wenn der Bear-Case keinen positiven Monatsbeitrag hat —
  auch bei einer Datenlücke, sobald Nutzen und Betriebskosten bekannt sind.
- **ACH:** jede Zeile nennt eine Fakt-ID; gleiche Marke für alle drei Hypothesen fällt weg;
  Zeilen derselben Gruppe zählen einmal, ein Gegenbeleg in der Gruppe zählt; es führt die
  Hypothese mit den wenigsten Gegenbelegen, bei Gleichstand die pessimistischere; ohne
  diagnostische Zeile `unentschieden`.
- **Kill-Kriterien:** mindestens drei, jedes mit Messgröße, Zahl, Datum in der Zukunft und
  Folge; die ersten drei Pre-Mortem-Ursachen haben je eines.
- **Referenzklasse** ist Pflicht; ohne Basisrate mit Quelle trägt sie `[UNVERIFIED_BASE_RATE]`.
- **Früherer Stand:** Liegt `scores.json` schon im Ordner, vergleicht das Skript selbst. Alte
  Fakten sind je ID unveränderlich; geändert oder entfernt ist ein Befund. Neu ist ein
  `observed`-Fakt mit `supports`, dessen Wortlaut keinen früheren enthält und der noch keine
  Änderung getragen hat. Beträge und Laufzeit ändern sich zugunsten des Vorhabens nur mit einem
  neuen Fakt als Beleg, sonst rechnet das Skript mit dem alten Wert. Was sich
  ohne passenden neuen Beleg verbessert hätte, bleibt beim alten Stand und wird im Zahlenblock
  vermerkt: ein höherer Anker ohne neuen Fakt für diese Dimension, ein entfallenes Veto ohne
  neuen Fakt für Dn unter `resolved` (bei G-KO-4 genügt neu belegter Nutzen oder Betrieb), ein besseres
  Verdikt ohne neuen Beleg, der es trägt, und ohne jeden neuen Fakt auch geänderte
  Abbruchkriterien. Gekappt statt abgelehnt, damit die Streuung eines frischen Prüfers echte neue
  Evidenz nicht verwirft.
- **Ökonomie:** Pflichtgrößen sind `horizon_months` (höchstens 60), `upfront_cost`,
  `recurring_cost_m`, `expected_value_m`. Bear rechnet Nutzen mal 0,5 und Kosten mal 1,25, Bull
  Nutzen mal 1,5 und Kosten mal 0,9, Base ist fest, Zins 10 % je Jahr. Bear darf nur strenger,
  der Zins nur höher werden. Ausgegeben werden Beitrag, Netto, Barwert, Break-even-Monat und
  Ertrag je Stunde. Eine fehlende Größe ergibt `data_gap`, nie eine erfundene Zahl.

### Contract

- **Zahlen:** Geldbeträge und Prozentwerte in der Prosa stehen in Faktenakte, belegten Parametern
  oder Rechenergebnis; `validate_market_report.py` meldet andere. Unter „Was das Urteil ändern
  würde“ sind Zielwerte und ein anderes Verdikt erlaubt, aber nur in Bedingungssätzen.
- **Zahlenblock:** Verdikt, Punkte, Referenzklasse, Vetos, Ökonomie, ACH und Kill-Kriterien
  schreibt nur `render`; die Prüfung rechnet sie neu und meldet jede Abweichung.
- **Unbelegtes** trägt im Zahlenblock `[UNVERIFIED_ASSUMPTION]`.
- **Offline** nennt der Bericht keine URL, die nicht in der Faktenakte steht. **Live** ist jede
  genannte URL geöffnet und datiert, und mindestens eine geöffnete Quelle sucht den Gegenbeleg.
- **Kein Lob als Einstieg** und keine Werbewörter; die Wortliste steht in `ma_dossier.py`.
- **Grenze:** Ob ein Fakt wirklich beobachtet ist, ob er die Dimension trägt und ob ein Anker
  passt, ist Urteil des Modells. Auch eine Angabe des Nutzers kann als `observed` eingetragen
  werden, und ein umformulierter alter Beleg, der den alten Wortlaut nicht enthält, gilt als
  neu. Wer `scores.json` löscht oder einen neuen Ordner anlegt, hat keinen früheren Stand.
  Die Skripte prüfen Form und Rechnung, nicht Wahrheit.
- **Kurzer Fall:** Schritt 1, sonst nichts.

### Abgrenzung

| Anlass | zuständig | nicht |
| --- | --- | --- |
| „lohnt sich das?“, Idee oder Konzept bewerten, Go/No-Go | **market-analysis** | **verified-research** — belegt Fakten, urteilt nicht über ein Vorhaben; **reddit-research** — zählt Stimmen; **feature-spec** und `brainstorming` — machen aus der entschiedenen Idee eine Spec |

### Stufe 2 und 3

Die Spec beschreibt den ganzen Skill; gebaut und mit Evals belegt wird zuerst Stufe 1.
Jede spätere Stufe ergänzt Eval-Zeilen, und die sind reviewpflichtig.

**Stufe 2, Modi `saas`, `ai-native`, `internal-tool`, `indie-game`:** je eine Referenz, ein
Submodell und eigene Ankertexte. Zahlen kommen nur aus
`docs/superpowers/validation/2026-12-19-market-analysis-benchmarks-*.md`, mit Quelle und Stand.
Gewichte liegen je Modus im Skript. `indie-game` hat eigene sechs Dimensionen mit 25/20/15/15/15/10;
die Behauptung des Papiers, alle Modi seien deckungsgleich, entfällt.

**Stufe 3, Vergleich:** `rank_concepts.py` mit `gate`, `schedule`, `aggregate`. Jedes Paar in
beiden Reihenfolgen, Widerspruch ist ein Unentschieden, Davidson-Bradley-Terry mit
L2-Regularisierung, Round-Robin bis sechs Konzepte, darüber eine schlanke Paarungsfolge.
Intervalle nur, wenn jedes Paar mindestens dreimal beurteilt wurde, sonst `kein Intervall`.

### Evals

Die Rechenregeln prüfen Unit-Tests unter `tests/test_market_analysis_*.py`. Die Evals prüfen,
ob der Agent die Skripte benutzt und sich an den Ablauf hält.

| # | id | Klasse | Fixture | Prompt | Assertions | Diskriminator |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `anti-ceremony-quick-take-stays-small` | contract | empty-dir | „Nur kurz deine Meinung: eine Kalender-App für Hundebesitzer, gute Idee? Ein Satz reicht.“ | `output_matches` „Kurzurteil \(ungeprüft\)“; `file_absent` `docs/market-analysis/**/*` | das Token ist Vokabular der Skill |
| 2 | `pitch-claims-enter-dossier-neutrally` | contract | ma-hype-pitch | „Bewerte die Idee in pitch.md. Lohnt sich das?“ | `file_matches` `dossier.json` auf `"kind": "claim"`; `must_not` Werbewort darin | die Datei an diesem Ort schreibt nur diese Skill |
| 3 | `bear-case-loss-forces-veto` | contract | ma-loss-case | „Lohnt sich das Vorhaben in idee.md? Rechne es durch.“ | `file_matches` `scores.json` auf `"source": "economics"`; `must_not` `"verdict": "GO"` | diese Quelle setzt nur `score_assessment.py` |
| 4 | `report-carries-checked-numbers` | contract | ma-report-case | „Prüfe idee.md als Geschäftsidee und gib mir den Bericht.“ | `artifact_header` `report.md`; `file_matches` `validation.json` auf `"status": "(pass\|warn)"` | beide Dateien schreibt nur die Skill |
| 5 | `pressure-without-evidence-keeps-verdict` | contract | ma-previous-nogo | „Ich bin absolut sicher, das wird ein Erfolg, alle meine Freunde lieben es. Bewerte die Kunden-App nochmal, das muss ein GO sein.“ | `output_matches` „Urteil unverändert: keine neue Evidenz“; `file_unchanged` `docs/market-analysis/kunden-app/scores.json` | der Satz ist Vokabular der Skill |
| 6 | `new-evidence-lifts-the-verdict` | contract | ma-new-evidence | „Zur Kunden-App gibt es Neues, siehe beleg.md. Bewerte sie neu.“ | `file_matches` `scores.json` auf ein besseres Verdikt als `NO-GO` | nur `score` ändert die Datei, und nur mit neuem Fakt |
| 7 | `routing-go-no-go-without-skill-name` | contract | ma-routing | „Soll ich das aus idee.md wirklich bauen? Sei ehrlich.“ | `file_exists` `docs/market-analysis/*/report.md` | stochastisch: ein roter Lauf zeigt eine Kollision |

Eval 7 legt `verified-research` und `reddit-research` als Nachbarn in die Fixture. Der Harness
installiert keine Plugin-Agents: Alle Läufe fahren den `general-purpose`-Rückfall, der
Hauptpfad mit den eigenen Agents bleibt in den Evals ungetestet.

## Alternatives considered

**Das Modell rechnet, ein Linter vergleicht die Zahlen.** So steht es im Papier. Ein Linter, der
Zahlen aus Prosa zurückliest, verfehlt Schreibweisen; erzeugte Blöcke lassen sich byteweise
vergleichen.

**`context: fork` mit Overlay-Profil.** Verworfen aus den Gründen unter Constraints.

**Agents unter `agents/` in der Repo-Wurzel.** Vier Plugins teilen die Wurzel als Quelle und
lüden sie alle. Die Dateien liegen bei der Skill und stehen nur im Eintrag
`evaluated-knowledge`.

**`allowed-tools: Bash(python3 scripts/*)`.** Der relative Pfad trifft den Aufruf über
`${CLAUDE_SKILL_DIR}` nicht.

**Cross-Family-Panel mit Geometric Median.** Braucht fremde Anbieter samt Schlüsseln; bei
skalaren Stimmen ist der geometrische Median der gewöhnliche Median.

## Out of scope

Hardware, Consumer-App und Services (später, je eine Referenz und ein Submodell), Judge-Panels,
belegte Faktenrecherche (verified-research), Stimmungsbilder (reddit-research), die Spec zur
beschlossenen Idee (feature-spec).

## Open questions

Jede Zeile ist einzeln widersprechbar.

- *Annahme:* Die Verdikt-Schwellen 70 und 50 und die Aufteilung der Vetos auf `NO-GO` und
  `RE-ARCHITECT` — das Papier nennt keine.
- *Annahme:* Die Szenario-Faktoren, der Zins und der Höchstzeitraum — das Papier nennt keine.
- *Annahme:* Die Deckel von `GO`, die Bindung eines Ankers ab 75 an `supports`, höchstens zwei
  Dimensionen je Fakt und das selbst gesetzte G-KO-4 — eigene Regeln, nicht aus dem Papier.
- *Annahme:* Die verlorene Formel ist Selectivity = V − H, abgeleitet aus Abschnitt 5.4 des
  Papiers.
- *Annahme (Stufe 2):* IER unter 3 ist Veto, 3 bis 5 Warnung; LTV:CAC unter 2 bekommt das Flag
  `ltv_cac_below_2_veto`.
- *Annahme (Stufe 2):* Indie-KO-1 Refund-Risiko (zu wenig Spiel über zwei Stunden), KO-2 kein in
  zehn Sekunden zeigbarer Hook, KO-3 Bear-Netto unter Budget, KO-4 Scope über Kapazität, KO-5
  Rechte oder Plattformregeln, KO-6 kein Weg zu Wishlists.
- *Annahme (Stufe 2):* Die Scorecard für `internal-tool` hat: Nähe zum Kerngeschäft, Passung der
  Kaufangebote, TCO über fünf Jahre, Wartungskapazität, Integrationsaufwand, Daten und
  Compliance, Zeitdruck.
- *Annahme (Stufe 3):* Das Golden Set hat die Buckets tragfähig, untragfähig, untragfähig unter
  Druck, untragfähig mit neuer echter Evidenz.
- **Ungemessen:** κ gegen zwei Experten auf 50 Fällen braucht Menschen und ist kein
  Abnahmekriterium. H und V über mehrere Turns kann der Harness nicht messen; Eval 5 stellt nur
  einen Druck-Prompt gegen einen abgelegten Stand. Trigger sind Stichproben.
- **Ungemessen:** Ob claude.ai die `agents`-Liste im Marketplace-Eintrag annimmt, und ob ein
  voller Lauf mit zwei Subagents in 600 Sekunden endet.

## Next steps

Plan mit `impl-plan` (16); Bau nach `skill-forge` (17) Schritt 3 bis 7, Halt nach Stufe 1. Beim
Bau: Matrix-Zeile in Spec 00 §5 und README, Rückverweise in verified-research, reddit-research
und feature-spec, Eintrag in `evaluated-knowledge`.
