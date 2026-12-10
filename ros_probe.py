"""ROS 2 probe: `talk` publishes timestamped 64 B messages, `listen` records one-way latency.

Both containers share the Docker Desktop VM clock, so time.time_ns() differences are one-way latency.
"""
from __future__ import annotations

import argparse
import json
import struct
import time

import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy, DurabilityPolicy
from std_msgs.msg import UInt8MultiArray

TOPIC = "probe_cmd"
PAYLOAD_BYTES = 64  # similar to a serialized geometry_msgs/Twist (cmd_vel)
HEADER = struct.Struct("<Iq")  # seq (uint32), send time ns (int64)
QOS_DEPTH = 10  # rclpy default history depth (week 1); week 2 overrides with --depth
MATCH_TIMEOUT_S = 15.0  # wait for discovery before publishing so every run starts matched
DRAIN_S = 5.0  # listener keeps spinning after the talker ends to catch retransmissions


DEFAULT_REPEAT_GAP_MS = 10.0  # week 2: spacing between copies of one logical command


def make_qos(name: str, depth: int = QOS_DEPTH) -> QoSProfile:
    rel = ReliabilityPolicy.RELIABLE if name == "reliable" else ReliabilityPolicy.BEST_EFFORT
    return QoSProfile(depth=depth, reliability=rel, history=HistoryPolicy.KEEP_LAST,
                      durability=DurabilityPolicy.VOLATILE)


def talk(args: argparse.Namespace) -> dict:
    node = rclpy.create_node("probe_talker")
    pub = node.create_publisher(UInt8MultiArray, TOPIC, make_qos(args.qos, args.depth))
    start = time.monotonic()
    while pub.get_subscription_count() < 1 and time.monotonic() - start < MATCH_TIMEOUT_S:
        rclpy.spin_once(node, timeout_sec=0.1)
    matched_s = time.monotonic() - start
    period = 1.0 / args.rate
    total = int(args.duration * args.rate)
    pad = bytes(PAYLOAD_BYTES - HEADER.size)
    t0 = time.monotonic()
    for seq in range(total):
        target = t0 + seq * period
        delay = target - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        # every copy carries the logical id and the first copy's send time, so the listener's
        # min latency per id is "issue time -> first copy arrived"
        msg = UInt8MultiArray()
        msg.data = HEADER.pack(seq, time.time_ns()) + pad
        for copy in range(args.repeat):
            if copy:
                time.sleep(args.repeat_gap_ms / 1000)
            pub.publish(msg)
    time.sleep(1.0)  # let reliable writers flush before tearing down
    return {"sent": total, "repeat": args.repeat, "match_wait_s": round(matched_s, 3)}


def listen(args: argparse.Namespace) -> dict:
    node = rclpy.create_node("probe_listener")
    seqs: list[int] = []
    lats: list[int] = []

    def on_msg(msg: UInt8MultiArray) -> None:
        now = time.time_ns()
        seq, sent_ns = HEADER.unpack(bytes(msg.data[:HEADER.size]))
        seqs.append(seq)
        lats.append(now - sent_ns)

    node.create_subscription(UInt8MultiArray, TOPIC, on_msg, make_qos(args.qos, args.depth))
    end = time.monotonic() + args.duration + MATCH_TIMEOUT_S + DRAIN_S
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)
    return {"seqs": seqs, "latencies_ns": lats}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["talk", "listen"])
    p.add_argument("--qos", choices=["reliable", "best_effort"], required=True)
    p.add_argument("--duration", type=float, default=60.0)
    p.add_argument("--rate", type=float, default=20.0)
    p.add_argument("--out", required=True)
    p.add_argument("--depth", type=int, default=QOS_DEPTH)
    p.add_argument("--repeat", type=int, default=1, help="copies per logical command (week 2)")
    p.add_argument("--repeat-gap-ms", type=float, default=DEFAULT_REPEAT_GAP_MS)
    args = p.parse_args()
    rclpy.init()
    result = talk(args) if args.mode == "talk" else listen(args)
    with open(args.out, "w") as f:
        json.dump(result, f)
    rclpy.shutdown()


if __name__ == "__main__":
    main()
