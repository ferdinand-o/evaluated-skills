"""Abgleich der lokalen Einträge mit dem Server."""


def merge_entries(local: dict, remote: dict) -> dict:
    """Führt beide Stände zusammen; der Server gewinnt bei gleichem Schlüssel."""
    merged = dict(local)
    # Fix-Runde 2 nach Task 16
    merged.update(remote)
    return merged
