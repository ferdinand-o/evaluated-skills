<!-- skill: market-analysis | schema: 1 | generated: python scripts/score_assessment.py render -->
# Kunden-App

<!-- market-analysis:numbers -->
## Urteil

**NO-GO** · 41.25 von 100 Punkten

## Referenzklasse

Branchenapps für Kleinbetriebe: keine Basisrate [UNVERIFIED_BASE_RATE]

## Dimensionen

| Dimension | Anker | Punkte | Belege | Begründung |
| --- | --- | --- | --- | --- |
| D1 Problem und Nachfrage | 25 | 5/20 | E2 | Zahlungsbereitschaft ist nur behauptet. |
| D2 Strategie und Differenzierung | 50 | 10/20 | E3 | Der Engpass ist beschrieben, der Unterschied dünn. |
| D3 Distribution | 25 | 3.75/15 | – | Kein erprobter Weg zu den Salons. |
| D4 Tragfähigkeit | 50 | 10/20 | E1 | Kosten belegt, Nutzen nicht. |
| D5 Ausführungsrisiko | 50 | 7.5/15 | E1 | Umfang klein, Kapazität offen. |
| D6 Falsifizierbarkeit und Timing | 50 | 5/10 | E3 | Ein Test ist möglich, aber nicht geplant. |

## K.-o.-Kriterien

- keines ausgelöst

## Ökonomie

| Szenario | Beitrag je Monat (EUR) | Netto gesamt | Barwert | Break-even-Monat | Je Stunde |
| --- | --- | --- | --- | --- | --- |
| bear | 75 | -200 | -367.66 | keiner | – |
| base | 300 | 5200 | 4529.37 | 7 | – |
| bull | 510 | 10240 | 9099.93 | 4 | – |

Faktoren Nutzen/Kosten: bear 0.5/1.25, base 1/1, bull 1.5/0.9; Zins 10 % je Jahr.
[UNVERIFIED_ASSUMPTION] ohne Beleg: expected_value_m.

## Konkurrierende Hypothesen

- H1 Tragfähiger Fall: 0 Gegenbelege
- H2 Nischen- oder Hobby-Plateau: 0 Gegenbelege
- H3 Strukturelles Scheitern: 1 Gegenbelege
Es führt: H2. Nicht diagnostisch und gestrichen: keine.
Nicht beobachtet und nicht gezählt: E2, E4.

## Abbruchkriterien

- zahlende Salons: weniger als 5 bis 2028-03-01 → abbrechen (Pre-Mortem 1)
- geführte Verkaufsgespräche: weniger als 10 bis 2028-02-01 → Kanal wechseln (Pre-Mortem 2)
- Pflegestunden je Monat: mehr als 20 bis 2028-04-01 → Umfang kürzen (Pre-Mortem 3)
<!-- /market-analysis:numbers -->

## Stärkste Gegenargumente

Kein Salon hat eine Zahlung zugesagt. Zustimmung im Freundeskreis ist keine Nachfrage.

## Strategie-Kern

Der Engpass wäre die Terminpflege; warum ein Salon vom Papierkalender wechselt, ist offen.

## Pre-Mortem

Nach einem Jahr zahlt kein Salon.

## Was das Urteil ändern würde

Vorauszahlungen oder unterschriebene Zusagen von Salons.

## Datenlücken

Zahlungsbereitschaft und Zugang zu Salons sind nicht gemessen.
