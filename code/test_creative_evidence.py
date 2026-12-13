import sys
from pathlib import Path

CODE = Path(__file__).resolve().parent
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

from data.repository import load_marketing_requests
from engine.creative_evidence import (
    build_creative_and_comparisons,
    conditional_followup_status,
)
from main import build_case_decision


def _case(case_id):
    request = next(r for r in load_marketing_requests(False) if r["case_id"] == case_id)
    decision = build_case_decision(request)
    return request, decision


def test_peer_visual_brief_uses_catalog_ad_and_requested_peer_detail():
    request, decision = _case("case_275")
    creative, _, refs = build_creative_and_comparisons(request, decision["candidates"], decision)
    assert creative
    assert creative[0]["source_id"] == "ad_77"
    assert any(ref["source_id"] == "ad_76" for ref in refs)
    assert "Book Now" in creative[0]["proposed_change"]


def test_signed_video_test_price_capacity_and_deadline_are_calculated():
    request, decision = _case("case_138")
    _, comparisons, _ = build_creative_and_comparisons(request, decision["candidates"], decision)
    proposed = next(c for c in comparisons if c.get("status") == "proposed")
    assert proposed["estimated_cost_usd"] == {"arm_1": 23.0, "arm_2": 23.0, "one_time_fees": 0.0, "total": 46.0}
    assert proposed["available_for_test_usd"] == 46.0
    assert proposed["fits_budget"] is True
    assert proposed["sample_size_per_arm"] == 19
    assert proposed["estimated_result_date"] == "2026-12-13"
    assert proposed["fits_deadline"] is True


def test_ikea_signed_quote_includes_setup_and_settlement_deadline():
    request, decision = _case("case_50")
    _, comparisons, _ = build_creative_and_comparisons(request, decision["candidates"], decision)
    proposed = next(c for c in comparisons if c.get("status") == "proposed")
    assert proposed["estimated_cost_usd"] == {"arm_1": 22.0, "arm_2": 22.0, "one_time_fees": 6.0, "total": 50.0}
    assert proposed["available_for_test_usd"] == 51.0
    assert proposed["estimated_result_date"] == "2026-01-31"
    assert proposed["fits_deadline"] is True


def test_test_with_explicit_cost_that_exceeds_rollout_balance_says_so():
    request, decision = _case("case_374")
    _, comparisons, _ = build_creative_and_comparisons(request, decision["candidates"], decision)
    proposed = next(c for c in comparisons if c.get("status") == "proposed")
    assert proposed["estimated_cost_usd"]["total"] == 56.0
    assert proposed["available_for_test_usd"] == 37.0
    assert proposed["fits_budget"] is False
    assert proposed["additional_budget_needed_usd"] == 19.0


def test_postman_inventory_selects_largest_test_that_settles_by_deadline():
    request, decision = _case("case_433")
    _, comparisons, _ = build_creative_and_comparisons(request, decision["candidates"], decision)
    proposed = next(c for c in comparisons if c.get("status") == "proposed")
    assert proposed["selected_inventory_slot"] == "accelerated"
    assert proposed["sample_size_per_arm"] == 16
    assert proposed["estimated_cost_usd"]["total"] == 22.0
    assert proposed["available_for_test_usd"] == 30.0
    assert proposed["estimated_result_date"] == "2026-02-25"
    assert proposed["fits_deadline"] is True


def test_signed_net_value_reservations_are_compared_as_nonrandomized_options():
    request, decision = _case("case_282")
    _, comparisons, _ = build_creative_and_comparisons(request, decision["candidates"], decision)
    option_comparison = next(c for c in comparisons if "not a randomized A/B test" in c.get("design_type", ""))
    assert len(option_comparison["arms"]) == 2
    assert "net value" in option_comparison["finding"]
    assert "secondary" in option_comparison["finding"]


def test_zero_only_followup_respects_eligibility_and_pending_evidence():
    request_zero, decision_zero = _case("case_55")
    assert conditional_followup_status(request_zero, decision_zero["candidates"]) is True
    request_pending, decision_pending = _case("case_83")
    assert conditional_followup_status(request_pending, decision_pending["candidates"]) is None


def test_signed_handoff_blocks_wrong_cover_language_and_attached_media():
    expected = {"case_241": "ad_211", "case_455": "ad_217", "case_570": "ad_12"}
    for case_id, permitted_ad in expected.items():
        _, decision = _case(case_id)
        assert decision["allocations"]
        assert {a["ad_id"] for a in decision["allocations"]} == {permitted_ad}
        assert all(c.get("creative_approval", {}).get("status") == "blocked" for c in decision["candidates"] if c["ad_id"] != permitted_ad and c["ad_id"] in {"ad_210", "ad_216", "ad_217", "ad_13"})


def test_ab_treatment_recommendation_uses_test_results_and_waits_on_pending_guardrail():
    request_better, decision_better = _case("case_196")
    creative_better, _, _ = build_creative_and_comparisons(request_better, decision_better["candidates"], decision_better)
    assert "improved the primary result" in creative_better[0]["proposed_change"]
    assert creative_better[0]["source_id"] == "ab-test_196"

    request_pending, decision_pending = _case("case_85")
    creative_pending, _, _ = build_creative_and_comparisons(request_pending, decision_pending["candidates"], decision_pending)
    assert "Hold the treatment until the secondary result settles" in creative_pending[0]["proposed_change"]
    assert creative_pending[0]["source_id"] == "ab-test_85"
