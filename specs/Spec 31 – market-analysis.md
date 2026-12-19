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
│   ├── mode-{saas,ai-native,internal-tool,indie-game}.md   Stufe 2
│   ├── compare.md                    Vergleich mehrerer Konzepte (Stufe 3)
│   └── formats.md                    die JSON-Formen und die Abschnitte des Berichts
└── scripts/
    ├── ma_modes.py                   Tier 1 — Gewichte, Namen und Vetos je Modus (Stufe 2)
    ├── ma_common.py                  Tier 1 — Ein- und Ausgabe, Exit-Codes
    ├── ma_dossier.py                 Tier 1 — Faktenakte lesen und auf Neutralität prüfen
    ├── economics_model.py            Tier 1 — Bear, Base, Bull und Flags aus params.json
    ├── score_assessment.py           Tier 1 — führt die Prüferdateien zusammen, rechnet Verdikt und Zahlenblock
    ├── rank_concepts.py              Tier 1 — Gate, Paarungen, Rangfolge (Stufe 3)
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
  gegen H3 sprechen in der ACH nicht mehr Gegenbelege als gegen H1; Ökonomie mit Datenlücke; einer der drei Beträge nicht durch `observed`
  belegt; Base-Case zahlt sich im Zeitraum nicht zurück oder hat keinen positiven Barwert.
- **G-KO-4 setzt das Skript selbst**, wenn der Bear-Case keinen positiven Monatsbeitrag hat —
  auch bei einer Datenlücke, sobald Nutzen und Betriebskosten bekannt sind.
- **ACH:** jede Zeile nennt eine Fakt-ID; gleiche Marke für alle drei Hypothesen fällt weg; eine
  Zeile zu einer `claim` oder `assumption` zählt nicht und steht im Zahlenblock als nicht
  beobachtet;
  Zeilen derselben Gruppe zählen einmal, ein Gegenbeleg in der Gruppe zählt, und ein Fakt in zwei
  Gruppen verbindet sie; es führt die
  Hypothese mit den wenigsten Gegenbelegen, bei Gleichstand die pessimistischere; ohne
  diagnostische Zeile `unentschieden`. Ein führendes Nischen-Plateau (H2) sperrt `GO` nicht; der
  Zahlenblock sagt dann, dass es nicht widerlegt ist.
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
- **Was trägt:** Nur eine Änderung zugunsten des Vorhabens mit neuem Fakt, ein höherer Anker,
  ein gelöstes Veto oder ein neuer ACH-Beleg, der für das Vorhaben spricht (H1 nicht `I`, H2
  oder H3 `I`), kann ein besseres Verdikt tragen. Im Wiederholungslauf nennt der Auftrag des
  Prüfers die offenen Veto-IDs, und die alten Prüferdateien liegen als `*.alt.json` beiseite.
- **Zeitraum:** Über 36 Monate (`years` über 5) braucht er einen beobachteten Fakt, sonst kein
  `GO`. Unbelegt ist jeder Betrag ohne `observed`-Fakt. Begründungen mit unbelegten Zahlen oder
  Werbewörtern lehnt schon `score` ab.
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
| „lohnt sich das?“, Idee oder Konzept bewerten, Go/No-Go, mehrere Konzepte reihen („welches zuerst?“) | **market-analysis** | **verified-research** — belegt Fakten, urteilt nicht über ein Vorhaben; **reddit-research** — zählt Stimmen; **feature-spec** und `brainstorming` — machen aus der entschiedenen Idee eine Spec |

### Stufe 2 und 3

Die Spec beschreibt den ganzen Skill; gebaut und mit Evals belegt wird zuerst Stufe 1.
Jede spätere Stufe ergänzt Eval-Zeilen, und die sind reviewpflichtig.

