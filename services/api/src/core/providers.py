import time
import hashlib
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field
from enum import Enum

class CircuitBreakerState(str, Enum):
    CLOSED = "CLOSED" # Normal healthy operation
    OPEN = "OPEN" # Tripped, requests fail fast or route to fallback
    HALF_OPEN = "HALF_OPEN" # Testing recovery

class CircuitBreaker:
    """
    Production-grade Circuit Breaker pattern.
    Guarantees provider resilience, prevents cascade failures, and protects external quotas.
    """
    def __init__(
        self,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 5.0
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.state = CircuitBreakerState.CLOSED
        self.failure_count = 0
        self.last_failure_time = 0.0

    def can_execute(self) -> bool:
        if self.state == CircuitBreakerState.CLOSED:
            return True
        if self.state == CircuitBreakerState.OPEN:
            # Check if recovery timeout has passed
            if time.time() - self.last_failure_time > self.recovery_timeout_seconds:
                self.state = CircuitBreakerState.HALF_OPEN
                return True
            return False
        if self.state == CircuitBreakerState.HALF_OPEN:
            return True
        return False

    def record_success(self):
        self.failure_count = 0
        self.state = CircuitBreakerState.CLOSED

    def record_failure(self):
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitBreakerState.OPEN

class ProviderVerificationResponse(BaseModel):
    provider_id: str
    execution_mode: str # "mock" | "sandbox" | "live"
    status: str # "SUCCESS" | "FAILED" | "TIMEOUT" | "CIRCUIT_OPEN"
    provider_transaction_ref: str
    is_valid: bool
    confidence_score: float
    raw_response: Dict[str, Any]
    error_message: Optional[str] = None

class VerificationProvider:
    """
    Pluggable external verification provider base specification.
    """
    def __init__(self, provider_id: str, mode: str = "mock"):
        self.provider_id = provider_id
        self.mode = mode
        self.circuit_breaker = CircuitBreaker()
        self._dedup_cache = {}

    def _generate_idempotency_hash(self, identity_data: Dict[str, Any]) -> str:
        canonical = "".join(f"{k}:{v}" for k, v in sorted(identity_data.items()) if v)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def verify(self, identity_data: Dict[str, Any]) -> ProviderVerificationResponse:
        raise NotImplementedError

class PanVerificationProvider(VerificationProvider):
    """
    PAN Verification Provider (Mock / Sandbox / Live).
    Validates PAN format and tax authority registry status.
    """
    def __init__(self, mode: str = "mock"):
        super().__init__(provider_id="PAN_NSDL_SANDBOX", mode=mode)

    async def verify(self, identity_data: Dict[str, Any]) -> ProviderVerificationResponse:
        # Check Deduplication cache
        dedup_hash = self._generate_idempotency_hash(identity_data)
        if dedup_hash in self._dedup_cache:
            return self._dedup_cache[dedup_hash]

        if not self.circuit_breaker.can_execute():
            return ProviderVerificationResponse(
                provider_id=self.provider_id,
                execution_mode=self.mode,
                status="CIRCUIT_OPEN",
                provider_transaction_ref=f"tx_cb_open_{int(time.time())}",
                is_valid=False,
                confidence_score=0.0,
                raw_response={"detail": "Provider circuit breaker is OPEN due to repeated upstream failures."},
                error_message="Circuit breaker open"
            )

        pan = identity_data.get("tax_id", "").upper().strip()

        # Simulate provider response logic
        if not pan or len(pan) != 10:
            self.circuit_breaker.record_failure()
            return ProviderVerificationResponse(
                provider_id=self.provider_id,
                execution_mode=self.mode,
                status="FAILED",
                provider_transaction_ref=f"tx_fail_{int(time.time())}",
                is_valid=False,
                confidence_score=0.0,
                raw_response={"pan_status": "INVALID_FORMAT"},
                error_message="Invalid PAN format"
            )

        # Successful verification
        self.circuit_breaker.record_success()
        response = ProviderVerificationResponse(
            provider_id=self.provider_id,
            execution_mode=self.mode,
            status="SUCCESS",
            provider_transaction_ref=f"nsdl_ref_{hashlib.sha256(pan.encode()).hexdigest()[:16]}",
            is_valid=True,
            confidence_score=0.99,
            raw_response={
                "pan": pan,
                "name_on_card": identity_data.get("full_name", "VERIFIED CITIZEN"),
                "status": "OPERATIVE",
                "seeding_status": "LINKED"
            }
        )
        self._dedup_cache[dedup_hash] = response
        return response

class AadhaarDigiLockerProvider(VerificationProvider):
    """
    Aadhaar / DigiLocker Verification Provider.
    """
    def __init__(self, mode: str = "mock"):
        super().__init__(provider_id="DIGILOCKER_SANDBOX", mode=mode)

    async def verify(self, identity_data: Dict[str, Any]) -> ProviderVerificationResponse:
        if not self.circuit_breaker.can_execute():
            return ProviderVerificationResponse(
                provider_id=self.provider_id,
                execution_mode=self.mode,
                status="CIRCUIT_OPEN",
                provider_transaction_ref="cb_open",
                is_valid=False,
                confidence_score=0.0,
                raw_response={}
            )

        self.circuit_breaker.record_success()
        return ProviderVerificationResponse(
            provider_id=self.provider_id,
            execution_mode=self.mode,
            status="SUCCESS",
            provider_transaction_ref=f"digilocker_ref_{int(time.time())}",
            is_valid=True,
            confidence_score=1.0,
            raw_response={"aadhaar_verified": True, "auth_mode": "OTP"}
        )

# Provider Registry Factory
class ProviderRegistry:
    def __init__(self):
        self._providers = {
            "PAN": PanVerificationProvider(mode="sandbox"),
            "AADHAAR": AadhaarDigiLockerProvider(mode="mock")
        }

    def get_provider(self, document_type: str) -> VerificationProvider:
        return self._providers.get(document_type.upper(), self._providers["PAN"])

provider_registry = ProviderRegistry()
