import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.verify_audit_artifact import AuditVerificationError, verify_decision_audit_hash
from deus_oculus.engine import evaluate_transaction


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "decision-envelope.example.json"


class AuditVerificationTests(unittest.TestCase):
    def test_verify_decision_audit_hash_passes_for_engine_output(self):
        envelope = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        decision = evaluate_transaction(envelope, ai_enforcement=False)
        verify_decision_audit_hash(envelope, decision)

    def test_verify_decision_audit_hash_rejects_tampered_hash(self):
        envelope = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        decision = evaluate_transaction(envelope, ai_enforcement=False)
        decision["audit"]["artifactHash"] = "0" * 64
        with self.assertRaises(AuditVerificationError):
            verify_decision_audit_hash(envelope, decision)

    def test_verify_decision_audit_hash_rejects_missing_decision_field(self):
        envelope = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        decision = evaluate_transaction(envelope, ai_enforcement=False)
        decision.pop("finalDecision")
        with self.assertRaises(AuditVerificationError):
            verify_decision_audit_hash(envelope, decision)

    def test_verify_decision_audit_hash_rejects_unsupported_algo(self):
        envelope = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        decision = evaluate_transaction(envelope, ai_enforcement=False)
        decision["audit"]["hashAlgo"] = "SHA-1"
        with self.assertRaises(AuditVerificationError):
            verify_decision_audit_hash(envelope, decision)


class AuditVerificationCliTests(unittest.TestCase):
    def test_cli_rejects_missing_envelope_file(self):
        cmd = [
            sys.executable,
            "scripts/verify_audit_artifact.py",
            "--envelope",
            "examples/does-not-exist.json",
        ]
        proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("AUDIT_VERIFY_INVALID", proc.stdout)

    def test_cli_rejects_invalid_envelope_json(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad-envelope.json"
            p.write_text("not-json", encoding="utf-8")
            cmd = [
                sys.executable,
                "scripts/verify_audit_artifact.py",
                "--envelope",
                str(p),
            ]
            proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("AUDIT_VERIFY_INVALID", proc.stdout)


if __name__ == "__main__":
    unittest.main()
