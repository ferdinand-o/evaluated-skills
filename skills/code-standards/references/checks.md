# Die Prüfungen von check_conventions.py

`check` zählt nur, was die Linter-Bausteine nicht prüfen. Jede Prüfung hat eine ID, einen Zustand
in der Konfiguration (`[states]`: `aus`, `bereinigung`, `aktiv`) und, wo sie eine Grenze hat, einen
Schlüssel unter `[limits]`. Die Zahl steht nur dort: im Asset `assets/config.toml` oder in der
Repo-Konfiguration `.skills/code-standards/config.toml`. Den Aufruf nennt die SKILL.md.

| Prüfung | Regel | Sprachen | Zählt | Schlüssel |
| --- | --- | --- | --- | --- |
| CS-FILE-SIZE | MOD-03 | alle | Codezeilen je Datei, ohne Leerzeilen, Kommentare und Docstrings | `limits.file_code_lines`, für Testdateien `limits.test_file_code_lines` |
| CS-CLASS-SIZE | MOD-03 | Python | Methoden je Klasse, auch private; Attribute je Klasse | `limits.class_methods`, `limits.class_attributes` |
| CS-DOCSTRING | COM-01 | Python | Zeilen je Docstring, von den öffnenden bis zu den schließenden Anführungszeichen | `limits.docstring_lines` |
| CS-COMMENT-BLOCK | COM-01 | alle | zusammenhängende reine Kommentarzeilen | `limits.comment_block_lines` |
| CS-COMMENT-HISTORY | COM-02 | alle | Kommentar- und Docstring-Zeilen, auf die ein Muster passt | `history.patterns` |
| CS-COMMENT-BANNER | COM-01 | alle | reine Kommentarzeilen, die mit einer Zierlinie beginnen oder enden | kein Schlüssel |
| CS-SUPPRESS | TYP-01 | alle | Unterdrückungen von Linter und Typprüfer | kein Schlüssel |
| CS-SVELTE-SCRIPT | MOD-03 | Svelte | Codezeilen je `<script>`-Block | `limits.svelte_script_lines` |

## Was genau gezählt wird

- **CS-FILE-SIZE.** Eine Zeile zählt, wenn auf ihr Code steht. Ein mehrzeiliger String, der
  kein Docstring ist, zählt mit allen Zeilen. Testdateien erkennt das Skript am Pfad (`tests/`,
  `test/`, `__tests__/`) und am Namen (`test_*.py`, `*_test.py`, `.test.`, `.spec.`).
- **CS-CLASS-SIZE.** Methoden sind alle `def` und `async def` direkt in der Klasse, auch
  `__init__`, Properties und Namen mit Unterstrich. Attribute sind die verschiedenen Namen, denen
  eine Methode über `self.<name>` etwas zuweist, plus die annotierten Felder der Klasse wie in
  einer Dataclass. Konstanten der Klasse ohne Annotation zählen nicht. Das Symbol im Bericht ist
  `<Klasse>:methods` oder `<Klasse>:attributes`.
- **CS-COMMENT-BLOCK.** Zeilen mit Code und einem Kommentar dahinter bilden keinen Block.
  Kommentarblöcke vor dem ersten Code sind ausgenommen (Shebang, Lizenzkopf). Doc-Kommentare
  (`/** … */`, `///`) zählen wie jeder Kommentarblock; in TypeScript und Rust stellen sie
  deshalb die meisten Befunde dieser Prüfung.
- **CS-COMMENT-BANNER.** Trifft `# ---`, `// ===`, `#####` und Titel zwischen solchen Linien: ein
  Zeichen aus `-=#*~_`, mindestens dreimal am Anfang oder Ende des Kommentars.
- **CS-SUPPRESS.** Python: `noqa`, `type: ignore`, `pyright: ignore` in einem Kommentar.
  TypeScript und Svelte: `eslint-disable`, `@ts-ignore`, `@ts-expect-error`, in Svelte auch
  `svelte-ignore`. Rust: `#[allow(` und `#![allow(`. Delphi: `{$WARN`.

## Modus und Zustand

