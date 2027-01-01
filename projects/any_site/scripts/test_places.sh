#!/bin/bash
# Open a site without a window, drive to every place twice, compare with Gazebo's true positions. About 6 minutes.
# Usage: scripts/test_places.sh SITE NAME [CHANNEL] [PLACE ...]     CHANNEL: 42-99, different for parallel runs
# Result: docs/evidence/NAME.json, logs in /tmp/any_site
source "$(dirname "$0")/env.sh"; SITE=$1 NAME=$2 CHANNEL=${3:-42}; shift 2; shift || true
open_site "$SITE" "$CHANNEL"
python3 "$HERE/scripts/drive_tour.py" "$SITE" "$HERE/docs/evidence/$NAME.json" "$@"
