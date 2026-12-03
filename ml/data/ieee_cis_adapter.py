"""
IEEE-CIS Fraud Detection Dataset Adapter -> FEONK Feature Schema (v1).

Maps only fields that can be computed consistently and causally from IEEE-CIS
(`train_transaction.csv` + optional `train_identity.csv`) without inventing
`customer_id`, `account_age_days`, or `failed_attempts`.
"""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional, Set, Tuple

import numpy as np
import pandas as pd

from ml.data.generator import FEATURE_COLUMNS, FEATURE_SCHEMA_VERSION

IEEE_CIS_REFERENCE_START = datetime(2017, 12, 1, 0, 0, 0, tzinfo=timezone.utc)

IEEE_CIS_FEATURE_MAPPING: Dict[str, Dict[str, str]] = {
    "amount": {"source": "TransactionAmt", "kind": "direct"},
    "transaction_hour": {"source": "(TransactionDT // 3600) % 24", "kind": "direct"},
    "is_night_transaction": {"source": "1 if 0 <= transaction_hour <= 5 else 0", "kind": "direct"},
    "transaction_frequency": {"source": "causal 1h prior tx count per card1", "kind": "causal_history"},
    "amount_to_avg_ratio": {"source": "TransactionAmt / max(prior_expanding_mean(card1), 1.0)", "kind": "causal_history"},
    "is_new_device": {"source": "1 if unseen (DeviceInfo|id_30|id_31) for card1", "kind": "causal_history"},
    "is_new_location": {"source": "1 if unseen (addr1|addr2) for card1", "kind": "causal_history"},
    "high_velocity_flag": {"source": "1 if transaction_frequency >= 5 else 0", "kind": "causal_history"},
    "device_location_risk": {"source": "1 if is_new_device == 1 and is_new_location == 1 else 0", "kind": "causal_history"},
    "account_age_days": {"source": "0 (unavailable in IEEE-CIS; neutral constant)", "kind": "unavailable_neutral"},
    "failed_attempts": {"source": "0 (unavailable in IEEE-CIS; neutral constant)", "kind": "unavailable_neutral"},
}

IEEE_CIS_PROVENANCE: Dict[str, Any] = {
    "dataset_name": "IEEE-CIS Fraud Detection",
    "dataset_version": "kaggle-v1",
    "source_url": "https://www.kaggle.com/c/ieee-fraud-detection/data",
    "license_terms": "Kaggle competition terms — research & development only unless separately licensed.",
    "feature_schema_version": FEATURE_SCHEMA_VERSION,
    "feature_mapping": IEEE_CIS_FEATURE_MAPPING,
    "unmapped_features": ["account_age_days", "failed_attempts"],
    "entity_id_available": False,
}


