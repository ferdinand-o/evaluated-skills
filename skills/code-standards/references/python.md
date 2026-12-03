# Python

Sprachfassung der Regeln für `.py`. Dazu gilt `core.md`. Was der Baustein
`assets/linters/ruff.toml` prüft, steht hier nicht noch einmal: magische Werte (NAM-03),
Parameterzahl und Komplexität. Importzyklen (MOD-02) prüft architecture-map oder ein
Import-Linter. Die Zählungen zu Größe, Docstrings und Kommentaren stehen in `checks.md`.

- **NAM-01** Benenne Bezeichner mit ausgeschriebenen Begriffen der Fachdomäne; etablierte Kurzformen (`id`, `url`, `max`, `http`) bleiben. Hänge keine Typnamen an (`user_list`, `name_str`). Einbuchstaben-Namen nur für Zähler in einer Schleife, einer Comprehension oder einem Lambda.
- **NAM-02** Ausführende Funktionen heißen Verb plus Objekt, boolesche Abfragen `is_`, `has_` oder `can_`. Ein Begriff je Domänenkonzept im ganzen Projekt; nutzt das Repo schon ein Verb, übernimm es.
- **FNC-01** Behandle Vorbedingungen und Sonderfälle am Funktionsanfang mit frühem `return` oder `raise`; der Hauptpfad bleibt auf der äußersten Einrückungsebene.
- **FNC-02** Extrahiere einen Block nur, wenn er an mindestens zwei Stellen gebraucht wird oder ein Name mehr sagt als der Code. Keine Hilfsfunktion, die nur einmal aufgerufen wird und wenige Zeilen umbenennt; ein geradliniger Ablauf bleibt am Stück.
- **FNC-03** Boolesche Argumente sind Keyword-only (`*` in der Signatur). Bündele Werte erst in ein Datenobjekt, wenn dieselbe Gruppe in mindestens zwei Signaturen vorkommt. Hänge kein Flag an, das zwei Verhaltensweisen umschaltet; schreibe eine zweite Funktion.
- **MOD-01** Gib interne Datenstrukturen eines Moduls nicht nach außen; Aufrufer arbeiten über Funktionen. Internes trägt einen Unterstrich, die öffentliche Fläche steht in `__all__`. Führe dafür keine Klasse ein, wenn eine Funktion reicht.
- **MOD-03** Hänge neue Funktionalität nicht an eine bestehende Manager- oder Service-Klasse, wenn sie eigene Daten oder Abhängigkeiten mitbringt; lege ein eigenes Modul an. Zustandslose Logik ist eine Modulfunktion, keine Klasse. Eine bestehende große Klasse oder Datei teilst du nur auf Auftrag, sonst meldest du sie im Abschluss.
- **ERR-01** Kein `except Exception` und kein nacktes `except` außerhalb der äußersten Systemgrenze; kein `except` mit `pass`, `return None` oder `return []`. Wirf mit `raise ... from err` weiter. Ein leerer Fehlerblock braucht einen begründenden Kommentar im Block.
- **ERR-02** Prüfe und parse externe Eingaben einmal an der Systemgrenze in einen strengen Typ und wirf dort einen klaren Fehler. Sichere internen Code nicht noch einmal gegen Zustände ab, die der Typ ausschließt. Läuft kein Typprüfer, bleiben Prüfungen an öffentlichen Funktionen; kein `assert` im Produktivcode.
- **STA-01** Übergib Zustand und Abhängigkeiten als Parameter oder Konstruktor-Argument. Kein veränderlicher Zustand auf Modulebene (Cache, Singleton, veränderliches Default-Argument), kein `global`. Verändere übergebene Argumente nicht. Konstanten und der Logger auf Modulebene bleiben.
- **TYP-01** Öffentliche Signaturen und Datenmodelle in neuem und geändertem Code tragen präzise Typen; für unbekannte Eingaben `object` mit expliziter Einengung statt `Any`. Umgehe einen Typfehler nicht mit `Any`, `cast` oder `# type: ignore`; behebe die Ursache. Bestehende untypisierte Dateien typisierst du nicht nebenbei nach.
- **COM-01** Kommentiere nur das nicht offensichtliche Warum, Invarianten, Workarounds und Randbedingungen. Ein Docstring beschreibt knapp das Verhalten einer öffentlichen Schnittstelle und wiederholt weder Signatur noch Typen; einfache interne Helfer brauchen keinen.
