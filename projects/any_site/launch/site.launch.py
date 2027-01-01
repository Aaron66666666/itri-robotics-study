"""Open one site: Gazebo with the building and the vehicle, the bridge to ROS 2, and SLAM or navigation.

  ros2 launch launch/site.launch.py site:=home                  navigation (needs sites/home/maps)
  ros2 launch launch/site.launch.py site:=home mode:=slam       draw the map (scripts/build_map.sh does it all)
  ros2 launch launch/site.launch.py site:=home gui:=false       without the Gazebo window

The same for every site: what differs is read from sites/NAME and robots/NAME. The programs and their order are the
ones of projects/factory_scene/launch/factory.launch.py, which explains them.
"""
import os
import sys
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, EmitEvent, ExecuteProcess, IncludeLaunchDescription, OpaqueFunction
from launch.actions import RegisterEventHandler, SetEnvironmentVariable, TimerAction
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare
import yaml

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from site_data import FACTORY, Site  # noqa: E402

SIM = {'use_sim_time': True}
BASE, LIDAR = 'vehicle_blue/base_link', 'vehicle_blue/lidar'
ODOM, CMD = '/model/vehicle_blue/odometry', '/model/vehicle_blue/cmd_vel'


def settings_file(name, settings):
    """The finished settings as a file, which is how ROS programs want them (also good for looking things up)."""
    folder = Path(os.environ.get('ANY_SITE_LOG', '/tmp/any_site'))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(yaml.safe_dump(settings, sort_keys=False))
    return str(path)


def setup(context):
    site = Site(LaunchConfiguration('site').perform(context))
    gui = LaunchConfiguration('gui').perform(context) == 'true'
    slam = LaunchConfiguration('mode').perform(context) == 'slam'
    lidar = site.robot['lidar']

    gazebo = ExecuteProcess(cmd=['gz', 'sim', '-r', '-v1' if gui else '-s', str(site.world)], output='screen', name='gazebo')
    bridge = Node(
        package='ros_gz_bridge', executable='parameter_bridge', name='site_bridge', output='screen',
        arguments=['/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock',
                   ODOM + '@nav_msgs/msg/Odometry[gz.msgs.Odometry',
                   '/model/vehicle_blue/tf@tf2_msgs/msg/TFMessage[gz.msgs.Pose_V',
                   '/vehicle_blue/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan',
                   CMD + '@geometry_msgs/msg/Twist]gz.msgs.Twist'],
        remappings=[('/model/vehicle_blue/tf', '/tf')], parameters=[SIM])
    lidar_tf = Node(
        package='tf2_ros', executable='static_transform_publisher', name='lidar_tf',
        arguments=['--x', str(lidar['x']), '--y', str(lidar['y']), '--z', str(lidar['z']),
                   '--frame-id', BASE, '--child-frame-id', LIDAR], parameters=[SIM])
    out = [SetEnvironmentVariable('GZ_SIM_RESOURCE_PATH', str(HERE / 'robots')), gazebo, bridge, lidar_tf]
    # Closing the Gazebo window ends everything else too.
    out.append(RegisterEventHandler(OnProcessExit(target_action=gazebo, on_exit=[EmitEvent(event=Shutdown())])))
    if LaunchConfiguration('rviz').perform(context) == 'true':
        out.append(Node(package='rviz2', executable='rviz2', arguments=['-d', str(FACTORY / 'config/factory.rviz')], parameters=[SIM]))
    return out + (slam_nodes(site) if slam else nav_nodes(site))


def slam_nodes(site):
    share = FindPackageShare('slam_toolbox')
    return [IncludeLaunchDescription(
        PythonLaunchDescriptionSource([share, '/launch/online_async_launch.py']),
        launch_arguments={'slam_params_file': settings_file(f'{site.id}_slam.yaml', site.slam_settings()),
                          'use_sim_time': 'true', 'autostart': 'true'}.items())]


def nav_nodes(site):
    params = settings_file(f'{site.id}_nav2.yaml', site.nav2_settings())

    def node(package, executable, name=None, remap=(), **extra):
        return Node(package=package, executable=executable, name=name or executable, output='screen',
                    parameters=[params, SIM, *([extra] if extra else [])],
                    remappings=[('/tf', 'tf'), ('/tf_static', 'tf_static'), *remap])

    def manager(name, seconds, nodes):       # switches the programs on, in this order, after a moment
        return TimerAction(period=seconds, actions=[
            Node(package='nav2_lifecycle_manager', executable='lifecycle_manager', name=name, output='screen',
                 parameters=[SIM, {'autostart': True, 'node_names': nodes}])])
    speed = [('cmd_vel', 'cmd_vel_nav')]
    return [
        node('nav2_map_server', 'map_server', yaml_filename=str(site.map)),
        node('nav2_map_server', 'map_server', 'keepout_mask_server', yaml_filename=str(site.keepout_map)),
        node('nav2_map_server', 'costmap_filter_info_server', 'keepout_info_server'),
        node('nav2_amcl', 'amcl'),
        node('nav2_controller', 'controller_server', remap=speed),
        node('nav2_planner', 'planner_server'),
        node('nav2_behaviors', 'behavior_server', remap=speed),
        node('nav2_velocity_smoother', 'velocity_smoother', remap=speed),
        node('nav2_collision_monitor', 'collision_monitor'),
        node('nav2_bt_navigator', 'bt_navigator'),
        manager('lifecycle_manager_localization', 3.0, ['map_server', 'keepout_mask_server', 'keepout_info_server', 'amcl']),
        manager('lifecycle_manager_navigation', 5.0, ['controller_server', 'planner_server', 'behavior_server',
                                                      'velocity_smoother', 'collision_monitor', 'bt_navigator']),
        # Gazebo keeps the last speed for ever; the relay sends zero when Nav2 goes silent for 0.5 s.
        Node(package='robot_control', executable='cmd_relay', name='cmd_relay', output='screen',
             parameters=[{'in_topic': '/nav_cmd_vel', 'out_topic': CMD}]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('site', description='a folder in sites/'),
        DeclareLaunchArgument('mode', default_value='nav', choices=['nav', 'slam']),
        DeclareLaunchArgument('gui', default_value='true'),
        DeclareLaunchArgument('rviz', default_value='false'),
        OpaqueFunction(function=setup)])
