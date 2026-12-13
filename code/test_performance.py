
import pytest

from engine.performance import (
    calculate_cost_per_outcome,
    evaluate_secondary_limit,
    calculate_ctr,
    calculate_budget_capacity,
)


def test_cost_per_outcome():
    result = calculate_cost_per_outcome(
        72,
        {"status": "confirmed", "value": 12},
    )
    assert result["value"] == 6
    assert result["status"] == "confirmed"


def test_cost_per_outcome_rejects_zero_outcomes():
    result = calculate_cost_per_outcome(
        72,
        {"status": "confirmed", "value": 0},
    )
    assert result["value"] is None
    assert result["status"] == "unavailable"


def test_cost_per_outcome_rejects_negative_spend():
    result = calculate_cost_per_outcome(
        -72,
        {"status": "confirmed", "value": 12},
    )
    assert result["status"] == "unavailable"


def test_cost_per_outcome_preserves_pending_status():
    result = calculate_cost_per_outcome(
        72,
        {"status": "pending", "value": None},
    )
    assert result["status"] == "pending"
    assert result["value"] is None


def test_secondary_guardrail_77_5_fails_80_percent_minimum():
    result = evaluate_secondary_limit(
        {"status": "confirmed", "value": 0.775, "value_pct": 77.5},
        ">=",
        80,
    )
    assert result["meets_limit"] is False


def test_secondary_guardrail_82_5_passes_80_percent_minimum():
    result = evaluate_secondary_limit(
        {"status": "confirmed", "value": 0.825, "value_pct": 82.5},
        ">=",
        80,
    )
    assert result["meets_limit"] is True


def test_secondary_guardrail_equality_passes():
    result = evaluate_secondary_limit(
        {"status": "confirmed", "value": 0.10, "value_pct": 10},
        "<=",
        10,
    )
    assert result["meets_limit"] is True


def test_secondary_guardrail_pending_is_unknown():
    result = evaluate_secondary_limit(
        {"status": "pending", "value": None, "value_pct": None},
        "<=",
        10,
    )
    assert result["meets_limit"] is None
    assert result["status"] == "pending"


def test_secondary_guardrail_invalid_operator():
    with pytest.raises(ValueError):
        evaluate_secondary_limit(
            {"status": "confirmed", "value_pct": 10},
            "!=",
            10,
        )


def test_ctr():
    result = calculate_ctr(120, 2000)
    assert result["value"] == 0.06
    assert result["status"] == "confirmed"


@pytest.mark.parametrize(
    "clicks, impressions",
    [
        (-1, 100),
        (101, 100),
        (10, 0),
        (float("inf"), 100),
        ("10", 100),
    ],
)
def test_ctr_rejects_invalid_inputs(clicks, impressions):
    result = calculate_ctr(clicks, impressions)
    assert result["value"] is None
    assert result["status"] == "unavailable"


def test_budget_capacity_keeps_units_separate():
    result = calculate_budget_capacity({
        "status": "resolved",
        "record": {
            "max_spend_usd": 55,
            "remaining_capacity": 12,
        },
    })

    assert result["status"] == "confirmed"
    assert result["max_allocatable_usd"] == 55
    assert result["remaining_capacity"] == 12


def test_budget_capacity_unknown_spend_limit():
    result = calculate_budget_capacity({
        "status": "resolved",
        "record": {
            "max_spend_usd": None,
            "remaining_capacity": 12,
        },
    })

    assert result["status"] == "unknown"
    assert result["max_allocatable_usd"] is None


def test_budget_capacity_zero_remaining_capacity_blocks():
    result = calculate_budget_capacity({
        "status": "resolved",
        "record": {
            "max_spend_usd": 55,
            "remaining_capacity": 0,
        },
    })

    assert result["status"] == "blocked"
    assert result["max_allocatable_usd"] == 0
