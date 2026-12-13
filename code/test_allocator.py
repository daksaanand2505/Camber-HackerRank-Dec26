
import pytest

from engine.allocator import allocate_cost_per_outcome


def candidate(
    delivery_id,
    scope_id,
    cpo,
    ad_cap,
    scope_cap,
    ready=True,
):
    return {
        "delivery_id": delivery_id,
        "ad_id": f"ad_{delivery_id}",
        "scope_id": scope_id,
        "allocation_ready": ready,
        "cost_per_outcome": {
            "value": cpo,
            "status": "confirmed",
        },
        "ad_max_spend_usd": ad_cap,
        "scope_max_spend_usd": scope_cap,
    }


def test_cheapest_candidate_funded_first():
    result = allocate_cost_per_outcome(
        [
            candidate("d1", "s1", 9, 55, 70),
            candidate("d2", "s2", 6, 100, 100),
        ],
        80,
    )

    assert result["allocations"][0]["delivery_id"] == "d2"
    assert result["allocated_budget_usd"] == 80
    assert result["unallocated_budget_usd"] == 0


def test_ad_specific_ceiling_is_respected():
    result = allocate_cost_per_outcome(
        [candidate("d1", "s1", 9, 55, 70)],
        180,
    )

    assert result["allocations"][0]["allocation_usd"] == 55
    assert result["unallocated_budget_usd"] == 125


def test_shared_scope_ceiling_is_not_exceeded():
    result = allocate_cost_per_outcome(
        [
            candidate("d1", "s1", 5, 50, 70),
            candidate("d2", "s1", 6, 50, 70),
        ],
        100,
    )

    assert result["allocated_budget_usd"] == 70
    assert result["unallocated_budget_usd"] == 30


def test_unapproved_candidate_is_rejected():
    result = allocate_cost_per_outcome(
        [candidate("d1", "s1", 5, 50, 70, ready=False)],
        100,
    )

    assert result["allocations"] == []
    assert result["unallocated_budget_usd"] == 100
    assert len(result["rejected_candidates"]) == 1


def test_invalid_budget_is_rejected():
    with pytest.raises(ValueError):
        allocate_cost_per_outcome([], -10)
