# Rust

Sprachfassung der Regeln für `.rs`. Dazu gilt `core.md`. Den Aufruf und die Lints von clippy
nennt `assets/linters/clippy.md`; Parameterzahl und Komplexität stehen nur dort. Die Zählungen zu Größe und Kommentaren
stehen in `checks.md`.

- **NAM-02** Ausführende Funktionen heißen Verb plus Objekt, boolesche Abfragen `is_`, `has_` oder `can_`. Ein Begriff je Domänenkonzept im ganzen Projekt; nutzt das Repo schon ein Verb, übernimm es.
- **FNC-01** Behandle Vorbedingungen und Sonderfälle am Funktionsanfang mit frühem `return`, `?` oder `let ... else`; der Hauptpfad bleibt auf der äußersten Einrückungsebene.
- **MOD-01** Sichtbarkeit so eng wie möglich: privat, dann `pub(crate)`, `pub` nur für die Fläche, die Aufrufer brauchen. Felder einer Struktur mit Invarianten bleiben privat.
- **ERR-01** Kein `unwrap()` und kein `expect()` außerhalb von Tests und `main`, kein `let _ =` auf einem `Result`, kein `unwrap_or_default()` als Ersatz für eine Fehlerbehandlung. Reiche Fehler mit `?` und Kontext weiter.
- **STA-01** Kein `static mut` und kein veränderlicher globaler Zustand hinter einem Lock, wenn ein Parameter reicht. Abhängigkeiten kommen als Argument oder Feld.
- **TYP-01** Umgehe den Typprüfer nicht mit `as` zwischen Zahlentypen, wo `try_from` den Fehlerfall zeigt, und nicht mit `#[allow(...)]`; behebe die Ursache.
- **TYP-02** Zustände mit eigenen Pflichtfeldern sind Varianten eines `enum` mit Daten, nicht eine Struktur mit `Option`-Feldern. Ein `match` darüber nennt alle Varianten und hat keinen `_`-Arm.
