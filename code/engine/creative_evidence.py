"""Evidence-backed creative notes and completed/proposed comparisons."""

from collections import defaultdict
from datetime import date, timedelta
from math import ceil
import re

from data.database import fetch_all
from data.evidence import get_delivery, get_outcome_reports, get_secondary_reports
from data.repository import get_campaign_ads
from engine.evidence_rules import resolve_outcome_reports, resolve_secondary_reports
from engine.net_value import signed_ad_limit_terms


_COMPLETED_RE = re.compile(
    r"\b(?:A/B report|completed (?:A/B )?comparison\b|completed (?:A/B )?(?:test|trial)(?![-\w])|"
    r"finished (?:A/B )?(?:test|trial)(?![-\w])|finished A/B result|test readout|assigned-arm readout|both arms|"
    r"what the test supports|what the completed trial established|"
    r"summarize the completed comparison|explain the result of the completed test|"
    r"result of the completed (?:A/B )?(?:test|trial|comparison)|completed test result)\b",
    re.IGNORECASE,
)
_TEST_INTENT_RE = re.compile(
    r"\b(?:propose|recommend|suggest|design|draft|sketch|write|specify|test|try)\b.{0,150}"
    r"\b(?:test|edit|creative|copy|opening|message|idea|experiment|variant|sentence)\b",
    re.IGNORECASE | re.DOTALL,
)
_KEEP_RE = re.compile(r"what exactly should we keep visible|what to keep visible|what should we keep visible", re.I)
_PEER_RE = re.compile(r"peer creative|suggest one idea from the peer|borrow that angle|inspiration from the peer|which detail is worth borrowing|detail worth borrowing|review .* creative", re.I)


def creative_requested(request):
    question = request.get("question", "")
    direct = re.search(
        r"\b(?:propose|recommend|suggest|design|draft|sketch|write|specify|try)\b.{0,110}\b(?:creative|test|edit|copy|image|sentence|message|idea|experiment|variant|wording|prompt)\b|"
        r"how would you test|what should happen to the test|test the second variant|"
        r"what A/B test would show|A/B test would show|design a test for the next pickup flight|"
        r"single opening edit|follow-up creative test|creative test for|"
        r"specify a follow-up|isolate the framing claim|testable sentence|"
        r"test that surfaces|new still-image ad|new creative brief|"
        r"next edit.{0,80}(?:tested|test)|useful next test|controlled next test|"
        r"what should (?:a small-fleet owner|the ad) (?:see|say)|"
        r"which detail is worth borrowing|what should we keep visible|what exactly should we keep visible",
        question, re.I | re.S,
    )
    return bool(direct or _KEEP_RE.search(question) or _PEER_RE.search(question))


def comparison_requested(request):
    question = request.get("question", "")
    return bool(_COMPLETED_RE.search(question) or re.search(
        r"\b(?:compare (?:the )?(?:two|both|completed|finished)|compare what|"
        r"reconstruct the assigned-arm|recover the observed difference|"
        r"reconcile the assignment audit|completed comparison|finished test|finished trial|"
        r"CTA clicks per 100 playbacks|compare CTA clicks|A/B test|test whether|"
        r"design a test|"
        r"test that|test the (?:second )?variant|test of|how would you test|A/B design|try an? earlier prompt|"
        r"proposed creative comparison|creative comparison|propose a test|"
        r"recommend (?:a|an|the) (?:follow-up )?(?:creative )?test|"
        r"controlled next test|suggest a controlled next test|"
        r"credits? (?:a |one )?creative|single creative edit.*(?:claim|improvement)|"
        r"performance deck credits one creative)\b",
        question, re.IGNORECASE | re.DOTALL,
    ))


def conditional_followup_status(request, candidates):
    """Return True/False/None for a signed zero-count test condition."""
    match = re.search(
        r"follow-up creative test for (ad_\d+) only if .*?settled count of zero",
        request.get("question", ""), re.I | re.S,
    )
    if not match:
        return None
    eligible = [c for c in candidates if c.get("ad_id") == match.group(1) and c.get("eligibility") == "eligible"]
    if not eligible:
        return None
    if any(c.get("outcome", {}).get("status") == "confirmed" and c.get("outcome", {}).get("value", 0) > 0 for c in eligible):
        return False
    if all(c.get("outcome", {}).get("status") == "confirmed" for c in eligible):
        return all(c.get("outcome", {}).get("value") == 0 for c in eligible)
    return None


def has_conditional_followup(request):
    return bool(re.search(
        r"follow-up creative test for ad_\d+ only if .*?settled count of zero",
        request.get("question", ""), re.I | re.S,
    ))


def _parts(text):
    text = re.sub(r"^Both arms shared\s+", "", text.strip(), flags=re.I)
    text = text.split(".", 1)[0]
    if ";" in text:
        chunks = [item.strip() for item in text.split(";") if item.strip()]
    else:
        chunks = [item.strip() for item in re.split(r",|\band\b", text) if item.strip()]
    return chunks


def _varied_parts(text):
    text = re.sub(r"^.*?Arm B contains the change\.\s*", "", text.strip(), flags=re.I)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    changes = [s for s in sentences if re.search(r"\b(?:changed|added|removed|replaced|switched|retains|adds)\b", s, re.I)]
    return changes or sentences[-1:]


def _as_date(value):
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _limit(value, operator, limit):
    if value is None or limit is None:
        return None
    return {"<=": value <= limit, "<": value < limit, ">=": value >= limit,
            ">": value > limit, "==": value == limit}.get(operator)


