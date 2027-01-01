#!/bin/bash
# Ask MoveIt for the way between every spot on the table and the tray, without Gazebo: see scripts/plans.py. About a minute.
# Usage: scripts/test_plans.sh NAME [CHANNEL] [ROUNDS]      Result: docs/evidence/NAME.json
source "$(dirname "$0")/env.sh"; NAME=$1; export ROS_DOMAIN_ID=${2:-44} ROS_LOG_DIR=$ANY_SITE_LOG
setsid ros2 launch "$HERE/launch/cell.launch.py" gazebo:=false > "$ANY_SITE_LOG/plans.launch.log" 2>&1 &
LAUNCH=$!
trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 2; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
python3 "$HERE/scripts/plans.py" "$HERE/docs/evidence/$NAME.json" "${3:-3}"
