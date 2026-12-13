import csv
import json

from main import (
    OUTPUT_COLUMNS,
    _dated_request_contributions,
    build_case_decision,
    decision_to_row,
    validate_rows,
)
from data.repository import load_marketing_requests


def test_existing_sample_cost_per_outcome_allocation_is_preserved():
    requests = load_marketing_requests(sample=True)
    request = requests[0]
    decision = build_case_decision(request)
    with open("dataset/sample_output.csv", encoding="utf-8-sig", newline="") as file:
        sample_plan = next(row for row in csv.DictReader(file) if row["case_id"] == request["case_id"])
    expected = json.loads(sample_plan["allocations_json"])
    actual = [
        {"ad_variant_id": a["ad_id"], "scope": {"scope_id": a["scope_id"]}, "allocation_usd": a["allocation_usd"]}
        for a in decision["allocations"]
    ]
    assert sorted(actual, key=lambda x: (x["ad_variant_id"], x["scope"]["scope_id"])) == sorted(
        expected, key=lambda x: (x["ad_variant_id"], x["scope"]["scope_id"])
    )


def test_output_row_uses_template_schema_and_valid_json_arrays():
    request = load_marketing_requests(sample=True)[0]
    row = decision_to_row(build_case_decision(request), request)
    assert list(row) == OUTPUT_COLUMNS
    assert validate_rows([row], [request], 1)
    for column in ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json", "evidence_refs_json"):
        assert isinstance(json.loads(row[column]), list)


def test_explicit_dated_per_ad_terms_are_extracted_with_their_source_date():
    requests = load_marketing_requests(sample=False)
    request = next(row for row in requests if "published and effective on" in row["question"])
    terms = _dated_request_contributions(request)
    assert terms
    assert all(term["reported_on"] == term["effective_on"] for term in terms.values())
    assert all(term["source_id"] == request["case_id"] for term in terms.values())

