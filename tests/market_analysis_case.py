"""Ein kleiner, in sich stimmiger Fall für die market-analysis-Tests."""
import datetime
import json

TODAY = datetime.date(2026, 1, 15)


def dossier(**over):
    base = {
        "slug": "fall", "mode": "general", "research": "offline",
        "subject": "Ein Werkzeug für die Terminplanung kleiner Werkstätten.",
        "facts": [
            {"id": "E1", "kind": "observed", "source": "Angebot", "supports": ["D4", "D5"], "text": "Die Entwicklung kostet 1000 EUR, der Betrieb 100 EUR je Monat."},
            {"id": "E2", "kind": "observed", "source": "Rechnung", "supports": ["D1", "D3"], "text": "Vier Werkstätten zahlen je 100 EUR im Monat, zusammen 400 EUR."},
            {"id": "E3", "kind": "claim", "text": "Der Gründer erwartet 30 % Wachstum.", "question": "Woran ließe sich das Wachstum messen?"},
            {"id": "E4", "kind": "assumption", "text": "Es gibt keinen direkten Wettbewerber in der Region."},
            {"id": "E5", "kind": "observed", "source": "Notizen", "supports": ["D2", "D6"], "text": "Zwei Werkstätten pflegen Termine heute auf Papier."},
        ],
    }
    base.update(over)
    return base


def audit():
    dim = lambda anchor, ev: {"anchor": anchor, "evidence": ev, "reason": "Begründung."}
    return {
        "dimensions": {"D1": dim(75, ["E2"]), "D2": dim(75, ["E5"]), "D3": dim(75, ["E2"]),
                       "D4": dim(75, ["E1"]), "D5": dim(75, ["E1"]), "D6": dim(75, ["E5"])},
        "vetoes": [],
        "reference_class": {"name": "Branchensoftware für Handwerksbetriebe", "base_rate": None, "source": None},
    }


def redteam():
    kill = lambda metric, threshold, action, cause: {"metric": metric, "threshold": threshold,
                                                     "by": "2099-06-01", "action": action, "cause": cause}
    return {
        "ach": [{"evidence": "E2", "H1": "C", "H2": "I", "H3": "I"},
                {"evidence": "E5", "H1": "C", "H2": "C", "H3": "I"}],
        "premortem": [{"cause": "Keine neuen Kunden."}, {"cause": "Kunden kündigen."}, {"cause": "Zu viel Support."}],
        "kill_criteria": [kill("zahlende Werkstätten", "weniger als 8", "abbrechen", 1),
                          kill("Kündigungen", "mehr als 2", "Angebot ändern", 2),
                          kill("Supportstunden je Monat", "über 20", "Umfang kürzen", 3)],
    }


def econ_params(**over):
    base = {"submodel": "general", "horizon_months": 12, "upfront_cost": 1000,
            "recurring_cost_m": 100, "expected_value_m": 400,
            "evidence": {"upfront_cost": "E1", "recurring_cost_m": "E1", "expected_value_m": "E2"}}
    base.update(over)
    return base


def write_case(folder, d=None, a=None, r=None, p=None):
    files = (("dossier", d or dossier()), ("review-audit", a or audit()),
             ("review-redteam", r or redteam()), ("params", p or econ_params()))
    for name, data in files:
        (folder / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
