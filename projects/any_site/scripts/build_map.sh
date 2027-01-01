#!/bin/bash
# Draw the map of a site: open it with slam_toolbox, drive through every room, save the picture, check it.
# Usage: scripts/build_map.sh SITE          about 4 minutes; GUI=true shows the Gazebo window
source "$(dirname "$0")/env.sh"; SITE=$1
open_site "$SITE" 41 mode:=slam
python3 "$HERE/scripts/drive_for_map.py" "$SITE" || { echo "the mapping drive failed, see $ANY_SITE_LOG/$SITE.launch.log"; exit 1; }
sleep 4      # slam_toolbox updates the map every 2 s
RAW=$ANY_SITE_LOG/${SITE}_raw
ros2 run nav2_map_server map_saver_cli -f "$RAW" --ros-args -p use_sim_time:=true -p save_map_timeout:=10.0 > "$ANY_SITE_LOG/map_saver.log" 2>&1
grep -q "Map saved successfully" "$ANY_SITE_LOG/map_saver.log" || { echo "saving failed, see $ANY_SITE_LOG/map_saver.log"; exit 1; }
python3 "$HERE/scripts/make_maps.py" "$SITE" "$RAW.yaml"
