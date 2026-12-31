#!/usr/bin/env python3
"""Balance arithmetic for game designs (stdlib only, offline). Prints one JSON object.

  balance.py ttk  --hp 100 --damage 12 --rate 5 [--mag 6 --reload 1.5] [--target-min 1.5 --target-max 2.5]
  balance.py dps  --damage 12 --rate 5 [--mag 6 --reload 1.5] [--crit-chance 0.2 --crit-mult 2] [--target-min ..]
  balance.py pity --chance 0.02 --pity 50 [--target-max 40]
  balance.py dominance  FILE   {"band": 0.15, "options": {"axe": {"states": {"early": 10, "mid": 14, "late": 20}, "pick_rate": 0.3}}}
  balance.py economy    FILE   {"resources": {"gold": {"sources": {"quest": 100}, "sinks": {"shop": 80}, "sink_ratio": [0.7, 0.9]}},
                                "conversions": {"smelt": {"in": {"ore": 2}, "out": {"bar": 1}}}}
  balance.py encounters FILE   {"encounters": [{"name": "gate", "intensity": 3, "teaches": "dodge", "needs": "dodge"}]}
  balance.py matchups   FILE   {"win_rates": {"rock": {"paper": 0.42}}}

FILE is a JSON file, or - for stdin. Rates are per second, chances and win rates are 0 to 1, source and sink
amounts are per hour.
Every check has its own verdict. The overall verdict is the first that applies: FAIL, NOT ASSESSED,
PASS_WITH_NOTES, PASS. A check without a target is NOT ASSESSED, never a pass.
Exit codes: 0 pass (with or without notes), 1 FAIL, 2 bad input, 3 NOT ASSESSED.
"""
import argparse
import json
import math
import sys
from fractions import Fraction  # exact, so 1.1 / 0.1 is 11 hits and 1 - 0.55 is 0.45

PASS, NOTES, MISSING, FAIL = "PASS", "PASS_WITH_NOTES", "NOT ASSESSED", "FAIL"
ORDER = [FAIL, MISSING, NOTES, PASS]

BEST_SHARE, PICK_SHARE = Fraction("0.8"), Fraction("0.75")
MIN_STATES = 3       # with one or two situations "best in 80 % of them" only means "best once or twice"
SPIKE, LULL = Fraction("2.5"), Fraction("0.7")
MIN_ENCOUNTERS = 4   # n fights cannot exceed n times their own average, so 2.5x needs room to happen
WATCH, PATCH = Fraction("0.05"), Fraction("0.10")


class BadInput(Exception):
    pass


def number(value, name, low=None, high=None, above=None):
    if isinstance(value, bool) or not isinstance(value, (int, Fraction)):
        raise BadInput(f"{name}: expected a number, got {value!r}")
    if above is not None and value <= above:
        raise BadInput(f"{name}: must be greater than {float(above):g}")
    if low is not None and value < low or high is not None and value > high:
        raise BadInput(f"{name}: must be between {low} and {'any size' if high is None else high}")
    return value


def table(value, name):
    if not isinstance(value, dict) or not value:
        raise BadInput(f"{name}: expected a non-empty object")
    return value


def check(name, verdict, detail, **facts):
    return {"check": name, "verdict": verdict, "detail": detail, **facts}


def in_target(name, value, low, high):
    """One value against an optional target range."""
    if low is None and high is None:
        return check(name, MISSING, "no target given: state the range this should land in")
    ok = (low is None or value >= low) and (high is None or value <= high)
    span = f"{'any' if low is None else f'{float(low):g}'} to {'any' if high is None else f'{float(high):g}'}"
    return check(name, PASS if ok else FAIL, f"{float(value):.4g} against a target of {span}")


# ------------------------------------------------------------------ single values
def ttk(a):
    """First hit at time 0; a reload is paid once per emptied magazine, never per shot."""
    hits = math.ceil(a.hp / a.damage)
    reloads = (hits - 1) // a.mag if a.mag else 0
    seconds = Fraction(hits - 1) / a.rate + reloads * a.reload
    return {"hits": hits, "reloads": reloads, "ttk_seconds": seconds}, [in_target("time to kill", seconds, a.target_min, a.target_max)]