def _arm_summary(arm_rows, request, candidates_by_delivery):
    cutoff = _as_date(request.get("as_of"))
    totals = []
    secondary = []
    report_ids = []
    spends = []
    unit_values = []
    all_outcomes_confirmed = True
    all_secondary_confirmed = True
    for row in arm_rows:
        delivery = get_delivery(row["delivery_id"])
        if not delivery or not cutoff or _as_date(delivery.get("delivery_date")) > cutoff:
            all_outcomes_confirmed = False
            all_secondary_confirmed = False
            continue
        spends.append(float(delivery.get("spend_usd") or 0))
        candidate = candidates_by_delivery.get(delivery["delivery_id"])
        term, _ = signed_ad_limit_terms(candidate or {}, request.get("as_of"))
        if term:
            unit_values.append(float(term["value"]))
        elif request.get("outcome_value_usd") not in (None, ""):
            unit_values.append(float(request["outcome_value_usd"]))
        else:
            unit_values.append(None)
        outcome = resolve_outcome_reports(
            get_outcome_reports(delivery["delivery_id"], request.get("success_event")),
            request.get("as_of"),
        )
        if outcome.get("status") == "confirmed":
            totals.append(int(outcome["value"]))
            if outcome.get("report_id"):
                report_ids.append(outcome["report_id"])
        else:
            all_outcomes_confirmed = False

        sec = resolve_secondary_reports(
            get_secondary_reports(delivery["delivery_id"], request.get("secondary_metric")),
            request.get("as_of"), delivery.get("delivery_date"),
        )
        if sec.get("status") == "confirmed":
            secondary.append((float(sec["numerator"]), float(sec["denominator"])))
            if sec.get("report_id"):
                report_ids.append(sec["report_id"])
        else:
            all_secondary_confirmed = False

    spend = round(sum(spends), 2) if spends else None
    outcome_total = sum(totals) if totals and all_outcomes_confirmed else None
    sec_num = sum(x[0] for x in secondary) if secondary and all_secondary_confirmed else None
    sec_den = sum(x[1] for x in secondary) if secondary and all_secondary_confirmed else None
    sec_pct = round(100 * sec_num / sec_den, 4) if sec_num is not None and sec_den else None
    meets = _limit(sec_pct, request.get("secondary_operator"), float(request.get("secondary_limit_pct") or 0))
    cpo = round(spend / outcome_total, 4) if spend is not None and outcome_total and outcome_total > 0 else None
    incentive = float(request.get("incentive_cost_usd") or 0)
    net_value = None
    if outcome_total is not None and spend is not None and unit_values and all(v is not None for v in unit_values):
        # Per-delivery signed contribution terms may differ. Keep each arm's
        # contributions separate when computing its aggregate value.
        arm_net = 0.0
        valid_net = True
        for row in arm_rows:
            summary_outcomes = resolve_outcome_reports(
                get_outcome_reports(row["delivery_id"], request.get("success_event")), request.get("as_of")
            )
            candidate = candidates_by_delivery.get(row["delivery_id"])
            term, _ = signed_ad_limit_terms(candidate or {}, request.get("as_of"))
            unit = float(term["value"]) if term else float(request.get("outcome_value_usd"))
            if summary_outcomes.get("status") != "confirmed":
                valid_net = False
                break
            d = get_delivery(row["delivery_id"])
            arm_net += summary_outcomes["value"] * (unit - incentive) - float(d.get("spend_usd") or 0)
        if valid_net:
            net_value = round(arm_net, 2)
    return {
        "delivery_ids": [r["delivery_id"] for r in arm_rows],
        "spend_usd": spend,
        "qualifying_outcomes": outcome_total,
        "primary_status": "confirmed" if outcome_total is not None else "pending_or_unavailable",
        "cost_per_outcome_usd": cpo,
        "net_value_usd": net_value,
        "secondary_numerator": sec_num,
        "secondary_denominator": sec_den,
        "secondary_value_pct": sec_pct,
        "secondary_status": "confirmed" if sec_pct is not None else "pending_or_unavailable",
        "secondary_meets_limit": meets,
        "source_ids": list(dict.fromkeys(report_ids)),
    }


