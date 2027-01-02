#!/bin/bash
# Open the small factory with arm, vehicle and the people who take what arrives. Closing the Gazebo window ends everything.
# Usage: scripts/start.sh [gui:=false]
source "$(dirname "$0")/env.sh"
~/train_venv/bin/python "$WORK/scripts/people.py" &
trap 'kill $! 2>/dev/null' EXIT
ros2 launch "$HERE/launch/cell.launch.py" "$@"
