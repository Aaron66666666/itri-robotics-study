#!/bin/bash
# Tell arm and vehicle in Chinese what to bring where. Start the cell first, in another terminal: scripts/start.sh
# Usage: scripts/talk.sh                      type sentences one by one; 停 stops both machines, q leaves
#        scripts/talk.sh "把瓶子送到貨架"
source "$(dirname "$0")/env.sh"
exec ~/train_venv/bin/python "$HERE/scripts/talk.py" "$@"
