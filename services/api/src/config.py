import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

class Settings(BaseSettings):
    PROJECT_NAME: str = "FEONK KYC Backend"
    VERSION: str = "2.0.0"
    API_V1_STR: str = "/api/v1"
    
    # Environment & Profile
    FEONK_ENV: str = "development"
    FEONK_PROFILE: str = "lite" # "lite" | "full"
    FEONK_EXECUTION_MODE: str = "sync_dev" # "sync_dev" | "async_kafka"
    
    # Database
    POSTGRES_URL: str = "postgresql+asyncpg://feonk_user:feonk_secret_pass@localhost:5432/feonk_kyc"
    DB_POOL_TIMEOUT_SECONDS: int = 30
    DB_POOL_RECYCLE_SECONDS: int = 1800

    # Rate Limiting & Idempotency
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 300
    IDEMPOTENCY_TTL_SECONDS: int = 86400
    
    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # MinIO / S3 Object Storage
    STORAGE_BACKEND: str = "local" # "local" | "s3"
    AWS_REGION: str = "ap-south-1"
    S3_KMS_KEY_ID: Optional[str] = None
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "feonk_minio"
    MINIO_SECRET_KEY: str = "feonk_minio_pass"
    MINIO_BUCKET: str = "feonk-documents"
    MINIO_SECURE: bool = False
    
    # Kafka (Full Profile)
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    
    # Security & Cryptography Keys
    PII_MASTER_KEY: str = "feonk_32_byte_master_secret_key_1234" # 32-byte key for AES-GCM-256
    PII_ACTIVE_KEY_VERSION: str = "v1"
    PII_KEY_RING: Optional[str] = None # Optional comma-separated v1:key1,v2:key2 for key rotation
    AUDIT_HMAC_KEY: str = "feonk_audit_hmac_secret_key_5678"
    JWT_SECRET: str = "feonk_jwt_dev_secret_key_9999_32b_long_hmac_sec!"
    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:8000,http://127.0.0.1:8000"

    def validate_production_secrets(self) -> None:
        """Fail closed if default development secrets are used in production."""
        if self.FEONK_ENV.lower() == "production":
            insecure_defaults = {
                "PII_MASTER_KEY": "feonk_32_byte_master_secret_key_1234",
                "AUDIT_HMAC_KEY": "feonk_audit_hmac_secret_key_5678",
                "JWT_SECRET": "feonk_jwt_dev_secret_key_9999_32b_long_hmac_sec!",
            }
            for key_name, default_val in insecure_defaults.items():
                if getattr(self, key_name) == default_val:
                    raise RuntimeError(
                        f"FATAL SECURITY ERROR: Default development secret '{key_name}' cannot be used when FEONK_ENV=production."
                    )

    # Government Provider Configuration (PAN / Aadhaar / Passport)
    PAN_PROVIDER_MODE: str = "sandbox" # "sandbox" | "live" | "mock"
    PAN_PROVIDER_GATEWAY: str = "cashfree" # "cashfree" | "income_tax_soap" | "surepass"
    PAN_PROVIDER_API_KEY: Optional[str] = None
    PAN_PROVIDER_CLIENT_ID: Optional[str] = None
    PAN_PROVIDER_BASE_URL: Optional[str] = None

    # Cashfree PAN Verification (REST/JSON Sync API)
    CASHFREE_APP_ID: Optional[str] = None
    CASHFREE_SECRET_KEY: Optional[str] = None
    CASHFREE_ENV: str = "sandbox" # "sandbox" | "production"

    # Income Tax Department (Official e-Filing CPC 2.0 SOAP Service ID 10001)
    INCOME_TAX_SERVICE_ID: str = "10001"
    INCOME_TAX_UAT_URL: str = "https://uatservices.incometax.gov.in/iecuat/uat/CommVerServiceImplService/verifyDetails"
    INCOME_TAX_PROD_URL: str = "https://services.incometax.gov.in/iec/api/CommVerServiceImplService/verifyDetails"
    INCOME_TAX_CLIENT_ID: Optional[str] = None
    INCOME_TAX_CLIENT_SECRET: Optional[str] = None
    INCOME_TAX_DSC_CERT_PATH: Optional[str] = None
    INCOME_TAX_MODE: str = "sandbox" # "sandbox" | "uat" | "production"

    # Direct Government DigiLocker (MeitY / NeGD / MeriPehchan OAuth 2.0)
    DIGILOCKER_PROVIDER_MODE: str = "sandbox" # "sandbox" | "staging" | "production"
    DIGILOCKER_CLIENT_ID: Optional[str] = None
    DIGILOCKER_CLIENT_SECRET: Optional[str] = None
    DIGILOCKER_REDIRECT_URI: str = "http://localhost:8000/api/v1/digilocker/callback"
    DIGILOCKER_AUTH_URL: str = "https://digilocker.meripehchan.gov.in/public/oauth2/1/authorize"
    DIGILOCKER_TOKEN_URL: str = "https://digilocker.meripehchan.gov.in/public/oauth2/1/token"
    DIGILOCKER_DOC_URL: str = "https://digilocker.meripehchan.gov.in/public/oauth2/1/xml/eaadhaar"

    # Transaction Fraud Detection ML Engine
    FRAUD_MODEL_VERSION: str = "v1"
    FRAUD_ARTIFACT_DIR: str = "ml/artifacts"
    FRAUD_THRESHOLD_MEDIUM: float = 0.30
    FRAUD_THRESHOLD_HIGH: float = 0.70

    # AML & Sanctions Screening
    AML_PROVIDER_MODE: str = "sandbox" # "sandbox" | "live"
    AML_PROVIDER_API_KEY: Optional[str] = None

    # Face Match & Liveness (V-CIP)
    FACE_MATCH_PROVIDER_MODE: str = "sandbox" # "sandbox" | "live"
    FACE_MATCH_API_URL: Optional[str] = None
    FACE_MATCH_API_KEY: Optional[str] = None
    FACE_MATCH_MIN_CONFIDENCE: float = 0.80

    # Compliance SMTP Email Alerts & MLflow Tracking
    SMTP_ENABLED: bool = False
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    COMPLIANCE_ALERT_EMAIL: Optional[str] = None
    MLFLOW_TRACKING_URI: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="allow"
    )

settings = Settings()