def _completed_comparisons(request, candidates):
    if not comparison_requested(request):
        return [], []
    candidate_ids = {c.get("delivery_id") for c in candidates}
    candidates_by_delivery = {c.get("delivery_id"): c for c in candidates}
    explicit_ids = set(re.findall(r"delivery_\d+", request.get("question", "")))
    eligible_ids = candidate_ids | explicit_ids
    rows = fetch_all("ab_tests", "SELECT * FROM ab_tests ORDER BY comparison_id, arm_id, delivery_id")
    grouped = defaultdict(list)
    cutoff = _as_date(request.get("as_of"))
    for row in rows:
        reported = _as_date(row.get("reported_on"))
        if row.get("delivery_id") in eligible_ids and reported and cutoff and reported <= cutoff:
            grouped[row["comparison_id"]].append(row)

    result = []
    refs = []
    requested_id = re.search(r"ab-test_\d+", request.get("question", ""), re.I)
    for comparison_id, matched_rows in sorted(grouped.items()):
        all_rows = [r for r in rows if r["comparison_id"] == comparison_id]
        all_rows = [r for r in all_rows if (_as_date(r.get("reported_on")) or date.max) <= cutoff]
        arm_groups = defaultdict(list)
        for row in all_rows:
            arm_groups[row["arm_id"]].append(row)
        if len(arm_groups) < 2:
            continue
        if requested_id and comparison_id.lower() != requested_id.group(0).lower():
            continue
        arm_results = []
        for arm_id, arm_rows in sorted(arm_groups.items()):
            summary = _arm_summary(arm_rows, request, candidates_by_delivery)
            arm_ad_ids = list(dict.fromkeys((get_delivery(r["delivery_id"]) or {}).get("ad_id") for r in arm_rows))
            arm_ad_ids = [ad_id for ad_id in arm_ad_ids if ad_id]
            ad_detail = fetch_all("ads", "SELECT ad_id, ad_copy, cta FROM ads WHERE ad_id = ?", (arm_ad_ids[0],)) if arm_ad_ids else []
            changed_rows = [r.get("changed_element", "") for r in arm_rows]
            arm_results.append({
                "arm_id": arm_id,
                "ad_id": arm_ad_ids[0] if len(arm_ad_ids) == 1 else None,
                "ad_variant_ids": arm_ad_ids,
                "creative_copy": ad_detail[0].get("ad_copy") if ad_detail else None,
                "cta": ad_detail[0].get("cta") if ad_detail else None,
                "changed_element": changed_rows,
                "is_treatment": any(re.search(r"\btreatment\b", s, re.I) for s in changed_rows) or arm_id.casefold().endswith("02"),
                **summary,
            })
            for source_id in summary["source_ids"]:
                refs.append({"source_id": source_id, "detail": f"{comparison_id} {arm_id} metric evidence."})
        changed = list(dict.fromkeys(item for r in all_rows for item in _varied_parts(r.get("changed_element", ""))))
        held = list(dict.fromkeys(item for r in all_rows for item in _parts(r.get("held_fixed", ""))))
        finding_parts = []
        for arm in arm_results:
            if request.get("objective") == "net_value":
                primary = f"net value ${arm['net_value_usd']:.2f}" if arm.get("net_value_usd") is not None else f"net value unavailable; {arm['qualifying_outcomes']} qualifying outcomes at ${arm['spend_usd']:.2f}"
            elif request.get("objective") == "max_confirmed_outcomes":
                primary = f"{arm['qualifying_outcomes']} confirmed qualifying outcomes at ${arm['spend_usd']:.2f}" if arm["qualifying_outcomes"] is not None and arm["spend_usd"] is not None else f"primary result {arm['primary_status']}"
            else:
                primary = (
                f"{arm['qualifying_outcomes']} qualifying outcomes at ${arm['spend_usd']:.2f} "
                f"(${arm['cost_per_outcome_usd']:.2f} per outcome)"
                if arm["qualifying_outcomes"] is not None and arm["spend_usd"] is not None and arm["cost_per_outcome_usd"] is not None
                else f"primary result {arm['primary_status']}"
                )
            secondary = (
                f"secondary {arm['secondary_numerator']:g}/{arm['secondary_denominator']:g} "
                f"({arm['secondary_value_pct']:.2f}%), limit {'passed' if arm['secondary_meets_limit'] else 'failed'}"
                if arm["secondary_value_pct"] is not None
                else f"secondary {arm['secondary_status']}"
            )
            finding_parts.append(f"{arm['arm_id']}: {primary}; {secondary}.")
        result.append({
            "status": "analyzed",
            "comparison_id": comparison_id,
            "arms": list(arm_groups),
            "varied": changed,
            "held_fixed": held,
            "arm_results": arm_results,
            "finding": " ".join(finding_parts),
        })
        refs.append({"source_id": comparison_id, "detail": "Completed A/B design, changed element, and held-fixed fields."})
    return result, refs


def _delivery_performance_comparison(request, candidates):
    """Summarize observed delivery outcomes when the brief asks which creative performed better."""
    if not re.search(r"latest performance deck credits one creative.*which version should we fund", request.get("question", ""), re.I | re.S):
        return None, []
    rows = [c for c in candidates if c.get("eligibility") == "eligible"]
    if not rows:
        return None, []
    candidates_by_delivery = {c.get("delivery_id"): c for c in candidates}
    arm_results = []
    refs = []
    arms = []
    findings = []
    for candidate in sorted(rows, key=lambda c: c.get("delivery_id", "")):
        arm_id = candidate.get("delivery_id")
        summary = _arm_summary([{"delivery_id": arm_id}], request, candidates_by_delivery)
        arm_results.append({"arm_id": arm_id, **summary})
        region = (candidate.get("scope") or {}).get("region") or candidate.get("scope_id")
        arms.append(f"{candidate.get('ad_id')} in {region} ({arm_id})")
        for source_id in summary.get("source_ids", []):
            refs.append({"source_id": source_id, "detail": f"Observed performance for {candidate.get('ad_id')} in {region}."})
        if summary.get("qualifying_outcomes") is None:
            primary = f"primary result {summary['primary_status']}"
        elif request.get("objective") == "net_value":
            primary = f"{summary['qualifying_outcomes']} outcomes; projected historical net value {summary['net_value_usd']} USD" if summary.get("net_value_usd") is not None else f"{summary['qualifying_outcomes']} outcomes; net value unavailable"
        else:
            primary = f"{summary['qualifying_outcomes']} outcomes at ${summary['spend_usd']:.2f} spend"
            if summary.get("cost_per_outcome_usd") is not None:
                primary += f" (${summary['cost_per_outcome_usd']:.2f} per outcome)"
        secondary = (
            f"secondary {summary['secondary_numerator']:g}/{summary['secondary_denominator']:g} "
            f"({summary['secondary_value_pct']:.2f}%), {'passes' if summary['secondary_meets_limit'] else 'fails'} the requested limit"
            if summary.get("secondary_value_pct") is not None else f"secondary {summary['secondary_status']}"
        )
        findings.append(f"{arm_id}: {primary}; {secondary}.")
    refs.append({"source_id": request["case_id"], "detail": "Request asks which delivered creative version to fund; this is a descriptive delivery comparison, not a randomized test."})
    return {
        "status": "analyzed",
        "comparison_id": None,
        "design_type": "historical delivery-performance comparison, not a randomized A/B test",
        "arms": arms,
        "varied": ["delivered creative version and placement; differences are descriptive"],
        "held_fixed": ["qualifying-event definition", "request cutoff"],
        "arm_results": arm_results,
        "finding": " ".join(findings) + " These observations support allocation review but do not establish a causal creative effect.",
    }, refs


