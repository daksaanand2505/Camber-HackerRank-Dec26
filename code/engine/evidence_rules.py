
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Any


def parse_date(value: Any) -> date | None:
    """Parse an ISO date safely. Datetime values are normalized to dates."""
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid date value: {value!r}") from exc


def _cutoff(as_of: Any) -> date:
    parsed = parse_date(as_of)
    if parsed is None:
        raise ValueError("A valid as_of date is required.")
    return parsed


def _number(value: Any) -> bool:
    """True only for finite numeric values; booleans are not numbers here."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    )


def _same_value(left: Any, right: Any) -> bool:
    """Compare records while ignoring their unique identifiers."""
    date_fields = {"reported_on", "settles_on", "effective_on"}
    ignored_fields = {"report_id", "limit_id", "id", "source_id"}

    for key in (set(left) | set(right)) - ignored_fields:
        a = left.get(key)
        b = right.get(key)

        if key in date_fields:
            try:
                a = parse_date(a)
                b = parse_date(b)
            except ValueError:
                pass

        if a != b:
            return False

    return True


def is_known_by(report: dict, as_of: str) -> bool:
    reported_on = parse_date(report.get("reported_on"))
    cutoff = _cutoff(as_of)
    return reported_on is not None and reported_on <= cutoff


def classify_scope(scope: dict) -> str:
    eligible = scope.get("eligible")

    if isinstance(eligible, bool):
        return "eligible" if eligible else "ineligible"

    if isinstance(eligible, int) and eligible in (0, 1):
        return "eligible" if eligible == 1 else "ineligible"

    return "unknown_eligibility"


def classify_outcome_report(report: dict, as_of: str) -> dict:
    """Classify one outcome report without treating missing counts as zero."""
    cutoff = _cutoff(as_of)

    try:
        reported_on = parse_date(report.get("reported_on"))
        settles_on = parse_date(report.get("settles_on"))
    except ValueError:
        return {"value": None, "status": "invalid"}

    if reported_on is None or reported_on > cutoff:
        return {"value": None, "status": "unavailable"}

    if settles_on is not None and settles_on > cutoff:
        return {"value": None, "status": "pending"}

    count = report.get("count")

    if count is None:
        return {"value": None, "status": "unavailable"}

    if not _number(count) or count < 0 or not float(count).is_integer():
        return {"value": None, "status": "invalid"}

    return {"value": int(count), "status": "confirmed"}


def resolve_outcome_reports(reports: list[dict], as_of: str) -> dict:
    """
    Resolve report revisions using only reports visible by the cutoff.
    The latest visible report supersedes earlier snapshots, even when pending.
    """
    cutoff = _cutoff(as_of)
    visible = []

    for report in reports:
        try:
            reported_on = parse_date(report.get("reported_on"))
        except ValueError:
            continue

        if reported_on is not None and reported_on <= cutoff:
            visible.append((reported_on, report))

    if not visible:
        return {
            "value": None,
            "status": "unavailable",
            "report_id": None,
            "reason": "No outcome report was available by the cutoff.",
        }

    latest_date = max(item[0] for item in visible)
    latest = [
        report for report_date, report in visible
        if report_date == latest_date
    ]

    chosen = latest[0]

    if any(not _same_value(chosen, other) for other in latest[1:]):
        return {
            "value": None,
            "status": "ambiguous",
            "report_id": None,
            "reason": "Conflicting outcome reports share the latest report date.",
        }

    result = classify_outcome_report(chosen, as_of)
    result["report_id"] = chosen.get("report_id")
    result["reported_on"] = chosen.get("reported_on")
    result["measurement_definition"] = chosen.get("measurement_definition")
    result["selected_report"] = chosen
    return result


def classify_secondary_report(
    report: dict,
    as_of: str,
    delivery_date: str | None = None,
) -> dict:
    """
    Classify one secondary report.
    value is a fraction; value_pct is its percentage equivalent.
    """
    cutoff = _cutoff(as_of)

    try:
        reported_on = parse_date(report.get("reported_on"))
        settles_on = parse_date(report.get("settles_on"))
        delivered_on = parse_date(delivery_date)
    except ValueError:
        return {
            "value": None,
            "value_pct": None,
            "status": "invalid",
        }

    if reported_on is None or reported_on > cutoff:
        return {
            "value": None,
            "value_pct": None,
            "status": "unavailable",
        }

    if settles_on is not None and settles_on > cutoff:
        return {
            "value": None,
            "value_pct": None,
            "status": "pending",
        }

    if delivered_on is None:
        return {
            "value": None,
            "value_pct": None,
            "status": "unavailable",
            "reason": "Delivery date is required to verify the measurement window.",
        }

    window_days = report.get("window_days")

    if (
        not isinstance(window_days, int)
        or isinstance(window_days, bool)
        or window_days <= 0
    ):
        return {
            "value": None,
            "value_pct": None,
            "status": "unavailable",
            "reason": "A valid positive measurement window is required.",
        }

    window_end = delivered_on + timedelta(days=window_days)

    if cutoff < window_end:
        return {
            "value": None,
            "value_pct": None,
            "status": "partial_window",
            "window_end": window_end.isoformat(),
        }

    numerator = report.get("numerator")
    denominator = report.get("denominator")

    if numerator is None or denominator is None:
        return {
            "value": None,
            "value_pct": None,
            "status": "unavailable",
        }

    if (
        not _number(numerator)
        or not _number(denominator)
        or numerator < 0
        or denominator <= 0
        or numerator > denominator
    ):
        return {
            "value": None,
            "value_pct": None,
            "status": "invalid",
        }

    fraction = numerator / denominator

    return {
        "value": fraction,
        "value_pct": fraction * 100,
        "unit": "fraction",
        "percentage_unit": "percent",
        "status": "confirmed",
        "numerator": numerator,
        "denominator": denominator,
        "window_days": window_days,
        "window_end": window_end.isoformat(),
    }


def resolve_secondary_reports(
    reports: list[dict],
    as_of: str,
    delivery_date: str | None = None,
) -> dict:
    """Resolve revisions for one exact secondary metric."""
    cutoff = _cutoff(as_of)
    visible = []

    for report in reports:
        try:
            reported_on = parse_date(report.get("reported_on"))
        except ValueError:
            continue

        if reported_on is not None and reported_on <= cutoff:
            visible.append((reported_on, report))

    if not visible:
        return {
            "value": None,
            "value_pct": None,
            "status": "unavailable",
            "report_id": None,
        }

    latest_date = max(item[0] for item in visible)
    latest = [
        report for report_date, report in visible
        if report_date == latest_date
    ]

    chosen = latest[0]

    if any(not _same_value(chosen, other) for other in latest[1:]):
        return {
            "value": None,
            "value_pct": None,
            "status": "ambiguous",
            "report_id": None,
            "reason": "Conflicting secondary reports share the latest report date.",
        }

    result = classify_secondary_report(chosen, as_of, delivery_date)
    result["report_id"] = chosen.get("report_id")
    result["reported_on"] = chosen.get("reported_on")
    result["selected_report"] = chosen
    return result


def resolve_ad_limit(limits: list[dict], as_of: str) -> dict:
    """
    Resolve the latest ad limit effective and known by the cutoff.
    remaining_capacity is preserved separately; it is not a USD amount.
    """
    cutoff = _cutoff(as_of)
    candidates = []

    for limit in limits:
        try:
            reported_on = parse_date(limit.get("reported_on"))
            effective_on = parse_date(limit.get("effective_on"))
        except ValueError:
            continue

        if (
            reported_on is not None
            and effective_on is not None
            and reported_on <= cutoff
            and effective_on <= cutoff
        ):
            candidates.append((effective_on, reported_on, limit))

    if not candidates:
        return {
            "status": "unavailable",
            "record": None,
            "reason": "No ad limit was both reported and effective by the cutoff.",
        }

    latest_effective = max(item[0] for item in candidates)
    effective_candidates = [
        item for item in candidates if item[0] == latest_effective
    ]

    latest_reported = max(item[1] for item in effective_candidates)
    latest = [
        item[2]
        for item in effective_candidates
        if item[1] == latest_reported
    ]

    chosen = latest[0]

    if any(not _same_value(chosen, other) for other in latest[1:]):
        return {
            "status": "ambiguous",
            "record": None,
            "reason": "Conflicting ad limits share the latest effective and reported dates.",
        }

    return {
        "status": "resolved",
        "record": chosen,
        "reason": None,
    }
