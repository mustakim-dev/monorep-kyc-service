import hmac
import hashlib
import json
from datetime import datetime, timezone
from typing import Optional, Dict, Any

GENESIS_HASH = "0000000000000000000000000000000000000000000000000000000000000000"

class AuditHashChain:
    """
    Tamper-Evident Hash Chain:
    H_n = HMAC-SHA256(H_{n-1} || timestamp || event_data || tenant_id)
    """
    def __init__(self, secret_key: bytes):
        self.secret_key = secret_key

    def calculate_event_hash(
        self,
        prev_hash: str,
        timestamp_iso: str,
        event_data: Dict[str, Any],
        tenant_id: str
    ) -> str:
        # Canonical JSON encoding of event_data for deterministic hashing
        canonical_event_json = json.dumps(event_data, sort_keys=True, separators=(',', ':'))
        payload = f"{prev_hash}|{timestamp_iso}|{canonical_event_json}|{tenant_id}".encode("utf-8")
        
        return hmac.new(self.secret_key, payload, hashlib.sha256).hexdigest()

    def verify_event(
        self,
        expected_hash: str,
        prev_hash: str,
        timestamp_iso: str,
        event_data: Dict[str, Any],
        tenant_id: str
    ) -> bool:
        computed_hash = self.calculate_event_hash(prev_hash, timestamp_iso, event_data, tenant_id)
        return hmac.compare_digest(expected_hash, computed_hash)

    def create_signed_checkpoint(self, current_hash: str, sequence_number: int, tenant_id: str) -> str:
        """
        Generates a signed checkpoint signature for periodic audit verification.
        """
        payload = f"CHECKPOINT:{sequence_number}:{current_hash}:{tenant_id}".encode("utf-8")
        return hmac.new(self.secret_key, payload, hashlib.sha256).hexdigest()

from services.api.src.config import settings
audit_chain = AuditHashChain(settings.AUDIT_HMAC_KEY.encode("utf-8"))
