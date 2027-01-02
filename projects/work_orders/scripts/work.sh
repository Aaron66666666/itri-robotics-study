#!/bin/bash
# The foreman: takes orders from his page (http://localhost:8090), the keyboard or other programs and lets arm and vehicle do them.
# Start the simulation first, in another terminal: scripts/start.sh
# Usage: scripts/work.sh [--name 林] [--patience 60]        q leaves, Ctrl+C as well
source "$(dirname "$0")/env.sh"
exec ~/train_venv/bin/python "$WORK/scripts/watch.py" ~/train_venv/bin/python "$WORK/scripts/work.py" "$@"