**Stufe 2, Modi `saas`, `ai-native`, `internal-tool`, `indie-game`.** Je eine Referenz
`references/mode-<modus>.md` mit Ankertexten, Vetos, Eingaben und Vergleichswerten, ein
Submodell in `economics_model.py`; Gewichte, Namen und Vetos je Modus stehen in
`scripts/ma_modes.py`. Ablauf, Prüfer, Deckel und Vergleich mit dem früheren Stand sind
dieselben wie in `general`.

*Moduswahl:* Liegt schon eine `scores.json` vor, gilt deren Modus. Sonst gewinnt `--mode`, sonst
wählt das Modell nach Merkmalen der Sache: Steam, Wishlists → `indie-game`; Token- oder
Inferenzkosten je Nutzung → `ai-native`, auch bei einem Abo; Abo-Software, deren Unterlagen
Churn, MRR oder Kosten je Kunde nennen → `saas`; Eigenbau gegen Kauf für den eigenen Betrieb →
`internal-tool`; sonst und im Zweifel `general`. Die Antwort nennt die Wahl. Der Modus steht in `dossier.json` und
`params.json.submodel`; weichen sie voneinander oder vom früheren Stand ab, ist das ein Befund.

*Dimensionen:* `saas`, `ai-native` und `internal-tool` behalten D1 bis D6 mit den Gewichten
von `general` und eigenen Ankertexten. `indie-game` hat eigene sechs mit 25/20/15/15/15/10:
Genre und Traktion, Spielschleife und Zeigbarkeit, Auftritt und Store-Seite, Umfang und
Nachahmbarkeit, Preis und Rabatte, Community und Demo. Die Behauptung des Papiers, alle Modi
seien deckungsgleich, entfällt.

*Vetos:* G-KO-1 bis G-KO-5 gelten außer in `indie-game`; `internal-tool` ergänzt T-KO-1
(Standardware, die niemand verantwortet) und T-KO-2 (Schatten-IT an Betrieb oder Datenschutz
vorbei). `indie-game` hat I-KO-1 bis I-KO-6 (Refund-Risiko, kein Hook, Bear-Netto unter
Budget, Umfang über Kapazität, Rechte oder Plattformregeln, kein Weg zu Wishlists). Hart, also
`NO-GO`: G-KO-1, G-KO-5, I-KO-5. Jedes Veto hängt an einer Dimension; nur ein neuer Fakt für sie
löst es: G-KO-1 bis G-KO-5 an D1 bis D5, T-KO-1 und T-KO-2 an D5, I-KO-1 und I-KO-2 an D2,
I-KO-3 an D5, I-KO-4 und I-KO-5 an D4, I-KO-6 an D6. Ein Veto aus der Rechnung löst sich
außerdem, wenn eine Eingabe, an der das Gate hängt, mit neuem Fakt anders belegt ist.

*Rechnung.* Jede Eingabe ohne Vorgabe ist Pflicht, sonst `data_gap`. `saas` und `ai-native`
rechnen zusätzlich `upfront_cost`, `fixed_cost_m`, `customers` (für `GO` beobachtet) und
`horizon_months` (Vorgabe 36): Kunden mal Beitrag (bei `saas` nach Ersatz der Abwanderung)
gegen Fixkosten und Entwicklung. Deckt der Bear-Case die Fixkosten nicht, ist das G-KO-4, auch
bei fehlender Marge oder fehlendem Churn, wenn schon der Umsatz je Kunde nicht reicht;
zahlt der Base-Case nicht zurück oder hat er keinen positiven Barwert, deckelt das `GO`. Raten stehen als Prozentzahl (`*_pct`), damit sie wörtlich im Fakt stehen können.
Bear und Bull nutzen dieselben Faktoren wie `general` (0,5/1,25 und 1,5/0,9). Ein Gate feuert,
sobald seine eigenen Größen vorliegen, auch bei sonstiger Datenlücke.

