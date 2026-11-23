import pytest
from services.api.src.core.audit import AuditHashChain, GENESIS_HASH

def test_audit_hash_chain_calculation_and_verification():
    secret_key = b"test_audit_hmac_secret_key_1234"
    chain = AuditHashChain(secret_key)
    
    tenant_id = "tenant_alpha"
    timestamp = "2026-11-23T18:00:00Z"
    event_data = {
        "action": "APPLICATION_SUBMITTED",
        "application_id": "app-001",
        "actor": "user-123"
    }
    
    # Event 1 from genesis
    hash_1 = chain.calculate_event_hash(GENESIS_HASH, timestamp, event_data, tenant_id)
    assert len(hash_1) == 64
    
    # Verify valid event
    assert chain.verify_event(hash_1, GENESIS_HASH, timestamp, event_data, tenant_id) is True

def test_audit_hash_chain_detects_tampering():
    secret_key = b"test_audit_hmac_secret_key_1234"
    chain = AuditHashChain(secret_key)
    
    tenant_id = "tenant_alpha"
    timestamp = "2026-11-23T18:00:00Z"
    event_data = {"action": "DECISION_APPROVED", "application_id": "app-001"}
    
    valid_hash = chain.calculate_event_hash(GENESIS_HASH, timestamp, event_data, tenant_id)
    
    # Tampered event data (e.g. malicious DB admin changes APPROVED to REJECTED)
    tampered_event = {"action": "DECISION_REJECTED", "application_id": "app-001"}
    assert chain.verify_event(valid_hash, GENESIS_HASH, timestamp, tampered_event, tenant_id) is False

def test_audit_signed_checkpoint():
    secret_key = b"test_audit_hmac_secret_key_1234"
    chain = AuditHashChain(secret_key)
    
    sig = chain.create_signed_checkpoint("dummy_hash_abcdef", 100, "tenant_alpha")
    assert len(sig) == 64
