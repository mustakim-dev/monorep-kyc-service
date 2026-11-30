from typing import List, Dict, Any, Tuple
from services.api.src.fraud.application.schemas import FraudScoreRequest


DEFAULT_RULES: List[Dict[str, Any]] = [
    {
        "rule_code": "VEL_HIGH_FREQ",
        "name": "High Transaction Velocity",
        "rule_type": "VELOCITY",
        "threshold_config": {"max_frequency": 5, "max_amount_to_avg_ratio": 5.0},
        "risk_points": 30,
        "is_active": True,
    },
    {
        "rule_code": "GEO_NIGHT_NEW_LOC",
        "name": "Geo-Anomaly (New Location + Off-Hours / Blocked Country)",
        "rule_type": "GEO_ANOMALY",
        "threshold_config": {"night_start_hour": 23, "night_end_hour": 5, "blocked_countries": ["KP", "IR"]},
        "risk_points": 35,
        "is_active": True,
    },
    {
        "rule_code": "DEV_NEW_HIGH_AMT",
        "name": "Device Fingerprint Risk (New Device + High Amount / Failed Auth)",
        "rule_type": "DEVICE_FINGERPRINT",
        "threshold_config": {"min_amount": 25000.0, "max_failed_attempts": 2, "blocked_fingerprints": []},
        "risk_points": 35,
        "is_active": True,
    },
]


class ConfigurableRuleEngine:
    """
    Evaluates tenant-configured Velocity, Geo-Anomaly, and Device Fingerprint rules
    against incoming transactions.
    """

    @staticmethod
    def evaluate(
        request: FraudScoreRequest,
        feature_dict: Dict[str, Any],
        rules: List[Dict[str, Any]],
    ) -> Tuple[List[str], int]:
        active_rules = [r for r in rules if r.get("is_active", True)]
        triggered: List[str] = []
        total_points = 0

        for rule in active_rules:
            rtype = str(rule.get("rule_type", "")).upper()
            cfg = rule.get("threshold_config") or {}
            pts = int(rule.get("risk_points", 25))
            code = rule.get("rule_code", "RULE")
            hit_reason = None

            if rtype == "VELOCITY":
                max_freq = int(cfg.get("max_frequency", 5))
                max_ratio = float(cfg.get("max_amount_to_avg_ratio", 5.0))
                ratio = float(feature_dict.get("amount_to_avg_ratio", 1.0))
                if request.transaction_frequency >= max_freq or ratio >= max_ratio:
                    hit_reason = (
                        f"[{code}] Velocity breach (freq={request.transaction_frequency} >= {max_freq} "
                        f"or ratio={ratio:.1f}x >= {max_ratio}x)"
                    )

            elif rtype == "GEO_ANOMALY":
                night_start = int(cfg.get("night_start_hour", 23))
                night_end = int(cfg.get("night_end_hour", 5))
                blocked_countries = [c.upper() for c in cfg.get("blocked_countries", [])]
                geo_country = (request.geo_country or "IN").upper()
                is_night = request.transaction_hour >= night_start or request.transaction_hour <= night_end
                if geo_country in blocked_countries:
                    hit_reason = f"[{code}] Geo-anomaly: blocked jurisdiction '{geo_country}'"
                elif request.is_new_location and is_night:
                    hit_reason = f"[{code}] Geo-anomaly: new location during off-hours ({request.transaction_hour}:00)"

            elif rtype == "DEVICE_FINGERPRINT":
                min_amt = float(cfg.get("min_amount", 25000.0))
                max_failed = int(cfg.get("max_failed_attempts", 2))
                blocked_fps = set(cfg.get("blocked_fingerprints", []))
                failed = int(request.failed_attempts or 0)
                if request.device_fingerprint and request.device_fingerprint in blocked_fps:
                    hit_reason = f"[{code}] Device fingerprint '{request.device_fingerprint}' is blocklisted"
                elif request.is_new_device and (request.amount >= min_amt or failed >= max_failed):
                    hit_reason = (
                        f"[{code}] Device fingerprint anomaly: new device with amount={request.amount} "
                        f"and failed_attempts={failed}"
                    )

            if hit_reason:
                triggered.append(hit_reason)
                total_points += pts

        return triggered, min(100, total_points)
