import csv
import io
import re
from collections import Counter

REQUIRED_COLUMNS = {"date", "merchant", "amount", "currency", "status"}
PREVIEW_ROWS = 5
MAX_EXAMPLES = 3


def preview_csv(content: str, sample: int = PREVIEW_ROWS) -> dict:
    """
    Dry-run analysis of a CSV. Parses headers and rows and returns the first
    ``sample`` rows plus a list of detected data-quality issues, WITHOUT
    persisting anything or enqueuing a job. Raises ValueError if required
    columns are missing.
    """
    reader = csv.DictReader(io.StringIO(content))
    fieldnames = [h.strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = fieldnames

    missing = REQUIRED_COLUMNS - set(fieldnames)
    if missing:
        raise ValueError(f"CSV missing required columns: {', '.join(sorted(missing))}")

    rows: list[dict] = []
    for row in reader:
        cleaned = {k.strip(): (v.strip() if v else "") for k, v in row.items() if k}
        if not any(cleaned.values()):
            continue
        rows.append(cleaned)

    return {
        "columns": fieldnames,
        "total_rows": len(rows),
        "preview_rows": rows[:sample],
        "issues": _detect_issues(rows, fieldnames),
    }


def _detect_issues(rows: list[dict], columns: list[str]) -> list[dict]:
    """Flag the data-quality problems the cleaning pipeline will fix."""
    issues: list[dict] = []
    if not rows:
        return issues

    # Exact duplicate rows.
    seen: set = set()
    dupes = 0
    for r in rows:
        key = tuple(sorted(r.items()))
        if key in seen:
            dupes += 1
        else:
            seen.add(key)
    if dupes:
        issues.append(_issue(
            "duplicate_rows", "warning", dupes,
            f"{dupes} exact duplicate row(s) will be removed."))

    # Amounts carrying a currency symbol / non-numeric characters.
    sym = 0
    sym_examples: list[str] = []
    for r in rows:
        a = r.get("amount", "")
        if a and re.search(r"[^\d.\-]", a.replace(",", "")):
            sym += 1
            if len(sym_examples) < MAX_EXAMPLES:
                sym_examples.append(a)
    if sym:
        issues.append(_issue(
            "amount_symbol", "info", sym,
            f"{sym} amount(s) contain a symbol (e.g. $) that will be stripped.",
            sym_examples))

    # Mixed date formats.
    fmts: Counter = Counter()
    for r in rows:
        d = r.get("date", "")
        if d:
            fmts[_date_format(d)] += 1
    if len(fmts) > 1:
        desc = ", ".join(f"{k} ({v})" for k, v in fmts.most_common())
        issues.append(_issue(
            "mixed_date_formats", "info", len(fmts),
            f"Dates appear in {len(fmts)} formats; all normalize to ISO 8601 "
            f"(YYYY-MM-DD). {desc}"))

    # Inconsistent currency casing (e.g. 'inr').
    cur = sum(1 for r in rows if r.get("currency") and r["currency"] != r["currency"].upper())
    if cur:
        issues.append(_issue(
            "currency_casing", "info", cur,
            f"{cur} currency value(s) use inconsistent casing and will be uppercased."))

    # Inconsistent status casing.
    stat = sum(1 for r in rows if r.get("status") and r["status"] != r["status"].upper())
    if stat:
        issues.append(_issue(
            "status_casing", "info", stat,
            f"{stat} status value(s) use inconsistent casing and will be uppercased."))

    # Missing transaction IDs.
    if "txn_id" in columns:
        miss = sum(1 for r in rows if not r.get("txn_id"))
        if miss:
            issues.append(_issue(
                "missing_txn_id", "info", miss,
                f"{miss} row(s) have no transaction ID."))

    # Missing categories.
    if "category" in columns:
        miss = sum(1 for r in rows if not r.get("category"))
        if miss:
            issues.append(_issue(
                "missing_category", "info", miss,
                f"{miss} row(s) have no category; they'll be set to 'Uncategorised' "
                f"and AI-classified."))

    return issues


def _issue(type_: str, severity: str, count: int, message: str, examples=None) -> dict:
    issue = {"type": type_, "severity": severity, "count": count, "message": message}
    if examples:
        issue["examples"] = examples
    return issue


def _date_format(s: str) -> str:
    s = s.strip()
    if re.match(r"^\d{1,2}-\d{1,2}-\d{4}$", s):
        return "DD-MM-YYYY"
    if re.match(r"^\d{4}/\d{1,2}/\d{1,2}$", s):
        return "YYYY/MM/DD"
    if re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", s):
        return "YYYY-MM-DD"
    return "other"
