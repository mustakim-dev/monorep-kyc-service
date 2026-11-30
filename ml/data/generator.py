"""
Synthetic PaySim-Inspired Financial Transaction Dataset Generator.
Produces chronologically ordered transactions with realistic imbalanced fraud signals
for reproducible offline ML training and evaluation without exposing real customer PII.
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
    Generate a chronologically ordered synthetic transaction dataset.
    Avoids target leakage by computing only point-in-time observable features.
    """
    rng = np.random.default_rng(random_state)

    # Generate chronological timestamps over 30 days
    start_time = datetime(2026, 10, 1, 0, 0, 0, tzinfo=timezone.utc)
    offsets_seconds = np.sort(rng.integers(0, 30 * 24 * 3600, size=n_samples))
    timestamps = [start_time + timedelta(seconds=int(s)) for s in offsets_seconds]
    hours = np.array([ts.hour for ts in timestamps])

    # Baseline legitimate user behavior
    user_avg_amount = rng.lognormal(mean=7.0, sigma=0.8, size=n_samples)  # median ~1100 INR
    amount = user_avg_amount * rng.lognormal(mean=0.0, sigma=0.5, size=n_samples)
    amount = np.clip(np.round(amount, 2), 10.0, 250000.0)

    transaction_frequency = rng.poisson(lam=1.8, size=n_samples)
    is_new_device = rng.binomial(1, 0.08, size=n_samples)
    is_new_location = rng.binomial(1, 0.07, size=n_samples)
    account_age_days = rng.integers(5, 1800, size=n_samples)
    failed_attempts = rng.binomial(2, 0.03, size=n_samples)

    # Inject realistic fraud patterns (~fraud_rate)
    n_fraud = int(n_samples * fraud_rate)
    fraud_indices = rng.choice(n_samples, size=n_fraud, replace=False)
    is_fraud = np.zeros(n_samples, dtype=int)
    is_fraud[fraud_indices] = 1

    for idx in fraud_indices:
        pattern = rng.integers(0, 3)
        if pattern == 0:
            # Account takeover: new device + new location + high amount
            is_new_device[idx] = 1
            is_new_location[idx] = 1
            amount[idx] = float(np.round(rng.uniform(12000, 150000), 2))
            hours[idx] = int(rng.choice([0, 1, 2, 3, 4, 23]))
            transaction_frequency[idx] = int(rng.integers(4, 15))
        elif pattern == 1:
            # Velocity attack / card testing
            transaction_frequency[idx] = int(rng.integers(6, 25))
            failed_attempts[idx] = int(rng.integers(2, 6))
            amount[idx] = float(np.round(rng.uniform(3000, 45000), 2))
            is_new_device[idx] = int(rng.binomial(1, 0.75))
        else:
            # New account mule drain
            account_age_days[idx] = int(rng.integers(0, 7))
            amount[idx] = float(np.round(rng.uniform(15000, 180000), 2))
            is_new_location[idx] = 1
            transaction_frequency[idx] = int(rng.integers(3, 10))

    # Add realistic noise (false positives in legit transactions)
    noise_idx = rng.choice(np.where(is_fraud == 0)[0], size=int(n_samples * 0.01), replace=False)
    for idx in noise_idx:
        is_new_device[idx] = 1
        amount[idx] = float(np.round(rng.uniform(10000, 50000), 2))

    # Derived point-in-time features
    amount_to_avg_ratio = np.clip(amount / np.maximum(user_avg_amount, 100.0), 0.01, 200.0)
    is_night_transaction = ((hours >= 0) & (hours <= 5)).astype(int)
    high_velocity_flag = (transaction_frequency >= 5).astype(int)
    device_location_risk = ((is_new_device == 1) & (is_new_location == 1)).astype(int)

    df = pd.DataFrame({
        "timestamp": timestamps,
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
