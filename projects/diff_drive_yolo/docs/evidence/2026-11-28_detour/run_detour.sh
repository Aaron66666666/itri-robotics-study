#!/bin/bash
# Item 4: a person stands on the route from start B. Without the detour (team stops), then with it.
L=~/runs_2026-11-28; T=~/robot_ws/tools/team; P=-0.45,2.25
exec >> $L/run_detour.log 2>&1
for spec in "B_nodetour_1 false" "B_detour_1 true" "B_detour_2 true"; do
  set -- $spec
  PERSON=$P timeout 330 bash $T/run_nav_trial.sh $1 -2.5 4.3 0 $L/detour true $2 > /dev/null 2>&1
  echo "[$(date +%T)] $1: $(python3 -c "import json; d=json.load(open('$L/detour/$1.nav.json')); d.pop('localisation_samples_t_est_truth', None); print(d['result'], d.get('seconds'), d.get('goal_error_m'))" 2>/dev/null) clearance=$(python3 $T/nav_clearance.py $L/detour/$1.truth.csv $P 2>/dev/null) decisions=$(grep -a 'Team decision' $L/detour/$1.launch.log | sed 's/.*Team decision: //' | cut -c1-60 | tr '\n' '|' | cut -c1-400)"
done
echo "[$(date +%T)] ALL DONE"
