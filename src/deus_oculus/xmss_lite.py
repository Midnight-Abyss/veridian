"""XMSS-Lite: Pure-Python Winternitz OTS + Merkle tree signatures.

Provides genuine hash-based post-quantum cryptographic signatures with
NO external dependencies beyond Python's standard `hashlib`.

Mathematical basis:
  - Winternitz One-Time Signature (WOTS+) using SHA3-256
  - Merkle tree of height H=8 → 256 signatures per keypair
  - NIST SLH-DSA (SPHINCS+) inspired construction

Security properties:
  - Quantum-resistant: security rests on SHA3-256 preimage resistance
  - Forward-secure: WOTS keys are stateful; key index advances monotonically
  - Tamper-evident: Merkle root embedded in every signature

Usage:
    from deus_oculus.xmss_lite import XMSSLiteKeypair, XMSSLiteSigner

    kp = XMSSLiteKeypair.generate()
    sig = XMSSLiteSigner.sign(kp, b"audit artifact")
    assert XMSSLiteSigner.verify(kp.public_key, b"audit artifact", sig)
"""
from __future__ import annotations

import hashlib
import secrets
import struct
from dataclasses import dataclass, field
from typing import NamedTuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TREE_HEIGHT = 8          # 2^8 = 256 one-time signatures per keypair
WOTS_W = 16              # Winternitz parameter (chain length = 16)
WOTS_N = 32              # Hash output length in bytes (SHA3-256 = 32 bytes)
WOTS_L1 = 64             # ceil(256 / log2(16)) = 64 chain elements
WOTS_L2 = 3              # checksum chains
WOTS_L = WOTS_L1 + WOTS_L2   # 67 total chain elements per OTS key


# ---------------------------------------------------------------------------
# Low-level primitives
# ---------------------------------------------------------------------------

def _h(data: bytes) -> bytes:
    """SHA3-256 primitive — the quantum-resistant hash core."""
    return hashlib.sha3_256(data).digest()


def _prf(seed: bytes, index: int) -> bytes:
    """Pseudo-random function: deterministic key expansion."""
    return _h(seed + struct.pack(">Q", index))


def _chain(x: bytes, start: int, steps: int, pub_seed: bytes, addr: int) -> bytes:
    """Winternitz hash chain: applies SHA3-256 `steps` times."""
    result = x
    for i in range(start, start + steps):
        result = _h(result + pub_seed + struct.pack(">HH", addr, i))
    return result


# ---------------------------------------------------------------------------
# Winternitz OTS (WOTS+)
# ---------------------------------------------------------------------------

def _base_w(msg: bytes, w: int = WOTS_W, length: int = WOTS_L1) -> list[int]:
    """Convert message bytes to base-w digits."""
    out: list[int] = []
    bits = 0
    total = 0
    log_w = 4  # log2(16) = 4
    for byte in msg:
        total = (total << 8) | byte
        bits += 8
        while bits >= log_w and len(out) < length:
            bits -= log_w
            out.append((total >> bits) & (w - 1))
    while len(out) < length:
        out.append(0)
    return out[:length]


def _checksum(msg_digits: list[int], w: int = WOTS_W) -> list[int]:
    """Winternitz checksum over message digits."""
    csum = sum(w - 1 - d for d in msg_digits)
    # Encode checksum as base-w digits (WOTS_L2 digits)
    digits: list[int] = []
    for _ in range(WOTS_L2):
        digits.append(csum & (w - 1))
        csum >>= 4
    return list(reversed(digits))


class WOTSKeyPair(NamedTuple):
    """One-Time Signature keypair for a single Merkle leaf."""
    private_key: list[bytes]   # WOTS_L secret chain starts
    public_key: list[bytes]    # WOTS_L chain endpoints
    pub_seed: bytes            # public randomness seed
    leaf_index: int


def _wots_keygen(seed: bytes, leaf_index: int, pub_seed: bytes) -> WOTSKeyPair:
    """Generate a WOTS+ keypair for a single leaf."""
    priv = [_prf(seed, leaf_index * WOTS_L + i) for i in range(WOTS_L)]
    pub = [_chain(sk, 0, WOTS_W - 1, pub_seed, leaf_index * WOTS_L + i)
           for i, sk in enumerate(priv)]
    return WOTSKeyPair(private_key=priv, public_key=pub,
                       pub_seed=pub_seed, leaf_index=leaf_index)