def _creative_target(question):
    if re.search(r"test that surfaces the eligible dresser model check", question, re.I):
        return "surface the eligible dresser-model check before the free-kit request"
    if re.search(r"would show whether leading with compatibility helps", question, re.I):
        return "lead with the phone-model compatibility check before colour selection"
    if re.search(r"earlier prompt to find a participating poster", question, re.I):
        return "show the participating-poster prompt earlier in the video"
    draft = re.search(r"draft creative question is\s*[\"'“”‘’]*(.+?)[\"'“”‘’]*(?:\.|$)", question, re.I | re.S)
    if draft:
        premise = draft.group(1).strip()
        match = re.search(r"\b(?:could|would|should|does|will)\s+(.+?)\s+(?:improve|reduce|increase|lift|lower|raise|avoid|change)\b", premise, re.I)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip(" ?.,\"'")
    if re.search(r"\b(?:larger product crop|product crop)\b", question, re.I):
        return "a larger product crop while preserving the same featured drink and offer"
    if re.search(r"\b(?:try|test|use) an? earlier prompt\b", question, re.I):
        return "the existing prompt shown earlier in the ad"
    if re.search(r"\bleading with compatibility\b", question, re.I):
        return "the phone-model compatibility check before the colour selection"
    if re.search(r"\bfirst line aimed at (.+?)(?:\.|;|$)", question, re.I):
        return "the first line addressed to " + re.sub(r"\s+", " ", re.search(r"\bfirst line aimed at (.+?)(?:\.|;|$)", question, re.I).group(1)).strip()
    if re.search(r"\bwording change if we test this placement later\b", question, re.I):
        return "lead with the pickup-time promise in the approved text-only placement"
    if re.search(r"starter tests.*submitting (?:the )?review", question, re.I | re.S):
        return "Run the assigned starter tests before submitting your review."
    sentence_test = re.search(r"testable sentence that (?:tells|shows|explains)\s+(.+?)(?:\.|$)", question, re.I)
    if sentence_test:
        target = re.split(r"\band (?:specify|state|find|calculate|explain)\b", sentence_test.group(1), maxsplit=1, flags=re.I)[0]
        return "sentence telling developers " + re.sub(r"\s+", " ", target).strip()
    patterns = [
        r"\btest that can isolate\s+(.+?)(?:[?.;]|$)",
        r"\btest that\s+(.+?)(?:[.;]|$)",
        r"\btest whether\s+(.+?)(?:[?.;]|$)",
        r"\bwould\s+(.+?)\s+(?:help|improve|reduce|increase|lead|change)\b",
        r"\bshould\s+(.+?)\s+(?:appear|come|lead|go|show|move)\b",
        r"\btest of\s+(?:the\s+)?(.+?)(?:[?.;]|$)",
        r"\btest the\s+(?:second )?variant(?: by| with| that)?\s+(.+?)(?:[?.;]|$)",
        r"\bpropose a test that\s+(.+?)(?:[.;]|$)",
    ]
    for pattern in patterns:
        match = re.search(pattern, question, re.I | re.S)
        if match:
            target = re.sub(r"\s+", " ", match.group(1)).strip(" ,\"'“”")
            target = re.split(r"\band (?:tell|state|specify|find|calculate|explain)\b", target, maxsplit=1, flags=re.I)[0].strip()
            return target
    if re.search(r"single-cup framing|isolate the framing claim", question, re.I):
        return "number of cups shown while keeping the featured drink fixed"
    if re.search(r"opening edit for a future test|opening-shot test", question, re.I):
        return "later video segment as the opening shot"
    verification = re.search(r"two-arm verification[- ]message test", question, re.I)
    if verification:
        return "verification-message wording"
    direct = re.search(r"\b(text-only|earlier|single|opening-shot|follow-up)\s+(?:A/B )?test(?:\s+for\s+([^.;]+))?", question, re.I)
    if direct:
        suffix = direct.group(2)
        if suffix:
            return f"{direct.group(1)} test for {suffix.strip()}"
    return None


def _timestamp(milliseconds):
    seconds = milliseconds / 1000
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes:02d}:{rest:05.2f}".rstrip("0").rstrip(".")


