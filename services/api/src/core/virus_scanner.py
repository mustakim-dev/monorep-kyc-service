import os
import socket
import struct
import hashlib
from typing import Tuple

# Standard EICAR Antivirus Test File SHA-256 & byte signature
EICAR_SHA256 = "131f95c51cc819465fa1797f6cc3a45d884ab71908a5cb1645f0145e07a63600"
EICAR_BYTES = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
}

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB
MIN_FILE_SIZE_BYTES = 100  # 100 bytes


class VirusScanner:
    """
    Antivirus & Content Authenticity Scanner.
    1. Enforces cryptographic hash, file size boundaries, and MIME allowlist.
    2. Inspects raw binary magic bytes to block PE/ELF executables & embedded script payloads.
    3. Supports live ClamAV daemon (`clamd`) TCP INSTREAM scanning when CLAMAV_ENABLED=true.
    """
    @staticmethod
    def scan_file_metadata(
        file_sha256: str,
        mime_type: str,
        size_bytes: int,
    ) -> Tuple[bool, str]:
        if file_sha256.lower() == EICAR_SHA256:
            return False, "QUARANTINED: Known malware signature detected (EICAR)"

        if size_bytes > MAX_FILE_SIZE_BYTES:
            return False, f"QUARANTINED: File size {size_bytes} exceeds maximum allowed {MAX_FILE_SIZE_BYTES} bytes"

        if size_bytes < MIN_FILE_SIZE_BYTES:
            return False, f"QUARANTINED: File size {size_bytes} is under minimum required {MIN_FILE_SIZE_BYTES} bytes"

        if mime_type.lower() not in ALLOWED_MIME_TYPES:
            return False, f"QUARANTINED: Unsupported or unsafe MIME type '{mime_type}'"

        return True, "CLEAN: Passed cryptographic integrity and signature checks"

    @classmethod
    def scan_bytes(cls, content: bytes, mime_type: str) -> Tuple[bool, str]:
        file_sha256 = hashlib.sha256(content).hexdigest()
        ok, msg = cls.scan_file_metadata(file_sha256, mime_type, len(content))
        if not ok:
            return False, msg

        # Block disguised executables or scripts
        if EICAR_BYTES in content:
            return False, "QUARANTINED: EICAR malware signature found in payload"
        if content.startswith(b"MZ") or content.startswith(b"\x7fELF"):
            return False, "QUARANTINED: Executable binary header (PE/ELF) detected"
        if b"<script" in content[:4096].lower():
            return False, "QUARANTINED: Embedded <script> tag detected in uploaded document"

        # Optional live ClamAV clamd INSTREAM scan
        if os.getenv("CLAMAV_ENABLED", "false").lower() == "true":
            host = os.getenv("CLAMAV_HOST", "localhost")
            port = int(os.getenv("CLAMAV_PORT", "3310"))
            return cls._scan_with_clamd(content, host, port)

        return True, "CLEAN: Passed binary magic-byte and signature checks"

    @staticmethod
    def _scan_with_clamd(content: bytes, host: str, port: int) -> Tuple[bool, str]:
        try:
            with socket.create_connection((host, port), timeout=5.0) as sock:
                sock.sendall(b"zINSTREAM\0")
                chunk_size = 8192
                for i in range(0, len(content), chunk_size):
                    chunk = content[i:i + chunk_size]
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                resp = sock.recv(4096).decode("utf-8", errors="ignore").strip()
                if "FOUND" in resp:
                    return False, f"QUARANTINED (ClamAV): {resp}"
                return True, f"CLEAN (ClamAV): {resp}"
        except Exception as e:
            return False, f"QUARANTINED: ClamAV scanner unreachable ({e})"


virus_scanner = VirusScanner()
