#!/bin/bash
# Item 4, people layer, person standing at (1.0, 3.6): 0.4 m right of the route
# centre, so 2.1 m to the north wall (room to pass at the 0.5 m detour gap).
# Kept in a file: the Nav2 params path must not be on a command line that
# run_nav_trial.sh's pkill pattern can match.
export PARAMS=~/robot_ws/install/robot_control/share/robot_control/config/nav2_vehicle_smac_people.yaml
export WALK="1.0,2.0 1.0,3.6 3.0"
SPECS="walkin_people_s_1:true:w walkin_people_s_2:true:w walkin_people_s_3:true:w" bash ~/runs_2026-11-29/run_walkin.sh
