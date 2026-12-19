# Modus `ai-native`

Für Produkte, deren Leistung je Nutzung Modellkosten verursacht (Tokens, Inferenz, Agenten).

## Referenzklasse zuerst

Vergleichbare AI-Produkte benennen und wie oft sie gelingen. Ohne Quelle bleiben `base_rate`
und `source` leer. SaaS-Margen nicht übertragen.

Strategie-Kern für den Bericht: welcher Engpass, welche Leitlinie mit welchem Verzicht, ob sich
die Handlungen verstärken. Immer fragen: Was bleibt, wenn das Modell darunter besser wird oder
der Anbieter die Funktion selbst anbietet?

## Dimensionen und Anker

| | Dimension | 0–25 | 50 | 75–100 |
| --- | --- | --- | --- | --- |
| D1 | Problem und Zahlungsbereitschaft | Vorführung ohne zahlende Nutzung | Problem beschrieben, Zahlung nur zugesagt | bezahlte, wiederholte Nutzung |
| D2 | Vorsprung über das Modell hinaus | dünne Hülle um ein Modell | Arbeitsablauf oder Daten im Aufbau | eigene Daten, Integration oder Prozess, schwer nachzubauen |
| D3 | Vertriebsweg | kein Weg zum Käufer | ein Kanal, unerprobt | kontrollierbarer Kanal mit gemessener Gewinnung |
| D4 | Marge je Nutzer | Kosten je Aufgabe unbekannt oder Gate gerissen | trägt im Durchschnitt, Vielnutzer ungeprüft | gemessene Kosten, auch der Vielnutzer trägt |
| D5 | Abhängigkeit von Modell und Anbieter (hoch = wenig Risiko) | ein Anbieter, keine Bewertung der Qualität | Ausweg bekannt, unerprobt | zweites Modell erprobt, Qualität gemessen |
| D6 | Falsifizierbarkeit und Timing | Test erst nach dem Vollausbau | Test möglich, teuer oder spät | 30 bis 60 Tage mit Telemetrie zeigen Kosten und Nutzen |

## K.-o.-Kriterien

| ID | Auslöser | hängt an |
| --- | --- | --- |
| G-KO-1 | Der Engpass ist erfunden oder durch Belege widerlegt | D1 |
| G-KO-2 | Strategisch inkohärent | D2 |
| G-KO-3 | Kein Vertriebsweg | D3 |
| G-KO-4 | Marge je Nutzer nicht tragfähig | D4 |
| G-KO-5 | Nicht umkehrbarer Rechts-, Compliance- oder Reputationsschaden | D5 |

G-KO-1 verlangt, dass der Engpass fiktiv ist oder die Belege gegen ihn sprechen. „Noch
unbelegt“ ist nicht „widerlegt“: Fehlende Belege allein senken den Anker, sie lösen kein Veto aus.

G-KO-4 setzt das Skript, wenn der P95-Nutzer im Base-Case eine negative Marge hat oder die IER
(Preis je Inferenzkosten) unter 3 liegt; 3 bis 5 ist eine Warnung. Die Schwellen sind Regeln
der Skill; die IER ist keine etablierte Kennzahl. G-KO-4 gilt auch, wenn im
Bear-Case die Nutzer die Fixkosten nicht decken. Ein `GO` entfällt außerdem, wenn im Bear-Case
kein positiver Beitrag je Nutzer bleibt oder der Base-Case die Entwicklung nicht zurückzahlt.

## params.json

```json
{"submodel": "ai-native", "currency": "USD", "price_m": 29, "base_infra_m": 2,
 "tasks_per_user_m": 40, "tokens_per_task": 50000, "price_per_mtok": 1, "p95_mult": 5,
 "agent_mult": 1, "customers": 30, "fixed_cost_m": 200, "upfront_cost": 5000, "horizon_months": 36,
 "evidence": {"price_m": "E1", "tokens_per_task": "E2"}}
```

`price_m`: Erlös je Nutzer und Monat. `base_infra_m`: Kosten je Nutzer ohne Inferenz.
`price_per_mtok`: gemischter Preis je Million Tokens in derselben Währung. `p95_mult`: wie viele
Aufgaben der Nutzer am 95. Perzentil gegenüber dem Durchschnitt braucht (mindestens 1).
`agent_mult`: Faktor auf die Tokens je Aufgabe durch Agentenschleifen (mindestens 1).
`customers`: zahlende Nutzer, mit denen gerechnet wird. `fixed_cost_m`: laufende Kosten, die
nicht am Nutzer hängen. `upfront_cost`: Entwicklung bis zum Start. `horizon_months` ist 36.
Für ein `GO` müssen `price_m`, `tasks_per_user_m`, `tokens_per_task`, `price_per_mtok`,
`customers`, `fixed_cost_m` und `upfront_cost` als `observed` belegt sein.

## Abbruchkriterien

Horizont: 30 bis 60 Tage, mit Kosten je Aufgabe aus der Telemetrie.

## Vergleichswerte

Für Referenzklasse und Einordnung, mit Quelle und Stand nennen. Sie sind keine Gates.

- Bruttomarge schnell wachsender AI-Firmen im Mittel rund 25 %, oft negativ („Supernovas“),
  stetiger wachsender rund 60 % („Shooting Stars“) (Bessemer, State of AI 2025; Stand 2025-08).
- Bruttomarge von AI-Produkten 45 % (2025), Prognose 53 % (2026) und 59 % (2027) (ICONIQ;
  Stand 2026-07).