def dps(a):
    """Sustained: a full magazine over the time to fire it and reload once."""
    base = a.mag * a.damage / (a.mag / a.rate + a.reload) if a.mag else a.damage * a.rate
    value = base * (1 + a.crit_chance * (a.crit_mult - 1))
    return {"dps": value}, [in_target("sustained dps", value, a.target_min, a.target_max)]


def pity(a):
    """The Nth pull is guaranteed when the first N-1 failed."""
    p, n = float(a.chance), a.pity
    expected = (1 - (1 - p) ** n) / p
    return ({"expected_pulls": expected, "chance_to_need_the_guarantee": (1 - p) ** (n - 1), "worst_case_pulls": n},
            [in_target("expected pulls", expected, a.target_min, a.target_max)])


# ------------------------------------------------------------------ tables
def dominance(d):
    """Is one option the answer everywhere? Percent bands, because 2 sigma cannot flag anything in 5 items or fewer."""
    options = table(d.get("options"), "options")
    if len(options) < 2:
        raise BadInput("options: need at least two")
    values = {n: {s: number(v, f"{n}.{s}") for s, v in table(o.get("states"), f"{n}.states").items()} for n, o in options.items()}
    states = list(next(iter(values.values())))
    if any(set(v) != set(states) for v in values.values()):
        raise BadInput("states: every option needs a value for the same states")
    checks, outliers = [], []
    band = d.get("band")
    if band is None:
        checks.append(check("spread", MISSING, "no band given: 0.15 (15 %) is a common start"))
    else:
        number(band, "band", above=0)
        for s in states:
            mean = Fraction(sum(v[s] for v in values.values())) / len(values)
            if mean == 0:
                raise BadInput(f"states.{s}: the average is 0, so a percentage says nothing")
            outliers += [{"option": n, "state": s, "against_average": v[s] / mean - 1} for n, v in values.items()
                         if abs(v[s] / mean - 1) > band]
        checks.append(check("spread", NOTES if outliers else PASS, f"{len(outliers)} value(s) further than {float(band):.0%} from the "
                            "average of their state", outliers=outliers))
    if len(states) < MIN_STATES:
        checks.append(check("best everywhere", MISSING, f"{len(states)} state(s) given, {MIN_STATES} needed"))
    else:
        share = {n: Fraction(sum(all(v[s] > o[s] for m, o in values.items() if m != n) for s in states), len(states))
                 for n, v in values.items()}
        top = [n for n, x in share.items() if x >= BEST_SHARE]
        checks.append(check("best everywhere", FAIL if top else PASS, f"{top[0]} is the best choice in {float(share[top[0]]):.0%} of states"
                            if top else "no option is best in 80 % of states or more", best_share=share))
    picks = {n: o.get("pick_rate") for n, o in options.items()}
    if any(p is None for p in picks.values()):
        checks.append(check("pick rate", MISSING, "no pick_rate for every option: it needs real play"))
    else:
        if abs(sum(number(p, f"{n}.pick_rate", 0, 1) for n, p in picks.items()) - 1) > Fraction("0.02"):
            raise BadInput("pick_rate: the rates of all options add up to 1")
        top = [n for n, p in picks.items() if p >= PICK_SHARE]
        checks.append(check("pick rate", FAIL if top else PASS, f"{top[0]} is picked {float(picks[top[0]]):.0%} of the time" if top
                            else "no option is picked 75 % of the time or more"))
    return {"options": len(options), "states": states}, checks


def cycles(edges):
    """Simple cycles of {node: {next: gain}}, each reported once, starting at its smallest node."""
    found = []

    def walk(start, node, path, gain):
        for nxt, g in edges.get(node, {}).items():
            if nxt == start:
                found.append((path, gain * g))
            elif nxt > start and nxt not in path:
                walk(start, nxt, path + [nxt], gain * g)

    for start in sorted(edges):
        walk(start, start, [start], Fraction(1))
    return found


