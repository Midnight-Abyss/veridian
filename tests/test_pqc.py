"""Tests for the Post-Quantum Cryptography module."""

from __future__ import annotations

from deus_oculus.pqc import (
    CryptoOrchestrator,
    HashAlgorithm,
    HybridMode,
    InMemoryKeyStore,
    KeyPair,
    PQCAlgorithm,
    PQCSignature,
    QuantumResistantHasher,
    SimulatedPQCBackend,
)


class TestQuantumResistantHasher:
    def test_sha3_256_produces_hex(self):
        h = QuantumResistantHasher.hash(b"hello", HashAlgorithm.SHA3_256)
        assert len(h) == 64  # 256-bit = 64 hex chars

    def test_sha3_512_produces_hex(self):
        h = QuantumResistantHasher.hash(b"hello", HashAlgorithm.SHA3_512)
        assert len(h) == 128

    def test_sha256_fallback(self):
        h = QuantumResistantHasher.hash(b"test", HashAlgorithm.SHA256)
        assert len(h) == 64

    def test_shake256(self):
        h = QuantumResistantHasher.hash(b"test", HashAlgorithm.SHAKE256)
        assert len(h) == 64

    def test_verify_hash_correct(self):
        data = b"audit artifact"
        h = QuantumResistantHasher.hash(data, HashAlgorithm.SHA3_256)
        assert QuantumResistantHasher.verify_hash(data, h) is True

    def test_verify_hash_wrong(self):
        assert QuantumResistantHasher.verify_hash(b"data", "deadbeef" * 8) is False

    def test_different_inputs_different_hashes(self):
        h1 = QuantumResistantHasher.hash(b"input1", HashAlgorithm.SHA3_256)
        h2 = QuantumResistantHasher.hash(b"input2", HashAlgorithm.SHA3_256)
        assert h1 != h2


class TestSimulatedPQCBackend:
    def test_generate_keypair(self):
        backend = SimulatedPQCBackend()
        priv, pub = backend.generate_keypair(PQCAlgorithm.ML_DSA_65)
        assert len(priv) == 64
        assert len(pub) == 64
        assert priv != pub

    def test_sign_produces_bytes(self):
        backend = SimulatedPQCBackend()
        priv, _ = backend.generate_keypair(PQCAlgorithm.ML_DSA_65)
        sig = backend.sign(priv, b"message", PQCAlgorithm.ML_DSA_65)
        # Format: 8-byte algo-id header + 64-byte HMAC-SHA3-512
        assert len(sig) == 72

    def test_algorithm_identifier_round_trip(self):
        """RC-5: Algorithm identifier must survive sign → verify round-trip."""
        backend = SimulatedPQCBackend()
        priv, _pub = backend.generate_keypair(PQCAlgorithm.ML_DSA_65)
        sig = backend.sign(priv, b"audit-data", PQCAlgorithm.ML_DSA_65)
        # Header bytes must match the algorithm (8-byte prefix)
        expected_header = PQCAlgorithm.ML_DSA_65.value.encode()[:8].ljust(8, b"\x00")
        assert sig[:8] == expected_header, f"Algorithm ID header mismatch: {sig[:8]!r}"

    def test_wrong_algorithm_id_fails_verify(self):
        """Signature produced for ML_DSA_65 must not verify under ML_DSA_87."""
        backend = SimulatedPQCBackend()
        priv, pub = backend.generate_keypair(PQCAlgorithm.ML_DSA_65)
        sig = backend.sign(priv, b"data", PQCAlgorithm.ML_DSA_65)
        assert backend.verify(pub, b"data", sig, PQCAlgorithm.ML_DSA_87) is False

    def test_verify_valid_signature(self):
        backend = SimulatedPQCBackend()
        priv, pub = backend.generate_keypair(PQCAlgorithm.ML_DSA_65)
        sig = backend.sign(priv, b"message", PQCAlgorithm.ML_DSA_65)
        assert backend.verify(pub, b"message", sig, PQCAlgorithm.ML_DSA_65) is True


