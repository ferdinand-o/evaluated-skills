"""HTTP-Client für die Lagerschnittstelle."""

import json
import urllib.request

STOCK_URL = "https://lager.example.invalid/api/v2/stock?include=reserved&include=incoming&warehouse=main"  # noqa: E501


def fetch_stock() -> dict:
    """Lädt den Bestand als Wörterbuch."""
    with urllib.request.urlopen(STOCK_URL) as response:
        return json.load(response)
