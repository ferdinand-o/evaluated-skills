"""Rangfolge mehrerer geprüfter Konzepte aus Paarvergleichen. Tier 1: nur Stdlib.

Aufruf: rank_concepts.py gate <ordner>       compare.json → gate.json
        rank_concepts.py schedule <ordner>   [--rounds n] Turnier und Match-Dateien für die Richter
        rank_concepts.py aggregate <ordner>  judgement-*.json → ranking.json, ranking.md
<ordner> ist docs/market-analysis/vergleich-<name>/; die Konzepte liegen daneben. Der Vergleich
liest ihre Wertungen und ändert nichts an ihnen.
Exit 0 fertig, 1 Befund (nichts geschrieben), 3 Eingabe unbrauchbar.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
import re
import sys
from pathlib import Path

import ma_common as common
import ma_dossier
import score_assessment as score

LAMBDA = 0.1
FULL_ROUND_UP_TO = 6
MAX_ROUNDS = 5
INTERVAL_FROM = 3
BOOTSTRAP, SEED = 500, 0
FAILED = ("NO-GO", "RE-ARCHITECT")
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
COMMAND = "python scripts/rank_concepts.py"
LEDGER = "pair-judgements.json"


def _age(fact: dict) -> tuple[int, str]:
    """Die ID-Nummer sagt, was früher da war; die Folge in der Akte ist beliebig."""
    return int(re.sub(r"\D", "", fact["id"]) or 0), fact["id"]


def _evidence(facts: list) -> list[str]:
    """Beobachtete Fakten, auch ungünstige. Wer einen früheren wörtlich wiederholt, verlängert
    oder kürzt, zählt nicht."""
    kept: list[str] = []
    for fact in sorted(facts, key=_age):
        text = f" {ma_dossier.normalized(fact['text'])} "
        if fact["kind"] == "observed" and not any(text in other or other in text for other in kept):
            kept.append(text)
    return sorted(t.strip() for t in kept)


def concept(base: Path, slug: str) -> tuple[dict, list[str]]:
    """Stand eines Konzepts, aus seinen Eingaben nachgerechnet."""
    folder = base / slug
    if not (folder / "scores.json").is_file():
        return {}, [f"{slug}: keine scores.json; das Konzept zuerst einzeln prüfen"]
    scores = common.load_json(folder / "scores.json")
    result, _, findings = score.recompute(folder, scores)
    if findings or any(scores.get(k) != result[k] for k in ("verdict", "total", "vetoes", "facts", "mode")):
        return {}, [f"{slug}: scores.json passt nicht zu den Eingaben; erst score laufen lassen"]
    dossier = common.load_json(folder / "dossier.json")
    facts = list(ma_dossier.facts_by_id(dossier).values())
    reasons = [f"Veto {v['id']}" for v in result["vetoes"]] or [f"{result['total']} Punkte"]
    return {"slug": slug, "mode": result["mode"], "verdict": result["verdict"], "total": result["total"],
            "reason": ", ".join(reasons), "subject": str(dossier.get("subject", "")),
            "facts": [{k: f.get(k, "") for k in ("id", "kind", "source", "text")} for f in facts],
            "observed": _evidence(dossier["facts"])}, []


def gate(folder: Path) -> tuple[list[dict], list[dict], list[str]]:
    """Überlebende (beste Punktzahl zuerst), Ausgeschlossene, Befunde."""
    slugs = common.load_json(folder / "compare.json").get("concepts")
    if (not isinstance(slugs, list) or len(slugs) < 2
            or not all(isinstance(s, str) and SLUG.fullmatch(s) for s in slugs) or len(set(slugs)) != len(slugs)):
        raise common.InputError("compare.json: concepts braucht mindestens zwei verschiedene Ordnernamen")
    concepts, findings = [], []
    for slug in sorted(slugs):
        state, found = concept(folder.resolve().parent, slug)
        findings += found
        if state:
            concepts.append(state)
    concepts.sort(key=lambda c: (-c["total"], c["slug"]))
    return ([c for c in concepts if c["verdict"] not in FAILED],
            [c for c in concepts if c["verdict"] in FAILED], findings)


def _digest(data) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def fingerprint(*concepts: dict) -> str:
    """Kennung eines Paars: nur, was die Richter als Beleg sehen. Punkte, Verdikt oder eine neue
    Behauptung würfeln nichts neu."""
    return _digest([[c["slug"], c["observed"]] for c in sorted(concepts, key=lambda c: c["slug"])])


def state_of(concepts: list, skipped: list) -> str:
    """Alles, was ranking.md zeigt; nur dann ist sie „unverändert“."""
    return _digest([[[c["slug"], c["verdict"], c["total"], c["observed"]]
                     for c in sorted(concepts, key=lambda c: c["slug"])], skipped])


def ring(n: int) -> list[tuple[int, int]]:
    """Positionen in der Folge nach Punktzahl."""
    if n < 2:
        return []
    if n <= FULL_ROUND_UP_TO:
        return list(itertools.combinations(range(n), 2))
    return sorted({tuple(sorted((i, (i + step) % n))) for i in range(n) for step in (1, 2)})


def tiers(survivors: list) -> list[list[dict]]:
    """Je Verdikt eine Gruppe, die bessere zuerst. Verglichen wird nur innerhalb."""
    out = [[c for c in survivors if c["verdict"] == verdict] for verdict in ("GO", "VALIDATE-FIRST")]
    return [tier for tier in out if tier]


def pairings(survivors: list) -> dict[str, tuple[dict, dict]]:
    """Kennung des Paars → die beiden Konzepte, in Slug-Folge."""
    out = {}
    for tier in tiers(survivors):
        for i, j in ring(len(tier)):
            first, second = sorted((tier[i], tier[j]), key=lambda c: c["slug"])
            out[fingerprint(first, second)] = (first, second)
    return out


def _slugs(open_pairs: dict) -> dict:
    """Kennung → Namen; so steht das Turnier in tournament.json."""
    return {key: [c["slug"] for c in pair] for key, pair in open_pairs.items()}


def _labels(tid: str, pairs: dict) -> dict:
    """Konzeptname → K-Nummer, in zufälliger, aber fester Folge."""
    slugs = sorted({slug for pair in pairs.values() for slug in pair})
    random.Random(f"{tid}-labels").shuffle(slugs)
    return {slug: f"K{i}" for i, slug in enumerate(slugs, 1)}


def sides(tid: str, pairs: dict, number: int) -> list[dict]:
    """Die Matches eines Richters. Ungerade und gerade Nummern sehen jedes Paar gespiegelt."""
    label = _labels(tid, pairs)
    out = []
    for index, (_, pair) in enumerate(sorted(pairs.items())):
        first, second = pair if (index + number) % 2 else pair[::-1]
        out.append({"id": f"m{index + 1}", "A": label[first], "B": label[second]})
    random.Random(f"{tid}-{number}").shuffle(out)
    return out


def matches(tid: str, open_pairs: dict, number: int) -> dict:
    pairs = _slugs(open_pairs)
    label = _labels(tid, pairs)
    cards = {}
    for pair in open_pairs.values():
        for c in pair:
            key = label[c["slug"]]
            cards[key] = {"subject": c["subject"], "facts": [{**f, "id": f"{key}:{f['id']}"} for f in c["facts"]]}
    return {"tournament": tid, "judge": number, "cards": dict(sorted(cards.items())),
            "matches": sides(tid, pairs, number)}


def fit(n: int, outcomes: list[tuple[int, int, float]], lam: float = LAMBDA) -> tuple[list[float], float]:
    """Davidson-Bradley-Terry mit L2. outcomes: (i, j, Ergebnis für i: 1, 0.5 oder 0).

    θ und γ = log ν gehen linear in die Log-Gewichte ein, die Zielfunktion ist also streng konkav;
    Gradientenaufstieg mit Schritt 1/(Anzahl + λ) kommt an.
    """
    counts: dict[tuple[int, int], list[int]] = {}
    for i, j, result in outcomes:
        counts.setdefault((i, j), [0, 0, 0])[{1.0: 0, 0.5: 1, 0.0: 2}[result]] += 1
    theta, gamma = [0.0] * n, 0.0
    step = 1 / (len(outcomes) + lam)
    for _ in range(20000):
        grad, grad_gamma = [-lam * t for t in theta], -lam * gamma
        for (i, j), (wins, ties, losses) in counts.items():
            logs = (theta[i], gamma + (theta[i] + theta[j]) / 2, theta[j])
            top = max(logs)
            weights = [math.exp(x - top) for x in logs]
            p_i, p_tie, p_j = (w / sum(weights) for w in weights)
            total = wins + ties + losses
            grad[i] += wins + ties / 2 - total * (p_i + p_tie / 2)
            grad[j] += losses + ties / 2 - total * (p_j + p_tie / 2)
            grad_gamma += ties - total * p_tie
        theta = [t + step * g for t, g in zip(theta, grad)]
        gamma += step * grad_gamma
        if max(map(abs, grad + [grad_gamma])) < 1e-7:
            break
    return theta, math.exp(gamma)


def intervals(n: int, by_pair: dict) -> list[tuple[float, float]] | None:
    """95-%-Streuung der Richterläufe je θ. Nur ab drei Runden und nur, wenn sie überhaupt streuen:
    Gleiche Urteile ergäben die Breite null und sähen wie Gewissheit aus."""
    if any(len(r) < INTERVAL_FROM for r in by_pair.values()) or all(len(set(r)) == 1 for r in by_pair.values()):
        return None
    rng = random.Random(SEED)
    samples = [[] for _ in range(n)]
    for _ in range(BOOTSTRAP):
        drawn = [(i, j, r) for (i, j), results in by_pair.items() for r in rng.choices(results, k=len(results))]
        for i, value in enumerate(fit(n, drawn)[0]):
            samples[i].append(value)
    cut = round(0.025 * BOOTSTRAP)
    return [(sorted(s)[cut], sorted(s)[-cut - 1]) for s in samples]


def judgements(folder: Path, tid: str, pairs: dict, rounds: int) -> tuple[dict, list[str]]:
    """Je Paar die Ergebnisse (für das erste Konzept) und die Zahl gekippter Urteile."""
    slugs = {label: slug for slug, label in _labels(tid, pairs).items()}
    keys = {frozenset(pair): key for key, pair in pairs.items()}
    out = {key: {"slugs": list(pair), "results": [], "flips": 0} for key, pair in pairs.items()}
    findings = []
    for round_number in range(rounds):
        seen: dict[str, list] = {}
        for number in (2 * round_number + 1, 2 * round_number + 2):
            name = f"judgement-{tid}-{number}.json"
            if not (folder / name).is_file():
                findings.append(f"{name} fehlt")
                continue
            try:
                data = common.load_json(folder / name)
            except common.InputError as exc:
                findings.append(str(exc))
                continue
            given = data.get("judgements")
            if data.get("tournament") != tid or not isinstance(given, list):
                findings.append(f"{name}: gehört nicht zu Turnier {tid} oder ohne judgements")
                continue
            expected = {m["id"]: m for m in sides(tid, pairs, number)}
            if (not all(isinstance(g, dict) for g in given)
                    or sorted(str(g.get("match")) for g in given) != sorted(expected)):
                findings.append(f"{name}: jedes Match genau einmal, nämlich {', '.join(sorted(expected))}")
                continue
            for entry in given:
                match = expected[entry["match"]]
                reason = entry.get("reason")
                if entry.get("winner") not in ("A", "B", "tie") or not isinstance(reason, str) or not reason.strip():
                    findings.append(f"{name}: {entry['match']} braucht winner A, B oder tie und eine Begründung")
                    continue
                winner = None if entry["winner"] == "tie" else slugs[match[entry["winner"]]]
                seen.setdefault(keys[frozenset((slugs[match["A"]], slugs[match["B"]]))], []).append(winner)
        for key, answers in seen.items():
            if len(answers) != 2:
                continue
            first, second = answers
            result = 0.5
            if first == second and first is not None:
                result = 1.0 if first == out[key]["slugs"][0] else 0.0
            elif first != second:
                out[key]["flips"] += 1
            out[key]["results"].append(result)
    return out, findings


def _answered(folder: Path, tid: str) -> bool:
    return any(folder.glob(f"judgement-{tid}-*.json"))


def harvest(base: Path, ledger: dict) -> tuple[dict, list]:
    """Abgegebene Urteile aller Vergleichsordner gehören ins Buch, auch ohne `aggregate`: Sonst
    würfelt ein neuer Ordner oder ein ergänztes Konzept sie neu. Zurück: Buch und halbfertige
    Turniere als (Ordnername, Kennungen der Paare, Befunde)."""
    ledger, unfinished = dict(ledger), []
    for path in sorted(base.glob("vergleich-*/tournament.json")):
        data = common.load_json(path)
        tid, pairs, rounds = data.get("tournament"), data.get("pairs"), data.get("rounds")
        if not pairs or set(pairs) <= set(ledger) or not _answered(path.parent, tid):
            continue
        judged, findings = judgements(path.parent, tid, pairs, rounds)
        if findings:
            unfinished.append((path.parent.name, set(pairs) - set(ledger), findings))
        else:
            ledger = {**judged, **ledger}
    return ledger, unfinished


def rank(tier: list, judged: dict) -> tuple[list[dict], dict, float | None]:
    """Zeilen eines Verdikts, dazu die Ergebnisse je Indexpaar."""
    index = {c["slug"]: i for i, c in enumerate(tier)}
    by_pair = {(index[e["slugs"][0]], index[e["slugs"][1]]): e["results"]
               for e in judged.values() if e["slugs"][0] in index and e["slugs"][1] in index}
    theta, nu, bounds = [None] * len(tier), None, None
    if len(tier) > 1:
        theta, nu = fit(len(tier), [(i, j, r) for (i, j), results in by_pair.items() for r in results])
        theta = [round(x, 4) for x in theta]
        bounds = intervals(len(tier), by_pair)
    order = sorted(range(len(tier)), key=lambda i: (-(theta[i] or 0), tier[i]["slug"]))
    rows = [{"rank": 0, **{k: tier[i][k] for k in ("slug", "mode", "verdict", "total")}, "theta": theta[i],
             "interval": [round(x, 4) for x in bounds[i]] if bounds else None} for i in order]
    return rows, {(tier[i]["slug"], tier[j]["slug"]): r for (i, j), r in by_pair.items()}, nu


def _escalation(rows: list, duels: dict) -> list[str]:
    if len(rows) < 2 or rows[0]["verdict"] != rows[1]["verdict"]:
        return []
    first, second = rows[0], rows[1]
    if second["rank"] == first["rank"]:
        return ["An der Spitze liegen Konzepte gleichauf."]
    duel = duels.get((first["slug"], second["slug"]))
    if duel is None:
        duel = [1 - r for r in duels.get((second["slug"], first["slug"]), [])]
    if not duel or any(r != 1.0 for r in duel):
        return ["Platz 1 hat den direkten Vergleich mit Platz 2 nicht einhellig gewonnen."]
    if first["interval"] and second["interval"][1] >= first["interval"][0]:
        return ["Die Intervalle der beiden vordersten überlappen."]
    return []


def markdown(ranking: dict) -> str:
    lines = ["<!-- skill: market-analysis | schema: 1 | generated: python scripts/rank_concepts.py aggregate -->",
             "# Rangfolge", "",
             "Die Rangfolge ist relativ. Sie ordnet erst nach Verdikt, dann nach den Paarvergleichen. Verdikt und "
             "Punkte stammen aus der Einzelprüfung und ändern sich durch den Vergleich nicht.", ""]
    if ranking["ranking"]:
        lines += ["| Rang | Konzept | Verdikt | Punkte | θ | 95-%-Intervall |", "| --- | --- | --- | --- | --- | --- |"]
        for row in ranking["ranking"]:
            bounds = row["interval"]
            span = f"{bounds[0]:+.2f} bis {bounds[1]:+.2f}" if bounds else "kein Intervall"
            theta = "–" if row["theta"] is None else f"{row['theta']:+.2f}"
            lines.append(f"| {row['rank']} | {row['slug']} | {row['verdict']} | {row['total']} | {theta} | {span} |")
    else:
        lines.append("Kein Konzept besteht das Gate.")
    for title, key in (("Ausgeschlossen", "excluded"), ("Geprüft, aber nicht verglichen", "left_out")):
        if ranking[key]:
            lines += ["", f"## {title}", ""]
            lines += [f"- {c['slug']}: {c['verdict']} ({c['reason']})" for c in ranking[key]]
    lines += ["", "## Hinweise", ""]
    if ranking["escalate"]:
        lines.append(f"- **Entscheidung beim Menschen:** {' '.join(ranking['escalate'])}")
    lines += [f"- {note}" for note in ranking["notes"]]
    return "\n".join(lines) + "\n"


def left_out(base: Path, compared: set) -> list[dict]:
    """Wer ein stärkeres Konzept weglässt, soll das in der Rangfolge sehen."""
    out = []
    for path in sorted(base.glob("*/scores.json")):
        if path.parent.name not in compared:
            scores = common.load_json(path)
            out.append({"slug": path.parent.name, "verdict": str(scores.get("verdict")),
                        "reason": f"{scores.get('total')} Punkte"})
    return out


def ranking_of(survivors: list, excluded: list, judged: dict, skipped: list, state: str) -> dict:
    rows, duels, notes, spread = [], {}, [], []
    for tier in tiers(survivors):
        tier_rows, tier_duels, nu = rank(tier, judged)
        for position, row in enumerate(tier_rows, len(rows) + 1):
            above = rows[-1] if rows else None
            tied = (above and above["verdict"] == row["verdict"] and row["theta"] is not None
                    and abs(above["theta"] - row["theta"]) < 1e-3)
            row["rank"] = above["rank"] if tied else position
            rows.append(row)
        duels.update(tier_duels)
        spread.append(nu)
        if len(tier) > FULL_ROUND_UP_TO:
            notes.append("Nicht jedes Paar wurde verglichen (schlanke Paarungsfolge).")
    totals = {c["slug"]: c["total"] for c in survivors}
    results = [(a, b, r) for (a, b), rs in duels.items() for r in rs]
    if results:
        rounds = sorted({len(rs) for rs in duels.values()})
        flips = sum(e["flips"] for e in judged.values())
        against = sum(1 for a, b, r in results
                      if (r == 0.0 and totals[a] > totals[b]) or (r == 1.0 and totals[b] > totals[a]))
        notes += [f"{len(duels)} Paare, Runden je Paar: {', '.join(map(str, rounds))}.",
                  f"Beim Tausch der Reihenfolge gekippt: {flips} von {len(results)} Paarurteilen.",
                  f"Sieg gegen ein Konzept mit höherer Punktzahl: {against} von {len(results)}.",
                  "Die Richter sind Läufe desselben Modells, keine unabhängige Stichprobe."]
        if rounds[0] < INTERVAL_FROM:
            notes.append("Unter drei Runden ist die Streuung der Richter ungemessen.")
    else:
        notes.append("Kein Paarvergleich nötig: kein Verdikt teilen sich zwei Konzepte.")
    modes = sorted({c["mode"] for c in survivors})
    if len(modes) > 1:
        notes.append(f"Gemischte Modi ({', '.join(modes)}): Die Punktzahlen messen Verschiedenes.")
    return {"state": state, "nu": [None if x is None else round(x, 4) for x in spread], "ranking": rows,
            "excluded": [{k: c[k] for k in ("slug", "verdict", "total", "reason")} for c in excluded],
            "left_out": skipped, "escalate": _escalation(rows, duels), "notes": notes}


def _load(path: Path) -> dict:
    return common.load_json(path) if path.exists() else {}


def _main(argv=None) -> int:
    parser = common.Parser(prog="rank_concepts.py", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("gate", "schedule", "aggregate"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args(argv)
    if not args.folder.resolve().name.startswith("vergleich-"):
        raise common.InputError("Der Vergleichsordner heißt docs/market-analysis/vergleich-<name>/")
    if not 1 <= args.rounds <= MAX_ROUNDS:
        raise common.InputError(f"--rounds von 1 bis {MAX_ROUNDS}")
    survivors, excluded, findings = gate(args.folder)
    if findings:
        print("Kein Vergleich:", *findings, sep="\n- ")
        return common.EXIT_FAIL
    folder, base = args.folder, args.folder.resolve().parent

    if args.command == "gate":
        common.write_json(folder / "gate.json",
                          {"survivors": [c["slug"] for c in survivors],
                           "excluded": [{k: c[k] for k in ("slug", "verdict", "reason")} for c in excluded]},
                          f"{COMMAND} gate")
        print(f"gate.json: {len(survivors)} im Turnier, {len(excluded)} ausgeschlossen")
        return common.EXIT_PASS

    stored = _load(base / LEDGER).get("pairs", {})
    ledger, unfinished = harvest(base, stored)
    if ledger != stored:
        common.write_json(base / LEDGER, {"pairs": ledger}, f"{COMMAND} {args.command}")
    wanted = pairings(survivors)
    open_pairs = {key: pair for key, pair in wanted.items() if key not in ledger}
    blocking = [(name, found) for name, keys, found in unfinished if keys & set(open_pairs)]
    compared = {c["slug"] for c in survivors + excluded}
    skipped = left_out(base, compared)
    state = state_of(survivors + excluded, skipped)
    written = _load(folder / "ranking.json").get("state")

    if blocking and (args.command == "aggregate" or any(name != folder.resolve().name for name, _ in blocking)):
        print("Begonnene Urteile zuerst vervollständigen; ranking.json bleibt unverändert:")
        for name, found in blocking:
            print(*(f"- {name}/{finding}" for finding in found), sep="\n")
        return common.EXIT_FAIL

    if args.command == "schedule":
        if not open_pairs:
            if written == state:
                print("Rangfolge unverändert: keine neue Evidenz. ranking.md gilt.")
            else:
                print("Keine Richter nötig: Alle Paare sind beurteilt. aggregate schreibt die Rangfolge.")
            return common.EXIT_PASS
        tid = hashlib.sha256(" ".join(sorted(open_pairs)).encode()).hexdigest()[:10]
        previous = _load(folder / "tournament.json")
        pending = next((found for name, _, found in unfinished if name == folder.resolve().name), [])
        if pending and previous.get("tournament") != tid:
            # Ein neues Turnier überschriebe tournament.json und damit die abgegebenen Urteile.
            print("Begonnene Urteile zuerst vervollständigen; tournament.json bleibt:", *pending, sep="\n- ")
            return common.EXIT_FAIL
        started = previous.get("rounds", 0) if previous.get("tournament") == tid else 0
        rounds = max(started, args.rounds)
        if started and rounds > started and _answered(folder, tid):
            print(f"Es liegen schon Urteile vor: Die Rundenzahl bleibt {started}.")
            rounds = started
        common.write_json(folder / "tournament.json",
                          {"tournament": tid, "rounds": rounds, "pairs": _slugs(open_pairs)}, f"{COMMAND} schedule")
        for number in range(1, 2 * rounds + 1):
            if not (folder / f"judgement-{tid}-{number}.json").exists():
                common.write_json(folder / f"matches-{tid}-{number}.json", matches(tid, open_pairs, number),
                                  f"{COMMAND} schedule")
                print(f"matches-{tid}-{number}.json → judgement-{tid}-{number}.json")
        broken = [finding for finding in pending if not finding.endswith(" fehlt")]
        if broken:
            print("Unbrauchbare Urteile an denselben Richter zurück:", *broken, sep="\n- ")
            return common.EXIT_FAIL
        return common.EXIT_PASS

    if open_pairs:
        print("Für diese Paare gibt es noch keine Urteile; erst schedule und die Richter laufen lassen.")
        return common.EXIT_FAIL
    ranking = ranking_of(survivors, excluded, {k: ledger[k] for k in wanted}, skipped, state)
    common.write_json(folder / "ranking.json", ranking, f"{COMMAND} aggregate")
    (folder / "ranking.md").write_text(markdown(ranking), encoding="utf-8")
    print((folder / "ranking.md").read_text(encoding="utf-8"))
    return common.EXIT_PASS


def main(argv=None) -> int:
    return common.run(_main, argv)


if __name__ == "__main__":
    sys.exit(main())
