"""The arm as the coordinator sees it: pick something up here, put it down there, and is it out of the way?

The moving itself is projects/tm5s_gazebo_pick_place (run_pick_place.sh through ai-agent's GazeboArm), used unchanged:
table and tray are equally high, so the tray is just another spot for it. New is only that MoveIt is told where the
vehicle stands, so that the arm plans around it.
"""
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from geometry_msgs.msg import Pose
from moveit_msgs.msg import AttachedCollisionObject, CollisionObject, PlanningScene
from moveit_msgs.srv import ApplyPlanningScene
from sensor_msgs.msg import JointState
from shape_msgs.msg import SolidPrimitive
from std_msgs.msg import String

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(REPO / 'ai-agent')]
from robot_agent.arm_tools import GazeboArm, OBJECTS  # noqa: E402
from arm_numbers import FINGER, OPEN, READY, REACH, VEHICLE  # noqa: E402

FREE = Path(__file__).resolve().with_name('arm_free.py')


class StoppableArm(GazeboArm):
    """The same arm, but the program that moves it can be ended in the middle, and none starts while blocked."""
    process, blocked = None, False

    def _ros(self, cmd, timeout):
        p = self.process = subprocess.Popen(['bash', '-c', f"source /opt/ros/jazzy/setup.bash && cd '{self.scripts}' && {cmd}"],
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        if self.blocked:        # asked after the start: a stop said at this very moment is seen here or ends the program
            self.end()
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.end()
            raise
        finally:
            self.process = None
        return subprocess.CompletedProcess(cmd, p.returncode, out, err)

    def end(self):
        p = self.process
        if p and p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)


class ArmSide:
    def __init__(self, node):
        self.node, self.arm, self.joints, self.last_moved = node, StoppableArm(), {}, 0.0
        self.stop_moveit = node.create_publisher(String, '/trajectory_execution_event', 10)
        node.create_subscription(JointState, '/joint_states', self._on_joints, 10)
        self.scene = node.create_client(ApplyPlanningScene, '/apply_planning_scene')

    def _on_joints(self, msg):
        now = dict(zip(msg.name, msg.position))
        if any(abs(now[j] - self.joints.get(j, 99)) > 0.0005 for j in READY if j in now):
            self.last_moved = time.monotonic()
            if self.arm.blocked:          # MoveIt was about to start a move when it was told to stop: tell it again
                self.stop_moveit.publish(String(data='stop'))
        self.joints.update(now)

    def out_of_the_way(self):
        """Back in its waiting position over the table, and not moving: only then may the vehicle leave or come."""
        return bool(self.joints) and time.monotonic() - self.last_moved > 0.3 \
            and all(abs(math.remainder(self.joints.get(j, 99) - q, 2 * math.pi)) < 0.05 for j, q in READY.items())

    def gripper_open(self):
        return abs(self.joints.get(FINGER, 99) - OPEN) < 0.003

    def _tell_moveit(self, *objects, held=()):
        scene = PlanningScene(is_diff=True)
        scene.robot_state.is_diff = True
        scene.robot_state.attached_collision_objects = list(held)
        scene.world.collision_objects = list(objects)
        done = self.scene.call_async(ApplyPlanningScene.Request(scene=scene))
        end = time.monotonic() + 10
        while not done.done() and time.monotonic() < end:
            time.sleep(0.02)
        return done.done() and done.result().success

    def vehicle_is_at(self, pose):
        """Tell MoveIt where the vehicle stands, (x, y, direction) in the arm's frame; None = it is gone.
        What MoveIt remembers of cup and bottle is forgotten too: they may be on the vehicle, and the pick adds what it needs."""
        for name in ('vehicle', *OBJECTS):
            self._tell_moveit(CollisionObject(id=name, operation=CollisionObject.REMOVE))       # false when it was not there
        if not pose:
            return True
        p, box = Pose(), CollisionObject(id='vehicle', operation=CollisionObject.ADD)
        box.header.frame_id = 'world'
        p.position.x, p.position.y, p.position.z = float(pose[0]), float(pose[1]), VEHICLE[2] / 2
        p.orientation.z, p.orientation.w = math.sin(pose[2] / 2), math.cos(pose[2] / 2)
        box.primitives, box.primitive_poses = [SolidPrimitive(type=SolidPrimitive.BOX, dimensions=list(VEHICLE))], [p]
        return self._tell_moveit(box)

    def halt(self):
        """Stop where it is, now. The program that plans the next move is ended first, or it would start that move."""
        self.may_move(False)
        self.arm.end()
        for _ in range(3):
            self.stop_moveit.publish(String(data='stop'))
            time.sleep(0.02)

    def may_move(self, yes):
        self.arm.blocked = not yes

    def let_go(self):
        """Open the gripper where the arm stands"""
        return self.arm._ros(f"/usr/bin/python3 '{FREE}' open", 60).returncode == 0

    def go_home(self):
        """Straight up, then back to the waiting position. MoveIt must forget what it believes is in the gripper first: when it
        lets go of it, it puts it between the fingers, calls that a collision and refuses to move."""
        for name in OBJECTS:
            held = AttachedCollisionObject(link_name='flange')
            held.object.id, held.object.operation = name, CollisionObject.REMOVE
            self._tell_moveit(held=[held])
            self._tell_moveit(CollisionObject(id=name, operation=CollisionObject.REMOVE))
        return self.arm._ros(f"/usr/bin/python3 '{FREE}' home", 200).returncode == 0

    def reaches(self, x, y):
        return REACH[0] <= math.hypot(x, y) <= REACH[1]

    def move(self, thing, start, end, others):
        """(worked, message). others: [(name, x, y)] of what else stands near the start"""
        if thing not in OBJECTS:
            return False, f'the gripper has no setting for {thing}'
        return self.arm.pick(thing, start, end, others)
