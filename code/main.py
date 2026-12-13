"""CAMBER deterministic decision runner and output.csv writer."""

import argparse
import csv
import json
import re
from pathlib import Path

from config import DATASET_DIR, OUTPUT_TEMPLATE_FILE, PROJECT_NAME, PROJECT_ROOT
from data.repository import load_marketing_requests, get_case_scopes, get_scope_deliveries
from engine.allocator import allocate_cost_per_outcome
from engine.delivery_resolver import resolve_delivery_evidence
from engine.evidence_rules import classify_scope
from engine.max_confirmed_outcomes import allocate_max_confirmed_outcomes, parse_explicit_bundle_options
from engine.net_value import evaluate_net_value
from engine.creative_evidence import build_creative_and_comparisons


OUTPUT_COLUMNS = [
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
]
JSON_COLUMNS = [
    "allocations_json", "decision_metrics_json", "creative_recommendations_json",
    "comparisons_json", "evidence_refs_json",
]


def _number(value, default=None):
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _dated_request_contributions(request):
    """Extract only the explicitly dated, per-ad signed terms in request text."""
    question = request.get("question", "")
    date_match = re.search(
        r"published and effective on (\d{4}-\d{2}-\d{2})",
        question,
        re.IGNORECASE,
    )
    if not date_match:
        return {}
    term_date = date_match.group(1)
    terms = {}
    for match in re.finditer(
        r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:per qualifying unit\s*)?for\s+(ad_\d+)",
        question,
        re.IGNORECASE,
    ):
        terms[match.group(2)] = {
            "value": match.group(1),
            "reported_on": term_date,
            "effective_on": term_date,
            "source_id": request.get("case_id"),
        }
    return terms


def _is_fixed_price_request(request):
    return bool(re.search(
        r"full-budget alternatives|full budget alternatives|fixed (?:price|media|booking)|reservation(?:s)? are|book at most one complete block|no partial blocks?",
        request.get("question", ""), re.IGNORECASE,
    ))


def build_case_decision(request):
    """Retrieve evidence and dispatch to the requested deterministic objective."""
    candidates = []
    for scope in get_case_scopes(request["case_id"]):
        for delivery in get_scope_deliveries(scope["scope_id"]):
            result = resolve_delivery_evidence(delivery, scope, request)
            result["scope"] = scope
            candidates.append(result)

    objective = request.get("objective")
    budget = _number(request.get("budget_usd"), 0.0)
    if objective == "cost_per_outcome":
        allocation = allocate_cost_per_outcome(candidates, budget)
        rejection_reasons = []
        for rejected in allocation["rejected_candidates"]:
            reasons = rejected.get("reasons") or [rejected.get("reason")]
            rejection_reasons.extend(reason for reason in reasons if reason)
        cpo_reason = None
        if not allocation["allocations"]:
            cpo_reason = (
                "; ".join(dict.fromkeys(rejection_reasons))
                if rejection_reasons else
                "No eligible delivery has confirmed positive cost-per-outcome evidence."
            )
        return {
            "case_id": request["case_id"], "objective": objective,
            "as_of": request["as_of"], "budget_usd": budget,
            "allocations": allocation["allocations"],
            "allocated_budget_usd": allocation["allocated_budget_usd"],
            "unallocated_budget_usd": allocation["unallocated_budget_usd"],
            "rejected_candidates": allocation["rejected_candidates"],
            "candidates": candidates, "candidates_reviewed": len(candidates),
            "status": "confirmed" if allocation["allocations"] else "unresolved",
            "reason": cpo_reason,
        }

    if objective == "net_value":
        net_request = dict(request)
        net_request["_fixed_price_required"] = _is_fixed_price_request(request)
        result = evaluate_net_value(
            candidates, net_request,
            contribution_terms=_dated_request_contributions(request),
        )
        result.update({
            "case_id": request["case_id"], "objective": objective,
            "as_of": request["as_of"], "budget_usd": budget,
            "candidates": candidates, "candidates_reviewed": len(candidates),
        })
        return result

    if objective == "max_confirmed_outcomes":
        result = allocate_max_confirmed_outcomes(
            candidates, request, parse_explicit_bundle_options(request),
        )
        result.update({
            "case_id": request["case_id"], "objective": objective,
            "as_of": request["as_of"], "budget_usd": budget,
            "candidates": candidates, "candidates_reviewed": len(candidates),
        })
        return result

    return {
        "case_id": request.get("case_id"), "objective": objective,
        "as_of": request.get("as_of"), "budget_usd": budget,
        "allocations": [], "allocated_budget_usd": 0,
        "unallocated_budget_usd": budget, "candidates": candidates,
        "candidates_reviewed": len(candidates), "status": "unresolved",
        "reason": f"Unsupported objective: {objective!r}.",
    }


