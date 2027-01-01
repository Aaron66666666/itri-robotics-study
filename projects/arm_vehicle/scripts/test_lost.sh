#!/bin/bash
# The bottle disappears, or its scale does, while the vehicle drives, in Gazebo: see scripts/lost.py. About 4 minutes, no window.
# Usage: scripts/test_lost.sh NAME [CHANNEL]      Result: docs/evidence/NAME.json
source "$(dirname "$0")/env.sh"; NAME=$1 CHANNEL=${2:-43}
open_cell "$CHANNEL"
python3 "$HERE/scripts/lost.py" "$HERE/docs/evidence/$NAME.json"
