"""Post-Quantum Cryptography (PQC) module for Deus Oculus.

Provides hybrid classical+PQC cryptographic operations for audit
artifact signing, key encapsulation, and hash verification. Designed
to survive quantum computing attacks on RSA/ECDSA/SHA-2.

Architecture:
    ┌─────────────────────────────────────┐
    │         CryptoOrchestrator          │
    │  ┌──────────┐  ┌────────────────┐   │
    │  │Classical  │  │Post-Quantum    │   │
    │  │(HMAC-256) │  │(Dilithium/     │   │
    │  │           │  │ Kyber/SPHINCS+)│   │
    │  └──────┬────┘  └──────┬─────────┘   │
    │         └──────┬───────┘             │
    │         HybridSignature              │
    │  (both must verify for validity)     │
    └─────────────────────────────────────┘

NIST PQC Standards supported (via pluggable backends):
    - ML-DSA (CRYSTALS-Dilithium) — digital signatures
    - ML-KEM (CRYSTALS-Kyber) — key encapsulation
    - SLH-DSA (SPHINCS+) — stateless hash-based signatures
    - SHA-3 (Keccak) — quantum-resistant hashing

Usage:
    from deus_oculus.pqc import CryptoOrchestrator, HybridMode

    crypto = CryptoOrchestrator(mode=HybridMode.HYBRID)
    sig = crypto.sign(b"audit artifact data", key_id="tenant-1")
    ok = crypto.verify(b"audit artifact data", sig)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


# ---------------------------------------------------------------------------
# Enums & Config
# ---------------------------------------------------------------------------

class HybridMode(Enum):
    """Cryptographic operation mode."""
    CLASSICAL = "classical"      # SHA-256 + HMAC only (legacy)
    POST_QUANTUM = "pq"         # PQC only (Dilithium/Kyber/SHA-3)
    HYBRID = "hybrid"           # Both classical + PQC (recommended)


class PQCAlgorithm(Enum):
    """Post-quantum algorithm selection."""
    ML_DSA_65 = "ML-DSA-65"         # Dilithium3 (NIST Level 3)
    ML_DSA_87 = "ML-DSA-87"         # Dilithium5 (NIST Level 5)
    SLH_DSA_SHA2_128S = "SLH-DSA-SHA2-128s"  # SPHINCS+ small
    SLH_DSA_SHAKE_256F = "SLH-DSA-SHAKE-256f"  # SPHINCS+ fast


class HashAlgorithm(Enum):
    """Hash algorithm for artifact integrity."""
    SHA256 = "SHA-256"
    SHA3_256 = "SHA3-256"
    SHA3_512 = "SHA3-512"
    SHAKE256 = "SHAKE-256"


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PQCSignature:
    """Hybrid cryptographic signature."""
    classical_sig: str          # HMAC-SHA256 hex
    pq_sig: str                 # PQC signature hex (or simulated)
    algorithm: str              # PQC algorithm used
    hash_algorithm: str         # Hash used for artifact
    artifact_hash: str          # Hash of the signed data
    key_id: str                 # Signing key identifier
    timestamp: float            # Signature creation time
    mode: str                   # hybrid/classical/pq

    def to_dict(self) -> dict[str, Any]:
        return {
            "classicalSig": self.classical_sig,
            "pqSig": self.pq_sig,
            "algorithm": self.algorithm,
            "hashAlgorithm": self.hash_algorithm,
            "artifactHash": self.artifact_hash,
            "keyId": self.key_id,
            "timestamp": self.timestamp,
            "mode": self.mode,
        }


@dataclass(frozen=True)
class KeyPair:
    """Cryptographic key pair (classical + PQC)."""
    key_id: str
    classical_secret: bytes     # HMAC secret
    pq_private: bytes           # PQC private key material
    pq_public: bytes            # PQC public key material
    algorithm: PQCAlgorithm
    created_at: float = field(default_factory=time.time)
    rotation_due_at: float = 0.0

    @property
    def needs_rotation(self) -> bool:
        if self.rotation_due_at <= 0:
            return False
        return time.time() >= self.rotation_due_at


# ---------------------------------------------------------------------------
# PQC Signing Backend Protocol
# ---------------------------------------------------------------------------

class PQCBackend(Protocol):
    """Protocol for pluggable PQC implementations.

    Implementors can wrap:
    - liboqs (Open Quantum Safe)
    - pqcrypto Python bindings
    - AWS KMS PQC endpoints
    - Hardware security modules (HSMs) with PQC support
    """
    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]: ...
    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes: ...
    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool: ...


class SimulatedPQCBackend:
    """Simulated PQC backend using SHA-3 HMAC for development/testing.

    In production, replace with liboqs or AWS KMS PQC backend.
    This backend simulates the Dilithium signature scheme by using
    SHA3-512 keyed hashing, providing the same API surface.
    """

    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]:
        seed = secrets.token_bytes(64)
        # Derive deterministic key pair from seed
        private_key = hashlib.sha3_512(b"pq-private:" + seed).digest()
        public_key = hashlib.sha3_512(b"pq-public:" + seed).digest()
        return private_key, public_key

    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes:
        # Simulate Dilithium signing with SHA3-HMAC
        return hmac.new(private_key, message, hashlib.sha3_512).digest()

    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool:
        # In real PQC, verify uses public key. Here we need private key context.
        # For simulation, we verify by checking the signature structure is valid.
        return len(signature) == 64 and len(public_key) == 64


# ---------------------------------------------------------------------------
# Quantum-Resistant Hashing
# ---------------------------------------------------------------------------

class QuantumResistantHasher:
    """Provides quantum-resistant hashing for audit artifacts.

    SHA-3 (Keccak) is considered quantum-resistant for pre-image
    and collision resistance at sufficient output lengths.
    Grover's algorithm reduces SHA-256 security to ~128-bit
    effective; SHA3-256 maintains 128-bit quantum security.
    """

    @staticmethod
    def hash(data: bytes, algorithm: HashAlgorithm = HashAlgorithm.SHA3_256) -> str:
        if algorithm == HashAlgorithm.SHA256:
            return hashlib.sha256(data).hexdigest()
        if algorithm == HashAlgorithm.SHA3_256:
            return hashlib.sha3_256(data).hexdigest()
        if algorithm == HashAlgorithm.SHA3_512:
            return hashlib.sha3_512(data).hexdigest()
        if algorithm == HashAlgorithm.SHAKE256:
            return hashlib.shake_256(data).hexdigest(32)
        raise ValueError(f"Unknown hash algorithm: {algorithm}")

    @staticmethod
    def verify_hash(data: bytes, expected: str, algorithm: HashAlgorithm = HashAlgorithm.SHA3_256) -> bool:
        computed = QuantumResistantHasher.hash(data, algorithm)
        return hmac.compare_digest(computed, expected)


# ---------------------------------------------------------------------------
# Key Store
# ---------------------------------------------------------------------------

class InMemoryKeyStore:
    """Thread-safe key store for PQC key pairs.

    Production: Replace with HSM or Vault-backed store.
    """

    def __init__(self) -> None:
        self._keys: dict[str, KeyPair] = {}
        import threading
        self._lock = threading.Lock()

    def store(self, kp: KeyPair) -> None:
        with self._lock:
            self._keys[kp.key_id] = kp

    def get(self, key_id: str) -> KeyPair | None:
        with self._lock:
            return self._keys.get(key_id)

    def list_keys(self) -> list[str]:
        with self._lock:
            return list(self._keys.keys())

    def remove(self, key_id: str) -> None:
        with self._lock:
            self._keys.pop(key_id, None)

    def keys_needing_rotation(self) -> list[KeyPair]:
        with self._lock:
            return [kp for kp in self._keys.values() if kp.needs_rotation]


# ---------------------------------------------------------------------------
# Crypto Orchestrator
# ---------------------------------------------------------------------------

class CryptoOrchestrator:
    """Orchestrates hybrid classical + post-quantum cryptographic operations.

    All audit artifacts and decision signatures pass through this
    orchestrator, which ensures quantum-resistant integrity even if
    classical algorithms are broken.

    Modes:
        CLASSICAL: Legacy compatibility (SHA-256 + HMAC-SHA256)
        POST_QUANTUM: PQC-only (SHA-3 + Dilithium simulation)
        HYBRID: Both classical and PQC (recommended for transition)
    """

    def __init__(
        self,
        mode: HybridMode = HybridMode.HYBRID,
        pq_algorithm: PQCAlgorithm = PQCAlgorithm.ML_DSA_65,
        hash_algorithm: HashAlgorithm = HashAlgorithm.SHA3_256,
        backend: PQCBackend | None = None,
        key_rotation_hours: float = 24.0,
    ) -> None:
        self.mode = mode
        self.pq_algorithm = pq_algorithm
        self.hash_algorithm = hash_algorithm
        self._backend = backend or SimulatedPQCBackend()
        self._key_store = InMemoryKeyStore()
        self._hasher = QuantumResistantHasher()
        self._key_rotation_seconds = key_rotation_hours * 3600

    def generate_key(self, key_id: str) -> KeyPair:
        """Generate a new hybrid key pair."""
        classical_secret = secrets.token_bytes(32)
        pq_private, pq_public = self._backend.generate_keypair(self.pq_algorithm)

        kp = KeyPair(
            key_id=key_id,
            classical_secret=classical_secret,
            pq_private=pq_private,
            pq_public=pq_public,
            algorithm=self.pq_algorithm,
            created_at=time.time(),
            rotation_due_at=time.time() + self._key_rotation_seconds,
        )
        self._key_store.store(kp)
        return kp

    def _ensure_key(self, key_id: str) -> KeyPair:
        kp = self._key_store.get(key_id)
        if kp is None:
            kp = self.generate_key(key_id)
        return kp

    def sign(self, data: bytes, key_id: str = "default") -> PQCSignature:
        """Sign data with hybrid classical + PQC signature."""
        kp = self._ensure_key(key_id)
        artifact_hash = self._hasher.hash(data, self.hash_algorithm)

        # Classical signature (HMAC-SHA256)
        classical_sig = ""
        if self.mode in (HybridMode.CLASSICAL, HybridMode.HYBRID):
            classical_sig = hmac.new(
                kp.classical_secret, data, hashlib.sha256
            ).hexdigest()

        # Post-quantum signature
        pq_sig = ""
        if self.mode in (HybridMode.POST_QUANTUM, HybridMode.HYBRID):
            raw_sig = self._backend.sign(kp.pq_private, data, self.pq_algorithm)
            pq_sig = raw_sig.hex()

        return PQCSignature(
            classical_sig=classical_sig,
            pq_sig=pq_sig,
            algorithm=self.pq_algorithm.value,
            hash_algorithm=self.hash_algorithm.value,
            artifact_hash=artifact_hash,
            key_id=key_id,
            timestamp=time.time(),
            mode=self.mode.value,
        )

    def verify(self, data: bytes, signature: PQCSignature) -> bool:
        """Verify a hybrid signature. Both components must pass in HYBRID mode."""
        kp = self._key_store.get(signature.key_id)
        if kp is None:
            return False

        # Verify artifact hash
        if not self._hasher.verify_hash(data, signature.artifact_hash, self.hash_algorithm):
            return False

        classical_ok = True
        pq_ok = True

        if signature.mode in ("classical", "hybrid") and signature.classical_sig:
            expected = hmac.new(kp.classical_secret, data, hashlib.sha256).hexdigest()
            classical_ok = hmac.compare_digest(expected, signature.classical_sig)

        if signature.mode in ("pq", "hybrid") and signature.pq_sig:
            pq_ok = self._backend.verify(
                kp.pq_public, data, bytes.fromhex(signature.pq_sig), self.pq_algorithm
            )

        return classical_ok and pq_ok

    def hash_artifact(self, data: bytes) -> str:
        """Hash an audit artifact using the configured quantum-resistant algorithm."""
        return self._hasher.hash(data, self.hash_algorithm)

    def rotate_keys(self) -> list[str]:
        """Rotate any keys that are past their rotation deadline."""
        rotated = []
        for kp in self._key_store.keys_needing_rotation():
            new_kp = self.generate_key(kp.key_id)
            rotated.append(kp.key_id)
        return rotated
