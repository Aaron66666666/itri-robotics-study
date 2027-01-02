#!/bin/bash
# Open the small factory with arm, vehicle and the people who take what arrives. Closing the Gazebo window ends everything.
# Usage: scripts/start.sh [gui:=false]
source "$(dirname "$0")/env.sh"
if pgrep -f "[g]z sim" > /dev/null; then             # two of them would mix up their messages: every machine would be there twice
  echo '已經有一個 Gazebo 開著。先關掉它的視窗，等十秒再開一次。'
  echo '如果找不到視窗，打這一行結束它：pkill -f "[g]z sim"'
  exit 1
fi
~/train_venv/bin/python "$WORK/scripts/people.py" &
trap 'kill $! 2>/dev/null' EXIT
ros2 launch "$HERE/launch/cell.launch.py" "$@"
