import pytest
from services.api.src.core.audit import audit_chain, GENESIS_HASH
from services.api.src.core.audit_verifier import audit_verifier
from services.api.src.core.key_rotation import KeyRotationManager
from services.api.src.core.webhooks import webhook_signer

def test_audit_verifier_detects_altered_event_payload():
    tenant_id = "tenant-007"
    ts1 = "2026-11-24T00:00:00Z"
    ts2 = "2026-11-24T00:01:00Z"
    
    event1 = {"action": "APP_CREATED", "id": "1"}
    h1 = audit_chain.calculate_event_hash(GENESIS_HASH, ts1, event1, tenant_id)
    
    event2 = {"action": "APP_APPROVED", "id": "1"}
    h2 = audit_chain.calculate_event_hash(h1, ts2, event2, tenant_id)
    
    records = [
        {"sequence_number": 1, "prev_hash": GENESIS_HASH, "event_hash": h1, "timestamp": ts1, "event_data": event1},
        {"sequence_number": 2, "prev_hash": h1, "event_hash": h2, "timestamp": ts2, "event_data": event2}
    ]
    
    # 1. Clean verification
    is_valid, _ = audit_verifier.verify_chain(records, tenant_id)
    assert is_valid is True
    
    # 2. Tampered event data (DB admin changes APPROVED to REJECTED)
    tampered_records = [
        records[0],
        {"sequence_number": 2, "prev_hash": h1, "event_hash": h2, "timestamp": ts2, "event_data": {"action": "APP_REJECTED", "id": "1"}}
    ]
    is_valid_tampered, report = audit_verifier.verify_chain(tampered_records, tenant_id)
    assert is_valid_tampered is False
    assert "TAMPER DETECTED" in report

def test_audit_verifier_detects_deleted_record():
    tenant_id = "tenant-007"
    ts1 = "2026-11-24T00:00:00Z"
    ts2 = "2026-11-24T00:01:00Z"
    ts3 = "2026-11-24T00:02:00Z"
    
    h1 = audit_chain.calculate_event_hash(GENESIS_HASH, ts1, {"step": 1}, tenant_id)
    h2 = audit_chain.calculate_event_hash(h1, ts2, {"step": 2}, tenant_id)
    h3 = audit_chain.calculate_event_hash(h2, ts3, {"step": 3}, tenant_id)
    
    # Simulating DB admin deleting record 2
    deleted_chain = [
        {"sequence_number": 1, "prev_hash": GENESIS_HASH, "event_hash": h1, "timestamp": ts1, "event_data": {"step": 1}},
        {"sequence_number": 3, "prev_hash": h2, "event_hash": h3, "timestamp": ts3, "event_data": {"step": 3}} # expects h1, but points to h2
    ]
    
    is_valid, report = audit_verifier.verify_chain(deleted_chain, tenant_id)
    assert is_valid is False
    assert "Broken hash chain" in report

def test_key_rotation_re_encrypts_payload():
    key_v1 = b"11111111111111111111111111111111"
    key_v2 = b"22222222222222222222222222222222"
    
    manager = KeyRotationManager(
        key_ring={"v1": key_v1, "v2": key_v2},
        active_key_version="v2"
    )
    
    # Encrypt with v1
    v1_payload = manager.encryptors["v1"].encrypt("CONFIDENTIAL_PAN_NUMBER")
    assert v1_payload.startswith("v1:")
    
    # Re-encrypt to active key v2
    v2_payload = manager.re_encrypt_field(v1_payload)
    assert v2_payload.startswith("v2:")
    
    # Decrypt with v2
    decrypted = manager.encryptors["v2"].decrypt(v2_payload)
    assert decrypted == "CONFIDENTIAL_PAN_NUMBER"

def test_webhook_signature_signing_and_verification():
    secret = "whsec_test_secret_1234567890"
    payload = {"event": "kyc.application.decided", "application_id": "app-001"}
    
    sig_header = webhook_signer.sign_payload(payload, secret)
    assert "t=" in sig_header and "v1=" in sig_header
    
    # Verify valid
    assert webhook_signer.verify_signature(payload, sig_header, secret) is True
    
    # Verify tampered payload fails
    tampered_payload = {"event": "kyc.application.decided", "application_id": "app-TAMPERED"}
    assert webhook_signer.verify_signature(tampered_payload, sig_header, secret) is False
