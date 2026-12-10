#!/usr/bin/env bash
# Runs the middleware x QoS x loss matrix with Docker Desktop. Usage:
#   run_matrix.sh <reps> <duration_s> "<middlewares>" "<qos list>" "<loss list>"
# Raw JSON per run goes to ./raw/. Two containers only (talker carries netem and the Zenoh router).
set -u
export PATH=/usr/local/bin:$PATH
REPS=${1:-3}; DUR=${2:-60}; MWS=${3:-"fastdds cyclonedds zenoh"}; QOSES=${4:-"reliable best_effort"}; LOSSES=${5:-"0 1 5 20"}
NETEM_DELAY=5ms   # base one-way delay on the talker egress, a typical Wi-Fi hop
IMG=ddsbench-ros2:week1; NET=ddsbench-ros2-net; TX=ddsbench-ros2-tx; RX=ddsbench-ros2-rx
HERE=$(cd "$(dirname "$0")" && pwd); mkdir -p "$HERE/raw"
rmw_of() { case $1 in fastdds) echo rmw_fastrtps_cpp;; cyclonedds) echo rmw_cyclonedds_cpp;; zenoh) echo rmw_zenoh_cpp;; esac; }  # macOS bash 3.2: no assoc arrays
cleanup() { docker rm -f $TX $RX >/dev/null 2>&1; }
trap cleanup EXIT
OPTS=(--rm -d --network $NET --cpus 1 --memory 1g -v "$HERE:/work")
docker run "${OPTS[@]}" --cap-add NET_ADMIN --name $TX $IMG sleep infinity >/dev/null
docker run "${OPTS[@]}" --name $RX $IMG sleep infinity >/dev/null
ros() { local c=$1 mw=$2; shift 2
  local env="source /opt/ros/jazzy/setup.bash; export RMW_IMPLEMENTATION=$(rmw_of $mw) ROS_DOMAIN_ID=42;"
  # Zenoh: both nodes in client mode via the router in the talker container (peer mode advertised loopback only)
  [ "$mw" = zenoh ] && env+=" export ZENOH_CONFIG_OVERRIDE='mode=\"client\";connect/endpoints=[\"tcp/$TX:7447\"]';"
  docker exec "$c" bash -c "$env $*"; }
for rep in $(seq 1 "$REPS"); do for mw in $MWS; do for qos in $QOSES; do for loss in $LOSSES; do
  id="${mw}_${qos}_l${loss}_r${rep}"; echo "$(date +%T) $id"
  docker exec $TX tc qdisc replace dev eth0 root netem loss "${loss}%" delay $NETEM_DELAY
  if [ "$mw" = zenoh ]; then  # detached exec so the router outlives the exec call; 4 s covers its startup
    docker exec -d $TX bash -c "source /opt/ros/jazzy/setup.bash; ros2 run rmw_zenoh_cpp rmw_zenohd >/tmp/zenohd.log 2>&1"; sleep 4; fi
  ros $RX $mw "python3 /work/ros_probe.py listen --qos $qos --duration $DUR --out /work/raw/$id.rx.json" &
  LPID=$!; sleep 2
  ros $TX $mw "python3 /work/ros_probe.py talk --qos $qos --duration $DUR --out /work/raw/$id.tx.json" || echo "FAIL talk $id"
  wait $LPID || echo "FAIL listen $id"
  [ "$mw" = zenoh ] && docker exec $TX pkill -f rmw_zenohd
  docker exec $TX pkill -f ros2-daemon >/dev/null 2>&1; docker exec $RX pkill -f ros2-daemon >/dev/null 2>&1
done; done; done; done
echo DONE
