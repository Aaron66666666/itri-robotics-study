#!/bin/bash
# Rebuild the map with base_link = wheel axle, then the six Nav2 trials.
L=~/runs_2026-11-28
exec >> $L/run_nav.log 2>&1
echo "[$(date +%T)] build map"
timeout 330 bash ~/robot_ws/tools/team/build_map.sh > $L/build_map_axle.log 2>&1
echo "[$(date +%T)] map: $(tail -2 $L/build_map_axle.log | tr '\n' ' ')"
bash $L/run_nav.sh
