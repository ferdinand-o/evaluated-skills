# TypeScript und JavaScript

Sprachfassung der Regeln für `.ts`, `.tsx`, `.js` und `.mjs`. Dazu gilt `core.md`. Was der
Baustein `assets/linters/eslint.config.mjs` prüft, steht hier nicht noch einmal: magische Werte
(NAM-03), Parameterzahl und Komplexität. Wo eine Regel unten dasselbe nennt wie der Baustein
(`any`, leerer `catch`), steht sie als Urteil für den Moment des Schreibens. Importzyklen (MOD-02) prüft architecture-map
oder dependency-cruiser. Die Zählungen zu Größe und Kommentaren stehen in `checks.md`.

- **NAM-01** Benenne Bezeichner mit ausgeschriebenen Begriffen der Fachdomäne; etablierte Kurzformen (`id`, `url`, `max`, `http`) bleiben. Keine Typnamen im Bezeichner (`userArray`, `nameString`), kein `I` vor Interfaces. Einbuchstaben-Namen nur für Zähler in einer Schleife oder einem kurzen Callback.
- **NAM-02** Ausführende Funktionen heißen Verb plus Objekt, boolesche Abfragen `isX`, `hasX` oder `canX`. Ein Begriff je Domänenkonzept im ganzen Projekt; nutzt das Repo schon ein Verb, übernimm es.
- **FNC-01** Behandle Vorbedingungen und Sonderfälle am Funktionsanfang mit frühem `return` oder `throw`; der Hauptpfad bleibt auf der äußersten Einrückungsebene.
- **FNC-02** Extrahiere einen Block nur, wenn er an mindestens zwei Stellen gebraucht wird oder ein Name mehr sagt als der Code. Keine Hilfsfunktion, die nur einmal aufgerufen wird und wenige Zeilen umbenennt; ein geradliniger Ablauf bleibt am Stück.
- **FNC-03** Boolesche Argumente stehen in einem Options-Objekt, nie positional. Bündele Werte erst in einen benannten Typ, wenn dieselbe Gruppe in mindestens zwei Signaturen vorkommt. Hänge kein Flag an, das zwei Verhaltensweisen umschaltet; schreibe eine zweite Funktion.
- **MOD-01** Gib interne Datenstrukturen eines Moduls nicht nach außen; Aufrufer arbeiten über Funktionen. Kein `export` für Internes. Führe dafür keine Klasse ein, wenn eine Funktion reicht.
- **MOD-03** Hänge neue Funktionalität nicht an eine bestehende Manager- oder Service-Klasse, wenn sie eigene Daten oder Abhängigkeiten mitbringt; lege ein eigenes Modul an. Zustandslose Logik ist eine exportierte Funktion, keine Klasse. Eine bestehende große Klasse oder Datei teilst du nur auf Auftrag, sonst meldest du sie im Abschluss.
- **ERR-01** Kein leerer `catch`, kein `catch`, der nur einen Ersatzwert zurückgibt, und kein `.catch(() => null)`. Wirf mit `new Error(text, { cause })` weiter. Ein Promise bleibt nie unbehandelt liegen.
- **ERR-02** Prüfe und parse externe Eingaben (HTTP, Datei, `JSON.parse`, Umgebungsvariablen) einmal an der Systemgrenze in einen strengen Typ und wirf dort einen klaren Fehler. Sichere internen Code nicht noch einmal gegen Zustände ab, die der Typ ausschließt.
- **TYP-01** Öffentliche Signaturen und Datenmodelle in neuem und geändertem Code tragen präzise Typen; für unbekannte Eingaben `unknown` mit expliziter Einengung statt `any`. Umgehe einen Typfehler nicht mit `any`, `as unknown as`, `!` oder `@ts-ignore`; behebe die Ursache.
- **TYP-02** Hat ein Objekt mehrere Zustände mit eigenen Pflichtfeldern, modelliere jeden als eigenen Typ einer Union mit Diskriminator statt als ein Objekt mit optionalen Feldern, und behandle alle Varianten im `switch` vollständig. Flache Daten bleiben einfache Typen.
- **COM-01** Kommentiere nur das nicht offensichtliche Warum, Invarianten, Workarounds und Randbedingungen. Ein Doc-Kommentar beschreibt knapp das Verhalten einer exportierten Schnittstelle und wiederholt keine Typen, die schon in der Signatur stehen.
