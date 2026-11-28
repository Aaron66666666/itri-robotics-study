#!/bin/bash
# Nav2 + the lidar team (static map = the SLAM map through TF): starts A, B (twice), C.
L=~/runs_2026-11-28; T=~/robot_ws/tools/team
exec >> $L/run_nav_team.log 2>&1
for spec in "A_team_1 0 2 0" "B_team_1 -2.5 4.3 0" "C_team_1 -1.5 0.3 0.4" "B_team_2 -2.5 4.3 0" "C_team_2 -1.5 0.3 0.4"; do
  set -- $spec
  timeout 330 bash $T/run_nav_trial.sh $1 $2 $3 $4 $L/nav_team true > /dev/null 2>&1
  echo "[$(date +%T)] $1: $(python3 -c "import json; d=json.load(open('$L/nav_team/$1.nav.json')); d.pop('localisation_samples_t_est_truth', None); print(json.dumps(d))" 2>/dev/null | cut -c1-300) clearance=$(python3 $T/nav_clearance.py $L/nav_team/$1.truth.csv 2>/dev/null) decisions=$(grep -a 'Team decision' $L/nav_team/$1.launch.log | sed 's/.*Team decision: //' | cut -c1-50 | tr '\n' '|' | cut -c1-300)"
done
echo "[$(date +%T)] ALL DONE"
