"""Net contribution scoring and allocation helpers.

This module consumes delivery evidence resolved by ``delivery_resolver`` and
explicitly supplied economic terms. It does not infer missing signed values
or reservation quotes from campaign data.

Historical placement value:
    confirmed_outcomes * (unit_contribution - incentive_per_outcome)
    - historical_spend

For a fixed-price reservation:
    projected_outcomes = floor(quote * historical_outcomes / historical_spend)
    reservation_value = projected_outcomes * (unit_contribution
                         - incentive_per_outcome) - quote

Each fixed-price option is a full-block alternative; the selector funds at
most one, and only when its value is positive.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
import re


_CENT = Decimal("0.01")


def _decimal(value, label, *, nonnegative=False):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} must be a finite number.")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{label} must be a finite number.") from exc
    if not result.is_finite() or (nonnegative and result < 0):
        raise ValueError(f"{label} must be finite" + (" and non-negative." if nonnegative else "."))
    return result


def _money(value, label, *, nonnegative=False):
    return _decimal(value, label, nonnegative=nonnegative).quantize(
        _CENT, rounding=ROUND_HALF_UP
    )


def _as_date(value, label):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a valid ISO date.") from exc


def _available_record(record, as_of, label):
    """Require explicit report/publication and effective dates for term evidence."""
    if not isinstance(record, dict) or record.get("value") is None:
        return False
    try:
        cutoff = _as_date(as_of, "as_of")
        reported = _as_date(record.get("reported_on"), f"{label}.reported_on")
        effective = _as_date(record.get("effective_on"), f"{label}.effective_on")
    except ValueError:
        return False
    return reported <= cutoff and effective <= cutoff


def signed_ad_limit_terms(candidate, as_of):
    """Read only explicitly signed economics from a resolved ad-limit row.

    The current SQLite schema stores signed account terms in ``ad_limits.reason``
    alongside the row's reported/effective dates. Other reason text is treated
    as a ceiling description, not a price or contribution value.
    """
    limit = candidate.get("ad_limit")
    record = limit.get("record") if isinstance(limit, dict) else None
    if not isinstance(record, dict):
        return None, None
    try:
        reported = _as_date(record.get("reported_on"), "ad limit reported_on")
        effective = _as_date(record.get("effective_on"), "ad limit effective_on")
        cutoff = _as_date(as_of, "as_of")
    except ValueError:
        return None, None
    if reported > cutoff or effective > cutoff:
        return None, None

    reason = record.get("reason") or ""
    contribution = None
    contribution_match = re.search(
        r"Contribution is \$([0-9]+(?:\.[0-9]+)?) per qualifying order",
        reason,
        re.IGNORECASE,
    )
    if contribution_match:
        contribution = {
            "value": contribution_match.group(1),
            "reported_on": record.get("reported_on"),
            "effective_on": record.get("effective_on"),
            "source_id": record.get("limit_id"),
        }

    reservation = None
    quote_match = re.search(
        r"Signed indivisible booking[^.]*?\$([0-9]+(?:\.[0-9]+)?) total",
        reason,
        re.IGNORECASE,
    )
    if not quote_match:
        quote_match = re.search(
            r"Signed account finance terms for this full \$([0-9]+(?:\.[0-9]+)?) booking",
            reason,
            re.IGNORECASE,
        )
    if quote_match:
        reservation = {
            "value": quote_match.group(1),
            "reported_on": record.get("reported_on"),
            "effective_on": record.get("effective_on"),
            "source_id": record.get("limit_id"),
        }

    return contribution, reservation


def _resolved_evidence_is_current(candidate, as_of):
    """Fail closed unless resolver outputs carry confirmed, cutoff-valid sources."""
    try:
        cutoff = _as_date(as_of, "as_of")
        delivered = _as_date(candidate.get("delivery_date"), "delivery_date")
    except ValueError:
        return False, "Delivery date or cutoff is unavailable."
    if delivered > cutoff:
        return False, "Delivery is after the evidence cutoff."

    outcome = candidate.get("outcome")
    secondary = candidate.get("secondary")
    if not isinstance(outcome, dict) or outcome.get("status") != "confirmed":
        return False, "Confirmed outcome evidence is required."
    if not isinstance(secondary, dict) or secondary.get("status") != "confirmed":
        return False, "Settled secondary evidence is required."
    if not isinstance(secondary.get("value_pct"), (int, float)):
        return False, "Confirmed secondary metric value is unavailable."
    if candidate.get("eligibility") != "eligible":
        return False, "Scope eligibility is not confirmed."
    guardrail = candidate.get("guardrail")
    if not isinstance(guardrail, dict) or guardrail.get("status") != "confirmed" or guardrail.get("meets_limit") is not True:
        return False, "The confirmed secondary guardrail is not satisfied."

    for evidence, label in ((outcome, "outcome"), (secondary, "secondary")):
        source = evidence.get("selected_report")
        if not isinstance(source, dict):
            return False, f"Selected {label} report is missing."
        try:
            reported = _as_date(source.get("reported_on"), f"{label}.reported_on")
        except ValueError:
            return False, f"Selected {label} report date is unavailable."
        if reported > cutoff:
            return False, f"Selected {label} report is after the evidence cutoff."

    try:
        count = _decimal(outcome.get("value"), "confirmed outcomes", nonnegative=True)
        spend = _money(candidate.get("historical_spend_usd"), "historical spend", nonnegative=True)
    except ValueError:
        return False, "Historical spend or outcome count is invalid."
    if count != count.to_integral_value() or spend <= 0:
        return False, "Positive historical spend and whole confirmed outcomes are required."
    return True, None


def _unit_value(request, candidate, contribution_terms, as_of):
    """Return a valid ad-specific signed term, falling back to uniform value."""
    ad_id = candidate.get("ad_id")
    db_term, _ = signed_ad_limit_terms(candidate, as_of)
    term = db_term or (contribution_terms or {}).get((candidate.get("scope_id"), ad_id)) or (contribution_terms or {}).get(ad_id)
    if term is not None:
        if not _available_record(term, as_of, f"contribution_terms[{ad_id}]"):
            return None
        try:
            return _money(term["value"], f"contribution for {ad_id}")
        except ValueError:
            return None
    uniform = request.get("outcome_value_usd")
    if uniform is None or uniform == "":
        return None
    try:
        return _money(uniform, "outcome_value_usd")
    except ValueError:
        return None


def _minimum_confirmed_outcomes(request):
    match = re.search(
        r"Require at least\s+(\d+)\s+confirmed outcomes",
        request.get("question", ""), re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


def evaluate_net_value(candidates, request, contribution_terms=None):
    """Score compliant historical placements and explicit fixed-price options.

    ``candidates`` are records returned by ``resolve_delivery_evidence``.
    ``contribution_terms`` maps ad IDs to explicit records with ``value``,
    ``reported_on``, and ``effective_on``. A candidate may additionally carry
    ``reservation_price_usd`` for a full-price alternative. No missing term is
    estimated. Returns deterministic two-decimal USD values and a ranked list.
    """
    as_of = request.get("as_of")
    try:
        cutoff = _as_date(as_of, "as_of")
        budget = _money(request.get("budget_usd"), "budget_usd", nonnegative=True)
        incentive = _money(request.get("incentive_cost_usd") or 0, "incentive_cost_usd", nonnegative=True)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc

    evaluated = []
    evaluated_candidates = []
    fixed_options = []
    fixed_price_mode = request.get("_fixed_price_required") is True or any("reservation_price_usd" in candidate for candidate in candidates)
    rejected = []
    min_confirmed = _minimum_confirmed_outcomes(request)

    for candidate in candidates:
        ready, reason = _resolved_evidence_is_current(candidate, as_of)
        if not ready or candidate.get("allocation_ready") is False:
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": reason or "Candidate is not allocation-ready."})
            continue
        if min_confirmed is not None and int(candidate["outcome"]["value"]) < min_confirmed:
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": f"Only {candidate['outcome']['value']} confirmed outcomes; {min_confirmed} are required."})
            continue

        unit_value = _unit_value(request, candidate, contribution_terms, as_of)
        if unit_value is None:
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "No confirmed, cutoff-valid unit contribution value."})
            continue

        outcomes = int(candidate["outcome"]["value"])
        spend = _money(candidate["historical_spend_usd"], "historical spend", nonnegative=True)
        unit_net = unit_value - incentive
        historical_net = (Decimal(outcomes) * unit_net - spend).quantize(_CENT, rounding=ROUND_HALF_UP)
        row = {
            "delivery_id": candidate.get("delivery_id"),
            "ad_id": candidate.get("ad_id"),
            "scope_id": candidate.get("scope_id"),
            "status": "confirmed",
            "historical_spend_usd": float(spend),
            "confirmed_outcomes": outcomes,
            "unit_contribution_usd": float(unit_value),
            "incentive_per_outcome_usd": float(incentive),
            "historical_net_value_usd": float(historical_net),
        }
        evaluated.append(row)
        evaluated_candidates.append(candidate)

        _, db_reservation = signed_ad_limit_terms(candidate, as_of)
        quote = candidate.get("reservation_price_usd")
        reservation_evidence = candidate.get("reservation_evidence")
        if quote is None and db_reservation:
            quote = db_reservation.get("value")
            reservation_evidence = db_reservation
        if quote is not None:
            try:
                quote = _money(quote, "reservation_price_usd", nonnegative=True)
            except ValueError:
                rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "Reservation price is invalid."})
                continue
            if not _available_record(reservation_evidence, as_of, "reservation_evidence"):
                rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "Reservation price lacks cutoff-valid published and effective evidence."})
                continue
            if quote > budget:
                rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "Reservation exceeds the request budget."})
                continue
            projected = int((quote * Decimal(outcomes) / spend).to_integral_value(rounding=ROUND_FLOOR))
            value = (Decimal(projected) * unit_net - quote).quantize(_CENT, rounding=ROUND_HALF_UP)
            fixed_options.append({
                "delivery_id": candidate.get("delivery_id"),
                "ad_id": candidate.get("ad_id"),
                "scope_id": candidate.get("scope_id"),
                "reservation_price_usd": float(quote),
                "projected_outcomes": projected,
                "net_value_usd": float(value),
                "secondary_value_pct": candidate.get("secondary", {}).get("value_pct"),
                "status": "confirmed",
                "_cap": candidate.get("max_allocatable_usd"),
            })

    if fixed_price_mode:
        feasible = []
        for option in fixed_options:
            try:
                cap = _money(option.pop("_cap"), "max_allocatable_usd", nonnegative=True)
            except ValueError:
                rejected.append({"delivery_id": option["delivery_id"], "reason": "Ad/scope spending authorization is unavailable."})
                continue
            if option["reservation_price_usd"] <= float(cap):
                feasible.append(option)
            else:
                rejected.append({"delivery_id": option["delivery_id"], "reason": "Reservation exceeds confirmed ad or scope authorization."})
        feasible.sort(key=lambda item: (-Decimal(str(item["net_value_usd"])), item.get("delivery_id") or ""))
        winner = feasible[0] if feasible and feasible[0]["net_value_usd"] > 0 else None
        allocations = [] if winner is None else [{
            "delivery_id": winner["delivery_id"], "ad_id": winner["ad_id"],
            "scope_id": winner["scope_id"], "allocation_usd": winner["reservation_price_usd"],
        }]
        allocated = Decimal(str(allocations[0]["allocation_usd"])) if allocations else Decimal("0.00")
        return {
            "status": "confirmed" if winner else ("declined" if feasible else "unavailable"),
            "mode": "fixed_price_alternatives",
            "evaluations": evaluated,
            "fixed_price_options": feasible,
            "allocations": allocations,
            "allocated_budget_usd": float(allocated),
            "unallocated_budget_usd": float((budget - allocated).quantize(_CENT)),
            "rejected_candidates": rejected,
            "reason": (
                None if winner else
                "Every confirmed fixed-price alternative has non-positive net value; budget remains unallocated."
                if feasible else
                "No fixed-price alternative has complete cutoff-valid evidence and spending authorization."
            ),
        }

    # Variable placements are ranked by expected incremental net value per
    # dollar, using confirmed historical outcome rate. Spend is capped by the
    # confirmed resolver authorization and shared scope ceiling.
    ranked = []
    for row, candidate in zip(evaluated, evaluated_candidates):
        try:
            cap = _money(candidate.get("max_allocatable_usd"), "max_allocatable_usd", nonnegative=True)
            spend = _money(candidate.get("historical_spend_usd"), "historical spend", nonnegative=True)
            rate = Decimal(row["confirmed_outcomes"]) / spend
            margin_per_dollar = rate * (Decimal(str(row["unit_contribution_usd"])) - incentive) - Decimal("1")
        except (ValueError, InvalidOperation, ZeroDivisionError):
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "Confirmed ad and scope spending authorization is unavailable."})
            continue
        if candidate.get("allocation_ready") is False or cap <= 0 or margin_per_dollar <= 0:
            continue
        ranked.append((margin_per_dollar, row, candidate, cap))

    ranked.sort(key=lambda item: (-item[0], item[1].get("delivery_id") or ""))
    remaining = budget
    scope_remaining = {}
    ad_remaining = {}
    invalid_scopes = set()
    for _, row, candidate, _ in ranked:
        scope_id = candidate.get("scope_id")
        try:
            scope_cap = _money(candidate.get("scope_max_spend_usd"), "scope_max_spend_usd", nonnegative=True)
        except ValueError:
            invalid_scopes.add(scope_id)
            rejected.append({"delivery_id": row["delivery_id"], "reason": "Confirmed scope spending authorization is unavailable."})
            continue
        # Use the strictest supplied ceiling for a shared scope. This is safe
        # even if the input records disagree and independent of their order.
        scope_remaining[scope_id] = min(scope_remaining.get(scope_id, scope_cap), scope_cap)
        slot = (candidate.get("scope_id"), candidate.get("ad_id"))
        ad_remaining[slot] = min(ad_remaining.get(slot, cap), cap)
    for scope_id in invalid_scopes:
        scope_remaining.pop(scope_id, None)

    allocations = []
    for margin, row, candidate, cap in ranked:
        if remaining <= 0:
            break
        scope_id = candidate.get("scope_id")
        if scope_id not in scope_remaining:
            continue
        slot = (scope_id, candidate.get("ad_id"))
        amount = min(remaining, ad_remaining[slot], scope_remaining[scope_id])
        if amount <= 0:
            continue
        allocations.append({"delivery_id": row["delivery_id"], "ad_id": row["ad_id"], "scope_id": scope_id, "allocation_usd": float(amount)})
        remaining = (remaining - amount).quantize(_CENT)
        scope_remaining[scope_id] = (scope_remaining[scope_id] - amount).quantize(_CENT)
        ad_remaining[slot] = (ad_remaining[slot] - amount).quantize(_CENT)
    allocated = (budget - remaining).quantize(_CENT)
    return {
        "status": "confirmed" if allocations else ("declined" if evaluated else "unavailable"),
        "mode": "historical_rate",
        "evaluations": evaluated,
        "allocations": allocations,
        "allocated_budget_usd": float(allocated),
        "unallocated_budget_usd": float(remaining),
        "rejected_candidates": rejected,
        "reason": (
            None if allocations else
            "No placement has positive projected net contribution per dollar; budget remains unallocated."
            if evaluated else
            "No placement has complete cutoff-valid contribution, outcome, guardrail, and spending evidence."
        ),
    }
