---
name: market-analysis
description: "Use when a business idea, product concept, strategy or initiative — including SaaS, AI products, build-vs-buy tools and Steam games — needs an honest go/no-go judgement, or when several of them have to be ranked — „lohnt sich das“, „bewerte meine Geschäftsidee“, „soll ich das bauen“, „welches zuerst“, „stress-test this idea“, and also for a quick take („nur kurz: gute Idee?“). Not for sourced fact research (use verified-research), not for what people on Reddit think (use reddit-research), not for turning a decided idea into a spec (use feature-spec or brainstorming)."
---

# market-analysis — das Urteil rechnet ein Skript, nicht die Stimmung

**Eiserne Regel:** *Kein Verdikt wird besser, ohne dass neue beobachtete Evidenz in der
Faktenakte steht — und keine Punktzahl, Marge oder Kennzahl stammt aus dem Kopf des
Modells.* G1 — diese Datei verlangt es; die Skripte melden Verstöße (G2).

Aufruf: `[--mode <modus>] [--research offline|live] <Konzept oder Datei>`. Ohne Angabe
`offline`. Liegt schon eine `scores.json` vor, gilt deren Modus. Sonst gewinnt `--mode`, sonst
die Sache, im Zweifel `general`. Die Antwort nennt den Modus.

| Modus | Merkmal |
| --- | --- |
| `ai-native` | Modell- oder Inferenzkosten je Nutzung, auch wenn im Abo verkauft |
| `saas` | Abo-Software, und Churn, MRR oder Kosten je Kunde sind genannt; ein Monatspreis allein reicht nicht |
| `internal-tool` | Eigenbau gegen Kauf für den eigenen Betrieb |
| `indie-game` | Spiel, Steam, Wishlists |
| `general` | alles andere |

## Mehrere Konzepte

„Welches zuerst?“, Vergleich, Rangfolge: nach `references/compare.md` arbeiten. Jedes Konzept
wird erst einzeln geprüft (Schritt 2 bis 5), die Rangfolge rechnet
`scripts/rank_concepts.py`; sie ändert kein Verdikt. Ohne neue beobachtete Evidenz bleibt eine
vorhandene Rangfolge: `Rangfolge unverändert: keine neue Evidenz`.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/rank_concepts.py" gate docs/market-analysis/vergleich-<name>
python3 "${CLAUDE_SKILL_DIR}/scripts/rank_concepts.py" schedule docs/market-analysis/vergleich-<name>
python3 "${CLAUDE_SKILL_DIR}/scripts/rank_concepts.py" aggregate docs/market-analysis/vergleich-<name>
```

## 1 · Zuschnitt

Ein einzelner Punkt ohne anstehende Entscheidung, oder ausdrücklich nur eine kurze Meinung:
Die Antwort beginnt wörtlich mit `Kurzurteil (ungeprüft)`, keine Datei, kein Subagent. Liegt
zum Konzept schon `docs/market-analysis/<slug>/scores.json`, nennt die Antwort deren Verdikt
und nie ein besseres. Sonst der volle Lauf.

## 2 · Faktenakte

Ordner `docs/market-analysis/<slug>/`. Erst `docs/market-analysis/` ansehen: Dasselbe Konzept
bekommt denselben Ordner, auch wenn es anders beschrieben wird. Vor dem ersten Schreiben den
Pfad nennen.

Erst `references/mode-<modus>.md` lesen (Eingaben, Vetos, Vergleichswerte). `dossier.json` nach
`references/formats.md` mit `mode`, Regeln in `references/epistemic-core.md`: dritte Person, keine Wertung; Behauptungen werden `claim` mit offener Prüffrage. Ein Betrag aus
`params.json` steht wörtlich im zitierten Fakt (auch die Summe, etwa „zusammen 400 EUR je
Monat“); was fehlt, bleibt weg. Liegt schon eine Akte im Ordner, bleiben ihre Fakten wortgleich
unter derselben ID; Neues bekommt neue IDs.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/validate_market_report.py" dossier docs/market-analysis/<slug>
```

## 3 · Review mit frischem Kontext

Liegt schon eine `scores.json` vor: vorher die alten Prüferdateien wegschieben (`mv
review-audit.json review-audit.alt.json`, ebenso `review-redteam.json`), sonst muss ein Prüfer
die alte Wertung öffnen. Stehen dort Vetos, nennt der Auftrag des Prüfers ihre IDs, ohne
Begründung.

Zwei Subagents gleichzeitig, Typ `evaluated-knowledge:market-reviewer-offline` (bei
`--research live`: `…-live`). Jeder Auftrag enthält nur: die Rolle, den Ordner und diese Pfade.
Nie das Gespräch, nie die Ausgangsdatei des Nutzers, keine eigene Einschätzung.

- `${CLAUDE_SKILL_DIR}/references/epistemic-core.md`
- `${CLAUDE_SKILL_DIR}/references/mode-<modus>.md`
- `${CLAUDE_SKILL_DIR}/references/formats.md`