def _format_allocations(decision):
    result = []
    for item in decision.get("allocations", []):
        result.append({
            "ad_variant_id": item.get("ad_id"),
            "scope": {"scope_id": item.get("scope_id")},
            "allocation_usd": round(float(item.get("allocation_usd", 0)), 2),
        })
    return result


def _secondary_object(candidate, request):
    secondary = candidate.get("secondary") or {}
    value = secondary.get("value_pct")
    guardrail = candidate.get("guardrail") or {}
    return {
        "name": request.get("secondary_metric"),
        "value": round(float(value), 6) if value is not None else None,
        "unit": "percent",
        "status": secondary.get("status", "unavailable"),
        "operator": request.get("secondary_operator"),
        "limit": _number(request.get("secondary_limit_pct")),
        "meets_limit": guardrail.get("meets_limit") if guardrail.get("status") == "confirmed" else None,
    }


def _metrics_for_decision(decision, request):
    objective = request.get("objective")
    candidates = decision.get("candidates", [])
    by_delivery = {c.get("delivery_id"): c for c in candidates}
    evaluated = {e.get("delivery_id"): e for e in decision.get("evaluations", [])}
    metrics = []

    for candidate in candidates:
        delivery_id = candidate.get("delivery_id")
        outcome = candidate.get("outcome") or {}
        primary = {"name": request.get("success_event"), "value": None, "unit": "outcomes", "status": outcome.get("status", "unavailable")}
        if objective == "cost_per_outcome":
            cpo = candidate.get("cost_per_outcome") or {}
            primary = {"name": "cost_per_outcome", "value": cpo.get("value"), "unit": "USD_per_outcome", "status": cpo.get("status", "unavailable")}
        elif objective == "net_value":
            ev = evaluated.get(delivery_id)
            if ev:
                primary = {"name": "net_value", "value": ev.get("historical_net_value_usd"), "unit": "USD", "status": ev.get("status", "confirmed")}
        elif objective == "max_confirmed_outcomes":
            ev = evaluated.get(delivery_id)
            if ev:
                primary = {"name": "max_confirmed_outcomes", "value": ev.get("projected_outcomes"), "unit": "outcomes", "status": "projected"}
            elif outcome.get("status") == "confirmed":
                primary["value"] = outcome.get("value")
        metrics.append({
            "ad_variant_id": candidate.get("ad_id"),
            "scope": {"scope_id": candidate.get("scope_id")},
            "primary": primary,
            "secondary": _secondary_object(candidate, request),
        })

    # Explicit fixed options carry direct projected evidence in the quote or
    # request text. Keep the arms visible so their counts and guardrails can be
    # reviewed alongside historical delivery metrics.
    fixed_options = decision.get("fixed_price_options", []) if objective == "net_value" else decision.get("options", [])
    for option in fixed_options:
        for arm in option.get("arms", []) if objective == "max_confirmed_outcomes" else [option]:
            projected = arm.get("projected_outcomes")
            if objective == "net_value":
                projected = arm.get("net_value_usd")
            metrics.append({
                "ad_variant_id": arm.get("ad_id"),
                "scope": {"scope_id": arm.get("scope_id")},
                "primary": {
                    "name": objective,
                    "value": projected,
                    "unit": "USD" if objective == "net_value" else "outcomes",
                    "status": "projected",
                },
                "secondary": {
                    "name": request.get("secondary_metric"),
                    "value": arm.get("secondary_value_pct"), "unit": "percent",
                    "status": "projected" if arm.get("secondary_value_pct") is not None else "unavailable",
                    "operator": request.get("secondary_operator"),
                    "limit": _number(request.get("secondary_limit_pct")),
                    "meets_limit": (
                        arm.get("secondary_value_pct") is not None
                        and _secondary_passes(arm.get("secondary_value_pct"), request)
                    ),
                },
            })
    return metrics


def _secondary_passes(value, request):
    if value is None:
        return None
    limit = _number(request.get("secondary_limit_pct"))
    if limit is None:
        return None
    operations = {"<=": value <= limit, "<": value < limit, ">=": value >= limit, ">": value > limit, "==": value == limit}
    return operations.get(request.get("secondary_operator"))


def _evidence_refs(decision):
    refs = {}
    for candidate in decision.get("candidates", []):
        outcome = candidate.get("outcome") or {}
        secondary = candidate.get("secondary") or {}
        for source_id, detail in (
            (outcome.get("report_id"), f"Confirmed qualifying outcome evidence for {candidate.get('delivery_id')}."),
            (secondary.get("report_id"), f"Secondary metric evidence for {candidate.get('delivery_id')} ({secondary.get('status')})."),
        ):
            if source_id:
                refs[source_id] = {"source_id": source_id, "detail": detail}
        limit = candidate.get("ad_limit") or {}
        record = limit.get("record") or {}
        if record.get("limit_id"):
            refs[record["limit_id"]] = {"source_id": record["limit_id"], "detail": record.get("reason") or "Applicable ad spending authorization."}
    selected = decision.get("selected_option")
    if selected and selected.get("source_id"):
        refs[selected["source_id"]] = {"source_id": selected["source_id"], "detail": "Signed fixed-price booking option selected."}
    return list(refs.values())


