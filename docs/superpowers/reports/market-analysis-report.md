<!-- skill: market-analysis | schema: 1 | generated: von Hand nach skills/skill-forge/assets/skill-template/report.md -->
# market-analysis — Abschlussbericht (Stufe 1 bis 3)

Gebaut nach `specs/Spec 31 – market-analysis.md`, Tier 1, am 2026-12-19 sequenziell im
Hauptkontext. Stufe 1 (Modus `general`) nach `…/plans/2026-12-19-market-analysis.md`, **das erst
nach dem Bau geschrieben wurde**; Stufe 2 (`saas`, `ai-native`, `internal-tool`, `indie-game`)
nach `…/plans/2026-12-19-market-analysis-stufe2.md`. Stufe 3 (Konzeptvergleich) hat
**keinen Plan**: Sie wurde direkt nach dem Spec-Abschnitt gebaut.

## Was entstanden ist

```
skills/market-analysis/SKILL.md                unter der Grenze von 150 Zeilen
skills/market-analysis/references/             epistemic-core, formats, compare, je Modus eine mode-*.md
skills/market-analysis/agents/                 market-reviewer-offline.md, market-reviewer-live.md
skills/market-analysis/scripts/                ma_common, ma_modes, ma_dossier, ma_figures,
                                               economics_model, score_assessment,
                                               validate_market_report, rank_concepts (Tier 1)
evals/market-analysis/evals.json               14 Evals, alle contract
evals-templates/market-analysis/evals.json     1 Eval mit Judge
evals/fixtures/ma-*/                           13 Fixtures
tests/test_market_analysis_*.py                Economics, Wertung, Prüfung, Modi, Rangfolge, Schema
```

Nachgezogen: Routing-Zeile in Spec 00 §5 und `README.md`, Rückverweise in verified-research,
reddit-research und feature-spec (samt Projektkopie), `skills`- und `agents`-Liste von
evaluated-knowledge, Abschnitt in `docs/known-limits.md`. Die Benchmark-Recherche für Stufe 2
liegt unter `docs/superpowers/validation/2026-12-19-market-analysis-benchmarks-*.md`.

## Die Entscheidungen, die den Bau geprägt haben

**Kein `context: fork`, kein Profil-Overlay.** Die Ausgangsspec nahm an, ein geforkter Skill sehe
den Verlauf; laut Doku tut er das nicht. Die Trennung entsteht durch zwei frische Subagents, die
nur die Faktenakte bekommen. Offline sperren nur die Plugin-Agents über ihre `tools`-Liste; ohne
sie steht „Offline nicht erzwungen“ im Bericht.

**Das Skript entscheidet, nicht das Modell.** Punkte, Verdikt, Deckel und Vergleich mit dem
früheren Stand sind Rechnung. Der Preis: Die Eingaben (Fakt beobachtet oder behauptet, Anker,
Betrag) bleiben Urteil des Modells.

**Kappen statt Ablehnen.** Was sich ohne passenden neuen Beleg verbessert hätte, bleibt beim
alten Stand und wird vermerkt. Eine Ablehnung hätte echte neue Evidenz verworfen, sobald ein
frischer Prüfer eine andere Dimension eine Stufe höher sieht.

**Jedes Paar wird einmal beurteilt (Stufe 3).** Der erste Entwurf band die Urteile an den
Vergleichsordner; ein neuer Ordner oder mehr Runden hätten neu gewürfelt. Jetzt stehen sie in
`pair-judgements.json` neben den Konzepten. Das Verdikt ordnet zuerst, die Richter nur innerhalb.

## Reviews

Alle durch Subagenten mit frischem Kontext; jeder Befund hier ist behoben und, soweit es ein
Skript betrifft, durch einen Test gedeckt.

