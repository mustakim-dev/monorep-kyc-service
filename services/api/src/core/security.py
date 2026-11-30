import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from typing import Dict, Optional


class FieldEncryptor:
    """
    AES-GCM-256 Envelope / Field-Level Encryption with multi-version key rotation support.
    Format: <version>:<nonce_b64>:<ciphertext_b64>
    """
    @staticmethod
    def _normalize_key(key_bytes: bytes) -> bytes:
        if len(key_bytes) != 32:
            return key_bytes.ljust(32, b'0')[:32]
        return key_bytes

    def __init__(
        self,
        key_bytes: bytes,
        key_version: str = "v1",
        key_ring: Optional[Dict[str, bytes]] = None,
    ):
        self.key_version = key_version
        self.key = self._normalize_key(key_bytes)
        self._ciphers: Dict[str, AESGCM] = {
            key_version: AESGCM(self.key)
        }
        if key_ring:
            for ver, k_bytes in key_ring.items():
                self._ciphers[ver] = AESGCM(self._normalize_key(k_bytes))
        self.aesgcm = self._ciphers[key_version]

    def encrypt(self, plaintext: str) -> Optional[str]:
        if plaintext is None:
            return None
        nonce = os.urandom(12)  # 96-bit nonce for AES-GCM
        data_bytes = plaintext.encode("utf-8")
        ciphertext = self.aesgcm.encrypt(nonce, data_bytes, None)

        nonce_b64 = base64.b64encode(nonce).decode("ascii")
        ciphertext_b64 = base64.b64encode(ciphertext).decode("ascii")
        return f"{self.key_version}:{nonce_b64}:{ciphertext_b64}"

    def decrypt(self, payload: str) -> Optional[str]:
        if payload is None:
            return None
        parts = payload.split(":")
        if len(parts) != 3:
            raise ValueError("Malformed encrypted payload format")

        version, nonce_b64, ciphertext_b64 = parts
        cipher = self._ciphers.get(version)
        if cipher is None:
            raise ValueError(f"Unknown encryption key version '{version}'")

        nonce = base64.b64decode(nonce_b64.encode("ascii"))
        ciphertext = base64.b64decode(ciphertext_b64.encode("ascii"))

        decrypted_bytes = cipher.decrypt(nonce, ciphertext, None)
        return decrypted_bytes.decode("utf-8")


def _build_default_encryptor() -> FieldEncryptor:
    from services.api.src.config import settings

    ring: Dict[str, bytes] = {
        "v1": settings.PII_MASTER_KEY.encode("utf-8")
    }
    if settings.PII_KEY_RING:
        for entry in settings.PII_KEY_RING.split(","):
            if ":" in entry:
                ver, raw_key = entry.split(":", 1)
                ring[ver.strip()] = raw_key.strip().encode("utf-8")

    active_ver = settings.PII_ACTIVE_KEY_VERSION
    active_key = ring.get(active_ver, settings.PII_MASTER_KEY.encode("utf-8"))
    return FieldEncryptor(active_key, key_version=active_ver, key_ring=ring)


encryptor = _build_default_encryptor()
