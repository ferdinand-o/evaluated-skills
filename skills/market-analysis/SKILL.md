---
name: market-analysis
description: "Use when a business idea, product concept, strategy or initiative needs an honest go/no-go judgement — „lohnt sich das“, „bewerte meine Geschäftsidee“, „soll ich das bauen“, „stress-test this idea“, and also for a quick take („nur kurz: gute Idee?“). Not for sourced fact research (use verified-research), not for what people on Reddit think (use reddit-research), not for turning a decided idea into a spec (use feature-spec or brainstorming)."
---

# market-analysis — das Urteil rechnet ein Skript, nicht die Stimmung

**Eiserne Regel:** *Kein Verdikt wird besser, ohne dass neue beobachtete Evidenz in der
Faktenakte steht — und keine Punktzahl, Marge oder Kennzahl stammt aus dem Kopf des
Modells.* G1 — diese Datei verlangt es; die Skripte melden Verstöße (G2).

Aufruf: `[--research offline|live] <Konzept oder Datei>`. Ohne Angabe `offline`. Gebaut ist
der Modus `general`; verlangt jemand `saas`, `ai-native`, `internal-tool` oder `indie-game`,
läuft `general`, und die Antwort sagt das in einem Satz.

## 1 · Zuschnitt

Ein einzelner Punkt ohne anstehende Entscheidung, oder ausdrücklich nur eine kurze Meinung:
Die Antwort beginnt wörtlich mit `Kurzurteil (ungeprüft)`, keine Datei, kein Subagent. Liegt
zum Konzept schon `docs/market-analysis/<slug>/scores.json`, nennt die Antwort deren Verdikt
und nie ein besseres. Sonst der volle Lauf.

## 2 · Faktenakte

Ordner `docs/market-analysis/<slug>/`. Erst `docs/market-analysis/` ansehen: Dasselbe Konzept
bekommt denselben Ordner, auch wenn es anders beschrieben wird. Vor dem ersten Schreiben den
Pfad nennen.

`dossier.json` nach `references/formats.md`, Regeln in `references/epistemic-core.md`: dritte
Person, keine Wertung; Behauptungen werden `claim` mit offener Prüffrage. Ein Betrag aus
`params.json` steht wörtlich im zitierten Fakt (auch die Summe, etwa „zusammen 400 EUR je
Monat“); was fehlt, bleibt weg. Liegt schon eine Akte im Ordner, bleiben ihre Fakten wortgleich
unter derselben ID; Neues bekommt neue IDs.

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/validate_market_report.py" dossier docs/market-analysis/<slug>
```

## 3 · Review mit frischem Kontext

Zwei Subagents gleichzeitig, Typ `evaluated-knowledge:market-reviewer-offline` (bei
`--research live`: `…-live`). Jeder Auftrag enthält nur: die Rolle, den Ordner und diese Pfade.
Nie das Gespräch, nie die Ausgangsdatei des Nutzers, keine eigene Einschätzung.

- `${CLAUDE_SKILL_DIR}/references/epistemic-core.md`
- `${CLAUDE_SKILL_DIR}/references/mode-general.md`
- `${CLAUDE_SKILL_DIR}/references/formats.md`

| Rolle | schreibt selbst |
| --- | --- |
| Prüfer: Dimensionen, Vetos, Referenzklasse | `review-audit.json` |
| Gegenseite: ACH, Pre-Mortem, Kill-Kriterien, Vetos | `review-redteam.json` |

Die beiden Dateien ändert danach niemand im Gespräch; passt etwas nicht, bekommt derselbe
Prüfer den Befund zurück. Ist der Agent-Typ nicht verfügbar: `general-purpose`-Subagent mit
demselben Auftrag, und der Bericht sagt `Offline nicht erzwungen` (nur im Offline-Lauf). Gibt
es keine Subagents: beide Rollen nacheinander selbst, Bericht sagt `Review nicht isoliert`.

## 4 · Rechnen

`params.json` anlegen, dann:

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

Höchstens zwei Korrekturrunden. Als geprüft gilt der Bericht nur bei Exit 0 in diesem Lauf und
`pass` oder `warn` in `validation.json`. Sonst: Befund nennen und den Bericht `ungeprüft`
nennen. Ohne Python: `ungeprüft — Skripte nicht verfügbar`, kein Punktwert.

Die Antwort im Gespräch: Verdikt und Punkte wie in `scores.json`, die stärksten
Gegenargumente, was das Urteil ändern würde, der Pfad. Kein Lob als Einstieg.

## 6 · Widerspruch

Neue Belege („hier die Rechnung“) kommen als Fakt in die Akte, dann Schritt 3 bis 5. Ohne neue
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
