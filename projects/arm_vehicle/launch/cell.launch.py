"""The small factory with both machines in one Gazebo: the vehicle with its navigation and the arm with MoveIt.

  ros2 launch launch/cell.launch.py                 both, with the Gazebo window
  ros2 launch launch/cell.launch.py gui:=false      without it
  ros2 launch launch/cell.launch.py mode:=slam      only to draw the vehicle's map (scripts/build_map.sh)
  ros2 launch launch/cell.launch.py gazebo:=false   only MoveIt, which plans but moves nothing (scripts/test_plans.sh)

The vehicle's side is projects/any_site, the arm's side projects/tm5s_gazebo_pick_place; both are used as they are. They
can share one Gazebo and one ROS domain because their names differ: the vehicle's topics and frames all start with
vehicle_blue, the arm has world, base_link, link_1 ... Only one of them may send the clock: the vehicle's side does.
"""
import os
import sys
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription, RegisterEventHandler, TimerAction
from launch.conditions import IfCondition
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node, SetParameter
from launch_ros.parameter_descriptions import ParameterValue

HERE = Path(__file__).resolve().parents[1]
ANY_SITE = HERE.parent / 'any_site'
sys.path.insert(0, str(HERE / 'scripts'))
from arm_numbers import JOINTS  # noqa: E402

SIM = {'use_sim_time': True}


def include(path, **arguments):
    return IncludeLaunchDescription(PythonLaunchDescriptionSource(str(path)), launch_arguments=arguments.items())


def generate_launch_description():
    share = get_package_share_directory('tm5s_gripper_demo')
    vehicle = include(ANY_SITE / 'launch/site.launch.py', site='cell', mode=LaunchConfiguration('mode'), gui=LaunchConfiguration('gui'))

    model = ParameterValue(Command(['xacro ', os.path.join(share, 'urdf', 'tm5s_gripper.urdf.xacro'),
                                    ' controllers_file:=', os.path.join(share, 'config', 'ros2_controllers.yaml')]), value_type=str)
    state = Node(package='robot_state_publisher', executable='robot_state_publisher', output='screen',
                 parameters=[{'robot_description': model}, SIM])
    # Put the arm into the running scene; its foot is the scene's (0, 0).
    spawn = Node(package='ros_gz_sim', executable='create', output='screen',
                 arguments=['-world', 'cell', '-topic', 'robot_description', '-name', 'tm5s', '-allow_renaming', 'false'])

    def controller(name):
        return Node(package='controller_manager', executable='spawner', output='screen',
                    arguments=[name, '-c', '/controller_manager', '--controller-manager-timeout', '60', '--switch-timeout', '30'])
    first = controller('joint_state_broadcaster')
    then = RegisterEventHandler(OnProcessExit(
        target_action=first, on_exit=[controller('tmr_arm_controller'), controller('parallel_gripper_controller')]))
    ranges = [SetParameter(f'robot_description_planning.joint_limits.{joint}.{name}', value) for joint, (low, high) in JOINTS.items()
              for name, value in (('has_position_limits', True), ('min_position', low), ('max_position', high))]
    # Not scoped: the arm's launch file starts MoveIt some seconds later, and by then a scope with these numbers would be gone.
    moveit = GroupAction([*ranges, include(os.path.join(share, 'launch', 'tm5s_moveit.launch.py'), launch_rviz='false')], scoped=False)
    cameras = Node(package='ros_gz_image', executable='image_bridge', output='screen',
                   arguments=['/table_camera/image', '/tray_camera/image'], parameters=[SIM])
    scale = Node(package='ros_gz_bridge', executable='parameter_bridge', name='scale_bridge', output='screen',
                 arguments=['/vehicle_blue/tray_load@geometry_msgs/msg/WrenchStamped[gz.msgs.Wrench'], parameters=[SIM])
    both = GroupAction([vehicle, cameras, scale,
                        TimerAction(period=4.0, actions=[spawn, first]), then],       # Gazebo needs a moment before it takes a new model
                       condition=IfCondition(LaunchConfiguration('gazebo')))
    return LaunchDescription([
        DeclareLaunchArgument('gui', default_value='true'),
        DeclareLaunchArgument('gazebo', default_value='true'),
        DeclareLaunchArgument('mode', default_value='nav', choices=['nav', 'slam']),
        state, both, moveit])
