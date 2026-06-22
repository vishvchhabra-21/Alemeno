import json

import pytest

from app.services import llm_service
from app.services.llm_service import (
    _extract_json,
    classify_transactions,
    generate_summary,
)


class TestExtractJson:
    def test_bare_object(self):
        assert _extract_json('{"a": 1}') == {"a": 1}

    def test_fenced_json(self):
        assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}

    def test_trailing_prose_trimmed(self):
        assert _extract_json('Here you go: {"a": 1}. Thanks!') == {"a": 1}

    def test_array(self):
        assert _extract_json("[1, 2, 3]") == [1, 2, 3]

    def test_invalid_raises(self):
        with pytest.raises(json.JSONDecodeError):
            _extract_json("no json here")


def _uncat(merchant="Mystery Shop"):
    return {"merchant": merchant, "amount": 100, "notes": "", "category": "Uncategorised"}


class TestClassifyTransactions:
    def test_assigns_category(self, monkeypatch):
        monkeypatch.setattr(
            llm_service,
            "_call_groq",
            lambda *_a, **_k: json.dumps(
                {"classifications": [{"index": 1, "category": "Food"}]}
            ),
        )
        txns = [_uncat()]
        classify_transactions(txns)
        assert txns[0]["llm_category"] == "Food"
        assert txns[0]["llm_failed"] is False
        # Only this row's result is stored, not the whole batch blob.
        assert txns[0]["llm_raw_response"] == json.dumps({"category": "Food"})

    def test_invalid_category_coerced_to_other(self, monkeypatch):
        monkeypatch.setattr(
            llm_service,
            "_call_groq",
            lambda *_a, **_k: json.dumps(
                {"classifications": [{"index": 1, "category": "Bogus"}]}
            ),
        )
        txns = [_uncat()]
        classify_transactions(txns)
        assert txns[0]["llm_category"] == "Other"

    def test_llm_failure_marks_failed_not_raise(self, monkeypatch):
        monkeypatch.setattr(llm_service, "_call_groq", lambda *_a, **_k: None)
        txns = [_uncat()]
        classify_transactions(txns)  # must not raise
        assert txns[0]["llm_failed"] is True

    def test_malformed_response_marks_failed(self, monkeypatch):
        monkeypatch.setattr(llm_service, "_call_groq", lambda *_a, **_k: "garbage")
        txns = [_uncat()]
        classify_transactions(txns)
        assert txns[0]["llm_failed"] is True

    def test_categorised_rows_untouched(self, monkeypatch):
        monkeypatch.setattr(
            llm_service, "_call_groq", lambda *_a, **_k: pytest.fail("should not call LLM")
        )
        txns = [{"merchant": "Swiggy", "amount": 1, "notes": "", "category": "Food"}]
        classify_transactions(txns)
        assert "llm_category" not in txns[0]


class TestGenerateSummary:
    def _txns(self):
        return [
            {"merchant": "Amazon", "amount": 1000, "currency": "INR", "is_anomaly": False},
            {"merchant": "Amazon", "amount": 500, "currency": "INR", "is_anomaly": True},
            {"merchant": "Zomato", "amount": 20, "currency": "USD", "is_anomaly": False},
        ]

    def test_totals_computed_deterministically(self, monkeypatch):
        monkeypatch.setattr(
            llm_service,
            "_call_groq",
            lambda *_a, **_k: json.dumps({"narrative": "ok", "risk_level": "low"}),
        )
        out = generate_summary(self._txns())
        assert out["total_spend_inr"] == 1500
        assert out["total_spend_usd"] == 20
        assert out["anomaly_count"] == 1
        assert out["top_merchants"][0]["name"] == "Amazon"
        assert out["risk_level"] == "low"
        assert out["narrative"] == "ok"

    def test_fallback_narrative_when_llm_down(self, monkeypatch):
        monkeypatch.setattr(llm_service, "_call_groq", lambda *_a, **_k: None)
        out = generate_summary(self._txns())
        assert out["narrative"]  # non-empty deterministic fallback
        assert out["risk_level"] == "medium"

    def test_invalid_risk_level_defaults_medium(self, monkeypatch):
        monkeypatch.setattr(
            llm_service,
            "_call_groq",
            lambda *_a, **_k: json.dumps({"narrative": "x", "risk_level": "extreme"}),
        )
        out = generate_summary(self._txns())
        assert out["risk_level"] == "medium"
