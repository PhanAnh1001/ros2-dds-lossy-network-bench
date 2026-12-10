import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyze_week2 import build  # noqa: E402
from stats import first_copy, wilson_lower  # noqa: E402


class Week2Test(unittest.TestCase):
    def test_first_copy_keeps_earliest_and_counts_once(self) -> None:
        ids, lats = first_copy([3, 1, 3, 3], [30, 5, 12, 40])
        self.assertEqual((ids, lats), ([1, 3], [5, 12]))

    def test_wilson_lower_hand_computed(self) -> None:
        # 3000/3000: lower = n / (n + z^2) = 3000 / 3003.8415 = 0.998721
        self.assertAlmostEqual(wilson_lower(3000, 3000), 0.998721, places=6)

    def test_build_reads_raw_into_cells(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d)
            for cfg, model, rep in [("cyc_rel_d10", "L2", 1), ("cyc_rel_d10", "L2", 2), ("cyc_be_rep5", "L1", 1)]:
                stem = raw / f"{cfg}_{model}_r{rep}"
                Path(f"{stem}.tx.json").write_text(json.dumps({"sent": 2, "match_wait_s": 0.1}))
                Path(f"{stem}.rx.json").write_text(json.dumps({"seqs": [0, 1, 1], "latencies_ns": [5e6, 9e6, 6e6]}))
            cells = build(raw)["cells"]
        self.assertEqual([(c["config"], c["loss_model"], c["n"]) for c in cells],
                         [("cyc_be_rep5", "L1", 1), ("cyc_rel_d10", "L2", 2)])
        self.assertEqual(cells[1]["delivered_total"], 4)

    def test_rerun_raw_gives_12000_of_12000(self) -> None:
        raw = Path(__file__).resolve().parents[1] / "raw_rerun"
        cells = build(raw)["cells"]
        self.assertEqual(len(cells), 3)
        for c in cells:
            self.assertEqual((c["delivered_total"], c["sent_total"]), (12000, 12000))
            self.assertGreater(c["tx_bytes_median"], 0)


if __name__ == "__main__":
    unittest.main()
