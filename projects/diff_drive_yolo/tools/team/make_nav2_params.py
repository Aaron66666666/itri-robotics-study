#!/usr/bin/env python3
"""Write src/robot_control/config/nav2_vehicle.yaml from Nav2's default params.

Changes for vehicle_blue (2.0 x 1.0 m differential drive, 360-degree lidar):
frames (map / vehicle_blue/odom / vehicle_blue/chassis), the scan and odometry
topics, the rectangular footprint, Regulated Pure Pursuit instead of MPPI,
2D obstacle layers from the scan (no voxel layer), speeds 0.3 m/s / 0.6 rad/s,
and the collision monitor writes /nav_cmd_vel (the team Commander or a relay
forwards it to the vehicle). Regenerate after changing anything here.

  make_nav2_params.py            -> nav2_vehicle.yaml (NavFn planner)
  make_nav2_params.py --smac     -> nav2_vehicle_smac.yaml (Smac Hybrid-A*: plans
                                    with the footprint and the heading, so the
                                    path arrives already facing the goal)
  make_nav2_params.py --smac --people -> nav2_vehicle_smac_people.yaml (plus a
                                    costmap layer with a disc around each standing
                                    person, from the team predictor)
"""
import argparse
from pathlib import Path

import yaml

SRC = Path('/opt/ros/jazzy/share/nav2_bringup/params/nav2_params.yaml')
DST = Path(__file__).resolve().parents[2] / 'src' / 'robot_control' / 'config' / 'nav2_vehicle.yaml'
BASE, ODOM, MAP = 'vehicle_blue/base_link', 'vehicle_blue/odom', 'map'   # base_link = wheel axle
SCAN, ODOM_TOPIC = '/vehicle_blue/scan', '/model/vehicle_blue/odometry'
# chassis box 2.01 x 1.0 m, relative to the wheel axle (front 0.30 m, rear 1.71 m), plus 5 cm
FOOTPRINT = '[[0.35, 0.55], [0.35, -0.55], [-1.76, -0.55], [-1.76, 0.55]]'


def scan_layer():
    return {'plugin': 'nav2_costmap_2d::ObstacleLayer', 'enabled': True, 'observation_sources': 'scan',
            'scan': {'topic': SCAN, 'data_type': 'LaserScan', 'marking': True, 'clearing': True,
                     'max_obstacle_height': 2.0, 'min_obstacle_height': 0.0,
                     'obstacle_max_range': 9.5, 'obstacle_min_range': 0.0,
                     'raytrace_max_range': 10.0, 'raytrace_min_range': 0.0}}


