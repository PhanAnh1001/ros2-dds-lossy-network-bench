"""Aggregate raw_week2/*.json from run_week2.sh into out/results_week2.json and out/week2.png.

Usage: python3 -I analyze_week2.py <raw_dir> <out_dir> [--rerun]
--rerun reads raw_rerun/ (L2 only, 3 configs, talker tx_bytes) into results_rerun.json and rerun.png.
Latency and delivery are per logical command (first copy wins, see stats.first_copy).
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stats import first_copy, summarize, wilson_lower  # noqa: E402

RUN_ID = re.compile(r"(?P<cfg>[a-z0-9_]+?)_(?P<model>L[12])_r(?P<rep>\d+)\.rx\.json$")
P95_LIMIT_MS = 100.0  # pre-registered: emergency stop p95 (median of runs) must be <= 100 ms
DELIVERY_LOWER_LIMIT = 0.999  # pre-registered: pooled Wilson 95 % lower bound must be >= 99.9 %
DECIDING_MODEL = "L2"  # the criterion is judged on burst loss only
CONFIG_ORDER = ["cyc_rel_d10", "cyc_rel_d100", "fast_rel_d10", "fast_rel_d100", "fast_hb_d100", "cyc_be_rep5"]
RERUN_ORDER = ["cyc_rel_d100", "fast_hb_d100", "fast_hb50_d100"]
CONFIG_LABEL = {
    "cyc_rel_d10": "Cyclone reliable d10", "cyc_rel_d100": "Cyclone reliable d100",
    "fast_rel_d10": "Fast DDS reliable d10", "fast_rel_d100": "Fast DDS reliable d100",
    "fast_hb_d100": "Fast DDS heartbeat 15 ms d100", "fast_hb50_d100": "Fast DDS heartbeat 50 ms d100", "cyc_be_rep5": "Cyclone best_effort repeat 5",
}
MODEL_LABEL = {"L1": "L1 uniform 5 % both directions", "L2": "L2 Gilbert burst ~5 % both directions"}


def load_runs(raw: Path) -> dict[tuple[str, str], list[dict]]:
    cells: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for rx in sorted(raw.glob("*.rx.json")):
        m = RUN_ID.match(rx.name)
        tx_path = rx.with_name(rx.name.replace(".rx.", ".tx."))
        if not m or not tx_path.exists():
            continue
        tx, data = json.loads(tx_path.read_text()), json.loads(rx.read_text())
        ids, lats = first_copy(data["seqs"], data["latencies_ns"])
        s = summarize(tx["sent"], ids, lats)
        cells[(m["cfg"], m["model"])].append({"rep": int(m["rep"]), "match_wait_s": tx["match_wait_s"],
                                              "copies_received": len(data["seqs"]),
                                              "tx_bytes": read_tx_bytes(rx), **asdict(s)})
    return cells


def read_tx_bytes(rx: Path) -> int | None:
    """Talker eth0 bytes sent during the run, from '<before> <after>' in <id>.bytes (rerun only)."""
    path = rx.with_name(rx.name.replace(".rx.json", ".bytes"))
    if not path.exists():
        return None
    before, after = (int(v) for v in path.read_text().split())
    return after - before


def cell_row(cfg: str, model: str, runs: list[dict]) -> dict:
    runs = sorted(runs, key=lambda r: r["rep"])
    sent = sum(r["sent"] for r in runs)
    delivered = sum(r["delivered"] for r in runs)
    p95s = [r["p95_ms"] for r in runs if r["p95_ms"] is not None]
    p50s = [r["p50_ms"] for r in runs if r["p50_ms"] is not None]
    row = {"config": cfg, "loss_model": model, "n": len(runs), "sent_total": sent, "delivered_total": delivered,
           "delivery_pooled": delivered / sent if sent else None,
           "delivery_wilson_lower": wilson_lower(delivered, sent) if sent else None,
           "p50_ms_median": statistics.median(p50s) if p50s else None,
           "p95_ms_median": statistics.median(p95s) if p95s else None,
           "p50_ms_range": [min(p50s), max(p50s)] if p50s else [None, None],
           "p95_ms_range": [min(p95s), max(p95s)] if p95s else [None, None],
           "p95_ms_max": max(p95s) if p95s else None,
           "tx_bytes_median": statistics.median(b) if (b := [r["tx_bytes"] for r in runs if r["tx_bytes"]]) else None,
           "delivery_range": [min(r["delivery_ratio"] for r in runs), max(r["delivery_ratio"] for r in runs)],
           "runs": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in runs]}
    row["passes"] = (row["p95_ms_median"] is not None and row["p95_ms_median"] <= P95_LIMIT_MS
                     and row["delivery_wilson_lower"] is not None
                     and row["delivery_wilson_lower"] >= DELIVERY_LOWER_LIMIT)
    return row


def build(raw: Path) -> dict:
    cells = load_runs(raw)
    order = {c: i for i, c in enumerate(CONFIG_ORDER)}
    rows = [cell_row(c, m, r) for (c, m), r in sorted(cells.items(), key=lambda kv: (kv[0][1], order.get(kv[0][0], 99)))]
    passing = [r["config"] for r in rows if r["loss_model"] == DECIDING_MODEL and r["passes"]]
    return {"criterion": {"p95_ms_median_max": P95_LIMIT_MS, "wilson_lower_min": DELIVERY_LOWER_LIMIT,
                          "loss_model": DECIDING_MODEL},
            "verdict": "continue" if passing else "negative", "passing_configs": passing, "cells": rows}


def plot(result: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    width = 0.38
    for i, (model, color) in enumerate([("L1", "#4C78A8"), ("L2", "#E45756")]):
        rows = {r["config"]: r for r in result["cells"] if r["loss_model"] == model}
        xs = [k + (i - 0.5) * width for k in range(len(CONFIG_ORDER))]
        p95 = [rows[c]["p95_ms_median"] if c in rows else 0 for c in CONFIG_ORDER]
        dl = [100 * rows[c]["delivery_wilson_lower"] if c in rows else 0 for c in CONFIG_ORDER]
        ax1.bar(xs, p95, width, color=color, label=MODEL_LABEL[model])
        ax2.bar(xs, dl, width, color=color, label=MODEL_LABEL[model])
    ax1.axhline(P95_LIMIT_MS, color="black", ls="--", lw=1, label="Threshold 100 ms")
    ax2.axhline(100 * DELIVERY_LOWER_LIMIT, color="black", ls="--", lw=1, label="Threshold 99.9 %")
    ax1.set_yscale("log")
    ax1.set_ylabel("p95 one-way latency (ms, median of 5 runs, log scale)")
    ax2.set_ylabel("Wilson 95 % lower bound of delivery (%)")
    ax2.set_ylim(97, 100.05)
    for ax, title in [(ax1, "Stop-command latency tail"), (ax2, "Command delivery")]:
        ax.set_xticks(range(len(CONFIG_ORDER)))
        ax.set_xticklabels([CONFIG_LABEL[c] for c in CONFIG_ORDER], rotation=30, ha="right", fontsize=8)
        ax.set_title(title)
        ax.legend(fontsize=8)
    fig.suptitle("Week 2: ROS 2 over emulated two-way packet loss (netem, 64 B, 20 Hz, n = 5 x 30 s)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


def plot_rerun(result: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = {r["config"]: r for r in result["cells"]}
    cfgs = [c for c in RERUN_ORDER if c in rows]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))
    for k, c in enumerate(cfgs):
        p95 = [r["p95_ms"] for r in rows[c]["runs"]]
        ax1.scatter([k] * len(p95), p95, color="#E45756", zorder=3, label="p95 per run" if k == 0 else None)
        ax1.hlines(rows[c]["p95_ms_median"], k - 0.25, k + 0.25, color="black", label="Median" if k == 0 else None)
    ax1.axhline(P95_LIMIT_MS, color="black", ls="--", lw=1, label="Threshold 100 ms")
    ax1.set_yscale("log")
    ax1.set_ylabel("p95 one-way latency (ms, log scale)")
    ax1.set_title("Latency tail per run (5 runs x 120 s)")
    pooled = [100 * rows[c]["delivery_pooled"] for c in cfgs]
    lower = [100 * rows[c]["delivery_wilson_lower"] for c in cfgs]
    ax2.bar([k - 0.2 for k in range(len(cfgs))], pooled, 0.4, color="#4C78A8", label="Pooled delivery")
    ax2.bar([k + 0.2 for k in range(len(cfgs))], lower, 0.4, color="#E45756", label="Wilson 95 % lower bound")
    ax2.axhline(100 * DELIVERY_LOWER_LIMIT, color="black", ls="--", lw=1, label="Threshold 99.9 %")
    ax2.set_ylim(99.5, 100.02)
    ax2.set_ylabel("Command delivery (%)")
    ax2.set_title("Command delivery (12,000 messages per cell)")
    for ax in (ax1, ax2):
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels([CONFIG_LABEL[c].replace(" heartbeat", "\nheartbeat") for c in cfgs], fontsize=9)
        ax.legend(fontsize=8, loc="lower right" if ax is ax1 else "lower left")
    fig.suptitle("Week 2 rerun: Gilbert burst loss ~5 % both directions (netem, 64 B, 20 Hz)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


def main() -> None:
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    rerun = "--rerun" in sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    result = build(raw)
    stem = "rerun" if rerun else "week2"
    (out / f"results_{stem}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    (plot_rerun if rerun else plot)(result, out / f"{stem}.png")
    for r in result["cells"]:
        print(f"{r['config']:13} {r['loss_model']} n={r['n']} p50={r['p50_ms_median']:.1f} "
              f"p95={r['p95_ms_median']:.1f} [{r['p95_ms_range'][0]:.1f}-{r['p95_ms_range'][1]:.1f}] "
              f"deliv={100*r['delivery_pooled']:.2f}% [{100*r['delivery_range'][0]:.2f}-{100*r['delivery_range'][1]:.2f}] "
              f"wilsonLB={100*r['delivery_wilson_lower']:.3f}% p95max={r['p95_ms_max']:.1f} "
              f"bytes={r['tx_bytes_median']} pass={r['passes']}")
    print("verdict", result["verdict"], result["passing_configs"])


if __name__ == "__main__":
    main()
