#!/bin/bash
# 停 while the arm works and while the vehicle drives, in Gazebo: see scripts/stop.py. About 5 minutes, no window.
# Usage: scripts/test_stop.sh NAME [CHANNEL]      Result: docs/evidence/NAME.json
source "$(dirname "$0")/env.sh"; NAME=$1 CHANNEL=${2:-43}
open_cell "$CHANNEL"
python3 "$HERE/scripts/stop.py" "$HERE/docs/evidence/$NAME.json"
