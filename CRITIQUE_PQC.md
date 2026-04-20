# CRITIQUE: Post-Quantum Cryptography & Security
**Reviewer:** Dr. Sarah Chen — Cryptographer, 15 years at NIST & Google
**Project:** Deus Oculus
**Date:** 2026-04-20

---

## Executive Verdict

**Production Readiness: 3/10**

The PQC layer is a well-structured architecture with dangerous stub implementations. The `SimulatedPQCBackend` is not post-quantum cryptography — it is a SHA3-512 HMAC pretending to be Dilithium. This distinction matters enormously in a financial system that claims quantum-resistant guarantees.

---

## CRITICAL Vulnerabilities

### 🔴 CRITICAL-1: SimulatedPQCBackend is NOT Post-Quantum Cryptography

**What it is:**
`SimulatedPQCBackend` uses `hashlib.sha3_512` with HMAC to simulate Dilithium signatures. The `sign()` method does:
```python
return hmac.new(private_key, message, hashlib.sha3_512).digest()
```

**Why it's dangerous:**
- SHA3-512 is a cryptographic hash function, NOT a digital signature algorithm
- There is no NIST standard for "SHA3-512 HMAC as Dilithium substitute"
- A quantum adversary with Grover's algorithm reduces SHA3-256/512 security by half (2^256 → 2^128 effective), but that's not the problem — the SIMULATION itself has no security proof
- Dilithium signatures are constructed from lattice problems (Module-LWE); HMAC-SHA3 has no such foundation
- An attacker who breaks HMAC-SHA3 (classical or quantum) can forge any signature instantly

**Attack scenario:**
A nation-state adversary with a quantum computer breaks the HMAC key derivation. Every audit artifact signed by this "PQC" system is now forgedable. The artifact hash chain is compromised. All regulatory audit logs are invalid.

**Verdict: Dangerous fiction. Must be replaced before production.**

---

### 🔴 CRITICAL-2: backend.verify() is Not a Real Cryptographic Verification

**What it is:**
```python
def verify(self, public_key: bytes, message: bytes, signature: bytes, algorithm: PQCAlgorithm) -> bool:
    return len(signature) == 64 and len(public_key) == 64
```

**Why it's dangerous:**
- It ONLY checks that signature and public_key are 64 bytes — a trivial structural check
- It does NOT verify the signature against the public key and message
- This means ANY 64-byte value is accepted as a valid PQC signature in HYBRID mode
- In HYBRID mode, the classical HMAC must verify — but the PQC component is theater

**Attack scenario:**
Attacker crafts a transaction with `pq_sig` = 64 bytes of zeros. Classical sig is valid, PQC check passes trivially. Hybrid verification returns True. The signature is accepted as "quantum-resistant" when it's actually forged.

**Verdict: Verification theater. Dangerous on its own; catastrophic in hybrid mode.**

---

### 🔴 CRITICAL-3: KeyStore is In-Memory — Keys Die on Restart

**What it is:**
`InMemoryKeyStore` stores all key pairs in a Python dict:
```python
self._keys: dict[str, KeyPair] = {}
```

**Why it's dangerous:**
- Process restart or crash = all keys lost
- All previously signed audit artifacts become unverifiable (key lost = signature uncheckable)
- In a financial audit chain, losing key material invalidates the entire artifact history
- No key persistence, no backup, no HSM integration

**Attack scenario:**
Pod restart in Kubernetes triggers key regeneration. Old transaction signatures can no longer be verified against new keys. Audit chain is broken. Regulatory compliance fails.

**Verdict: Fundamentally unsuitable for a financial audit system.**

---

### 🔴 CRITICAL-4: 24-Hour Key Rotation is Impractical and Unnecessary

**What it is:**
```python
key_rotation_hours: float = 24.0  # generates new keys every 24 hours
```

**Why it's dangerous:**
- 24-hour rotation generates ~365 keys/year per tenant
- No documented reason for 24-hour vs industry standard 90-180 days
- Rotation requires re-keying; old key material must be retained for signature verification
- Creates massive key management complexity with no cryptographic benefit
- NIST SP 800-57 suggests major key changes yearly for symmetric keys; this is excessive for hybrid signatures

