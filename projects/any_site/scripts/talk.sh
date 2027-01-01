#!/bin/bash
# Terminal 2: tell the vehicle where to go, in Chinese (needs scripts/start.sh SITE in another terminal, and Ollama).
# Usage: scripts/talk.sh SITE                    type one command after the other, 停 brakes, q ends
#        scripts/talk.sh SITE "去廚房" "回充電座"  these commands only; all options of ai-agent/run_vehicle.py work too
source "$(dirname "$0")/env.sh"
exec ~/train_venv/bin/python "$HERE/scripts/talk.py" "$@"
