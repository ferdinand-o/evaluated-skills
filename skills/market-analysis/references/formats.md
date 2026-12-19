# Dateiformen

Die Beispiele zeigen die Form; die Inhalte sind erfunden.

## dossier.json

```json
{"slug": "werkstatt-termine", "mode": "general", "research": "offline",
 "subject": "Ein Werkzeug für die Terminplanung kleiner Werkstätten.",
 "facts": [
  {"id": "E1", "kind": "observed", "source": "Angebot vom Entwickler", "supports": ["D4"],
   "text": "Die Entwicklung kostet 1000 EUR, der Betrieb 100 EUR je Monat."},
  {"id": "E2", "kind": "claim", "text": "Die meisten Werkstätten würden dafür zahlen.",
   "question": "Wie viele Werkstätten haben eine Zahlung zugesagt?"}]}
```

`titles` (optional) listet Namen fremder Werke, die sonst als Ich-Form oder Werbewort gälten,
etwa `["No, I'm not a Human"]`; ausgenommen ist nur der Titel selbst, und nur in
Anführungszeichen.

## review-audit.json

```json
{"dimensions": {
  "D1": {"anchor": 25, "evidence": ["E2"], "reason": "Zahlungsbereitschaft nur behauptet."},
  "D2": {"anchor": 50, "evidence": ["E1"], "reason": "…"},
  "D3": {"anchor": 0, "evidence": [], "reason": "…"},
  "D4": {"anchor": 50, "evidence": ["E1"], "reason": "…"},
  "D5": {"anchor": 25, "evidence": [], "reason": "…"},
  "D6": {"anchor": 25, "evidence": [], "reason": "…"}},
 "vetoes": [{"id": "G-KO-3", "evidence": [], "reason": "Kein Zugang zu Werkstätten benannt."}],
 "reference_class": {"name": "Branchensoftware für Handwerk", "base_rate": null, "source": null},
 "resolved": [], "sources": []}
```

Alle sechs Dimensionen, Anker 0, 25, 50, 75 oder 100. Ab 50 mindestens eine Fakt-ID; 75 und 100
nur mit einem zitierten `observed`-Fakt, der die Dimension unter `supports` führt. `reason`: ein
Satz, keine Zahl, die nicht in der Akte steht. `resolved` nur, wenn ein früheres Veto entfällt:
`[{"id": "G-KO-3", "evidence": ["E9"]}]`.

## review-redteam.json

```json
{"ach": [{"evidence": "E2", "H1": "C", "H2": "C", "H3": "I", "group": "zahlung"}],
 "premortem": [{"cause": "Niemand zahlt."}, {"cause": "Kein Kanal."}, {"cause": "Zu viel Support."}],
 "kill_criteria": [
   {"metric": "zahlende Werkstätten", "threshold": "weniger als 5", "by": "2027-03-01",
    "action": "abbrechen", "cause": 1},
   {"metric": "Werkstätten aus dem ersten Kanal", "threshold": "weniger als 2", "by": "2027-04-01",
    "action": "Kanal wechseln", "cause": 2},
   {"metric": "Supportstunden je Monat", "threshold": "mehr als 20", "by": "2027-05-01",
    "action": "Umfang kürzen", "cause": 3}],
 "vetoes": [], "sources": []}
```

Drei `kill_criteria` sind das Minimum. Nennt die Modus-Referenz mehr (`indie-game`: fünf), gilt
deren Zahl; ab dem vierten ohne `cause`.

`sources` nur live: `{"url": "…", "opened": true, "date": "2026-12-19", "kind": "primary",
"stance": "against"}`.

## params.json

Das Beispiel zeigt `general`; die Eingaben der anderen Modi stehen in `mode-<modus>.md`. Überall
gilt: `submodel` = `mode` der Akte, Raten als Prozentzahl, Unbekanntes weglassen.

```json
{"submodel": "general", "currency": "EUR", "horizon_months": 24,
 "upfront_cost": 1000, "recurring_cost_m": 100, "expected_value_m": 400,
 "hours_upfront": 80, "hours_per_month": 10,
 "evidence": {"upfront_cost": "E1", "recurring_cost_m": "E1"}}
```

`expected_value_m` ist der erwartete Geldwert je Monat (Umsatz oder Ersparnis). Unbekanntes
weglassen, nicht schätzen. Ein Eintrag unter `evidence` verlangt, dass die Zahl wörtlich im
zitierten Fakt steht. Stammt ein Wert aus einer Schätzung, steht er ohne Eintrag. Ein `GO` gibt
es nur, wenn alle drei Beträge auf `observed`-Fakten zeigen. Liegt ein früherer Stand vor,
verbessert sich ein Betrag nur, wenn sein Eintrag auf einen neuen Fakt zeigt. Optional: `discount_rate_y` (nur höher als 0.10), `scenarios.bear` (nur strenger),
`scenarios.bull`.

## report.md

```markdown
# <Konzept>

<!-- market-analysis:numbers -->

## Stärkste Gegenargumente
## Strategie-Kern
## Pre-Mortem
## Was das Urteil ändern würde
## Datenlücken
```

Die Überschriften sind Pflicht und wörtlich. Beträge und Prozente nur, wenn sie in Akte,
belegten Parametern oder Rechnung stehen; Zielwerte gehören unter „Was das Urteil ändern
würde“. Ein Zielwert oder ein anderes Verdikt steht nur dort und nur in einem Satz, der als
Bedingung erkennbar ist (wenn, falls, wäre, bräuchte).