**Attack scenario:**
A compliance system that stores keys for audit must now store 365 keys per tenant per year. Key archival costs grow. Key disposal (destruction) must be tracked for regulatory compliance. Operational burden is massive.

**Verdict: Operation without justification. Industry standard is 90-180 days for signing keys.**

---

### 🔴 CRITICAL-5: JWT HS256 — Insufficient for Financial-Grade Auth

**What it is:**
```python
payload = pyjwt.decode(token, config.jwt_secret, algorithms=["HS256"], ...)
```

**Why it's dangerous:**
- HS256 is symmetric — the same secret used for signing is used for verification
- If the JWT secret leaks, attacker can forge any token for any tenant
- Financial-grade systems require RS256 or ES256 (asymmetric) so verification keys can be public
- No key rotation mechanism for JWT secrets
- `require: ["exp", "iss", "aud"]` is correct, but the algorithm allowlist contains only HS256

**Attack scenario:**
Internal engineer leaks JWT secret (logs, config file, etc.). Attacker forges admin tokens for any tenant. Full system compromise. No asymmetric cryptographic boundary to limit damage.

**Verdict: Should be ES256 at minimum. HS256 is acceptable only with additional compensating controls.**

---

## Secondary Issues

### 🟡 Security Issue: HybridMode Fail-Open on PQC Verification

The `verify()` method:
```python
classical_ok = True
pq_ok = True
# ... checks ...
return classical_ok and pq_ok
```

In HYBRID mode, if PQC verification is disabled (empty `pq_sig`), `pq_ok` remains True. But if classical verification fails while PQC is present, the overall check fails. This asymmetric handling is correct — but the comment in the code does not explain why.

### 🟡 Security Issue: No Timing-Safe Comparison for Artifact Hash

```python
if not self._hasher.verify_hash(data, signature.artifact_hash, self.hash_algorithm):
    return False
```

`QuantumResistantHasher.verify_hash` uses `hmac.compare_digest` — this is correct. Good.

### 🟡 Security Issue: KeyID is User-Controlled String

`sign(data, key_id="default")` — the key_id comes from caller. If an attacker can influence `key_id`, they could cause `CryptoOrchestrator` to generate new keys on every call (DoS via key generation) or store keys under attacker-chosen IDs.

---

## Top 5 Fixes (Priority Order)

1. **[CRITICAL]** Replace `SimulatedPQCBackend` with real `liboqs` Python bindings using native Dilithium (ML-DSA-65). This is the only way to claim "post-quantum". Simulation is legally and technically fraudulent for a financial system claiming quantum resistance.

2. **[CRITICAL]** Implement proper `verify()` in PQC backend — signature verification using the public key and message, not just length checks.

3. **[CRITICAL]** Replace `InMemoryKeyStore` with persistent key storage (HSM simulation via Python-keystore or Vault integration). Audit chain integrity requires verifiable signatures across transaction history.

4. **[CRITICAL]** Change JWT from HS256 to ES256 (ECDSA with P-256 or P-384). Keep HS256 only for internal service-to-service tokens where asymmetric is impractical.

5. **[HIGH]** Reduce key rotation to 90 days minimum. Document the rotation trigger conditions (time-based vs event-based vs compromise-based). Add a key archival policy for regulatory retention (7 years for financial audits).

---

## Test Coverage Assessment

16 tests pass on `test_pqc.py`. All tests validate the SimulatedPQCBackend. None of them catch CRITICAL-2 (the verification theater) because the mock passes the length check. Test coverage is structurally sound but fundamentally testing a fiction.

**Tests needed:**
- A real Dilithium signature verification (require liboqs installed, skip if not available)
- Key persistence tests (verify signatures before/after store/restart)
- Verification with wrong public key must actually fail
- HybridMode where one signature is invalid must fail the full verification

---

*Reviewer: Dr. Sarah Chen | Signature: SHA3-256(fingerprint)*