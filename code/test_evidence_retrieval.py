from data.repository import (
    load_marketing_requests,
    get_case_scopes,
    get_scope_deliveries,
)
from data.evidence import (
    get_outcome_reports,
    get_secondary_reports,
    get_scope_ad_limits,
)
from engine.evidence_rules import (
    classify_scope,
    classify_outcome_report,
    classify_secondary_report,
    resolve_ad_limit,
)

requests = load_marketing_requests(sample=True)
request = requests[0]

print("REQUEST:", request["case_id"])
print("SUCCESS EVENT:", request["success_event"])

as_of = request["as_of"]

scopes = get_case_scopes(request["case_id"])

for scope in scopes:
    if classify_scope(scope) != "eligible":
        continue

    print("\nELIGIBLE SCOPE:", scope["scope_id"])

    deliveries = get_scope_deliveries(scope["scope_id"])

    for delivery in deliveries:
        ad_id = delivery["ad_id"]
        delivery_id = delivery["delivery_id"]

        print("\nDELIVERY:", delivery_id, "| AD:", ad_id)

        outcomes = get_outcome_reports(
            delivery_id,
            request["success_event"],
        )

        for outcome in outcomes:
            print("OUTCOME:", classify_outcome_report(outcome, as_of))

        secondary_reports = get_secondary_reports(
            delivery_id,
            request["secondary_metric"],
        )

        for report in secondary_reports:
            print(
                "SECONDARY:",
                classify_secondary_report(
                    report,
                    as_of,
                    delivery["delivery_date"],
                ),
            )

        limits = get_scope_ad_limits(scope["scope_id"], ad_id)

        print("AD LIMIT:", resolve_ad_limit(limits, as_of))
