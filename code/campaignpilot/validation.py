"""Validate decoded plans and structured caps, without choosing a plan."""
import math
from collections import Counter
from types import UnionType
from typing import Literal, get_args, get_origin, get_type_hints, is_typeddict

from .contract import Plan
from .metrics import number


def matches(value, schema):
    origin, args = get_origin(schema), get_args(schema)
    if origin is UnionType:
        return any(matches(value, item) for item in args)
    if origin is Literal:
        return value in args
    if origin is list:
        return isinstance(value, list) and all(matches(x, args[0]) for x in value)
    if is_typeddict(schema):
        return (isinstance(value, dict) and schema.__required_keys__ <= value.keys()
                and all(matches(value[k], t) for k, t in get_type_hints(schema).items() if k in value))
    if schema is float:
        return type(value) in (int, float) and math.isfinite(value)
    return type(value) is schema


def validate(plan, evidence):
    if not matches(plan, Plan) or set(plan) != set(Plan.__annotations__):
        raise ValueError("Invalid decoded output contract")
    if plan["case_id"] != evidence.request["case_id"]:
        raise ValueError("Wrong case")
    for item in plan["decision_metrics_json"]:
        for key in ("primary", "secondary"):
            m = item[key]
            if m["status"] in ("pending", "unavailable") and (
                    m["value"] is not None or m.get("meets_limit") is not None):
                raise ValueError("Unresolved metric must use null")
    for test in plan["comparisons_json"]:
        priced = {"estimated_cost_usd", "available_for_test_usd", "fits_budget"}
        if priced.intersection(test) and not priced.issubset(test):
            raise ValueError("Incomplete test price fields")
    pairs, scopes, ads = Counter(), Counter(), Counter()
    for item in plan["allocations_json"]:
        sid, aid = item["scope"]["scope_id"], item["ad_variant_id"]
        amount = number(item["allocation_usd"])
        if amount <= 0 or (amount * 100).denominator != 1 or not evidence.eligible(sid, aid):
            raise ValueError("Invalid placement or amount")
        pairs[sid, aid] += amount
        scopes[sid] += amount
        ads[aid] += amount
    balance = number(plan["unallocated_budget_usd"])
    if balance < 0 or sum(ads.values()) + balance != number(evidence.request["budget_usd"]):
        raise ValueError("Budget mismatch")

    def check(row, total):
        cap = row["max_spend_usd"]
        if (cap is not None and total > number(cap)) or (total and row.get("remaining_capacity") == 0):
            raise ValueError("Exceeded spending or capacity limit")

    for row in evidence.current["case_scopes"]:
        check(row, scopes[row["scope_id"]])
    for row in evidence.current["ad_limits"]:
        check(row, pairs[row["scope_id"], row["ad_id"]])
    for row in evidence.current["shared_caps"]:
        check(row, sum(ads[a] for a in row["ad_ids"]))