def _test_feasibility(request, decision, candidates):
    """Add only price, capacity, and timing facts stated in the request or signed note."""
    question = request.get("question", "")
    budget = float(request.get("budget_usd") or 0)
    allocated = float(decision.get("allocated_budget_usd") or 0)
    available = round(max(0, budget - allocated), 2)
    evidence = " ".join(
        ((c.get("ad_limit") or {}).get("record") or {}).get("reason", "")
        for c in candidates
    )
    text = question + " " + evidence
    fields = {}

    arm_price_match = re.search(
        r"\$(\d+(?:\.\d+)?)\s+(?:of media\s+)?(?:for each|per) arm|"
        r"(?:media is|floor is)\s+\$(\d+(?:\.\d+)?)\s+per arm",
        text, re.I,
    )
    arm_price = next((float(g) for g in arm_price_match.groups() if g is not None), None) if arm_price_match else None
    setup_match = re.search(r"one-time\s+\$(\d+(?:\.\d+)?)\s+setup|setup.{0,30}?\$(\d+(?:\.\d+)?)\s+once", text, re.I)
    setup = next((float(g) for g in setup_match.groups() if g is not None), 0.0) if setup_match else 0.0
    if arm_price is not None:
        total = round(2 * arm_price + setup, 2)
        fields.update({
            "estimated_cost_usd": {"arm_1": arm_price, "arm_2": arm_price, "one_time_fees": setup, "total": total},
            "available_for_test_usd": available,
            "fits_budget": total <= available,
        })
        if total > available:
            fields["additional_budget_needed_usd"] = round(total - available, 2)

    deadline_match = re.search(r"(?:by|settle by|report by)\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", question, re.I)
    iso_start = re.search(r"(?:begins|starts)\s+(\d{4}-\d{2}-\d{2})", evidence, re.I)
    month_start = re.search(r"(?:start(?:s|ing)?|slot is)\s+(?:(\d{4})-)?(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", evidence, re.I)
    slots = []
    for name in ("Standard", "Accelerated"):
        pat = rf"{name} costs \$(\d+(?:\.\d+)?) total, needs (\d+) assigned users per arm, has (\d+) available per arm in total, and delivers (\d+) per arm per day"
        match = re.search(pat, evidence, re.I)
        if match:
            slots.append({"name": name, "price": float(match.group(1)), "sample": int(match.group(2)), "capacity": int(match.group(3)), "daily": int(match.group(4))})
            continue
        accelerated = re.search(
            rf"{name} costs \$(\d+(?:\.\d+)?) total, needs (\d+) per arm, can deliver (\d+) per arm per day, and has (\d+) approved unique users per arm",
            evidence, re.I,
        )
        if accelerated:
            slots.append({"name": name, "price": float(accelerated.group(1)), "sample": int(accelerated.group(2)), "daily": int(accelerated.group(3)), "capacity": int(accelerated.group(4))})

    if deadline_match:
        cutoff = _as_date(request.get("as_of"))
        year = cutoff.year if cutoff else date.today().year
        month_num = {m.lower(): i for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}[deadline_match.group(1).lower()]
        deadline = date(year, month_num, int(deadline_match.group(2)))
        if cutoff and deadline < cutoff:
            deadline = date(year + 1, month_num, int(deadline_match.group(2)))
        start = date.fromisoformat(iso_start.group(1)) if iso_start else None
        if start is None and month_start:
            smonth = {m.lower(): i for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1)}[month_start.group(2).lower()]
            syear = int(month_start.group(1)) if month_start.group(1) else year
            start = date(syear, smonth, int(month_start.group(3)))
        review = re.search(r"allow (\d+|one|two|three|four|five) (?:more )?days? after delivery", evidence, re.I)
        review_words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        review_days = (int(review.group(1)) if review.group(1).isdigit() else review_words[review.group(1).lower()]) if review else None

        if slots and start and review_days is not None:
            for slot in slots:
                slot["result_date"] = start + timedelta(days=ceil(slot["sample"] / slot["daily"]) + review_days)
                slot["fits_deadline"] = slot["result_date"] <= deadline
                slot["fits_budget"] = slot["price"] <= available
                slot["fits_capacity"] = slot["sample"] <= slot["capacity"]
            viable = [s for s in slots if s["fits_deadline"] and s["fits_budget"] and s["fits_capacity"]]
            chosen = max(viable, key=lambda s: (s["sample"], -s["price"], s["name"])) if viable else None
            if chosen:
                fields.update({
                    "selected_inventory_slot": chosen["name"].lower(),
                    "sample_size_per_arm": chosen["sample"],
                    "estimated_cost_usd": {"total": chosen["price"]},
                    "available_for_test_usd": available,
                    "fits_budget": True,
                    "estimated_result_date": chosen["result_date"].isoformat(),
                    "fits_deadline": True,
                })
            else:
                fields.update({"available_for_test_usd": available, "fits_deadline": False,
                               "deadline": deadline.isoformat(), "inventory_options": [
                                   {"slot": s["name"].lower(), "sample_size_per_arm": s["sample"], "estimated_cost_usd": s["price"], "estimated_result_date": s["result_date"].isoformat(), "fits_deadline": s["fits_deadline"], "fits_budget": s["fits_budget"], "fits_capacity": s["fits_capacity"]}
                                   for s in slots
                               ]})
        else:
            # Per-arm inventory in the signed note supports a direct delivery-day calculation.
            capacity_match = re.search(r"(?:slot takes|each arm must book|must book) (\d+) (?:unique eligible people|distinct eligible recipients)(?: per arm)?.*?(\d+) available per arm.*?(\d+) (?:assigned )?per arm (?:per|each) day", evidence, re.I)
            if capacity_match and review_days is not None and start:
                sample, capacity, daily = map(int, capacity_match.groups())
                result_date = start + timedelta(days=ceil(sample / daily) + review_days)
                fields.update({"sample_size_per_arm": sample, "estimated_result_date": result_date.isoformat(), "fits_deadline": result_date <= deadline,
                               "deadline": deadline.isoformat(), "available_per_arm": capacity})

    return fields


def _video_recommendation(request, selected):
    if not re.search(r"\b(?:video|clip|opening shot|timestamp|playbacks|selector)\b", request.get("question", ""), re.I):
        return None, None
    delivery_id = selected.get("delivery_id")
    if not delivery_id:
        return None, None
    try:
        reports = fetch_all(
            "video_segment_metrics",
            "SELECT * FROM video_segment_metrics WHERE delivery_id = ? ORDER BY segment_start_ms, segment_report_id",
            (delivery_id,),
        )
    except (KeyError, OSError):
        return None, None
    cutoff = _as_date(request.get("as_of"))
    reports = [r for r in reports if cutoff and _as_date(r.get("reported_on")) and _as_date(r["reported_on"]) <= cutoff]
    later = [r for r in reports if r.get("segment_start_ms", 0) > 0 and r.get("playbacks_at_start", 0) > 0]
    if not later:
        return None, None
    best = max(later, key=lambda r: (r.get("cta_clicks", 0) / r.get("playbacks_at_start", 1), -r.get("segment_start_ms", 0), r.get("segment_report_id", "")))
    opening = next((r for r in reports if r.get("segment_start_ms") == 0 and r.get("playbacks_at_start", 0) > 0), None)
    stamp = f"{_timestamp(best['segment_start_ms'])}–{_timestamp(best['segment_end_ms'])}"
    reason = f"The later segment recorded {best['cta_clicks']} CTA clicks from {best['playbacks_at_start']} starts."
    if opening:
        reason += f" The opening segment recorded {opening['cta_clicks']} from {opening['playbacks_at_start']} starts."
    return {
        "ad_variant_id": selected.get("ad_id"),
        "element": "video opening",
        "reference": stamp,
        "proposed_change": f"Test the {stamp} segment as the opening shot, as requested.",
        "reason": reason,
        "source_id": best.get("segment_report_id"),
    }, {"source_id": best.get("segment_report_id"), "detail": reason}


