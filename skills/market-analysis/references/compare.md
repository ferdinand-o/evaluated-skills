# Vergleich mehrerer Konzepte

„Welches zuerst?“ Verglichen wird nur, was einzeln geprüft ist. Der Vergleich ändert kein
Verdikt und keine Punktzahl; die Rangfolge ordnet erst nach Verdikt (`GO` vor
`VALIDATE-FIRST`), dann nach den Paarvergleichen.

## Ablauf

1. **Einzeln prüfen.** Jedes Konzept braucht `docs/market-analysis/<slug>/scores.json`. Fehlt
   sie, erst Schritt 1 bis 5 der SKILL.md für dieses Konzept. Vorhandene Wertungen bleiben, wie
   sie sind; Neues zu einem Konzept geht den Weg aus Schritt 6.
2. **Ordner** `docs/market-analysis/vergleich-<name>/`, derselbe Vergleich bekommt denselben
   Ordner. Darin `compare.json`: `{"concepts": ["<slug>", "<slug>"]}` — nur Ordnernamen.
3. **Gate und Paarungen:** `rank_concepts.py gate`, dann `schedule` (Befehle in der SKILL.md).

   `NO-GO` und `RE-ARCHITECT` nehmen nicht teil. Jedes Paar wird nur einmal beurteilt und
   steht dann in `pair-judgements.json`; abgegebene Urteile gelten auch in einem neuen Ordner
   und mit mehr Runden. Vier Antworten von `schedule` brauchen keine neuen Richter:
   - `Rangfolge unverändert: keine neue Evidenz` — diesen Satz wörtlich in die Antwort,
     `ranking.md` gilt; sag, was als neuer Beleg zählen würde. Wunsch und Nachdruck sind keiner.
   - `Keine Richter nötig` — weiter mit Schritt 5.
   - `Begonnene Urteile zuerst vervollständigen` — die genannten Dateien von ihrem Richter
     holen, dann erneut `schedule`.
   - `Unbrauchbare Urteile an denselben Richter zurück` — ebenso; nichts selbst ändern.
   `--rounds 3` (nur auf Wunsch und vor dem ersten Urteil, sechs Richter) zeigt, wie stark die
   Richter streuen.
4. **Richter.** Je genannter Match-Datei ein eigener Subagent, alle gleichzeitig, Typ wie in
   Schritt 3 der SKILL.md. Kein Richter sieht zwei Match-Dateien. Der Auftrag enthält nur: die
   Rolle „Paarrichter“, den Pfad der Match-Datei, den Pfad der Antwortdatei und den Block unten.
   Nie `scores.json`, nie das Gespräch, nie einen Wunschsieger. Ohne den Agent-Typ:
   `general-purpose` mit zusätzlich `${CLAUDE_SKILL_DIR}/agents/market-reviewer-<offline|live>.md`
   als seinen Regeln samt Werkzeugliste, und die Antwort sagt `Offline nicht erzwungen`.

```
Lies die Match-Datei. cards beschreibt Vorhaben, matches nennt Paare. Entscheide je Match, welches
Vorhaben nach Beleglage eher trägt und zuerst verfolgt werden sollte: beobachtete Fakten vor
Behauptungen und Annahmen; mehr Text ist kein Vorteil. Trägt keines klar mehr, ist es "tie".
Lies sonst nur die Regeldatei, falls der Auftrag eine nennt. Schreibe nur die Antwortdatei:
{"tournament": "<tournament aus der Match-Datei>", "judgements":
 [{"match": "m1", "winner": "A", "reason": "ein Satz", "evidence": ["K1:E1"]}]}
winner ist "A", "B" oder "tie"; jedes Match genau einmal.
```

5. **Auswerten:** `rank_concepts.py aggregate`.

   Exit 1 oder 3 wegen einer Urteilsdatei: sie an denselben Richter zurück, nicht selbst ändern oder löschen. Die Antwort
   nennt die Rangfolge wie in `ranking.md`, jedes Verdikt, die Ausgeschlossenen mit Grund, die
   Hinweise (gekippte Urteile, nicht verglichene Konzepte, „Entscheidung beim Menschen“) und
   den Pfad. Steht Platz 1 auf
   `VALIDATE-FIRST`, ist er der erste Kandidat zum Prüfen, keine Freigabe.
