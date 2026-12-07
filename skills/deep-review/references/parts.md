# Teilprüfungen im Fokus `quality`

`plan --focus quality` zerlegt den Bereich in drei Teilprüfungen (Spec 30, Teil E). Ein
Teil läuft nur, wenn seine Bedingung am Diff zutrifft. Die Bedingung rechnet
`scripts/parts.py` mechanisch, ohne eigenen Grenzwert; die Regeln und Messwerte kommen von
code-standards.

## Die drei Teile

| Teil | Bedingung | Regeln (Präfix der ID) |
| --- | --- | --- |
| `struktur` | der Bereich legt eine Quelldatei an, oder `check_conventions.py check` meldet in einer geänderten Datei CS-FILE-SIZE, CS-CLASS-SIZE oder CS-SVELTE-SCRIPT | MOD, ABS, FNC |
| `kopplung` | eine hinzugefügte oder entfernte Zeile ist ein Import in der Sprache der Datei | MOD, STA |
| `duplizierung` | der Diff fügt den Kopf einer Definition hinzu | DUP |

- **Quelldatei** ist eine Datei mit einer Endung aus `LANGUAGES` in `parts.py`, denselben
  wie in code-standards: `.py`; `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`, `.mts`,
  `.cts`; `.svelte`; `.rs`; `.pas`, `.dpr`. `.inc` ist keine Quelldatei, weil code-standards
  dafür keine Regeln hat. Tests zählen wie im übrigen Plan: ohne `--with-tests` stehen sie
  unter „Nicht geprüft".
- **Import** je Sprache der Datei:
  - Python: `import x`, `import x as y`, `import a, b` oder `from x import …` am Zeilenanfang.
  - TypeScript, JavaScript, Svelte: `import` am Zeilenanfang, `export … from '…'`, dazu
    `import(` und `require(` an jeder Stelle der Zeile.
  - Rust: `use`, `mod x;` und `extern crate`, auch hinter `pub` oder `pub(…)`.
  - Delphi: `uses` am Zeilenanfang, in jeder Schreibweise.
- **Kopf einer Definition** je Sprache, am Anfang einer hinzugefügten Zeile:
  - Python: `def` oder `class` mit Namen und danach `(`, `:` oder `[`, auch hinter `async`.
    Prosa wie „class names are …“ in einem Docstring zählt nicht.
  - TypeScript, JavaScript, Svelte: `function` (auch `function*`) und `class`, auch hinter
    `export`, `export default`, `declare`, `abstract` oder `async`, hinter `export default`
    auch ohne Namen; `const`, `let`, `var` oder ein Klassenfeld (`handle = …`, auch hinter
    `private` und Verwandten) mit Pfeilfunktion oder `function` als Wert; ein Methodenkopf
    `name(…) {`, auch hinter `async`, `static`, `private` und Verwandten. Parameter dürfen
    eine Ebene innerer Klammern haben (`cb: () => void`). Endet die Zeile nach `(`, zählt
    sie nur mit Modifizierer davor (`public async load(`) oder als `constructor(`. `if`,
    `for`, `while`, `switch` und `catch` zählen nicht.
  - Rust: `fn`, auch hinter `pub`, `const`, `async`, `unsafe` oder `extern`; `struct`,
    `enum`, `trait`, `union` und `impl`.
  - Delphi, in jeder Schreibweise: `procedure`, `function`, `constructor`, `destructor` und
    `operator`, auch hinter `class`; `TFoo = class(…)`, `record`, `interface` oder `object`.
    Eine Vorwärtsdeklaration `TFoo = class;` und `class of` zählen nicht.
- **Grenze bei mehrzeiligen Importen:** `kopplung` prüft jede geänderte Zeile für sich. Eine
  Fortsetzungszeile ohne Schlüsselwort zählt nicht, etwa ein Name in `from x import (…)` oder
  eine Unit unter einem allein stehenden Delphi-`uses`.
- **Grenze bei TypeScript-Köpfen:** Was sich nicht von einem Aufruf oder einem Ausdruck
  unterscheiden lässt, zählt nicht: ein Methodenkopf ohne Modifizierer, der nach `(` endet
  (`load(`), eine Zuweisung, die nach `= (` endet (`export const total = (`), Parameter mit
  mehr als einer Ebene innerer Klammern und ein Rückgabetyp mit `=`, `{` oder `;`.
