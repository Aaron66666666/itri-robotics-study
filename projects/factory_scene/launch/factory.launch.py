"""Start the factory: Gazebo with the vehicle, the bridge to ROS 2, and SLAM or navigation.

  ros2 launch launch/factory.launch.py                 the scene and navigation (needs maps/factory.yaml)
  ros2 launch launch/factory.launch.py mode:=slam      draw the map (scripts/build_map.sh does it all)
  ros2 launch launch/factory.launch.py gui:=false      without the Gazebo window (for tests)
  ros2 launch launch/factory.launch.py rviz:=true      also show the map, the lidar and the path

Data flow while driving:
  goal -> bt_navigator -> planner_server (path) -> controller_server (speed) -> velocity_smoother
       -> collision_monitor -> cmd_relay (watchdog) -> bridge -> Gazebo's wheels
  Gazebo's lidar and wheel odometry -> bridge -> amcl (position) and the cost maps
"""

from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, ExecuteProcess, GroupAction, IncludeLaunchDescription
from launch.actions import RegisterEventHandler, TimerAction
from launch.conditions import IfCondition
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

HERE = Path(__file__).resolve().parents[1]
PARAMS = str(HERE / 'config/nav2_factory.yaml')
SIM = {'use_sim_time': True}       # use the simulation's clock, not the computer's
BASE, LIDAR = 'vehicle_blue/base_link', 'vehicle_blue/lidar'
ODOM = '/model/vehicle_blue/odometry'
CMD = '/model/vehicle_blue/cmd_vel'


def is_mode(name):
    return IfCondition(PythonExpression(["'", LaunchConfiguration('mode'), f"' == '{name}'"]))


def nav_node(package, executable, name=None, remap=(), **params):
    return Node(package=package, executable=executable, name=name or executable, output='screen',
                parameters=[PARAMS, SIM, *([params] if params else [])],
                remappings=[('/tf', 'tf'), ('/tf_static', 'tf_static'), *remap])


def generate_launch_description():
    gui = LaunchConfiguration('gui')
    args = [
        DeclareLaunchArgument('mode', default_value='nav', choices=['nav', 'slam']),
        DeclareLaunchArgument('world', default_value=str(HERE / 'worlds/factory.sdf')),
        DeclareLaunchArgument('map', default_value=str(HERE / 'maps/factory.yaml')),
        DeclareLaunchArgument('keepout', default_value=str(HERE / 'maps/keepout.yaml')),
        DeclareLaunchArgument('gui', default_value='true'),
        DeclareLaunchArgument('rviz', default_value='false'),
    ]

    # 1. Gazebo. -r: start running at once; -s: no window.
    gazebo = ExecuteProcess(
        cmd=['gz', 'sim', '-r', PythonExpression(["'-v1' if '", gui, "' == 'true' else '-s'"]),
             LaunchConfiguration('world')], output='screen', name='gazebo')

    # 2. The bridge: Gazebo and ROS 2 have separate topics. "[" = Gazebo to ROS, "]" = ROS to Gazebo.
    bridge = Node(
        package='ros_gz_bridge', executable='parameter_bridge', name='factory_bridge', output='screen',
        arguments=['/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock',
                   ODOM + '@nav_msgs/msg/Odometry[gz.msgs.Odometry',
                   '/model/vehicle_blue/tf@tf2_msgs/msg/TFMessage[gz.msgs.Pose_V',
                   '/vehicle_blue/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan',
                   CMD + '@geometry_msgs/msg/Twist]gz.msgs.Twist'],
        remappings=[('/model/vehicle_blue/tf', '/tf')], parameters=[SIM])

    # 3. Where the lidar sits: 0.705 m behind the wheel axle. Without it nobody can place the scan points.
    lidar_tf = Node(
        package='tf2_ros', executable='static_transform_publisher', name='lidar_tf',
        arguments=['--x', '-0.705', '--y', '0', '--z', '0.4', '--frame-id', BASE, '--child-frame-id', LIDAR],
        parameters=[SIM])

    # 4a. mode:=slam. Its own launch file also switches the node on (it is a lifecycle node).
    slam = GroupAction(condition=is_mode('slam'), actions=[
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(PathJoinSubstitution(
                [FindPackageShare('slam_toolbox'), 'launch', 'online_async_launch.py'])),
            launch_arguments={'slam_params_file': str(HERE / 'config/slam_factory.yaml'),
                              'use_sim_time': 'true', 'autostart': 'true'}.items())])

    # 4b. mode:=nav. The settings of each program are in config/nav2_factory.yaml under its name.
    speed = [('cmd_vel', 'cmd_vel_nav')]
    first = ['map_server', 'keepout_mask_server', 'keepout_info_server', 'amcl']
    then = ['controller_server', 'planner_server', 'behavior_server', 'velocity_smoother',
            'collision_monitor', 'bt_navigator']
    nav = GroupAction(condition=is_mode('nav'), actions=[
        nav_node('nav2_map_server', 'map_server', yaml_filename=LaunchConfiguration('map')),
        nav_node('nav2_map_server', 'map_server', 'keepout_mask_server', yaml_filename=LaunchConfiguration('keepout')),
        nav_node('nav2_map_server', 'costmap_filter_info_server', 'keepout_info_server'),
        nav_node('nav2_amcl', 'amcl'),
        nav_node('nav2_controller', 'controller_server', remap=speed),
        nav_node('nav2_planner', 'planner_server'),
        nav_node('nav2_behaviors', 'behavior_server', remap=speed),
        nav_node('nav2_velocity_smoother', 'velocity_smoother', remap=speed),
        nav_node('nav2_collision_monitor', 'collision_monitor'),
        nav_node('nav2_bt_navigator', 'bt_navigator'),
        # These nodes start switched off; the managers switch them on in this order. They wait a moment: when
        # everything starts at once, an answer can get lost and the manager then waits for ever (1 of 9 starts).
        TimerAction(period=3.0, actions=[
            Node(package='nav2_lifecycle_manager', executable='lifecycle_manager', name='lifecycle_manager_localization',
                 output='screen', parameters=[SIM, {'autostart': True, 'node_names': first}])]),
        TimerAction(period=5.0, actions=[
            Node(package='nav2_lifecycle_manager', executable='lifecycle_manager', name='lifecycle_manager_navigation',
                 output='screen', parameters=[SIM, {'autostart': True, 'node_names': then}])]),
        # Gazebo keeps the last speed for ever; the relay sends zero when Nav2 goes silent for 0.5 s.
        Node(package='robot_control', executable='cmd_relay', name='cmd_relay', output='screen',
             parameters=[{'in_topic': '/nav_cmd_vel', 'out_topic': CMD}]),
    ])
    rviz = Node(package='rviz2', executable='rviz2', name='rviz2', condition=IfCondition(LaunchConfiguration('rviz')),
                arguments=['-d', str(HERE / 'config/factory.rviz')], parameters=[SIM])
    # Closing the Gazebo window ends everything else too.
    end = RegisterEventHandler(OnProcessExit(target_action=gazebo, on_exit=[EmitEvent(event=Shutdown())]))
    return LaunchDescription([*args, gazebo, bridge, lidar_tf, slam, nav, rviz, end])
