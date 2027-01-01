#!/bin/bash
# The checks before building anything: see scripts/feasibility.py. No window; about 8 minutes for all three parts.
# Usage: scripts/feasibility.sh [CHANNEL] [together] [ride] [camera]     Result: docs/evidence/feasibility.json, logs in /tmp/arm_vehicle
source "$(dirname "$0")/env.sh"; CHANNEL=${1:-43}; shift || true
open_cell "$CHANNEL"
python3 "$HERE/scripts/feasibility.py" "${OUT:-$HERE/docs/evidence/feasibility.json}" "$@"
