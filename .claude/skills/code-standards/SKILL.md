---
name: code-standards
description: Use when code must follow or be checked against the collection's code rules — "prüfe die Konventionen", "halten wir unsere Code-Standards ein", "welche Code-Regeln gelten für Python", "wie lang darf ein Docstring sein", "gib mir den Regelblock für die Task", "Bereinigung starten", "hat sich die Bereinigung verschlechtert". Covers Python, TypeScript/JavaScript, Svelte, Rust and Delphi; counts what linters do not (class size including private methods, docstring length, comments about how the code came to be, new suppressions). Not for finding bugs in a diff (use /code-review, or deep-review for a large range), not for wiring linters into a repo's check command (use setup-repo), and not for cleaning code up (use /simplify).
---

# code-standards — Code-Regeln aus einer Quelle, gezählt, wo kein Linter zählt

**Eiserne Regel:** *Kein Code heißt konform, bevor `check_conventions.py check` diesen Stand
vollständig geprüft hat — und kein Grenzwert steht im Regeltext: Zahlen leben nur in der
Konfiguration, Regeln nur unter ihrer ID.* G1 — diese SKILL.md verlangt es; Befunde, Anstiege
und Lücken meldet das Skript über Exit-Codes (G2). Einen Hook gibt es nicht; durchgesetzt wird
erst im Prüfbefehl des Repos.

## Ablauf

```bash
C="${CLAUDE_SKILL_DIR}/scripts/check_conventions.py"
```

Aufrufe mit `python "$C" …` aus der Wurzel des geprüften Repos, oder mit dessen Interpreter
(`uv run python "$C" …`), wenn der Code neuere Syntax nutzt als das System-Python.

1. **Regel erfragt** („wie lang darf ein Docstring sein“, „welche Regeln gelten für Rust“): Die
   Antwort kommt aus `references/` mit ID und Schlüssel, die Zahl aus
   `.skills/code-standards/config.toml` oder, wenn die fehlt, aus `assets/config.toml`. Kein
   Skriptlauf, keine Datei.
2. **Regeln für eine Task:**
   ```bash
   python "$C" rules --files <pfad>… [--out <datei>]
   ```
   Schreibt `.skills/cache/code-standards/rules.md`: `## core`, je Sprache der Pfade ein
   Abschnitt, `## tests`, wenn ein Pfad ein Test ist. Die Regelzeilen gehen unverändert in den
   Auftrag; subagent-dev setzt sie so in jede Task-Datei und ändert nur die Gliederung.
3. **Prüfen:**
   ```bash
   python "$C" check [--diff <rev>] [--paths <pfad>…] [--out <datei>]
   ```
   Schreibt `.skills/cache/code-standards/report.json` und eine Zusammenfassung. `--diff HEAD~1`
   prüft den letzten Commit; nur der Diff-Modus meldet neue Unterdrückungen (CS-SUPPRESS).
   Mit `--out <datei>` entsteht nur diese Datei, kein Cache; so holt deep-review Messwerte.
4. **Antwort nach Exit-Code** — mit der Check-ID je Befund (`CS-…`) und dem Pfad des Berichts:
   - 0, alle Prüfungen `aktiv`: „konform“ — mit der Zahl der Dateien anderer Endung, die
     ungeprüft blieben, wenn es welche gibt.
   - 0 mit Prüfungen in `bereinigung` oder `aus`: die Schlusszeile des Skripts, nie „konform“.
   - 1: die Befunde und Anstiege. Nichts davon wird nebenbei behoben.
   - 2: der Grund von stderr, wörtlich.
   - 3: „unvollständig geprüft — <Grund>“, nie „konform“.
   - Fehlt das Skript oder Python ab `3.11`: „ungeprüft — <Grund>“.
5. **Einrichten, nur auf Anfrage:** `python "$C" init` legt
   `.skills/code-standards/config.toml` aus dem Asset an und nennt den Pfad. Zustände und
   Grenzwerte setzt der Nutzer.
6. **Bereinigung beginnen, nur auf Anfrage:** Prüfung in der Konfiguration auf `bereinigung`
   stellen, dann `python "$C" baseline`; es nennt den Pfad von `baseline.json`. Nach dem
   Aufräumen übernimmt `python "$C" baseline --lower` den niedrigeren Stand.

Linter führt die Skill nicht aus. `assets/linters/` hält Bausteine für Ruff, ESLint und clippy;
in den Prüfbefehl eines Repos trägt sie setup-repo ein.

## Was wo steht

