# ROS 2 middleware under emulated packet loss: Fast DDS, Cyclone DDS, Zenoh

## Summary

- **Purpose:** measure one-way latency (p50/p95) and delivery ratio of a small command topic (64 B at 20 Hz, similar to `cmd_vel`) for three ROS 2 Jazzy middlewares (Fast DDS, Cyclone DDS, Zenoh) when packets are dropped by Linux `tc netem`. Context: a service robot commanded remotely over flaky Wi-Fi.
- **Week 1 (uniform loss on the talker egress only; 3 middlewares x 2 QoS x 4 loss levels; n = 3 runs x 60 s per cell; 72/72 runs completed):**
  - At 5 % loss, reliable p95 was 13.7-60.4 ms for Cyclone DDS and 223.9-320.9 ms for Fast DDS with default settings.
  - DDS best_effort kept p95 under 9 ms at every loss level but lost roughly the configured fraction (93.4-95.8 % delivered at 5 %).
  - Zenoh ran in client mode over TCP through a router, so even best_effort was retransmitted. At 20 % loss its p95 was 385.2-647.7 ms and it lost 2.4-4.6 % of messages.
- **Week 2 (bursty Gilbert loss and uniform loss, applied in both directions; 6 configs x 2 loss models; n = 5 runs x 30 s per cell; 60/60 runs completed):**
  - Under ~5 % burst loss, Cyclone DDS reliable with history depth 100 (p95 16.6 ms) and Fast DDS reliable depth 100 with a 15 ms heartbeat (p95 11.9 ms) both delivered 3000/3000 messages.
  - Fast DDS reliable depth 100 with the default 3 s heartbeat delivered 3000/3000 but with p95 1478.6 ms.
  - Sending each command 5 times 10 ms apart on best_effort delivered only 98.13 % under burst loss.
  - The pre-registered criterion (p95 <= 100 ms and Wilson 95 % lower bound of delivery >= 99.9 %) was not met by any config. This is a sample-size design error: with 3000 messages and zero losses the Wilson lower bound is at most 99.87 %, so the criterion could not be met even by a perfect config (about 3840 loss-free messages are needed). We report it as is.
