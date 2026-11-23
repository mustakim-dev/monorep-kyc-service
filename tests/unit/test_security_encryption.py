import pytest
from services.api.src.core.security import FieldEncryptor

def test_aes_gcm_field_encryption_roundtrip():
    key = b"12345678901234567890123456789012" # 32 bytes
    encryptor = FieldEncryptor(key, key_version="v1")
    
    original_pan = "ABCDE1234F"
    encrypted_payload = encryptor.encrypt(original_pan)
    
    assert encrypted_payload.startswith("v1:")
    assert encrypted_payload != original_pan
    
    # Decrypt
    decrypted_pan = encryptor.decrypt(encrypted_payload)
    assert decrypted_pan == original_pan

def test_non_deterministic_encryption_different_nonces():
    key = b"12345678901234567890123456789012"
    encryptor = FieldEncryptor(key)
    
    pan = "ABCDE1234F"
    enc1 = encryptor.encrypt(pan)
    enc2 = encryptor.encrypt(pan)
    
    # Random nonce must ensure ciphertexts differ
    assert enc1 != enc2
    assert encryptor.decrypt(enc1) == encryptor.decrypt(enc2) == pan

def test_tampered_ciphertext_fails_decryption():
    key = b"12345678901234567890123456789012"
    encryptor = FieldEncryptor(key)
    
    encrypted = encryptor.encrypt("SECRET_DATA")
    version, nonce, ciphertext = encrypted.split(":")
    
    # Tamper with ciphertext
    tampered_ciphertext = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
    tampered_payload = f"{version}:{nonce}:{tampered_ciphertext}"
    
    with pytest.raises(Exception):
        encryptor.decrypt(tampered_payload)
