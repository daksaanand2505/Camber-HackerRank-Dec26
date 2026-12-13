
import csv

from config import MARKETING_REQUESTS_FILE, SAMPLE_REQUESTS_FILE
from data.database import fetch_all


def load_marketing_requests(sample: bool = False) -> list[dict]:
    """Load the full or sample marketing request CSV."""

    file_path = SAMPLE_REQUESTS_FILE if sample else MARKETING_REQUESTS_FILE

    with file_path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def get_campaign_ads(campaign_id: str) -> list[dict]:
    """Retrieve all ads belonging to a campaign."""

    return fetch_all(
        "ads",
        """
        SELECT ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand
        FROM ads
        WHERE campaign_id = ?
        ORDER BY ad_id
        """,
        (campaign_id,),
    )


def get_case_scopes(case_id: str) -> list[dict]:
    """Retrieve all delivery scopes associated with a case."""

    return fetch_all(
        "case_scopes",
        """
        SELECT *
        FROM case_scopes
        WHERE case_id = ?
        ORDER BY scope_id
        """,
        (case_id,),
    )


def get_scope_deliveries(scope_id: str) -> list[dict]:
    """Retrieve delivery records associated with a scope."""

    return fetch_all(
        "delivery_report",
        """
        SELECT *
        FROM delivery_report
        WHERE scope_id = ?
        ORDER BY delivery_date
        """,
        (scope_id,),
    )


def get_ad_limits(scope_id: str, ad_id: str) -> list[dict]:
    """Retrieve applicable limits for a scope and ad."""

    return fetch_all(
        "ad_limits",
        """
        SELECT *
        FROM ad_limits
        WHERE scope_id = ? AND ad_id = ?
        ORDER BY effective_on, reported_on
        """,
        (scope_id, ad_id),
    )