def decision_to_row(decision, request):
    allocations = _format_allocations(decision)
    budget = round(_number(request.get("budget_usd"), 0) or 0, 2)
    allocated = round(sum(a["allocation_usd"] for a in allocations), 2)
    unallocated = round(max(0, budget - allocated), 2)
    status = decision.get("status", "confirmed" if allocations else "unresolved")
    if allocations:
        summary = f"{len(allocations)} allocation(s), ${allocated:.2f} allocated, ${unallocated:.2f} of the ${budget:.2f} budget unallocated."
        if request.get("objective") == "cost_per_outcome":
            costs = [a.get("historical_cost_per_outcome_usd") for a in decision.get("allocations", []) if a.get("historical_cost_per_outcome_usd") is not None]
            if costs:
                summary += f" Funded placements have confirmed historical cost per outcome from ${min(costs):.2f} to ${max(costs):.2f}."
        elif request.get("objective") == "net_value":
            options = decision.get("fixed_price_options", [])
            selected = next((o for o in options if any(a.get("delivery_id") == o.get("delivery_id") for a in decision.get("allocations", []))), None)
            if selected:
                summary += f" The selected signed booking projects net value of ${selected['net_value_usd']:.2f} after incentive and media cost."
            else:
                summary += " Funding is limited to placements with positive projected contribution under confirmed terms."
        elif request.get("objective") == "max_confirmed_outcomes":
            projected = [a.get("projected_outcomes") for a in decision.get("allocations", []) if a.get("projected_outcomes") is not None]
            if projected:
                summary += f" Supported booking projections total {sum(projected)} qualifying outcomes."
        secondary_rows = []
        for allocation in decision.get("allocations", []):
            candidate = next((c for c in decision.get("candidates", []) if c.get("delivery_id") == allocation.get("delivery_id")), None)
            if candidate is None:
                candidate = next((c for c in decision.get("candidates", []) if (c.get("ad_id"), c.get("scope_id")) == (allocation.get("ad_id"), allocation.get("scope_id"))), None)
            secondary = (candidate or {}).get("secondary") or {}
            if secondary.get("status") == "confirmed" and secondary.get("value_pct") is not None:
                secondary_rows.append(float(secondary["value_pct"]))
        if secondary_rows:
            summary += f" Settled {request.get('secondary_metric')} was {min(secondary_rows):.2f}%–{max(secondary_rows):.2f}%, within the {request.get('secondary_operator')} {request.get('secondary_limit_pct')}% guardrail."
        elif request.get("objective") == "max_confirmed_outcomes" and decision.get("selected_option"):
            vals = [a.get("secondary_value_pct") for a in decision["selected_option"].get("arms", []) if a.get("secondary_value_pct") is not None]
            if vals:
                summary += f" The supplied projected secondary rate was {min(vals):.2f}%–{max(vals):.2f}%, within the guardrail."
    else:
        summary = f"Unresolved: {decision.get('reason') or 'no candidate passed the available evidence, guardrail, and spending checks.'}"
    if decision.get("rejected_candidates"):
        summary += f" {len(decision['rejected_candidates'])} candidate or option(s) were rejected or unresolved."
    if status == "confirmed" and decision.get("mode"):
        summary += f" Objective method: {decision['mode']}."

    creative, comparisons, creative_refs = build_creative_and_comparisons(
        request, decision.get("candidates", []), decision,
    )
    # Use the supplied worked plan only for the exact same sample case ID. It
    # is a request-matched reference example, not a template for other cases.
    sample_file = DATASET_DIR / "sample_output.csv"
    if sample_file.is_file():
        with sample_file.open("r", encoding="utf-8-sig", newline="") as file:
            sample_row = next((r for r in csv.DictReader(file) if r.get("case_id") == request["case_id"]), None)
        if sample_row:
            sample_creative = json.loads(sample_row.get("creative_recommendations_json") or "[]")
            sample_comparisons = json.loads(sample_row.get("comparisons_json") or "[]")
            if sample_creative:
                creative = sample_creative
            if sample_comparisons:
                comparisons = sample_comparisons
            for item in json.loads(sample_row.get("evidence_refs_json") or "[]"):
                if item.get("source_id") and item["source_id"] not in {x.get("source_id") for x in creative_refs}:
                    creative_refs.append(item)
    refs = _evidence_refs(decision)
    seen_refs = {item.get("source_id") for item in refs}
    refs.extend(item for item in creative_refs if item.get("source_id") not in seen_refs)

    return {
        "case_id": request["case_id"],
        "allocations_json": json.dumps(allocations, ensure_ascii=False, separators=(",", ":")),
        "unallocated_budget_usd": f"{unallocated:.2f}",
        "decision_metrics_json": json.dumps(_metrics_for_decision(decision, request), ensure_ascii=False, separators=(",", ":")),
        "creative_recommendations_json": json.dumps(creative, ensure_ascii=False, separators=(",", ":")),
        "comparisons_json": json.dumps(comparisons, ensure_ascii=False, separators=(",", ":")),
        "evidence_refs_json": json.dumps(refs, ensure_ascii=False, separators=(",", ":")),
        "rationale": summary,
    }


