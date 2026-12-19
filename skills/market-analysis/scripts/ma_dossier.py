"""Faktenakte lesen und auf Neutralität prüfen. Tier 1: nur Stdlib.

Gemeinsam für score_assessment.py und validate_market_report.py, damit keine Wertung an
einer ungeprüften Akte vorbeikommt.
"""
from __future__ import annotations

import re

import ma_common as common
import ma_modes

KINDS = ("observed", "claim", "assumption")
DIMENSION_KEYS = ("D1", "D2", "D3", "D4", "D5", "D6")
MAX_SUPPORTS = 2
FIRST_PERSON = re.compile(
    r"\b(?i:ich|wir|uns|mich|mir|mein(?:e[mnrs]?)?|unser(?:e[mnrs]?)?|we|our|my)\b|\bI\b(?![-.])|\bus\b")
HYPE = re.compile(
    r"\b(revolution\w*|bahnbrechend\w*|game.?changer\w*|riesig\w*|enorm\w*|gigantisch\w*|einzigartig\w*|"
    r"unschlagbar\w*|genial\w*|explodier\w*|amazing|groundbreaking|huge|massive|brilliant|incredible|unique)\b",
    re.IGNORECASE)
NUMBER = r"\d(?:[\d.,]*\d)?"
SCALE = r"(?:k\b|K\b|M\b|Mio\.?|Mrd\.?|Tsd\.?)"
ANY_NUMBER = re.compile(rf"(?P<n>{NUMBER})(?:\s?(?P<s>{SCALE}))?")
# Ein Datum ist kein Betrag: "1.1.2026" belegte sonst 112026.
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.(?:\d{4}\b|\d{2}\b)?")
FACTORS = {"k": 1e3, "K": 1e3, "Tsd": 1e3, "M": 1e6, "Mio": 1e6, "Mrd": 1e9}


def readings(number: str, scale: str | None) -> set[float]:
    """Deutsche und englische Lesart; welche gemeint ist, sagt die Zahl allein nicht."""
    out = set()
    for thousands, decimal in ((".", ","), (",", ".")):
        # Tausendertrenner gelten nur vor Dreiergruppen.
        grouped = rf"(?:\d{{1,3}}(?:{re.escape(thousands)}\d{{3}})+|\d+)(?:{re.escape(decimal)}\d+)?"
        if re.fullmatch(grouped, number):
            out.add(float(number.replace(thousands, "").replace(decimal, ".")))
    factor = FACTORS.get((scale or "").rstrip("."), 1)
    return {v * factor for v in out}


def numbers_in(text: str) -> set[float]:
    values = set()
    for m in ANY_NUMBER.finditer(DATE.sub(" ", text)):
        values |= readings(m["n"], m["s"])
    return values


def facts_by_id(dossier: dict) -> dict:
    facts = dossier.get("facts")
    if not isinstance(facts, list) or not facts:
        raise common.InputError("dossier.json: facts muss eine nicht leere Liste sein")
    out = {}
    for fact in facts:
        if not isinstance(fact, dict) or not all(isinstance(fact.get(k), str) and fact[k].strip()
                                                 for k in ("id", "kind", "text")):
            raise common.InputError("dossier.json: jeder Fakt braucht id, kind und text")
        if fact["kind"] not in KINDS or fact["id"] in out:
            raise common.InputError(f"dossier.json: Fakt {fact['id']}: kind unbekannt oder id doppelt")
        supports = fact.get("supports", [])
        if not isinstance(supports, list) or not all(s in DIMENSION_KEYS for s in supports):
            raise common.InputError(f"dossier.json: Fakt {fact['id']}: supports kennt nur D1 bis D6")
        out[fact["id"]] = fact
    return out


def supports(facts: dict, ids, dimension: str) -> bool:
    """Trägt einer der zitierten Fakten diese Dimension? Nur beobachtete zählen."""
    return any(facts.get(i, {}).get("kind") == "observed" and dimension in facts[i].get("supports", [])
               for i in ids)


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def without_titles(dossier: dict, text: str) -> str:
    """Gelistete Titel fremder Werke zählen in Anführungszeichen nicht als Ich-Form oder Werbewort."""
    titles = dossier.get("titles", [])
    if not isinstance(titles, list) or not all(isinstance(t, str) and t.strip() for t in titles):
        raise common.InputError("dossier.json: titles muss eine Liste von Titeln sein")
    for title in titles:
        text = re.sub(rf'[„“"»«]{re.escape(title)}[“”"«»]', " ", text)
    return text


def check_dossier(dossier: dict) -> list[str]:
    facts = facts_by_id(dossier)
    findings = []
    if dossier.get("research") not in ("offline", "live"):
        findings.append("research muss offline oder live sein")
    if dossier.get("mode", "general") not in ma_modes.MODES:
        findings.append(f"mode muss eines von {', '.join(ma_modes.MODES)} sein")
    if not str(dossier.get("subject", "")).strip():
        findings.append("subject fehlt")
    texts = [("subject", str(dossier.get("subject", "")))]
    for fact_id, fact in facts.items():
        texts += [(fact_id, fact["text"]), (fact_id, str(fact.get("question", "")))]
        if fact["kind"] == "observed" and not str(fact.get("source", "")).strip():
            findings.append(f"{fact_id}: observed ohne source")
        if fact["kind"] == "claim" and not str(fact.get("question", "")).strip().endswith("?"):
            findings.append(f"{fact_id}: claim ohne offene Prüffrage")
        if fact.get("supports") and fact["kind"] != "observed":
            findings.append(f"{fact_id}: supports steht nur bei observed")
        if len(set(fact.get("supports", []))) > MAX_SUPPORTS:
            findings.append(f"{fact_id}: supports nennt mehr als {MAX_SUPPORTS} Dimensionen")
    for where, text in texts:
        for pattern, what in ((FIRST_PERSON, "Ich-Form"), (HYPE, "Werbewort")):
            hit = pattern.search(without_titles(dossier, text))
            if hit:
                findings.append(f"{where}: {what} „{hit.group(0)}“")
    return findings
