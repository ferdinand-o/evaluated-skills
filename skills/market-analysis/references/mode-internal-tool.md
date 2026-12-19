# Modus `internal-tool`

Für Werkzeuge, die der eigene Betrieb nutzt: selbst bauen, kaufen oder Wegwerf-Prototyp. Das
Urteil gilt dem Eigenbau; spricht er nicht für sich, nennt der Bericht, ob Kauf oder Prototyp.

## Referenzklasse zuerst

Vergleichbare Eigenentwicklungen benennen (Größe, Lebensdauer, wer wartet) und wie oft sie
gelingen. Ohne Quelle bleiben `base_rate` und `source` leer.

Strategie-Kern für den Bericht: welcher Engpass im Betrieb, welche Leitlinie mit welchem
Verzicht, ob sich die Handlungen verstärken.

## Dimensionen und Anker

Abgedeckt: Nähe zum Kerngeschäft, Passung der Kaufangebote, Kosten über die Jahre,
Wartungskapazität, Integration, Daten und Compliance, Zeitdruck.

| | Dimension | 0–25 | 50 | 75–100 |
| --- | --- | --- | --- | --- |
| D1 | Bedarf im Betrieb | Wunsch einzelner | Aufwand beschrieben, ungemessen | gemessener Aufwand oder dokumentierte Behelfslösung |
| D2 | Nähe zum Kerngeschäft | Standardaufgabe, Kaufangebote passen | Teile sind eigen | unterscheidet den Betrieb, Angebote passen nachweislich nicht |
| D3 | Annahme durch die Nutzer | niemand hat zugesagt | einzelne wollen es | betroffene Gruppe hat einen Prototyp benutzt |
| D4 | Kosten gegen Kauf | nicht gerechnet, Kauf billiger | Eigenbau knapp billiger mit Annahmen | Angebote und Sitzzahlen belegen den Vorteil |
| D5 | Wartung und Integration (hoch = wenig Risiko) | niemand benannt, Schnittstellen offen | Person benannt, Kapazität offen | Kapazität zugesagt, Schnittstellen und Datenschutz geklärt |
| D6 | Umkehrbarkeit und Zeitdruck | nicht rückholbar, Termin erzwingt Vollausbau | Umstieg möglich, teuer | Wegwerf-Prototyp testet in Wochen |

## K.-o.-Kriterien

| ID | Auslöser | hängt an |
| --- | --- | --- |
| G-KO-1 | Der Engpass ist erfunden oder durch Belege widerlegt | D1 |
| G-KO-2 | Strategisch inkohärent | D2 |
| G-KO-3 | Niemand wird es benutzen | D3 |
| G-KO-4 | Eigenbau kapazitiv unmöglich | D4 |
| G-KO-5 | Nicht umkehrbarer Rechts-, Compliance- oder Reputationsschaden | D5 |
| T-KO-1 | Standardware, für die niemand die Verantwortung übernimmt | D5 |
| T-KO-2 | Schatten-IT an Betrieb oder Datenschutz vorbei | D5 |

G-KO-1 verlangt, dass der Engpass fiktiv ist oder die Belege gegen ihn sprechen. „Noch
unbelegt“ ist nicht „widerlegt“: Fehlende Belege allein senken den Anker, sie lösen kein Veto aus.

Ein `GO` entfällt, wenn der Eigenbau im Base- oder Bear-Case über den Zeitraum nicht billiger
ist als der Kauf.

## params.json

```json
{"submodel": "internal-tool", "currency": "EUR", "years": 5, "build_cost": 30000,
 "maint_rate_pct": 20, "saas_seat_yr": 600, "seats_y1": 40, "seat_growth_pct": 0,
 "buy_setup_cost": 0, "evidence": {"build_cost": "E1", "saas_seat_yr": "E2", "seats_y1": "E3"}}
```

`maint_rate_pct`: jährliche Wartung und Weiterentwicklung in Prozent der Baukosten. Ohne eigene
Angabe weglassen (Datenlücke); eine belegte Studienzahl gibt es nicht. `saas_seat_yr`: Kaufpreis
je Sitz und Jahr. Für ein `GO` müssen `build_cost`, `saas_seat_yr` und `seats_y1` als
`observed` belegt sein, ebenso `maint_rate_pct` (größer als 0).

## Abbruchkriterien

Mindestens eines liegt 6 bis 12 Monate nach der Wertung: die Wiedervorlage, an der die Nutzung
geprüft wird.

## Vergleichswerte

Keine belegten Marktwerte. Die oft genannten Wartungsanteile ließen sich keiner Studie zuordnen.
