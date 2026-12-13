from engine.max_confirmed_outcomes import (
    allocate_max_confirmed_outcomes,
    parse_explicit_bundle_options,
)


def candidate(delivery, ad, scope, *, rate_count=10, spend=20, cap=100,
              scope_cap=100, region="Seattle", ready=True, guardrail=True,
              report_date="2026-06-01", secondary_status="confirmed", limit=None):
    result = {
        "delivery_id": delivery, "ad_id": ad, "scope_id": scope,
        "scope": {"region": region}, "delivery_date": "2026-05-20",
        "historical_spend_usd": spend,
        "outcome": {"status": "confirmed", "value": rate_count,
                    "selected_report": {"reported_on": report_date}},
        "secondary": {"status": secondary_status, "value_pct": 4,
                      "selected_report": {"reported_on": report_date}},
        "guardrail": {"status": "confirmed", "meets_limit": guardrail},
        "eligibility": "eligible", "allocation_ready": ready,
        "allocation_reasons": [], "max_allocatable_usd": cap,
        "scope_max_spend_usd": scope_cap,
        "ad_limit": {"status": "unavailable", "record": None},
    }
    if limit:
        result["ad_limit"] = {"status": "resolved", "record": limit}
    return result


def req(**kwargs):
    return {"as_of": "2026-06-10", "budget_usd": 50,
            "secondary_operator": "<=", "secondary_limit_pct": 10,
            "question": "Increase confirmed outcomes.", **kwargs}


def test_variable_budget_ranks_historical_outcome_rate_and_respects_caps():
    result = allocate_max_confirmed_outcomes([
        candidate("d1", "a1", "s1", rate_count=8, spend=20, cap=20, scope_cap=30),
        candidate("d2", "a2", "s2", rate_count=10, spend=10, cap=100, scope_cap=100),
    ], req())
    assert result["allocations"][0]["delivery_id"] == "d2"
    assert result["allocations"][0]["allocation_usd"] == 50
    assert result["allocations"][0]["projected_outcomes"] == 50


def test_explicit_shared_scope_ceiling_applies_across_ads():
    result = allocate_max_confirmed_outcomes([
        candidate("d1", "a1", "same", rate_count=10, spend=10, cap=100, scope_cap=30),
        candidate("d2", "a2", "same", rate_count=8, spend=20, cap=100, scope_cap=30),
    ], req(budget_usd=80))
    assert sum(row["allocation_usd"] for row in result["allocations"]) == 30
    assert result["unallocated_budget_usd"] == 50


def test_pending_future_or_failed_guardrail_candidates_are_rejected():
    result = allocate_max_confirmed_outcomes([
        candidate("pending", "a1", "s1", secondary_status="pending"),
        candidate("future", "a2", "s2", report_date="2026-06-11"),
        candidate("failed", "a3", "s3", guardrail=False),
    ], req())
    assert result["allocations"] == []
    assert len(result["rejected_candidates"]) == 3
    assert result["unallocated_budget_usd"] == 50


def test_signed_fixed_price_block_is_indivisible_and_cutoff_checked():
    record = {
        "limit_id": "limit-current", "max_spend_usd": 40,
        "reported_on": "2026-06-09", "effective_on": "2026-06-09",
        "reason": "Signed indivisible booking for next flight: $40 total, one market and ad. No partial placement.",
    }
    candidate_with_quote = candidate("d1", "a1", "s1", rate_count=5, spend=10,
                                     cap=40, scope_cap=40, limit=record)
    result = allocate_max_confirmed_outcomes(
        [candidate_with_quote],
        req(question="Book at most one complete block at its signed amount. No partial blocks."),
    )
    assert result["selected_option"]["projected_outcomes"] == 20
    assert result["allocations"] == [{"delivery_id": "d1", "ad_id": "a1", "scope_id": "s1", "allocation_usd": 40.0}]

    future = dict(record, reported_on="2026-06-11")
    unresolved = allocate_max_confirmed_outcomes(
        [candidate("d2", "a2", "s2", limit=future)],
        req(question="Book at most one complete block at its signed amount. No partial blocks."),
    )
    assert unresolved["allocations"] == []


def test_fixed_request_without_a_signed_quote_stays_unresolved():
    result = allocate_max_confirmed_outcomes(
        [candidate("d1", "a1", "s1")],
        req(question="Book at most one complete block. No partial blocks."),
    )
    assert result["allocations"] == []
    assert result["status"] == "unresolved"


def test_request_minimum_confirmed_outcomes_is_enforced():
    result = allocate_max_confirmed_outcomes(
        [candidate("d1", "a1", "s1", rate_count=9)],
        req(question="Require at least 10 confirmed outcomes before funding an unproven option."),
    )
    assert result["allocations"] == []
    assert "10 are required" in result["rejected_candidates"][0]["reason"]


def test_explicit_bundle_is_parsed_and_ranked_against_single_bookings():
    request = req(
        budget_usd=120,
        secondary_metric="seven_day_uninstall_rate",
        question=(
            "Seattle video: spend $60 on ad_13 in Seattle for 12 qualifying orders from 20 installs with 3 expected uninstalls. "
            "Boston text: spend $60 on ad_12 in Boston for 8 qualifying orders from 20 installs with 1 expected uninstall. "
            "Two-market bundle: spend $42 on Seattle ad_13 for 10 qualifying orders and $58 on Boston ad_12 for 7. "
            "The bundle projects 1 uninstall from 12 Seattle installs and 1 from 18 Boston installs."
        ),
    )
    options = parse_explicit_bundle_options(request)
    assert len(options) == 3
    candidates = [
        candidate("sea", "ad_13", "s-sea", rate_count=12, spend=60, cap=80, scope_cap=80, region="Seattle"),
        candidate("bos", "ad_12", "s-bos", rate_count=8, spend=60, cap=64, scope_cap=64, region="Boston"),
    ]
    result = allocate_max_confirmed_outcomes(candidates, request, options)
    assert result["selected_option"]["name"] == "Seattle and Boston bundle"
    assert result["selected_option"]["projected_outcomes"] == 17
    assert len(result["allocations"]) == 2

