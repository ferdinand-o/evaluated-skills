# Kernregeln für jede Code-Task

Sechs Urteilsregeln, die für jede Sprache gelten. Die IDs stammen aus dem Regelkatalog und
werden nie neu vergeben. Grenzwerte stehen in der Konfiguration, nicht hier; `checks.md` nennt
je Prüfung den Schlüssel. Bei einem Konflikt gilt LEG-01 vor ABS-01 vor allen anderen Regeln.

- **LEG-01** Bestehender Code geht vor allen anderen Regeln: Folge den Konventionen der umgebenden Datei und des Repos, ändere nur, was der Auftrag verlangt, und räume nur auf, was deine Änderung verwaist hat. Was dir sonst auffällt, nennst du im Abschluss, statt es umzubauen. Widersprechen sich Regeldatei und Code, folge dem Code und nenne den Widerspruch.
- **ABS-01** Baue nichts auf Vorrat: Eine Abstraktion (Interface, Basisklasse, Factory) entsteht erst mit dem zweiten tatsächlichen Verwendungsfall oder wenn eine Testgrenze sie verlangt. Keine Option, kein Parameter und kein Erweiterungspunkt, den der Auftrag nicht verlangt. An echten I/O-Grenzen (Datenbank, HTTP, Uhr, Dateisystem) ist ein Interface schon beim ersten Aufrufer in Ordnung.
- **DUP-01** Suche im Repo nach einer passenden Funktion, bevor du Fach- oder Hilfslogik neu schreibst. Eine Fachregel (Berechnung, Validierung, Formatvorgabe) liegt an genau einer Stelle. Bestehende Duplikate nennst du im Abschluss, statt sie ungefragt zusammenzuführen; ähnliches Aussehen allein ist kein Duplikat.
- **ERR-01** Gib im Fehlerfall keinen stillen Ersatzwert zurück (Default, leere Liste, Null-Wert). Fange nur erwartete Fehlertypen, halte den geschützten Block klein, und wirf den Fehler mit Ursache weiter oder behandle ihn sichtbar. Ein Handler für alles steht nur an der äußersten Systemgrenze, mit Logging oder erneutem Werfen.
- **COM-02** Schreibe keinen Kommentar über die Entstehung: nichts über die Änderung, den Auftrag, die Task, die Review-Runde oder den früheren Zustand. Das gehört in die Commit-Nachricht. Ändere oder lösche betroffene Kommentare im selben Edit wie den Code, und lösche ersetzten Code, statt ihn auszukommentieren.
- **TST-02** Teste Verhalten über öffentliche Schnittstellen an Rückgabewerten und Zustandsänderungen, mit echten Objekten oder einfachen In-Memory-Fakes. Mocks nur an teuren oder nicht deterministischen Grenzen, oder wenn der Aufruf des Partners selbst das Verhalten ist (E-Mail-Versand, Audit-Ereignis).

## Stillgelegte IDs

Diese IDs des Katalogs trägt keine Regeldatei. Sie bleiben reserviert und werden nicht neu
vergeben.

- STA-02 — stillgelegt: Der brauchbare Teil (Argumente nicht verändern) steht in STA-01.
- DEP-02 — stillgelegt: vollständig Sache des Linters.
- STR-02 — stillgelegt: Der Dateizuschnitt steht in MOD-03, die Reihenfolge in der Datei regelt der Formatter.
- LEG-02 — stillgelegt: ein Arbeitsablauf für Umbauten, keine Code-Regel.
