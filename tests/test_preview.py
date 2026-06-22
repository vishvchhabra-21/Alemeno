import pytest

from app.services.preview import preview_csv

HEADER = "txn_id,date,merchant,amount,currency,status,category,account_id,notes"


def _csv(*rows):
    return "\n".join([HEADER, *rows]) + "\n"


def _types(out):
    return {i["type"] for i in out["issues"]}


def test_missing_required_columns_raises():
    with pytest.raises(ValueError):
        preview_csv("foo,bar\n1,2\n")


def test_returns_first_five_rows_only():
    rows = [f"TXN{i},2024-01-01,Amazon,100,INR,SUCCESS,Shopping,ACC1," for i in range(10)]
    out = preview_csv(_csv(*rows))
    assert out["total_rows"] == 10
    assert len(out["preview_rows"]) == 5
    assert out["columns"][0] == "txn_id"


def test_detects_duplicate_rows():
    row = "TXN1,2024-01-01,Amazon,100,INR,SUCCESS,Shopping,ACC1,"
    out = preview_csv(_csv(row, row, row))
    assert "duplicate_rows" in _types(out)
    dup = next(i for i in out["issues"] if i["type"] == "duplicate_rows")
    assert dup["count"] == 2  # 3 identical rows -> 2 duplicates


def test_detects_symbol_and_casing():
    out = preview_csv(_csv("TXN1,2024-01-01,Swiggy,$11325.79,inr,success,Food,ACC1,"))
    t = _types(out)
    assert {"amount_symbol", "currency_casing", "status_casing"} <= t
    sym = next(i for i in out["issues"] if i["type"] == "amount_symbol")
    assert "$11325.79" in sym["examples"]


def test_detects_mixed_date_formats():
    out = preview_csv(_csv(
        "TXN1,01-01-2024,Amazon,100,INR,SUCCESS,Shopping,ACC1,",
        "TXN2,2024/02/05,Amazon,100,INR,SUCCESS,Shopping,ACC1,",
    ))
    assert "mixed_date_formats" in _types(out)


def test_detects_missing_id_and_category():
    out = preview_csv(_csv(",2024-01-01,Amazon,100,INR,SUCCESS,,ACC1,"))
    assert {"missing_txn_id", "missing_category"} <= _types(out)


def test_clean_file_has_no_issues():
    out = preview_csv(_csv(
        "TXN1,2024-01-01,Amazon,100,INR,SUCCESS,Shopping,ACC1,",
        "TXN2,2024-01-02,Flipkart,200,INR,FAILED,Shopping,ACC2,",
    ))
    assert out["issues"] == []
