# Sourced by the other scripts: ROS 2, the arm's packages, the vehicle's packages, and where the logs go.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); PROJECTS=$(cd "$HERE/.." && pwd)
export ANY_SITE_LOG=${ANY_SITE_LOG:-/tmp/arm_vehicle}; mkdir -p "$ANY_SITE_LOG"
source "$PROJECTS/tm5s_gazebo_pick_place/scripts/env.sh"; source ~/robot_ws/install/setup.bash

# open_cell CHANNEL [launch arguments]: both machines without a window, in their own channel. Waits until MoveIt and the
# three controllers of the arm are ready. Everything it started ends with the script.
open_cell() {
  local channel=$1 log=$ANY_SITE_LOG/cell.launch.log; shift
  export GZ_PARTITION=arm_vehicle_$channel ROS_DOMAIN_ID=$channel ROS_LOG_DIR=$ANY_SITE_LOG
  setsid ros2 launch "$HERE/launch/cell.launch.py" gui:="${GUI:-false}" "$@" > "$log" 2>&1 &
  LAUNCH=$!
  trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 6; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
  for _ in $(seq 120); do
    [ "$(grep -c "Configured and activated" "$log")" -ge 3 ] && grep -q "You can start planning now" "$log" && break
    sleep 1
  done
  grep -q "You can start planning now" "$log" || { echo "the arm is not ready, see $log"; exit 1; }
  sleep 3
}