class TestInMemoryKeyStore:
    def test_store_and_get(self):
        store = InMemoryKeyStore()
        kp = KeyPair(
            key_id="k1",
            classical_secret=b"x" * 32,
            pq_private=b"p" * 64,
            pq_public=b"q" * 64,
            algorithm=PQCAlgorithm.ML_DSA_65,
        )
        store.store(kp)
        assert store.get("k1") is kp

    def test_get_missing_returns_none(self):
        store = InMemoryKeyStore()
        assert store.get("missing") is None

    def test_list_keys(self):
        store = InMemoryKeyStore()
        kp = KeyPair(
            key_id="k2",
            classical_secret=b"x" * 32,
            pq_private=b"p" * 64,
            pq_public=b"q" * 64,
            algorithm=PQCAlgorithm.ML_DSA_65,
        )
        store.store(kp)
        assert "k2" in store.list_keys()

    def test_remove(self):
        store = InMemoryKeyStore()
        kp = KeyPair(
            key_id="k3",
            classical_secret=b"x" * 32,
            pq_private=b"p" * 64,
            pq_public=b"q" * 64,
            algorithm=PQCAlgorithm.ML_DSA_65,
        )
        store.store(kp)
        store.remove("k3")
        assert store.get("k3") is None


class TestCryptoOrchestrator:
    def test_hybrid_sign_and_verify(self):
        crypto = CryptoOrchestrator(mode=HybridMode.HYBRID)
        data = b"transaction audit artifact"
        sig = crypto.sign(data, key_id="tenant-1")
        assert sig.mode == "hybrid"
        assert sig.classical_sig != ""
        assert sig.pq_sig != ""
        assert sig.artifact_hash != ""
        assert crypto.verify(data, sig) is True

    def test_classical_mode(self):
        crypto = CryptoOrchestrator(mode=HybridMode.CLASSICAL)
        sig = crypto.sign(b"data", key_id="k1")
        assert sig.mode == "classical"
        assert sig.classical_sig != ""
        assert sig.pq_sig == ""

    def test_pq_mode(self):
        crypto = CryptoOrchestrator(mode=HybridMode.POST_QUANTUM)
        sig = crypto.sign(b"data", key_id="k1")
        assert sig.mode == "pq"
        assert sig.pq_sig != ""
        assert sig.classical_sig == ""

    def test_verify_wrong_data_fails(self):
        crypto = CryptoOrchestrator(mode=HybridMode.HYBRID)
        sig = crypto.sign(b"original", key_id="k1")
        assert crypto.verify(b"tampered", sig) is False

    def test_verify_unknown_key_fails(self):
        crypto = CryptoOrchestrator(mode=HybridMode.CLASSICAL)
        sig = crypto.sign(b"data", key_id="k1")
        # Modify key_id to unknown
        bad_sig = PQCSignature(
            classical_sig=sig.classical_sig,
            pq_sig=sig.pq_sig,
            algorithm=sig.algorithm,
            hash_algorithm=sig.hash_algorithm,
            artifact_hash=sig.artifact_hash,
            key_id="unknown",
            timestamp=sig.timestamp,
            mode=sig.mode,
        )
        assert crypto.verify(b"data", bad_sig) is False

    def test_hash_artifact_sha3(self):
        crypto = CryptoOrchestrator(hash_algorithm=HashAlgorithm.SHA3_256)
        h = crypto.hash_artifact(b"audit data")
        assert len(h) == 64

    def test_signature_to_dict(self):
        crypto = CryptoOrchestrator()
        sig = crypto.sign(b"data", key_id="t1")
        d = sig.to_dict()
        assert "classicalSig" in d
        assert "pqSig" in d
        assert d["mode"] == "hybrid"

    def test_auto_generates_key(self):
        crypto = CryptoOrchestrator()
        sig = crypto.sign(b"data", key_id="auto-key")
        assert sig.key_id == "auto-key"
        assert crypto._key_store.get("auto-key") is not None