def load_ieee_cis_as_feonk(
    transaction_csv_path: str,
    identity_csv_path: Optional[str] = None,
    max_rows: Optional[int] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Load IEEE-CIS CSVs and transform them into a chronologically ordered DataFrame
    matching FEONK's `FEATURE_COLUMNS` using strictly causal point-in-time history.
    """
    tx_cols_wanted = ["TransactionID", "isFraud", "TransactionDT", "TransactionAmt", "card1", "addr1", "addr2"]
    tx_header = pd.read_csv(transaction_csv_path, nrows=0).columns.tolist()
    use_tx_cols = [c for c in tx_cols_wanted if c in tx_header]

    required = {"isFraud", "TransactionDT", "TransactionAmt"}
    missing_req = required - set(use_tx_cols)
    if missing_req:
        raise ValueError(f"IEEE-CIS transaction CSV missing required columns: {sorted(missing_req)}")

    df = pd.read_csv(transaction_csv_path, usecols=use_tx_cols, nrows=max_rows)

    if identity_csv_path:
        id_cols_wanted = ["TransactionID", "DeviceInfo", "id_30", "id_31"]
        id_header = pd.read_csv(identity_csv_path, nrows=0).columns.tolist()
        use_id_cols = [c for c in id_cols_wanted if c in id_header]
        if "TransactionID" in use_id_cols and "TransactionID" in df.columns:
            id_df = pd.read_csv(identity_csv_path, usecols=use_id_cols)
            df = df.merge(id_df, on="TransactionID", how="left")

    # Strict chronological sort before computing any causal history
    df = df.sort_values("TransactionDT").reset_index(drop=True)

    n = len(df)
    dt_vals = df["TransactionDT"].to_numpy(dtype=np.int64)
    amt_vals = np.clip(df["TransactionAmt"].fillna(0.0).to_numpy(dtype=np.float64), 0.0, 250000.0)
    fraud_vals = df["isFraud"].fillna(0).to_numpy(dtype=int)

    card_vals = df["card1"].fillna(-1).to_numpy() if "card1" in df.columns else np.full(n, -1)
    addr1_vals = df["addr1"].fillna(-1).to_numpy() if "addr1" in df.columns else np.full(n, -1)
    addr2_vals = df["addr2"].fillna(-1).to_numpy() if "addr2" in df.columns else np.full(n, -1)

    dev_col = df["DeviceInfo"].fillna("").astype(str).to_numpy() if "DeviceInfo" in df.columns else np.full(n, "")
    os_col = df["id_30"].fillna("").astype(str).to_numpy() if "id_30" in df.columns else np.full(n, "")
    br_col = df["id_31"].fillna("").astype(str).to_numpy() if "id_31" in df.columns else np.full(n, "")

    # Causal rolling state per card1
    recent_1h_times: Dict[Any, Deque[int]] = defaultdict(deque)
    prior_sum: Dict[Any, float] = defaultdict(float)
    prior_cnt: Dict[Any, int] = defaultdict(int)
    seen_devices: Dict[Any, Set[str]] = defaultdict(set)
    seen_locs: Dict[Any, Set[str]] = defaultdict(set)

    tx_freq = np.ones(n, dtype=int)
    amt_ratio = np.ones(n, dtype=float)
    is_new_dev = np.zeros(n, dtype=int)
    is_new_loc = np.zeros(n, dtype=int)

    for i in range(n):
        card = card_vals[i]
        t = int(dt_vals[i])
        amt = float(amt_vals[i])

        if card != -1:
            q = recent_1h_times[card]
            cutoff = t - 3600
            while q and q[0] < cutoff:
                q.popleft()
            tx_freq[i] = len(q) + 1
            q.append(t)

            cnt = prior_cnt[card]
            if cnt > 0:
                avg = prior_sum[card] / cnt
                amt_ratio[i] = float(np.clip(amt / max(avg, 1.0), 0.01, 200.0))
            prior_sum[card] += amt
            prior_cnt[card] = cnt + 1

            dev_sig = f"{dev_col[i]}|{os_col[i]}|{br_col[i]}".strip("|")
            if dev_sig:
                if dev_sig not in seen_devices[card]:
                    is_new_dev[i] = 1
                    seen_devices[card].add(dev_sig)

            loc_sig = f"{addr1_vals[i]}|{addr2_vals[i]}" if addr1_vals[i] != -1 else ""
            if loc_sig:
                if loc_sig not in seen_locs[card]:
                    is_new_loc[i] = 1
                    seen_locs[card].add(loc_sig)

    hours = ((dt_vals // 3600) % 24).astype(int)
    timestamps = [IEEE_CIS_REFERENCE_START + timedelta(seconds=int(s)) for s in dt_vals]
    is_night = ((hours >= 0) & (hours <= 5)).astype(int)
    high_vel = (tx_freq >= 5).astype(int)
    dev_loc_risk = ((is_new_dev == 1) & (is_new_loc == 1)).astype(int)

    out_df = pd.DataFrame({
        "timestamp": timestamps,
        "amount": np.round(amt_vals, 2),
        "transaction_hour": hours,
        "transaction_frequency": tx_freq,
        "is_new_device": is_new_dev,
        "is_new_location": is_new_loc,
        "amount_to_avg_ratio": np.round(amt_ratio, 4),
        "account_age_days": np.zeros(n, dtype=int),
        "failed_attempts": np.zeros(n, dtype=int),
        "is_night_transaction": is_night,
        "high_velocity_flag": high_vel,
        "device_location_risk": dev_loc_risk,
        "is_fraud": fraud_vals,
    })

    provenance = {
        **IEEE_CIS_PROVENANCE,
        "rows_loaded": n,
        "identity_joined": bool(identity_csv_path),
    }
    return out_df, provenance
