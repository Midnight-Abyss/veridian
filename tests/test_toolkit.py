"""Tests for the terminal toolkit."""

from __future__ import annotations

import sys
from unittest.mock import patch

from deus_oculus.toolkit import (
    COMMANDS,
    cmd_evaluate,
    cmd_hash,
    cmd_posture,
    cmd_sign,
    cmd_status,
    cmd_threat,
    main,
)


class TestToolkitCommands:
    def test_status_shows_all_modules(self, capsys):
        cmd_status([])
        output = capsys.readouterr().out
        assert "Toolkit Status" in output
        assert "Decision Engine" in output
        assert "Post-Quantum Crypto" in output

    def test_evaluate_default(self, capsys):
        cmd_evaluate(["--score", "0.75"])
        output = capsys.readouterr().out
        assert "Transaction Evaluation Result" in output
        assert "0.75" in output

    def test_evaluate_block_score(self, capsys):
        cmd_evaluate(["--score", "0.95"])
        output = capsys.readouterr().out
        assert "block" in output

    def test_sign_hybrid(self, capsys):
        cmd_sign(["--data", "test"])
        output = capsys.readouterr().out
        assert "PQC Signature" in output
        assert "hybrid" in output
        assert "VERIFIED" in output

    def test_sign_classical(self, capsys):
        cmd_sign(["--data", "test", "--mode", "classical"])
        output = capsys.readouterr().out
        assert "classical" in output

    def test_hash_sha3(self, capsys):
        cmd_hash(["--data", "hello world"])
        output = capsys.readouterr().out
        assert "Quantum-Resistant Hash" in output
        assert "SHA3-256" in output

    def test_posture_healthy(self, capsys):
        cmd_posture([])
        output = capsys.readouterr().out
        assert "A+" in output
        assert "1.000" in output

    def test_threat_simulation(self, capsys):
        cmd_threat(["--type", "auth_brute_force", "--count", "10"])
        output = capsys.readouterr().out
        assert "Simulating" in output

    def test_all_commands_registered(self):
        expected = {
            "evaluate",
            "batch",
            "posture",
            "sign",
            "hash",
            "threat",
            "health",
            "serve",
            "status",
            "help",
            "federate",
            "chaos",
            "backtest",
            "report",
            "parsellm",
        }
        assert expected == set(COMMANDS.keys())

    def test_parsellm_default(self, capsys):
        from deus_oculus.toolkit import cmd_parsellm
        cmd_parsellm([])
        output = capsys.readouterr().out
        assert "Lite-ParseLLM Semantic Parsing" in output
        assert "LEGACY-CORP" in output

    def test_main_with_command(self):
        with patch.object(sys, "argv", ["toolkit", "status"]):
            result = main()
            assert result == 0

    def test_main_unknown_command(self):
        with patch.object(sys, "argv", ["toolkit", "nonexistent"]):
            result = main()
            assert result == 1
