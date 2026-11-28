#!/bin/bash
# Nav2 trials: 3 starts x 2 runs, then the body clearance of each run.
L=~/runs_2026-11-28; T=~/robot_ws/tools/team
exec >> $L/run_nav.log 2>&1
for r in 1 2; do
  for spec in "A 0 2 0" "B -2.5 4.3 0" "C -1.5 0.3 0.4"; do
    set -- $spec
    timeout 330 bash $T/run_nav_trial.sh ${1}_$r $2 $3 $4 $L/nav > /dev/null 2>&1
    echo "[$(date +%T)] $1 rep$r: $(cat $L/nav/${1}_$r.nav.json 2>/dev/null | tr -d '\n ' | cut -c1-260) clearance=$(python3 $T/nav_clearance.py $L/nav/${1}_$r.truth.csv 2>/dev/null)"
  done
done
echo "[$(date +%T)] ALL DONE"
