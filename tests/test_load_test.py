import unittest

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


if __name__ == "__main__":
    unittest.main()
