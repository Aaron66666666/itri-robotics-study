#!/bin/bash
# Terminal 1: open a site with the vehicle and its navigation. Closing the Gazebo window ends everything.
# Usage: scripts/start.sh SITE [rviz:=true] [gui:=false]
source "$(dirname "$0")/env.sh"; SITE=$1; shift
exec ros2 launch "$HERE/launch/site.launch.py" site:="$SITE" "$@"
