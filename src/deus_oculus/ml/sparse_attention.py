"""
Sub-quadratic Sparse Attention for Fraud Sequence Modeling.

Three attention mechanisms, all O(n) or O(n·w) — never O(n²):

1. SlidingWindowAttention  — O(n·w)  — local context via strided windows
2. LinearAttention          — O(n·d)  — global context via kernel approximation
3. HybridSparseAttention    — O(n·w + n·d) — combines both with learned gate

Mathematical basis:
  Standard attention:  Attn(Q,K,V) = softmax(QK^T/√d)·V   →  O(n²d)

  Sliding window:      each token i attends only to [i-w, i+w]  →  O(n·w·d)

  Linear attention:    replace softmax(QK^T)·V with φ(Q)·(φ(K)^T·V)
                       via associativity:  φ(Q)·Z  where Z = φ(K)^T·V
                       Z computed once for all queries → O(n·d²)  not O(n²)
                       Kernel: φ(x) = elu(x)+1  (Katharopoulos et al. 2020)

  Global tokens:       [FRAUD_CLS] attends to ALL positions (full attention)
                       but only 1 global token → O(n) extra cost

References:
  - Longformer (Beltagy 2020): sliding window + global tokens
  - Linear Transformer (Katharopoulos 2020): kernel approximation
  - BigBird (Zaheer 2020): random + window + global blocks
"""
from __future__ import annotations

import math
from typing import Optional, cast

import torch
import torch.nn as nn
import torch.nn.functional as F


# ---------------------------------------------------------------------------
# 1. Sliding Window Attention — O(n·w)
# ---------------------------------------------------------------------------

