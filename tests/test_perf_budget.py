import unittest

from scripts.check_perf_budget import (
    PerfResultValidationError,
    _normalize_success_statuses,
    evaluate_budget,
    evaluate_regression,
)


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

    def test_reject_invalid_success_status_code(self):
        with self.assertRaises(ValueError):
            _normalize_success_statuses("99")

    def test_reject_missing_required_fields(self):
        with self.assertRaises(PerfResultValidationError):
            evaluate_budget({}, max_p95_ms=100.0, min_success_rate=1.0, min_rps=1.0)

    def test_reject_missing_p95(self):
        result = {"requests": 1, "status_counts": {200: 1}, "latency_ms": {}}
        with self.assertRaises(PerfResultValidationError):
            evaluate_budget(result, max_p95_ms=100.0, min_success_rate=1.0, min_rps=1.0)

    def test_regression_passes(self):
        baseline = {
            "requests": 100,
            "status_counts": {200: 100},
            "duration_s": 2.0,
            "latency_ms": {"p95": 100.0},
        }
        current = {
            "requests": 100,
            "status_counts": {200: 100},
            "duration_s": 2.1,
            "latency_ms": {"p95": 110.0},
        }
        failures = evaluate_regression(current, baseline, max_p95_regression_pct=20.0, max_rps_drop_pct=20.0)
        self.assertEqual(failures, [])

    def test_regression_fails(self):
        baseline = {
            "requests": 100,
            "status_counts": {200: 100},
            "duration_s": 2.0,
            "latency_ms": {"p95": 100.0},
        }
        current = {
            "requests": 100,
            "status_counts": {200: 100},
            "duration_s": 3.0,
            "latency_ms": {"p95": 140.0},
        }
        failures = evaluate_regression(current, baseline, max_p95_regression_pct=20.0, max_rps_drop_pct=20.0)
        self.assertEqual(len(failures), 2)

    def test_cli_returns_invalid_input_for_missing_baseline_file(self):
        import subprocess
        import sys

        cmd = [
            sys.executable,
            "scripts/check_perf_budget.py",
            "--input",
            "-",
            "--baseline-input",
            "/tmp/does-not-exist-perf-baseline.json",
            "--max-p95-ms",
            "1000",
            "--min-success-rate",
            "1",
            "--min-rps",
            "1",
        ]
        proc = subprocess.run(
            cmd,
            input='{"requests":1,"status_counts":{"200":1},"latency_ms":{"p95":1},"duration_s":1}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("PERF_BUDGET_INVALID_INPUT", proc.stdout)

    def test_reject_status_counts_sum_exceeds_requests(self):
        result = {
            "requests": 1,
            "status_counts": {"200": 2},
            "latency_ms": {"p95": 10.0},
        }
        with self.assertRaises(PerfResultValidationError):
            evaluate_budget(result, max_p95_ms=100.0, min_success_rate=1.0, min_rps=1.0)

    def test_reject_invalid_status_count_key(self):
        result = {
            "requests": 1,
            "status_counts": {"ok": 1},
            "latency_ms": {"p95": 10.0},
        }
        with self.assertRaises(PerfResultValidationError):
            evaluate_budget(result, max_p95_ms=100.0, min_success_rate=1.0, min_rps=1.0)

    def test_reject_negative_p95(self):
        result = {
            "requests": 1,
            "status_counts": {"200": 1},
            "latency_ms": {"p95": -1},
        }
        with self.assertRaises(PerfResultValidationError):
            evaluate_budget(result, max_p95_ms=100.0, min_success_rate=1.0, min_rps=1.0)

    def test_cli_rejects_invalid_success_rate_arg(self):
        import subprocess
        import sys

        proc = subprocess.run(
            [
                sys.executable,
                "scripts/check_perf_budget.py",
                "--input",
                "-",
                "--min-success-rate",
                "1.2",
            ],
            input='{"requests":1,"status_counts":{"200":1},"latency_ms":{"p95":1}}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("PERF_BUDGET_INVALID_INPUT", proc.stdout)


if __name__ == "__main__":
    unittest.main()