- **Rerun, main result (L2 burst loss only; 3 configs, all reliable depth 100; n = 5 runs x 120 s = 12,000 messages per cell; 15/15 runs completed):**
  - All three configs delivered 12,000/12,000 messages (Wilson 95 % lower bound 99.97 %), so the pre-registered criterion (median p95 <= 100 ms and lower bound >= 99.9 %) is met by all three. This fixes the week 2 sample-size error; the week 2 numbers below are kept as history.
  - Median p95 (min-max over 5 runs): Cyclone DDS 18.4 ms (8.5-119.6), Fast DDS heartbeat 15 ms 31.9 ms (13.5-40.7), Fast DDS heartbeat 50 ms 54.6 ms (28.2-100.3). Only the 15 ms heartbeat kept every run under 100 ms.
  - Talker bytes sent per 120 s run (median): 0.53 MB Cyclone, 1.47 MB heartbeat 15 ms, 1.05 MB heartbeat 50 ms.
  - That a short heartbeat fixes Fast DDS reliable over lossy links is **not new**: [arXiv:2508.11366](https://arxiv.org/abs/2508.11366) already tunes it. What this repo adds is listed in [Related work and what is new](#related-work-and-what-is-new).
  - Fast DDS 2.14.7 (ROS 2 Jazzy) reads only `FASTRTPS_DEFAULT_PROFILES_FILE` and silently ignores `FASTDDS_DEFAULT_PROFILES_FILE` (checked with a deliberately broken XML file).
- **Recommended QoS (conditional on emulated loss, not yet validated on real Wi-Fi):** velocity commands on best_effort with a stop watchdog on the robot; must-arrive commands (emergency stop, mode change) on reliable with depth >= 100, and on Fast DDS also a short heartbeat (15-50 ms, set through `FASTRTPS_DEFAULT_PROFILES_FILE`; see also arXiv:2508.11366). Do not raise depth on Fast DDS without shortening the heartbeat.
- **Main limitations:** netem inside Docker Desktop on a single machine, not real Wi-Fi; week 1 dropped packets in one direction only; every link has a 5 ms base delay.
- **Reproduce:** `docker build`, `./run_matrix.sh 3 60` (week 1, about 100 min), `./run_week2.sh 5 30` (week 2, about 52 min) and the rerun command (about 36 min), then the analysis scripts. See [Reproduce](#reproduce).

## Design

### Network and containers

- Two containers, `ddsbench-ros2-tx` (talker) and `ddsbench-ros2-rx` (listener), from image `ddsbench-ros2:week1` ([Dockerfile](Dockerfile)), on bridge network `ddsbench-ros2-net`, each with `--cpus 1 --memory 1g`.
- Loss: `tc qdisc replace dev eth0 root netem loss X% delay 5ms` ([tc-netem man page](https://man7.org/linux/man-pages/man8/tc-netem.8.html)). The added 5 ms delay sets the latency floor at about 5 ms.
- Feasibility check: netem works on the Docker Desktop 29.9.2 kernel (`7.0.14-linuxkit`). 1000 pings at a configured 5 % loss lost exactly 50 packets, mean RTT 5.07 ms.

### Middlewares and QoS

- ROS 2 Jazzy: `rmw_fastrtps_cpp` 8.4.5, `rmw_cyclonedds_cpp` 2.2.4, `rmw_zenoh_cpp` 0.2.13 (apt packages as of 2026-11-05).
- Zenoh: the router `rmw_zenohd` runs inside the talker container to keep the setup at two containers. Both nodes use `mode="client"` and connect to `tcp/ddsbench-ros2-tx:7447` ([rmw_zenoh](https://github.com/ros2/rmw_zenoh)). Peer mode was not used because in a small trial peers advertised only loopback and the listener received 0 messages. Consequence: Zenoh data travels over TCP and is retransmitted regardless of QoS.
- QoS: `KEEP_LAST`, `VOLATILE`, depth 10 by default, `RELIABLE` or `BEST_EFFORT` ([ROS 2 QoS docs](https://docs.ros.org/en/jazzy/Concepts/Intermediate/About-Quality-of-Service-Settings.html)).

### Measurement

- Message: 64 B carrying a sequence number and `time.time_ns()` at send ([ros_probe.py](ros_probe.py)).
- The talker waits up to 15 s for a matched subscriber before publishing; the listener keeps spinning 5 s after the talker stops to catch retransmissions.
- Both containers share the Docker Desktop VM clock, so receive time minus send time is a valid one-way latency.
- Delivery = distinct sequence numbers received / messages sent. p50/p95 use the nearest-rank method ([stats.py](stats.py)).
- Runs are interleaved by repetition (rep 1 of the whole matrix, then rep 2, ...), so host load drift falls evenly on all cells.
- Host: a shared 10-core Apple M4 machine running Docker Desktop 29.9.2 with other unrelated containers, so background load may widen the ranges. Week 1 ran on 2026-12-10, 18:26-20:05; week 2 on 2026-12-10, 20:14-21:06 (1-minute load average 5.08 at start, 5.14 at end, see [raw_week2/load.txt](raw_week2/load.txt)).

## Week 1 results

Uniform loss on the talker egress only. Each cell shows the min-max over 3 runs of 60 s (1200 messages each). Per-run numbers are in [out/results.json](out/results.json). Raw per-run JSON for week 1 is not included in this repository.

| Middleware | QoS | Loss | p50 (ms) | p95 (ms) | Delivered |
|---|---|---|---|---|---|
| Fast DDS | reliable | 0 % | 5.4-6.1 | 6.9-8.3 | 100 % |
| Fast DDS | reliable | 1 % | 5.4-6.7 | 15.8-75.2 | 100 % |
| Fast DDS | reliable | 5 % | 5.5-6.1 | **223.9-320.9** | 99.9-100 % |
| Fast DDS | reliable | 20 % | 27.5-72.5 | 420.6-422.5 | 97.5-98.9 % |
| Fast DDS | best_effort | 0 % | 5.3-5.8 | 6.1-8.6 | 100 % |
| Fast DDS | best_effort | 1 % | 5.3-5.7 | 6.5-8.5 | 98.1-99.5 % |
| Fast DDS | best_effort | 5 % | 5.1-5.4 | 5.5-7.1 | **93.4-95.2 %** |
| Fast DDS | best_effort | 20 % | 5.2-5.4 | 7.1-7.9 | 73.2-81.0 % |
| Cyclone DDS | reliable | 0 % | 5.1-5.3 | 5.6-6.9 | 100 % |
| Cyclone DDS | reliable | 1 % | 5.1-5.5 | 5.6-8.1 | 100 % |
| Cyclone DDS | reliable | 5 % | 5.4-5.9 | **13.7-60.4** | 100 % |
| Cyclone DDS | reliable | 20 % | 5.9-7.2 | 164.3-210.4 | 99.8-100 % |
| Cyclone DDS | best_effort | 0 % | 5.3-6.5 | 5.9-7.7 | 99.9-100 % |
| Cyclone DDS | best_effort | 1 % | 5.2-5.5 | 6.3-8.0 | 98.3-99.3 % |
| Cyclone DDS | best_effort | 5 % | 5.3-6.9 | 6.0-8.1 | 94.8-95.8 % |
| Cyclone DDS | best_effort | 20 % | 5.3-5.9 | 6.4-8.0 | 75.9-81.2 % |
| Zenoh | reliable | 0 % | 5.5-6.3 | 7.5-8.2 | 100 % |
| Zenoh | reliable | 1 % | 5.5-5.6 | 8.0-8.4 | 100 % |
| Zenoh | reliable | 5 % | 5.6-5.8 | 13.2-60.5 | 100 % |
| Zenoh | reliable | 20 % | 7.3-11.9 | 385.2-647.7 | 95.4-97.4 % |
| Zenoh | best_effort | 0 % | 5.6-5.9 | 7.7-8.6 | 100 % |
| Zenoh | best_effort | 1 % | 5.4-6.0 | 7.3-8.0 | 100 % |
| Zenoh | best_effort | 5 % | 5.7-6.3 | 28.7-60.3 | **100 %** |
| Zenoh | best_effort | 20 % | 6.7-8.6 | 446.4-621.3 | 95.9-97.6 % |

Pre-registered test (met): at 5 % loss the min-max ranges do not overlap for Fast DDS reliable p95 (224-321 ms) versus Cyclone DDS reliable (14-60 ms) and Zenoh reliable (13-61 ms), nor for DDS best_effort delivery (93.4-95.8 %) versus Zenoh best_effort (100 %). At 20 % loss Cyclone DDS reliable p95 (164-210 ms) also separates from Fast DDS reliable (421-423 ms).

Interpretation (inference, not isolated): with `KEEP_LAST` depth 10 at 20 Hz the writer keeps only 0.5 s of history, so a sample that needs longer to repair is overwritten. Week 2 tests this and the heartbeat hypothesis.

## Week 2 results

### Design

- Loss applied on eth0 of **both** containers (data and ACK/NACK can be lost), 5 ms delay kept:
  - **L1:** `netem loss 5% delay 5ms`, uniform.
  - **L2:** `netem loss gemodel 1.05% 20% 100% 0% delay 5ms`, simple Gilbert model: p = 1.05 %, r = 20 %, mean loss p/(p+r) = 5 %, mean burst 1/r = 5 packets, per direction.
  - 1000-ping calibration ([raw_week2/](raw_week2/)): one lossy leg L1 5.0 %, L2 5.6 %; both legs L1 11.7 %, L2 7.1 % (theory for both legs: 9.75 %). With 5-packet bursts, 1000 pings contain only about 200 independent loss events, so these numbers scatter widely.
- Configs (64 B, 20 Hz, `KEEP_LAST`, `VOLATILE`):
  - Cyclone DDS reliable, depth 10 (baseline) and depth 100.
  - Fast DDS reliable, depth 10 (baseline) and depth 100.
  - Fast DDS reliable depth 100 with `heartbeatPeriod` 15 ms via [fastdds_profile.xml](fastdds_profile.xml), loaded through `FASTRTPS_DEFAULT_PROFILES_FILE`. The Fast DDS 2.14.7 default is 3 s ([DataWriter XML docs](https://fast-dds.docs.eprosima.com/en/v2.14.7/fastdds/xml_configuration/datawriter.html), read 2026-12-10). 15 ms is below one 50 ms command period.
  - Cyclone DDS best_effort, **each command sent 5 times 10 ms apart** (`ros_probe.py --repeat 5`). All copies carry the same id and the first copy's send time; the receiver keeps the earliest copy (`first_copy` in [stats.py](stats.py)).
  - Zenoh was left out: the client-over-TCP setup with the router in the talker container does not represent Zenoh fairly.
- Sample: 5 runs x 30 s (600 messages) per cell, 60 runs interleaved by repetition.
- Statistics: per-run nearest-rank p50/p95; the table shows the median over 5 runs and the min-max. Delivery is pooled (total delivered / total sent) with a Wilson 95 % lower bound.

### Results

Per-run numbers in [out/results_week2.json](out/results_week2.json); chart in [out/week2.png](out/week2.png).

| Config | Loss | p50 ms, median (min-max) | p95 ms, median (min-max) | Delivered, pooled (per-run min-max) | Wilson 95 % lower | Delivered/sent |
|---|---|---|---|---|---|---|
| Cyclone reliable d10 | L1 | 5.3 (5.3-5.4) | 65.1 (17.3-66.6) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Cyclone reliable d100 | L1 | 5.3 (5.3-5.4) | 66.2 (63.6-67.1) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Fast DDS reliable d10 | L1 | 5.5 (5.4-5.6) | 278.5 (230.4-329.3) | 99.60 % (98.33-100.00) | 99.30 % | 2988/3000 |
| Fast DDS reliable d100 | L1 | 429.4 (281.9-730.0) | 2281.7 (2176.6-3478.3) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Fast DDS heartbeat 15 ms d100 | L1 | 5.4 (5.3-5.5) | 14.3 (8.0-41.2) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Cyclone best_effort repeat 5 | L1 | 5.2 (5.2-5.2) | 15.3 (15.2-15.3) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Cyclone reliable d10 | L2 | 5.3 (5.3-5.3) | 69.8 (6.5-116.9) | 99.43 % (98.17-100.00) | 99.09 % | 2983/3000 |
| Cyclone reliable d100 | L2 | 5.3 (5.3-5.3) | 16.6 (7.3-27.3) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Fast DDS reliable d10 | L2 | 5.4 (5.4-5.5) | 79.5 (78.7-131.9) | 98.97 % (97.67-99.67) | 98.54 % | 2969/3000 |
| Fast DDS reliable d100 | L2 | 5.4 (5.4-5.5) | 1478.6 (1021.0-1779.4) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Fast DDS heartbeat 15 ms d100 | L2 | 5.5 (5.3-5.5) | 11.9 (8.5-445.4) | 100.00 % (100.00-100.00) | 99.87 % | 3000/3000 |
| Cyclone best_effort repeat 5 | L2 | 5.2 (5.2-5.2) | 7.6 (7.4-8.0) | 98.13 % (97.67-98.50) | 97.58 % | 2944/3000 |

### Criterion and hypotheses

- **Pre-registered criterion:** under L2, some config must have median p95 <= 100 ms **and** Wilson lower bound >= 99.9 %. **No config passed.** The two closest (Cyclone reliable d100 and Fast DDS heartbeat 15 ms d100) failed only because 3000/3000 caps the Wilson lower bound at 99.87 %. The criterion was unreachable at this sample size; a follow-up needs at least about 3840 loss-free messages per cell. Fast DDS heartbeat d100 also had one run with p95 445 ms, so its tail is not yet stable.
- **(a) Depth 10 makes reliable lose messages.** Only depth changed, 10 -> 100, under L2: Cyclone delivery 99.43 % -> 100 %, p95 69.8 -> 16.6 ms; Fast DDS 98.97 % -> 100 %, but p95 79.5 -> 1478.6 ms. **Supported for delivery.** With Fast DDS defaults, a deep history converts losses into very long delays (inference: samples wait for the 3 s heartbeat; not checked in Fast DDS source).
- **(b) The Fast DDS latency tail comes from the default heartbeat.** Only heartbeat changed, 3 s -> 15 ms at depth 100: L2 p95 1478.6 -> 11.9 ms, L1 2281.7 -> 14.3 ms, delivery still 100 %. **Supported.** The week 1 advice "avoid Fast DDS reliable" holds only for default settings. The profile being loaded is inferred from the 100x change in p95; Fast DDS logs were not checked.
- **(c) Sending 5 copies on best_effort can replace reliable.** L1: 100 %, p95 15.3 ms. L2: 98.13 %, below even reliable d10 (99.43 %). **Rejected under burst loss.** Five copies span 40 ms, shorter than a 5-packet burst at 20 Hz, so they tend to fall in the same burst (inference, not isolated). Note this config differs from Cyclone reliable d100 in both QoS and depth.
- Two-way loss is harsher than week 1: Fast DDS reliable d10 under L1 delivered 99.60 % (min 98.33 %), versus 99.9-100 % with one-way loss.

## Rerun with 12,000 messages per cell (main result)

### Design (fixed before the run)

- Loss: L2 only, `netem loss gemodel 1.05% 20% 100% 0% delay 5ms` on both containers. 1000-ping check at the start: 6.1 % lost with both legs lossy, 3.8 % with one leg ([raw_rerun/](raw_rerun/)).
- Three cells, all reliable depth 100: Cyclone DDS; Fast DDS with [fastdds_profile.xml](fastdds_profile.xml) (heartbeat 15 ms); Fast DDS with [fastdds_profile_hb50.xml](fastdds_profile_hb50.xml) (heartbeat 50 ms, one 20 Hz period).
- Sample: 5 runs x 120 s (2400 messages per run). Config order rotates by run (`ROTATE=1`: run 1 c1 c2 c3, run 2 c2 c3 c1, ...).
- Bandwidth: talker `/sys/class/net/eth0/statistics/tx_bytes` before and after each run, saved as `raw_rerun/<id>.bytes`. It counts every byte the talker sends during the ~140 s run (data, heartbeats, discovery), not the ACKNACKs sent by the listener.
- Same shared host as above, 2026-12-10 21:13-21:48 (1-minute load average 4.34 at start, 2.03 at end, [raw_rerun/load.txt](raw_rerun/load.txt)).

### Fast DDS profile loading check

A deliberately broken profile (`<sec>zero</sec>`) was given to Fast DDS 2.14.7 through each environment variable ([raw_rerun/profile_check/log.txt](raw_rerun/profile_check/log.txt)):

- `FASTRTPS_DEFAULT_PROFILES_FILE`: Fast DDS reports an `XMLPARSER Error`, so this variable is read.
- `FASTDDS_DEFAULT_PROFILES_FILE`: no error, so 2.14.7 ignores it (the name is for Fast DDS 3.x). `run_week2.sh` now sets both.
- Both real profiles load through `FASTRTPS_` without errors. The heartbeat value actually in use was not logged; the p95 change with heartbeat is consistent with it.

### Results

Per-run numbers in [out/results_rerun.json](out/results_rerun.json). The chart is regenerated by the analysis command below (needs `matplotlib`).

![Rerun: p95 latency per run and pooled delivery](out/rerun.png)

| Cell (L2, reliable d100) | p50 median (ms) | p95 median (ms) | p95 min-max (ms) | Delivered/sent | Wilson 95 % lower | Talker bytes per run, median |
|---|---|---|---|---|---|---|
| Cyclone DDS | 6.5 | **18.4** | 8.5-119.6 | 12000/12000 | 99.97 % | 532,027 |
| Fast DDS heartbeat 15 ms | 6.1 | **31.9** | 13.5-40.7 | 12000/12000 | 99.97 % | 1,471,584 |
| Fast DDS heartbeat 50 ms | 5.6 | **54.6** | 28.2-100.3 | 12000/12000 | 99.97 % | 1,049,706 |

- Per-run p95, runs 1-5: Cyclone 8.5, 119.6, 18.4, 17.6, 76.5 ms; heartbeat 15 ms 13.5, 40.7, 17.6, 31.9, 37.7 ms; heartbeat 50 ms 67.5, 38.1, 54.6, 100.3, 28.2 ms.
- Criterion met by all three cells. Failed runs: 0/15.
- The median hides the tail: Cyclone has the best median but 2/5 runs above 70 ms; the 15 ms heartbeat has a worse median but every run <= 40.7 ms. With 5 runs per cell this ranking of tails is not yet firm.
- Fast DDS heartbeat 15 ms had p95 11.9 ms in week 2 and 31.9 ms here. The runs differ in duration (30 vs 120 s) and background load, so compare configs only within one rotated run.
- Bandwidth: the 15 ms heartbeat sends about 2.8x Cyclone and 1.4x the 50 ms heartbeat. Small for a 64 B topic at 20 Hz; not tested with large topics.

## Recommended configuration

These are conditional recommendations from netem emulation (5 ms base delay, uniform or Gilbert loss), not from real Wi-Fi.

- **Split by message type rather than choosing one middleware:**
  - Velocity commands (newer replaces older): best_effort, with a watchdog on the robot that stops when commands stop arriving. p95 stays under 9 ms; at 20 % loss 19-27 % of messages are lost.
  - Must-arrive commands (emergency stop, mode change): reliable with history depth >= 100, plus an application-level acknowledgement. On Fast DDS also shorten `heartbeatPeriod` (15 ms tested); Cyclone DDS needed no tuning here.
- On Fast DDS, set the profile with `FASTRTPS_DEFAULT_PROFILES_FILE` on 2.x (Jazzy); `FASTDDS_DEFAULT_PROFILES_FILE` is silently ignored there.
- **Do not** run Fast DDS reliable with a large depth and the default 3 s heartbeat (p95 1.5-2.3 s in week 2).
- At ~0-1 % uniform loss any middleware works; Fast DDS reliable at defaults already showed p95 16-75 ms at 1 %.
- At 20 % uniform loss, Zenoh in client-over-TCP mode had p95 385-648 ms and still lost 2-5 %; Zenoh peer mode over UDP was not tested.

## Limitations

- Emulated loss with `tc netem` inside Docker Desktop on one machine, not real Wi-Fi. No jitter, roaming or rate adaptation.
- Week 1 dropped packets only on the talker egress (ACK/NACK not lost); week 2 dropped in both directions.
- Every link has a 5 ms added delay, so latency floors are about 5 ms.
- Small samples: n = 3 (week 1) and n = 5 (week 2 and rerun). Week 2 sample size cannot support a >= 99.9 % delivery claim; the rerun (12,000 per cell) can, but only for the three L2 cells it tested.
- Shared host with other containers; ranges may be widened by background load.
- Zenoh ran only in client mode over TCP with the router co-located with the talker.
- Not measured: 100 KB topics, Zenoh peer over UDP, real Wi-Fi, other heartbeat values.
- Week 1 raw per-run JSON is not shipped; only the aggregated [out/results.json](out/results.json) (which keeps every run's summary).
- Failures: 0/72 (week 1), 0/60 (week 2) and 0/15 (rerun) runs failed. Issues fixed during small pilot runs before the main matrices: macOS bash 3.2 has no associative arrays; Zenoh peer mode received 0/100 messages; starting the router with `nohup ... &` inside `docker exec` broke client sessions, replaced with `docker exec -d` plus a 4 s wait.

## Reproduce

Requires Docker (Docker Desktop on macOS works) and, for the analysis, Python 3.10+ (`matplotlib` only for the week 2 chart).

```sh
docker build -t ddsbench-ros2:week1 .
docker network create ddsbench-ros2-net
./run_matrix.sh 3 60                  # week 1: 72 runs, about 100 min
python3 -I analyze.py raw out
./run_week2.sh 5 30                   # week 2: 60 runs plus ping calibration, about 52 min
python3 -I analyze_week2.py raw_week2 out
CONFIGS_OVERRIDE="cyc_rel_d100 fast_hb_d100 fast_hb50_d100" LOSS_MODELS=L2 RAW_NAME=raw_rerun ROTATE=1 \
  ./run_week2.sh 5 120                # rerun: 15 runs, about 36 min
python3 -I analyze_week2.py raw_rerun out --rerun
```

- `run_matrix.sh <reps> <duration_s> "<middlewares>" "<qos list>" "<loss % list>"`; defaults `3 60 "fastdds cyclonedds zenoh" "reliable best_effort" "0 1 5 20"`.
- `run_week2.sh <reps> <duration_s>`; optional env `CONFIGS_OVERRIDE` (subset of configs), `LOSS_MODELS` (default `"L1 L2"`), `RAW_NAME` (default `raw_week2`), `ROTATE=1` (rotate config order per rep).
- Unit tests (pure Python, no ROS or Docker): `python3 -m pytest -q tests` or `python3 -I -m unittest discover -s tests`.

## Related work and what is new

Checked 2026-12-10.

- [arXiv:2508.11366](https://arxiv.org/abs/2508.11366) (2025-08-15) tunes the Fast DDS heartbeat over lossy wireless links (default 3 s; recommends a period tied to the publish rate) and reports delivery ratio versus packet error rate, without latency percentiles. **The finding that a short heartbeat helps Fast DDS reliable is therefore not new here; this repo confirms it under bursty loss.**
- Zhang et al., [arXiv:2309.07496](https://arxiv.org/abs/2309.07496) (J. Intell. Robot. Syst., 2024): compares Cyclone DDS, Zenoh and MQTT over Ethernet, Wi-Fi and 4G without controlled loss injection; reports means only and no Fast DDS tuning.
- [arXiv:2407.03091](https://arxiv.org/abs/2407.03091): ROS 2 over mesh Wi-Fi; no p95.
- [arXiv:2505.02734](https://arxiv.org/abs/2505.02734): Fast DDS versus Zenoh over Ethernet.
- **What is new here:** p95/tail latency under controlled bursty (Gilbert-Elliott via `netem`) loss in both directions, side by side for Cyclone DDS and Fast DDS configurations, with talker byte overhead, per-run raw data and reproducible scripts; plus the observation that Fast DDS 2.14.7 ignores `FASTDDS_DEFAULT_PROFILES_FILE`. This is still emulated loss, not real Wi-Fi.

## License

MIT, see [LICENSE](LICENSE).
