import math
import pytest
from pydantic import ValidationError
from services.api.src.fraud.application.schemas import FraudScoreRequest
from services.api.src.fraud.application.features import TransactionFeatureExtractor, FEATURE_ORDER


def test_feature_extraction_order_and_derived_signals():
    req = FraudScoreRequest(
        transaction_id="TXN1001",
        amount=15000.0,
        transaction_hour=2,
        transaction_frequency=8,
        is_new_device=True,
        is_new_location=True,
        avg_transaction_amount=1000.0,
        account_age_days=4,
        failed_attempts=3,
    )
    vector, f_dict = TransactionFeatureExtractor.extract(req)

    assert vector.shape == (1, len(FEATURE_ORDER))
    assert list(f_dict.keys()) == FEATURE_ORDER
    assert f_dict["is_night_transaction"] == 1
    assert f_dict["high_velocity_flag"] == 1
    assert f_dict["device_location_risk"] == 1
    assert f_dict["amount_to_avg_ratio"] == 15.0
    assert f_dict["account_age_days"] == 4
    assert f_dict["failed_attempts"] == 3


def test_feature_extraction_low_risk_defaults():
    req = FraudScoreRequest(
        transaction_id="TXN2002",
        amount=450.0,
        transaction_hour=14,
        transaction_frequency=1,
        is_new_device=False,
        is_new_location=False,
    )
    vector, f_dict = TransactionFeatureExtractor.extract(req)

    assert vector.shape == (1, len(FEATURE_ORDER))
    assert f_dict["is_night_transaction"] == 0
    assert f_dict["high_velocity_flag"] == 0
    assert f_dict["device_location_risk"] == 0
    assert f_dict["account_age_days"] == 30
    assert f_dict["failed_attempts"] == 0


@pytest.mark.parametrize("bad_payload", [
    {"transaction_id": "   ", "amount": 100, "transaction_hour": 10, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": -50, "transaction_hour": 10, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": 0, "transaction_hour": 10, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": math.nan, "transaction_hour": 10, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": math.inf, "transaction_hour": 10, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": 100, "transaction_hour": 24, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": 100, "transaction_hour": -1, "transaction_frequency": 1, "is_new_device": False, "is_new_location": False},
    {"transaction_id": "TXN1", "amount": 100, "transaction_hour": 10, "transaction_frequency": -2, "is_new_device": False, "is_new_location": False},
])
def test_invalid_transaction_payload_rejected(bad_payload):
    with pytest.raises(ValidationError):
        FraudScoreRequest(**bad_payload)
