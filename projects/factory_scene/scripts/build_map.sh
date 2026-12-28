#!/bin/bash
# Draw the map of the factory: start the scene with slam_toolbox, drive once around, save the picture.
# Usage: scripts/build_map.sh [OUT_PREFIX]      (default maps/factory -> maps/factory.pgm and .yaml)
# Takes about 2 minutes. GUI=true shows the Gazebo window.
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd); OUT=${1:-$HERE/maps/factory}; LOG=/tmp/factory_logs; mkdir -p "$LOG"
set +u; source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash; set -u
# Our own Gazebo and ROS 2 "channel", so an open Gazebo window is neither disturbed nor in the way.
export GZ_PARTITION=factory_map ROS_DOMAIN_ID=41 ROS_LOG_DIR=$LOG
setsid ros2 launch "$HERE/launch/factory.launch.py" mode:=slam gui:="${GUI:-false}" > "$LOG/map_launch.log" 2>&1 &
LAUNCH=$!
trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 5; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
sleep 12
python3 "$HERE/scripts/drive_for_map.py" || { echo "the mapping drive failed, see $LOG/map_launch.log"; exit 1; }
sleep 4      # slam_toolbox updates the map every 2 s
ros2 run nav2_map_server map_saver_cli -f "$LOG/raw_map" --ros-args -p use_sim_time:=true -p save_map_timeout:=10.0 > "$LOG/map_saver.log" 2>&1
grep -q "Map saved successfully" "$LOG/map_saver.log" || { echo "saving failed, see $LOG/map_saver.log"; exit 1; }
python3 "$HERE/scripts/finish_map.py" "$LOG/raw_map.yaml" "$OUT" || { echo "a wall is missing on the map: $OUT.pgm"; exit 1; }
echo "saved $OUT.pgm and $OUT.yaml"
