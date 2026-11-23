import os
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

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="allow"
    )

settings = Settings()
