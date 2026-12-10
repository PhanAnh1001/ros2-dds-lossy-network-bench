"""Aggregate raw/*.json from run_matrix.sh into out/results.json and a small PNG (if matplotlib exists).

Usage: python3 -I analyze.py <raw_dir> <out_dir>
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stats import summarize  # noqa: E402

RUN_ID = re.compile(r"(?P<mw>\w+?)_(?P<qos>reliable|best_effort)_l(?P<loss>\d+)_r(?P<rep>\d+)\.rx\.json$")


def load_runs(raw: Path) -> dict[tuple[str, str, int], list[dict]]:
    cells: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    for rx in sorted(raw.glob("*.rx.json")):
        m = RUN_ID.match(rx.name)
        if not m:
            continue
        tx = json.loads(rx.with_name(rx.name.replace(".rx.", ".tx.")).read_text())
        data = json.loads(rx.read_text())
        s = summarize(tx["sent"], data["seqs"], data["latencies_ns"])
        run = {"rep": int(m["rep"]), "match_wait_s": tx["match_wait_s"], **asdict(s)}
        cells[(m["mw"], m["qos"], int(m["loss"]))].append(run)
    return cells


def span(runs: list[dict], key: str) -> list[float | None]:
    vals = [r[key] for r in runs if r[key] is not None]
    return [min(vals), max(vals)] if vals else [None, None]


def main() -> None:
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    cells = load_runs(raw)
    rows = []
    for (mw, qos, loss), runs in sorted(cells.items()):
        runs.sort(key=lambda r: r["rep"])
        rows.append({"middleware": mw, "qos": qos, "loss_pct": loss, "n": len(runs),
                     "p50_ms_range": span(runs, "p50_ms"), "p95_ms_range": span(runs, "p95_ms"),
                     "delivery_range": span(runs, "delivery_ratio"),
                     "runs": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}
                              for r in runs]})
    (out / "results.json").write_text(json.dumps({"cells": rows}, indent=1))
    for r in rows:
        print(f"{r['middleware']:10} {r['qos']:11} {r['loss_pct']:>2}% n={r['n']} "
              f"p50={fmt(r['p50_ms_range'])} p95={fmt(r['p95_ms_range'])} "
              f"deliv={fmt(r['delivery_range'], pct=True)}")


def fmt(rng: list, pct: bool = False) -> str:
    if rng[0] is None:
        return "-"
    f = (lambda v: f"{v*100:.1f}%") if pct else (lambda v: f"{v:.1f}")
    return f"{f(rng[0])}–{f(rng[1])}"


if __name__ == "__main__":
    main()
