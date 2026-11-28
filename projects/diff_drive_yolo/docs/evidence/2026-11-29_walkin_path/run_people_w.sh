#!/bin/bash
# Item 4, person walks in and stands at (-0.2, 3.3): 0.7 m right of the route
# centre (in the vehicle's path), 1.5 m to the north wall, and 1.6 m from the
# vehicle's rear when it is parked at the goal (3.2, 4.0) -- passing and parking
# at the 0.5 m detour gap are possible. (1.0, 4.0) and (1.0, 3.6) were not: the
# rear of the 2.1 m vehicle at the goal comes within 0.5 m of the person.
# With and without the people layer. Kept in a file: the Nav2 params path must
# not be on a command line that run_nav_trial.sh's pkill pattern can match.
C=~/robot_ws/install/robot_control/share/robot_control/config
export WALK="-0.2,1.8 -0.2,3.3 2.0"
PARAMS=$C/nav2_vehicle_smac_people.yaml SPECS="walkin_w_people_1:true:w walkin_w_people_2:true:w walkin_w_people_3:true:w" bash ~/runs_2026-11-29/run_walkin.sh
PARAMS=$C/nav2_vehicle_smac.yaml SPECS="walkin_w_path_1:true:w walkin_w_path_2:true:w walkin_w_path_3:true:w" bash ~/runs_2026-11-29/run_walkin.sh
