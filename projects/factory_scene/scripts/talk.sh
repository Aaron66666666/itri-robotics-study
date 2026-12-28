#!/bin/bash
# Terminal 2: tell the vehicle where to go, in Chinese (needs scripts/start.sh in another terminal, and Ollama).
# Usage: scripts/talk.sh                     type one command after the other, 停 brakes, q ends
#        scripts/talk.sh "去貨架" "回充電站"    these commands only
AGENT=$(cd "$(dirname "$0")/../../../ai-agent" && pwd)
source /opt/ros/jazzy/setup.bash
exec ~/train_venv/bin/python "$AGENT/run_vehicle.py" "$@"
