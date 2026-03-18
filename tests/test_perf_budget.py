import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.check_perf_budget import (
    PerfBudgetArgumentError,
    PerfResultValidationError,
    _normalize_success_statuses,
    _validate_threshold_args,
    evaluate_budget,
    validate_result_shape,
)

ROOT = Path(__file__).resolve().parents[1]


class PerfBudgetTests(unittest.TestCase):
    def test_budget_passes(self):
        result = {
            "requests": 200,
            "status_counts": {200: 200},
            "duration_s": 5.0,
            "latency_ms": {"p95": 120.0},
        }
        self.assertEqual(
            evaluate_budget(result, max_p95_ms=200.0, min_success_rate=0.99, min_rps=30.0),
            [],
        )

    def test_budget_collects_failures(self):
        result = {
            "requests": 100,
            "status_counts": {200: 95, 500: 5},
            "duration_s": 10.0,
            "latency_ms": {"p95": 260.0},
        }
        failures = evaluate_budget(result, max_p95_ms=200.0, min_success_rate=0.99, min_rps=15.0)
        self.assertEqual(len(failures), 3)
        self.assertTrue(any("p95 latency" in f for f in failures))
        self.assertTrue(any("success rate" in f for f in failures))
        self.assertTrue(any("throughput" in f for f in failures))

    def test_budget_handles_string_status_keys_and_custom_success_codes(self):
        result = {
            "requests": 10,
            "status_counts": {"200": 8, "202": 2},
            "duration_s": 1.0,
            "latency_ms": {"p95": 50.0},
        }
        failures = evaluate_budget(
            result,
            max_p95_ms=100.0,
            min_success_rate=1.0,
            min_rps=5.0,
            success_statuses={200, 202},
        )
        self.assertEqual(failures, [])

    def test_budget_uses_reported_throughput_when_available(self):
        result = {
            "requests": 100,
            "status_counts": {200: 100},
            "duration_s": 0.0,
            "throughput_rps": 50.0,
            "latency_ms": {"p95": 100.0},
        }
        failures = evaluate_budget(result, max_p95_ms=150.0, min_success_rate=1.0, min_rps=40.0)
        self.assertEqual(failures, [])

    def test_normalize_success_statuses(self):
        self.assertEqual(_normalize_success_statuses("200, 201,202"), {200, 201, 202})
        self.assertEqual(_normalize_success_statuses(""), {200})

    def test_normalize_success_statuses_rejects_bad_value(self):
        with self.assertRaises(PerfBudgetArgumentError):
            _normalize_success_statuses("200,abc")

    def test_validate_threshold_args(self):
        _validate_threshold_args(max_p95_ms=1000, min_success_rate=0.9, min_rps=1)
        with self.assertRaises(PerfBudgetArgumentError):
            _validate_threshold_args(max_p95_ms=0, min_success_rate=0.9, min_rps=1)
        with self.assertRaises(PerfBudgetArgumentError):
            _validate_threshold_args(max_p95_ms=1000, min_success_rate=1.5, min_rps=1)
        with self.assertRaises(PerfBudgetArgumentError):
            _validate_threshold_args(max_p95_ms=1000, min_success_rate=0.9, min_rps=-1)


class PerfBudgetShapeValidationTests(unittest.TestCase):
    def test_validate_result_shape_accepts_load_harness_result(self):
        result = {
            "requests": 10,
            "status_counts": {"200": 10},
            "duration_s": 1.0,
            "throughput_rps": 10.0,
            "latency_ms": {"p95": 12.0},
        }
        validate_result_shape(result)

    def test_validate_result_shape_rejects_status_total_mismatch(self):
        result = {
            "requests": 10,
            "status_counts": {"200": 9},
            "duration_s": 1.0,
            "latency_ms": {"p95": 12.0},
        }
        with self.assertRaises(PerfResultValidationError):
            validate_result_shape(result)

    def test_validate_result_shape_rejects_bad_status_counts(self):
        result = {
            "requests": 10,
            "status_counts": {"ok": 10},
            "duration_s": 1.0,
            "latency_ms": {"p95": 12.0},
        }
        with self.assertRaises(PerfResultValidationError):
            validate_result_shape(result)


class PerfBudgetCliTests(unittest.TestCase):
    def test_cli_rejects_missing_input_file(self):
        cmd = [
            sys.executable,
            "scripts/check_perf_budget.py",
            "--input",
            "does-not-exist.json",
        ]
        proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("PERF_RESULT_INVALID", proc.stdout)

    def test_cli_rejects_invalid_input_json(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            bad.write_text("not-json", encoding="utf-8")
            cmd = [
                sys.executable,
                "scripts/check_perf_budget.py",
                "--input",
                str(bad),
            ]
            proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("PERF_RESULT_INVALID", proc.stdout)

    def test_cli_rejects_invalid_success_statuses(self):
        with tempfile.TemporaryDirectory() as td:
            valid = Path(td) / "result.json"
            valid.write_text(
                '{"requests":1,"status_counts":{"200":1},"duration_s":1.0,"latency_ms":{"p95":1.0}}',
                encoding="utf-8",
            )
            cmd = [
                sys.executable,
                "scripts/check_perf_budget.py",
                "--input",
                str(valid),
                "--success-statuses",
                "200,abc",
            ]
            proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("PERF_BUDGET_CONFIG_INVALID", proc.stdout)

    def test_cli_rejects_invalid_threshold_range(self):
        with tempfile.TemporaryDirectory() as td:
            valid = Path(td) / "result.json"
            valid.write_text(
                '{"requests":1,"status_counts":{"200":1},"duration_s":1.0,"latency_ms":{"p95":1.0}}',
                encoding="utf-8",
            )
            cmd = [
                sys.executable,
                "scripts/check_perf_budget.py",
                "--input",
                str(valid),
                "--min-success-rate",
                "1.5",
            ]
            proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("PERF_BUDGET_CONFIG_INVALID", proc.stdout)


if __name__ == "__main__":
    unittest.main()
