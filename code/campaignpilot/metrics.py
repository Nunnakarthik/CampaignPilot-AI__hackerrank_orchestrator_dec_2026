"""Exact ratios. Convert to display precision only at the output boundary."""
from fractions import Fraction


def number(value):
    return Fraction(str(value))


def ratio(numerator, denominator):
    if numerator is None or denominator is None or number(denominator) <= 0:
        return None
    return number(numerator) / number(denominator)


def cost_per_outcome(spend, count):
    return ratio(spend, count)


def outcomes_per_dollar(count, spend):
    return ratio(count, spend)


def project(price, spend, count):
    rate = outcomes_per_dollar(count, spend)
    if price is not None and rate is not None:
        return (number(price) * rate) // 1


def net(count, unit_value, spend, incentive=0):
    if None not in (count, unit_value, spend, incentive):
        return number(count) * (number(unit_value) - number(incentive)) - number(spend)


def status(report, field, required_days=None):
    if report is None:
        return "unavailable"
    if report[field] is None:
        return "pending" if report.get("settles_on") else "unavailable"
    if field == "numerator":
        if not report["denominator"]:
            return "unavailable"
        if required_days is not None and report["window_days"] < required_days:
            return "partial_window"
    return "confirmed"


def secondary(report, operator, limit, required_days=None, claimed_denominator=None):
    """Compare only a matching delivery, metric and review cohort."""
    if operator not in ("<=", ">="):
        raise ValueError("Unsupported secondary operator")
    state = status(report, "numerator", required_days=required_days)
    result = dict(status=state, value=None, meets_limit=None, conflict=None)
    if report is None:
        return result
    den = report["denominator"]
    result.update(source_id=report["report_id"], numerator=report["numerator"], denominator=den)
    if claimed_denominator is not None and claimed_denominator != den:
        result["conflict"] = dict(claimed=claimed_denominator, reported=den,
                                  policy="Use matching published report over narrative")
    fraction = ratio(report["numerator"], den)
    if fraction is not None:
        value = result["value"] = 100 * fraction
        if state == "confirmed":
            result["meets_limit"] = value <= number(limit) if operator == "<=" else value >= number(limit)
    return result
