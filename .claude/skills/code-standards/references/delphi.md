# Delphi

Sprachfassung der Regeln für `.pas` und `.dpr`, mit den Ausnahmen des Katalogs. Dazu gilt
`core.md`. Für Delphi gibt es keinen Linter-Baustein; die Zählungen von `check` sind
zeilenbasiert (siehe `checks.md`).

- **NAM-01** Benenne Bezeichner mit ausgeschriebenen Begriffen der Fachdomäne. Die Pflichtpräfixe bleiben: `T` für Typen, `I` für Interfaces, `F` für Felder, `A` für Parameter.
- **NAM-02** Ausführende Routinen heißen Verb plus Objekt, boolesche Abfragen `IsX` oder `HasX`. Ein Begriff je Domänenkonzept im ganzen Projekt.
- **FNC-01** Behandle Vorbedingungen am Anfang der Routine mit frühem `Exit` oder `raise`. Ein frühes `Exit` nach dem Erzeugen eines Objekts nur, wenn das Objekt in `try ... finally` freigegeben wird.
- **FNC-03** Übergib keinen booleschen Parameter, der Verhalten umschaltet; nimm einen Aufzählungstyp oder eine zweite Routine.
- **MOD-01** Felder und Hilfsmethoden stehen unter `strict private`; was nur die Unit braucht, steht im `implementation`-Teil.
- **MOD-02** Trage eine Unit im `uses` des `implementation`-Teils ein, wenn der `interface`-Teil sie nicht braucht. So entstehen keine zirkulären Unit-Verweise.
- **MOD-03** Fachlogik gehört in eine formularfreie Unit, nicht in das Formular oder das Datenmodul. Ein Ereignishandler ruft sie nur auf.
- **ERR-01** Kein leerer `except`-Block und kein `except` ohne `on E: <Klasse>`, außer an der äußersten Grenze mit Protokollierung. Wirf mit `raise` weiter, statt einen Ersatzwert zurückzugeben.
- **ERR-02** `Assigned()` bleibt an öffentlichen Schnittstellen und führt dort zu einer Exception, nicht zu einem stillen `Exit`.
- **STA-01** Keine neuen globalen Variablen im `interface`-Teil; Abhängigkeiten kommen über den Konstruktor. Die Formular-Variable automatisch erzeugter Formulare bleibt.
- **TYP-02** Zustände mit eigenen Pflichtfeldern bildet ein gekapselter Record mit benannten Fabrikmethoden ab, kein Record mit lose gefüllten Feldern.
