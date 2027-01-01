#!/bin/bash
# Six Chinese orders to arm and vehicle in Gazebo, graded by code: see scripts/say_orders.py. Needs Ollama; about 12 minutes.
# Usage: scripts/test_orders.sh NAME [CHANNEL] [--model MODEL]      Result: docs/evidence/NAME.json
source "$(dirname "$0")/env.sh"; NAME=$1 CHANNEL=${2:-43}; shift; shift || true
open_cell "$CHANNEL"
~/train_venv/bin/python "$HERE/scripts/say_orders.py" "$HERE/docs/evidence/$NAME.json" "$@"
