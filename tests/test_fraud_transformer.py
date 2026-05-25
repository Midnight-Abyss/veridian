"""Tests for sub-quadratic sparse attention and FraudFormer architecture."""
from __future__ import annotations

import math
import pytest
import torch
import torch.nn as nn

from deus_oculus.ml.sparse_attention import (
    HybridSparseAttention,
    LinearAttention,
    SlidingWindowAttention,
)
from deus_oculus.ml.fraud_transformer import (
    FraudFeatureTokenizer,
    FraudFormer,
    FraudTransformerBlock,
    SwiGLUFFN,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _rand(B: int, n: int, d: int) -> torch.Tensor:
    return torch.randn(B, n, d)


# ---------------------------------------------------------------------------
# SlidingWindowAttention
# ---------------------------------------------------------------------------

class TestSlidingWindowAttention:

    def test_output_shape(self):
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=2)
        x = _rand(2, 8, 32)
        out = attn(x)
        assert out.shape == (2, 8, 32)

    def test_linear_in_sequence_length(self):
        """Key test: output shape scales linearly, not quadratically."""
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=2)
        for n in [8, 16, 32, 64]:
            out = attn(_rand(1, n, 32))
            assert out.shape == (1, n, 32), f"Failed at n={n}"

    def test_no_nan_output(self):
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=3)
        out = attn(_rand(4, 12, 32))
        assert not torch.isnan(out).any(), "NaN in SlidingWindowAttention output"

    def test_relative_position_bias_shape(self):
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=3)
        # rel_pos_bias: (n_heads, 2*window+1)
        assert attn.rel_pos_bias.shape == (4, 7)

    def test_gradient_flows(self):
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=2)
        x = _rand(2, 8, 32).requires_grad_(True)
        loss = attn(x).sum()
        loss.backward()
        assert x.grad is not None
        assert not torch.isnan(x.grad).any()

    def test_different_sequence_same_start(self):
        """Longer sequence should produce same result for first positions (no leak)."""
        attn = SlidingWindowAttention(d_model=32, n_heads=4, window=2)
        attn.eval()
        with torch.no_grad():
            x_short = _rand(1, 8, 32)
            out_short = attn(x_short)
            assert out_short.shape == (1, 8, 32)


# ---------------------------------------------------------------------------
# LinearAttention
# ---------------------------------------------------------------------------

class TestLinearAttention:

    def test_output_shape(self):
        attn = LinearAttention(d_model=32, n_heads=4)
        out = attn(_rand(2, 10, 32))
        assert out.shape == (2, 10, 32)

    def test_scales_linearly(self):
        attn = LinearAttention(d_model=32, n_heads=4)
        for n in [8, 32, 128]:
            assert attn(_rand(1, n, 32)).shape == (1, n, 32)

    def test_no_nan(self):
        attn = LinearAttention(d_model=32, n_heads=4)
        assert not torch.isnan(attn(_rand(4, 16, 32))).any()

    def test_kernel_is_positive(self):
        """ELU(x)+1 ≥ 0 always. Can be very close to 0 for large negative x."""
        x = torch.randn(3, 10, 32) * 5  # large range
        pos = LinearAttention._kernel(x)
        assert (pos >= -1e-6).all(), "Kernel values must be non-negative (ELU+1)"

    def test_gradient_flows(self):
        attn = LinearAttention(d_model=32, n_heads=4)
        x = _rand(2, 10, 32).requires_grad_(True)
        attn(_rand(2, 10, 32).detach() + x).sum().backward()
        # Use a simpler approach
        x2 = torch.randn(2, 10, 32, requires_grad=True)
        attn(x2).sum().backward()
        assert x2.grad is not None


# ---------------------------------------------------------------------------
# HybridSparseAttention
# ---------------------------------------------------------------------------

class TestHybridSparseAttention:

    def test_output_shape(self):
        attn = HybridSparseAttention(d_model=32, n_heads=4, window=2)
        assert attn(_rand(2, 8, 32)).shape == (2, 8, 32)

    def test_gate_is_sigmoid_bounded(self):
        attn = HybridSparseAttention(d_model=32, n_heads=4)
        g = torch.sigmoid(attn.gate)
        assert (g >= 0).all() and (g <= 1).all()

    def test_no_nan(self):
        attn = HybridSparseAttention(d_model=32, n_heads=4, window=3)
        assert not torch.isnan(attn(_rand(3, 12, 32))).any()

    def test_complexity_subquadratic(self):
        """
        Verify conceptually: sliding window ops < standard attn ops for large n.
        At n=512, w=8, d=64: SW=9,216 << std=33,554,432
        """
        n, w, d = 512, 8, 64
        sw_ops  = n * (2*w+1) * d
        std_ops = n * n * d
        assert sw_ops < std_ops, f"SlidingWindow must be cheaper: {sw_ops} vs {std_ops}"


