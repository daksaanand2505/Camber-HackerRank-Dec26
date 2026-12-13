
from data.repository import (
    load_marketing_requests,
    get_case_scopes,
    get_scope_deliveries,
)
from engine.evidence_rules import classify_scope
from engine.delivery_resolver import resolve_delivery_evidence


request = load_marketing_requests(sample=True)[0]
scopes = get_case_scopes(request["case_id"])

print("CASE:", request["case_id"])
print("AS OF:", request["as_of"])

for scope in scopes:
    if classify_scope(scope) != "eligible":
        continue

    deliveries = get_scope_deliveries(scope["scope_id"])

    for delivery in deliveries:
        result = resolve_delivery_evidence(
            delivery,
            scope,
            request,
        )

        print("\n" + "=" * 60)
        for key, value in result.items():
            print(f"{key}: {value}")
