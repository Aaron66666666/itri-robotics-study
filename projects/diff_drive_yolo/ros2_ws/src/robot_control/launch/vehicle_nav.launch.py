"""Run vehicle_blue with ROS 2 navigation: SLAM mapping or AMCL + Nav2."""
#
#   mode:=slam   slam_toolbox builds a map from the 360-degree lidar
#   mode:=nav    map_server + AMCL + Nav2 (map:=/path/room.yaml); Nav2's output
#                goes through cmd_relay to the vehicle, or with team:=true to the
#                Tracker / Predictor / Commander team (lidar + static map), which
#                gates it like the camera controller's commands.
# Needs the room world (worlds/diff_drive_camera_cup_person_lidar_room.sdf):
# its lidar publishes frame_id vehicle_blue/lidar.

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription
from launch.conditions import IfCondition, UnlessCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

SIM = {'use_sim_time': True}


def generate_launch_description():
    mode = LaunchConfiguration('mode')
    team = LaunchConfiguration('team')
    is_nav = PythonExpression(["'", mode, "' == 'nav'"])
    args = [
        DeclareLaunchArgument('mode', default_value='nav', choices=['slam', 'nav']),
        DeclareLaunchArgument('map', default_value=''),
        DeclareLaunchArgument('team', default_value='false'),
        DeclareLaunchArgument('static_map', default_value=''),
        DeclareLaunchArgument('detour', default_value='true'),
        DeclareLaunchArgument('params', default_value=PathJoinSubstitution(
            [FindPackageShare('robot_control'), 'config', 'nav2_vehicle.yaml'])),
    ]
    bridge = Node(
        package='ros_gz_bridge', executable='parameter_bridge', name='nav_bridge', output='screen',
        arguments=['/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock',
                   '/model/vehicle_blue/odometry@nav_msgs/msg/Odometry[gz.msgs.Odometry',
                   '/model/vehicle_blue/tf@tf2_msgs/msg/TFMessage[gz.msgs.Pose_V',
                   '/vehicle_blue/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan',
                   '/model/vehicle_blue/cmd_vel@geometry_msgs/msg/Twist]gz.msgs.Twist'],
        remappings=[('/model/vehicle_blue/tf', '/tf')], parameters=[SIM])
    # base_link = the wheel axle (DiffDrive's odometry point); the chassis centre and
    # the lidar are 0.705 m behind it.
    lidar_tf = Node(
        package='tf2_ros', executable='static_transform_publisher', name='lidar_tf',
        arguments=['--x', '-0.705', '--y', '0', '--z', '0.4',
                   '--frame-id', 'vehicle_blue/base_link',
                   '--child-frame-id', 'vehicle_blue/lidar'], parameters=[SIM])
    chassis_tf = Node(
        package='tf2_ros', executable='static_transform_publisher', name='chassis_tf',
        arguments=['--x', '-0.705', '--y', '0', '--z', '0',
                   '--frame-id', 'vehicle_blue/base_link',
                   '--child-frame-id', 'vehicle_blue/chassis'], parameters=[SIM])
    # slam_toolbox is a lifecycle node in Jazzy: its own launch configures and
    # activates it (a plain Node stayed unconfigured and never published /map).
    slam = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution(
            [FindPackageShare('slam_toolbox'), 'launch', 'online_async_launch.py'])),
        condition=UnlessCondition(is_nav),
        launch_arguments={'slam_params_file': PathJoinSubstitution(
            [FindPackageShare('robot_control'), 'config', 'slam_vehicle.yaml']),
            'use_sim_time': 'true', 'autostart': 'true'}.items())
    bringup = PathJoinSubstitution([FindPackageShare('nav2_bringup'), 'launch'])
    nav = GroupAction(condition=IfCondition(is_nav), actions=[
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([bringup, 'localization_launch.py'])),
            launch_arguments={'map': LaunchConfiguration('map'), 'use_sim_time': 'true',
                              'params_file': LaunchConfiguration('params'),
                              'autostart': 'true'}.items()),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(PathJoinSubstitution([bringup, 'navigation_launch.py'])),
            launch_arguments={'use_sim_time': 'true', 'params_file': LaunchConfiguration('params'),
                              'autostart': 'true'}.items()),
        Node(package='robot_control', executable='cmd_relay', name='cmd_relay', output='screen',
             parameters=[{'in_topic': '/nav_cmd_vel', 'out_topic': PythonExpression(
                 ["'/autonomy/cmd_vel_raw' if '", team,
                  "' == 'true' else '/model/vehicle_blue/cmd_vel'"])}]),
    ])
    team_nodes = GroupAction(condition=IfCondition(team), actions=[
        Node(package='robot_control', executable='team_tracker', name='team_tracker',
             output='screen',
             parameters=[{'use_lidar': True, 'odom_reference_x': 0.554,
                          'static_map': ParameterValue(LaunchConfiguration('static_map'),
                                                       value_type=str)}]),
        Node(package='robot_control', executable='team_predictor', name='team_predictor',
             output='screen',
             parameters=[{'near_clearance': 1.0, 'approach_stop': True, 'require_lidar': True,
                          'odom_reference_x': 0.554,
                          # Nav2 avoids static obstacles; the team watches people
                          'static_in_path_stop': False,
                          # standing people for Nav2's people layer (used only by
                          # params made with make_nav2_params.py --people)
                          'people_cloud': True}]),
        # detour: Nav2 may take the vehicle around a person standing in the path
        Node(package='robot_control', executable='team_commander', name='team_commander',
             output='screen', parameters=[{'detour': ParameterValue(
                 LaunchConfiguration('detour'), value_type=bool)}]),
    ])
    return LaunchDescription(args + [bridge, lidar_tf, chassis_tf, slam, nav, team_nodes])