- **Vollmodus, Zustand `aktiv`:** Jede Fundstelle ist ein Befund. Ausnahme ist CS-SUPPRESS: Im
  Vollmodus ist eine Unterdrückung kein Befund, sie wird nur für die Bereinigung gezählt.
- **Diff-Modus (`--diff <rev>`), Zustand `aktiv`:** Geprüft werden nur geänderte Dateien.
  CS-DOCSTRING, CS-COMMENT-BLOCK, CS-COMMENT-HISTORY, CS-COMMENT-BANNER und CS-SUPPRESS melden
  nur, was eine hinzugefügte Zeile berührt. CS-FILE-SIZE, CS-CLASS-SIZE und CS-SVELTE-SCRIPT gelten
  für die ganze geänderte Datei.
- **Zustand `bereinigung`:** Die Zahl der Fundstellen je Prüfung und Datei wird mit
  `baseline.json` verglichen, immer über die ganze Datei. Mehr als dort ist ein Anstieg; eine
  Datei ohne Eintrag hat die Baseline null. Die Fundstellen stehen mit `"state": "bereinigung"`
  im Bericht und ändern den Exit-Code nicht.
- **Unvollständig geht vor:** Steht eine Code-Datei in `unchecked`, ist der Exit-Code der für
  „unvollständig“, auch wenn der Bericht Befunde enthält. Dasselbe gilt für eine Datei, die
  `--paths` ausdrücklich nennt und die nicht geprüft wurde: fremde Endung, ausgeschlossen oder
  von Git ignoriert.
- **Das Urteil folgt den Zuständen:** „konform“ steht nur da, wenn alle Prüfungen `aktiv` sind.
  Ist eine `aus`, nennt die Schlusszeile sie.

## Der Bericht

`report.json` trägt je Befund `id` (ULID), `check`, `rule`, `file`, `line`, `symbol`, `value`,
`limit`, `fingerprint` und `state`. Über die Spec hinaus gibt es drei Felder: `text` mit der
Kommentarzeile bei den Kommentarprüfungen, `states` mit dem Zustand jeder Prüfung, und
`can_activate` mit den Prüfungen in Bereinigung, deren Zählung im ganzen Repo null ist. Der
Fingerabdruck zählt alle Fundstellen der Datei durch und ist in beiden Modi gleich. Bei Prüfungen ohne Grenze ist `limit` null und `value`
eins.

## Grenzen der Heuristik

- **Zeilenbasierte Sprachen haben keinen Parser.** Ein `//` in einem String, der über mehrere
  Zeilen läuft (Template-Literal), gilt als Kommentar. Strings auf einer Zeile erkennt der
  Scanner; in Rust nur solche in doppelten Anführungszeichen, weil das einfache Anführungszeichen
  dort auch Lebenszeiten einleitet.
- **Python liest der laufende Interpreter.** Eine Datei mit neuerer Syntax steht in `unchecked`.
  Dann das Skript mit dem Interpreter des Repos starten, etwa `uv run python`.
- **CS-COMMENT-HISTORY ist eine Wortliste.** Ein Kommentar, der die Entstehung mit anderen Worten
  beschreibt, bleibt unentdeckt; ein fachlicher Kommentar mit einem der Wörter wird gemeldet.
  Die Muster stehen in der Konfiguration.
- **Attribute, die nur außerhalb der Klasse gesetzt werden,** zählt CS-CLASS-SIZE nicht.
- **Generierte Dateien** mit `@generated` in den ersten Zeilen, `*.d.ts` und alles unter
  `.claude/` und `.skills/` prüft das Skript nicht. Außerhalb von Git überspringt es dazu `.venv`,
  `node_modules`, `dist`, `build` und `target`; in einem Git-Repo entscheidet `.gitignore`.
- **Andere Endungen** (etwa `.go`, `.java`) stehen in `unchecked` und ändern den Exit-Code nur,
  wenn `--paths` die Datei ausdrücklich nennt. Die Zusammenfassung nennt ihre Zahl.
- **Unterdrückungen sucht das Skript außerhalb von Python in der ganzen Zeile.** Ein String mit
  dem Text `eslint-disable` zählt mit.
- **Kodierung:** `UTF-8` mit oder ohne BOM; Delphi-Dateien in anderer Kodierung liest das Skript
  als `cp1252`.
