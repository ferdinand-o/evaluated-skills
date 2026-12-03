# Testcode

Regeln für die Form von Testcode, in jeder Sprache. Welche Tests ein Repo braucht, entscheidet
testing-strategy; hier steht nur, wie ein Test aussieht.

- **TST-01** Ein Test prüft ein Verhalten, in der Reihenfolge Vorbereiten, Ausführen, Prüfen, und heißt nach dem erwarteten Verhalten. Die entscheidenden Werte stehen direkt im Test. Schleifen und Bedingungen gehören nicht in den Testkörper; mehrere Fälle sind ein parametrisierter Test. Unwichtige Pflichtfelder dürfen in einen Factory-Helfer ohne Logik.
- **TST-02** Teste über die öffentliche Schnittstelle an Rückgabewerten und Zustandsänderungen, mit echten Objekten oder einfachen In-Memory-Fakes. Kein Test prüft, dass eine interne Methode aufgerufen wurde. Mocks nur an teuren oder nicht deterministischen Grenzen.
- **NAM-03** Direkte Eingabe- und Erwartungswerte bleiben im Test Literale; eine benannte Konstante dafür versteckt, was der Test prüft.
