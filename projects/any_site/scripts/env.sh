# Sourced by the other scripts: ROS 2, this project's folder and where the logs go.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export ANY_SITE_LOG=${ANY_SITE_LOG:-/tmp/any_site}; mkdir -p "$ANY_SITE_LOG"
source /opt/ros/jazzy/setup.bash; source ~/robot_ws/install/setup.bash

# open_site SITE CHANNEL [launch arguments]: start the site without a window in its own channel, so that an open
# Gazebo window is neither disturbed nor in the way. Everything it started ends with the script.
open_site() {
  local site=$1 channel=$2; shift 2
  export GZ_PARTITION=any_site_$channel ROS_DOMAIN_ID=$channel ROS_LOG_DIR=$ANY_SITE_LOG
  setsid ros2 launch "$HERE/launch/site.launch.py" site:="$site" gui:="${GUI:-false}" "$@" > "$ANY_SITE_LOG/$site.launch.log" 2>&1 &
  LAUNCH=$!
  trap 'kill -INT -- -$LAUNCH 2>/dev/null; sleep 5; kill -KILL -- -$LAUNCH 2>/dev/null' EXIT
  sleep 10
}