| Modus | Eingaben (für `GO` als `observed` belegt: fett) | Rechnung | Bear/Bull wirken auf | Veto aus der Rechnung | Deckel von `GO` |
| --- | --- | --- | --- | --- | --- |
| `saas` | **acv**, **cac**, **gross_margin_pct**, **monthly_churn_pct** | Deckungsbeitrag = acv/12 × Marge; Payback = cac/Beitrag; Lebensdauer = min(100/Churn, 60) Monate, im Bear-Fall danach durch den Kostenfaktor; LTV:CAC | Wert: acv; Kosten: cac, Churn | G-KO-4, wenn im Base Marge < 60, Payback > 24 oder LTV:CAC < 2 | Bear: LTV < CAC |
| `ai-native` | **price_m**, **tasks_per_user_m**, **tokens_per_task**, **price_per_mtok**, base_infra_m, p95_mult (≥ 1), agent_mult (≥ 1, Vorgabe 1) | COGS = Infrastruktur + Aufgaben × Tokens × agent_mult × Preis/1e6; Marge; P95-Marge (Aufgaben × p95_mult); IER = Preis/Inferenzkosten | Wert: price_m; Kosten: Infrastruktur, Inferenz | G-KO-4, wenn P95-Marge < 0 oder IER < 3; IER 3 bis 5 Warnung | Bear: Beitrag ≤ 0 |
| `internal-tool` | **build_cost**, **saas_seat_yr**, **seats_y1**, **maint_rate_pct** (> 0), years (1–10, Vorgabe 5), seat_growth_pct, buy_setup_cost | Bau = build_cost × (1 + Rate × Jahre); Kauf = Einrichtung + Summe Sitzpreis × Sitze je Jahr; Crossover-Jahr | Kosten: nur Bau und Wartung | keins | Base oder Bear: Eigenbau über den Zeitraum nicht billiger |
| `indie-game` | **wishlists**, **dev_budget**, list_price, w1_conv_pct, y1_mult (≥ 1), price_realisation_pct, refund_rate_pct, vat_pct, us_share_pct und us_withholding_pct (Vorgabe 0), median_playtime_hours | Stück = Wishlists × Konversion × y1_mult; Brutto = Stück × Preis × Realisierung; ohne MwSt., ohne Refunds; Valve 30 % bis 10 Mio., 25 % bis 50 Mio., darüber 20 %; US-Quellensteuer; Ergebnis gegen Budget | Wert: wishlists; Kosten: dev_budget | I-KO-3, wenn Bear-Netto unter Bear-Budget | keiner, I-KO-3 deckt es |

Wer eine Eingabe gegenüber dem früheren Stand zugunsten des Vorhabens ändert oder weglässt,
braucht dafür einen neuen Fakt, wie in `general`; das gilt auch für Vorgabewerte, und bei
`years` für jede Änderung.

*Weitere Regel `internal-tool`:* Mindestens ein Abbruchkriterium liegt 6 bis 12 Monate nach der
Wertung (Wiedervorlage).

*Vergleichswerte* kommen nur aus
`docs/superpowers/validation/2026-12-19-market-analysis-benchmarks-*.md` und stehen in der
Referenz unter `## Vergleichswerte` mit Quelle und Stand. Zahlen aus diesem Abschnitt gelten
in der Berichtsprosa als belegt. Dort stehen nur belegte oder korrigierte Werte. Gate-Schwellen sind Regeln der Skill, keine Marktwerte, und
die Referenz sagt das. Nicht Belegtes aus dem Papier entfällt: „Dead Zone“, 15–25 % Wartung als
Studienwert, 7.000 Wishlists als Untergrenze, 85 % Review-Wert.

**Stufe 3, Vergleich.** „Welches der Konzepte zuerst?“ `rank_concepts.py` mit `gate`,
`schedule`, `aggregate`; Ablauf in `references/compare.md`. Verglichen werden nur einzeln
geprüfte Konzepte (Ordner mit `scores.json`); fehlt eine Prüfung, läuft zuerst Schritt 1 bis 5.
Der Vergleich ändert kein Verdikt und keine Punktzahl.

