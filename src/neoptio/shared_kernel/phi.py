"""AES-256-GCM field-level encryption for PHI fields."""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from neoptio.config import settings

_NONCE_SIZE = 12


def _get_key() -> bytes:
    key_hex = settings.phi_encryption_key
    if not key_hex:
        raise RuntimeError("PHI_ENCRYPTION_KEY not set")
    return bytes.fromhex(key_hex)


def encrypt_phi(plaintext: str) -> bytes:
    key = _get_key()
    nonce = os.urandom(_NONCE_SIZE)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return nonce + ciphertext


def decrypt_phi(data: bytes) -> str:
    key = _get_key()
    nonce = data[:_NONCE_SIZE]
    ciphertext = data[_NONCE_SIZE:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
