#!/bin/bash
# Item 4 after the swept-turn guard: a no-person check, then 5 walk-ins standing
# at (-0.2, 3.3), people layer on. Kept in a file: the Nav2 params path must not
# be on a command line that run_nav_trial.sh's pkill pattern can match.
export PARAMS=~/robot_ws/install/robot_control/share/robot_control/config/nav2_vehicle_smac_people.yaml
export WALK="-0.2,1.8 -0.2,3.3 2.0"
SPECS="check_noperson_guard:true:- walkin_g_people_1:true:w walkin_g_people_2:true:w walkin_g_people_3:true:w walkin_g_people_4:true:w walkin_g_people_5:true:w" bash ~/runs_2026-11-29/run_walkin.sh
