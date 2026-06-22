from app.services.data_cleaner import clean_amount, clean_transactions, normalize_date


class TestNormalizeDate:
    def test_dd_mm_yyyy(self):
        assert normalize_date("04-09-2024") == "2024-09-04"

    def test_yyyy_mm_dd_slash(self):
        assert normalize_date("2024/02/05") == "2024-02-05"

    def test_iso_passthrough(self):
        assert normalize_date("2024-07-15") == "2024-07-15"

    def test_empty(self):
        assert normalize_date("") == ""

    def test_unparseable_returns_original(self):
        assert normalize_date("not-a-date") == "not-a-date"


class TestCleanAmount:
    def test_dollar_prefix_stripped(self):
        assert clean_amount("$11325.79") == 11325.79

    def test_plain_number(self):
        assert clean_amount("10882.55") == 10882.55

    def test_commas_stripped(self):
        assert clean_amount("1,234.50") == 1234.50

    def test_empty_is_zero(self):
        assert clean_amount("") == 0.0

    def test_garbage_is_zero(self):
        assert clean_amount("abc") == 0.0


class TestCleanTransactions:
    def _row(self, **overrides):
        row = {
            "txn_id": "TXN1",
            "date": "04-09-2024",
            "merchant": "Swiggy",
            "amount": "100.0",
            "currency": "inr",
            "status": "success",
            "category": "Food",
            "account_id": "ACC1",
            "notes": "",
        }
        row.update(overrides)
        return row

    def test_status_and_currency_uppercased(self):
        [out] = clean_transactions([self._row(status="success", currency="inr")])
        assert out["status"] == "SUCCESS"
        assert out["currency"] == "INR"

    def test_blank_category_filled(self):
        [out] = clean_transactions([self._row(category="")])
        assert out["category"] == "Uncategorised"

    def test_amount_is_float(self):
        [out] = clean_transactions([self._row(amount="$250.5")])
        assert out["amount"] == 250.5

    def test_exact_duplicates_removed(self):
        rows = [self._row(), self._row()]  # identical
        out = clean_transactions(rows)
        assert len(out) == 1

    def test_distinct_rows_kept(self):
        out = clean_transactions([self._row(txn_id="A"), self._row(txn_id="B")])
        assert len(out) == 2
