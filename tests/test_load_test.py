import io
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import scripts.load_test as lt
from scripts.load_test import percentile


class LoadTestHarnessTests(unittest.TestCase):
    def test_percentile_empty(self):
        self.assertEqual(percentile([], 95), 0.0)

    def test_percentile_bounds(self):
        values = [10.0, 20.0, 30.0]
        self.assertEqual(percentile(values, 0), 10.0)
        self.assertEqual(percentile(values, 100), 30.0)

    def test_percentile_interpolates(self):
        values = [10.0, 20.0, 30.0, 40.0]
        self.assertAlmostEqual(percentile(values, 50), 25.0)
        self.assertAlmostEqual(percentile(values, 95), 38.5)

    def test_run_load_reports_duration_and_throughput(self):
        with patch.object(lt, "send_once", return_value=(200, 5.0)):
            out = lt.run_load(
                base_url="http://example",
                token="token",
                tenant_id="bank-a",
                requests_total=4,
                concurrency=2,
            )

        self.assertIn("duration_s", out)
        self.assertIn("throughput_rps", out)
        self.assertGreater(out["duration_s"], 0.0)
        self.assertGreater(out["throughput_rps"], 0.0)


    def test_run_load_defensively_handles_worker_exceptions(self):
        with patch.object(lt, "send_once", side_effect=RuntimeError("boom")):
            out = lt.run_load(
                base_url="http://example",
                token="token",
                tenant_id="bank-a",
                requests_total=3,
                concurrency=2,
            )

        self.assertEqual(out["requests"], 3)
        self.assertEqual(out["status_counts"].get(0), 3)


    def test_run_load_rejects_invalid_arguments(self):
        with self.assertRaisesRegex(ValueError, "requests_total"):
            lt.run_load("http://example", "token", "bank-a", requests_total=0, concurrency=1, timeout_s=1.0)
        with self.assertRaisesRegex(ValueError, "concurrency"):
            lt.run_load("http://example", "token", "bank-a", requests_total=1, concurrency=0, timeout_s=1.0)
        with self.assertRaisesRegex(ValueError, "timeout_s"):
            lt.run_load("http://example", "token", "bank-a", requests_total=1, concurrency=1, timeout_s=0)

    def test_send_once_records_http_error_status(self):
        err = HTTPError(
            url="http://example/v1/decisions",
            code=429,
            msg="too many requests",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"{}"),
        )
        with patch.object(lt, "urlopen", side_effect=err):
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1)

        self.assertEqual(status, 429)
        self.assertGreaterEqual(elapsed_ms, 0.0)


    def test_send_once_passes_timeout_to_urlopen(self):
        class _Resp:
            status = 200

            def read(self):
                return b"{}"

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with patch.object(lt, "urlopen", return_value=_Resp()) as mocked:
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1, timeout_s=3.5)

        self.assertEqual(status, 200)
        self.assertGreaterEqual(elapsed_ms, 0.0)
        _, kwargs = mocked.call_args
        self.assertEqual(kwargs.get("timeout"), 3.5)


    def test_send_once_records_socket_timeout_as_zero_status(self):
        with patch.object(lt, "urlopen", side_effect=TimeoutError("timed out")):
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1)

        self.assertEqual(status, 0)
        self.assertGreaterEqual(elapsed_ms, 0.0)

    def test_send_once_records_network_errors_as_zero_status(self):
        with patch.object(lt, "urlopen", side_effect=URLError("offline")):
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1)

        self.assertEqual(status, 0)
        self.assertGreaterEqual(elapsed_ms, 0.0)


if __name__ == "__main__":
    unittest.main()
