import os
import numpy as np
import pandas as pd

from ml.data.generator import FEATURE_COLUMNS
from ml.data.ieee_cis_adapter import load_ieee_cis_as_feonk
from ml.training.train import train_and_evaluate


def test_ieee_cis_adapter_causal_history_and_provenance(tmp_path):
    tx_csv = tmp_path / "train_transaction.csv"
    id_csv = tmp_path / "train_identity.csv"

    # Intentionally unsorted TransactionDT to test chronological sorting before causal rolling
    tx_df = pd.DataFrame([
        {"TransactionID": 2, "isFraud": 0, "TransactionDT": 3700, "TransactionAmt": 500.0, "card1": 1001, "addr1": 325, "addr2": 87},
        {"TransactionID": 1, "isFraud": 0, "TransactionDT": 3600, "TransactionAmt": 100.0, "card1": 1001, "addr1": 325, "addr2": 87},
        {"TransactionID": 3, "isFraud": 1, "TransactionDT": 3800, "TransactionAmt": 1200.0, "card1": 1001, "addr1": 400, "addr2": 87},
    ])
    id_df = pd.DataFrame([
        {"TransactionID": 1, "DeviceInfo": "iOS Device", "id_30": "iOS 15", "id_31": "safari"},
        {"TransactionID": 2, "DeviceInfo": "iOS Device", "id_30": "iOS 15", "id_31": "safari"},
        {"TransactionID": 3, "DeviceInfo": "Windows", "id_30": "Windows 10", "id_31": "chrome"},
    ])
    tx_df.to_csv(tx_csv, index=False)
    id_df.to_csv(id_csv, index=False)

    out_df, provenance = load_ieee_cis_as_feonk(str(tx_csv), str(id_csv))

    assert list(out_df[FEATURE_COLUMNS].columns) == FEATURE_COLUMNS
    # Row 0 (TransactionID=1, DT=3600): first seen -> freq=1, ratio=1.0, new_dev=1, new_loc=1
    assert out_df.loc[0, "transaction_frequency"] == 1
    assert out_df.loc[0, "amount_to_avg_ratio"] == 1.0
    assert out_df.loc[0, "is_new_device"] == 1
    assert out_df.loc[0, "is_new_location"] == 1

    # Row 1 (TransactionID=2, DT=3700): same device & loc within 1h -> freq=2, ratio=500/100=5.0, new_dev=0, new_loc=0
    assert out_df.loc[1, "transaction_frequency"] == 2
    assert out_df.loc[1, "amount_to_avg_ratio"] == 5.0
    assert out_df.loc[1, "is_new_device"] == 0
    assert out_df.loc[1, "is_new_location"] == 0

    # Row 2 (TransactionID=3, DT=3800): new device & new loc -> freq=3, new_dev=1, new_loc=1, device_location_risk=1
    assert out_df.loc[2, "transaction_frequency"] == 3
    assert out_df.loc[2, "is_new_device"] == 1
    assert out_df.loc[2, "is_new_location"] == 1
    assert out_df.loc[2, "device_location_risk"] == 1

    # Unmapped fields remain neutral constants (never invented)
    assert (out_df["account_age_days"] == 0).all()
    assert (out_df["failed_attempts"] == 0).all()
    assert provenance["dataset_name"] == "IEEE-CIS Fraud Detection"
    assert provenance["unmapped_features"] == ["account_age_days", "failed_attempts"]
    assert provenance["entity_id_available"] is False


def test_train_and_evaluate_with_ieee_cis_adapter(tmp_path):
    rng = np.random.default_rng(123)
    n = 600
    tx_csv = tmp_path / "train_transaction.csv"
    fraud = np.zeros(n, dtype=int)
    fraud[rng.choice(n, size=30, replace=False)] = 1
    amt = rng.uniform(20, 400, size=n)
    amt[fraud == 1] = rng.uniform(500, 3000, size=int(fraud.sum()))

    pd.DataFrame({
        "TransactionID": np.arange(1, n + 1),
        "isFraud": fraud,
        "TransactionDT": np.arange(0, n * 120, 120),
        "TransactionAmt": np.round(amt, 2),
        "card1": rng.integers(1000, 1050, size=n),
        "addr1": rng.integers(100, 120, size=n),
    }).to_csv(tx_csv, index=False)

    art_dir = tmp_path / "ieee_v1"
    meta = train_and_evaluate(
        artifact_dir=str(art_dir),
        dataset_path=str(tx_csv),
        dataset_format="ieee_cis",
        random_state=42,
    )
    assert meta["dataset_provenance"]["dataset_name"] == "IEEE-CIS Fraud Detection"
    assert meta["dataset_provenance"]["unmapped_features"] == ["account_age_days", "failed_attempts"]
    assert os.path.exists(os.path.join(str(art_dir), "model.joblib"))
