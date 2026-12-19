"""Welche Geld- und Prozentangaben belegt sind. Tier 1: nur Stdlib.

score_assessment.py prüft damit die Begründungen der Prüfer, bevor es wertet;
validate_market_report.py die Prosa des Berichts.
"""
from __future__ import annotations

import re
from pathlib import Path

import economics_model
import ma_common as common
from ma_dossier import NUMBER, SCALE, numbers_in, readings

URL = re.compile(r"https?://[^\s)\]>\"'|]+")
UNIT = r"(?:€|\$|%|EUR\b|USD\b|Euro\b|Prozent\b)"
FIGURE = re.compile(rf"(?:€|\$|EUR|USD)\s?(?P<a>{NUMBER})(?:\s?(?P<as>{SCALE}))?"
                    rf"|(?P<b>{NUMBER})(?:\s?(?P<bs>{SCALE}))?\s?{UNIT}")

def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _numbers(value):
    if common.is_number(value):
        yield abs(float(value))
    elif isinstance(value, dict):
        for item in value.values():
            yield from _numbers(item)
    elif isinstance(value, list):
        for item in value:
            yield from _numbers(item)


def benchmarks(mode: str) -> str:
    """Der Abschnitt „## Vergleichswerte“ der Modus-Referenz: versioniert und mit Quelle."""
    path = Path(__file__).resolve().parent.parent / "references" / f"mode-{mode}.md"
    return _sections(common.read_text(path)).get("Vergleichswerte", "")


def backed_values(dossier: dict, params: dict, economics: dict) -> set[float]:
    """Zahlen aus Faktenakte, Rechenergebnis und belegten Parametern; unbelegte zählen nicht."""
    backing = params.get("evidence") or {}
    _, model = economics_model.model_of(params)
    values = set(_numbers(economics))
    values |= set(_numbers([params.get(k) for k in model.amounts if backing.get(k)]))
    values |= set(_numbers([params.get(k) for k in model.config]))
    rate = economics["assumptions"].get("discount_rate_y")
    if rate is not None:
        values.add(rate * 100)
    for text in _strings({k: v for k, v in dossier.items() if k != "_meta"}):
        values |= numbers_in(text)
    values |= numbers_in(benchmarks(economics["submodel"]))
    return values


def unbacked_figures(text: str, backed: set[float]) -> list[str]:
    out = []
    for m in FIGURE.finditer(text):
        number, scale = (m["a"], m["as"]) if m["a"] else (m["b"], m["bs"])
        decimals = len(re.split(r"[.,]", number)[-1]) if re.search(r"[.,]\d{1,2}$", number) else 0
        if not any(abs(v - b) <= 0.005 * b or round(b, decimals) == v
                   for v in readings(number, scale) for b in backed):
            out.append(m.group(0).strip())
    return out


def _sections(prose: str) -> dict[str, str]:
    parts = re.split(r"^## (.+?)\s*$", prose, flags=re.MULTILINE)
    return {"": parts[0], **{parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}}
