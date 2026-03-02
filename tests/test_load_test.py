import io
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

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
                timeout_s=2.5,
                retries=1,
                retry_backoff_ms=1,
            )

        self.assertIn("duration_s", out)
        self.assertIn("throughput_rps", out)
        self.assertGreater(out["duration_s"], 0.0)
        self.assertGreater(out["throughput_rps"], 0.0)
        self.assertEqual(out["timeout_s"], 2.5)
        self.assertEqual(out["retries"], 1)
        self.assertEqual(out["retry_backoff_ms"], 1)

    def test_send_once_records_http_error_status(self):
        err = HTTPError(
            url="http://example/v1/decisions",
            code=429,
            msg="too many requests",
            hdrs=None,
            fp=io.BytesIO(b"{}"),
        )
        with patch.object(lt, "urlopen", side_effect=err):
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1)

        self.assertEqual(status, 429)
        self.assertGreaterEqual(elapsed_ms, 0.0)

    def test_send_once_records_network_errors_as_zero_status(self):
        with patch.object(lt, "urlopen", side_effect=URLError("offline")):
            status, elapsed_ms = lt.send_once("http://example", "token", "bank-a", 1)

        self.assertEqual(status, 0)
        self.assertGreaterEqual(elapsed_ms, 0.0)

    def test_send_once_passes_timeout(self):
        class FakeResponse:
            status = 200

            def read(self):
                return b"{}"

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with patch.object(lt, "urlopen", return_value=FakeResponse()) as mocked:
            status, _ = lt.send_once("http://example", "token", "bank-a", 1, timeout_s=3.0)

        self.assertEqual(status, 200)
        self.assertEqual(mocked.call_args.kwargs["timeout"], 3.0)

    def test_send_once_retries_network_errors(self):
        class FakeResponse:
            status = 200

            def read(self):
                return b"{}"

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with patch.object(lt, "urlopen", side_effect=[URLError("offline"), FakeResponse()]) as mocked:
            status, _ = lt.send_once("http://example", "token", "bank-a", 1, retries=1, retry_backoff_ms=0)

        self.assertEqual(status, 200)
        self.assertEqual(mocked.call_count, 2)


if __name__ == "__main__":
    unittest.main()
