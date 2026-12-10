import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stats import summarize  # noqa: E402


class SummarizeTest(unittest.TestCase):
    def test_percentiles_and_ratio(self) -> None:
        s = summarize(20, list(range(10)), [i * 1_000_000 for i in range(1, 11)])
        self.assertEqual((s.p50_ms, s.p95_ms, s.delivery_ratio), (5.0, 10.0, 0.5))

    def test_duplicates_and_empty(self) -> None:
        s = summarize(4, [1, 1], [])
        self.assertEqual((s.delivered, s.p50_ms), (1, None))


if __name__ == "__main__":
    unittest.main()
