#!/bin/bash
# Say the site's Chinese sentences to the vehicle in Gazebo, graded by code. Needs Ollama; no window; 4 to 6 minutes.
# Usage: scripts/test_commands.sh SITE NAME CHANNEL [--model MODEL] [--two]
# Result: docs/evidence/NAME.json, logs in /tmp/any_site
source "$(dirname "$0")/env.sh"; SITE=$1 NAME=$2 CHANNEL=$3; shift 3
open_site "$SITE" "$CHANNEL"
~/train_venv/bin/python "$HERE/scripts/say_commands.py" "$SITE" "$HERE/docs/evidence/$NAME.json" "$@"
