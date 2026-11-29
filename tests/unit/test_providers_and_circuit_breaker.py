import pytest
from services.api.src.core.providers import (
    PanVerificationProvider, CircuitBreaker, CircuitBreakerState, provider_registry
)

@pytest.mark.asyncio
async def test_pan_provider_sandbox_success():
    provider = PanVerificationProvider(mode="sandbox")
    identity_data = {
        "tax_id": "ABCDE1234F",
        "full_name": "VIKRAM ADITYA"
    }
    response = await provider.verify(identity_data)
    assert response.status == "SUCCESS"
    assert response.execution_mode == "sandbox"
    assert response.is_valid is True
    assert response.provider_transaction_ref.startswith("nsdl_ref_")

@pytest.mark.asyncio
async def test_pan_provider_deduplication():
    provider = PanVerificationProvider(mode="sandbox")
    identity = {"tax_id": "ABCDE1234F", "full_name": "VIKRAM ADITYA"}
    res1 = await provider.verify(identity)
    res2 = await provider.verify(identity)
    # Deduplication cache should return exact cached result
    assert res1.provider_transaction_ref == res2.provider_transaction_ref

@pytest.mark.asyncio
async def test_circuit_breaker_trips_on_failures():
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout_seconds=0.5)
    assert cb.state == CircuitBreakerState.CLOSED
    assert cb.can_execute() is True

    # 3 consecutive failures
    cb.record_failure()
    cb.record_failure()
    cb.record_failure()

    assert cb.state == CircuitBreakerState.OPEN
    assert cb.can_execute() is False

    # Simulate provider rejecting request due to open circuit breaker
    provider = PanVerificationProvider()
    provider.circuit_breaker = cb
    res = await provider.verify({"tax_id": "ABCDE1234F"})
    assert res.status == "CIRCUIT_OPEN"

@pytest.mark.asyncio
async def test_cashfree_pan_provider_sync_sandbox():
    from services.api.src.core.providers import CashfreePanProvider
    provider = CashfreePanProvider(mode="sandbox")
    identity = {"tax_id": "ABCDE1234F", "full_name": "RAHUL KUMAR SHARMA"}
    res = await provider.verify(identity)
    assert res.status == "SUCCESS"
    assert res.provider_id == "CASHFREE_PAN_SYNC"
    assert res.is_valid is True
    assert res.raw_response["type"] == "Individual"
    assert res.raw_response["registered_name"] == "RAHUL KUMAR SHARMA"

@pytest.mark.asyncio
async def test_income_tax_dept_soap_service_10001_sandbox():
    from services.api.src.core.providers import IncomeTaxDeptSoapPanProvider
    provider = IncomeTaxDeptSoapPanProvider(mode="sandbox")
    identity = {
        "tax_id": "ABCDE1234F",
        "full_name": "RAHUL KUMAR SHARMA",
        "dob": "1990-08-15"
    }
    res = await provider.verify(identity)
    assert res.status == "SUCCESS"
    assert res.provider_id == "INCOME_TAX_DEPT_SOAP_10001"
    assert res.raw_response["service_id"] == "10001"
    assert res.raw_response["field_matches"]["pan_match"] == "Y"
    assert res.raw_response["field_matches"]["fullName_match"] == "Y"
    assert res.raw_response["field_matches"]["dob_match"] == "Y"

@pytest.mark.asyncio
async def test_aadhaar_secure_qr_and_offline_xml_providers():
    from services.api.src.core.providers import AadhaarSecureQRProvider, AadhaarOfflineXMLProvider
    
    # 1. Secure QR
    qr_provider = AadhaarSecureQRProvider()
    qr_res = await qr_provider.verify({"tax_id": "2003 1377 4043", "full_name": "Md Shadab Azam Ansari"})
    assert qr_res.status == "SUCCESS"
    assert qr_res.raw_response["digital_signature_valid"] is True
    assert qr_res.raw_response["masked_aadhaar"] == "XXXX-XXXX-4043"

    # 2. Offline XML
    xml_provider = AadhaarOfflineXMLProvider()
    xml_res = await xml_provider.verify({"tax_id": "2003 1377 4043", "full_name": "Md Shadab Azam Ansari"})
    assert xml_res.status == "SUCCESS"
    assert xml_res.raw_response["xml_signature_valid"] is True
    assert xml_res.raw_response["temporary_data_deleted"] is True
    assert xml_res.raw_response["masked_aadhaar"] == "XXXX-XXXX-4043"

@pytest.mark.asyncio
async def test_provider_registry_routing():
    p_cf = provider_registry.get_provider("PAN_CASHFREE")
    assert p_cf.provider_id == "CASHFREE_PAN_SYNC"

    p_soap = provider_registry.get_provider("PAN_INCOME_TAX_SOAP")
    assert p_soap.provider_id == "INCOME_TAX_DEPT_SOAP_10001"

    p_qr = provider_registry.get_provider("AADHAAR_SECURE_QR")
    assert p_qr.provider_id == "UIDAI_SECURE_QR_OFFLINE"

    p_xml = provider_registry.get_provider("AADHAAR_OFFLINE_XML")
    assert p_xml.provider_id == "UIDAI_OFFLINE_XML"
