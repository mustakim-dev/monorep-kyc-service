import hmac
import hashlib
import urllib.parse
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from services.api.src.config import settings

class StorageIsolationService:
    """
    S3 / MinIO Object Storage Service with AWS SigV4 Presigned URL Generation.
    Strictly isolates object paths by tenant:
    tenants/{tenant_id}/applications/{application_id}/{document_id}/{filename}
    """
    def __init__(self):
        self.endpoint = settings.MINIO_ENDPOINT
        self.access_key = settings.MINIO_ACCESS_KEY
        self.secret_key = settings.MINIO_SECRET_KEY
        self.bucket = settings.MINIO_BUCKET
        self.region = "us-east-1"
        self.service = "s3"

    def build_object_key(
        self,
        tenant_id: str,
        application_id: str,
        document_id: str,
        filename: str
    ) -> str:
        # Strict tenant boundary prefix
        safe_filename = filename.replace("/", "_").replace("\\", "_")
        return f"tenants/{tenant_id}/applications/{application_id}/{document_id}/{safe_filename}"

    def generate_presigned_url(
        self,
        method: str,
        object_key: str,
        expires_seconds: int = 900, # 15 minutes
        content_type: Optional[str] = None
    ) -> str:
        """
        Generates standard AWS SigV4 presigned URL for PUT (upload) or GET (download).
        """
        now = datetime.now(timezone.utc)
        datestamp = now.strftime("%Y%m%d")
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        
        credential_scope = f"{datestamp}/{self.region}/{self.service}/aws4_request"
        
        query_params = {
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{self.access_key}/{credential_scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(expires_seconds),
            "X-Amz-SignedHeaders": "host",
        }
        
        canonical_uri = f"/{self.bucket}/{object_key}"
        canonical_querystring = urllib.parse.urlencode(sorted(query_params.items()))
        canonical_headers = f"host:{self.endpoint}\n"
        signed_headers = "host"
        payload_hash = "UNSIGNED-PAYLOAD"
        
        canonical_request = f"{method}\n{canonical_uri}\n{canonical_querystring}\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
        
        string_to_sign = f"AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
        
        # Derive signing key
        k_date = hmac.new(f"AWS4{self.secret_key}".encode("utf-8"), datestamp.encode("utf-8"), hashlib.sha256).digest()
        k_region = hmac.new(k_date, self.region.encode("utf-8"), hashlib.sha256).digest()
        k_service = hmac.new(k_region, self.service.encode("utf-8"), hashlib.sha256).digest()
        k_signing = hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()
        
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        
        scheme = "https" if settings.MINIO_SECURE else "http"
        return f"{scheme}://{self.endpoint}{canonical_uri}?{canonical_querystring}&X-Amz-Signature={signature}"

    def save_bytes(self, object_key: str, data: bytes) -> str:
        """
        Persists real uploaded document bytes to local tenant storage repository.
        """
        import os
        base_dir = os.path.join(os.getcwd(), "storage")
        file_path = os.path.join(base_dir, object_key)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(data)
        return file_path

storage_service = StorageIsolationService()