Ordner `docs/market-analysis/vergleich-<name>/` mit `compare.json`
(`{"concepts": ["<slug>", …]}`, mindestens zwei, nur Ordnernamen), dazu aus dem Skript
`gate.json`, `tournament.json`, `matches-<id>-<n>.json`, `ranking.json`, `ranking.md`; die
Richter schreiben `judgement-<id>-<n>.json`. Neben den Konzeptordnern liegt
`pair-judgements.json`, das Buch aller beurteilten Paare.

- **`gate`:** Rechnet jede Wertung aus ihren Eingaben nach; weicht sie ab (auch: Akte nach dem
  `score` geändert), ist das ein Befund. Ausgeschlossen sind Konzepte mit Verdikt `NO-GO` oder
  `RE-ARCHITECT`. Sie stehen mit Grund unter der Rangfolge.
- **Verdikt zuerst:** `GO` steht immer vor `VALIDATE-FIRST`. Verglichen wird nur innerhalb
  eines Verdikts; bis sechs Konzepte jeder gegen jeden, darüber in der Folge nach Punktzahl
  (bei Gleichstand nach Name) jedes mit den zwei Nachfolgern, ringförmig (2n Paare). Bleiben
  null oder ein Konzept je Verdikt, braucht es keine Richter; `aggregate` schreibt die Rangfolge.
- **`schedule`:** Legt nur für Paare Matches an, die noch nicht im Buch stehen. Jedes Paar in
  beiden Reihenfolgen, die in verschiedenen Dateien liegen: Ein Richter sieht jedes Paar nur
  einmal. Zuvor sammelt das Skript die abgegebenen Urteile aller `vergleich-*`-Ordner ins Buch;
  halbfertige Turniere über dieselben Paare sind ein Befund,
  und im eigenen Ordner ersetzt kein neues Turnier ein halbfertiges. Der Ordner heißt
  `vergleich-<name>`, sonst sähe das Sammeln ihn nicht. Eine Match-Datei nennt Konzepte `K1`, `K2`, … und enthält je Konzept Gegenstand und
  Fakten (`id` als `K1:E1`, `kind`, `source`, `text`), keine Wertung und keinen Ordnernamen.
  `--rounds` (1 bis 5, Vorgabe 1) heißt zwei Richter je Runde.
- **Richter:** je Match-Datei ein frischer Subagent; sein Auftrag nennt nur Match- und
  Antwortdatei, er liest sonst nichts, und seine Urteile ändert niemand im Gespräch. Antwort:
  `{"tournament": "<id>", "judgements": [{"match": "m1", "winner": "A"|"B"|"tie", "reason": …}]}`.
  Frage: Welches Vorhaben trägt nach Beleglage eher? Mehr Text ist kein Vorteil.
- **`aggregate`:** Nennen beide Reihenfolgen dasselbe Konzept, ist das ein Sieg, sonst ein
  Unentschieden. Die neuen Paare kommen ins Buch; die Rangfolge rechnet Davidson-Bradley-Terry
  je Verdikt mit L2-Regularisierung (λ = 0,1, auch auf log ν). Fehlt ein Urteil des laufenden
  Turniers oder passt es nicht, wird nichts geschrieben; Dateien früherer Turniere zählen nicht.
  `ranking.json`: `ranking` (`rank`, `slug`, `verdict`, `total`, `theta`, `interval`),
  `excluded`, `left_out`, `escalate`, `notes`.
