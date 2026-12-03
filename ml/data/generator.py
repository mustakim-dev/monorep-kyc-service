"""
Synthetic PaySim-Inspired Financial Transaction Dataset Generator.
Produces chronologically ordered transactions with entity (`customer_id`) grouping,
realistic feature overlap between legitimate edge cases and fraud, and mild
temporal concept drift in the final window so evaluation avoids trivial 1.000 scores.
"""
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone

FEATURE_SCHEMA_VERSION = "v1"

FEATURE_COLUMNS = [
    "amount",
    "transaction_hour",
    "transaction_frequency",
    "is_new_device",
    "is_new_location",
    "amount_to_avg_ratio",
    "account_age_days",
    "failed_attempts",
    "is_night_transaction",
    "high_velocity_flag",
    "device_location_risk",
]


def generate_paysim_like_dataset(
    n_samples: int = 20000,
    fraud_rate: float = 0.02,
    random_state: int = 42,
) -> pd.DataFrame:
    """
    Generate a chronologically ordered synthetic transaction dataset with `customer_id`
    for entity-disjoint temporal splitting, overlapping legit/fraud behavior, and drift.
    """
    rng = np.random.default_rng(random_state)

    # Keep customer cohorts disjoint across chronological windows. Customers
    # have repeated transactions inside their cohort, but never leak across
    # train/validation/test time windows.
    start_time = datetime(2026, 10, 1, 0, 0, 0, tzinfo=timezone.utc)
    total_seconds = 30 * 24 * 3600
    train_end = int(n_samples * 0.70)
    val_end = int(n_samples * 0.85)
    boundaries = (0, train_end, val_end, n_samples)
    offsets_parts = []
    customer_parts = []
    for cohort, (lo, hi) in enumerate(zip(boundaries[:-1], boundaries[1:])):
        count = hi - lo
        window_start = int(total_seconds * boundaries[cohort] / max(n_samples, 1))
        window_end = int(total_seconds * boundaries[cohort + 1] / max(n_samples, 1))
        offsets_parts.append(rng.integers(window_start, max(window_start + 1, window_end), size=count))
        n_customers = max(20, count // 10)
        cohort_customer_ids = np.array([f"CUST_{cohort}_{i:05d}" for i in range(n_customers)])
        customer_parts.append(rng.choice(cohort_customer_ids, size=count, replace=True))
    offsets_seconds = np.concatenate(offsets_parts)
    customer_ids = np.concatenate(customer_parts)
    timestamps = [start_time + timedelta(seconds=int(s)) for s in offsets_seconds]
    hours = np.array([ts.hour for ts in timestamps])

    # Baseline legitimate user behavior
    user_avg_amount = rng.lognormal(mean=7.0, sigma=0.85, size=n_samples)
    amount = user_avg_amount * rng.lognormal(mean=0.0, sigma=0.6, size=n_samples)
    amount = np.clip(np.round(amount, 2), 10.0, 250000.0)

    transaction_frequency = rng.poisson(lam=2.0, size=n_samples)
    is_new_device = rng.binomial(1, 0.10, size=n_samples)
    is_new_location = rng.binomial(1, 0.09, size=n_samples)
    account_age_days = rng.integers(3, 1800, size=n_samples)
    failed_attempts = rng.binomial(3, 0.04, size=n_samples)

    # Inject realistic fraud patterns (~fraud_rate) with overlap & late-window drift
    n_fraud = max(1, int(n_samples * fraud_rate))
    fraud_indices = rng.choice(n_samples, size=n_fraud, replace=False)
    is_fraud = np.zeros(n_samples, dtype=int)
    is_fraud[fraud_indices] = 1

    late_cutoff = int(n_samples * 0.75)

    for idx in fraud_indices:
        is_late = idx >= late_cutoff
        pattern = rng.integers(0, 4)
        if pattern == 0:
            # Account takeover: new device + new location, sometimes moderate amounts
            is_new_device[idx] = int(rng.binomial(1, 0.85))
            is_new_location[idx] = int(rng.binomial(1, 0.80))
            low_amt = 4000 if is_late else 10000
            amount[idx] = float(np.round(rng.uniform(low_amt, 130000), 2))
            hours[idx] = int(rng.choice([0, 1, 2, 3, 4, 22, 23]))
            transaction_frequency[idx] = int(rng.integers(3, 12))
        elif pattern == 1:
            # Velocity / card testing (smaller amounts in late window)
            transaction_frequency[idx] = int(rng.integers(4, 20))
            failed_attempts[idx] = int(rng.integers(1, 5))
            max_amt = 18000 if is_late else 40000
            amount[idx] = float(np.round(rng.uniform(800, max_amt), 2))
            is_new_device[idx] = int(rng.binomial(1, 0.60))
        elif pattern == 2:
            # New account mule drain
            account_age_days[idx] = int(rng.integers(0, 14))
            amount[idx] = float(np.round(rng.uniform(8000, 160000), 2))
            is_new_location[idx] = int(rng.binomial(1, 0.75))
            transaction_frequency[idx] = int(rng.integers(2, 9))
        else:
            # Low-signal / stealthy fraud overlapping with legitimate behavior
            amount[idx] = float(np.round(rng.uniform(1500, 25000), 2))
            transaction_frequency[idx] = int(rng.integers(2, 7))
            failed_attempts[idx] = int(rng.binomial(2, 0.35))
            is_new_device[idx] = int(rng.binomial(1, 0.45))

    # Realistic legitimate edge cases (travelers, new phones, urgent night transfers)
    legit_indices = np.where(is_fraud == 0)[0]
    noise_size = min(len(legit_indices), max(1, int(n_samples * 0.025)))
    noise_idx = rng.choice(legit_indices, size=noise_size, replace=False)
    for idx in noise_idx:
        is_new_device[idx] = 1
        is_new_location[idx] = int(rng.binomial(1, 0.45))
        transaction_frequency[idx] = int(rng.integers(3, 9))
        amount[idx] = float(np.round(rng.uniform(6000, 65000), 2))
        failed_attempts[idx] = int(rng.binomial(2, 0.25))

    # Derived point-in-time features
    amount_to_avg_ratio = np.clip(amount / np.maximum(user_avg_amount, 100.0), 0.01, 200.0)
    is_night_transaction = ((hours >= 0) & (hours <= 5)).astype(int)
    high_velocity_flag = (transaction_frequency >= 5).astype(int)
    device_location_risk = ((is_new_device == 1) & (is_new_location == 1)).astype(int)

    df = pd.DataFrame({
        "timestamp": timestamps,
        "customer_id": customer_ids,
        "amount": amount,
        "transaction_hour": hours,
        "transaction_frequency": transaction_frequency,
        "is_new_device": is_new_device,
        "is_new_location": is_new_location,
        "amount_to_avg_ratio": np.round(amount_to_avg_ratio, 4),
        "account_age_days": account_age_days,
        "failed_attempts": failed_attempts,
        "is_night_transaction": is_night_transaction,
        "high_velocity_flag": high_velocity_flag,
        "device_location_risk": device_location_risk,
        "is_fraud": is_fraud,
    })

    # Ensure strict chronological sort
    df = df.sort_values("timestamp").reset_index(drop=True)
    return df
