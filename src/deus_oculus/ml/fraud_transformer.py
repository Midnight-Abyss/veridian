"""
FraudFormer: Sparse Attention Transformer for Fraud Sequence Detection.

Architecture:
  Input: sequence of N transactions, each encoded as 7 fraud features
         projected to d_model via a learned embedding

  Blocks: L × TransformerBlock(HybridSparseAttention + FFN + LayerNorm)

  Head:   Binary classifier — P(sequence contains fraud)
          + Token-level scoring — P(transaction_i is fraud)

Design choices:
  - Sub-quadratic attention throughout (no O(n²) ops)
  - Pre-LayerNorm (more stable training than post-LN)
  - SwiGLU FFN (matches LLaMA/PaLM performance on tabular sequences)
  - Rotary Position Embedding (RoPE) — no learned position table
  - Label smoothing for calibrated probabilities
"""
from __future__ import annotations

import math
from typing import Optional, cast

import torch
import torch.nn as nn
import torch.nn.functional as F

from .sparse_attention import HybridSparseAttention


# ---------------------------------------------------------------------------
# Rotary Position Embedding (RoPE)
# ---------------------------------------------------------------------------

def _precompute_rope(seq_len: int, d_head: int, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    """Precompute sin/cos for RoPE. Returns (cos, sin) each (seq_len, d_head)."""
    theta = 1.0 / (10000 ** (torch.arange(0, d_head, 2, device=device).float() / d_head))
    pos   = torch.arange(seq_len, device=device).float()
    freqs = torch.outer(pos, theta)                  # (seq_len, d_head//2)
    cos   = torch.cat([freqs.cos(), freqs.cos()], dim=-1)  # (seq_len, d_head)
    sin   = torch.cat([freqs.sin(), freqs.sin()], dim=-1)
    return cos, sin


def _apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    """Apply rotary embedding to query/key tensors. x: (B, H, n, d_head)."""
    d = x.shape[-1]
    x1 = x[..., :d//2]
    x2 = x[..., d//2:]
    rotated = torch.cat([-x2, x1], dim=-1)
    return x * cos.unsqueeze(0).unsqueeze(0) + rotated * sin.unsqueeze(0).unsqueeze(0)


# ---------------------------------------------------------------------------
# SwiGLU Feed-Forward Network
# ---------------------------------------------------------------------------

class SwiGLUFFN(nn.Module):
    """
    SwiGLU activation: FFN(x) = (Wx ⊙ σ(Vx)) · W2
    Used in LLaMA, PaLM — outperforms GELU FFN on sequence tasks.
    """
    def __init__(self, d_model: int, d_ff: int, dropout: float = 0.1):
        super().__init__()
        self.gate  = nn.Linear(d_model, d_ff, bias=False)
        self.value = nn.Linear(d_model, d_ff, bias=False)
        self.proj  = nn.Linear(d_ff, d_model, bias=False)
        self.drop  = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return cast(torch.Tensor, self.proj(self.drop(F.silu(self.gate(x)) * self.value(x))))


# ---------------------------------------------------------------------------
# Transformer Block (Pre-LN)
# ---------------------------------------------------------------------------

class FraudTransformerBlock(nn.Module):
    """Pre-LayerNorm transformer block with hybrid sparse attention + SwiGLU."""

    def __init__(
        self,
        d_model: int,
        n_heads: int,
        d_ff: int,
        window: int = 4,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.norm1 = nn.LayerNorm(d_model)
        self.attn  = HybridSparseAttention(d_model, n_heads, window, dropout)
        self.norm2 = nn.LayerNorm(d_model)
        self.ffn   = SwiGLUFFN(d_model, d_ff, dropout)
        self.drop  = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor, mask: Optional[torch.Tensor] = None) -> torch.Tensor:
        # Pre-LN residual: attention
        x = x + self.drop(self.attn(self.norm1(x), mask))
        # Pre-LN residual: FFN
        x = x + self.drop(self.ffn(self.norm2(x)))
        return x


# ---------------------------------------------------------------------------
# Feature Tokenizer (tabular → token sequence)
# ---------------------------------------------------------------------------

class FraudFeatureTokenizer(nn.Module):
    """
    Converts 7-feature transaction vectors into d_model embeddings.

    Each feature gets its own linear projection + shared LayerNorm.
    This is the tabular equivalent of per-token embedding — better than
    concatenating all features into one vector (Gorishniy et al. 2021).
    """

    FEATURE_NAMES = (
        "deterministic_score", "typology_count", "rule_signal_count",
        "triggered_rule_count", "max_typology_score", "avg_typology_score",
        "triggered_ratio",
    )
    N_FEATURES = len(FEATURE_NAMES)

    def __init__(self, d_model: int):
        super().__init__()
        # One embedding per feature (scalar → d_model)
        self.embeddings = nn.ModuleList([
            nn.Linear(1, d_model, bias=True) for _ in range(self.N_FEATURES)
        ])
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        x: (B, n_transactions, N_FEATURES)
        Returns: (B, n_transactions, d_model)
        """
        parts = [
            self.embeddings[i](x[..., i:i+1])   # (B, n, d_model)
            for i in range(self.N_FEATURES)
        ]
        # Sum all feature embeddings → one token per transaction
        return cast(torch.Tensor, self.norm(torch.stack(parts, dim=-1).sum(dim=-1)))


# ---------------------------------------------------------------------------
# FraudFormer — Full Model
# ---------------------------------------------------------------------------

class FraudFormer(nn.Module):
    """
    Sparse Attention Transformer for fraud sequence detection.

    Input:  Sequence of transaction feature vectors (B, n, 7)
    Output: sequence_logit (B,)   — P(sequence contains fraud)
            token_logits   (B, n) — P(transaction_i is fraud)

    Architecture summary:
      Tokenizer → L × Block(HybridSparseAttention + SwiGLUFFN) → CLS head + token head

    Complexity: O(n · (w·d + d²)) per layer — sub-quadratic in n.
    """

    def __init__(
        self,
        d_model: int    = 64,
        n_heads: int    = 4,
        n_layers: int   = 4,
        d_ff: int       = 256,
        window: int     = 4,
        dropout: float  = 0.1,
        max_seq_len: int = 32,
    ):
        super().__init__()
        self.d_model     = d_model
        self.n_heads     = n_heads
        self.n_layers    = n_layers
        self.max_seq_len = max_seq_len

        # [FRAUD_CLS] global token — prepended to every sequence
        self.cls_token = nn.Parameter(torch.randn(1, 1, d_model) * 0.02)

        # Feature tokenizer
        self.tokenizer = FraudFeatureTokenizer(d_model)

        # Dropout on embeddings
        self.emb_drop = nn.Dropout(dropout)

        # Transformer blocks
        self.blocks = nn.ModuleList([
            FraudTransformerBlock(d_model, n_heads, d_ff, window, dropout)
            for _ in range(n_layers)
        ])

        # Final LN
        self.norm = nn.LayerNorm(d_model)

        # Sequence-level fraud head (CLS token → binary)
        self.seq_head = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.SiLU(),
            nn.Dropout(dropout),
            nn.Linear(d_model // 2, 1),
        )

        # Token-level fraud head (each position → binary)
        self.token_head = nn.Linear(d_model, 1)

        self._init_weights()

    def _init_weights(self) -> None:
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.xavier_uniform_(m.weight, gain=0.5)
                if m.bias is not None:
                    nn.init.zeros_(m.bias)
            elif isinstance(m, nn.LayerNorm):
                nn.init.ones_(m.weight)
                nn.init.zeros_(m.bias)

    def forward(
        self,
        features: torch.Tensor,
        mask: Optional[torch.Tensor] = None,
    ) -> dict[str, torch.Tensor]:
        """
        Args:
            features: (B, n, 7) — transaction feature sequences
            mask:     (B, n)    — True where padding (optional)

        Returns dict with keys:
            sequence_logit: (B,)   — raw logit for sequence-level fraud
            token_logits:   (B, n) — raw logits for per-transaction fraud
            sequence_prob:  (B,)   — sigmoid(sequence_logit)
            token_probs:    (B, n) — sigmoid(token_logits)
        """
        B, n, _ = features.shape

        # Tokenize features → (B, n, d_model)
        tok = self.emb_drop(self.tokenizer(features))

        # Prepend [FRAUD_CLS] global token → (B, n+1, d_model)
        cls = self.cls_token.expand(B, -1, -1)
        x   = torch.cat([cls, tok], dim=1)

        # Extend mask for CLS token (never masked)
        if mask is not None:
            cls_mask = torch.zeros(B, 1, dtype=torch.bool, device=mask.device)
            mask_ext = torch.cat([cls_mask, mask], dim=1)
        else:
            mask_ext = None

        # Transformer blocks
        for block in self.blocks:
            x = block(x, mask_ext)

        x = self.norm(x)

        # Extract CLS and token representations
        cls_out   = x[:, 0, :]    # (B, d_model)
        token_out = x[:, 1:, :]   # (B, n, d_model)

        seq_logit   = self.seq_head(cls_out).squeeze(-1)        # (B,)
        token_logit = self.token_head(token_out).squeeze(-1)    # (B, n)

        return {
            "sequence_logit": seq_logit,
            "token_logits":   token_logit,
            "sequence_prob":  torch.sigmoid(seq_logit),
            "token_probs":    torch.sigmoid(token_logit),
        }

    @property
    def n_params(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)

    def complexity_report(self, seq_len: int) -> str:
        # Safely access window size through isinstance check to satisfy type checker
        w: int = 4
        if self.blocks:
            first_block = self.blocks[0]
            if isinstance(first_block, FraudTransformerBlock):
                w = first_block.attn.local_attn.window
        d = self.d_model
        sw_ops  = seq_len * (2 * w + 1) * d
        lin_ops = seq_len * d * d
        std_ops = seq_len * seq_len * d
        return (
            f"FraudFormer complexity @ n={seq_len}:\n"
            f"  SlidingWindow: O(n·(2w+1)·d) = {sw_ops:,} ops\n"
            f"  LinearAttn:    O(n·d²)         = {lin_ops:,} ops\n"
            f"  Standard attn: O(n²·d)         = {std_ops:,} ops  ← avoided\n"
            f"  Speedup ratio: {std_ops / (sw_ops + lin_ops):.1f}× at n={seq_len}\n"
            f"  Parameters: {self.n_params:,}"
        )
