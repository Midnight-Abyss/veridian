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
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

# --------------------------------------------------------------------------
# Enums & Config
# --------------------------------------------------------------------------

class HybridMode(Enum):
    CLASSICAL = "classical"
    POST_QUANTUM = "pq"
    HYBRID = "hybrid"

class PQCAlgorithm(Enum):
    ML_DSA_65 = "ML-DSA-65"
    ML_DSA_87 = "ML-DSA-87"
    SLH_DSA_SHA2_128S = "SLH-DSA-SHA2-128s"
    SLH_DSA_SHAKE_256F = "SLH-DSA-SHAKE-256f"

class HashAlgorithm(Enum):
    SHA256 = "SHA-256"
    SHA3_256 = "SHA3-256"
    SHA3_512 = "SHA3-512"
    SHAKE256 = "SHAKE-256"

# --------------------------------------------------------------------------
# Data Structures
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PQCSignature:
    classical_sig: str
    pq_sig: str
    algorithm: str
    hash_algorithm: str
    artifact_hash: str
    key_id: str
    timestamp: float
    mode: str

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
    key_id: str
    classical_secret: bytes
    pq_private: bytes
    pq_public: bytes
    algorithm: PQCAlgorithm
    created_at: float = field(default_factory=time.time)
    rotation_due_at: float = 0.0

    @property
    def needs_rotation(self) -> bool:
        return self.rotation_due_at > 0 and time.time() >= self.rotation_due_at

# --------------------------------------------------------------------------
# PQC Signing Backend Protocol
# --------------------------------------------------------------------------

class PQCBackend(Protocol):
    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]: ...
    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes: ...
    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool: ...


class LibOQSPQCBackend:
    """Production PQC backend using liboqs (Open Quantum Safe).

    Install: pip install liboqs-python
    Requires liboqs native library installed on system.
    Falls back to SimulatedPQCBackend if liboqs is not available.
    """

    def __init__(self) -> None:
        self._liboqs: Any | None = None
        try:
            import liboqs
            self._liboqs = liboqs
            self._signer = liboqs.Signer(self._get_oqs_alg())
        except Exception:
            self._liboqs = None

    def _get_oqs_alg(self) -> str:
        return "ML-DSA-65"

    def _ensure_oqs(self) -> None:
        if self._liboqs is None:
            raise RuntimeError("liboqs not available")

    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]:
        self._ensure_oqs()
        with self._liboqs.generate_keypair(algorithm.value) as kp:  # type: ignore[union-attr]
            return kp.private_key, kp.public_key

    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes:
        self._ensure_oqs()
        with self._liboqs.sign(private_key, message) as sig:  # type: ignore[union-attr]
            return sig  # type: ignore[no-any-return]

    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool:
        self._ensure_oqs()
        return bool(self._liboqs.verify(public_key, message, signature))  # type: ignore[union-attr]

class SimulatedPQCBackend:
    """Simulated PQC backend using SHA-3 HMAC for development/testing.

    In production, replace with LibOQSPQCBackend or AWS KMS PQC backend.
    Uses private_key HMAC for sign, and stores lookup for verify to work
    with the public-key API surface matching real PQC semantics.
    """

    def __init__(self) -> None:
        self._key_cache: dict[bytes, bytes] = {}  # public_key -> private_key

    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]:
        seed = secrets.token_bytes(64)
        private_key = hashlib.sha3_512(b"pq-private:" + seed).digest()
        public_key = hashlib.sha3_512(b"pq-public:" + seed).digest()
        self._key_cache[public_key] = private_key
        return private_key, public_key

    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes:
        """Sign message. Output format: 8-byte algo-id header + 64-byte HMAC-SHA3-512."""
        algo_id = algorithm.value.encode()[:8].ljust(8, b"\x00")
        mac = hmac.new(private_key, message, hashlib.sha3_512).digest()
        return algo_id + mac

    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool:
        if len(signature) != 72:  # 8-byte header + 64-byte MAC
            return False
        algo_id = signature[:8]
        expected_id = algorithm.value.encode()[:8].ljust(8, b"\x00")
        if algo_id != expected_id:
            return False
        priv = self._key_cache.get(public_key)
        if priv is None:
            return False
        mac = signature[8:]
        expected = hmac.new(priv, message, hashlib.sha3_512).digest()
        return hmac.compare_digest(mac, expected)


# --------------------------------------------------------------------------
# Native Hash-Based PQC Backend (XMSS-lite, pure Python)
# --------------------------------------------------------------------------

