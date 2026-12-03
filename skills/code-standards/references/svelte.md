# Svelte

Nur, was eine Komponente über `typescript.md` hinaus braucht. Für `.svelte` gelten `core.md`
und `typescript.md` mit. Die Länge des Script-Teils zählt `check` (siehe `checks.md`).

- **MOD-03** Eine Komponente zeigt an und reicht Ereignisse weiter. Fachlogik (Berechnung, Validierung, Abgleich mit dem Server) liegt in einer `.ts`-Datei neben der Komponente und wird importiert; so bleibt sie ohne Komponente testbar.
- **STA-01** Zustand, den mehrere Komponenten teilen, liegt in einem eigenen Modul und wird übergeben oder gezielt importiert. Kein veränderlicher Zustand in `<script module>`, den Komponenten nebenbei ändern.
- **TYP-01** Der Script-Teil trägt `lang="ts"`; Props und Ereignisse einer Komponente sind typisiert.