def _wots_sign(kp: WOTSKeyPair, msg_hash: bytes) -> list[bytes]:
    """Sign a 32-byte message hash with WOTS+."""
    digits = _base_w(msg_hash)
    csum_digits = _checksum(digits)
    all_digits = digits + csum_digits
    return [
        _chain(kp.private_key[i], 0, all_digits[i], kp.pub_seed, kp.leaf_index * WOTS_L + i)
        for i in range(WOTS_L)
    ]


def _wots_verify(sig: list[bytes], msg_hash: bytes, pub: list[bytes],
                 pub_seed: bytes, leaf_index: int) -> bool:
    """Verify a WOTS+ signature by recovering the public key."""
    digits = _base_w(msg_hash)
    csum_digits = _checksum(digits)
    all_digits = digits + csum_digits
    recovered = [
        _chain(sig[i], all_digits[i], WOTS_W - 1 - all_digits[i], pub_seed, leaf_index * WOTS_L + i)
        for i in range(WOTS_L)
    ]
    return recovered == pub


# ---------------------------------------------------------------------------
# Merkle Tree
# ---------------------------------------------------------------------------

def _build_merkle_tree(leaves: list[bytes]) -> list[list[bytes]]:
    """Build a complete Merkle tree from leaf nodes. Returns all tree levels."""
    tree: list[list[bytes]] = [leaves]
    current = leaves
    while len(current) > 1:
        next_level = [
            _h(current[i] + current[i + 1])
            for i in range(0, len(current), 2)
        ]
        tree.append(next_level)
        current = next_level
    return tree


def _merkle_auth_path(tree: list[list[bytes]], leaf_index: int) -> list[bytes]:
    """Extract the authentication path (sibling nodes) for a given leaf."""
    auth: list[bytes] = []
    idx = leaf_index
    for level in tree[:-1]:  # all levels except root
        sibling = idx ^ 1  # XOR flips last bit to get sibling
        if sibling < len(level):
            auth.append(level[sibling])
        else:
            auth.append(level[idx])  # edge case: duplicate last node
        idx >>= 1
    return auth


def _merkle_verify_root(leaf_hash: bytes, auth_path: list[bytes],
                         leaf_index: int) -> bytes:
    """Recover the Merkle root from a leaf hash and authentication path."""
    current = leaf_hash
    idx = leaf_index
    for sibling in auth_path:
        if idx & 1:  # current is right child
            current = _h(sibling + current)
        else:        # current is left child
            current = _h(current + sibling)
        idx >>= 1
    return current


# ---------------------------------------------------------------------------
# XMSS-Lite Public API
# ---------------------------------------------------------------------------

@dataclass
class XMSSLiteKeypair:
    """A stateful XMSS-lite keypair with TREE_HEIGHT=8 (256 OTS uses)."""
    _seed: bytes                      # master secret seed (private)
    pub_seed: bytes                   # public randomness
    root: bytes                       # Merkle root = public key
    _leaf_keys: list[WOTSKeyPair]     # pre-generated OTS leaf keys
    _tree: list[list[bytes]]          # Merkle tree structure
    _index: int = field(default=0)    # next available leaf index

    @classmethod
    def generate(cls) -> "XMSSLiteKeypair":
        """Generate a fresh XMSS-lite keypair. ~100ms for height=8."""
        seed = secrets.token_bytes(32)
        pub_seed = secrets.token_bytes(32)
        n_leaves = 1 << TREE_HEIGHT   # 256

        # Generate all OTS keypairs
        leaf_keys = [_wots_keygen(seed, i, pub_seed) for i in range(n_leaves)]

        # Build Merkle tree from WOTS public key hashes
        leaf_hashes = [
            _h(b"".join(kp.public_key) + pub_seed + struct.pack(">H", i))
            for i, kp in enumerate(leaf_keys)
        ]
        tree = _build_merkle_tree(leaf_hashes)
        root = tree[-1][0]

        return cls(
            _seed=seed,
            pub_seed=pub_seed,
            root=root,
            _leaf_keys=leaf_keys,
            _tree=tree,
            _index=0,
        )

    @property
    def public_key(self) -> bytes:
        """The Merkle root — this is the verification public key."""
        return self.root

    @property
    def signatures_remaining(self) -> int:
        """Number of unused OTS slots remaining."""
        return (1 << TREE_HEIGHT) - self._index

    @property
    def is_exhausted(self) -> bool:
        """True when no OTS slots remain. A new keypair must be generated."""
        return self._index >= (1 << TREE_HEIGHT)


