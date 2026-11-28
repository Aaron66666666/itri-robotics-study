#!/bin/bash
# Item 4: a person walks into the route when the vehicle is 3 m away, then stands.
# Route along y = 4 (north side of the room); Smac Hybrid-A* planner; team on.
L=~/runs_2026-11-29; T=~/robot_ws/tools/team; O=$L/walkin
export PARAMS=${PARAMS:-~/robot_ws/install/robot_control/share/robot_control/config/nav2_vehicle_smac.yaml}
export GOAL="3.2 4.0 0.0"
exec >> $L/run_walkin.log 2>&1
for spec in ${SPECS:-check_noperson:true:-}; do
  set -- ${spec//:/ }
  name=$1; detour=$2; walk=$3
  if [ "$walk" = "-" ]; then unset WALKIN; else export WALKIN="${WALK:-1.0,2.4 1.0,4.0 3.0}"; fi
  timeout 330 bash $T/run_nav_trial.sh $name -3.1 4.0 0 $O true $detour > /dev/null 2>&1
  echo "[$(date +%T)] $name: $(python3 -c "import json; d=json.load(open('$O/$name.nav.json')); print(d['result'], d.get('seconds'), d.get('goal_error_m'))" 2>/dev/null) clearance=$(python3 $T/nav_clearance.py $O/$name.truth.csv 2>/dev/null) walkin=$(cat $O/$name.walkin.json 2>/dev/null) decisions=$(grep -a 'Team decision' $O/$name.launch.log | sed 's/.*Team decision: //' | cut -c1-40 | uniq | tr '\n' '|' | cut -c1-300)"
done
echo "[$(date +%T)] ALL DONE"