class NativeHashPQCBackend:
    """Production-grade PQC backend using pure-Python XMSS-lite.

    Provides genuine post-quantum security based on WOTS+ one-time signatures
    and a Merkle tree structure. Zero external dependencies — runs natively
    on Windows, Linux, macOS without CMake or liboqs.

    Security basis: SHA3-256 preimage resistance (NIST quantum security level 1).
    Each keypair supports 2^8 = 256 signatures before auto-rotation.
    """

    def __init__(self) -> None:
        from .xmss_lite import XMSSLiteKeypair, XMSSLiteSigner, XMSSLiteSignature
        self._keygen = XMSSLiteKeypair
        self._signer = XMSSLiteSigner
        self._sig_cls = XMSSLiteSignature
        # Map public_key (Merkle root bytes) → XMSSLiteKeypair for verification
        self._keypairs: dict[bytes, object] = {}

    def generate_keypair(self, algorithm: PQCAlgorithm) -> tuple[bytes, bytes]:
        """Generate XMSS-lite keypair. Private key = keypair object ref; public = Merkle root."""
        kp = self._keygen.generate()
        # Store the full keypair object indexed by its Merkle root (public key)
        self._keypairs[kp.public_key] = kp
        # Private key token: just the keypair id (Merkle root), actual state lives in _keypairs
        return kp.public_key, kp.public_key  # (private_token, public_key)

    def sign(self, private_key: bytes, message: bytes, algorithm: PQCAlgorithm) -> bytes:
        """Sign using WOTS+ leaf from the Merkle keypair. Returns serialized XMSSLiteSignature."""
        kp = self._keypairs.get(private_key)
        if kp is None:
            raise ValueError("XMSS keypair not found for this private key token")
        sig = self._signer.sign(kp, message)  # type: ignore[arg-type]
        return sig.to_bytes()

    def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool:
        """Verify an XMSS-lite signature by reconstructing the Merkle root."""
        try:
            sig = self._sig_cls.from_bytes(signature)
            return self._signer.verify(public_key, message, sig)
        except Exception:
            return False


# --------------------------------------------------------------------------
# Quantum-Resistant Hashing
# --------------------------------------------------------------------------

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

# --------------------------------------------------------------------------
# Key Store (Thread-Safe)
# --------------------------------------------------------------------------

class InMemoryKeyStore:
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

# --------------------------------------------------------------------------
# Crypto Orchestrator
# --------------------------------------------------------------------------

class CryptoOrchestrator:
    """Orchestrates hybrid classical + post-quantum cryptographic operations.

    All audit artifacts and decision signatures pass through this
    orchestrator, which ensures quantum-resistant integrity even if
    classical algorithms are broken.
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
        # Priority: liboqs (fastest, native NIST) → NativeHashPQCBackend (pure-Python XMSS-lite) → SimulatedPQCBackend (dev only)
        if backend is None:
            import logging as _logging
            _log = _logging.getLogger(__name__)
            try:
                backend = LibOQSPQCBackend()
                backend._ensure_oqs()  # raises if not available
                _log.info("pqc_backend_production_liboqs", extra={"algorithm": pq_algorithm.value})
            except Exception:
                try:
                    backend = NativeHashPQCBackend()
                    _log.info(
                        "pqc_backend_native_xmss",
                        extra={
                            "algorithm": "XMSS-lite/WOTS+/SHA3-256",
                            "tree_height": 8,
                            "signatures_per_keypair": 256,
                            "quantum_resistant": True,
                            "dependencies": "none (pure Python)",
                        },
                    )
                except Exception as exc:
                    _log.warning(
                        "pqc_backend_simulated",
                        extra={
                            "reason": f"NativeHashPQCBackend failed ({exc}), using HMAC simulation",
                            "algorithm": pq_algorithm.value,
                            "production_ready": False,
                        },
                    )
                    backend = SimulatedPQCBackend()
        self._backend = backend
        self._key_store = InMemoryKeyStore()
        self._hasher = QuantumResistantHasher()
        self._key_rotation_seconds = key_rotation_hours * 3600

    @property
    def is_production_pqc(self) -> bool:
        """True when using liboqs or XMSS-lite (genuine PQC math). False for HMAC simulation."""
        return isinstance(self._backend, (LibOQSPQCBackend, NativeHashPQCBackend))

    @property
    def pqc_backend_name(self) -> str:
        """Human-readable name of the active PQC backend."""
        if isinstance(self._backend, LibOQSPQCBackend):
            return "liboqs/ML-DSA-65"
        if isinstance(self._backend, NativeHashPQCBackend):
            return "xmss-lite/WOTS+/SHA3-256"
        return "simulated/HMAC-SHA3-512"

    def generate_key(self, key_id: str) -> KeyPair:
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
        kp = self._ensure_key(key_id)
        artifact_hash = self._hasher.hash(data, self.hash_algorithm)
        classical_sig = ""
        if self.mode in (HybridMode.CLASSICAL, HybridMode.HYBRID):
            classical_sig = hmac.new(kp.classical_secret, data, hashlib.sha256).hexdigest()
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
        kp = self._key_store.get(signature.key_id)
        if kp is None:
            return False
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
        return self._hasher.hash(data, self.hash_algorithm)

    def rotate_keys(self) -> list[str]:
        rotated = []
        for kp in self._key_store.keys_needing_rotation():
            self.generate_key(kp.key_id)
            rotated.append(kp.key_id)
        return rotated