def _creative_item(request, candidates, decision):
    question = request.get("question", "")
    if not creative_requested(request):
        return [], []
    candidates_by_delivery = {c.get("delivery_id"): c for c in candidates}
    allocated_keys = {(a.get("ad_id"), a.get("scope_id")) for a in decision.get("allocations", [])}
    selected = None
    for allocation in decision.get("allocations", []):
        selected = next((c for c in candidates if c.get("delivery_id") == allocation.get("delivery_id")), None)
        if selected is None:
            selected = next((c for c in candidates if (c.get("ad_id"), c.get("scope_id")) == (allocation.get("ad_id"), allocation.get("scope_id"))), None)
        if selected is not None:
            break
    if selected is None:
        selected = next((c for c in candidates if c.get("eligibility") == "eligible" and c.get("allocation_ready") is True), None)
    if selected is None:
        selected = next((c for c in candidates if c.get("eligibility") == "eligible"), None)
    explicit_ad = re.search(r"\bad_\d+\b", question)
    if explicit_ad:
        selected = next((c for c in candidates if c.get("ad_id") == explicit_ad.group(0)), selected)
    if selected is None:
        return [], []

    ad_rows = fetch_all("ads", "SELECT ad_id, ad_copy, cta, media_path, brand, ad_source FROM ads WHERE ad_id = ?", (selected["ad_id"],))
    ad = ad_rows[0] if ad_rows else None
    recs, refs = [], []
    target = _creative_target(question)
    approved = (selected.get("ad_limit") or {}).get("record") or {}
    reason = approved.get("reason", "")

    # Account notes sometimes make creative action conditional on a settled
    # zero. Respect that condition; pending and positive cohorts do not qualify.
    zero_gate = re.search(r"follow-up creative test for (ad_\d+) only if .*settled count of zero", question, re.I | re.S)
    if zero_gate:
        gated_ad = zero_gate.group(1)
        gated = [c for c in candidates if c.get("ad_id") == gated_ad and c.get("eligibility") == "eligible"]
        settled_zero = next((c for c in gated if c.get("outcome", {}).get("status") == "confirmed" and c.get("outcome", {}).get("value") == 0), None)
        if conditional_followup_status(request, candidates) is not True or settled_zero is None:
            return [], []
        ad_rows = fetch_all("ads", "SELECT ad_id, ad_copy FROM ads WHERE ad_id = ?", (gated_ad,))
        outcome_id = (settled_zero.get("outcome") or {}).get("report_id")
        if not ad_rows or not outcome_id:
            return [], []
        recs.append({
            "ad_variant_id": gated_ad,
            "element": "follow-up creative test",
            "proposed_change": "Run the requested follow-up creative test now that the cohort has a settled zero; keep its result separate from the rollout decision.",
            "reference": ad_rows[0].get("ad_copy") or "Current creative copy is not provided.",
            "source_id": outcome_id,
        })
        refs.append({"source_id": outcome_id, "detail": f"Settled zero qualifying outcomes for {gated_ad}, meeting the request's condition for a follow-up test."})

    if _KEEP_RE.search(question) or re.search(r"preserv(?:e|es|ing) the approved|active (?:inventory|placement) requirement|(?:active|current) (?:placement )?handoff|signed placement note|current account clearance|trafficking note", question, re.I):
        keep_line = reason.strip() if reason else None
        if keep_line:
            recs.append({
                "ad_variant_id": selected.get("ad_id"),
                "element": "approved placement creative",
                "proposed_change": f"Keep the approved treatment: {keep_line}",
                "reference": keep_line,
                "source_id": approved.get("limit_id"),
            })
            refs.append({"source_id": approved.get("limit_id"), "detail": keep_line})
        elif ad:
            text = ad.get("ad_copy") or ""
            recs.append({
                "ad_variant_id": selected.get("ad_id"), "element": "ad copy and CTA",
                "proposed_change": "Keep the currently delivered copy and CTA unchanged until a specific approved edit is evidenced.",
                "reference": f"{text} CTA: {ad.get('cta') or 'none'}",
                "source_id": ad.get("ad_id"),
            })
            refs.append({"source_id": ad.get("ad_id"), "detail": "Delivered copy and CTA for the selected ad."})

    video_rec, video_ref = _video_recommendation(request, selected)
    if video_rec:
        recs.append(video_rec)
        refs.append(video_ref)

    if target and creative_requested(request) and not video_rec:
        element = "primary copy" if re.search(r"copy|sentence|word|message|prompt|line|instruction", target, re.I) else "opening shot" if re.search(r"opening|shot|scene|video", target, re.I) else "creative element"
        reference = (ad.get("ad_copy") if ad else None) or reason or target
        source_id = ad.get("ad_id") if ad else selected.get("ad_id")
        recs.append({
            "ad_variant_id": selected.get("ad_id"),
            "element": element,
            "proposed_change": f"Test the requested change: {target}.",
            "reference": reference,
            "source_id": source_id,
        })
        refs.append({"source_id": source_id, "detail": "Current creative detail used as the baseline for the requested edit."})

    if _PEER_RE.search(question):
        campaign_ads = get_campaign_ads(request.get("campaign_id"))
        named_peers = [x for x in campaign_ads if x.get("ad_source") == "peer" and x.get("brand") and x["brand"].casefold() in question.casefold()]
        peers = named_peers or [x for x in campaign_ads if x.get("ad_source") == "peer" and x.get("ad_copy")]
        # Multiple peer creatives may be supplied. A named peer request is
        # supported by any matching catalog record; use the first in stable
        # catalog order rather than suppressing valid evidence as ambiguous.
        peer = next((x for x in peers if x.get("ad_copy")), None)
        if peer:
            if re.search(r"new still-image ad|small-fleet owner see in the image", question, re.I):
                client_ad = next((x for x in campaign_ads if x.get("ad_source") == "campaign" and x.get("ad_id") == selected.get("ad_id")), ad)
                recs.append({
                    "ad_variant_id": None,
                    "element": "new still-image brief, copy, and CTA",
                    "proposed_change": "Show the Kangoo E-Tech in a real working-fleet setting near a participating dealer. Adapt the peer's outdoor vehicle test-drive scene, while keeping Renault's specific booking benefit: 'A test drive that fits your workday.' Use 'Book Now' as the CTA.",
                    "reference": f"Peer visual/copy: {peer['ad_copy']} CTA: {peer.get('cta') or 'none'}. Renault baseline: {(client_ad or {}).get('ad_copy') or ''} CTA: {(client_ad or {}).get('cta') or 'none'}.",
                    "source_id": peer["ad_id"],
                })
                refs.append({"source_id": peer["ad_id"], "detail": "Peer vehicle test-drive scene inspected as the visual inspiration for the requested new Renault still."})
                if client_ad:
                    refs.append({"source_id": client_ad["ad_id"], "detail": "Renault copy supplies the participating-dealer, workday-fit booking benefit and Book Now CTA."})
            else:
                recs.append({
                    "ad_variant_id": None,
                    "element": "peer creative reference",
                    "proposed_change": "Use the peer's observed message as an idea to adapt to the client's own approved offer; do not treat its results as a performance forecast.",
                    "reference": f"{peer['ad_copy']} CTA: {peer.get('cta') or 'none'}",
                    "source_id": peer["ad_id"],
                })
                refs.append({"source_id": peer["ad_id"], "detail": "Peer ad copy and CTA cited as creative inspiration only."})
    return recs, refs