def economy(d):
    resources, conversions = table(d.get("resources"), "resources"), d.get("conversions") or {}
    recipes = {}
    for n, c in conversions.items():
        sides = [table(c.get(k), f"conversions.{n}.{k}") for k in ("in", "out")]
        for r in {**sides[0], **sides[1]}:
            if r not in resources:
                raise BadInput(f"conversions.{n}: unknown resource {r}")
        recipes[n] = [{r: number(v, f"conversions.{n}.{r}", above=0) for r, v in side.items()} for side in sides]
    checks, flows = [], {}
    for r, x in resources.items():
        src, snk = ({k: number(v, f"{r}.{side}.{k}", 0) for k, v in (x.get(side) or {}).items()} for side in ("sources", "sinks"))
        made = [n for n, (_, out) in recipes.items() if r in out]
        spent = [n for n, (inp, _) in recipes.items() if r in inp]
        flows[r] = {"earned_per_hour": sum(src.values()), "spent_per_hour": sum(snk.values()), "made_by": made, "used_by": spent}
        if not src and not made:
            checks.append(check(f"{r}: source", FAIL, "nothing gives it, so whatever needs it is out of reach"))
        if not snk and not spent:
            checks.append(check(f"{r}: sink", FAIL, "nothing takes it, so it piles up and stops mattering"))
        if src and snk and not made and not spent:  # conversions have no rate, so a ratio would leave them out
            ratio = Fraction(sum(snk.values())) / sum(src.values()) if sum(src.values()) else None
            goal = x.get("sink_ratio")
            if goal is not None and (not isinstance(goal, list) or len(goal) != 2):
                raise BadInput(f"{r}.sink_ratio: expected [low, high]")
            if ratio is None:
                checks.append(check(f"{r}: source", FAIL, "its sources give 0 per hour"))
            else:
                flows[r]["sink_ratio"] = ratio
                checks.append(in_target(f"{r}: spent per unit earned", ratio, *(goal or (None, None))))
        elif src or snk:
            checks.append(check(f"{r}: spent per unit earned", MISSING, "not judged: a side is missing or runs through conversions"))
    # one input and one output is an exact exchange rate; anything else needs a person or a simulation
    edges, fuzzy = {}, {}
    for n, (inp, out) in recipes.items():
        exact = len(inp) == len(out) == 1
        for a, need in inp.items():
            for b, get in out.items():
                fuzzy.setdefault(a, {})[b] = Fraction(1)
                if exact:
                    edges.setdefault(a, {})[b] = max(Fraction(get) / need, edges.get(a, {}).get(b, 0))
    loops = cycles(edges)
    grow = [(p, g) for p, g in loops if g > 1]
    exact_paths = {tuple(p) for p, _ in loops}
    unclear = [p for p, _ in cycles(fuzzy) if tuple(p) not in exact_paths]
    show = lambda p: " -> ".join([*p, p[0]])  # noqa: E731
    if grow:
        checks.append(check("infinite loop", FAIL, "; ".join(f"{show(p)} returns {float(g):.4g} for every 1 put in" for p, g in grow)))
    elif unclear:
        checks.append(check("infinite loop", MISSING, "recipes with several inputs or outputs form a loop, work it out by hand: "
                            + "; ".join(map(show, unclear))))
    elif any(g == 1 for _, g in loops):
        checks.append(check("infinite loop", NOTES, "a loop returns exactly what goes in, so any discount or bonus makes it endless"))
    else:
        checks.append(check("infinite loop", PASS, "no conversion loop makes a profit"))
    return {"resources": flows}, checks


def encounters(d):
    fights = d.get("encounters")
    if not isinstance(fights, list) or not fights:
        raise BadInput("encounters: expected a non-empty list")
    level = [number(f.get("intensity"), f"encounters[{i}].intensity", 0) for i, f in enumerate(fights)]
    if not sum(level):
        raise BadInput("encounters: every intensity is 0")
    mean = Fraction(sum(level)) / len(level)
    rows = [{"name": f.get("name", str(i)), "against_average": x / mean} for i, (f, x) in enumerate(zip(fights, level))]
    if len(fights) < MIN_ENCOUNTERS:
        return {"average": mean, "encounters": rows}, [check("spikes and lulls", MISSING, f"{len(fights)} encounter(s), {MIN_ENCOUNTERS} needed")]
    cold = []
    for i, f in enumerate(fights):
        if level[i] / mean > SPIKE:
            need = f.get("needs")
            taught = any(p.get("teaches") == need for p in fights[:i]) if need else bool(i and fights[i - 1].get("teaches"))
            if not taught:
                cold.append(rows[i]["name"])
    lulls = [r["name"] for r in rows if r["against_average"] < LULL]
    return {"average": mean, "encounters": rows}, [
        check("spikes", FAIL if cold else PASS, f"over 2.5 times the average with nothing before it that teaches it: {', '.join(cold)}" if cold
              else "no spike comes untaught"),
        check("lulls", NOTES if lulls else PASS, f"under 0.7 times the average, check that the rest is meant: {', '.join(lulls)}" if lulls
              else "no lull")]


