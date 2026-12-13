import csv
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "dataset"

TARGETS = ["case_58", "case_59", "case_209", "case_388", "case_442"]

def rows(db, sql, params=()):
    con = sqlite3.connect(DATA / f"{db}.sqlite")
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()

with (DATA / "marketing_requests.csv").open(
    encoding="utf-8-sig", newline=""
) as f:
    requests = {r["case_id"]: r for r in csv.DictReader(f)}

for case_id in TARGETS:
    req = requests.get(case_id)
    if not req:
        print(f"\n{'='*70}\n{case_id}: REQUEST NOT FOUND")
        continue

    print(f"\n{'='*90}")
    print("REQUEST:", json.dumps({
        k: req.get(k) for k in (
            "case_id", "campaign_id", "as_of", "decision_deadline",
            "budget_usd", "objective", "success_event",
            "secondary_metric", "secondary_operator", "secondary_limit_pct",
            "question"
        )
    }, indent=2))

    scopes = rows(
        "case_scopes",
        "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
        (case_id,)
    )

    for scope in scopes:
        print("\nSCOPE:", json.dumps(scope, indent=2))
        deliveries = rows(
            "delivery_report",
            "SELECT * FROM delivery_report WHERE scope_id = ? ORDER BY delivery_date, delivery_id",
            (scope["scope_id"],)
        )

        for delivery in deliveries:
            did = delivery["delivery_id"]
            print("\nDELIVERY:", json.dumps(delivery, indent=2))

            outcomes = rows(
                "outcome_reports",
                """SELECT report_id, delivery_id, event, stage, count,
                          reported_on, settles_on, measurement_definition
                   FROM outcome_reports
                   WHERE delivery_id = ? AND event = ?
                   ORDER BY reported_on, report_id""",
                (did, req["success_event"])
            )
            print("EXACT OUTCOME HISTORY:", json.dumps(outcomes, indent=2))

            secondary = rows(
                "secondary_reports",
                """SELECT *
                   FROM secondary_reports
                   WHERE delivery_id = ? AND metric = ?
                   ORDER BY reported_on, report_id""",
                (did, req["secondary_metric"])
            )
            print("EXACT SECONDARY HISTORY:", json.dumps(secondary, indent=2))

            limits = rows(
                "ad_limits",
                """SELECT *
                   FROM ad_limits
                   WHERE scope_id = ? AND ad_id = ?
                   ORDER BY effective_on, reported_on""",
                (scope["scope_id"], delivery["ad_id"])
            )
            print("AD LIMIT HISTORY:", json.dumps(limits, indent=2))