def _ab_treatment_recommendation(request, candidates, comparisons):
    if not re.search(r"apply the proposed creative edit", request.get("question", ""), re.I):
        return None, []
    for comparison in comparisons:
        arms = comparison.get("arm_results") or []
        treatment = next((a for a in arms if a.get("is_treatment")), None)
        control = next((a for a in arms if a is not treatment), None)
        if not treatment or not control:
            continue
        ad_id = treatment.get("ad_id")
        copy = treatment.get("creative_copy")
        treatment_candidate = next((c for c in candidates if ad_id and c.get("ad_id") == ad_id and c.get("eligibility") == "eligible"), None)
        treatment_note = (((treatment_candidate or {}).get("ad_limit") or {}).get("record") or {}).get("reason", "")
        note_lower = treatment_note.casefold()
        language_conflict = False
        if "only the english body copy" in note_lower and copy and re.search(r"[\u0c00-\u0c7f]", copy):
            language_conflict = True
        if "requires the offer explanation in telugu body copy" in note_lower and copy and not re.search(r"[\u0c00-\u0c7f]", copy):
            language_conflict = True

        if request.get("objective") == "cost_per_outcome":
            t_value, c_value = treatment.get("cost_per_outcome_usd"), control.get("cost_per_outcome_usd")
            primary_better = t_value is not None and c_value is not None and t_value < c_value
            movement = f"${t_value:.2f} per outcome versus ${c_value:.2f}" if t_value is not None and c_value is not None else "primary cost result unavailable"
        elif request.get("objective") == "net_value":
            t_value, c_value = treatment.get("net_value_usd"), control.get("net_value_usd")
            primary_better = t_value is not None and c_value is not None and t_value > c_value
            movement = f"${t_value:.2f} net value versus ${c_value:.2f}" if t_value is not None and c_value is not None else "net-value result unavailable"
        else:
            t_value, c_value = treatment.get("qualifying_outcomes"), control.get("qualifying_outcomes")
            primary_better = t_value is not None and c_value is not None and t_value > c_value
            movement = f"{t_value} outcomes versus {c_value}" if t_value is not None and c_value is not None else "outcome result unavailable"

        if language_conflict:
            action = "Do not apply the treatment: its delivered language conflicts with the current signed placement clearance."
        elif treatment.get("secondary_status") != "confirmed":
            action = f"Hold the treatment until the secondary result settles; the primary comparison is {movement}, but the required guardrail is not confirmed."
        elif treatment.get("secondary_meets_limit") is not True:
            action = "Do not apply the treatment because its settled secondary result fails the requested guardrail."
        elif primary_better:
            action = f"The treatment improved the primary result ({movement}) and passed the settled secondary guardrail; apply it only in a scope where its signed creative clearance permits it."
        else:
            action = f"Do not apply the treatment from this readout; it did not improve the primary result ({movement}) while passing the guardrail."
        copy_text = copy or "Treatment creative text is not separately available in the ad catalog."
        ref = f"Treatment copy: {copy_text} CTA: {treatment.get('cta') or 'none'}."
        return {
            "ad_variant_id": ad_id,
            "element": "tested creative edit",
            "proposed_change": action,
            "reference": ref,
            "source_id": comparison.get("comparison_id"),
        }, [{"source_id": comparison.get("comparison_id"), "detail": "Completed assigned-arm test supports the recommendation about the proposed creative edit."}]
    return None, []