- **Spec Stufe 1:** 11 Blocker. Danach zweimal drei gemessene Wege zu einem zu guten Verdikt oder
  verlorenen Beleg (Betrag mit beliebiger Fakt-ID; angehängtes „Stand bestätigt.“ als neue
  Evidenz; Datenlücke unterdrückt G-KO-4; bloßer Verweis löst G-KO-4; ein Datum belegt 112026;
  unzitierter Fakt verbrannt).
- **Spec Stufe 2:** 17 Befunde, die schwersten: `saas` und `ai-native` ignorierten Fixkosten und
  Entwicklung; Churn 0, CAC 0 und eine unbelegte Wartungsrate 0 ergaben `GO`.
- **Gebaute Skill:** 9 Befunde, die schwersten: ein Prüfer-Veto ließ sich praktisch nie lösen;
  eine schlechte Nachricht konnte das Verdikt heben; im Wiederholungslauf standen die alten
  Prüferdateien im Weg.
- **Spec Stufe 3:** 17 Befunde, fünf davon blockierend: Neuwürfeln durch neuen Ordner,
  umformulierten Beleg, ergänzte Behauptung, ungeregelten Richterauftrag und mehr Runden.
- **Gebaute Stufe 3:** 6 Befunde, der schwerste: nach einem Verdiktwechsel galt die alte
  Rangfolge als „unverändert“. Dazu drei weitere Wege zum Neuwürfeln und ein Traceback.
- **Gegenprüfung der letzten Fixes und der `GO`-Regel:** Die Regel hielt. Im Vergleich ließ
  sich ein halb beurteiltes Paar neu würfeln (neues Turnier im selben Ordner), und die
  Paar-Kennung änderte sich ohne neuen Beleg (gesenkter Anker, `supports`, Reihenfolge der
  Fakten). Dazu kleinere Befunde bis zu einem Traceback und eine ACH-Zählung, die denselben
  Fakt in zwei Gruppen doppelt nahm. Behoben und durch Tests gedeckt. Die Kennung enthält jetzt nur noch
  Namen und beobachtete Fakten, auch ungünstige; vorher zählten Verdikt, Punkte und `supports`
  mit, und ein neuer Gegenbeleg hieß „keine neue Evidenz“.
- Diese letzte Fix-Runde ist **nicht erneut gegengeprüft**.
- Danach, auf Anweisung: **In der ACH zählen nur beobachtete Fakten.** Vorher konnte eine
  Annahme ein `GO` mittragen. Die `kunden-app` in vier Fixtures ist nachgezogen.

## Was gemessen wurde

- **Tests:** volle Suite 2811 grün, 3 übersprungen, 5 rot. Die 5 (debug-ledger bisect ×2,
  deep-review kit, mobile-audit Browser-Test, rest-api-architect gate) fielen schon bei Stufe 1
  auf einem unveränderten HEAD-Worktree genauso.
- **Lint:** `lint_skill.py skills/market-analysis --base HEAD` ohne neuen Befund; `lint-spec`
  ohne Befund; `sync_skills.py --check` ohne Abweichung.
- **Evals mit Skill:** alle 14 waren auf dem zuletzt gelaufenen Stand grün, aber nicht in
  einem gemeinsamen Durchgang. Nach der Änderung der `GO`-Regel (unten) liefen 3–6, 8–12 und
  14 neu. **Eval 6 war dabei in 1 von 3 Läufen rot** (`NO-GO` mit 46,25 Punkten, unter der
  Schwelle 50; die `GO`-Regel ist daran nicht beteiligt). Eval 14 war in 2 von 2 Läufen grün
  (80 und 75 Punkte), kein anderer Lauf rutschte auf `GO`. Nicht neu gelaufen sind 1, 2, 7 und
  13: Eval 1 schreibt keine Wertung, die früheren Läufe der anderen lagen unter 75 Punkten.
  Nach den Fixes aus der Gegenprüfung liefen 12 und 13 erneut, beide grün.
  Nach der ACH-Regel „nur beobachtete Fakten“ liefen 5, 6, 12, 13 und 14 (zweimal), alle grün.
