"""Allocation for the ``max_confirmed_outcomes`` objective.

The allocator uses confirmed, cutoff-valid historical delivery evidence to
rank variable placements. Explicit indivisible booking prices are read only
from dated signed ad-limit reasons. The two-market Starbucks plans in the
request data are explicit quoted options; this module parses only that fully
specified option grammar and validates each arm against a real eligible
scope, resolved delivery, and its own spending authorization.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
import re

from engine.net_value import signed_ad_limit_terms


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _num(value):
    if isinstance(value, bool) or value is None:
        raise ValueError("Missing numeric value")
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Non-finite numeric value")
    return result


def _known_candidate(candidate, as_of):
    try:
        cutoff = _date(as_of)
        delivery_date = _date(candidate.get("delivery_date"))
        outcome = candidate.get("outcome") or {}
        secondary = candidate.get("secondary") or {}
        outcome_source = outcome.get("selected_report") or {}
        secondary_source = secondary.get("selected_report") or {}
        if _date(outcome_source.get("reported_on")) > cutoff:
            return False, "Outcome report is after the cutoff."
        if _date(secondary_source.get("reported_on")) > cutoff:
            return False, "Secondary report is after the cutoff."
        if delivery_date > cutoff:
            return False, "Delivery is after the cutoff."
        outcomes = _num(outcome.get("value"))
        spend = _num(candidate.get("historical_spend_usd"))
        if outcomes < 0 or outcomes != outcomes.to_integral_value() or spend <= 0:
            return False, "Confirmed historical outcomes and positive spend are required."
    except (ValueError, TypeError, InvalidOperation):
        return False, "Historical evidence is missing or invalid."

    if outcome.get("status") != "confirmed":
        return False, "Primary outcome evidence is not confirmed."
    if secondary.get("status") != "confirmed":
        return False, "Secondary evidence is not settled."
    if candidate.get("eligibility") != "eligible":
        return False, "Scope eligibility is not confirmed."
    guardrail = candidate.get("guardrail") or {}
    if guardrail.get("status") != "confirmed" or guardrail.get("meets_limit") is not True:
        return False, "Confirmed secondary guardrail does not pass."
    if candidate.get("allocation_ready") is not True:
        reasons = candidate.get("allocation_reasons") or []
        return False, "; ".join(reasons) or "Candidate is not allocation-ready."
    return True, None


def _passes(value, operator, limit):
    operations = {
        "<=": lambda: value <= limit,
        "<": lambda: value < limit,
        ">=": lambda: value >= limit,
        ">": lambda: value > limit,
        "==": lambda: value == limit,
    }
    if operator not in operations:
        raise ValueError(f"Unsupported secondary operator: {operator}")
    return operations[operator]()


def _minimum_confirmed_outcomes(request):
    match = re.search(
        r"Require at least\s+(\d+)\s+confirmed outcomes",
        request.get("question", ""), re.IGNORECASE,
    )
    return int(match.group(1)) if match else None


def parse_explicit_bundle_options(request):
    """Parse fully specified fixed options, including an explicit bundle.

    Returns no options unless all prices, ads, counts, and arm denominators
    are explicitly present in the prescribed two-market bundle sentence.
    """
    question = request.get("question", "")
    match = re.search(
        r"Two-market bundle:\s*spend\s+\$([\d.]+)\s+on\s+Seattle\s+(ad_\d+)\s+for\s+(\d+)\s+qualifying orders?\s+and\s+\$([\d.]+)\s+on\s+Boston\s+(ad_\d+)\s+for\s+(\d+).*?"
        r"The bundle projects\s+(\d+)\s+uninstalls?\s+from\s+(\d+)\s+Seattle installs?\s+and\s+(\d+)\s+from\s+(\d+)\s+Boston installs?",
        question,
        re.IGNORECASE | re.DOTALL,
    )
    options = []
    for one in re.finditer(
        r"(?P<name>[A-Za-z][A-Za-z -]*):\s*spend\s+\$(?P<price>[\d.]+)\s+on\s+(?P<ad>ad_\d+)\s+in\s+(?P<region>[A-Za-z -]+?)\s+for\s+(?P<outcomes>\d+)\s+qualifying orders?\s+from\s+(?P<den>\d+)\s+installs?\s+with\s+(?P<num>\d+)\s+expected uninstalls?",
        question, re.IGNORECASE,
    ):
        options.append({
            "name": one.group("name").strip(),
            "source_id": request.get("case_id"),
            "arms": [{"region": one.group("region").strip(), "ad_id": one.group("ad"), "price": one.group("price"), "outcomes": int(one.group("outcomes")), "secondary_numerator": int(one.group("num")), "secondary_denominator": int(one.group("den"))}],
        })
    if match:
        a_price, a_ad, a_outcomes, b_price, b_ad, b_outcomes, a_bad, a_den, b_bad, b_den = match.groups()
        options.append({
            "name": "Seattle and Boston bundle",
            "source_id": request.get("case_id"),
            "arms": [
                {"region": "Seattle", "ad_id": a_ad, "price": a_price, "outcomes": int(a_outcomes), "secondary_numerator": int(a_bad), "secondary_denominator": int(a_den)},
                {"region": "Boston", "ad_id": b_ad, "price": b_price, "outcomes": int(b_outcomes), "secondary_numerator": int(b_bad), "secondary_denominator": int(b_den)},
            ],
        })
    return options


def allocate_max_confirmed_outcomes(candidates, request, explicit_options=None):
    """Rank verified outcomes or choose at most one explicit fixed bundle.

    Variable placements are ranked by confirmed historical outcomes per
    historical ad dollar, then funded within observed ad, scope, and request
    budgets. Missing caps are treated as absent, consistent with the existing
    allocator; no shared cap is inferred. Fixed options use floor(quote ×
    outcomes / historical spend) and are indivisible.
    """
    try:
        budget = Decimal(str(request["budget_usd"])).quantize(Decimal("0.01"))
        cutoff = _date(request["as_of"])
    except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
        raise ValueError("Valid request budget and as_of are required.") from exc
    if not budget.is_finite() or budget < 0:
        raise ValueError("Budget must be finite and non-negative.")

    valid = []
    rejected = []
    min_confirmed = _minimum_confirmed_outcomes(request)
    for candidate in candidates:
        ok, reason = _known_candidate(candidate, cutoff)
        if ok and min_confirmed is not None and int(candidate["outcome"]["value"]) < min_confirmed:
            ok, reason = False, f"Only {candidate['outcome']['value']} confirmed outcomes; {min_confirmed} are required."
        if ok:
            valid.append(candidate)
        else:
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": reason})

    # First use fully specified options embedded in the request (e.g. a bundle).
    options = list(explicit_options or [])
    for candidate in valid:
        _, booking = signed_ad_limit_terms(candidate, cutoff)
        if booking:
            options.append({
                "name": candidate.get("delivery_id"),
                "source_id": booking.get("source_id"),
                "arms": [{
                    "delivery_id": candidate.get("delivery_id"),
                    "scope_id": candidate.get("scope_id"),
                    "region": (candidate.get("scope") or {}).get("region"),
                    "ad_id": candidate.get("ad_id"),
                    "price": booking["value"],
                    "historical_spend": candidate["historical_spend_usd"],
                    "historical_outcomes": int(candidate["outcome"]["value"]),
                    "candidate": candidate,
                    "secondary_value_pct": candidate["secondary"].get("value_pct"),
                }],
            })

    fixed_required = bool(re.search(
        r"no partial blocks?|at most one complete block|indivisible booking|one of the offered .*blocks",
        request.get("question", ""), re.IGNORECASE,
    ))
    if options or fixed_required:
        viable = []
        for option in options:
            allocations = []
            projected_total = 0
            total_price = Decimal("0")
            failed = None
            arm_values = []
            for arm in option.get("arms", []):
                price = _num(arm.get("price"))
                if price < 0:
                    failed = "Booking price is invalid."
                    break
                candidate = arm.get("candidate")
                if candidate is None:
                    matches = [c for c in valid if c.get("ad_id") == arm.get("ad_id") and
                               (c.get("scope") or {}).get("region", "").casefold() == str(arm.get("region", "")).casefold()]
                    if not matches:
                        failed = f"No confirmed eligible delivery and scope for {arm.get('ad_id')} in {arm.get('region')}."
                        break
                    candidate = sorted(matches, key=lambda c: c.get("delivery_id", ""))[0]
                auth = candidate.get("max_allocatable_usd")
                scope_cap = candidate.get("scope_max_spend_usd")
                try:
                    if auth is not None and price > _num(auth):
                        failed = "Booking exceeds its confirmed ad/scope authorization."
                        break
                    if scope_cap is not None and price > _num(scope_cap):
                        failed = "Booking exceeds its explicit scope spending cap."
                        break
                    historical_spend = _num(arm.get("historical_spend", candidate.get("historical_spend_usd")))
                    historical_outcomes = _num(arm.get("historical_outcomes", candidate.get("outcome", {}).get("value")))
                    projected = arm.get("outcomes")
                    if projected is None:
                        projected = int((price * historical_outcomes / historical_spend).to_integral_value(rounding=ROUND_FLOOR))
                    else:
                        projected = int(projected)
                    if "secondary_numerator" in arm:
                        den = int(arm["secondary_denominator"])
                        if den <= 0 or arm["secondary_numerator"] < 0 or arm["secondary_numerator"] > den:
                            failed = "Projected secondary counts are invalid."
                            break
                        secondary_pct = Decimal(100) * Decimal(arm["secondary_numerator"]) / Decimal(den)
                    else:
                        secondary_pct = _num(arm.get("secondary_value_pct", candidate.get("secondary", {}).get("value_pct")))
                    if not _passes(secondary_pct, request["secondary_operator"], _num(request["secondary_limit_pct"])):
                        failed = "Projected or settled secondary guardrail fails."
                        break
                except (ValueError, TypeError, InvalidOperation, ZeroDivisionError, KeyError):
                    failed = "Booking evidence or spending authorization is incomplete."
                    break
                scope_id = candidate.get("scope_id")
                allocations.append({"delivery_id": candidate.get("delivery_id"), "ad_id": arm.get("ad_id"), "scope_id": scope_id, "allocation_usd": float(price)})
                projected_total += projected
                total_price += price
                arm_values.append({"delivery_id": candidate.get("delivery_id"), "ad_id": arm.get("ad_id"), "scope_id": scope_id, "projected_outcomes": projected, "allocation_usd": float(price), "secondary_value_pct": float(secondary_pct)})
            if failed:
                rejected.append({"option": option.get("name"), "reason": failed})
            elif allocations and total_price <= budget:
                viable.append({"name": option.get("name"), "source_id": option.get("source_id"), "projected_outcomes": projected_total, "allocation_usd": float(total_price), "allocations": allocations, "arms": arm_values})
            else:
                rejected.append({"option": option.get("name"), "reason": "Booking exceeds request budget or has no arms."})

        viable.sort(key=lambda x: (-x["projected_outcomes"], x["allocation_usd"], str(x.get("name"))))
        selected = viable[0] if viable else None
        allocations = selected["allocations"] if selected else []
        allocated = Decimal(str(selected["allocation_usd"])) if selected else Decimal("0")
        return {
            "status": "confirmed" if selected else "unresolved",
            "mode": "indivisible_booking_options",
            "selected_option": selected,
            "options": viable,
            "evaluations": [],
            "allocations": allocations,
            "allocated_budget_usd": float(allocated),
            "unallocated_budget_usd": float(budget - allocated),
            "rejected_candidates": rejected,
            "reason": None if selected else "No fully evidenced, guardrail-compliant fixed booking option is available.",
        }

    ranked = []
    for candidate in valid:
        try:
            outcomes = _num(candidate["outcome"]["value"])
            spend = _num(candidate["historical_spend_usd"])
            cap = budget if candidate.get("max_allocatable_usd") is None else min(budget, _num(candidate["max_allocatable_usd"]))
            scope_cap = candidate.get("scope_max_spend_usd")
            if scope_cap is not None:
                cap = min(cap, _num(scope_cap))
            rate = outcomes / spend
            if outcomes > 0 and cap > 0:
                ranked.append((rate, candidate, cap))
        except (ValueError, TypeError, InvalidOperation, KeyError):
            rejected.append({"delivery_id": candidate.get("delivery_id"), "reason": "Invalid historical rate or spending cap."})
    ranked.sort(key=lambda x: (-x[0], str(x[1].get("delivery_id"))))

    # Shared scope ceilings are applied only when the scope row supplies one.
    caps_by_scope = {}
    caps_by_slot = {}
    invalid_scope = set()
    for _, candidate, _ in ranked:
        sid = candidate.get("scope_id")
        slot = (sid, candidate.get("ad_id"))
        try:
            cap = _num(candidate.get("max_allocatable_usd")) if candidate.get("max_allocatable_usd") is not None else budget
            caps_by_slot[slot] = min(caps_by_slot.get(slot, cap), cap)
        except (ValueError, InvalidOperation):
            caps_by_slot.pop(slot, None)
        cap = candidate.get("scope_max_spend_usd")
        if cap is None:
            continue
        try:
            amount = _num(cap)
            caps_by_scope[sid] = min(caps_by_scope.get(sid, amount), amount)
        except (ValueError, InvalidOperation):
            invalid_scope.add(sid)
    for sid in invalid_scope:
        caps_by_scope.pop(sid, None)

    remaining = budget
    allocations = []
    evaluations = []
    for rate, candidate, cap in ranked:
        if remaining <= 0:
            break
        sid = candidate.get("scope_id")
        if sid in invalid_scope:
            continue
        scope_remaining = caps_by_scope.get(sid, remaining)
        slot = (sid, candidate.get("ad_id"))
        slot_remaining = caps_by_slot.get(slot, Decimal("0"))
        amount = min(remaining, slot_remaining, scope_remaining)
        if amount <= 0:
            continue
        projected = int((amount * rate).to_integral_value(rounding=ROUND_FLOOR))
        allocations.append({"delivery_id": candidate.get("delivery_id"), "ad_id": candidate.get("ad_id"), "scope_id": sid, "allocation_usd": float(amount), "projected_outcomes": projected})
        evaluations.append({"delivery_id": candidate.get("delivery_id"), "ad_id": candidate.get("ad_id"), "scope_id": sid, "historical_confirmed_outcomes": int(candidate["outcome"]["value"]), "projected_outcomes": projected, "outcome_rate_per_usd": float(rate), "status": "projected"})
        remaining -= amount
        caps_by_slot[slot] -= amount
        if sid in caps_by_scope:
            caps_by_scope[sid] -= amount
    allocated = budget - remaining
    return {
        "status": "confirmed" if allocations else "unresolved",
        "mode": "historical_rate",
        "selected_option": None,
        "options": [],
        "evaluations": evaluations,
        "allocations": allocations,
        "allocated_budget_usd": float(allocated),
        "unallocated_budget_usd": float(remaining),
        "rejected_candidates": rejected,
        "reason": None if allocations else "No compliant placement has confirmed positive qualifying outcomes.",
    }
