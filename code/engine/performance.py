
import math


def _valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def calculate_cost_per_outcome(spend, outcome):
    if not _valid_number(spend) or spend < 0:
        return {"value": None, "status": "unavailable"}

    if isinstance(outcome, dict):
        status = outcome.get("status", "unavailable")

        if status != "confirmed":
            return {"value": None, "status": status}

        outcome_value = outcome.get("value")
    else:
        outcome_value = outcome

    if not _valid_number(outcome_value) or outcome_value <= 0:
        return {"value": None, "status": "unavailable"}

    return {
        "value": round(spend / outcome_value, 4),
        "unit": "USD_per_outcome",
        "status": "confirmed",
    }


def evaluate_secondary_limit(secondary, operator, limit):
    operations = {
        "<=": lambda value: value <= limit,
        "<": lambda value: value < limit,
        ">=": lambda value: value >= limit,
        ">": lambda value: value > limit,
        "==": lambda value: value == limit,
    }

    if operator not in operations:
        raise ValueError(f"Unsupported operator: {operator}")

    if not _valid_number(limit):
        raise ValueError("Limit must be a finite number.")

    if secondary is None:
        return {"meets_limit": None, "status": "unavailable"}

    if secondary.get("status") != "confirmed":
        return {
            "meets_limit": None,
            "status": secondary.get("status", "unavailable"),
        }

    # Request limits and evidence are both expressed in percentage points.
    value = secondary.get("value_pct")

    if not _valid_number(value):
        return {"meets_limit": None, "status": "unavailable"}

    return {
        "meets_limit": operations[operator](value),
        "status": "confirmed",
        "value": value,
        "unit": "percent",
    }


def calculate_ctr(clicks, impressions):
    if (
        not _valid_number(clicks)
        or not _valid_number(impressions)
        or clicks < 0
        or impressions <= 0
        or clicks > impressions
    ):
        return {"value": None, "status": "unavailable"}

    return {
        "value": round(clicks / impressions, 6),
        "unit": "fraction",
        "status": "confirmed",
    }


def calculate_budget_capacity(limit: dict) -> dict:
    if limit.get("status") != "resolved":
        return {
            "status": "unavailable",
            "max_allocatable_usd": None,
            "reason": "No applicable operational limit is confirmed.",
        }

    record = limit.get("record") or {}
    max_spend = record.get("max_spend_usd")
    remaining_capacity = record.get("remaining_capacity")

    if max_spend is not None and (
        not _valid_number(max_spend) or max_spend < 0
    ):
        return {
            "status": "unavailable",
            "max_allocatable_usd": None,
            "reason": "Invalid monetary limit.",
        }

    if remaining_capacity is not None and (
        not _valid_number(remaining_capacity)
        or remaining_capacity < 0
    ):
        return {
            "status": "unavailable",
            "max_allocatable_usd": None,
            "reason": "Invalid remaining capacity.",
        }

    if remaining_capacity == 0:
        return {
            "status": "blocked",
            "max_allocatable_usd": 0,
            "remaining_capacity": 0,
            "reason": "No remaining operational capacity.",
        }

    if max_spend is None:
        return {
            "status": "unknown",
            "max_allocatable_usd": None,
            "remaining_capacity": remaining_capacity,
            "reason": "Maximum permitted spend is unknown.",
        }

    if max_spend == 0:
        return {
            "status": "blocked",
            "max_allocatable_usd": 0,
            "remaining_capacity": remaining_capacity,
            "reason": "Operational spend clearance is zero.",
        }

    return {
        "status": "confirmed",
        "max_allocatable_usd": max_spend,
        "remaining_capacity": remaining_capacity,
        "reason": "Monetary ceiling is confirmed; capacity remains separate.",
    }
