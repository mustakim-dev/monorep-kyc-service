import pytest
from services.api.src.core.storage import storage_service
from services.api.src.core.virus_scanner import virus_scanner, EICAR_SHA256

def test_storage_object_key_tenant_boundary():
    key = storage_service.build_object_key(
        tenant_id="tenant-100",
        application_id="app-500",
        document_id="doc-999",
        filename="passport.pdf"
    )
    assert key == "tenants/tenant-100/applications/app-500/doc-999/passport.pdf"

def test_storage_presigned_url_generation():
    key = "tenants/t1/applications/a1/d1/file.jpg"
    put_url = storage_service.generate_presigned_url("PUT", key, expires_seconds=900)
    assert "X-Amz-Signature=" in put_url
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in put_url
    assert put_url.startswith("http")

    get_url = storage_service.generate_presigned_url("GET", key, expires_seconds=900)
    assert "X-Amz-Signature=" in get_url

def test_virus_scanner_clean_file():
    clean_hash = "a" * 64
    is_clean, msg = virus_scanner.scan_file_metadata(
        file_sha256=clean_hash,
        mime_type="application/pdf",
        size_bytes=1024 * 500 # 500 KB
    )
    assert is_clean is True
    assert "CLEAN" in msg

def test_virus_scanner_quarantines_eicar():
    is_clean, msg = virus_scanner.scan_file_metadata(
        file_sha256=EICAR_SHA256,
        mime_type="image/jpeg",
        size_bytes=1024
    )
    assert is_clean is False
    assert "QUARANTINED" in msg
    assert "EICAR" in msg

def test_virus_scanner_blocks_disallowed_mime_types():
    is_clean, msg = virus_scanner.scan_file_metadata(
        file_sha256="b" * 64,
        mime_type="application/x-executable",
        size_bytes=5000
    )
    assert is_clean is False
    assert "Unsupported or unsafe MIME type" in msg

def test_storage_save_bytes(tmp_path):
    sample_content = b"sample test file content for storage"
    saved_path = storage_service.save_bytes("test_tenant/test_app/test_doc/file.txt", sample_content)
    assert saved_path is not None
    import os
    assert os.path.exists(saved_path)
    with open(saved_path, "rb") as f:
        assert f.read() == sample_content
