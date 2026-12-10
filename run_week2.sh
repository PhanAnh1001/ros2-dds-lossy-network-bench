#!/usr/bin/env bash
# Week 2 matrix: 6 configs x 2 loss models (netem on BOTH containers) x reps.
#   run_week2.sh <reps> <duration_s>
# Optional env (rerun): CONFIGS_OVERRIDE, LOSS_MODELS (default "L1 L2"), RAW_NAME (default raw_week2),
# ROTATE=1 rotates config order by rep (rep 1: c1 c2 c3, rep 2: c2 c3 c1, ...).
# Every run also logs talker eth0 tx_bytes before/after to <id>.bytes.
# Raw JSON goes to ./raw_week2/, ping calibration to ./raw_week2/ping_*.txt, host load to load.txt.
set -u
export PATH=/usr/local/bin:$PATH
REPS=${1:-5}; DUR=${2:-30}
NETEM_DELAY=5ms  # same base one-way delay as week 1
# L1: uniform 5 %. L2: simple Gilbert (1-h=100 %, 1-k=0 %): mean loss p/(p+r)=1.05/21.05=5 %,
# mean burst 1/r = 5 packets. Same model on each direction.
LOSS_L1="loss 5%"; LOSS_L2="loss gemodel 1.05% 20% 100% 0%"
CONFIGS=${CONFIGS_OVERRIDE:-"cyc_rel_d10 cyc_rel_d100 fast_rel_d10 fast_rel_d100 fast_hb_d100 cyc_be_rep5"}
IMG=ddsbench-ros2:week1; NET=ddsbench-ros2-net; TX=ddsbench-ros2-tx; RX=ddsbench-ros2-rx
LOSS_MODELS=${LOSS_MODELS:-"L1 L2"}; RAW_NAME=${RAW_NAME:-raw_week2}; ROTATE=${ROTATE:-0}
HERE=$(cd "$(dirname "$0")" && pwd); RAW="$HERE/$RAW_NAME"; mkdir -p "$RAW"
loss_of() { case $1 in L1) echo "$LOSS_L1";; L2) echo "$LOSS_L2";; esac; }
# config -> "rmw qos depth repeat profile"  (macOS bash 3.2: no assoc arrays)
spec_of() { case $1 in
  cyc_rel_d10) echo "rmw_cyclonedds_cpp reliable 10 1 -";;
  cyc_rel_d100) echo "rmw_cyclonedds_cpp reliable 100 1 -";;
  fast_rel_d10) echo "rmw_fastrtps_cpp reliable 10 1 -";;
  fast_rel_d100) echo "rmw_fastrtps_cpp reliable 100 1 -";;
  fast_hb_d100) echo "rmw_fastrtps_cpp reliable 100 1 /work/fastdds_profile.xml";;
  fast_hb50_d100) echo "rmw_fastrtps_cpp reliable 100 1 /work/fastdds_profile_hb50.xml";;
  cyc_be_rep5) echo "rmw_cyclonedds_cpp best_effort 10 5 -";;
esac; }
cleanup() { docker rm -f $TX $RX >/dev/null 2>&1; }
trap cleanup EXIT
echo "start $(date '+%F %T') $(uptime)" >> "$RAW/load.txt"
OPTS=(--rm -d --network $NET --cpus 1 --memory 1g --cap-add NET_ADMIN -v "$HERE:/work")
docker run "${OPTS[@]}" --name $TX $IMG sleep infinity >/dev/null
docker run "${OPTS[@]}" --name $RX $IMG sleep infinity >/dev/null
netem() { for c in $TX $RX; do docker exec $c tc qdisc replace dev eth0 root netem $1 delay $NETEM_DELAY; done; }
# calibration: 1000 pings per model, both directions lossy (round trip loses on either leg)
for m in $LOSS_MODELS; do netem "$(loss_of $m)"
  docker exec $TX ping -q -c 1000 -i 0.02 $RX > "$RAW/ping_${m}_both.txt" 2>&1
  docker exec $RX tc qdisc replace dev eth0 root netem delay $NETEM_DELAY  # one lossy leg only
  docker exec $TX ping -q -c 1000 -i 0.02 $RX > "$RAW/ping_${m}_one.txt" 2>&1; done
rotated() { local k=$1 a=($CONFIGS); local n=${#a[@]} i; for i in $(seq 0 $((n-1))); do echo -n "${a[$(((i+k)%n))]} "; done; }
for rep in $(seq 1 "$REPS"); do order=$CONFIGS; [ "$ROTATE" = 1 ] && order=$(rotated $((rep-1)))
for m in $LOSS_MODELS; do netem "$(loss_of $m)"; for cfg in $order; do
  read -r rmw qos depth repeat prof <<< "$(spec_of $cfg)"
  id="${cfg}_${m}_r${rep}"; echo "$(date +%T) $id"
  env="source /opt/ros/jazzy/setup.bash; export RMW_IMPLEMENTATION=$rmw ROS_DOMAIN_ID=42;"
  # Fast DDS 2.x reads FASTRTPS_*, 3.x reads FASTDDS_*; set both so the profile follows the image
  [ "$prof" != - ] && env+=" export FASTRTPS_DEFAULT_PROFILES_FILE=$prof FASTDDS_DEFAULT_PROFILES_FILE=$prof;"
  args="--qos $qos --duration $DUR --depth $depth --repeat $repeat"
  b0=$(docker exec $TX cat /sys/class/net/eth0/statistics/tx_bytes)
  docker exec $RX bash -c "$env python3 /work/ros_probe.py listen $args --out /work/$RAW_NAME/$id.rx.json" &
  LPID=$!; sleep 2
  docker exec $TX bash -c "$env python3 /work/ros_probe.py talk $args --out /work/$RAW_NAME/$id.tx.json" || echo "FAIL talk $id"
  wait $LPID || echo "FAIL listen $id"
  echo "$b0 $(docker exec $TX cat /sys/class/net/eth0/statistics/tx_bytes)" > "$RAW/$id.bytes"
  for c in $TX $RX; do docker exec $c pkill -f ros2-daemon >/dev/null 2>&1; done
done; done; done
echo "end $(date '+%F %T') $(uptime)" >> "$RAW/load.txt"
echo DONE