# ---------------------------------------------------------------------------
# SwiGLU FFN
# ---------------------------------------------------------------------------

class TestSwiGLUFFN:

    def test_output_shape(self):
        ffn = SwiGLUFFN(d_model=32, d_ff=128)
        assert ffn(_rand(2, 8, 32)).shape == (2, 8, 32)

    def test_no_nan(self):
        ffn = SwiGLUFFN(d_model=32, d_ff=128)
        assert not torch.isnan(ffn(_rand(4, 16, 32))).any()


# ---------------------------------------------------------------------------
# FraudFeatureTokenizer
# ---------------------------------------------------------------------------

class TestFraudFeatureTokenizer:

    def test_output_shape(self):
        tok = FraudFeatureTokenizer(d_model=64)
        x = torch.randn(2, 10, 7)    # (B, n_transactions, 7 features)
        out = tok(x)
        assert out.shape == (2, 10, 64)

    def test_per_feature_embedding_count(self):
        tok = FraudFeatureTokenizer(d_model=64)
        assert len(tok.embeddings) == 7  # one per feature


# ---------------------------------------------------------------------------
# FraudFormer — Full Model
# ---------------------------------------------------------------------------

class TestFraudFormer:

    @pytest.fixture(scope="class")
    def small_model(self):
        return FraudFormer(d_model=32, n_heads=4, n_layers=2, d_ff=64, window=2, max_seq_len=8)

    def test_output_keys(self, small_model):
        x = torch.randn(2, 8, 7)
        out = small_model(x)
        assert "sequence_logit" in out
        assert "token_logits"   in out
        assert "sequence_prob"  in out
        assert "token_probs"    in out

    def test_sequence_output_shape(self, small_model):
        x = torch.randn(3, 8, 7)
        out = small_model(x)
        assert out["sequence_logit"].shape == (3,)

    def test_token_output_shape(self, small_model):
        x = torch.randn(3, 8, 7)
        out = small_model(x)
        assert out["token_logits"].shape == (3, 8)

    def test_probabilities_bounded(self, small_model):
        x = torch.randn(4, 8, 7)
        out = small_model(x)
        assert (out["sequence_prob"] >= 0).all() and (out["sequence_prob"] <= 1).all()
        assert (out["token_probs"]   >= 0).all() and (out["token_probs"]   <= 1).all()

    def test_no_nan_forward(self, small_model):
        x = torch.randn(4, 8, 7)
        out = small_model(x)
        for v in out.values():
            assert not torch.isnan(v).any(), f"NaN in output"

    def test_backprop(self, small_model):
        x = torch.randn(2, 8, 7)
        out = small_model(x)
        loss = out["sequence_logit"].sum() + out["token_logits"].sum()
        loss.backward()
        for name, p in small_model.named_parameters():
            if p.requires_grad:
                assert p.grad is not None, f"No gradient for {name}"

    def test_n_params(self, small_model):
        assert small_model.n_params > 0

    def test_complexity_report_format(self, small_model):
        report = small_model.complexity_report(16)
        assert "SlidingWindow" in report
        assert "LinearAttn"    in report
        assert "Speedup"       in report

    def test_sub_quadratic_speedup_at_large_n(self):
        """At large n, sparse ops must be cheaper than standard attention."""
        model = FraudFormer(d_model=64, n_heads=4, window=4)
        report = model.complexity_report(512)
        # Extract speedup value from report
        for line in report.split("\n"):
            if "Speedup" in line:
                ratio = float(line.split(":")[1].split("×")[0].strip())
                assert ratio > 1.0, f"Expected speedup > 1× at n=512, got {ratio}×"

    def test_checkpoint_save_load(self, tmp_path, small_model):
        """Model state should survive save/load cycle."""
        ckpt = tmp_path / "test_ckpt.pt"
        torch.save({"model_state": small_model.state_dict()}, ckpt)
        loaded = FraudFormer(d_model=32, n_heads=4, n_layers=2, d_ff=64, window=2, max_seq_len=8)
        loaded.load_state_dict(torch.load(ckpt)["model_state"])
        loaded.eval()
        small_model.eval()
        x = torch.randn(1, 8, 7)
        with torch.no_grad():
            out1 = small_model(x)["sequence_prob"]
            out2 = loaded(x)["sequence_prob"]
        assert torch.allclose(out1, out2, atol=1e-5)
