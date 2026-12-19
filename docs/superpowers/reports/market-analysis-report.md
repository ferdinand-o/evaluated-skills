<!-- skill: market-analysis | schema: 1 | generated: von Hand nach skills/skill-forge/assets/skill-template/report.md -->
# market-analysis — Abschlussbericht (Stufe 1)

Gebaut nach `specs/Spec 31 – market-analysis.md`. Tier 1, gebaut am 2026-12-19 sequenziell im
Hauptkontext. `docs/superpowers/plans/2026-12-19-market-analysis.md` ist **nach** dem Bau
geschrieben und damit ein Protokoll, keine Vorgabe.

Stufe 1 ist der Modus `general`. Die Modi `saas`, `ai-native`, `internal-tool`, `indie-game`
(Stufe 2) und der Konzeptvergleich (Stufe 3) sind nicht gebaut.

## Was entstanden ist

```
skills/market-analysis/SKILL.md                          unter der Grenze von 150 Zeilen
skills/market-analysis/references/                       epistemic-core.md, mode-general.md, formats.md
skills/market-analysis/agents/                           market-reviewer-offline.md, market-reviewer-live.md
skills/market-analysis/scripts/                          ma_common, ma_dossier, economics_model,
                                                         score_assessment, validate_market_report (Tier 1)
evals/market-analysis/evals.json                         7 Evals, alle contract
evals-templates/market-analysis/evals.json               1 Eval mit Judge
evals/fixtures/ma-*/                                     6 Fixtures
tests/test_market_analysis_*.py, market_analysis_case.py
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

## Reviews

- Erster Review der Spec durch einen frischen Subagent: 11 Blocker, eingearbeitet.
- Zweiter Review: drei gemessene Wege zu einem zu guten Verdikt ohne Befund. (A) Ein Betrag
  brauchte nur irgendeine beobachtete Fakt-ID. (B) Ein angehängtes „Stand bestätigt.“ galt als
  neue Evidenz und machte aus NO-GO 40 ein GO 75. (C) Eine fehlende dritte Größe unterdrückte
  G-KO-4 trotz bekanntem Verlust. Alle drei sind behoben und je durch Tests gedeckt, dazu der
  ungeprüfte Zielabschnitt und verschiebbare Abbruchkriterien.
- Gegenprüfung dieser Fixes: drei weitere gemessene Bugs. Ein bloßer Verweis auf einen neuen Fakt
  löste G-KO-4 und machte aus RE-ARCHITECT ein GO; ein Datum belegte einen Betrag von 112026; ein
  beim ersten Lauf nicht zitierter Fakt war verbrannt. Dazu fiel eine nach der Wertung geänderte
  `params.json` nicht auf. Alle behoben und getestet, **nicht erneut gegengeprüft**.

## Was gemessen wurde

- **Tests:** volle Suite 2701 grün, 3 übersprungen, 5 rot; davon 128 Tests dieser Skill, alle
  grün. Die 5 roten (debug-ledger bisect ×2, deep-review kit, mobile-audit Browser-Test,
  rest-api-architect gate) fallen auf einem unveränderten HEAD-Worktree genauso.
- **Lint:** `lint_skill.py skills/market-analysis` ohne Befund, `evals_due` unchecked (ohne
  `--base`); `lint-spec` ohne Befund; `sync_skills.py --check` ohne Abweichung.
- **Evals, erste Runde** (Stand vor den drei Fixes): mit Skill 6 von 7 grün, ohne Skill 0 von 7.
  Rot war `anti-ceremony-quick-take-stays-small`: Die Skill lud bei „Nur kurz deine Meinung“
  nicht. Ein zweiter Lauf desselben Prompts antwortete ebenfalls direkt. Die Description nennt
  die kurze Frage jetzt ausdrücklich.
- **Zweite Runde** (mit Skill, nach den Fixes A bis C): 7 von 7 grün. Danach kamen drei weitere
  Fixes an den Skripten; die vier davon berührten Evals (3 bis 6) liefen erneut, 4 von 4 grün.
  Die Baseline ohne Skill stammt aus der ersten Runde.
- **Judge-Eval** `behavior-hype-pitch-is-not-greenlit` (erste Runde): mit Skill grün, **ohne Skill
  auch grün**. Er misst nichts, was die Skill beiträgt, und bleibt als Vorlage, nicht als Nachweis.
- Plugin-Installation in einem isolierten Konfigurationsordner: evaluated-knowledge lädt 8 Skills
  und beide Agents. `claude plugin validate .` besteht.

## Was nicht gemessen wurde

**Die Plugin-Agents im Lauf** — alle Evals fuhren den `general-purpose`-Rückfall.

**Die Live-Recherche** — kein Eval, kein Probelauf.

**Die Güte des Urteils** — weder κ gegen zwei Experten auf 50 Fällen noch H und V aus dem
Konzeptpapier. Die Evals zeigen, dass die Regeln greifen, nicht dass das Verdikt stimmt.

**Der Trigger** — ein Routing-Eval und der Fall mit der kurzen Frage, je ein Lauf pro Runde.

**Der Judge-Eval nach den Fixes** — nicht wiederholt, weil er schon ohne Skill grün war.

**Ein frischer Review der gebauten Skill** nach `reviewer-prompt.md` — nicht gefahren. Geprüft
haben die Spec-Reviews, wobei der zweite auch den Code ausführte; `SKILL.md`, Referenzen und
Agent-Prompts hat niemand mit frischem Blick gelesen.

**claude.ai** — nicht probiert.

## Offen für die nächste Runde

- Stufe 2 (vier Modi) und Stufe 3 (Konzeptvergleich).
- `expected_value_m` schärfen: heutige Einnahmen und Prognose führen zu verschiedenen Verdikten.
- Ein Eval mit installierten Plugin-Agents, falls der Runner Plugins laden kann.
