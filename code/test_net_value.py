from engine.net_value import evaluate_net_value


def candidate(delivery, ad, *, outcomes=10, spend=20, cap=100, scope_cap=100,
              reported="2026-06-01", secondary_status="confirmed", eligible="eligible",
              meets=True, delivery_date="2026-05-20", **extra):
    return {
        "delivery_id": delivery,
        "ad_id": ad,
        "scope_id": f"scope_{delivery}",
        "delivery_date": delivery_date,
        "historical_spend_usd": spend,
        "outcome": {
            "status": "confirmed", "value": outcomes,
            "selected_report": {"reported_on": reported},
        },
        "secondary": {
            "status": secondary_status, "value_pct": 4.0,
            "selected_report": {"reported_on": reported},
        },
        "guardrail": {"status": "confirmed", "meets_limit": meets},
        "eligibility": eligible,
        "allocation_ready": True,
        "max_allocatable_usd": cap,
        "scope_max_spend_usd": scope_cap,
        **extra,
    }


def request(**overrides):
    return {
        "as_of": "2026-06-10",
        "budget_usd": 50,
        "outcome_value_usd": 8,
        "incentive_cost_usd": 1,
        **overrides,
    }


def test_uniform_value_incentive_and_historical_value():
    result = evaluate_net_value([candidate("d1", "a1")], request())
    row = result["evaluations"][0]
    assert row["historical_net_value_usd"] == 50.0  # 10*(8-1)-20
    assert result["allocations"][0]["allocation_usd"] == 50.0


def test_signed_ad_specific_values_override_uniform_value():
    candidates = [candidate("d1", "a1"), candidate("d2", "a2")]
    terms = {
        "a1": {"value": -2, "reported_on": "2026-06-01", "effective_on": "2026-06-01"},
        "a2": {"value": 12, "reported_on": "2026-06-01", "effective_on": "2026-06-01"},
    }
    result = evaluate_net_value(candidates, request(), terms)
    assert [r["unit_contribution_usd"] for r in result["evaluations"]] == [-2.0, 12.0]
    assert [a["ad_id"] for a in result["allocations"]] == ["a2"]


def test_missing_or_future_contribution_term_does_not_fall_back_to_uniform():
    c = candidate("d1", "a1")
    result = evaluate_net_value(
        [c], request(outcome_value_usd=None),
        {"a1": {"value": 99, "reported_on": "2026-06-11", "effective_on": "2026-06-01"}},
    )
    assert result["allocations"] == []
    assert "No confirmed" in result["rejected_candidates"][0]["reason"]


def test_fixed_price_uses_floor_and_selects_at_most_one_positive_alternative():
    options = [
        candidate("d1", "a1", outcomes=3, spend=10, cap=40, reservation_price_usd=30,
                  reservation_evidence={"value": 30, "reported_on": "2026-06-01", "effective_on": "2026-06-01"}),
        candidate("d2", "a2", outcomes=10, spend=20, cap=40, reservation_price_usd=30,
                  reservation_evidence={"value": 30, "reported_on": "2026-06-01", "effective_on": "2026-06-01"}),
    ]
    result = evaluate_net_value(options, request(outcome_value_usd=5, incentive_cost_usd=1))
    # d1: floor(30*3/10)=9; net 9*4-30=6. d2: 15 projected; net=30.
    assert [(x["projected_outcomes"], x["net_value_usd"]) for x in result["fixed_price_options"]] == [(15, 30.0), (9, 6.0)]
    assert len(result["allocations"]) == 1
    assert result["allocations"][0]["ad_id"] == "a2"


def test_no_positive_fixed_price_value_leaves_budget_unallocated():
    c = candidate("d1", "a1", outcomes=1, spend=20, cap=50, reservation_price_usd=50,
                  reservation_evidence={"value": 50, "reported_on": "2026-06-01", "effective_on": "2026-06-01"})
    result = evaluate_net_value([c], request(outcome_value_usd=1, incentive_cost_usd=2))
    assert result["allocations"] == []
    assert result["unallocated_budget_usd"] == 50.0


def test_pending_ineligible_or_guardrail_failure_is_never_zero_scored():
    cases = [
        candidate("d1", "a1", secondary_status="pending"),
        candidate("d2", "a2", eligible="unknown"),
        candidate("d3", "a3", meets=False),
    ]
    result = evaluate_net_value(cases, request())
    assert result["evaluations"] == []
    assert result["allocations"] == []
    assert result["unallocated_budget_usd"] == 50.0


def test_future_report_and_future_delivery_are_rejected():
    result = evaluate_net_value(
        [candidate("d1", "a1", reported="2026-06-11"),
         candidate("d2", "a2", delivery_date="2026-06-11")],
        request(),
    )
    assert result["evaluations"] == []
    assert result["allocations"] == []


def test_fixed_price_requires_spending_authorization():
    c = candidate("d1", "a1", cap=None, reservation_price_usd=20,
                  reservation_evidence={"value": 20, "reported_on": "2026-06-01", "effective_on": "2026-06-01"})
    result = evaluate_net_value([c], request())
    assert result["allocations"] == []
    assert any("authorization" in row["reason"] for row in result["rejected_candidates"])


def test_fixed_price_quote_after_cutoff_is_not_used():
    c = candidate("d1", "a1", reservation_price_usd=20,
                  reservation_evidence={"value": 20, "reported_on": "2026-06-11", "effective_on": "2026-06-01"})
    result = evaluate_net_value([c], request())
    assert result["allocations"] == []


def test_signed_contribution_and_booking_are_read_from_dated_ad_limit_reason():
    c = candidate("d1", "a1", reservation_price_usd=None)
    c.pop("reservation_price_usd", None)
    c["ad_limit"] = {
        "status": "resolved",
        "record": {
            "limit_id": "ad-limit-economics",
            "reported_on": "2026-06-01",
            "effective_on": "2026-06-01",
            "max_spend_usd": 50,
            "reason": (
                "Signed account finance terms for this full $50 booking. "
                "Contribution is $8.00 per qualifying order, after costs."
            ),
        },
    }
    result = evaluate_net_value(
        [c],
        request(outcome_value_usd=None, incentive_cost_usd=1, _fixed_price_required=True),
    )
    assert result["fixed_price_options"][0]["reservation_price_usd"] == 50.0
    assert result["fixed_price_options"][0]["projected_outcomes"] == 25
    assert result["fixed_price_options"][0]["net_value_usd"] == 125.0


def test_request_minimum_confirmed_outcomes_blocks_below_threshold():
    c = candidate("d1", "a1", outcomes=9)
    result = evaluate_net_value(
        [c], request(question="Require at least 10 confirmed outcomes before funding an unproven option."),
    )
    assert result["allocations"] == []
    assert "10 are required" in result["rejected_candidates"][0]["reason"]

