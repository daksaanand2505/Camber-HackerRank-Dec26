
import math


def _valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def allocate_cost_per_outcome(
    candidates: list[dict],
    budget_usd: float,
) -> dict:
    """
    Allocate a continuous budget to confirmed, compliant candidates.

    Lowest historical cost per outcome is funded first.

    Any confirmed monetary ceilings are enforced:
    - Ad-specific ceiling, when one exists.
    - Scope ceiling, when one exists.

    Missing ceilings do not independently block allocation.
    The overall campaign budget always applies.
    """

    if not _valid_number(budget_usd):
        raise ValueError("Budget must be a finite, non-negative number.")

    eligible = []
    rejected = []

    for candidate in candidates:
        if candidate.get("allocation_ready") is not True:
            reasons = candidate.get("allocation_reasons") or [
                "Candidate is not allocation-ready."
            ]

            rejected.append({
                "delivery_id": candidate.get("delivery_id"),
                "ad_id": candidate.get("ad_id"),
                "scope_id": candidate.get("scope_id"),
                "reasons": reasons,
            })
            continue

        cpo = candidate.get("cost_per_outcome", {})
        cpo_value = cpo.get("value") if isinstance(cpo, dict) else None

        if (
            not isinstance(cpo, dict)
            or cpo.get("status") != "confirmed"
            or not _valid_number(cpo_value)
            or cpo_value <= 0
        ):
            rejected.append({
                "delivery_id": candidate.get("delivery_id"),
                "reason": "Confirmed positive cost per outcome is required.",
            })
            continue

        ad_cap = candidate.get("ad_max_spend_usd")
        scope_cap = candidate.get("scope_max_spend_usd")

        # None means no applicable ceiling.
        # Any supplied ceiling must be a valid monetary value.
        if (
            (ad_cap is not None and not _valid_number(ad_cap))
            or (scope_cap is not None and not _valid_number(scope_cap))
        ):
            rejected.append({
                "delivery_id": candidate.get("delivery_id"),
                "reason": "A supplied spending ceiling is invalid.",
            })
            continue

        eligible.append(candidate)

    # Cheapest confirmed outcome first; delivery ID breaks ties.
    eligible.sort(
        key=lambda item: (
            item["cost_per_outcome"]["value"],
            item.get("delivery_id", ""),
        )
    )

    # Track remaining scope-level capacity.
    # None represents an unlimited scope ceiling.
    scope_remaining = {}

    for candidate in eligible:
        scope_id = candidate["scope_id"]
        cap = candidate.get("scope_max_spend_usd")

        if scope_id not in scope_remaining:
            scope_remaining[scope_id] = cap
        elif scope_remaining[scope_id] != cap:
            raise ValueError(
                f"Conflicting scope ceilings for {scope_id}."
            )

    budget_remaining = round(budget_usd, 2)
    allocations = []

    for candidate in eligible:
        if budget_remaining <= 0:
            break

        scope_id = candidate["scope_id"]
        ad_cap = candidate.get("ad_max_spend_usd")
        available_scope = scope_remaining[scope_id]

        # Start with the remaining campaign budget.
        applicable_caps = [budget_remaining]

        # Apply the ad-specific ceiling if one exists.
        if ad_cap is not None:
            applicable_caps.append(ad_cap)

        # Apply the scope ceiling if one exists.
        if available_scope is not None:
            applicable_caps.append(available_scope)

        allocation = round(min(applicable_caps), 2)

        if allocation <= 0:
            continue

        allocations.append({
            "delivery_id": candidate["delivery_id"],
            "ad_id": candidate["ad_id"],
            "scope_id": scope_id,
            "allocation_usd": allocation,
            "historical_cost_per_outcome_usd": candidate[
                "cost_per_outcome"
            ]["value"],
        })

        budget_remaining = round(
            budget_remaining - allocation,
            2,
        )

        if available_scope is not None:
            scope_remaining[scope_id] = round(
                available_scope - allocation,
                2,
            )

    allocated_total = round(
        sum(item["allocation_usd"] for item in allocations),
        2,
    )

    return {
        "allocations": allocations,
        "allocated_budget_usd": allocated_total,
        "unallocated_budget_usd": round(
            budget_usd - allocated_total,
            2,
        ),
        "rejected_candidates": rejected,
    }
