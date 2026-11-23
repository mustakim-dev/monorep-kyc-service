import hashlib
from typing import Tuple, Optional

# Standard EICAR Antivirus Test File SHA-256 for test verification
EICAR_SHA256 = "131f95c51cc819465fa1797f6cc3a45d884ab71908a5cb1645f0145e07a63600"

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
}

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024 # 25 MB
MIN_FILE_SIZE_BYTES = 100 # 100 bytes

class VirusScannerStub:
    """
    Antivirus & Content Authenticity Scanner Stub.
    Verifies cryptographic hash, file size boundaries, and MIME type safety.
    """
    @staticmethod
    def scan_file_metadata(
        file_sha256: str,
        mime_type: str,
        size_bytes: int
    ) -> Tuple[bool, str]:
        """
        Returns (is_clean: bool, scan_result: str)
        """
        # Malicious signature check
        if file_sha256.lower() == EICAR_SHA256:
            return False, "QUARANTINED: Known malware signature detected (EICAR)"
        
        # Size boundaries
        if size_bytes > MAX_FILE_SIZE_BYTES:
            return False, f"QUARANTINED: File size {size_bytes} exceeds maximum allowed {MAX_FILE_SIZE_BYTES} bytes"
        
        if size_bytes < MIN_FILE_SIZE_BYTES:
            return False, f"QUARANTINED: File size {size_bytes} is under minimum required {MIN_FILE_SIZE_BYTES} bytes"
            
        # MIME type check
        if mime_type.lower() not in ALLOWED_MIME_TYPES:
            return False, f"QUARANTINED: Unsupported or unsafe MIME type '{mime_type}'"
            
        return True, "CLEAN: Passed cryptographic integrity and signature checks"

virus_scanner = VirusScannerStub()