def matchups(d):
    rates = table(d.get("win_rates"), "win_rates")
    names = sorted({*rates, *(b for row in rates.values() for b in table(row, "win_rates row"))})
    if len(names) < 2:
        raise BadInput("win_rates: need two sides")
    watch, patch, unknown = [], [], []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            one, other = rates.get(a, {}).get(b), rates.get(b, {}).get(a)
            for v in (one, other):
                if v is not None:
                    number(v, f"{a} against {b}", 0, 1)
            if one is not None and other is not None and abs(one + other - 1) > Fraction("0.01"):
                raise BadInput(f"{a} against {b}: the two directions must add up to 1")
            if one is None and other is None:
                unknown.append(f"{a} against {b}")
                continue
            rate = one if one is not None else 1 - other
            text = f"{a} beats {b} {float(rate):.0%}" if rate >= Fraction(1, 2) else f"{b} beats {a} {float(1 - rate):.0%}"
            if abs(rate - Fraction(1, 2)) > PATCH:
                patch.append(text)
            elif abs(rate - Fraction(1, 2)) > WATCH:
                watch.append(text)
    checks = [check("40 to 60 %", FAIL if patch else PASS, "change these: " + "; ".join(patch) if patch else "no pair outside"),
              check("45 to 55 %", NOTES if watch else PASS, "look into these: " + "; ".join(watch) if watch else "no pair between 5 and 10 points off")]
    if unknown:
        checks.append(check("coverage", MISSING, "no win rate for " + "; ".join(unknown)))
    return {"sides": names}, checks


# ------------------------------------------------------------------ command line
def exact(text):
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise argparse.ArgumentTypeError(f"not a number: {text}") from None


def parse(argv):
    p = argparse.ArgumentParser(prog="balance.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("ttk", "dps"):
        s = sub.add_parser(name)
        if name == "ttk":
            s.add_argument("--hp", type=exact, required=True)
        s.add_argument("--damage", type=exact, required=True)
        s.add_argument("--rate", type=exact, required=True, help="shots per second")
        s.add_argument("--mag", type=int)
        s.add_argument("--reload", type=exact)
        if name == "dps":
            s.add_argument("--crit-chance", type=exact, default=Fraction(0))
            s.add_argument("--crit-mult", type=exact, default=Fraction(1))
    s = sub.add_parser("pity")
    s.add_argument("--chance", type=exact, required=True)
    s.add_argument("--pity", type=int, required=True)
    for s in sub.choices.values():
        s.add_argument("--target-min", type=exact)
        s.add_argument("--target-max", type=exact)
    for name in ("dominance", "economy", "encounters", "matchups"):
        sub.add_parser(name).add_argument("file")
    return p.parse_args(argv)


def validate(a):
    for k in ("hp", "damage", "rate", "mag", "pity", "crit_mult"):
        if getattr(a, k, None) is not None:
            number(getattr(a, k), k, above=0)
    for k in ("chance", "crit_chance"):
        if getattr(a, k, None) is not None:
            number(getattr(a, k), k, 0, 1)
    if a.command == "pity":
        number(a.chance, "chance", above=0)
    else:
        if (a.mag is None) != (a.reload is None):
            raise BadInput("mag and reload go together")
        a.reload = number(a.reload if a.reload is not None else Fraction(0), "reload", 0)


def main(argv):
    a = parse(argv)
    try:
        if a.command in ("ttk", "dps", "pity"):
            validate(a)
            data = a
        else:
            text = sys.stdin.read() if a.file == "-" else open(a.file, encoding="utf-8").read()
            data = json.loads(text, parse_float=Fraction)
            if not isinstance(data, dict):
                raise BadInput("expected a JSON object")
        result, checks = globals()[a.command](data)
    except (BadInput, OSError, ValueError, AttributeError, TypeError) as e:
        print(json.dumps({"command": a.command, "error": f"bad input: {e}"}))
        return 2
    verdict = next(v for v in ORDER if any(c["verdict"] == v for c in checks))
    print(json.dumps({"command": a.command, "verdict": verdict, "result": result, "checks": checks}, indent=1, default=float))
    return {PASS: 0, NOTES: 0, FAIL: 1, MISSING: 3}[verdict]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