def people_layer():
    # team_predictor publishes a filled disc (team_logic.PEOPLE_LAYER_R) around each
    # standing person, and a ring 6 m around the vehicle that clears this layer
    # each update (clearing runs before marking), so people who walk off do not
    # stay on the map. Only this layer is cleared: walls stay in obstacle_layer.
    common = {'data_type': 'PointCloud2', 'sensor_frame': BASE, 'expected_update_rate': 0.0,
              'observation_persistence': 0.0, 'max_obstacle_height': 2.0, 'min_obstacle_height': 0.0,
              'obstacle_max_range': 6.5, 'obstacle_min_range': 0.0,
              'raytrace_max_range': 6.5, 'raytrace_min_range': 0.0, 'inf_is_valid': False}
    return {'plugin': 'nav2_costmap_2d::ObstacleLayer', 'enabled': True,
            'observation_sources': 'people people_clear',
            'people': dict(common, topic='/team/people_cloud', marking=True, clearing=False),
            'people_clear': dict(common, topic='/team/people_clear', marking=False, clearing=True)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--smac', action='store_true')
    ap.add_argument('--people', action='store_true')
    args = ap.parse_args()
    dst = DST.with_name('nav2_vehicle' + ('_smac' if args.smac else '')
                        + ('_people' if args.people else '') + '.yaml')
    d = yaml.safe_load(SRC.read_text())
    p = lambda k: d[k]['ros__parameters']  # noqa: E731
    a = p('amcl')
    a.update(base_frame_id=BASE, odom_frame_id=ODOM, global_frame_id=MAP, scan_topic=SCAN,
             laser_max_range=10.0, laser_min_range=0.3, max_beams=120,
             robot_model_type='nav2_amcl::DifferentialMotionModel', set_initial_pose=False,
             initial_pose={'x': 0.0, 'y': 0.0, 'z': 0.0, 'yaw': 0.0})
    bt = p('bt_navigator')
    bt.update(global_frame=MAP, robot_base_frame=BASE, odom_topic=ODOM_TOPIC)
    c = p('controller_server')
    c['odom_topic'] = ODOM_TOPIC
    c['FollowPath'] = {
        'plugin': 'nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController',
        'desired_linear_vel': 0.3, 'lookahead_dist': 1.0, 'min_lookahead_dist': 0.6,
        'max_lookahead_dist': 1.5, 'lookahead_time': 2.0, 'rotate_to_heading_angular_vel': 0.5,
        'transform_tolerance': 0.2, 'use_velocity_scaled_lookahead_dist': False,
        'min_approach_linear_velocity': 0.05, 'approach_velocity_scaling_dist': 0.8,
        'use_collision_detection': True, 'max_allowed_time_to_collision_up_to_carrot': 1.5,
        'use_regulated_linear_velocity_scaling': True, 'use_cost_regulated_linear_velocity_scaling': False,
        'regulated_linear_scaling_min_radius': 0.9, 'regulated_linear_scaling_min_speed': 0.1,
        'use_rotate_to_heading': True, 'allow_reversing': False, 'rotate_to_heading_min_angle': 0.6,
        'max_angular_accel': 1.5, 'max_robot_pose_search_dist': 10.0}
    c['general_goal_checker'].update(xy_goal_tolerance=0.25, yaw_goal_tolerance=0.25)
    for key, frame in (('local_costmap', ODOM), ('global_costmap', MAP)):
        cm = d[key][key]['ros__parameters']
        cm.pop('robot_radius', None)
        cm.update(global_frame=frame, robot_base_frame=BASE, footprint=FOOTPRINT, resolution=0.05)
        cm['inflation_layer'] = {'plugin': 'nav2_costmap_2d::InflationLayer', 'cost_scaling_factor': 3.0,
                                 'inflation_radius': 0.7}
        cm.pop('voxel_layer', None)
        cm['obstacle_layer'] = scan_layer()
        if key == 'local_costmap':
            cm.update(width=8, height=8, rolling_window=True)
            cm['plugins'] = ['obstacle_layer', 'inflation_layer']
            cm.pop('static_layer', None)
        else:
            cm['plugins'] = ['static_layer', 'obstacle_layer', 'inflation_layer']
            cm['track_unknown_space'] = False
        if args.people:
            cm['people_layer'] = people_layer()
            cm['plugins'].insert(cm['plugins'].index('inflation_layer'), 'people_layer')
    p('planner_server')['GridBased'].update(tolerance=0.3, allow_unknown=False)
    if args.smac:
        # Hybrid-A* with Dubins curves (RPP does not reverse); the vehicle can
        # turn on the spot, so a small turning radius; the footprint is checked
        # at every pose, including the final heading
        p('planner_server')['GridBased'] = {
            'plugin': 'nav2_smac_planner::SmacPlannerHybrid', 'tolerance': 0.3,
            'downsample_costmap': False, 'allow_unknown': False, 'max_iterations': 1000000,
            'max_on_approach_iterations': 1000, 'max_planning_time': 3.0,
            'motion_model_for_search': 'DUBIN', 'angle_quantization_bins': 72,
            'analytic_expansion_ratio': 3.5, 'analytic_expansion_max_length': 3.0,
            'minimum_turning_radius': 0.4, 'reverse_penalty': 2.0, 'change_penalty': 0.0,
            'non_straight_penalty': 1.2, 'cost_penalty': 2.0, 'retrospective_penalty': 0.015,
            'lookup_table_size': 20.0, 'cache_obstacle_heuristic': False, 'smooth_path': True,
            'debug_visualizations': False}
    b = p('behavior_server')
    b.update(local_frame=ODOM, global_frame=MAP, robot_base_frame=BASE)
    v = p('velocity_smoother')
    v.update(odom_topic=ODOM_TOPIC, max_velocity=[0.3, 0.0, 0.6], min_velocity=[-0.3, 0.0, -0.6],
             max_accel=[0.5, 0.0, 1.0], max_decel=[-0.8, 0.0, -1.5])
    cmon = p('collision_monitor')
    cmon.update(base_frame_id=BASE, odom_frame_id=ODOM, cmd_vel_out_topic='/nav_cmd_vel')
    cmon['scan']['topic'] = SCAN
    for key in ('docking_server', 'waypoint_follower', 'smoother_server', 'route_server'):
        node = p(key)
        for k in ('base_frame', 'robot_base_frame'):
            if k in node:
                node[k] = BASE
        for k in ('fixed_frame', 'global_frame'):
            if k in node:
                node[k] = MAP if k == 'global_frame' else ODOM
    d.pop('loopback_simulator', None)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text('# Generated by tools/team/make_nav2_params.py from nav2_bringup defaults.\n'
                   + yaml.safe_dump(d, sort_keys=False))
    print(f'wrote {dst}')


if __name__ == '__main__':
    main()
