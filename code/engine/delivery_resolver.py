
import math

from data.database import fetch_all

from data.evidence import (
    get_outcome_reports,
    get_secondary_reports,
    get_scope_ad_limits,
)
from engine.evidence_rules import (
    classify_scope,
    resolve_outcome_reports,
    resolve_secondary_reports,
    resolve_ad_limit,
)
from engine.performance import (
    calculate_cost_per_outcome,
    calculate_budget_capacity,
    evaluate_secondary_limit,
)


def valid_money(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _creative_clearance(ad_id, ad_limit):
    """Apply explicit, machine-checkable creative restrictions in a signed handoff."""
    record = (ad_limit or {}).get("record") or {}
    reason = record.get("reason") or ""
    if not reason:
        return {"status": "unrestricted", "reason": None}
    rows = fetch_all("ads", "SELECT ad_copy, media_path FROM ads WHERE ad_id = ?", (ad_id,))
    if not rows:
        return {"status": "unavailable", "reason": "Ad creative record is missing."}
    copy = rows[0].get("ad_copy") or ""
    media = rows[0].get("media_path") or ""
    low = reason.casefold()
    issues = []
    if "send no attached image or video" in low and media:
        issues.append("Signed handoff requires a caption-only placement, but this ad has an attached media asset.")
    if "only the english body copy" in low and _has_telugu_script(copy):
        issues.append("Signed handoff permits English body copy only, but this ad's catalog copy uses Telugu script.")
    if "requires the offer explanation in telugu body copy" in low and not _has_telugu_script(copy):
        issues.append("Signed handoff requires Telugu body copy, but this ad's catalog copy does not contain Telugu script.")
    if "visible cover must be the general edition" in low and ("finserv" in media.casefold() or "financial services" in copy.casefold()):
        issues.append("Signed handoff requires the general guide cover, but this ad links to the financial-services asset.")
    return {"status": "blocked" if issues else "confirmed", "reason": "; ".join(issues) if issues else None}


def _has_telugu_script(value):
    return any("\u0c00" <= char <= "\u0c7f" for char in value)


def resolve_delivery_evidence(
    delivery: dict,
    scope: dict,
    request: dict,
) -> dict:
    """Resolve delivery evidence and applicable spending ceilings."""

    delivery_id = delivery["delivery_id"]
    ad_id = delivery["ad_id"]
    as_of = request["as_of"]

    eligibility = classify_scope(scope)

    outcomes = get_outcome_reports(
        delivery_id,
        request["success_event"],
    )
    outcome = resolve_outcome_reports(outcomes, as_of)

    reports = get_secondary_reports(
        delivery_id,
        request["secondary_metric"],
    )
    secondary = resolve_secondary_reports(
        reports,
        as_of,
        delivery.get("delivery_date"),
    )

    guardrail = evaluate_secondary_limit(
        secondary,
        request["secondary_operator"],
        float(request["secondary_limit_pct"]),
    )

    # Resolve ad-specific limits.
    limits = get_scope_ad_limits(scope["scope_id"], ad_id)
    ad_limit = resolve_ad_limit(limits, as_of)

    if not limits:
        # No ad-specific record means no additional ad-specific cap.
        ad_capacity = {
            "status": "not_applicable",
            "max_allocatable_usd": None,
            "reason": "No ad-specific limit record exists.",
        }
    else:
        # Existing records must resolve to a valid current monetary limit.
        ad_capacity = calculate_budget_capacity(ad_limit)

    # Read the scope-level monetary ceiling.
    scope_cap = scope.get("max_spend_usd")

    if not valid_money(scope_cap):
        scope_cap = None

    ad_cap = ad_capacity.get("max_allocatable_usd")

    # Apply whichever confirmed monetary ceilings are available.
    applicable_caps = [
        cap
        for cap in (scope_cap, ad_cap)
        if valid_money(cap)
    ]

    max_allocatable = (
        min(applicable_caps)
        if applicable_caps
        else None
    )

    cpo = calculate_cost_per_outcome(
        delivery.get("spend_usd"),
        outcome,
    )

    reasons = []
    creative_approval = _creative_clearance(ad_id, ad_limit)
    if creative_approval.get("status") == "blocked":
        reasons.append(creative_approval["reason"])

    if eligibility != "eligible":
        reasons.append("Scope is not confirmed eligible.")

    if outcome.get("status") != "confirmed":
        reasons.append("Primary outcome evidence is not confirmed.")
    elif outcome.get("value", 0) <= 0:
        reasons.append("No positive confirmed outcomes.")

    if guardrail.get("status") != "confirmed":
        reasons.append("Secondary guardrail evidence is not confirmed.")
    elif guardrail.get("meets_limit") is not True:
        reasons.append("Secondary guardrail is not satisfied.")

    # An absent record is different from an existing unresolved record.
    if limits and ad_capacity.get("status") != "confirmed":
        reasons.append(
            "Existing ad-specific limit evidence is not confirmed."
        )

    if ad_capacity.get("status") == "blocked":
        reasons.append("Ad placement has no remaining capacity.")

    if max_allocatable is not None and max_allocatable <= 0:
        reasons.append("Maximum allocatable spend is zero.")

    allocation_ready = len(reasons) == 0

    return {
        "delivery_id": delivery_id,
        "ad_id": ad_id,
        "scope_id": scope["scope_id"],
        "eligibility": eligibility,
        "delivery_date": delivery.get("delivery_date"),
        "historical_spend_usd": delivery.get("spend_usd"),
        "outcome": outcome,
        "secondary": secondary,
        "guardrail": guardrail,
        "cost_per_outcome": cpo,
        "scope_max_spend_usd": scope_cap,
        "ad_max_spend_usd": ad_cap,
        "max_allocatable_usd": max_allocatable,
        "ad_limit": ad_limit,
        "creative_approval": creative_approval,
        "ad_capacity": ad_capacity,
        "allocation_ready": allocation_ready,
        "allocation_reasons": reasons,
    }
