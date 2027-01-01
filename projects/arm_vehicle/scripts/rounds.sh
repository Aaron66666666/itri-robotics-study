#!/bin/bash
# Ten whole rounds in Gazebo, checked against the true positions: see scripts/rounds.py. About 3 minutes a round.
# Usage: scripts/rounds.sh NAME [CHANNEL] [options of rounds.py]      Result: docs/evidence/NAME.json
source "$(dirname "$0")/env.sh"; NAME=$1 CHANNEL=${2:-43}; shift; shift || true
open_cell "$CHANNEL"
python3 "$HERE/scripts/rounds.py" "$HERE/docs/evidence/$NAME.json" "$@"