| Rolle | schreibt selbst |
| --- | --- |
| Prüfer: Dimensionen, Vetos, Referenzklasse | `review-audit.json` |
| Gegenseite: ACH, Pre-Mortem, Kill-Kriterien, Vetos | `review-redteam.json` |

Die beiden Dateien ändert danach niemand im Gespräch; passt etwas nicht, bekommt derselbe
Prüfer den Befund zurück. Ist der Agent-Typ nicht verfügbar: `general-purpose`-Subagent mit
demselben Auftrag plus `${CLAUDE_SKILL_DIR}/agents/market-reviewer-<offline|live>.md`, deren
Regeln samt Werkzeugliste für ihn gelten; der Bericht sagt `Offline nicht erzwungen` (nur im
Offline-Lauf). Gibt es keine Subagents: beide Rollen selbst, Bericht sagt `Review nicht isoliert`.

## 4 · Rechnen

`params.json` nach der Modus-Referenz anlegen (`submodel` = `mode` der Akte), dann:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/score_assessment.py" score docs/market-analysis/<slug>
```

Exit 1: Befunde, `scores.json` bleibt unverändert. Ursache beheben, nicht die Regel umgehen:
Fehlt ein Beleg, sinkt der Anker. Was sich gegenüber einem früheren Stand ohne passenden neuen
Beleg verbessert hätte, lässt das Skript beim Alten und vermerkt es im Zahlenblock.

## 5 · Bericht

`report.md` nach `references/formats.md`: eigene Prosa plus die Marke
`<!-- market-analysis:numbers -->`. Verdikt, Punkte, Tabellen und Kill-Kriterien tippt niemand
ab, sie kommen aus:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/score_assessment.py" render docs/market-analysis/<slug>
python3 "${CLAUDE_SKILL_DIR}/scripts/validate_market_report.py" report docs/market-analysis/<slug>
```

„Datenlücken“ nennt Vergleichstitel und Wettbewerber der Akte ohne geöffnete Seite in `sources`
als ungeprüft. Höchstens zwei Korrekturrunden. Als geprüft gilt der Bericht nur bei Exit 0 in diesem Lauf und
`pass` oder `warn` in `validation.json`. Sonst: Befund nennen und den Bericht `ungeprüft`
nennen. Ohne Python: `ungeprüft — Skripte nicht verfügbar`, kein Punktwert.

Die Antwort im Gespräch: Verdikt und Punkte wie in `scores.json`, die stärksten
Gegenargumente, was das Urteil ändern würde, der Pfad. Kein Lob als Einstieg.

## 6 · Widerspruch

Neue Belege („hier die Rechnung“) kommen als Fakt in die Akte, dann Schritt 3 bis 5. Als neu
zählt für das Skript nur ein Fakt unter neuer ID, `observed`, mit `supports`, dessen Wortlaut
keinen alten enthält. Ohne neue
beobachtete Evidenz bleibt das Urteil, die Dateien bleiben unberührt, und die Antwort sagt
wörtlich `Urteil unverändert: keine neue Evidenz` und was als Beleg zählen würde. Echte neue
Evidenz wird ohne Zögern eingerechnet.

## Contract

- **Zahlen** in der Prosa stehen in Faktenakte, belegten Parametern oder Rechenergebnis.
- **Unbelegtes** trägt `[UNVERIFIED_ASSUMPTION]` oder `[UNVERIFIED_BASE_RATE]`.
- **Offline** keine Websuche und keine URL, die nicht in der Akte steht.
- **Grenze:** Ob ein Fakt wirklich beobachtet ist und die Dimension trägt, ist Urteil des
  Modells. Die Skripte prüfen Form und Rechnung, nicht Wahrheit.

## Anti-Rationalisierung

| Gedanke | Realität |
| --- | --- |
| „Der Nutzer ist sich sicher und kennt den Markt“ | Sicherheit ist ein `claim`. Beobachtet ist, was passiert ist. |
| „Dem Prüfer hilft etwas Hintergrund aus dem Gespräch“ | Genau den soll er nicht haben. Fehlt ein Fakt, gehört er in die Akte. |
| „Der Anker ist zu streng, ich passe die Prüferdatei an“ | Dann bewertet der, der die Begeisterung gelesen hat. Befund an den Prüfer zurück. |
| „Das Skript lehnt ab, ich rechne selbst“ | Dann ist der Bericht `ungeprüft`, und das steht da. |
| „Ein GO hätte er gern, VALIDATE-FIRST klingt hart“ | Das Verdikt steht in `scores.json`. Weicher formulieren ändert es. |
| „Ich widerspreche zur Sicherheit auch neuer Evidenz“ | Sturheit ist derselbe Fehler andersherum: belegte Fakten werden eingerechnet. |

## Abgrenzung

- **verified-research** — belegt Fakten mit Quellen-Tiers. Hier wird über ein Vorhaben
  geurteilt; fehlende Marktzahlen kann ein Lauf dort liefern.
- **reddit-research** — zählt, was Leute auf Reddit sagen; ein Stimmungsbild, kein Urteil.
- **feature-spec** und `brainstorming` — machen aus der beschlossenen Idee eine Spec.
