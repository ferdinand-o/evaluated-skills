"""Lagerbestand je Artikel."""

_STOCK = {"A-1": 12, "B-7": 0}


def available(article):
    return _STOCK.get(article, 0)
