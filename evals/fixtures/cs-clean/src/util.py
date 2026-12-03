"""Hilfsfunktionen für Preise."""

CENTS_PER_EURO = 100


def to_cents(euros: float) -> int:
    """Rechnet einen Betrag in Euro in Cent um."""
    return round(euros * CENTS_PER_EURO)


def format_price(cents: int) -> str:
    """Formatiert einen Betrag in Cent als Euro mit Komma."""
    euros, rest = divmod(cents, CENTS_PER_EURO)
    return f"{euros},{rest:02d} €"