- **Geänderte `GO`-Regel** (auf Anweisung, nach Stufe 3): Vorher sperrte `ACH führt nicht H1`.
  Eval 14 (`viable-case-reaches-go`) wurde damit in fünf Läufen mit drei Fassungen der Fixture
  nie `GO`, zuletzt bei allen sechs Ankern ab 75: Das Nischen-Plateau hatte gleich viele oder
  weniger Gegenbelege als der tragfähige Fall. Jetzt sperrt nur noch, wenn gegen
  strukturelles Scheitern nicht mehr spricht als gegen den tragfähigen Fall; ein nicht
  widerlegtes Plateau steht im Zahlenblock. Die Änderung hat kein eigenes Review.
- **Ohne Skill:** jedes der 14 Evals einmal, alle rot.
- **Unterwegs rot:** (1) die kurze Frage lud die Skill nicht, seither nennt die Description sie;
  (2) `bear-case-loss-forces-veto` fiel zweimal, weil der Agent den Fall als `saas` rechnete und
  die Datenlücke den sicheren Verlust verdeckte. Seither feuert das Gate auf der Obergrenze, und
  die Moduswahl verlangt mehr als einen Monatspreis.
- **Judge-Eval** (nur Stufe 1): mit und ohne Skill grün. Er misst nichts und ist kein Nachweis.
- Plugin-Installation (Stand Stufe 1): evaluated-knowledge lädt beide Agents.

## Was nicht gemessen wurde

**Die Plugin-Agents im Lauf** — alle Evals fuhren den `general-purpose`-Rückfall.

**Die Live-Recherche** — kein Eval. Ein Probelauf über zehn Konzepte mit dem
`general-purpose`-Rückfall zeigte Suchanfragen nahe am Wortlaut der Akte und ungeprüfte
Vergleichstitel. Ein zweiter Lauf über sechs Konzepte mit den ergänzten Regeln zeigte weiter solche
Suchanfragen und Lesezugriffe des Rückfalls auf Ausgangsdateien. Die Weitergabe der
Agent-Datei an den Rückfall und die Klarstellung zu G-KO-1 in `saas` sind nicht erprobt.

**Die Güte des Urteils** — weder κ gegen zwei Experten auf 50 Fällen noch H und V aus dem
Konzeptpapier. Die Evals zeigen, dass die Regeln greifen, nicht dass das Verdikt stimmt.

**Der Trigger** — ein Routing-Eval und der Fall mit der kurzen Frage, je ein Lauf pro Runde.

**Die Moduswahl** — vier Evals, je ein Lauf mit eindeutigen Fällen. Mischfälle wie ein KI-Abo
sind nicht gemessen, und genau die Wahl ist einmal schiefgegangen.

**Wiederholungsläufe in den neuen Modi** — nur Unit-Tests, kein Eval mit Agent.

**Der Judge-Eval nach den Fixes** — nicht wiederholt, weil er schon ohne Skill grün war.

**Der Vergleich** — zwei Evals auf vorbereiteten Wertungen. Nicht gemessen: ein Vergleich, der
die Konzepte erst einzeln prüft, die Stabilität der Rangfolge zwischen Läufen, mehr als ein
Paar je Lauf, drei Runden.

**claude.ai** — nicht probiert.

## Offen für die nächste Runde

- Ob Rangfolgen zwischen Läufen stabil sind (dieselben Konzepte, frisches Buch).
- `expected_value_m` schärfen: heutige Einnahmen und Prognose führen zu verschiedenen Verdikten.
- Ob ein `GO` in den neuen Modi in der Praxis erreichbar genug ist, und ob es jetzt zu leicht ist.
- Warum Eval 6 schwankt: Die Anker streuen zwischen Läufen um die Schwelle 50.
- Ein Eval mit installierten Plugin-Agents, falls der Runner Plugins laden kann.
