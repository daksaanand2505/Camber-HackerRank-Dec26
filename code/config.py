from pathlib import Path
# Project name
PROJECT_NAME = "CAMBER"

# Project root directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Dataset directory
DATASET_DIR = PROJECT_ROOT / "dataset"

# SQLite database locations
DATABASES = {
    "case_scopes": DATASET_DIR / "case_scopes.sqlite",
    "ad_limits": DATASET_DIR / "ad_limits.sqlite",
    "ads": DATASET_DIR / "ads.sqlite",
    "delivery_report": DATASET_DIR / "delivery_report.sqlite",
    "outcome_reports": DATASET_DIR / "outcome_reports.sqlite",
    "secondary_reports": DATASET_DIR / "secondary_reports.sqlite",
    "ab_tests": DATASET_DIR / "ab_tests.sqlite",
    "video_segment_metrics": DATASET_DIR / "video_segment_metrics.sqlite",
}

# Main CSV files
MARKETING_REQUESTS_FILE = DATASET_DIR / "marketing_requests.csv"
SAMPLE_REQUESTS_FILE = DATASET_DIR / "sample_marketing_requests.csv"
OUTPUT_TEMPLATE_FILE = DATASET_DIR / "output.csv"