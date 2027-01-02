#!/bin/bash
# The foreman in Gazebo: scripts/test_trial.sh OUT.json ten|trouble|stops|killed|auto|blind|missed|alone|hour ...        (without a window; GUI=true shows it)
source "$(dirname "$0")/env.sh"
open_cell "${CHANNEL:-52}"
~/train_venv/bin/python "$WORK/scripts/trial.py" "$@"
