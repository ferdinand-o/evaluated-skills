# Teilprüfungen im Fokus `quality`

`plan --focus quality` zerlegt den Bereich in drei Teilprüfungen (Spec 30, Teil E). Ein
Teil läuft nur, wenn seine Bedingung am Diff zutrifft. Die Bedingung rechnet
`scripts/parts.py` mechanisch, ohne eigenen Grenzwert; die Regeln und Messwerte kommen von
code-standards.

## Die drei Teile

| Teil | Bedingung | Regeln (Präfix der ID) |
| --- | --- | --- |
| `struktur` | der Bereich legt eine Quelldatei an, oder `check_conventions.py check` meldet in einer geänderten Datei CS-FILE-SIZE, CS-CLASS-SIZE oder CS-SVELTE-SCRIPT | MOD, ABS, FNC |
| `kopplung` | eine hinzugefügte oder entfernte Zeile ist ein Import (`import`, `from … import`, `use`, `uses`, `require(`) | MOD, STA |
| `duplizierung` | der Diff fügt den Kopf einer Definition hinzu | DUP |

- **Quelldatei** ist eine Datei mit einer Endung aus `SOURCE_SUFFIXES` in `parts.py`
  (Python, TypeScript und JavaScript, Svelte, Rust, Delphi). Tests zählen wie im übrigen
  Plan: ohne `--with-tests` stehen sie unter „Nicht geprüft".
- **Kopf einer Definition:** `def`, `class`, `function`, `fn`, `procedure`, `constructor`,
  `destructor` am Anfang einer hinzugefügten Zeile, auch hinter `async`, `export` oder `pub`.
- `plan.json` trägt `parts` mit `name`, `runs` und `reason` je Teil. Läuft keiner, sagt
  `plan` „keine Teilprüfung fällig" und legt keine Pakete an.

## Teil-Paket

Ein Teil-Paket enthält die geänderten Quelldateien ganz, am Stand des Ziels, geschnitten
wie im Pfad-Modus. Sein Auftrag `packets/<id>.prompt.md` nennt:

1. den Auftragstext des Teils (unten),
2. die Regelzeilen des Teils für die Sprachen des Pakets, wörtlich aus `rules`,
3. die Messwerte aus `check --paths <dateien> --out <laufordner>/metrics.json`, oder
   „Messwerte nicht erhoben — <Grund>".

Messwerte gibt es nur, wenn das Ziel `HEAD` ist und der Arbeitsbaum ihm entspricht, weil
`check` den Arbeitsbaum liest. `--out` schreibt nur in den Laufordner; der Arbeitsbaum und
ein Bericht des Nutzers bleiben unberührt.

Reviewer ist `/code-review` je Paket, wie bisher. Weil er ganze Dateien sieht, nennt er je
Fund `origin`: Ein Mangel, den es vor dem Bereich schon gab, ist `vorbestehend`.

## Was `record` in einem Teil-Paket annimmt

Einen Fund nur mit `rule` aus den Regeln dieses Auftrags, `file`, einer Zeile in `line`,
`origin`, und `value` oder `failure_scenario`. `kind` setzt das Skript auf `struktur`;
`spec_gap` setzt es auf `false`, wenn der Reviewer es weglässt. Eine Regel-ID, die nicht
im Auftrag steht, weist `record` ab.

## Ohne code-standards

Fehlt der Ordner code-standards neben deep-review, läuft `--focus quality` mit dem Auftrag
„Fassung 2" aus `review-brief.md` in Diff-Paketen. Plan und Bericht sagen „ohne Regel-IDs —
code-standards fehlt".

## Auftragstext je Teil

`parts.py` setzt den Text unter der Überschrift des Teils in den Auftrag.

### struktur

> Prüfe die Dateien dieses Pakets ausschließlich darauf, ob Module, Klassen und Funktionen
> richtig geschnitten sind. Maßstab sind nur die Regeln unten; Fehler im Verhalten,
> Sicherheit und Stil melde nicht.
>
> 1. Lies je Datei, was sie tut, und nenne dir ihre Zuständigkeit in einem Satz. Gelingt
>    das nur mit „und", prüfe die Regeln zum Modulschnitt.
> 2. Prüfe die Messwerte unten: Jede gemeldete Größe ist ein Anlass, die Stelle zu lesen,
>    kein Fund für sich.
> 3. Melde einen Fund nur mit der Regel-ID, gegen die die Stelle verstößt, und mit dem
>    Messwert in `value` oder dem, was bei der nächsten Änderung schiefgeht, in
>    `failure_scenario`.
> 4. Nenne je Fund `origin`: `diff`, wenn der geprüfte Bereich den Mangel eingeführt oder
>    vergrößert hat, sonst `vorbestehend`.

### kopplung

> Prüfe die Dateien dieses Pakets ausschließlich auf Abhängigkeiten: was ein Modul von
> anderen kennt, was es nach außen gibt und wo Zustand geteilt wird. Maßstab sind nur die
> Regeln unten; Fehler im Verhalten, Sicherheit und Stil melde nicht.
>
> 1. Lies die Importe jeder Datei und was sie von dem Importierten benutzt.
> 2. Suche Zugriffe auf Internes eines anderen Moduls, Zyklen zwischen den Dateien des
>    Pakets und veränderlichen Zustand auf Modulebene.
> 3. Melde einen Fund nur mit der Regel-ID und mit den zwei Stellen, die gekoppelt sind, in
>    `failure_scenario`.
> 4. Nenne je Fund `origin`: `diff`, wenn der geprüfte Bereich die Abhängigkeit eingeführt
>    hat, sonst `vorbestehend`.

### duplizierung

> Prüfe die Dateien dieses Pakets ausschließlich auf doppelte Fach- oder Hilfslogik.
> Maßstab sind nur die Regeln unten; ähnliches Aussehen allein ist kein Duplikat.
>
> 1. Nimm jede Definition, die der Bereich hinzufügt, und suche im Repo nach einer Stelle,
>    die dieselbe Regel oder Berechnung schon enthält.
> 2. Melde einen Fund nur mit der Regel-ID, mit `file` und `line` der neuen Kopie und mit
>    der Fundstelle des Originals in `failure_scenario`; `value` nennt die Zahl der Kopien.
> 3. Nenne je Fund `origin`: `diff`, wenn der geprüfte Bereich die Kopie angelegt hat,
>    sonst `vorbestehend`.
