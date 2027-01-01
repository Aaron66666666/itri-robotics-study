"""What the arm's side does by itself, without ROS running: stop and stay stopped, and is the gripper open?"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('moveit_msgs')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from arm_numbers import FINGER, READY  # noqa: E402
from arm_side import ArmSide  # noqa: E402


@pytest.fixture
def arm():
    a = object.__new__(ArmSide)
    a.sent, a.joints, a.last_moved = [], {}, 0.0
    a.arm, a.stop_moveit = SimpleNamespace(blocked=False), SimpleNamespace(publish=lambda m: a.sent.append(m.data))
    a.says = lambda bend, finger=0.0: a._on_joints(SimpleNamespace(name=[*READY, FINGER], position=[bend, *list(READY.values())[1:], finger]))
    return a


def test_stopped_stays_stopped(arm):
    """MoveIt may have been about to start a move when it was told to stop: whenever the arm moves after 停, tell it again"""
    for bend in (0.0, 0.1, 0.2):
        arm.says(bend)
    assert arm.sent == []                     # allowed to move
    arm.arm.blocked = True
    arm.says(0.2)
    arm.says(0.2001)                          # only noise
    assert arm.sent == []
    arm.says(0.25)
    assert arm.sent == ['stop']
    arm.says(0.3)
    assert arm.sent == ['stop', 'stop']


def test_is_the_gripper_open(arm):
    assert not arm.gripper_open()             # nobody knows yet
    arm.says(0.0, finger=0.0161)
    assert not arm.gripper_open()
    arm.says(0.0, finger=0.0012)
    assert arm.gripper_open()
