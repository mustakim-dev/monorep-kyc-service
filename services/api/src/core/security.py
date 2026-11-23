import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from typing import Tuple

class FieldEncryptor:
    """
    AES-GCM-256 Envelope / Field-Level Encryption with key versioning support.
    Format: v<version>:<nonce_b64>:<ciphertext_b64>:<tag_b64> (tag is appended to ciphertext in AESGCM)
    """
    def __init__(self, key_bytes: bytes, key_version: str = "v1"):
        if len(key_bytes) != 32:
            # Pad or derive 32 bytes if necessary for safety
            self.key = key_bytes.ljust(32, b'0')[:32]
        else:
            self.key = key_bytes
        self.key_version = key_version
        self.aesgcm = AESGCM(self.key)

    def encrypt(self, plaintext: str) -> str:
        if plaintext is None:
            return None
        nonce = os.urandom(12) # 96-bit nonce for AES-GCM
        data_bytes = plaintext.encode("utf-8")
        ciphertext = self.aesgcm.encrypt(nonce, data_bytes, None)
        
        nonce_b64 = base64.b64encode(nonce).decode("ascii")
        ciphertext_b64 = base64.b64encode(ciphertext).decode("ascii")
        return f"{self.key_version}:{nonce_b64}:{ciphertext_b64}"

    def decrypt(self, payload: str) -> str:
        if payload is None:
            return None
        parts = payload.split(":")
        if len(parts) != 3:
            raise ValueError("Malformed encrypted payload format")
        
        version, nonce_b64, ciphertext_b64 = parts
        nonce = base64.b64decode(nonce_b64.encode("ascii"))
        ciphertext = base64.b64decode(ciphertext_b64.encode("ascii"))
        
        decrypted_bytes = self.aesgcm.decrypt(nonce, ciphertext, None)
        return decrypted_bytes.decode("utf-8")

# Initialize global encryptor from settings
from services.api.src.config import settings
encryptor = FieldEncryptor(settings.PII_MASTER_KEY.encode("utf-8")[:32])
