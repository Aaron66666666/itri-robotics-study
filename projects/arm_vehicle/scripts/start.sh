#!/bin/bash
# Open the small factory with the vehicle and the arm. Closing the Gazebo window ends everything.
# Usage: scripts/start.sh [gui:=false]
source "$(dirname "$0")/env.sh"
exec ros2 launch "$HERE/launch/cell.launch.py" "$@"