| Datei | Inhalt |
| --- | --- |
| `references/core.md` | die sechs Urteilsregeln für jede Code-Task |
| `references/python.md`, `typescript.md`, `svelte.md`, `rust.md`, `delphi.md` | Sprachfassung der Regeln, je Zeile eine ID |
| `references/tests.md` | Regeln für Testcode |
| `references/checks.md` | jede `CS-`Prüfung: was sie zählt, Schlüssel, Regel, Grenze der Heuristik |
| `assets/config.toml` | die einzige Stelle der Startwerte |

## Contract

- **Belegt oder ungeprüft.** „Konform“ steht nur nach `check` mit Exit 0, wenn alle Prüfungen
  aktiv sind. Ein unvollständiger Lauf ist Exit 3, nie 0.
- **Eine Quelle für Grenzwerte.** Sie stehen nur in der Konfiguration. Eine Antwort nennt die
  Zahl mit ihrem Schlüssel und sagt, ob sie ein Startwert ist; ein Repo-Test prüft die
  Referenzen auf Ziffern außerhalb von IDs und Code-Spans.
- **Eine ID je Regel, nie neu vergeben.** Stillgelegte IDs bleiben mit Vermerk in `core.md`.
- **Nichts wird stillschweigend übersprungen.** Unbekannte, unlesbare und für den Interpreter
  zu neue Dateien stehen in `unchecked`.
- **Die Bereinigung erlaubt keinen Anstieg.** Je Prüfung und Datei darf die Zahl nicht über
  `baseline.json` steigen; neue Dateien beginnen bei null. Nichts hebt eine Baseline an außer
  dem Löschen der Datei durch den Nutzer.
- **Die Skill ändert keinen Code.** Sie meldet; umbauen ist Sache des Auftrags.
- **Anti-Zeremonie:** Eine Frage nach einer Regel braucht keinen Skriptlauf. Eine Prüfung
  einzelner Dateien ist ein Aufruf von `check --paths` und legt weder Konfiguration noch
  Baseline an.

## Anti-Rationalisierung

| Gedanke | Realität |
| --- | --- |
| „Ruff ist grün, also passt der Code“ | Ruff prüft, was konfiguriert ist. Gemessen: eine Klasse mit 94 Methoden blieb unter PLR0904 still, weil die Regel nur die öffentlichen zählt. |
| „Exit 0 — fertig“ | Nur wenn keine Prüfung in Bereinigung oder aus ist und keine Code-Datei mit fremder Endung ungeprüft blieb. Die Schlusszeile und `unchecked` sagen es. |
| „Ich schreibe die Grenze in den Regeltext, dann ist sie klarer“ | Dann gibt es zwei Zahlen, die auseinanderlaufen. Die Zahl steht in der Konfiguration; der Text nennt die ID. |
| „Ein `noqa` hier ist harmlos“ | Eine neue Unterdrückung ist ein Befund (CS-SUPPRESS). Wer eine braucht, begründet sie dem Nutzer. |
| „Die Zählung ist gestiegen, aber nur um eins“ | In der Bereinigung darf keine Zählung steigen. Eins ist ein Anstieg. |
| „Ich lege die Baseline neu an, damit es grün wird“ | `baseline` bricht auf einer bestehenden Datei ab. Anheben ist eine Entscheidung des Nutzers. |
| „Den Kommentar lösche ich beim Prüfen gleich mit“ | Die Skill meldet. Eine Änderung braucht einen Auftrag. |
| „Für eine Datei richte ich erst die Konfiguration ein“ | Ohne Konfiguration gelten die Startwerte, und der Bericht sagt das. `init` läuft nur auf Anfrage. |

## Abgrenzung

- **`/code-review`** und **deep-review** — urteilen über Fehler in einem Diff, deep-review in
  Paketen für große Bereiche. code-standards zählt gegen Grenzwerte und liefert Regeln; es
  urteilt nicht über Korrektheit, Zuschnitt oder Duplizierung. deep-review nimmt im Fokus
  `quality` die Regel-IDs und Messwerte von hier (`rules`, `check --out`).
- **setup-repo** — trägt Linter und `check` in den Prüfbefehl, in CLAUDE.md und die Regeln
  eines Repos ein. Diese Skill liefert dafür nur die Bausteine.
- **architecture-map** — Importgraph, Zyklen, Schichten (MOD-02). Hier nicht geprüft.
- **testing-strategy** — welche Tests ein Repo braucht. `references/tests.md` regelt nur die
  Form von Testcode.
- **subagent-dev** und **work-plan** — Plan und Task-Dateien. Den Regelblock aus `rules`
  schreibt subagent-dev (`generate`) in jede Task-Datei mit einer Code-Datei; work-plan
  nennt im Plan nur die Konventionen des Repos.
- **`/simplify`** — räumt Code auf. Diese Skill ändert keinen.
