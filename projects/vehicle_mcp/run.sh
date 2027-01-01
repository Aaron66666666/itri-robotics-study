#!/bin/bash
# Starts the MCP server of the vehicle; an AI program does this by itself (see .mcp.json). Options: see server.py.
HERE=$(cd "$(dirname "$0")" && pwd); PY=${VEHICLE_MCP_PYTHON:-$HOME/mcp_venv/bin/python}
[ -x "$PY" ] || { echo "no $PY: python3 -m venv --system-site-packages ~/mcp_venv && ~/mcp_venv/bin/pip install -r $HERE/requirements.txt" >&2; exit 1; }
[ -f /opt/ros/jazzy/setup.bash ] && source /opt/ros/jazzy/setup.bash >&2
exec "$PY" "$HERE/server.py" "$@"
