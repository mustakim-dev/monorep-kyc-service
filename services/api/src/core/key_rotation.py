from typing import Dict
from services.api.src.core.security import FieldEncryptor

class KeyRotationManager:
    """
    Zero-Downtime Field Encryption Key Rotation Manager.
    Allows decrypting ciphertext encrypted under older keys (e.g. v1)
    and re-encrypting under active rotation keys (e.g. v2).
    """
    def __init__(self, key_ring: Dict[str, bytes], active_key_version: str):
        self.key_ring = key_ring
        self.active_key_version = active_key_version
        self.encryptors = {
            ver: FieldEncryptor(key_bytes, key_version=ver)
            for ver, key_bytes in key_ring.items()
        }

    def re_encrypt_field(self, encrypted_payload: str) -> str:
        """
        Re-encrypts a payload to the active key version if it is on an older version.
        """
        if not encrypted_payload:
            return encrypted_payload

        version = encrypted_payload.split(":", 1)[0]
        if version == self.active_key_version:
            # Already on latest key
            return encrypted_payload

        if version not in self.encryptors:
            raise ValueError(f"Key version '{version}' not found in key ring for decryption.")

        # Decrypt using old key
        old_encryptor = self.encryptors[version]
        plaintext = old_encryptor.decrypt(encrypted_payload)

        # Re-encrypt using active key
        active_encryptor = self.encryptors[self.active_key_version]
        return active_encryptor.encrypt(plaintext)
