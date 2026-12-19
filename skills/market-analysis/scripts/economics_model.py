"""Bear, Base und Bull aus params.json, je Modus ein Submodell. Tier 1: nur Stdlib.

Aufruf: economics_model.py <ordner> — liest <ordner>/params.json, schreibt economics.json.
Exit 0 gerechnet (auch mit Datenlücke, sie steht im Ergebnis), 3 Eingabe unbrauchbar.

Jedes Submodell liefert dieselbe Form: scenarios, columns, vetoes (Gründe), caps (Gründe
gegen ein GO), flags. score_assessment.py muss so keinen Modus einzeln kennen. Raten sind
Prozentzahlen, damit sie wörtlich in einem Fakt stehen können. Ein Gate feuert, sobald
seine eigenen Größen vorliegen: Ein bekannter Verlust verschwindet nicht an einer Lücke.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Callable

import ma_common as common

DEFAULTS = {"bear": {"value": 0.5, "cost": 1.25}, "base": {"value": 1.0, "cost": 1.0},
            "bull": {"value": 1.5, "cost": 0.9}}
DEFAULT_RATE_Y = 0.10
MAX_HORIZON = 60

# Gate-Schwellen sind Regeln der Skill, keine Marktwerte.
SAAS_GM_MIN, SAAS_PAYBACK_MAX, SAAS_LTV_CAC_MIN, LTV_CAP_MONTHS = 60, 24, 2, 60
IER_MIN, IER_HEALTHY = 3, 5
VALVE_TIERS = ((10_000_000, 30), (40_000_000, 25), (math.inf, 20))
REFUND_WINDOW_HOURS = 2


@dataclass(frozen=True)
class Model:
    fields: dict            # Eingabe → +1, wenn mehr davon dem Vorhaben nützt, sonst -1
    required: tuple
    observed: tuple         # für GO als beobachtet zu belegen
    gate_inputs: tuple      # davon hängt das Veto aus der Rechnung ab
    run: Callable
    defaults: dict = dc_field(default_factory=dict)
    config: tuple = ()      # Zeiträume: keine Beträge, die ein Fakt nennen muss
    percent: tuple = ()     # 0 bis 100
    at_least_one: tuple = ()
    positive: tuple = ()

    @property
    def amounts(self) -> tuple:
        return tuple(f for f in self.fields if f not in self.config)


def _money(x):
    return None if x is None else round(x, 2)


def _ratio(a, b):
    return None if not b else a / b


def _known(v: dict, *names) -> bool:
    return all(v[n] is not None for n in names)


# ---- general ---------------------------------------------------------------

def _scenario(value_m, cost_m, upfront, horizon, rate_m, hours) -> dict:
    contribution = value_m - cost_m
    net = contribution * horizon - upfront
    npv = sum(contribution / (1 + rate_m) ** t for t in range(1, horizon + 1)) - upfront
    breakeven = None
    if contribution > 0:
        breakeven = next((t for t in range(1, horizon + 1) if contribution * t >= upfront), None)
    return {"contribution_m": round(contribution, 2), "net_total": round(net, 2), "npv": round(npv, 2),
            "breakeven_month": breakeven, "return_per_hour": round(net / hours, 2) if hours else None}


def _general(v: dict, f: dict, out: dict) -> None:
    rate = v["discount_rate_y"] if v["discount_rate_y"] is not None else DEFAULT_RATE_Y
    if rate < DEFAULT_RATE_Y:
        raise common.InputError(f"params.json: discount_rate_y darf nicht unter {DEFAULT_RATE_Y} liegen")
    out["assumptions"]["discount_rate_y"] = rate
    out["note"] += f"; Zins {rate * 100:g} % je Jahr"
    out["columns"] = [["contribution_m", f"Beitrag je Monat ({out['currency']})"], ["net_total", "Netto gesamt"],
                      ["npv", "Barwert"], ["breakeven_month", "Break-even-Monat"], ["return_per_hour", "Je Stunde"]]
    value, cost = v["expected_value_m"], v["recurring_cost_m"]
    if _known(v, "expected_value_m", "recurring_cost_m") and value * f["bear"]["value"] <= cost * f["bear"]["cost"]:
        out["flags"].append("negative_bear_contribution")
        out["vetoes"].append("Monatsbeitrag im Bear-Case ist nicht positiv.")
    if out["missing"]:
        return
    horizon = v["horizon_months"]
    hours = None
    if v["hours_upfront"] is not None or v["hours_per_month"] is not None:
        hours = (v["hours_upfront"] or 0) + (v["hours_per_month"] or 0) * horizon
    rate_m = (1 + rate) ** (1 / 12) - 1
    for name, k in f.items():
        out["scenarios"][name] = _scenario(value * k["value"], cost * k["cost"], v["upfront_cost"], horizon,
                                           rate_m, hours)
    base = out["scenarios"]["base"]
    if base["breakeven_month"] is None:
        out["flags"].append("payback_exceeds_horizon")
        out["caps"].append("Base-Case zahlt sich im Zeitraum nicht zurück")
    elif base["npv"] <= 0:
        out["caps"].append("Barwert im Base-Case nicht positiv")


# ---- Fixkosten in saas und ai-native ----------------------------------------

def _fixed_costs(v: dict, f: dict, out: dict, unit: dict, at_most: float | None) -> None:
    """Gute Stückzahlen tragen noch kein Vorhaben: Kunden mal Beitrag gegen Fixkosten und
    Entwicklung, nach denselben Regeln wie in general. `unit` ist der Beitrag je Kunde und Monat,
    `at_most` seine Obergrenze im Bear-Fall: Decken selbst die die Fixkosten nicht, ist der Verlust
    sicher, auch wenn für den genauen Beitrag noch Größen fehlen."""
    out["assumptions"]["discount_rate_y"] = DEFAULT_RATE_Y
    out["columns"] += [["surplus_m", "Überschuss nach Fixkosten je Monat"],
                       ["breakeven_month", "Break-even-Monat"], ["npv", "Barwert"]]
    customers, fixed = v["customers"], v["fixed_cost_m"]
    bear = at_most if unit["bear"] is None else unit["bear"]
    if _known(v, "customers", "fixed_cost_m") and bear is not None and customers * bear <= fixed * f["bear"]["cost"]:
        out["flags"].append("bear_does_not_cover_fixed_costs")
        out["vetoes"].append("Im Bear-Case decken die Kunden die laufenden Fixkosten nicht.")
    if out["missing"]:
        return
    rate_m = (1 + DEFAULT_RATE_Y) ** (1 / 12) - 1
    for name, k in f.items():
        case = _scenario(customers * unit[name], fixed * k["cost"], v["upfront_cost"], v["horizon_months"],
                         rate_m, None)
        out["scenarios"][name].update(surplus_m=case["contribution_m"], breakeven_month=case["breakeven_month"],
                                      npv=case["npv"])
    base = out["scenarios"]["base"]
    if base["breakeven_month"] is None:
        out["flags"].append("payback_exceeds_horizon")
        out["caps"].append("Base-Case zahlt die Entwicklung im Zeitraum nicht zurück")
    elif base["npv"] <= 0:
        out["caps"].append("Barwert im Base-Case nicht positiv")


# ---- saas ------------------------------------------------------------------

def _saas_case(v: dict, k: dict) -> dict:
    """Jede Kennzahl, sobald ihre eigenen Größen da sind."""
    out = {"contribution_m": None, "payback_months": None, "ltv": None, "ltv_cac": None, "cac": None,
           "unit": None}
    if v["cac"] is not None:
        out["cac"] = v["cac"] * k["cost"]
    if _known(v, "acv", "gross_margin_pct"):
        contribution = v["acv"] * k["value"] / 12 * v["gross_margin_pct"] / 100
        out["contribution_m"] = contribution
        if out["cac"] is not None:
            out["payback_months"] = out["cac"] / contribution if contribution else math.inf
        if v["monthly_churn_pct"] is not None:
            churn = v["monthly_churn_pct"]
            # Erst deckeln, dann kürzen: Sonst wirkt der Bear-Fall bei kleinem Churn gar nicht.
            capped = min(100 / churn, LTV_CAP_MONTHS) if churn else LTV_CAP_MONTHS
            lifetime = min(capped / k["cost"], LTV_CAP_MONTHS)
            if out["cac"] is not None:
                out["unit"] = contribution - min(churn * k["cost"], 100) / 100 * out["cac"]
            out["ltv"] = contribution * lifetime
            out["ltv_cac"] = _ratio(out["ltv"], out["cac"])
    return out


def _saas(v: dict, f: dict, out: dict) -> None:
    out["assumptions"].update(gm_min_pct=SAAS_GM_MIN, payback_max_months=SAAS_PAYBACK_MAX,
                              ltv_cac_min=SAAS_LTV_CAC_MIN, ltv_cap_months=LTV_CAP_MONTHS)
    out["columns"] = [["contribution_m", f"Deckungsbeitrag je Kunde und Monat ({out['currency']})"],
                      ["payback_months", "Payback in Monaten"], ["ltv", "Kundenwert (LTV)"], ["ltv_cac", "LTV:CAC"]]
    base = _saas_case(v, f["base"])
    gm = v["gross_margin_pct"]
    if gm is not None and gm < SAAS_GM_MIN:
        out["flags"].append("gm_below_60_veto")
        out["vetoes"].append(f"Bruttomarge unter {SAAS_GM_MIN} %.")
    if base["payback_months"] is not None and base["payback_months"] > SAAS_PAYBACK_MAX:
        out["flags"].append("payback_over_24m_veto")
        out["vetoes"].append(f"CAC-Payback über {SAAS_PAYBACK_MAX} Monate.")
    if base["ltv_cac"] is not None and base["ltv_cac"] < SAAS_LTV_CAC_MIN:
        out["flags"].append("ltv_cac_below_2_veto")
        out["vetoes"].append(f"LTV:CAC unter {SAAS_LTV_CAC_MIN}.")
    for name, k in f.items() if not out["missing"] else ():
        case = _saas_case(v, k)
        payback = case["payback_months"]
        out["scenarios"][name] = {
            "contribution_m": _money(case["contribution_m"]),
            "payback_months": None if payback is None or math.isinf(payback) else round(payback, 1),
            "ltv": _money(case["ltv"]), "ltv_cac": _money(case["ltv_cac"])}
        if name == "bear" and case["ltv"] < case["cac"]:
            out["caps"].append("Bear-Case: ein Kunde bringt weniger ein, als er kostet")
    # Ohne Marge, Churn oder Kundenkosten bleibt höchstens der Umsatz je Kunde.
    bear = _saas_case(v, f["bear"])
    revenue = None if v["acv"] is None else v["acv"] * f["bear"]["value"] / 12
    _fixed_costs(v, f, out, {name: _saas_case(v, k)["unit"] for name, k in f.items()},
                 revenue if bear["contribution_m"] is None else bear["contribution_m"])


# ---- ai-native -------------------------------------------------------------

def _ai_case(v: dict, k: dict) -> dict:
    out = {"contribution_m": None, "gm_pct": None, "p95_gm_pct": None, "ier": None, "breakeven_tasks": None}
    if not _known(v, "price_m", "tokens_per_task", "price_per_mtok"):
        return out
    price = v["price_m"] * k["value"]
    per_task = v["tokens_per_task"] * v["agent_mult"] * v["price_per_mtok"] / 1e6 * k["cost"]
    infra = None if v["base_infra_m"] is None else v["base_infra_m"] * k["cost"]
    if infra is not None and per_task:
        out["breakeven_tasks"] = max(0, math.floor((price - infra) / per_task))
    if v["tasks_per_user_m"] is None:
        return out
    inference = v["tasks_per_user_m"] * per_task
    out["ier"] = _ratio(price, inference)
    if infra is None:
        return out
    out["contribution_m"] = price - infra - inference
    out["gm_pct"] = out["contribution_m"] / price * 100
    if v["p95_mult"] is not None:
        out["p95_gm_pct"] = (price - infra - inference * v["p95_mult"]) / price * 100
    return out


def _ai_native(v: dict, f: dict, out: dict) -> None:
    out["assumptions"].update(ier_min=IER_MIN, ier_healthy=IER_HEALTHY)
    out["columns"] = [["contribution_m", f"Beitrag je Nutzer und Monat ({out['currency']})"],
                      ["gm_pct", "Marge in %"], ["p95_gm_pct", "Marge beim P95-Nutzer in %"], ["ier", "IER"],
                      ["breakeven_tasks", "Aufgaben bis Break-even"]]
    base = _ai_case(v, f["base"])
    # Fehlende Infrastrukturkosten oder P95-Faktor machen einen sicheren Verlust nicht unsicher.
    floor = _ai_case({**v, "base_infra_m": v["base_infra_m"] or 0, "p95_mult": v["p95_mult"] or 1}, f["base"])
    if floor["p95_gm_pct"] is not None and floor["p95_gm_pct"] < 0:
        out["flags"].append("p95_negative_margin_veto")
        out["vetoes"].append("Negative Marge beim P95-Nutzer.")
    if base["ier"] is not None and base["ier"] < IER_MIN:
        out["flags"].append("ier_below_3_veto")
        out["vetoes"].append(f"IER unter {IER_MIN}.")
    elif base["ier"] is not None and base["ier"] < IER_HEALTHY:
        out["flags"].append("ier_below_5_warn")
    for name, k in f.items() if not out["missing"] else ():
        case = _ai_case(v, k)
        out["scenarios"][name] = {key: (value if key == "breakeven_tasks" else _money(value))
                                  for key, value in case.items()}
        if name == "bear" and case["contribution_m"] <= 0:
            out["caps"].append("Bear-Case: kein positiver Beitrag je Nutzer")
    most = None
    if v["price_m"] is not None:
        most = v["price_m"] * f["bear"]["value"] - (v["base_infra_m"] or 0) * f["bear"]["cost"]
    _fixed_costs(v, f, out, {name: _ai_case(v, k)["contribution_m"] for name, k in f.items()}, most)


# ---- internal-tool ---------------------------------------------------------

def _internal(v: dict, f: dict, out: dict) -> None:
    years = v["years"]
    out["note"] = ("Bear und Bull verändern nur Bau und Wartung (Kostenfaktor "
                   f"{f['bear']['cost']:g} und {f['bull']['cost']:g}); der Kaufpreis ist ein Angebot")
    out["columns"] = [["build_tco", f"Eigenbau über {years} Jahre ({out['currency']})"], ["buy_tco", "Kauf"],
                      ["saving", "Ersparnis durch Eigenbau"], ["crossover_year", "Crossover-Jahr"]]
    if out["missing"]:
        return
    growth = 1 + v["seat_growth_pct"] / 100
    bought = [v["saas_seat_yr"] * v["seats_y1"] * growth ** y for y in range(years)]
    for name, k in f.items():
        build = v["build_cost"] * k["cost"]
        upkeep = build * v["maint_rate_pct"] / 100
        build_tco, buy_tco = build + upkeep * years, v["buy_setup_cost"] + sum(bought)
        crossover = next((y for y in range(1, years + 1)
                          if build + upkeep * y <= v["buy_setup_cost"] + sum(bought[:y])), None)
        out["scenarios"][name] = {"build_tco": _money(build_tco), "buy_tco": _money(buy_tco),
                                  "saving": _money(buy_tco - build_tco), "crossover_year": crossover}
        if name == "base":
            if crossover is None:
                out["flags"].append("no_crossover_warn")
            if upkeep * years > 3 * build:
                out["flags"].append("maint_exceeds_3x_build")
    if out["scenarios"]["base"]["saving"] <= 0:
        out["caps"].append(f"Eigenbau über {years} Jahre nicht billiger als Kauf")
    elif out["scenarios"]["bear"]["saving"] <= 0:
        out["caps"].append(f"Bear-Case: Eigenbau über {years} Jahre nicht billiger als Kauf")


# ---- indie-game ------------------------------------------------------------

def _valve(net: float) -> float:
    share, rest = 0.0, net
    for width, percent in VALVE_TIERS:
        part = min(rest, width)
        share += part * percent / 100
        rest -= part
    return share


def _indie_case(v: dict, k: dict) -> dict:
    units = v["wishlists"] * k["value"] * v["w1_conv_pct"] / 100 * v["y1_mult"]
    gross = units * v["list_price"] * v["price_realisation_pct"] / 100
    net = gross / (1 + v["vat_pct"] / 100) * (1 - v["refund_rate_pct"] / 100)
    payout = net - _valve(net)
    developer = payout * (1 - v["us_share_pct"] / 100 * v["us_withholding_pct"] / 100)
    return {"units": round(units), "gross": _money(gross), "net_revenue": _money(net),
            "developer_net": _money(developer), "result": _money(developer - v["dev_budget"] * k["cost"])}


def _indie(v: dict, f: dict, out: dict) -> None:
    out["assumptions"].update(valve_share_pct=[p for _, p in VALVE_TIERS],
                              refund_window_hours=REFUND_WINDOW_HOURS)
    out["columns"] = [["units", "Verkäufe im ersten Jahr"], ["gross", f"Brutto ({out['currency']})"],
                      ["net_revenue", "Netto-Umsatz"], ["developer_net", "Beim Entwickler"],
                      ["result", "Nach Budget"]]
    playtime = v["median_playtime_hours"]
    if playtime is not None and playtime < REFUND_WINDOW_HOURS:
        out["flags"].append("refund_cliff_warn")
    bear = None
    if _known(v, "wishlists", "dev_budget", "list_price", "w1_conv_pct", "y1_mult"):
        best = {"price_realisation_pct": 100, "refund_rate_pct": 0, "vat_pct": 0}
        bear = _indie_case({**v, **{k: x for k, x in best.items() if v[k] is None}}, f["bear"])
    for name, k in f.items() if not out["missing"] else ():
        out["scenarios"][name] = _indie_case(v, k)
    if bear and bear["result"] < 0:
        out["flags"].append("bear_net_below_dev_budget")
        out["vetoes"].append("Bear-Netto deckt das Budget nicht.")


GENERAL_FIELDS = {"upfront_cost": -1, "recurring_cost_m": -1, "expected_value_m": 1, "horizon_months": 1}
FIXED_FIELDS = {"upfront_cost": -1, "fixed_cost_m": -1, "customers": 1, "horizon_months": 1}
SAAS_FIELDS = {"acv": 1, "cac": -1, "gross_margin_pct": 1, "monthly_churn_pct": -1, **FIXED_FIELDS}
AI_FIELDS = {"price_m": 1, "base_infra_m": -1, "tasks_per_user_m": -1, "tokens_per_task": -1,
             "price_per_mtok": -1, "p95_mult": -1, "agent_mult": -1, **FIXED_FIELDS}
INTERNAL_FIELDS = {"build_cost": -1, "maint_rate_pct": -1, "saas_seat_yr": 1, "seats_y1": 1,
                   "seat_growth_pct": 1, "buy_setup_cost": 1, "years": 0}  # 0: jede Änderung zählt
INDIE_FIELDS = {"wishlists": 1, "dev_budget": -1, "list_price": 1, "w1_conv_pct": 1, "y1_mult": 1,
                "price_realisation_pct": 1, "refund_rate_pct": -1, "vat_pct": -1, "us_share_pct": -1,
                "us_withholding_pct": -1, "median_playtime_hours": 1}
INDIE_OPTIONAL = ("us_share_pct", "us_withholding_pct", "median_playtime_hours")

MODELS = {
    "general": Model(GENERAL_FIELDS, tuple(GENERAL_FIELDS),
                     ("upfront_cost", "recurring_cost_m", "expected_value_m"),
                     ("recurring_cost_m", "expected_value_m"), _general, config=("horizon_months",)),
    "saas": Model(SAAS_FIELDS, tuple(k for k in SAAS_FIELDS if k != "horizon_months"),
                  tuple(k for k in SAAS_FIELDS if k != "horizon_months"),
                  tuple(k for k in SAAS_FIELDS if k != "horizon_months"), _saas,
                  defaults={"horizon_months": 36}, config=("horizon_months",),
                  percent=("gross_margin_pct", "monthly_churn_pct"), positive=("cac",)),
    "ai-native": Model(AI_FIELDS, tuple(k for k in AI_FIELDS if k not in ("agent_mult", "horizon_months")),
                       ("price_m", "tasks_per_user_m", "tokens_per_task", "price_per_mtok", "upfront_cost",
                        "fixed_cost_m", "customers"),
                       tuple(k for k in AI_FIELDS if k != "horizon_months"), _ai_native,
                       defaults={"agent_mult": 1, "horizon_months": 36}, config=("horizon_months",),
                       at_least_one=("p95_mult", "agent_mult"), positive=("price_m",)),
    "internal-tool": Model(INTERNAL_FIELDS, ("build_cost", "maint_rate_pct", "saas_seat_yr", "seats_y1"),
                           ("build_cost", "maint_rate_pct", "saas_seat_yr", "seats_y1"), (), _internal,
                           defaults={"years": 5, "seat_growth_pct": 0, "buy_setup_cost": 0},
                           config=("years",), positive=("maint_rate_pct",)),
    "indie-game": Model(INDIE_FIELDS, tuple(k for k in INDIE_FIELDS if k not in INDIE_OPTIONAL),
                        ("wishlists", "dev_budget"), tuple(INDIE_FIELDS), _indie,
                        defaults={"us_share_pct": 0, "us_withholding_pct": 0},
                        percent=("w1_conv_pct", "price_realisation_pct", "refund_rate_pct", "us_share_pct",
                                 "us_withholding_pct"),
                        at_least_one=("y1_mult",)),
}


def model_of(params: dict) -> tuple[str, Model]:
    name = params.get("submodel", "general")
    if name not in MODELS:
        raise common.InputError(f"params.json: Submodell {name!r} unbekannt; bekannt: {', '.join(MODELS)}")
    return name, MODELS[name]


def _amount(params: dict, key: str) -> float | None:
    value = params.get(key)
    if value is None:
        return None
    if not common.is_number(value) or value < 0:
        raise common.InputError(f"params.json: {key} muss eine Zahl ab 0 sein, ist {value!r}")
    return value


def _values(params: dict, model: Model) -> dict:
    """Alle Eingaben des Submodells, geprüft; fehlende bekommen die Vorgabe oder None."""
    values = {}
    for key in model.fields:
        value = _amount(params, key)
        values[key] = model.defaults.get(key) if value is None else value
    for key, value in values.items():
        if value is None:
            continue
        if key == "horizon_months" and (type(value) is not int or not 1 <= value <= MAX_HORIZON):
            raise common.InputError(f"params.json: horizon_months muss eine ganze Zahl von 1 bis {MAX_HORIZON} sein")
        if key == "years" and (type(value) is not int or not 1 <= value <= 10):
            raise common.InputError("params.json: years muss eine ganze Zahl von 1 bis 10 sein")
        if key in model.percent and value > 100:
            raise common.InputError(f"params.json: {key} ist eine Prozentzahl bis 100")
        if key == "gross_margin_pct" and 0 < value <= 1 or key == "monthly_churn_pct" and 0 < value < 0.05:
            raise common.InputError(f"params.json: {key} ist eine Prozentzahl, nicht ein Anteil")
        if key in model.at_least_one and value < 1:
            raise common.InputError(f"params.json: {key} muss mindestens 1 sein")
        if key in model.positive and value <= 0:
            raise common.InputError(f"params.json: {key} muss größer als 0 sein")
    return values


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
    # Ein milderer Bear-Case wäre der bequemste Weg am Veto vorbei.
    if factors["bear"]["value"] > DEFAULTS["bear"]["value"] or factors["bear"]["cost"] < DEFAULTS["bear"]["cost"]:
        raise common.InputError("params.json: der Bear-Case darf nur strenger werden als die Vorgabe")
    return factors


def compute(params: dict) -> dict:
    name, model = model_of(params)
    evidence = params.get("evidence") or {}
    if not isinstance(evidence, dict):
        raise common.InputError("params.json: evidence muss ein Objekt Feld → Fakt-ID sein")
    values = _values(params, model)
    values.update({k: _amount(params, k) for k in ("hours_upfront", "hours_per_month", "discount_rate_y")})
    factors = _factors(params)
    missing = sorted(k for k in model.required if values[k] is None)
    result = {"submodel": name, "currency": str(params.get("currency") or "EUR"),
              "assumptions": dict(factors), "missing": missing,
              "assumed": sorted(k for k in model.amounts if params.get(k) is not None and not evidence.get(k)),
              "status": "data_gap" if missing else "ok", "scenarios": {}, "columns": [], "flags": [],
              "vetoes": [], "caps": [],
              "note": "Faktoren Nutzen/Kosten: " + ", ".join(
                  f"{n} {k['value']:g}/{k['cost']:g}" for n, k in factors.items())}
    model.run(values, factors, result)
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
