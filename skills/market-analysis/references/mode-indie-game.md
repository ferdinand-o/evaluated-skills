# Modus `indie-game`

Für Spiele, die vor allem über Steam verkauft werden.

## Referenzklasse zuerst

Genre und Teamgröße benennen. Die Umsatzverteilung auf Steam ist extrem schief: Der Median ist
die Erwartung, nicht der Mittelwert und nicht die bekannten Treffer. „Unser Spiel ist anders“
ist kein Grund, die Basisrate zu verlassen.

Strategie-Kern für den Bericht: welcher Engpass (Sichtbarkeit, Umfang, Genre), welche Leitlinie
mit welchem Verzicht, ob sich die Handlungen verstärken.

## Dimensionen und Anker

| | Dimension (Gewicht) | 0–25 | 50 | 75–100 |
| --- | --- | --- | --- | --- |
| D1 | Genre und Traktion (25) | Genre mit schwacher Nachfrage, keine Vergleichstitel | Vergleichstitel gemischt | Vergleichstitel und eigene Signale (Wishlists, Demo) belegen Nachfrage |
| D2 | Spielschleife und Zeigbarkeit (20) | in zehn Sekunden nicht erklärbar | Schleife trägt, Clip blass | gezeigte Clips ziehen messbar, Wiederspielwert, Koop oder Streamer-Eignung |
| D3 | Auftritt und Store-Seite (15) | austauschbar | stimmig, ungetestet | Capsule hält Unschärfe-, Graustufen- und Reihen-Test, Seite konvertiert messbar |
| D4 | Umfang und Nachahmbarkeit (15) | Umfang sprengt Team und Zeit, leicht klonbar | machbar mit Kürzungen | Prototyp belegt Tempo, Tiefe schwer zu kopieren |
| D5 | Preis und Rabatte (15) | Budget nicht gedeckt, Preis geraten | rechnet sich im Base-Case | Preis an Vergleichstiteln belegt, Bear-Case deckt das Budget |
| D6 | Community und Demo (10) | kein Weg zu Wishlists | Seite und Demo geplant | Demo läuft, Wishlists wachsen, Termine gesetzt |

## K.-o.-Kriterien

| ID | Auslöser | hängt an |
| --- | --- | --- |
| I-KO-1 | Refund-Risiko: zu wenig Spiel über zwei Stunden hinaus | D2 |
| I-KO-2 | Kein Hook, der sich in zehn Sekunden zeigen lässt | D2 |
| I-KO-3 | Bear-Netto deckt das Budget nicht | D5 |
| I-KO-4 | Umfang über der Kapazität des Teams | D4 |
| I-KO-5 | Rechte Dritter oder Plattformregeln verletzt | D4 |
| I-KO-6 | Kein Weg zu Wishlists | D6 |

I-KO-3 setzt das Skript. I-KO-5 führt zu `NO-GO`, die übrigen zu `RE-ARCHITECT`.

## params.json

```json
{"submodel": "indie-game", "currency": "USD", "wishlists": 10000, "dev_budget": 40000,
 "list_price": 20, "w1_conv_pct": 10, "y1_mult": 3, "price_realisation_pct": 80,
 "refund_rate_pct": 10, "vat_pct": 20, "us_share_pct": 0, "us_withholding_pct": 0,
 "median_playtime_hours": 4, "evidence": {"wishlists": "E1", "dev_budget": "E2"}}
```

- `w1_conv_pct`: Anteil der Wishlists, die in Woche 1 kaufen. `y1_mult`: Verkäufe im ersten Jahr
  als Vielfaches der ersten Woche (mindestens 1).
- `price_realisation_pct`: was nach Rabatten und Regionalpreisen vom Listenpreis bleibt.
- `vat_pct`: mittlere Umsatzsteuer im Kaufpreis. `refund_rate_pct`: Rückerstattungen samt
  Chargebacks.
- `us_share_pct`, `us_withholding_pct`: US-Umsatzanteil und Quellensteuersatz darauf. Für
  Österreich und Deutschland beträgt der Abkommenssatz mit ausgefülltem Steam-Steuerinterview und
  TIN 0; ohne Abkommen 30. Gesellschaften nutzen W-8BEN-E, Einzelpersonen W-8BEN.
- Für ein `GO` müssen `wishlists` und `dev_budget` als `observed` belegt sein. Konversion und
  Preisannahmen dürfen Annahmen sein und stehen dann als unbelegt im Bericht.

## Abbruchkriterien

Fünf Kriterien in `review-redteam.json`, je eines mit eigener Zahl und eigenem Datum für: Prototyp und Clip, Store-Seite und
Wishlist-Tempo, Demo, Next Fest, Launch-Woche. Die Zahlen wählt das Vorhaben; es gibt keine
belegte Untergrenze.

## Vergleichswerte

Für Referenzklasse und Einordnung, mit Quelle und Stand nennen. Sie sind keine Gates.

- 2025 erschienen 20.282 Spiele auf Steam (Zählung nach VG-Insights-Daten, howtomarketagame;
  Stand 2026-01).
- Bezahlte Spiele mit Erscheinungsjahr 2025: Median rund 2.455 USD brutto, Top 1 % = 87,6 % des
  Umsatzes (Schätzung Reviews × 35, eigene Rechnung auf We-Love-It-Daten; Stand 2026-12).
- Gesamtkatalog: Median 3.318 USD (We Love It, gleiche Schätzung; Stand 2026-12).
- Valve-Anteil 30 %, ab 10 Mio. USD 25 %, ab 50 Mio. USD 20 %, auf den Nettoumsatz nach Steuern
  und Rückerstattungen.
- Rückerstattung innerhalb von 14 Tagen und unter 2 Stunden Spielzeit.
- Jedes Produkt hat 5 Update Visibility Rounds. Next Fest verlangt eine Demo und keine
  Mindestzahl an Wishlists.
