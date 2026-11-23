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
