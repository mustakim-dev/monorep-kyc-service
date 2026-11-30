class FraudDomainError(Exception):
    """Base exception for the Fraud Detection domain."""


class ModelNotLoadedError(FraudDomainError):
    """Raised when the ML fraud model artifact is missing or not loaded."""


class CorruptModelArtifactError(FraudDomainError):
    """Raised when model artifact checksum validation or deserialization fails."""


class InvalidTransactionDataError(FraudDomainError):
    """Raised when transaction features contain invalid or non-finite values."""


class PredictionFailedError(FraudDomainError):
    """Raised when the ML model produces invalid probabilities or crashes during inference."""


class FraudPersistenceError(FraudDomainError):
    """Raised when persisting or querying fraud assessments in the database fails."""
