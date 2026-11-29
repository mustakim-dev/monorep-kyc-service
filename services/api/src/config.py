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
    
    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    
    # MinIO / S3 Object Storage
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "feonk_minio"
    MINIO_SECRET_KEY: str = "feonk_minio_pass"
    MINIO_BUCKET: str = "feonk-documents"
    MINIO_SECURE: bool = False
    
    # Kafka (Full Profile)
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    
    # Security & Cryptography Keys
    PII_MASTER_KEY: str = "feonk_32_byte_master_secret_key_1234" # 32-byte key for AES-GCM-256
    AUDIT_HMAC_KEY: str = "feonk_audit_hmac_secret_key_5678"
    JWT_SECRET: str = "feonk_jwt_dev_secret_key_9999_32b_long_hmac_sec!"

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

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="allow"
    )

settings = Settings()
