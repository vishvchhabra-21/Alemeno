import logging
import re
from datetime import datetime

from dateutil import parser as dateutil_parser

logger = logging.getLogger(__name__)


def clean_transactions(rows: list[dict]) -> list[dict]:
    """
    Clean raw CSV rows:
    1. Normalize dates to ISO 8601
    2. Strip currency symbols from amounts
    3. Uppercase status values
    4. Fill missing categories with 'Uncategorised'
    5. Uppercase currency codes
    6. Remove exact duplicate rows
    """
    cleaned = []
    for row in rows:
        row = dict(row)  # Make a copy

        # 1. Normalize date
        row["date"] = normalize_date(row.get("date", ""))

        # 2. Clean amount - strip $ and other currency symbols
        row["amount"] = clean_amount(row.get("amount", ""))

        # 3. Uppercase status
        status = row.get("status", "")
        row["status"] = status.strip().upper() if status else "UNKNOWN"

        # 4. Uppercase currency
        currency = row.get("currency", "")
        row["currency"] = currency.strip().upper() if currency else "INR"

        # 5. Fill missing category
        category = row.get("category", "")
        if not category or not category.strip():
            row["category"] = "Uncategorised"
        else:
            row["category"] = category.strip()

        # Clean up other fields
        row["txn_id"] = row.get("txn_id", "").strip() if row.get("txn_id") else ""
        row["merchant"] = row.get("merchant", "").strip() if row.get("merchant") else ""
        row["account_id"] = row.get("account_id", "").strip() if row.get("account_id") else ""
        row["notes"] = row.get("notes", "").strip() if row.get("notes") else ""

        cleaned.append(row)

    # 6. Remove exact duplicates (based on all fields as a tuple)
    before_dedup = len(cleaned)
    seen = set()
    deduped = []
    for row in cleaned:
        # Create a hashable key from all values
        key = tuple(sorted(row.items()))
        if key not in seen:
            seen.add(key)
            deduped.append(row)

    logger.info(f"Removed {before_dedup - len(deduped)} duplicate rows")
    return deduped


def normalize_date(date_str: str) -> str:
    """
    Convert various date formats to ISO 8601 (YYYY-MM-DD).
    Handles: DD-MM-YYYY, YYYY/MM/DD, YYYY-MM-DD, etc.
    """
    if not date_str or not date_str.strip():
        return ""

    date_str = date_str.strip()

    # Try DD-MM-YYYY format first (common in Indian data)
    dd_mm_yyyy = re.match(r"^(\d{1,2})-(\d{1,2})-(\d{4})$", date_str)
    if dd_mm_yyyy:
        day, month, year = dd_mm_yyyy.groups()
        try:
            dt = datetime(int(year), int(month), int(day))
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Try YYYY/MM/DD format
    yyyy_mm_dd_slash = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", date_str)
    if yyyy_mm_dd_slash:
        year, month, day = yyyy_mm_dd_slash.groups()
        try:
            dt = datetime(int(year), int(month), int(day))
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

    # Fallback: use dateutil parser
    try:
        dt = dateutil_parser.parse(date_str, dayfirst=False)
        return dt.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        logger.warning(f"Could not parse date: {date_str}")
        return date_str


def clean_amount(amount_str: str) -> float:
    """Strip currency symbols ($, ₹) and commas, convert to float."""
    if not amount_str:
        return 0.0

    amount_str = str(amount_str).strip()
    # Remove currency symbols and commas
    amount_str = re.sub(r"[$₹,\s]", "", amount_str)

    try:
        return round(float(amount_str), 2)
    except (ValueError, TypeError):
        logger.warning(f"Could not parse amount: {amount_str}")
        return 0.0