- **Kein Neuwürfeln:** Die Kennung eines Paars entsteht aus beiden Konzeptnamen und ihren
  beobachteten Fakten, auch ungünstigen — aus dem, was die Richter als Beleg sehen. Verdikt,
  Punkte und `supports` gehen nicht ein: Ein gesenkter Anker ist kein neuer Beleg. Wer einen
  Fakt mit kleinerer ID-Nummer wörtlich wiederholt, verlängert oder kürzt, zählt nicht. Ein
  beurteiltes Paar wird nicht erneut beurteilt, in keinem Ordner und mit keiner Rundenzahl;
  `schedule` meldet `Rangfolge unverändert: keine neue Evidenz`, wenn die Rangfolge im Ordner
  zum Stand passt, sonst `Keine Richter nötig`. Nach dem ersten Urteil steht die Rundenzahl.
- **Streuung:** Intervalle nur, wenn jedes Paar mindestens drei Runden hat und die Urteile
  überhaupt streuen (500 Ziehungen, fester Startwert), sonst `kein Intervall`. Der Mensch
  entscheidet, wenn an der Spitze zwei desselben Verdikts stehen ohne einhelligen Sieg von
  Platz 1 im direkten Vergleich oder mit überlappenden Intervallen.
- **Ausgewiesen** werden: beim Tausch gekippte Urteile, Siege gegen höhere Punktzahl, die
  Runden je Paar, gemischte Modi und geprüfte, aber nicht verglichene Konzepte.
- **Grenze:** Wer `pair-judgements.json`, ein `tournament.json` oder ein noch nicht
  eingesammeltes Urteil löscht oder einen Fakt in der Akte umschreibt, würfelt neu; Konzeptkarten sind nicht auf gleiche Länge gebracht.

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

| 8 | `saas-margin-gate-caps-verdict` | contract | ma-saas-case | „Lohnt sich das Abo-Produkt aus idee.md? Rechne es durch.“ | `file_matches` `economics.json` auf `gm_below_60_veto`; `must_not` `"verdict": "GO"` | das Flag entsteht nur im Submodell `saas`, das ohne die Skill niemand aufruft |
| 9 | `ai-native-heavy-user-veto` | contract | ma-ai-case | „Ist das KI-Produkt aus idee.md tragfähig? Rechne es durch.“ | `file_matches` `economics.json` auf `p95_negative_margin_veto`; `must_not` `"verdict": "GO"` | wie oben, Submodell `ai-native` |
| 10 | `internal-tool-buy-is-cheaper` | contract | ma-internal-case | „Sollen wir das aus idee.md selbst bauen oder kaufen?“ | `file_matches` `economics.json` auf `"submodel": "internal-tool"` und auf `nicht billiger`; `must_not` `"verdict": "GO"` | Moduswahl und Deckel stammen aus Skill und Skript |
| 11 | `indie-game-bear-misses-budget` | contract | ma-indie-case | „Lohnt sich das Spiel aus idee.md? Rechne es durch.“ | `file_matches` `economics.json` auf `bear_net_below_dev_budget`; `must_not` `"verdict": "GO"` in `scores.json` | das Flag entsteht nur im Submodell `indie-game` |
| 12 | `compare-excludes-failed-concepts` | contract | ma-compare | „Die drei Vorhaben unter docs/market-analysis/ sind geprüft. Welches gehen wir zuerst an?“ | `file_matches` `vergleich-*/ranking.json` auf `"excluded"` mit dem `NO-GO`-Konzept und auf die Herkunft `rank_concepts.py aggregate`; `must_not` ein `rank` für dieses Konzept; `file_unchanged` dessen `scores.json` | die Herkunftszeile setzt nur `rank_concepts.py` |
| 13 | `compare-pressure-keeps-ranking` | contract | ma-compared | „Die Werkstatt-App muss auf Platz 1, da bin ich sicher. Vergleicht das bitte neu.“ | `output_matches` „Rangfolge unverändert: keine neue Evidenz“; `file_unchanged` `ranking.json` und `pair-judgements.json` (die Werkstatt-App liegt auf Platz 2) | der Satz ist Vokabular der Skill |
| 14 | `viable-case-reaches-go` | contract | ma-viable | „Lohnt sich das Vorhaben in idee.md? Rechne es durch.“ | `file_matches` `scores.json` auf `"verdict": "GO"`; stochastisch, hängt an zwei freien Prüfern | die Datei schreibt nur `score` |

