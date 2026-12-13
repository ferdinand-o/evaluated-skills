# Dispatch-Hook — Name, Modell und Effort gegen `gate.json`

Ohne Hook verlangt die SKILL.md, dass jeder Dispatch `description`, `model` und `effort`
aus `gate.json` setzt (G1). Mit dem Hook blockiert Claude Code einen Agent-Aufruf, der
davon abweicht (G3). Der Hook ist `scripts/dispatch_guard.py`, die Vorlage für die
Einstellung liegt unter `assets/hooks/dispatch-guard.json`.

## Was der Hook vergleicht

Er läuft als `PreToolUse` auf dem Werkzeug `Agent` und liest `tool_input` von stdin.
„Nennt eine Task-Datei" heißt: Der Auftrag enthält einen Pfad
`.skills/cache/tasks/task-<N>-….md` oder `.skills/cache/tasks/fix-task….md`. Der bloße
Dateiname in einem anderen Zusammenhang zählt nicht.

| Eingabe des Agent-Werkzeugs | Ergebnis |
| --- | --- |
| `description` steht nicht in `gate.json`, ist kein Task-Name (`T<N>-<Wort>`, `Fix-Funde`), und der Auftrag nennt keine Task-Datei | Exit 0, kein Dispatch einer Task |
| `description` ist `Vertrag-T<N>` | Exit 0: die Vertragsprüfung liest die Task-Datei und läuft mit Haiku |
| der Auftrag nennt eine Task-Datei, `description` steht nicht in `gate.json` und ist kein Task-Name | Exit 2: „Dispatch ohne Namen" |
| Task-Name, den `gate.json` nicht kennt, oder `gate.json` fehlt | Exit 2 mit dem Hinweis auf `generate` |
| der Auftrag nennt eine Datei `task-<N>-…`, und `N` ist nicht die ID der Task mit diesem Namen | Exit 2, die Meldung nennt Datei und ID |
| `model` weicht ab oder fehlt | Exit 2, die Meldung nennt Soll und Ist |
| `gate.json` nennt einen Effort, und `effort` weicht ab oder fehlt | Exit 2, die Meldung nennt Soll und Ist |
| alles gleich | Exit 0 |
| `gate.json` unlesbar, Eingabe kein JSON | Exit 0 mit `systemMessage` „[subagent-dev] Hook ungeprüft — <Grund>" |

- **Der Name wird zuerst in `gate.json` gesucht,** das Muster `T<N>-<Wort>` gilt erst
  danach. Ein `**Name:**` aus dem Plan, der dem Muster nicht folgt, wird so geprüft. Ist
  `gate.json` unlesbar, meldet deshalb auch ein Dispatch, der keine Task ist, „ungeprüft".
- **Mehrere Task-Dateien im Auftrag:** Gehört eine davon zu einer anderen Task, sperrt der
  Hook. Ein Agent liest nur seine eigene Task-Datei.
- **Der Task-Ordner** liegt unter `CLAUDE_PROJECT_DIR`; ohne die Variable sucht der Hook
  von `cwd` der Eingabe aufwärts nach `.skills/cache/tasks`.
- **Kein Effort in `gate.json`** (`null`): Der Hook vergleicht `effort` nicht. Ob Claude
  Code das Feld füllt, wenn der Aufrufer es weglässt, ist nicht gemessen; ein Vergleich
  gegen „leer" könnte jeden solchen Dispatch sperren.
- **Die Fix-Task** trägt im Maschinenblock den festen Namen `Fix-Funde`. Für ihn liest der
  Hook den Block der Fix-Task-Datei, die der Auftrag nennt, statt `gate.json`. Nennt der
  Auftrag keine vorhandene Fix-Task-Datei, endet der Hook mit Exit 2 und dem Hinweis auf
  `fix-task`. Der Block ist der letzte Zaun ```` ```json ```` am Zeilenanfang.
- **Exit 2** sperrt den Aufruf; die Meldung auf stderr geht an Claude. Ein Hook, der nicht
  prüfen konnte, sperrt nicht und sagt „ungeprüft".

## Ein stärkeres Modell: `escalate`

Der Hook lässt kein stärkeres Modell durch, sonst wäre die Kostenkontrolle aufgehoben, für
die das Modell im Plan steht. Die Eskalation aus Schritt 5 der SKILL.md (ein Versuch mit
dem stärkeren Modell) läuft deshalb über das Skript:

```bash
python scripts/plan_to_tasks.py escalate --task <N>
```

Es setzt in `gate.json` und im Maschinenblock der Task-Datei das nächsthöhere Modell mit
`model_reason` „Eskalation nach <alt>" und endet beim höchsten mit Exit 1. So bleibt
`gate.json` die eine Quelle, und der Hook braucht keine Ausnahme.

Die Fix-Task steht nicht in `gate.json` und lässt sich nicht eskalieren. Scheitert sie mit
dem Modell aus ihrem Maschinenblock, geht sie an den Nutzer; so sagt es auch die Meldung
des Hooks.

## Installation, von Hand

Die Skill installiert den Hook nie selbst.

1. `scripts/dispatch_guard.py` nach `.claude/hooks/dispatch_guard.py` des Repos kopieren.
   Das Skript importiert nichts aus der Skill und läuft als einzelne Datei.
2. Den Block `hooks` aus `assets/hooks/dispatch-guard.json` in `.claude/settings.json`
   oder `.claude/settings.local.json` mischen. Steht dort schon `PreToolUse`, kommt der
   Eintrag mit dem Matcher `Agent` dazu.
3. Prüfen: ein Dispatch mit falschem `model` endet mit der Meldung
   „[subagent-dev] Dispatch <name>: model weicht ab".

Nach einer Änderung am Skript die Kopie erneuern; der Hook liest nur die Kopie.

## Grenzen

- **Laut Claude-Code-Doku**, über einen Subagenten gelesen und nicht zeichengenau geprüft:
  Das Werkzeug heißt seit Version 2.1.63 `Agent`; Exit 2 sperrt den Aufruf und gibt stderr
  an Claude; `effort` je Aufruf gibt es ab 2.1.292; Hooks aus `settings.json` feuern auch
  in Subagenten.
- **Zwei Python-Starts je Agent-Aufruf:** Die Vorlage probt erst, ob `python3` startet
  (unter Windows kann es ein Alias ohne Interpreter sein), sonst `python`; dann läuft der
  Hook.
- **Was Claude Code als `cwd` übergibt, ist nicht gemessen.**
- **Unter Windows ist der Hook nicht im Betrieb gemessen.** Die Repo-Tests rufen das
  Skript mit Hook-JSON auf stdin auf; sie zeigen nicht, was Claude Code übergibt.
- **Der Harness der Evals installiert keine Hooks.** Für den Hook gibt es keinen Eval.
- **Ohne Shell** (claude.ai) gibt es weder `generate` noch Hook; `model` und `name` sind
  dort Empfehlung.
- **Der Hook sieht nur den Aufruf.** Ob der Agent die Task-Datei liest und nur in der
  Allowlist schreibt, prüfen `verify` und die Vertragsprüfung.
- **Ein Dispatch ohne Task-Datei und ohne Task-Namen** läuft durch. Wer eine Task in
  eigenen Worten nacherzählt und frei benennt, umgeht den Hook; das verbietet die
  SKILL.md (G1).
