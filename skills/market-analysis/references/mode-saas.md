# Modus `saas`

Für Abo-Software, die je Kunde oder Sitz bezahlt wird.

## Referenzklasse zuerst

Gruppe vergleichbarer Vorhaben benennen (Kundengröße, Vertriebsart, Branche) und wie oft sie
gelingen. Ohne Quelle bleiben `base_rate` und `source` leer. Die Vergleichswerte unten sind
Mediane bestehender Firmen, keine Erfolgsquoten neuer Vorhaben.

Strategie-Kern für den Bericht: welcher Engpass, welche Leitlinie mit welchem Verzicht, ob sich
die Handlungen verstärken.

## Dimensionen und Anker

| | Dimension | 0–25 | 50 | 75–100 |
| --- | --- | --- | --- | --- |
| D1 | Problem und Zahlungsbereitschaft | keine beobachtete Zahlung | Problem beschrieben, Zahlung nur zugesagt | bezahlte Piloten oder laufende Abos |
| D2 | Positionierung und Wechselhürde | austauschbar, leicht nachzubauen | Nische benannt, Wechsel billig | klarer Zuschnitt, Daten oder Abläufe binden |
| D3 | Vertriebsweg | kein Weg zum Käufer | ein Kanal, Kosten unbekannt | Kanal mit gemessenen Kundenkosten |
| D4 | Einheitsökonomie und Bindung | nicht gerechnet oder Gate gerissen | rechnet sich mit angenommenen Werten | gemessene Marge, Churn und Kundenkosten tragen |
| D5 | Ausführungsrisiko (hoch = wenig Risiko) | ungeprüfte Schlüsselabhängigkeiten | machbar mit offenen Punkten | Kapazität belegt, Betrieb und Support geklärt |
| D6 | Falsifizierbarkeit und Timing | Test erst nach dem Vollausbau | Test möglich, teuer oder spät | bezahlter Pilot innerhalb von 90 Tagen |

## K.-o.-Kriterien

| ID | Auslöser | hängt an |
| --- | --- | --- |
| G-KO-1 | Der Engpass ist erfunden oder durch Belege widerlegt | D1 |
| G-KO-2 | Strategisch inkohärent | D2 |
| G-KO-3 | Kein Vertriebsweg | D3 |
| G-KO-4 | Einheitsökonomie nicht tragfähig | D4 |
| G-KO-5 | Nicht umkehrbarer Rechts-, Compliance- oder Reputationsschaden | D5 |

G-KO-1 verlangt, dass der Engpass fiktiv ist oder die Belege gegen ihn sprechen. „Noch
unbelegt“ ist nicht „widerlegt“: Fehlende Belege allein senken den Anker, sie lösen kein Veto aus.

G-KO-4 setzt das Skript, wenn im Base-Case die Bruttomarge unter 60 %, der CAC-Payback über
24 Monate oder LTV:CAC unter 2 liegt. Diese Schwellen sind Regeln der Skill, keine Marktwerte.
G-KO-4 gilt auch, wenn im Bear-Case die Kunden die Fixkosten nicht decken. Ein `GO` entfällt
außerdem, wenn im Bear-Case ein Kunde weniger einbringt, als er kostet, oder der Base-Case die
Entwicklung nicht zurückzahlt.

## params.json

```json
{"submodel": "saas", "currency": "EUR", "acv": 1200, "cac": 500, "gross_margin_pct": 80,
 "monthly_churn_pct": 2, "customers": 40, "fixed_cost_m": 500, "upfront_cost": 10000,
 "horizon_months": 36, "evidence": {"acv": "E1", "cac": "E2"}}
```

`acv`: Jahresumsatz je Kunde. `cac`: voll beladene Kosten je gewonnenem Kunden (Vertrieb,
Werbung, Arbeitszeit). `gross_margin_pct` und `monthly_churn_pct` sind Prozentzahlen: 80, nicht
0.8. `customers`: zahlende Kunden, mit denen gerechnet wird. `fixed_cost_m`: laufende Kosten, die
nicht am einzelnen Kunden hängen. `upfront_cost`: Entwicklung bis zum Start. Ohne diese drei ist
die Ökonomie eine Datenlücke. `horizon_months` ist 36, wenn nichts anderes belegt ist. Für ein
`GO` müssen alle außer `horizon_months` als `observed` belegt sein.

## Abbruchkriterien

Horizont: ein bezahlter Pilot innerhalb von 90 Tagen.

## Vergleichswerte

Für Referenzklasse und Einordnung, mit Quelle und Stand nennen. Sie sind keine Gates.

- Software-Bruttomarge, Median 80 %, auf den Gesamtumsatz 76 % (Benchmarkit, Geschäftsjahr
  2025; Stand 2026-06).
- CAC-Payback, bruttomargenbereinigt, Median 16 Monate; nach ACV unter $5k 11, $5k–10k 12,
  $10k–25k 18, $25k–50k 17, $50k–100k 22 (Benchmarkit; Stand 2026-06).
- LTV:CAC, Median 4,1; 25. und 75. Perzentil 2,7 und 7,8 (Benchmarkit; Stand 2026-06).
- Brutto-Umsatzbindung (GRR), Median 84 % (Benchmarkit; Stand 2026-06); 91 % (SaaS Capital,
  Stand 2025-09).
