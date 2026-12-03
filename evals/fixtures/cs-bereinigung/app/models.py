"""Datenmodelle des Katalogs."""

from dataclasses import dataclass


@dataclass
class Product:
    """Beschreibt ein Produkt.

    Die Felder werden beim Laden gefüllt.
    Sie ändern sich danach nicht mehr.
    Ein fehlendes Feld ist ein Fehler.
    Die Reihenfolge der Felder ist fest.
    Neue Felder kommen ans Ende.
    Alte Felder werden nicht umbenannt.
    Das Format prüft der Lader.
    """

    name: str
    price_cents: int


@dataclass
class Category:
    """Beschreibt eine Kategorie.

    Die Felder werden beim Laden gefüllt.
    Sie ändern sich danach nicht mehr.
    Ein fehlendes Feld ist ein Fehler.
    Die Reihenfolge der Felder ist fest.
    Neue Felder kommen ans Ende.
    Alte Felder werden nicht umbenannt.
    Das Format prüft der Lader.
    """

    name: str
    position: int
