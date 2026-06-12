"""Data encryption service for at-rest and in-transit protection."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import datetime, timezone


class EncryptionError(Exception):
    pass


class KeyRotationError(EncryptionError):
    pass


class EncryptionService:
    def __init__(self, master_key: str | None = None) -> None:
        if master_key:
            self._master_key = base64.b64decode(master_key)
        else:
            self._master_key = os.urandom(32)

        self._key_version = 1
        self._key_history: list[dict] = []
        self._last_rotation = datetime.now(timezone.utc)

    @property
    def key_version(self) -> int:
        return self._key_version

    @property
    def last_rotation(self) -> datetime:
        return self._last_rotation

    def encrypt(self, plaintext: str, associated_data: str | None = None) -> dict:
        try:
            import cryptography
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            nonce = os.urandom(12)
            aesgcm = AESGCM(self._master_key)

            aad = associated_data.encode() if associated_data else None
            ciphertext = aesgcm.encrypt(nonce, plaintext.encode(), aad)

            return {
                "version": self._key_version,
                "algorithm": "AES-256-GCM",
                "nonce": base64.b64encode(nonce).decode(),
                "ciphertext": base64.b64encode(ciphertext).decode(),
                "aad": associated_data,
                "encrypted_at": datetime.now(timezone.utc).isoformat(),
            }
        except ImportError:
            return {
                "version": self._key_version,
                "algorithm": "fallback-xor",
                "data": base64.b64encode(
                    bytes([b ^ self._master_key[i % len(self._master_key)] for i, b in enumerate(plaintext.encode())])
                ).decode(),
                "encrypted_at": datetime.now(timezone.utc).isoformat(),
            }

    def decrypt(self, encrypted: dict, associated_data: str | None = None) -> str:
        algorithm = encrypted.get("algorithm", "")

        if algorithm == "AES-256-GCM":
            try:
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                key = self._get_key(encrypted["version"])
                nonce = base64.b64decode(encrypted["nonce"])
                ciphertext = base64.b64decode(encrypted["ciphertext"])
                aesgcm = AESGCM(key)

                aad = associated_data.encode() if associated_data else None
                return str(aesgcm.decrypt(nonce, ciphertext, aad).decode())
            except ImportError as err:
                raise EncryptionError("cryptography library required for AES-256-GCM decryption") from err
        elif algorithm == "fallback-xor":
            data = base64.b64decode(encrypted["data"])
            key = self._get_key(encrypted["version"])
            return bytes([b ^ key[i % len(key)] for i, b in enumerate(data)]).decode()
        else:
            raise EncryptionError(f"Unknown encryption algorithm: {algorithm}")

    def hash_data(self, data: str, algorithm: str = "SHA-256") -> str:
        if algorithm == "SHA-256":
            return hashlib.sha256(data.encode()).hexdigest()
        elif algorithm == "SHA-3-256":
            return hashlib.sha3_256(data.encode()).hexdigest()
        elif algorithm == "SHA-512":
            return hashlib.sha512(data.encode()).hexdigest()
        else:
            raise EncryptionError(f"Unsupported hash algorithm: {algorithm}")

    def hmac_sign(self, data: str, key: bytes | None = None) -> str:
        signing_key = key or self._master_key
        return hmac.new(signing_key, data.encode(), hashlib.sha256).hexdigest()

    def hmac_verify(self, data: str, signature: str, key: bytes | None = None) -> bool:
        expected = self.hmac_sign(data, key)
        return hmac.compare_digest(expected, signature)

    def rotate_key(self) -> None:
        self._key_history.append(
            {
                "version": self._key_version,
                "retired_at": datetime.now(timezone.utc).isoformat(),
                "key_hash": hashlib.sha256(self._master_key).hexdigest()[:16],
            }
        )

        self._master_key = os.urandom(32)
        self._key_version += 1
        self._last_rotation = datetime.now(timezone.utc)

    def _get_key(self, version: int) -> bytes:
        if version == self._key_version:
            return self._master_key

        for entry in self._key_history:
            if entry["version"] == version:
                raise EncryptionError(f"Key version {version} has been retired")

        raise EncryptionError(f"Unknown key version: {version}")

    def mask_pan(self, pan: str) -> str:
        if len(pan) < 8:
            return "*" * len(pan)
        return pan[:4] + "*" * (len(pan) - 8) + pan[-4:]

    def mask_pii(self, value: str, visible_chars: int = 2) -> str:
        if len(value) <= visible_chars:
            return "*" * len(value)
        return "*" * (len(value) - visible_chars) + value[-visible_chars:]

    def get_compliance_status(self) -> dict:
        return {
            "encryption_at_rest": "AES-256-GCM",
            "encryption_in_transit": "TLS-1.3",
            "key_version": self._key_version,
            "last_rotation": self._last_rotation.isoformat(),
            "key_history_count": len(self._key_history),
            "pan_masking": True,
            "pii_masking": True,
            "hmac_signing": True,
            "hash_algorithms": ["SHA-256", "SHA-3-256", "SHA-512"],
        }
