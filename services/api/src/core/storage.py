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
        self.region = getattr(settings, "AWS_REGION", "ap-south-1")
        self.service = "s3"
        self._s3_client = None

    def _get_s3_client(self):
        if self._s3_client is None:
            from minio import Minio
            self._s3_client = Minio(
                self.endpoint,
                access_key=self.access_key,
                secret_key=self.secret_key,
                secure=settings.MINIO_SECURE,
                region=self.region,
            )
            if not self._s3_client.bucket_exists(self.bucket):
                self._s3_client.make_bucket(self.bucket)
        return self._s3_client

    @staticmethod
    def _validate_segment(value: str, field_name: str) -> str:
        if not value or ".." in value or "/" in value or "\\" in value or "\x00" in value:
            raise ValueError(f"Invalid path segment for '{field_name}'")
        return value

    def build_object_key(
        self,
        tenant_id: str,
        application_id: str,
        document_id: str,
        filename: str
    ) -> str:
        # Strict tenant boundary prefix with path-traversal protection
        safe_tenant = self._validate_segment(tenant_id, "tenant_id")
        safe_app = self._validate_segment(application_id, "application_id")
        safe_doc = self._validate_segment(document_id, "document_id")
        safe_filename = filename.replace("/", "_").replace("\\", "_").replace("\x00", "")
        if not safe_filename or safe_filename in (".", "..") or ".." in safe_filename:
            raise ValueError("Invalid filename for storage key")
        return f"tenants/{safe_tenant}/applications/{safe_app}/{safe_doc}/{safe_filename}"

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

    def _resolve_safe_path(self, object_key: str) -> str:
        import os
        base_dir = os.path.realpath(os.path.join(os.getcwd(), "storage"))
        target_path = os.path.realpath(os.path.join(base_dir, object_key))
        if not (target_path == base_dir or target_path.startswith(base_dir + os.sep)):
            raise ValueError("Security Violation: Storage path traversal attempt blocked")
        return target_path

    def save_bytes(self, object_key: str, data: bytes) -> str:
        """
        Persists real uploaded document bytes to S3/MinIO (when STORAGE_BACKEND=s3)
        or local tenant storage repository (when STORAGE_BACKEND=local).
        """
        import os
        import io
        if getattr(settings, "STORAGE_BACKEND", "local") == "s3":
            client = self._get_s3_client()
            client.put_object(
                self.bucket,
                object_key,
                io.BytesIO(data),
                length=len(data),
            )
            return f"s3://{self.bucket}/{object_key}"

        file_path = self._resolve_safe_path(object_key)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "wb") as f:
            f.write(data)
        return file_path

    def get_bytes(self, object_key: str) -> Optional[bytes]:
        """
        Reads persisted document bytes from S3/MinIO or local tenant storage repository.
        """
        import os
        if getattr(settings, "STORAGE_BACKEND", "local") == "s3":
            clean_key = object_key.replace(f"s3://{self.bucket}/", "", 1)
            client = self._get_s3_client()
            resp = None
            try:
                resp = client.get_object(self.bucket, clean_key)
                return resp.read()
            except Exception:
                return None
            finally:
                if resp is not None:
                    resp.close()
                    resp.release_conn()

        file_path = self._resolve_safe_path(object_key)
        if not os.path.exists(file_path):
            return None
        with open(file_path, "rb") as f:
            return f.read()

storage_service = StorageIsolationService()
