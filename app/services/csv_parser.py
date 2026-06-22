import csv
import io
import logging

logger = logging.getLogger(__name__)


def parse_csv(file_path: str) -> list[dict]:
    """
    Read a CSV file and return a list of row dictionaries.
    Validates that required columns are present.
    """
    with open(file_path, "r", encoding="utf-8-sig") as f:
        content = f.read()

    # Handle both \r\n and \n line endings
    reader = csv.DictReader(io.StringIO(content))

    # Normalize header names
    if reader.fieldnames:
        reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]

    required_columns = {"date", "merchant", "amount", "currency", "status"}
    if reader.fieldnames:
        available = set(reader.fieldnames)
        missing = required_columns - available
        if missing:
            raise ValueError(f"CSV missing required columns: {', '.join(missing)}")

    rows = []
    for row in reader:
        # Strip whitespace from all values
        cleaned = {k.strip(): (v.strip() if v else v) for k, v in row.items()}
        # Skip completely empty rows
        if all(not v for v in cleaned.values()):
            continue
        rows.append(cleaned)

    logger.info(f"Parsed {len(rows)} rows from CSV")
    return rows