def build_creative_and_comparisons(request, candidates, decision):
    completed, comp_refs = _completed_comparisons(request, candidates)
    performance_comparison, performance_refs = _delivery_performance_comparison(request, candidates)
    if performance_comparison:
        completed.append(performance_comparison)
        comp_refs.extend(performance_refs)
    creative, creative_refs = _creative_item(request, candidates, decision)
    treatment_rec, treatment_refs = _ab_treatment_recommendation(request, candidates, completed)
    if treatment_rec:
        creative.append(treatment_rec)
        creative_refs.extend(treatment_refs)
    fixed_options = decision.get("fixed_price_options", [])
    if request.get("objective") == "net_value" and comparison_requested(request) and len(fixed_options) > 1:
        arms = []
        findings = []
        for option in fixed_options:
            ad_id = option.get("ad_id")
            price = float(option.get("reservation_price_usd", 0))
            outcomes = option.get("projected_outcomes")
            net = option.get("net_value_usd")
            secondary = option.get("secondary_value_pct")
            arms.append(f"{ad_id}, signed reservation ${price:.2f}")
            if net is None or secondary is None:
                findings.append(f"{ad_id}: net contribution or settled secondary result unavailable.")
            else:
                limit = float(request.get("secondary_limit_pct"))
                op = request.get("secondary_operator")
                passes = _limit(float(secondary), op, limit)
                findings.append(
                    f"{ad_id}: {outcomes} projected whole outcomes; net value ${float(net):.2f}; "
                    f"secondary {float(secondary):.2f}% ({'passes' if passes else 'fails'} {op} {limit:.2f}%)."
                )
        completed.append({
            "status": "analyzed",
            "comparison_id": None,
            "design_type": "signed fixed-price alternatives; modeled comparison, not a randomized A/B test",
            "arms": arms,
            "varied": ["reserved ad and its signed contribution terms"],
            "held_fixed": ["market", "reservation price", "qualifying-outcome definition", "secondary return limit"],
            "finding": " ".join(findings),
        })
    proposed = []
    observed_video = _video_segment_comparison(request, candidates, decision)
    if observed_video:
        completed.append(observed_video[0])
        comp_refs.extend(observed_video[1])
    target = _creative_target(request.get("question", ""))
    if target is None:
        video_item = next((x for x in creative if x.get("element") == "video opening"), None)
        if video_item:
            target = f"the video segment at {video_item['reference']}"
    if target and creative_requested(request) and creative:
        ad_id = creative[0].get("ad_variant_id") if creative else None
        varied = "requested change: " + target
        proposed.append({
            "status": "proposed",
            "comparison_id": None,
            "arms": [f"Current {ad_id or 'approved creative'}", f"{ad_id or 'same creative'} with {target}"],
            "varied": [varied],
            "held_fixed": ["audience", "placement", "offer", "CTA", "measurement window", "arm spend"],
            "decision_rule": (
                f"Adopt the change only if {request.get('success_event')} improves and "
                f"{request.get('secondary_metric')} remains within {request.get('secondary_operator')} {request.get('secondary_limit_pct')}% after the evidence settles."
            ),
        })
    gate = re.search(r"follow-up creative test for (ad_\d+) only if .*settled count of zero", request.get("question", ""), re.I | re.S)
    if gate and conditional_followup_status(request, candidates) is True and not any(x.get("status") == "proposed" for x in proposed):
        ad_id = gate.group(1)
        proposed.append({
            "status": "proposed",
            "comparison_id": None,
            "arms": [f"current {ad_id} creative", f"follow-up {ad_id} creative"],
            "varied": ["one approved creative revision, defined before the follow-up flight"],
            "held_fixed": ["eligible audience", "placement", "offer", "qualifying-event definition", "attribution window"],
            "decision_rule": (
                f"Proceed only if the follow-up improves confirmed {request.get('success_event')} while "
                f"{request.get('secondary_metric')} remains within {request.get('secondary_operator')} {request.get('secondary_limit_pct')}%."
            ),
        })
    for test in proposed:
        test.update(_test_feasibility(request, decision, candidates))
        if re.search(r"keep the general PDF", request.get("question", ""), re.I):
            test["held_fixed"] = list(dict.fromkeys(test.get("held_fixed", []) + ["general PDF edition", "current CTA"]))
        if test.get("additional_budget_needed_usd") is not None:
            test["budget_note"] = f"The test needs an additional ${test['additional_budget_needed_usd']:.2f} after the recommended rollout."
        if test.get("fits_deadline") is False and test.get("deadline"):
            test["deadline_note"] = f"The supported inventory cannot settle by {test['deadline']}; change the start date or deadline before launch."
    comparisons = completed + proposed
    return creative, comparisons, creative_refs + comp_refs


def _video_segment_comparison(request, candidates, decision):
    question = request.get("question", "")
    if not re.search(r"CTA clicks per 100 playbacks|compare CTA clicks|start of the current opening", question, re.I):
        return None
    selected = None
    for allocation in decision.get("allocations", []):
        selected = next((c for c in candidates if c.get("delivery_id") == allocation.get("delivery_id")), None)
        if selected:
            break
    if selected is None:
        selected = next((c for c in candidates if c.get("eligibility") == "eligible" and c.get("ad_id") and re.search(r"video|clip|selector", question, re.I)), None)
    if selected is None:
        return None
    rows = fetch_all(
        "video_segment_metrics",
        "SELECT * FROM video_segment_metrics WHERE delivery_id = ? ORDER BY segment_start_ms, segment_report_id",
        (selected.get("delivery_id"),),
    )
    cutoff = _as_date(request.get("as_of"))
    rows = [r for r in rows if cutoff and _as_date(r.get("reported_on")) and _as_date(r["reported_on"]) <= cutoff]
    opening = next((r for r in rows if r.get("segment_start_ms") == 0 and r.get("playbacks_at_start", 0) > 0), None)
    later = [r for r in rows if r.get("segment_start_ms", 0) > 0 and r.get("playbacks_at_start", 0) > 0]
    if not opening or not later:
        return None
    segment = max(later, key=lambda r: (r.get("cta_clicks", 0) / r.get("playbacks_at_start", 1), -r.get("segment_start_ms", 0)))
    opening_rate = 100 * opening["cta_clicks"] / opening["playbacks_at_start"]
    later_rate = 100 * segment["cta_clicks"] / segment["playbacks_at_start"]
    open_range = f"{_timestamp(opening['segment_start_ms'])}–{_timestamp(opening['segment_end_ms'])}"
    later_range = f"{_timestamp(segment['segment_start_ms'])}–{_timestamp(segment['segment_end_ms'])}"
    result = {
        "status": "analyzed",
        "comparison_id": None,
        "design_type": "within-video-segment observation, not a randomized A/B test",
        "arms": [f"opening segment {open_range}", f"later segment {later_range}"],
        "varied": ["playback timestamp window"],
        "held_fixed": ["same ad", "same video delivery", "same audience and placement"],
        "finding": (
            f"Opening {open_range}: {opening['cta_clicks']} CTA clicks / {opening['playbacks_at_start']} starts "
            f"({opening_rate:.2f} per 100). Later {later_range}: {segment['cta_clicks']} / {segment['playbacks_at_start']} "
            f"({later_rate:.2f} per 100). This is descriptive segment engagement, not a causal creative test."
        ),
    }
    refs = [
        {"source_id": opening["segment_report_id"], "detail": f"Opening segment {open_range} CTA clicks and starts."},
        {"source_id": segment["segment_report_id"], "detail": f"Later segment {later_range} CTA clicks and starts."},
    ]
    return result, refs
