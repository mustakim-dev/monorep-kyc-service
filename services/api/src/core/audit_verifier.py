from typing import List, Dict, Any, Tuple
from services.api.src.core.audit import audit_chain, GENESIS_HASH

class AuditTamperException(Exception):
    pass

class AuditChainVerifier:
    """
    Cryptographic Audit Chain Integrity Verifier.
    Performs full verification of tenant audit logs and signed checkpoints.
    Detects any deletion, insertion, modification, or reordering of audit records.
    """
    def __init__(self, secret_key: bytes):
        self.secret_key = secret_key

    def verify_chain(
        self,
        audit_records: List[Dict[str, Any]],
        tenant_id: str
    ) -> Tuple[bool, str]:
        """
        Validates the complete chain of audit records for a tenant.
        Returns (is_valid, report_summary)
        """
        if not audit_records:
            return True, "Audit log is empty."

        expected_prev_hash = GENESIS_HASH

        for idx, rec in enumerate(audit_records):
            seq = rec.get("sequence_number", idx + 1)
            rec_prev_hash = rec.get("prev_hash")
            rec_event_hash = rec.get("event_hash")
            timestamp = rec.get("timestamp")
            event_data = rec.get("event_data", {})

            # 1. Check Prev Hash Linkage
            if rec_prev_hash != expected_prev_hash:
                return False, f"TAMPER DETECTED: Broken hash chain at sequence {seq}. Expected prev_hash '{expected_prev_hash}', got '{rec_prev_hash}'."

            # 2. Recalculate HMAC-SHA256
            computed_hash = audit_chain.calculate_event_hash(
                prev_hash=rec_prev_hash,
                timestamp_iso=timestamp,
                event_data=event_data,
                tenant_id=tenant_id
            )

            if computed_hash != rec_event_hash:
                return False, f"TAMPER DETECTED: Event payload or timestamp altered at sequence {seq}. Recorded hash '{rec_event_hash}' does not match computed hash '{computed_hash}'."

            # 3. Verify Periodic Signed Checkpoints
            checkpoint_sig = rec.get("checkpoint_signature")
            if checkpoint_sig:
                computed_sig = audit_chain.create_signed_checkpoint(rec_event_hash, seq, tenant_id)
                if computed_sig != checkpoint_sig:
                    return False, f"TAMPER DETECTED: Checkpoint signature invalid at sequence {seq}."

            expected_prev_hash = rec_event_hash

        return True, f"Audit chain verified clean for {len(audit_records)} records."

from services.api.src.config import settings
audit_verifier = AuditChainVerifier(settings.AUDIT_HMAC_KEY.encode("utf-8"))