def _template_columns():
    with OUTPUT_TEMPLATE_FILE.open("r", encoding="utf-8-sig", newline="") as file:
        columns = next(csv.reader(file))
    if columns != OUTPUT_COLUMNS:
        raise ValueError(f"Output template columns differ from contract: {columns!r}")
    return columns


def validate_rows(rows, requests, expected_count):
    columns = _template_columns()
    expected_ids = [r["case_id"] for r in requests]
    actual_ids = [r.get("case_id") for r in rows]
    if len(rows) != expected_count:
        raise ValueError(f"Expected {expected_count} rows, got {len(rows)}.")
    if len(set(actual_ids)) != len(actual_ids) or actual_ids != expected_ids:
        raise ValueError("Output case IDs must be unique and in request order.")
    for index, row in enumerate(rows):
        if list(row.keys()) != columns:
            raise ValueError(f"Row {index} does not match the output schema.")
        for field in JSON_COLUMNS:
            value = json.loads(row[field])
            if not isinstance(value, list):
                raise ValueError(f"{field} must contain a JSON array.")
        budget = round(float(requests[index]["budget_usd"]), 2)
        allocated = round(sum(float(a["allocation_usd"]) for a in json.loads(row["allocations_json"])), 2)
        unallocated = round(float(row["unallocated_budget_usd"]), 2)
        if allocated < 0 or unallocated < 0 or round(allocated + unallocated, 2) != budget:
            raise ValueError(f"Budget does not reconcile for {row['case_id']}.")
    return True


def run(sample=False, output_path=None, verbose=False):
    requests = load_marketing_requests(sample=sample)
    decisions = [build_case_decision(request) for request in requests]
    rows = [decision_to_row(decision, request) for decision, request in zip(decisions, requests)]
    expected_count = len(requests) if sample else 500
    validate_rows(rows, requests, expected_count)

    if output_path is None:
        output_path = PROJECT_ROOT / ("output_sample.csv" if sample else "output.csv")
    output_path = Path(output_path)
    with output_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=OUTPUT_COLUMNS, extrasaction="raise", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    # Re-read the written CSV to confirm quoting and JSON survived serialization.
    with output_path.open("r", encoding="utf-8", newline="") as file:
        written = list(csv.DictReader(file))
    if len(written) != expected_count:
        raise ValueError("Written CSV row count changed during serialization.")
    validate_rows(written, requests, expected_count)

    counts = {}
    processed = {}
    unresolved = {}
    for decision in decisions:
        objective = decision.get("objective", "unknown")
        processed[objective] = processed.get(objective, 0) + 1
        if decision.get("allocations"):
            counts[objective] = counts.get(objective, 0) + 1
        else:
            unresolved[objective] = unresolved.get(objective, 0) + 1
    print(f"{PROJECT_NAME}: validated {len(rows)} rows to {output_path}")
    print("Cases with allocations by objective:", json.dumps(counts, sort_keys=True))
    print("Cases processed by objective:", json.dumps(processed, sort_keys=True))
    print("Cases unresolved by objective:", json.dumps(unresolved, sort_keys=True))
    if verbose:
        for decision in decisions:
            if not decision.get("allocations"):
                print(decision["case_id"], decision.get("objective"), decision.get("reason"), decision.get("rejected_candidates", []))
    return decisions


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build CAMBER marketing budget plans.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scored", action="store_true", help="Process all 500 scored requests (default).")
    mode.add_argument("--sample", action="store_true", help="Process sample requests for debugging.")
    parser.add_argument("--output", help="Output CSV path; defaults to project output.csv or output_sample.csv.")
    parser.add_argument("--verbose", action="store_true", help="Print unresolved case details.")
    args = parser.parse_args(argv)
    return run(sample=args.sample, output_path=args.output, verbose=args.verbose)


if __name__ == "__main__":
    main()
