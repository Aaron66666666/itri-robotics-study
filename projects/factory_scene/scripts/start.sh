#!/bin/bash
# Terminal 1: open the factory with the vehicle and its navigation. Closing the Gazebo window ends everything.
# Usage: scripts/start.sh [rviz:=true] [gui:=false]
HERE=$(cd "$(dirname "$0")/.." && pwd)
source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash
exec ros2 launch "$HERE/launch/factory.launch.py" "$@"
