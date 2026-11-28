#!/bin/bash
# Regression after "standing people are predicted standing": lidar v2 on R1, R6, R7.
T=~/robot_ws/tools/team; O=~/runs_2026-11-29/regress
exec >> ~/runs_2026-11-29/run_regress.log 2>&1
for sc in R1 R6 R7; do
  WORLD=worlds/diff_drive_camera_cup_person_lidar.sdf timeout 200 bash $T/run_scenario.sh team_lidar2 $sc $O > $O.$sc.out 2>&1
  echo "[$(date +%T)] $sc: $(tail -3 $O.$sc.out | tr '\n' ' ' | cut -c1-400)"
done
echo "[$(date +%T)] ALL DONE"
