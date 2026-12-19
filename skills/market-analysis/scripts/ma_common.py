"""Gemeinsame Ein- und Ausgabe der market-analysis-Skripte. Tier 1: nur Stdlib."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

EXIT_PASS, EXIT_FAIL, EXIT_INPUT = 0, 1, 3


class InputError(Exception):
    """Eingabe fehlt oder ist unbrauchbar (Exit 3), kein inhaltlicher Befund."""


class Parser(argparse.ArgumentParser):
    """argparse endet bei Aufruffehlern mit 2; hier heißt jede unbrauchbare Eingabe 3."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_INPUT, f"{self.prog}: {message}\n")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"{path.name} nicht lesbar: {exc}") from exc


def load_json(path: Path) -> dict:
    try:
        data = json.loads(read_text(path))
    except (ValueError, RecursionError) as exc:
        raise InputError(f"{path.name} ist kein JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError(f"{path.name}: oberste Ebene muss ein Objekt sein")
    return data


def write_json(path: Path, data: dict, command: str) -> None:
    meta = {"skill": "market-analysis", "schema": 1, "generated": command}
    body = {"_meta": meta, **{k: v for k, v in data.items() if k != "_meta"}}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def run(main, argv=None) -> int:
    try:
        return main(argv)
    except InputError as exc:
        print(f"Eingabe: {exc}", file=sys.stderr)
        return EXIT_INPUT
