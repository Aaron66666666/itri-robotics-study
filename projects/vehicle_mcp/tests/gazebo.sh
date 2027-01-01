#!/bin/bash
# The MCP server with the vehicle in Gazebo: an MCP client drives it, Gazebo's true position is the judge. No window,
# no language model, about 6 minutes.
# Usage: tests/gazebo.sh NAME CHANNEL       CHANNEL: a number 42-99      Result: evidence/NAME.json, logs in /tmp/factory_logs
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd); NAME=$1; CH=$2; export ROS_LOG_DIR=/tmp/factory_logs; mkdir -p "$ROS_LOG_DIR"
set +u; source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash; set -u
export GZ_PARTITION=factory_test_$CH ROS_DOMAIN_ID=$CH
exec ~/mcp_venv/bin/python "$HERE/tests/gazebo.py" "$HERE/evidence/$NAME.json" "$ROS_LOG_DIR/$NAME.launch.log"
