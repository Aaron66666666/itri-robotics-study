#!/bin/bash
# One Nav2 trial in the room world from a given vehicle start.
# Usage: run_nav_trial.sh NAME MODEL_X MODEL_Y MODEL_YAW OUT_DIR [TEAM(false|true)] [DETOUR(true|false)]
#   PERSON=x,y puts the test person there for the whole run (default: far away).
#   WALKIN="sx,sy ex,ey trigger_m": instead, the person waits at s and walks to e
#     (then stands) when the vehicle axle comes within trigger_m of e (walk_in_person.py).
#   GOAL="x y yaw" (base_link) overrides the goal; PARAMS=file picks the Nav2 params
#     (e.g. config/nav2_vehicle_smac.yaml for the Smac Hybrid-A* planner).
#   With the team on, /team/prediction and /team/tracks go to OUT/NAME.pred.txt / .tracks.txt.
#   start = the vehicle_blue MODEL pose in the world; the goal is in front of the cup table.
T=$(cd "$(dirname "$0")" && pwd); WS=$(cd "$T/../.." && pwd); cd "$WS"
NAME=$1; MX=$2; MY=$3; MYAW=$4; OUT=$5; TEAM=${6:-false}; DETOUR=${7:-true}; PERSON=${PERSON:-20,20}
GOAL=${GOAL:-"1.805 2.0 0.0"}   # base_link (wheel axle) pose: front bumper (axle + 0.30) 0.35 m before the table (x 2.45)
mkdir -p "$OUT"
source /opt/ros/jazzy/setup.bash; source install/setup.bash
export ROS_HOME=/tmp/ros-home ROS_LOG_DIR=/tmp/ros-log
PAT="[g]z sim|[p]arameter_bridge|[s]tatic_transform_publisher|[v]ehicle_nav.launch|[n]av2_|[c]ontroller_server|[p]lanner_server|[b]t_navigator|[a]mcl|[m]ap_server|[l]ifecycle_manager|[c]md_relay|[t]eam_tracker|[t]eam_predictor|[t]eam_commander|[n]av_trial.py"
pkill -f "$PAT"; sleep 2; pkill -9 -f "$PAT"; sleep 1
WORLD=/tmp/nav_world_$NAME.sdf
sed "s|<pose>0 2 0.325 0 -0 0</pose>|<pose>$MX $MY 0.325 0 0 $MYAW</pose>|" worlds/diff_drive_camera_cup_person_lidar_room.sdf > $WORLD
grep -q "<pose>$MX $MY 0.325 0 0 $MYAW</pose>" $WORLD || { echo "start pose not set"; exit 1; }
setsid timeout 260 gz sim -s -r --headless-rendering $WORLD > "$OUT/$NAME.gz.log" 2>&1 &
sleep 6
python3 "$T/walk_person.py" -- 0 1 "$PERSON" > /dev/null 2>&1
PARAMS_ARG=""; [ -n "${PARAMS:-}" ] && PARAMS_ARG="params:=$PARAMS"
setsid timeout 240 ros2 launch robot_control vehicle_nav.launch.py mode:=nav map:=$WS/maps/room.yaml team:=$TEAM detour:=$DETOUR \
  static_map:=$WS/maps/room.yaml $PARAMS_ARG > "$OUT/$NAME.launch.log" 2>&1 &
if [ "$TEAM" = "true" ]; then   # what the team saw and decided, for diagnosis
  timeout 235 ros2 topic echo /team/prediction std_msgs/msg/String --field data > "$OUT/$NAME.pred.txt" 2>/dev/null &
  timeout 235 ros2 topic echo /team/tracks std_msgs/msg/String --field data > "$OUT/$NAME.tracks.txt" 2>/dev/null &
fi
if [ -n "${WALKIN:-}" ]; then
  read WS_ WE_ WT_ <<< "$WALKIN"
  timeout 235 python3 "$T/walk_in_person.py" -- "$WS_" "$WE_" "$WT_" "$OUT/$NAME.walkin.csv" > "$OUT/$NAME.walkin.json" 2>&1 &
fi
sleep 15
# base_link start = model pose + 0.554 m along the heading (the wheel axle)
read SX SY < <(python3 -c "import math; print($MX + 0.554*math.cos($MYAW), $MY + 0.554*math.sin($MYAW))")
timeout 200 python3 "$T/nav_trial.py" $SX $SY $MYAW $GOAL "$OUT/$NAME" 2>"$OUT/$NAME.trial.err" | tail -1
pkill -INT -f "[w]alk_in_person.py"; pkill -INT -f "[t]opic echo /team/"; sleep 1
pkill -INT -f "[v]ehicle_nav.launch"; sleep 4; pkill -f "$PAT"; sleep 2; pkill -9 -f "$PAT"
rm -f $WORLD
