from app.services.anomaly_detector import detect_anomalies


def _txn(amount, currency="INR", merchant="Amazon", account_id="ACC1"):
    return {
        "amount": amount,
        "currency": currency,
        "merchant": merchant,
        "account_id": account_id,
    }


class TestStatisticalOutlier:
    def test_large_amount_flagged(self):
        # Median of normal rows ~1000; 50000 is well over 3x.
        txns = [_txn(a) for a in (900, 1000, 1100, 1000)] + [_txn(50000)]
        detect_anomalies(txns)
        assert txns[-1]["is_anomaly"] is True
        assert "Statistical outlier" in txns[-1]["anomaly_reason"]

    def test_normal_amounts_not_flagged(self):
        txns = [_txn(a) for a in (900, 1000, 1100, 1050)]
        detect_anomalies(txns)
        assert all(t["is_anomaly"] is False for t in txns)

    def test_too_few_samples_no_outlier(self):
        # Only 2 samples in the account/currency group -> no median-based flag.
        txns = [_txn(100), _txn(100000)]
        detect_anomalies(txns)
        assert all(t["is_anomaly"] is False for t in txns)


class TestCurrencySeparation:
    def test_usd_not_compared_against_inr_median(self):
        # 3 INR rows (median ~1000) + a single small USD row. The USD row must
        # not be judged against the INR median, and with <3 USD samples it can't
        # be an outlier either.
        txns = [_txn(1000), _txn(1000), _txn(1000)]
        usd = _txn(50, currency="USD", merchant="MakeMyTrip")
        txns.append(usd)
        detect_anomalies(txns)
        assert usd["is_anomaly"] is False

    def test_usd_outlier_only_against_usd_median(self):
        usd = [_txn(a, currency="USD", merchant="MakeMyTrip") for a in (50, 60, 55)]
        big = _txn(5000, currency="USD", merchant="MakeMyTrip")
        txns = usd + [big]
        detect_anomalies(txns)
        assert big["is_anomaly"] is True


class TestCurrencyAnomaly:
    def test_usd_on_domestic_merchant_flagged(self):
        txns = [_txn(100, currency="USD", merchant="Swiggy")]
        detect_anomalies(txns)
        assert txns[0]["is_anomaly"] is True
        assert "Currency anomaly" in txns[0]["anomaly_reason"]

    def test_usd_on_international_merchant_ok(self):
        txns = [_txn(100, currency="USD", merchant="MakeMyTrip")]
        detect_anomalies(txns)
        assert txns[0]["is_anomaly"] is False

    def test_inr_on_domestic_merchant_ok(self):
        txns = [_txn(100, currency="INR", merchant="Swiggy")]
        detect_anomalies(txns)
        assert txns[0]["is_anomaly"] is False
