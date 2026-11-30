import math
from typing import Dict, Any, Tuple
import numpy as np

from services.api.src.fraud.application.schemas import FraudScoreRequest
from services.api.src.fraud.domain.exceptions import InvalidTransactionDataError

FEATURE_SCHEMA_VERSION = "v1"

FEATURE_ORDER = [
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


class TransactionFeatureExtractor:
    """
    Reusable point-in-time feature engineering pipeline.
    Maintains strict feature ordering consistency between training and live inference.
    """
    DEFAULT_BASELINE_AVG_AMOUNT = 1500.0

    @classmethod
    def extract(cls, req: FraudScoreRequest) -> Tuple[np.ndarray, Dict[str, Any]]:
        if not math.isfinite(req.amount) or req.amount <= 0:
            raise InvalidTransactionDataError("Transaction amount must be a positive finite number.")

        avg_amt = req.avg_transaction_amount if req.avg_transaction_amount else cls.DEFAULT_BASELINE_AVG_AMOUNT
        amount_to_avg_ratio = min(max(req.amount / max(avg_amt, 100.0), 0.01), 200.0)

        new_dev_int = 1 if req.is_new_device else 0
        new_loc_int = 1 if req.is_new_location else 0
        acct_age = req.account_age_days if req.account_age_days is not None else 30
        failed_att = req.failed_attempts if req.failed_attempts is not None else 0

        is_night = 1 if (0 <= req.transaction_hour <= 5) else 0
        high_velocity = 1 if (req.transaction_frequency >= 5) else 0
        device_loc_risk = 1 if (new_dev_int == 1 and new_loc_int == 1) else 0

        feature_dict = {
            "amount": float(req.amount),
            "transaction_hour": int(req.transaction_hour),
            "transaction_frequency": int(req.transaction_frequency),
            "is_new_device": new_dev_int,
            "is_new_location": new_loc_int,
            "amount_to_avg_ratio": round(float(amount_to_avg_ratio), 4),
            "account_age_days": int(acct_age),
            "failed_attempts": int(failed_att),
            "is_night_transaction": is_night,
            "high_velocity_flag": high_velocity,
            "device_location_risk": device_loc_risk,
        }

        vector = np.array([[feature_dict[col] for col in FEATURE_ORDER]], dtype=float)
        if not np.all(np.isfinite(vector)):
            raise InvalidTransactionDataError("Extracted feature vector contains non-finite values.")

        return vector, feature_dict
