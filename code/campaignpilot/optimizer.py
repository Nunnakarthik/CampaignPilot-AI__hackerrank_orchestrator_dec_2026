"""Exact fixed-booking enumeration and divisible cent allocation."""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction as F


@dataclass(frozen=True)
class Leg:
    scope: str
    ad: str
    cents: int
    outcomes: F
    numerator: F
    denominator: F
    margin: F | None = None  # cents per qualifying outcome after incentives
    market: str = ""


@dataclass(frozen=True)
class Option:
    name: str
    legs: tuple[Leg, ...]
    locks: tuple[str, ...] = ()
    resolved: bool = True
    eligible: bool = True
    confirmed: int = 1
    minimum: int = 1
    units: int = 1  # 1 for indivisible, otherwise number of repeatable cents


@dataclass(frozen=True)
class Safety:
    operator: str
    threshold: F
    level: str = "leg"

    def passes(self, n, d):
        if self.operator not in ("<=", ">=") or self.level not in ("leg", "market", "total"):
            raise ValueError("Unknown guardrail")
        return d > 0 and (100*n <= self.threshold*d if self.operator == "<=" else 100*n >= self.threshold*d)


def solve(options, budget, caps, safety, objective, *, whole=False, efficiency_only=False):
    """Caps keyed by scope, (scope,ad), or frozenset of ads. Money is integer cents."""
    if objective not in ("cost_per_outcome", "net_value", "max_confirmed_outcomes"):
        raise ValueError("Unknown objective")
    if any(type(v) is not int or v < 0 for v in [budget, *caps.values()]):
        raise ValueError("Invalid money")
    if not safety or len({o.name for o in options}) != len(options):
        raise ValueError("Missing safety or duplicate booking")
    if efficiency_only and objective != "cost_per_outcome":
        raise ValueError("Efficiency requires cost per outcome")
    pool, rejected = [], {}
    alternatives = []
    for o in options:
        legs = o.legs
        if type(o.units) is not int or o.units < 0:
            raise ValueError("Invalid booking multiplicity")
        if (not legs or not o.resolved or not o.eligible or o.confirmed < o.minimum
                or any(type(l.cents) is not int or l.cents <= 0 or l.outcomes is None or l.outcomes <= 0
                       or l.denominator is None or l.numerator is None or not 0 <= l.numerator <= l.denominator
                       or l.denominator <= 0 or (objective == "net_value" and l.margin is None)
                       or any(s.level == "leg" and not s.passes(l.numerator, l.denominator) for s in safety)
                       for l in legs)):
            rejected[o.name] = "unresolved, ineligible, immature or unsafe"
            continue
        costs = Counter()
        for l in legs:
            for key in caps:
                if key in (l.scope, (l.scope, l.ad)) or isinstance(key, frozenset) and l.ad in key:
                    costs[key] += l.cents
        price = sum(l.cents for l in legs)
        gain = sum((F(l.outcomes) * (l.margin if objective == "net_value" else 1)) for l in legs)
        if objective == "net_value":
            gain -= price
        if gain <= 0 and all(s.level == "leg" for s in safety):
            rejected[o.name] = "nonpositive return"
            continue
        if price > budget or any(v > caps[k] for k,v in costs.items()):
            rejected[o.name] = "unit exceeds budget or applicable cap"
            continue
        pool.append((o, costs, price, gain))
    pool.sort(key=lambda x: (-F(x[3], x[2]), x[0].name))
    best, chosen, examined = (0, 0), {}, 0
    remaining = Counter(caps)
    active = {}
    # For divisible linear outcomes, scope and nested placement caps form
    # a laminar family. Each higher-yield cent can replace a lower-yield cent.
    groups=[{i for i,(_,costs,_,_) in enumerate(pool) if key in costs} for key in caps]
    nested=all(not (a & b) or a<=b or b<=a for a in groups for b in groups)
    linear = (not whole and all(s.level == "leg" for s in safety)
              and nested
              and all(p == 1 and not o.locks for o, _, p, _ in pool))

    def visit(i, left, locked, gain):
        nonlocal best, chosen, examined
        if i == len(pool) or not left:
            examined += 1
            sums = Counter()
            totals = Counter()
            for o, units in active.items():
                for l in o.legs:
                    for s in safety:
                        if s.level != "leg":
                            k = (s, (l.market or l.scope) if s.level == "market" else "*")
                            sums[k] += units*l.numerator
                            totals[k] += units*l.denominator
            if any(not s.passes(sums[s, k], d) for (s, k), d in totals.items()):
                return
            if whole:
                gain = sum((F(l.outcomes)*u // 1) * (l.margin if objective == "net_value" else 1)
                           for o, u in active.items() for l in o.legs)
                if objective == "net_value":
                    gain -= budget-left
            # Pure CPO maximizes outcomes/cent. On equal efficiency favor supported volume.
            score = (F(gain, budget-left), budget-left) if efficiency_only and budget > left else (gain, left-budget)
            if len(alternatives) < 100 and all(o.units == 1 for o, _, _, _ in pool):
                alternatives.append(dict(bookings=[o.name for o in active], spend=budget-left, score=score[0]))
            if score > best:
                best, chosen = score, {o.name: u for o, u in active.items()}
            return
        o, costs, price, value = pool[i]
        if not efficiency_only and not whole and gain + max(0, F(value, price))*left < best[0]:
            return
        count = min([o.units, left//price] + [remaining[k]//v for k, v in costs.items()])
        if linear and efficiency_only and left < budget and value < F(gain, budget-left):
            count = 0
        if locked.intersection(o.locks):
            count = 0
        for units in ([count] if linear else range(count, -1, -1)):
            if units:
                active[o] = units
                for k, v in costs.items():
                    remaining[k] -= units*v
            visit(i+1, left-price*units, locked.union(o.locks) if units else locked, gain+value*units)
            if units:
                del active[o]
                for k, v in costs.items():
                    remaining[k] += units*v

    visit(0, budget, set(), F(0))
    return dict(alternatives=alternatives, selected=chosen, unallocated=budget-abs(best[1]), score=best[0], rejected=rejected,
                examined=examined, reason="Minimize pooled cost per outcome" if efficiency_only else
                "Maximize net cents" if objective == "net_value" else
                "Maximize supported outcomes at observed efficiency within available budget",
                tie="greater volume at equal efficiency" if efficiency_only else "lower spend, then stable yield and booking order")
