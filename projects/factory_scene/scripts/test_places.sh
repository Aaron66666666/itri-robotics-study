#!/bin/bash
# Start the factory without a window in its own channel, drive a tour with scripts/test_places.py, stop everything.
# Usage: scripts/test_places.sh NAME CHANNEL PLACE PLACE ...      CHANNEL: a number 42-99, different for parallel runs
# Result: docs/evidence/NAME.json, logs in /tmp/factory_logs
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd); NAME=$1; CH=$2; shift 2; LOG=/tmp/factory_logs; mkdir -p "$LOG"
set +u; source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash; set -u
export GZ_PARTITION=factory_test_$CH ROS_DOMAIN_ID=$CH ROS_LOG_DIR=$LOG
setsid ros2 launch "$HERE/launch/factory.launch.py" gui:=false > "$LOG/$NAME.launch.log" 2>&1 &
LAUNCH=$!
trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 5; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
sleep 10
python3 "$HERE/scripts/test_places.py" "$HERE/docs/evidence/$NAME.json" "$@"