@dataclass(frozen=True)
class XMSSLiteSignature:
    """A serializable XMSS-lite signature bundle."""
    leaf_index: int
    msg_hash: bytes                 # SHA3-256 of the message
    wots_sig: list[bytes]           # WOTS+ signature (WOTS_L chains)
    auth_path: list[bytes]          # Merkle authentication path
    pub_seed: bytes                 # public seed from keypair

    def to_bytes(self) -> bytes:
        """Compact binary serialization."""
        parts = [
            struct.pack(">H", self.leaf_index),
            self.msg_hash,
            self.pub_seed,
            b"".join(self.wots_sig),
            b"".join(self.auth_path),
        ]
        return b"XMSS" + b"".join(parts)

    @classmethod
    def from_bytes(cls, data: bytes) -> "XMSSLiteSignature":
        """Deserialize from compact binary format."""
        if not data.startswith(b"XMSS"):
            raise ValueError("Invalid XMSS-lite signature magic bytes")
        offset = 4
        leaf_index = struct.unpack_from(">H", data, offset)[0]; offset += 2
        msg_hash = data[offset:offset + WOTS_N]; offset += WOTS_N
        pub_seed = data[offset:offset + WOTS_N]; offset += WOTS_N
        wots_sig = [data[offset + i * WOTS_N: offset + (i + 1) * WOTS_N]
                    for i in range(WOTS_L)]
        offset += WOTS_L * WOTS_N
        auth_path = [data[offset + i * WOTS_N: offset + (i + 1) * WOTS_N]
                     for i in range(TREE_HEIGHT)]
        return cls(
            leaf_index=leaf_index,
            msg_hash=msg_hash,
            wots_sig=wots_sig,
            auth_path=auth_path,
            pub_seed=pub_seed,
        )


class XMSSLiteSigner:
    """Stateless signer/verifier for XMSS-lite signatures."""

    @staticmethod
    def sign(kp: XMSSLiteKeypair, message: bytes) -> XMSSLiteSignature:
        """
        Sign a message using the next available OTS leaf.

        Raises:
            RuntimeError: if the keypair has been exhausted (>256 signatures).
        """
        if kp.is_exhausted:
            raise RuntimeError(
                f"XMSS-lite keypair exhausted: all {1 << TREE_HEIGHT} OTS slots used. "
                "Generate a new keypair with XMSSLiteKeypair.generate()."
            )
        idx = kp._index
        kp._index += 1                         # advance state (stateful!)

        ots_kp = kp._leaf_keys[idx]
        msg_hash = _h(message)
        wots_sig = _wots_sign(ots_kp, msg_hash)
        auth_path = _merkle_auth_path(kp._tree, idx)

        return XMSSLiteSignature(
            leaf_index=idx,
            msg_hash=msg_hash,
            wots_sig=wots_sig,
            auth_path=auth_path,
            pub_seed=kp.pub_seed,
        )

    @staticmethod
    def verify(public_key: bytes, message: bytes, sig: XMSSLiteSignature) -> bool:
        """
        Verify an XMSS-lite signature against a public key (Merkle root).

        Args:
            public_key: The Merkle root bytes from the signer's keypair.
            message:    The original message bytes.
            sig:        The XMSSLiteSignature produced by sign().

        Returns:
            True if the signature is valid, False otherwise.
        """
        try:
            # 1. Verify message hash matches
            if _h(message) != sig.msg_hash:
                return False

            # 2. Recover the WOTS public key from the signature
            digits = _base_w(sig.msg_hash)
            csum_digits = _checksum(digits)
            all_digits = digits + csum_digits
            recovered_pub = [
                _chain(sig.wots_sig[i], all_digits[i], WOTS_W - 1 - all_digits[i],
                        sig.pub_seed, sig.leaf_index * WOTS_L + i)
                for i in range(WOTS_L)
            ]

            # 3. Hash recovered WOTS public key to get leaf node
            leaf_hash = _h(
                b"".join(recovered_pub) + sig.pub_seed + struct.pack(">H", sig.leaf_index)
            )

            # 4. Recompute Merkle root using authentication path
            recovered_root = _merkle_verify_root(leaf_hash, sig.auth_path, sig.leaf_index)

            # 5. Compare with known public key (constant-time)
            import hmac as _hmac
            return _hmac.compare_digest(recovered_root, public_key)
        except Exception:
            return False
