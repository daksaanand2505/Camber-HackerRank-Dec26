
from engine.evidence_rules import (
    classify_scope,
    classify_outcome_report,
    classify_secondary_report,
    resolve_ad_limit,
)

# Test 1: Unknown eligibility must not pass.
print("TEST 1:", classify_scope({"eligible": None}))

# Test 2: Missing outcome count must remain pending.
outcome = {
    "reported_on": "2026-06-05",
    "settles_on": "2026-06-08",
    "count": None,
}
print(
    "TEST 2:",
    classify_outcome_report(outcome, "2026-06-05")
)

# Test 3: Missing secondary numerator must not become zero.
secondary = {
    "reported_on": "2026-06-05",
    "settles_on": "2026-06-08",
    "numerator": None,
    "denominator": 28,
    "window_days": 7,
}
print(
    "TEST 3:",
    classify_secondary_report(
        secondary,
        "2026-06-05",
        "2026-05-29",
    )
)

# Test 4: Future-effective limit must not be applied.
limits = [
    {
        "max_spend_usd": 145,
        "remaining_capacity": None,
        "reported_on": "2026-02-04",
        "effective_on": "2026-02-08",
        "reason": "Next allocation window.",
    }
]
print(
    "TEST 4:",
    resolve_ad_limit(limits, "2026-02-05")
)

print("\nAll tests executed.")
