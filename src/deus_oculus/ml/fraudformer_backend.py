"""
FraudFormerBackend — integrates GPU-trained sparse attention transformer
into the AIAdvisoryService scoring pipeline.

Loads fraudformer_best.pt (Colab T4 trained, d=128, 6 layers, AUC=1.0)
and exposes it as a ModelBackend compatible with ONNXModelBackend interface.

Architecture matches the Colab notebook exactly (abbreviated layer names):
  emb / enorm / cls / blocks / norm / seq_head / tok_head
  Each block: n1 / a (Hybrid) / n2 / ff (SwiGLU)
  Hybrid attention: local (SlidingWindow) + global_ (LinearAttn) + gate + norm
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, cast

import torch
import torch.nn as nn
import torch.nn.functional as F

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CKPT = ROOT / "models" / "fraudformer_best.pt"

FEATURE_NAMES = (
    "deterministic_score",
    "typology_count",
    "rule_signal_count",
    "triggered_rule_count",
    "max_typology_score",
    "avg_typology_score",
    "triggered_ratio",
)
N_FEAT = len(FEATURE_NAMES)


# ---------------------------------------------------------------------------
# Colab-compatible architecture (matches fraudformer_best.pt state_dict keys)
# ---------------------------------------------------------------------------


class _SlidingWindow(nn.Module):
    """O(n·w) local sparse attention — matches Colab `local` submodule."""

    def __init__(self, d: int, h: int, w: int) -> None:
        super().__init__()
        self._d, self._h, self._w = d, h, w
        self.dh = d // h
        self.sc = math.sqrt(self.dh)
        self.q = nn.Linear(d, d, bias=False)
        self.k = nn.Linear(d, d, bias=False)
        self.v = nn.Linear(d, d, bias=False)
        self.out = nn.Linear(d, d, bias=False)
        self.rel_bias = nn.Parameter(torch.zeros(h, 2 * w + 1))

    def _unf(self, x: torch.Tensor) -> torch.Tensor:
        w_val = self._w
        xp = F.pad(x, (0, 0, w_val, w_val))
        return cast("torch.Tensor", xp.unfold(2, 2 * w_val + 1, 1).permute(0, 1, 2, 4, 3))

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        d_val, h_val = self._d, self._h
        B, n, _ = x.shape

        def _p(lin: nn.Linear, t: torch.Tensor) -> torch.Tensor:
            return cast("torch.Tensor", lin(t).view(B, n, h_val, self.dh).permute(0, 2, 1, 3))

        Q, K, V = _p(self.q, x), _p(self.k, x), _p(self.v, x)
        Kw, Vw = self._unf(K), self._unf(V)
        sc = torch.matmul(Q.unsqueeze(-2), Kw.transpose(-1, -2)).squeeze(-2) / self.sc
        sc = sc + self.rel_bias.unsqueeze(0).unsqueeze(2)
        a = F.softmax(sc, dim=-1)
        o = torch.matmul(a.unsqueeze(-2), Vw).squeeze(-2)
        return cast("torch.Tensor", self.out(o.permute(0, 2, 1, 3).reshape(B, n, d_val)))


class _LinearAttn(nn.Module):
    """O(n·d) global linear attention via ELU kernel — matches Colab `global_` submodule."""

    def __init__(self, d: int, h: int) -> None:
        super().__init__()
        self._d, self._h = d, h
        self.dh = d // h
        self.eps = 1e-6
        self.q = nn.Linear(d, d, bias=False)
        self.k = nn.Linear(d, d, bias=False)
        self.v = nn.Linear(d, d, bias=False)
        self.out = nn.Linear(d, d, bias=False)

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        d_val, h_val = self._d, self._h
        B, n, _ = x.shape

        def _p(lin: nn.Linear, t: torch.Tensor) -> torch.Tensor:
            return cast("torch.Tensor", (F.elu(lin(t)) + 1.0).view(B, n, h_val, self.dh).permute(0, 2, 1, 3))

        def _pv(lin: nn.Linear, t: torch.Tensor) -> torch.Tensor:
            return cast("torch.Tensor", lin(t).view(B, n, h_val, self.dh).permute(0, 2, 1, 3))

        Q, K, V = _p(self.q, x), _p(self.k, x), _pv(self.v, x)
        KV = torch.einsum("bhnk,bhnv->bhkv", K, V)
        Ks = K.sum(dim=2)
        num = torch.einsum("bhnk,bhkv->bhnv", Q, KV)
        den = (Q * Ks.unsqueeze(2)).sum(dim=-1, keepdim=True) + self.eps
        return cast("torch.Tensor", self.out((num / den).permute(0, 2, 1, 3).reshape(B, n, d_val)))


class _HybridAttn(nn.Module):
    """Gated local+global attention — matches Colab `a` submodule."""

    def __init__(self, d: int, h: int, w: int) -> None:
        super().__init__()
        self.local = _SlidingWindow(d, h, w)
        self.global_ = _LinearAttn(d, h)
        self.gate = nn.Parameter(torch.full((1, 1, d), 0.5))
        self.norm = nn.LayerNorm(d)

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        a = torch.sigmoid(self.gate)
        return cast("torch.Tensor", self.norm(a * self.local(x, mask) + (1 - a) * self.global_(x, mask)))


class _SwiGLU(nn.Module):
    """SwiGLU FFN — matches Colab `ff` submodule (keys: ff.g / ff.v / ff.o)."""

    def __init__(self, d: int, dff: int) -> None:
        super().__init__()
        self.g = nn.Linear(d, dff, bias=False)
        self.v = nn.Linear(d, dff, bias=False)
        self.o = nn.Linear(dff, d, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return cast("torch.Tensor", self.o(F.silu(self.g(x)) * self.v(x)))


class _ColabBlock(nn.Module):
    """Transformer block — matches Colab state_dict keys: n1/a/n2/ff."""

    def __init__(self, d: int, h: int, dff: int, w: int) -> None:
        super().__init__()
        self.n1 = nn.LayerNorm(d)
        self.a = _HybridAttn(d, h, w)
        self.n2 = nn.LayerNorm(d)
        self.ff = _SwiGLU(d, dff)

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
        x = x + self.a(self.n1(x), mask)
        x = x + self.ff(self.n2(x))
        return x


class _ColabFraudFormer(nn.Module):
    """
    Exact replica of the Colab notebook's FraudFormer class.

    State-dict keys match the Colab checkpoint (abbreviated names):
      cls / emb.* / enorm / blocks.*.{n1,a,n2,ff} / norm / seq_head / tok_head
    """

    def __init__(self, d: int, h: int, L: int, dff: int, w: int) -> None:
        super().__init__()
        self.cls = nn.Parameter(torch.randn(1, 1, d) * 0.02)
        self.emb = nn.ModuleList([nn.Linear(1, d) for _ in range(N_FEAT)])
        self.enorm = nn.LayerNorm(d)
        self.blocks = nn.ModuleList([_ColabBlock(d, h, dff, w) for _ in range(L)])
        self.norm = nn.LayerNorm(d)
        self.seq_head = nn.Sequential(nn.Linear(d, d // 2), nn.SiLU(), nn.Linear(d // 2, 1))
        self.tok_head = nn.Linear(d, 1)

    def forward(self, x: torch.Tensor, mask: torch.Tensor | None = None) -> dict[str, torch.Tensor]:
        B, _n, _ = x.shape
        tok_parts: list[torch.Tensor] = [self.emb[i](x[..., i : i + 1]) for i in range(N_FEAT)]
        tok = self.enorm(torch.stack(tok_parts, dim=0).sum(dim=0))
        cls = self.cls.expand(B, -1, -1)
        hx = torch.cat([cls, tok], dim=1)
        for blk in self.blocks:
            hx = blk(hx, mask)
        hx = self.norm(hx)
        sl = self.seq_head(hx[:, 0]).squeeze(-1)
        tl = self.tok_head(hx[:, 1:]).squeeze(-1)
        return {"seq_prob": torch.sigmoid(sl), "tok_probs": torch.sigmoid(tl)}

    @property
    def n_params(self) -> int:
        return sum(p.numel() for p in self.parameters())


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------


class FraudFormerBackend:
    """
    Sparse attention transformer backend for AIAdvisoryService.

    Loads the Colab T4-trained checkpoint (1.98M params, AUC=1.0)
    and scores individual transactions. Used as 40% weight in the
    ONNX+FraudFormer ensemble.
    """

    MODEL_VERSION = "fraudformer-v0.7.0-colab-t4"

    def __init__(self, ckpt_path: Path | None = None) -> None:
        self._loaded: bool = False
        self._model: Any = None
        self._cfg: dict = {}
        self._auc: float = 0.0
        self._epoch: int = 0
        self._ckpt_path = Path(ckpt_path) if ckpt_path else DEFAULT_CKPT
        self._try_load()

    def _try_load(self) -> None:
        try:
            if not self._ckpt_path.exists():
                log.warning("fraudformer_ckpt_not_found", extra={"path": str(self._ckpt_path)})
                return

            ckpt = torch.load(str(self._ckpt_path), map_location="cpu", weights_only=False)  # nosec B614 — checkpoint contains cfg dict (non-tensor), weights_only unsupported for mixed payloads
            cfg = ckpt.get("cfg", {"d": 128, "h": 8, "L": 6, "dff": 512, "w": 8})
            self._cfg = cfg

            model = _ColabFraudFormer(d=cfg["d"], h=cfg["h"], L=cfg["L"], dff=cfg["dff"], w=cfg["w"])
            result = model.load_state_dict(ckpt["state"], strict=False)
            n_matched = len(ckpt["state"]) - len(result.unexpected_keys)
            log.info(
                "fraudformer_weights_loaded",
                extra={
                    "matched": n_matched,
                    "total": len(ckpt["state"]),
                    "missing": len(result.missing_keys),
                    "unexpected": len(result.unexpected_keys),
                },
            )
            model.eval()

            self._model = model
            self._loaded = True
            self._auc = float(ckpt.get("auc", 0.0))
            self._epoch = int(ckpt.get("epoch", 0))

            log.info(
                "fraudformer_loaded",
                extra={
                    "path": self._ckpt_path.name,
                    "params": model.n_params,
                    "val_auc": self._auc,
                    "epoch": self._epoch,
                    "config": cfg,
                    "attention": "HybridSparse(SlidingWindow+Linear)",
                    "complexity": "O(n*w*d + n*d^2)",
                },
            )
        except Exception as exc:
            log.warning("fraudformer_load_failed", extra={"error": str(exc)})
            self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def predict(self, features: dict[str, float]) -> tuple[float, list[str]]:
        """Score a single transaction. Returns (risk_score, reasons)."""
        if not self._loaded or self._model is None:
            return 0.0, []

        try:
            vec = [features.get(k, 0.0) for k in FEATURE_NAMES]
            x = torch.tensor([vec], dtype=torch.float32).unsqueeze(0)  # (1, 1, 7)

            with torch.no_grad():
                out = self._model(x)

            score = float(out["seq_prob"].item())
            tok_raw = out["tok_probs"].flatten()
            tok_p = float(tok_raw[0].item()) if tok_raw.numel() > 0 else 0.0

            reasons: list[str] = []
            if score > 0.5:
                reasons.append(
                    f"FraudFormer (d={self._cfg.get('d', 128)}, L={self._cfg.get('L', 6)} layers, sparse-attn) flags P(fraud)={score:.3f}"
                )
            if tok_p > 0.4:
                reasons.append(f"Token-level fraud signal: P(txn)={tok_p:.3f}")

            return score, reasons

        except Exception as exc:
            log.error("fraudformer_predict_error", extra={"error": str(exc)})
            return 0.0, []

    @property
    def model_version(self) -> str:
        return self.MODEL_VERSION

    @property
    def is_production_ml(self) -> bool:
        return self._loaded
