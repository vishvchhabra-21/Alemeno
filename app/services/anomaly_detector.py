import logging
from collections import defaultdict
from statistics import median

logger = logging.getLogger(__name__)

# Outlier threshold: amount greater than this multiple of the account's median
# (within the same currency) is flagged as a statistical outlier.
OUTLIER_MULTIPLIER = 3

# Minimum number of same-account/same-currency samples required before the
# median is statistically meaningful. With fewer samples a single value is its
# own median, so no outlier can ever be detected and the check is noise.
MIN_SAMPLES_FOR_OUTLIER = 3

# Domestic-only merchants (Indian brands that should not transact in USD).
DOMESTIC_MERCHANTS = {
    "swiggy",
    "zomato",
    "ola",
    "irctc",
    "jio recharge",
    "bookmyshow",
    "flipkart",
    "hdfc atm",
}


def detect_anomalies(transactions: list[dict]) -> list[dict]:
    """
    Detect anomalies in cleaned transactions:
    1. Statistical outlier: amount > 3x the account's median *within the same
       currency*. Mixing INR and USD into one median is meaningless (a $200 row
       and a ₹20,000 row are not comparable), so the median is scoped per
       (account_id, currency).
    2. Currency anomaly: USD charged on a domestic-only merchant.

    Mutates each transaction in place by setting ``is_anomaly`` and
    ``anomaly_reason`` and returns the same list.
    """
    # Step 1: collect amounts grouped by (account_id, currency).
    grouped_amounts: dict[tuple[str, str], list[float]] = defaultdict(list)
    for txn in transactions:
        account_id = (txn.get("account_id") or "").strip()
        currency = (txn.get("currency") or "").strip().upper()
        amount = txn.get("amount") or 0
        if account_id and currency and amount > 0:
            grouped_amounts[(account_id, currency)].append(amount)

    group_medians: dict[tuple[str, str], float] = {}
    for key, amounts in grouped_amounts.items():
        if len(amounts) >= MIN_SAMPLES_FOR_OUTLIER:
            group_medians[key] = median(amounts)
            logger.info(
                "Account %s [%s]: median=%.2f, samples=%d",
                key[0], key[1], group_medians[key], len(amounts),
            )

    # Step 2: flag anomalies.
    for txn in transactions:
        reasons = []

        account_id = (txn.get("account_id") or "").strip()
        currency = (txn.get("currency") or "").strip().upper()
        amount = txn.get("amount") or 0
        merchant = (txn.get("merchant") or "").strip().lower()

        # Statistical outlier within the account's own currency.
        group_median = group_medians.get((account_id, currency))
        if group_median is not None and amount > OUTLIER_MULTIPLIER * group_median:
            reasons.append(
                f"Statistical outlier: amount {amount} exceeds "
                f"{OUTLIER_MULTIPLIER}x account median "
                f"({group_median:.2f} {currency})"
            )

        # Currency anomaly: USD on a domestic-only merchant.
        if currency == "USD" and merchant in DOMESTIC_MERCHANTS:
            reasons.append(
                f"Currency anomaly: USD used with domestic merchant "
                f"'{txn.get('merchant', '')}'"
            )

        txn["is_anomaly"] = bool(reasons)
        txn["anomaly_reason"] = "; ".join(reasons)

    anomaly_count = sum(1 for t in transactions if t.get("is_anomaly"))
    logger.info(
        "Detected %d anomalies out of %d transactions",
        anomaly_count, len(transactions),
    )

    return transactions
