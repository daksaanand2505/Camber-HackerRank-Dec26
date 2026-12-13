from data.database import fetch_all


def get_delivery(delivery_id: str) -> dict | None:
    """Retrieve one delivery record."""
    rows = fetch_all(
        "delivery_report",
        "SELECT * FROM delivery_report WHERE delivery_id = ?",
        (delivery_id,),
    )
    return rows[0] if rows else None


def get_outcome_reports(delivery_id: str, success_event: str) -> list[dict]:
    """Retrieve only the exact qualifying outcome event."""
    return fetch_all(
        "outcome_reports",
        """
        SELECT *
        FROM outcome_reports
        WHERE delivery_id = ?
          AND event = ?
          AND stage = 'outcome'
        ORDER BY reported_on, report_id
        """,
        (delivery_id, success_event),
    )


def get_secondary_reports(delivery_id: str, secondary_metric: str) -> list[dict]:
    """Retrieve reports for the exact requested secondary metric."""
    return fetch_all(
        "secondary_reports",
        """
        SELECT *
        FROM secondary_reports
        WHERE delivery_id = ?
          AND metric = ?
        ORDER BY reported_on, report_id
        """,
        (delivery_id, secondary_metric),
    )


def get_scope_ad_limits(scope_id: str, ad_id: str) -> list[dict]:
    """Retrieve the limit history for one scope and ad."""
    return fetch_all(
        "ad_limits",
        """
        SELECT *
        FROM ad_limits
        WHERE scope_id = ?
          AND ad_id = ?
        ORDER BY effective_on, reported_on
        """,
        (scope_id, ad_id),
    )
