#!/bin/bash
# Twelve Chinese commands to the vehicle in Gazebo, or six with several places (--two), graded by code. Needs Ollama;
# no window; about 4 minutes.
# Usage: scripts/test_commands.sh NAME CHANNEL [--model MODEL] [--two]       CHANNEL: a number 42-99
# Result: docs/evidence/NAME.json, logs in /tmp/factory_logs
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd); NAME=$1; CH=$2; shift 2; LOG=/tmp/factory_logs; mkdir -p "$LOG"
set +u; source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash; set -u
export GZ_PARTITION=factory_test_$CH ROS_DOMAIN_ID=$CH ROS_LOG_DIR=$LOG
setsid ros2 launch "$HERE/launch/factory.launch.py" gui:=false > "$LOG/$NAME.launch.log" 2>&1 &
LAUNCH=$!
trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 5; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
sleep 10
~/train_venv/bin/python "$HERE/scripts/test_commands.py" "$HERE/docs/evidence/$NAME.json" "$@"
