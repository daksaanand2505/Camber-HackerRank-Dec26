import pytest

from engine.evidence_rules import (
    parse_date,
    classify_scope,
    classify_outcome_report,
    resolve_outcome_reports,
    classify_secondary_report,
    resolve_secondary_reports,
    resolve_ad_limit,
)


# 1. Date validation

def test_invalid_date():
    with pytest.raises(ValueError):
        parse_date("2026-02-30")


def test_valid_date():
    assert str(parse_date("2026-08-28")) == "2026-08-28"


# 2. Scope eligibility

def test_unknown_eligibility_is_not_eligible():
    assert classify_scope({"eligible": None}) == "unknown_eligibility"
    assert classify_scope({"eligible": "1"}) == "unknown_eligibility"


def test_valid_eligibility():
    assert classify_scope({"eligible": 1}) == "eligible"
    assert classify_scope({"eligible": 0}) == "ineligible"


# 3. Outcome reports

def test_missing_outcome_is_not_zero():
    report = {
        "reported_on": "2026-08-28",
        "settles_on": None,
        "count": None,
    }

    result = classify_outcome_report(report, "2026-08-28")

    assert result["status"] == "unavailable"
    assert result["value"] is None


def test_future_settlement_is_pending():
    report = {
        "reported_on": "2026-08-28",
        "settles_on": "2026-09-01",
        "count": None,
    }

    result = classify_outcome_report(report, "2026-08-28")

    assert result["status"] == "pending"


def test_future_report_is_not_used():
    reports = [
        {
            "report_id": "old",
            "reported_on": "2026-07-16",
            "settles_on": None,
            "count": 220,
        },
        {
            "report_id": "future",
            "reported_on": "2026-07-25",
            "settles_on": None,
            "count": 120,
        },
    ]

    result = resolve_outcome_reports(reports, "2026-07-24")

    assert result["value"] == 220
    assert result["report_id"] == "old"


def test_latest_pending_report_supersedes_old_report():
    reports = [
        {
            "report_id": "old",
            "reported_on": "2026-08-20",
            "settles_on": None,
            "count": 40,
        },
        {
            "report_id": "latest",
            "reported_on": "2026-08-28",
            "settles_on": "2026-09-01",
            "count": None,
        },
    ]

    result = resolve_outcome_reports(reports, "2026-08-28")

    assert result["status"] == "pending"
    assert result["value"] is None


def test_conflicting_same_day_outcomes_are_ambiguous():
    reports = [
        {
            "report_id": "r1",
            "reported_on": "2026-08-28",
            "settles_on": None,
            "count": 17,
        },
        {
            "report_id": "r2",
            "reported_on": "2026-08-28",
            "settles_on": None,
            "count": 19,
        },
    ]

    result = resolve_outcome_reports(reports, "2026-08-28")

    assert result["status"] == "ambiguous"


# 4. Secondary metrics

def test_secondary_rate_and_percentage():
    report = {
        "reported_on": "2026-08-08",
        "settles_on": None,
        "window_days": 7,
        "numerator": 3,
        "denominator": 25,
    }

    result = classify_secondary_report(
        report,
        "2026-08-08",
        "2026-08-01",
    )

    assert result["status"] == "confirmed"
    assert result["value"] == pytest.approx(0.12)
    assert result["value_pct"] == pytest.approx(12.0)


def test_incomplete_secondary_window():
    report = {
        "reported_on": "2026-08-07",
        "settles_on": None,
        "window_days": 7,
        "numerator": 3,
        "denominator": 25,
    }

    result = classify_secondary_report(
        report,
        "2026-08-07",
        "2026-08-01",
    )

    assert result["status"] == "partial_window"


def test_missing_window_metadata_is_unavailable():
    report = {
        "reported_on": "2026-08-07",
        "settles_on": None,
        "numerator": 3,
        "denominator": 25,
    }

    result = classify_secondary_report(
        report,
        "2026-08-08",
        "2026-08-01",
    )

    assert result["status"] == "unavailable"


def test_latest_secondary_report_is_selected():
    reports = [
        {
            "report_id": "old",
            "reported_on": "2026-08-07",
            "settles_on": None,
            "window_days": 7,
            "numerator": 1,
            "denominator": 25,
        },
        {
            "report_id": "latest",
            "reported_on": "2026-08-08",
            "settles_on": None,
            "window_days": 7,
            "numerator": 3,
            "denominator": 25,
        },
    ]

    result = resolve_secondary_reports(
        reports,
        "2026-08-08",
        "2026-08-01",
    )

    assert result["report_id"] == "latest"
    assert result["value_pct"] == pytest.approx(12.0)


# 5. Ad limits

def test_future_ad_limit_is_excluded():
    limits = [
        {
            "limit_id": "current",
            "reported_on": "2026-06-01",
            "effective_on": "2026-06-01",
            "max_spend_usd": 62,
            "remaining_capacity": 12,
        },
        {
            "limit_id": "future",
            "reported_on": "2026-06-01",
            "effective_on": "2026-06-03",
            "max_spend_usd": 57,
            "remaining_capacity": 10,
        },
    ]

    result = resolve_ad_limit(limits, "2026-06-02")

    assert result["status"] == "resolved"
    assert result["record"]["max_spend_usd"] == 62
    assert result["record"]["remaining_capacity"] == 12


def test_conflicting_ad_limits_are_ambiguous():
    limits = [
        {
            "limit_id": "l1",
            "reported_on": "2026-06-01",
            "effective_on": "2026-06-01",
            "max_spend_usd": 62,
        },
        {
            "limit_id": "l2",
            "reported_on": "2026-06-01",
            "effective_on": "2026-06-01",
            "max_spend_usd": 57,
        },
    ]

    result = resolve_ad_limit(limits, "2026-06-02")

    assert result["status"] == "ambiguous"