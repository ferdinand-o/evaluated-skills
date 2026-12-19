"""Bear, Base und Bull aus params.json. Tier 1: nur Stdlib.

Aufruf: economics_model.py <ordner> — liest <ordner>/params.json, schreibt economics.json.
Exit 0 gerechnet (auch mit Datenlücke, sie steht im Ergebnis), 3 Eingabe unbrauchbar.
"""
from __future__ import annotations

import sys
from pathlib import Path

import ma_common as common

REQUIRED = ("horizon_months", "upfront_cost", "recurring_cost_m", "expected_value_m")
DEFAULTS = {"bear": {"value": 0.5, "cost": 1.25}, "base": {"value": 1.0, "cost": 1.0},
            "bull": {"value": 1.5, "cost": 0.9}}
DEFAULT_RATE_Y = 0.10
MAX_HORIZON = 60
AMOUNTS = ("upfront_cost", "recurring_cost_m", "expected_value_m")


def _amount(params: dict, key: str) -> float | None:
    value = params.get(key)
    if value is None:
        return None
    if not common.is_number(value) or value < 0:
        raise common.InputError(f"params.json: {key} muss eine Zahl ab 0 sein, ist {value!r}")
    return value


def _factors(params: dict) -> dict:
    overrides = params.get("scenarios") or {}
    if not isinstance(overrides, dict) or set(overrides) - {"bear", "bull"}:
        raise common.InputError("params.json: scenarios kennt nur bear und bull; base ist fest")
    factors = {name: dict(values) for name, values in DEFAULTS.items()}
    for name, values in overrides.items():
        if not isinstance(values, dict) or set(values) - {"value", "cost"}:
            raise common.InputError(f"params.json: scenarios.{name} kennt nur value und cost")
        for key in values:
            factors[name][key] = _amount(values, key)
            if factors[name][key] is None:
                raise common.InputError(f"params.json: scenarios.{name}.{key} ist leer")
    # Ein milderer Bear-Case wäre der bequemste Weg an G-KO-4 vorbei.
    if factors["bear"]["value"] > DEFAULTS["bear"]["value"] or factors["bear"]["cost"] < DEFAULTS["bear"]["cost"]:
        raise common.InputError("params.json: der Bear-Case darf nur strenger werden als die Vorgabe")
    return factors


def _scenario(value_m, cost_m, upfront, horizon, rate_m, hours) -> dict:
    contribution = value_m - cost_m
    net = contribution * horizon - upfront
    npv = sum(contribution / (1 + rate_m) ** t for t in range(1, horizon + 1)) - upfront
    breakeven = None
    if contribution > 0:
        breakeven = next((t for t in range(1, horizon + 1) if contribution * t >= upfront), None)
    return {"contribution_m": round(contribution, 2), "net_total": round(net, 2), "npv": round(npv, 2),
            "breakeven_month": breakeven, "return_per_hour": round(net / hours, 2) if hours else None}


def compute(params: dict) -> dict:
    if params.get("submodel", "general") != "general":
        raise common.InputError(f"params.json: Submodell {params.get('submodel')!r} ist noch nicht gebaut")
    evidence = params.get("evidence") or {}
    if not isinstance(evidence, dict):
        raise common.InputError("params.json: evidence muss ein Objekt Feld → Fakt-ID sein")
    horizon = params.get("horizon_months")
    if horizon is not None and (type(horizon) is not int or not 1 <= horizon <= MAX_HORIZON):
        raise common.InputError(f"params.json: horizon_months muss eine ganze Zahl von 1 bis {MAX_HORIZON} sein")
    upfront, cost, value = (_amount(params, k) for k in ("upfront_cost", "recurring_cost_m", "expected_value_m"))
    hours_upfront, hours_m = _amount(params, "hours_upfront"), _amount(params, "hours_per_month")
    rate = _amount(params, "discount_rate_y")
    rate = DEFAULT_RATE_Y if rate is None else rate
    if rate < DEFAULT_RATE_Y:
        raise common.InputError(f"params.json: discount_rate_y darf nicht unter {DEFAULT_RATE_Y} liegen")
    factors = _factors(params)

    missing = sorted(k for k in REQUIRED if params.get(k) is None)
    result = {"submodel": "general", "currency": str(params.get("currency") or "EUR"),
              "assumptions": {**factors, "discount_rate_y": rate}, "missing": missing,
              "assumed": sorted(k for k in AMOUNTS if k not in missing and not evidence.get(k)),
              "status": "data_gap" if missing else "ok", "scenarios": {}, "flags": []}
    # Ein bekannter Verlust im Bear-Case darf nicht an einer fehlenden dritten Größe verschwinden.
    if value is not None and cost is not None and value * factors["bear"]["value"] <= cost * factors["bear"]["cost"]:
        result["flags"].append("negative_bear_contribution")
    if missing:
        return result

    hours = None
    if hours_upfront is not None or hours_m is not None:
        hours = (hours_upfront or 0) + (hours_m or 0) * horizon
    rate_m = (1 + rate) ** (1 / 12) - 1
    for name, f in factors.items():
        result["scenarios"][name] = _scenario(value * f["value"], cost * f["cost"], upfront, horizon, rate_m, hours)
    if result["scenarios"]["base"]["breakeven_month"] is None:
        result["flags"].append("payback_exceeds_horizon")
    return result


def _main(argv=None) -> int:
    parser = common.Parser(prog="economics_model.py", description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args(argv).folder
    result = compute(common.load_json(folder / "params.json"))
    common.write_json(folder / "economics.json", result, "python scripts/economics_model.py")
    print(f"economics.json: {result['status']}, Flags: {', '.join(result['flags']) or 'keine'}")
    return common.EXIT_PASS


def main(argv=None) -> int:
    return common.run(_main, argv)


if __name__ == "__main__":
    sys.exit(main())
