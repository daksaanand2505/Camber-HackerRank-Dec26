
from data.repository import (
    load_marketing_requests,
    get_case_scopes,
    get_scope_deliveries,
)
from engine.evidence_rules import classify_scope
from engine.delivery_resolver import resolve_delivery_evidence


def get_case01_results():
    request = load_marketing_requests(sample=True)[0]
    results = {}

    for scope in get_case_scopes(request["case_id"]):
        if classify_scope(scope) != "eligible":
            continue

        for delivery in get_scope_deliveries(scope["scope_id"]):
            result = resolve_delivery_evidence(
                delivery,
                scope,
                request,
            )
            results[result["delivery_id"]] = result

    return results


def test_absent_ad_limit_does_not_block_by_itself():
    results = get_case01_results()

    # Seattle video has no ad-specific record.
    # Its scope ceiling is $110 and its guardrail passes.
    result = results["delivery_03"]

    assert result["ad_capacity"]["status"] == "not_applicable"
    assert result["scope_max_spend_usd"] == 110.0
    assert result["max_allocatable_usd"] == 110.0
    assert result["allocation_ready"] is True


def test_confirmed_ad_limit_is_enforced():
    results = get_case01_results()

    # Boston text has an explicit $55 ad-specific clearance.
    result = results["delivery_02"]

    assert result["allocation_ready"] is True
    assert result["ad_max_spend_usd"] == 55.0
    assert result["max_allocatable_usd"] == 55.0


def test_failed_guardrail_still_blocks_without_ad_limit():
    results = get_case01_results()

    # No ad-specific record does not override a failed guardrail.
    result = results["delivery_01"]

    assert result["allocation_ready"] is False
    assert any(
        "Secondary guardrail" in reason
        for reason in result["allocation_reasons"]
    )


def test_pending_guardrail_still_blocks_without_ad_limit():
    results = get_case01_results()

    # No ad-specific record does not override pending evidence.
    result = results["delivery_04"]

    assert result["allocation_ready"] is False
    assert any(
        "Secondary guardrail evidence" in reason
        for reason in result["allocation_reasons"]
    )