- Einen Pfad in Anführungszeichen im Kopf des Diffs (C-Quoting, etwa bei `"`, `\` oder
  Tab im Namen) entschlüsselt `parts.py`. Einen Kopf, den es nicht liest, zählt es keiner
  Datei zu.
- `plan.json` trägt `parts` mit `name`, `runs` und `reason` je Teil. Läuft keiner und
  ändert der Bereich nur Quelldateien, sagt `plan` „keine Teilprüfung fällig" und legt keine
  Pakete an (zu anderen Dateien siehe „Ohne code-standards oder ohne Quelldatei“).
- Konnte `check` eine geänderte Datei nicht messen (`unchecked`, etwa ein Syntaxfehler oder
  ein Ordner, den code-standards ausschließt), nennt der Grund von `struktur` sie als
  „nicht gemessen — <datei>: <grund>“.

## Teil-Paket

Ein Teil-Paket enthält die geänderten Quelldateien ganz, am Stand des Ziels, geschnitten
wie im Pfad-Modus. Eine Quelldatei, die der Bereich löscht, ist in keinem Teil-Paket.
`--split-at` zusammen mit Teil-Paketen weist `plan` ab („--split-at gilt nicht mit
Teilprüfungen“): Es gilt der Schnitt des Pfad-Modus ab `PATH_SPLIT_AT` Zeilen. Der Befehl
in `_meta.generated` nennt deshalb kein `--split-at`.

Was der Bereich sonst ändert, steht in `plan.json` unter `not_reviewed`: die Einträge des
Bereichs (Doku, Tests ohne `--with-tests` und Verwandte), dazu mit eigenem Grund

- „Quelldatei am Ziel gelöscht — Teil-Pakete prüfen den Stand am Ziel“ und
- „keine Quelldatei mit Regeln von code-standards — kein Teil-Paket“, etwa `main.go`.

Der Bericht nennt Dateien mit diesen zwei Gründen unter „Nicht geprüft“ und im Titel den
Bereich des Aufrufs (`quality_range`).

Sein Auftrag `packets/<id>.prompt.md` nennt:

1. den Auftragstext des Teils (unten),
2. die Regelzeilen des Teils für die Sprachen des Pakets, wörtlich aus `rules`,
3. die Messwerte aus `check --paths <dateien> --out <laufordner>/metrics.json`, oder
   „Messwerte nicht erhoben — <Grund>". Eine Datei, die `check` nicht messen konnte, steht
   dort als „nicht gemessen — <datei>: <grund>“,
4. im Abschnitt „Bereich“ den Bereich des Aufrufs; auf ihn bezieht sich `origin`.

Messwerte gibt es nur, wenn das Ziel `HEAD` ist und der Arbeitsbaum ihm entspricht, weil
`check` den Arbeitsbaum liest. `--out` schreibt nur in den Laufordner; der Arbeitsbaum und
ein Bericht des Nutzers bleiben unberührt.

Reviewer ist `/code-review` je Paket, wie bisher. Weil er ganze Dateien sieht, nennt er je
Fund `origin`: Ein Mangel, den es vor dem Bereich schon gab, ist `vorbestehend`.

## Was `record` in einem Teil-Paket annimmt

Einen Fund nur mit `rule` aus den Regeln dieses Auftrags, `file`, einer Zeile in `line`,
`origin`, und `value` oder `failure_scenario`. Die Regel muss für die Sprache der Datei des
Funds gelten: Jedes Teil-Paket trägt in `plan.json` die IDs je Abschnitt des Regelblocks
(`rule_sections`). Es zählen `core`, `tests` und die Abschnitte der Sprache (Svelte:
`svelte` und `typescript`); MOD-02 gilt so nur für Delphi-Dateien. Ein Plan ohne
`rule_sections` prüft gegen `rules`. Eine Regel-ID, die nicht gilt, weist `record` ab.

`kind` setzt das Skript auf `struktur`, auch wenn der Reviewer ein eigenes nennt. `spec_gap`
setzt es auf `false`, wenn der Reviewer es weglässt oder `null` schreibt. Regel und Felder
prüft `record` erst, wenn Marke und Stufe zum Paket passen.

## Ohne code-standards oder ohne Quelldatei

Fehlt der Ordner code-standards neben deep-review, läuft `--focus quality` mit dem Auftrag
„Fassung 2" aus `review-brief.md` in Diff-Paketen. Plan und Bericht sagen „ohne Regel-IDs —
code-standards fehlt".

Dasselbe gilt, wenn der Bereich keine Quelldatei ändert, die es am Ziel gibt, etwa nur
`main.go` oder nur eine gelöschte `.py`. Plan und Bericht sagen dann „ohne Teilprüfungen —
keine Quelldatei mit Regeln von code-standards im Bereich".

Ändert der Bereich Quelldateien, ohne dass ein Teil fällig ist, und dazu Dateien ohne
Teil-Paket (etwa `main.go` oder eine gelöschte Quelldatei), bekommt der ganze Bereich
ebenso „Fassung 2" in Diff-Paketen. Plan und Bericht sagen „ohne Teilprüfungen — kein Teil
fällig, der Bereich ändert Dateien ohne Teil-Paket".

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
