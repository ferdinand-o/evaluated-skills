"""Gewichte, Namen und Vetos je Modus. Tier 1: nur Stdlib.

Ein Veto ist (Name, Dimension, hart). Die Dimension sagt, für welche ein neuer Fakt es lösen
kann; hart heißt NO-GO statt RE-ARCHITECT.
"""
from __future__ import annotations

from dataclasses import dataclass

import ma_common as common


@dataclass(frozen=True)
class Mode:
    weights: dict
    labels: dict
    vetoes: dict
    economic_veto: str | None


KEYS = ("D1", "D2", "D3", "D4", "D5", "D6")
BASE_WEIGHTS = dict(zip(KEYS, (20, 20, 15, 20, 15, 10)))


def _labels(*names: str) -> dict:
    return dict(zip(KEYS, names))


GENERAL_VETOES = {
    "G-KO-1": ("Engpass unbelegt oder fiktiv", "D1", True),
    "G-KO-2": ("Strategisch inkohärent", "D2", False),
    "G-KO-3": ("Kein Distributionsweg", "D3", False),
    "G-KO-4": ("Bear-Case oder Einheitsökonomie nicht tragfähig", "D4", False),
    "G-KO-5": ("Irreversibler Rechts-, Compliance- oder Reputationsschaden", "D5", True),
}

MODES = {
    "general": Mode(BASE_WEIGHTS, _labels(
        "Problem und Nachfrage", "Strategie und Differenzierung", "Distribution", "Tragfähigkeit",
        "Ausführungsrisiko", "Falsifizierbarkeit und Timing"), GENERAL_VETOES, "G-KO-4"),
    "saas": Mode(BASE_WEIGHTS, _labels(
        "Problem und Zahlungsbereitschaft", "Positionierung und Wechselhürde", "Vertriebsweg",
        "Einheitsökonomie und Bindung", "Ausführungsrisiko", "Falsifizierbarkeit und Timing"),
        GENERAL_VETOES, "G-KO-4"),
    "ai-native": Mode(BASE_WEIGHTS, _labels(
        "Problem und Zahlungsbereitschaft", "Vorsprung über das Modell hinaus", "Vertriebsweg",
        "Marge je Nutzer", "Abhängigkeit von Modell und Anbieter", "Falsifizierbarkeit und Timing"),
        GENERAL_VETOES, "G-KO-4"),
    "internal-tool": Mode(BASE_WEIGHTS, _labels(
        "Bedarf im Betrieb", "Nähe zum Kerngeschäft", "Annahme durch die Nutzer", "Kosten gegen Kauf",
        "Wartung und Integration", "Umkehrbarkeit und Zeitdruck"),
        {**GENERAL_VETOES,
         "T-KO-1": ("Standardware, die niemand verantwortet", "D5", False),
         "T-KO-2": ("Schatten-IT an Betrieb oder Datenschutz vorbei", "D5", False)}, None),
    "indie-game": Mode(dict(zip(KEYS, (25, 20, 15, 15, 15, 10))), _labels(
        "Genre und Traktion", "Spielschleife und Zeigbarkeit", "Auftritt und Store-Seite",
        "Umfang und Nachahmbarkeit", "Preis und Rabatte", "Community und Demo"),
        {"I-KO-1": ("Refund-Risiko", "D2", False),
         "I-KO-2": ("Kein in zehn Sekunden zeigbarer Hook", "D2", False),
         "I-KO-3": ("Bear-Netto unter Budget", "D5", False),
         "I-KO-4": ("Umfang über der Kapazität", "D4", False),
         "I-KO-5": ("Rechte oder Plattformregeln verletzt", "D4", True),
         "I-KO-6": ("Kein Weg zu Wishlists", "D6", False)}, "I-KO-3"),
}


def get(name) -> Mode:
    if name not in MODES:
        raise common.InputError(f"Modus {name!r} unbekannt; bekannt: {', '.join(MODES)}")
    return MODES[name]