class SlidingWindowAttention(nn.Module):
    """
    Each token attends to w tokens left, w tokens right, and itself.
    Complexity: O(n · (2w+1) · d) — linear in sequence length.

    Implemented via unfold (strided convolution trick) — pure PyTorch,
    no CUDA kernel required.
    """

    def __init__(self, d_model: int, n_heads: int, window: int = 4, dropout: float = 0.1):
        super().__init__()
        assert d_model % n_heads == 0
        self.d_model  = d_model
        self.n_heads  = n_heads
        self.d_head   = d_model // n_heads
        self.window   = window
        self.scale    = math.sqrt(self.d_head)

        self.q_proj = nn.Linear(d_model, d_model, bias=False)
        self.k_proj = nn.Linear(d_model, d_model, bias=False)
        self.v_proj = nn.Linear(d_model, d_model, bias=False)
        self.out    = nn.Linear(d_model, d_model, bias=False)
        self.drop   = nn.Dropout(dropout)

        # Relative position bias (per head, per window position)
        self.rel_pos_bias = nn.Parameter(
            torch.zeros(n_heads, 2 * window + 1)
        )

    def _pad_and_unfold(self, x: torch.Tensor) -> torch.Tensor:
        """Unfold sequence into overlapping windows. Returns (B, H, n, 2w+1, d_head)."""
        B, H, n, d = x.shape
        w = self.window
        # Pad sequence edges with zeros
        x_pad = F.pad(x, (0, 0, w, w))        # (B, H, n+2w, d)
        # Unfold: extract sliding window for each position
        x_unf = x_pad.unfold(2, 2*w+1, 1)    # (B, H, n, d, 2w+1)
        return x_unf.permute(0, 1, 2, 4, 3)   # (B, H, n, 2w+1, d)

    def forward(
        self,
        x: torch.Tensor,
        mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Args:
            x:    (B, n, d_model)
            mask: (B, n) bool — True where padding

        Returns: (B, n, d_model)
        """
        B, n, _ = x.shape
        H, dh, w = self.n_heads, self.d_head, self.window

        def _proj_reshape(proj: nn.Linear, t: torch.Tensor) -> torch.Tensor:
            return cast(torch.Tensor, proj(t).view(B, n, H, dh).permute(0, 2, 1, 3))

        Q = _proj_reshape(self.q_proj, x)
        K = _proj_reshape(self.k_proj, x)
        V = _proj_reshape(self.v_proj, x)

        K_win = self._pad_and_unfold(K)
        V_win = self._pad_and_unfold(V)

        scores = torch.matmul(
            Q.unsqueeze(-2), K_win.transpose(-1, -2)
        ).squeeze(-2) / self.scale

        scores = scores + self.rel_pos_bias.unsqueeze(0).unsqueeze(2)

        if mask is not None:
            mask_win = F.pad(mask.float(), (w, w), value=1.0)
            mask_win = mask_win.unfold(1, 2*w+1, 1)
            mask_win = mask_win.unsqueeze(1)
            scores = scores.masked_fill(mask_win.bool(), float("-inf"))

        attn = F.softmax(scores, dim=-1)
        attn = self.drop(attn)

        out = torch.matmul(attn.unsqueeze(-2), V_win).squeeze(-2)
        out = out.permute(0, 2, 1, 3).reshape(B, n, self.d_model)
        return cast(torch.Tensor, self.out(out))


# ---------------------------------------------------------------------------
# 2. Linear Attention — O(n·d) via ELU kernel
# ---------------------------------------------------------------------------

class LinearAttention(nn.Module):
    """
    Kernel-based linear attention (Katharopoulos et al. 2020).

    Replaces softmax(QK^T)·V with φ(Q)·(φ(K)^T·V).
    Since matrix multiplication is associative:
        (φ(Q) · φ(K)^T) · V  =  φ(Q) · (φ(K)^T · V)
    The inner term φ(K)^T·V is (d×d), computed once → O(n·d²) total.

    Kernel: φ(x) = elu(x) + 1  (positive, smooth, efficient)
    """

    def __init__(self, d_model: int, n_heads: int, dropout: float = 0.1, eps: float = 1e-6):
        super().__init__()
        assert d_model % n_heads == 0
        self.d_model = d_model
        self.n_heads = n_heads
        self.d_head  = d_model // n_heads
        self.eps     = eps

        self.q_proj = nn.Linear(d_model, d_model, bias=False)
        self.k_proj = nn.Linear(d_model, d_model, bias=False)
        self.v_proj = nn.Linear(d_model, d_model, bias=False)
        self.out    = nn.Linear(d_model, d_model, bias=False)
        self.drop   = nn.Dropout(dropout)

    @staticmethod
    def _kernel(x: torch.Tensor) -> torch.Tensor:
        """ELU+1 feature map — positive and expressive."""
        return F.elu(x) + 1.0

    def forward(self, x: torch.Tensor, mask: Optional[torch.Tensor] = None) -> torch.Tensor:
        B, n, _ = x.shape
        H, dh = self.n_heads, self.d_head

        def _proj(proj: nn.Linear, t: torch.Tensor) -> torch.Tensor:
            return cast(torch.Tensor, proj(t).view(B, n, H, dh).permute(0, 2, 1, 3))

        Q = self._kernel(_proj(self.q_proj, x))
        K = self._kernel(_proj(self.k_proj, x))
        V = _proj(self.v_proj, x)

        if mask is not None:
            pad_mask = (~mask).float().unsqueeze(1).unsqueeze(-1)
            K = K * pad_mask
            V = V * pad_mask

        KV    = torch.einsum("bhnk,bhnv->bhkv", K, V)
        K_sum = K.sum(dim=2)
        num   = torch.einsum("bhnk,bhkv->bhnv", Q, KV)
        den   = (Q * K_sum.unsqueeze(2)).sum(dim=-1, keepdim=True) + self.eps

        out = (num / den).permute(0, 2, 1, 3).reshape(B, n, self.d_model)
        return cast(torch.Tensor, self.out(self.drop(out)))


# ---------------------------------------------------------------------------
# 3. Hybrid Sparse Attention — learned gate between local and global
# ---------------------------------------------------------------------------

class HybridSparseAttention(nn.Module):
    """
    Combines SlidingWindowAttention (local) and LinearAttention (global)
    with a learned scalar gate α per head:

        output = α · local_attn + (1-α) · global_attn

    Total complexity: O(n·w·d + n·d²) = O(n) for fixed w and d.
    """

    def __init__(
        self,
        d_model: int,
        n_heads: int,
        window: int = 4,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.local_attn  = SlidingWindowAttention(d_model, n_heads, window, dropout)
        self.global_attn = LinearAttention(d_model, n_heads, dropout)
        # Per-head gate — initialized to 0.5 (balanced blend)
        self.gate = nn.Parameter(torch.full((1, 1, d_model), 0.5))
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor, mask: Optional[torch.Tensor] = None) -> torch.Tensor:
        local   = self.local_attn(x, mask)
        global_ = self.global_attn(x, mask)
        α = torch.sigmoid(self.gate)
        return cast(torch.Tensor, self.norm(α * local + (1 - α) * global_))
