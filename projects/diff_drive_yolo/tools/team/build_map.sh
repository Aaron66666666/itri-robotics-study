#!/bin/bash
# Build the room map with slam_toolbox (nobody around), save it as maps/room.{yaml,pgm}.
# Usage: build_map.sh [OUT_PREFIX]
T=$(cd "$(dirname "$0")" && pwd); WS=$(cd "$T/../.." && pwd); cd "$WS"
OUT=${1:-$WS/maps/room}
source /opt/ros/jazzy/setup.bash; source install/setup.bash
export ROS_HOME=/tmp/ros-home ROS_LOG_DIR=/tmp/ros-log
PAT="[g]z sim|[p]arameter_bridge|[s]lam_toolbox|[s]tatic_transform_publisher|[v]ehicle_nav.launch"
pkill -f "$PAT"; sleep 2
setsid timeout 200 gz sim -s -r --headless-rendering worlds/diff_drive_camera_cup_person_lidar_room.sdf > /tmp/ros-log/map_gz.log 2>&1 &
sleep 6
python3 "$T/walk_person.py" -- 0 1 "20,20" > /dev/null 2>&1      # the parked person must not be mapped
setsid timeout 170 ros2 launch robot_control vehicle_nav.launch.py mode:=slam > /tmp/ros-log/map_launch.log 2>&1 &
sleep 12
# forward 0.6 m, back 2.6 m, forward 2 m (the pillar beside the start is too close to turn in place)
python3 "$T/drive.py" "0.0,0,2;0.15,0,4;0.0,0,2;-0.15,0,17;0.0,0,2;0.15,0,13;0.0,0,3"
sleep 4
ros2 run nav2_map_server map_saver_cli -f "$OUT" --ros-args -p use_sim_time:=true -p save_map_timeout:=10.0 > /tmp/ros-log/map_saver.log 2>&1
tail -2 /tmp/ros-log/map_saver.log
pkill -INT -f "[v]ehicle_nav.launch"; sleep 3; pkill -f "$PAT"; sleep 2; pkill -9 -f "$PAT"
ls -la "$OUT".yaml "$OUT".pgm
