#!/usr/bin/env python3
"""After 停 in the middle of an arm's move (ArmSide starts this, so that another 停 can end it):

  arm_free.py open      open the gripper; nothing else moves
  arm_free.py home      straight up, out from between whatever stands there, then back to the waiting position

Every move is one of the arm's own program (projects/tm5s_gazebo_pick_place), which is used unchanged.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

from moveit_msgs.srv import GetPositionFK
import rclpy

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'ai-agent'), str(REPO / 'projects/tm5s_gazebo_pick_place/ros2_ws/src/tm5s_gripper_demo/scripts')]
import pick_place_demo as demo  # noqa: E402
from robot_agent.arm_tools import OBJECTS  # noqa: E402


def above(height):
    """The flange's height from which the arm went down to a thing this high, and to which it can go back"""
    grasp = max(demo.GRASP_TOOL_Z_ABOVE_CUBE_BOTTOM, height + demo.GRIPPER_BODY_BOTTOM + 0.005)
    return demo.TABLE_TOP_Z + grasp + demo.APPROACH_HEIGHT


def flange(arm):
    fk = arm.create_client(GetPositionFK, '/compute_fk')
    if not fk.wait_for_service(timeout_sec=10.0):
        raise RuntimeError('service /compute_fk unavailable')
    request = GetPositionFK.Request(fk_link_names=[demo.EE_LINK])
    request.header.frame_id, request.robot_state.joint_state = demo.FRAME, arm.joint_state
    p = arm.wait(fk.call_async(request)).pose_stamped[0].pose.position
    return p.x, p.y, p.z


def home(arm):
    x, y, z = flange(arm)
    for top in sorted({above(height) for _, height, _ in OBJECTS.values()}, reverse=True):
        if z > top - 0.01:
            break                       # high enough already
        try:
            arm.cartesian((x, y, top), 'straight up')
            break
        except RuntimeError as e:       # so high up the arm does not reach this far out: a little less, then
            arm.log(str(e))
    if arm.move_joints(demo.READY, 'back to the waiting position') > 0.05:
        raise RuntimeError('it did not get there')


def main():
    rclpy.init()
    arm = demo.PickPlace(SimpleNamespace(grasp_yaw=0.0, grasp_q=0.0, speed=0.2))
    try:
        arm.wait_ready()
        home(arm) if sys.argv[1] == 'home' else arm.gripper(demo.OPEN_Q, 'gripper open')
    except RuntimeError as e:
        arm.get_logger().error(str(e))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