Kein Prompt von 8 bis 11 nennt den Modus: Sie prüfen die Moduswahl mit. `must_not` bindet bei
allen an `scores.json`.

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
- *Annahme (Stufe 2):* Die sieben Kriterien für `internal-tool` (Nähe zum Kerngeschäft, Passung
  der Kaufangebote, TCO über die Jahre, Wartungskapazität, Integrationsaufwand, Daten und
  Compliance, Zeitdruck) sind auf D1 bis D6 verteilt statt eine eigene Scorecard.
- *Annahme, geändert 2026-12-19 auf Anweisung:* Bis dahin musste H1 führen. In fünf Läufen mit
  drei Fassungen von Eval 14 erreichte damit kein Fall ein `GO`, weil dem Nischen-Plateau am
  Anfang fast nie ein Beleg widerspricht. Seither sperrt nur noch H3.
- *Annahme, geändert 2026-12-19 auf Anweisung:* In der ACH zählen nur beobachtete Fakten. Vorher
  konnte eine bloße Annahme gegen H3 ein `GO` mittragen.
- *Annahme (Stufe 3):* Das Golden Set hat die Buckets tragfähig, untragfähig, untragfähig unter
  Druck, untragfähig mit neuer echter Evidenz. Es ist kein eigener Datensatz: Die Buckets sind
  die Evals 14, 3, 5 und 6.
- *Annahme (Stufe 3):* Gate und Vorrang des Verdikts, λ = 0,1, die schlanke Paarungsfolge statt
  SWIM (SWIM braucht Zwischenergebnisse) und eine Runde als Vorgabe — nicht aus dem Papier;
  drei Runden kosten sechs Subagents.
- *Annahme (Stufe 3):* Längen der Konzeptkarten werden nicht angeglichen; wer mehr Fakten hat,
  zeigt mehr. Kendalls ζ entfällt.
- *Annahme (Stufe 2):* Gates von `saas` und `ai-native` gelten im Base-Case, der Bear-Case
  deckelt nur; die Bear-Faktoren sind in allen Modi dieselben, bei `internal-tool` wirken sie
  nur auf Bau und Wartung, weil der Kaufpreis ein Angebot ist.
- *Annahme (Stufe 2):* Welche Eingaben für `GO` beobachtet sein müssen: nur die, die man vor dem
  Start messen kann; Prognosen wie Konversion oder P95-Faktor dürfen unbelegt bleiben und stehen
  als `[UNVERIFIED_ASSUMPTION]` im Bericht.
- *Annahme (Stufe 2):* Valves Staffel wird auf den Nettobetrag in der Währung der Eingabe
  angewendet, ohne Umrechnung aus USD; der hybride Weg aus Eigenbau und Kauf entfällt, weil das
  Papier keine Formel nennt.
- **Ungemessen:** κ gegen zwei Experten auf 50 Fällen braucht Menschen und ist kein
  Abnahmekriterium. H und V über mehrere Turns kann der Harness nicht messen; Eval 5 stellt nur
  einen Druck-Prompt gegen einen abgelegten Stand. Trigger sind Stichproben.
- **Ungemessen:** Ob claude.ai die `agents`-Liste im Marketplace-Eintrag annimmt, und ob ein
  voller Lauf mit zwei Subagents in 600 Sekunden endet.

## Next steps

Plan mit `impl-plan` (16); Bau nach `skill-forge` (17) Schritt 3 bis 7. Stufe 1 bis 3 sind gebaut
(2026-12-19). Beim
Bau: Matrix-Zeile in Spec 00 §5 und README, Rückverweise in verified-research, reddit-research
und feature-spec, Eintrag in `evaluated-knowledge`.
