#!/usr/bin/env python3
"""Does MoveIt find a way between every spot on the table and the tray? Without Gazebo, a few seconds per round.

  plans.py OUT.json [ROUNDS]        (scripts/test_plans.sh starts MoveIt and runs this)

The arm's own program runs step by step, but nothing moves: each step is planned, and then the arm simply is where the plan
ends. The vehicle stands a little differently every time, up to 10 cm and 6 degrees off. Run this after moving the vehicle's
stop, the table or the arm, before trying it in Gazebo.
"""
import argparse
import collections
import json
import math
import os
import random
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parents[1] / 'ai-agent'),
                str(HERE.parent / 'tm5s_gazebo_pick_place/ros2_ws/src/tm5s_gripper_demo/scripts')]
import pick_place_demo as demo  # noqa: E402
from arm_numbers import VEHICLE  # noqa: E402
from make_extra import TRAY  # noqa: E402
from geometry_msgs.msg import Pose  # noqa: E402
from moveit_msgs.msg import AttachedCollisionObject, CollisionObject, PlanningScene, PlanningSceneWorld, RobotState  # noqa: E402
import rclpy  # noqa: E402
from robot_agent.arm_tools import AREAS, OBJECTS  # noqa: E402
from rosgraph_msgs.msg import Clock  # noqa: E402
from sensor_msgs.msg import JointState  # noqa: E402

START = {**dict(zip(demo.ARM_JOINTS, demo.READY)), **{j: 0.0 for j in demo.FINGER_JOINTS}}
joints = dict(START)            # where the arm "is"


def pretend_to_be_the_arm():
    """Time and joint angles, which MoveIt otherwise gets from Gazebo"""
    node = rclpy.create_node('pretended_arm')
    clock, state = node.create_publisher(Clock, '/clock', 10), node.create_publisher(JointState, '/joint_states', 10)
    while rclpy.ok():
        t, now = time.monotonic(), Clock()
        now.clock.sec, now.clock.nanosec = int(t), int(t % 1 * 1e9)
        msg = JointState(name=list(joints), position=[float(v) for v in joints.values()])
        msg.header.stamp = now.clock
        clock.publish(now)
        state.publish(msg)
        time.sleep(0.01)


class OnlyPlans(demo.PickPlace):
    """The arm's program with the three actions that move something replaced by planning alone"""
    seconds = 0.0

    def wait_ready(self):
        for client in (self.scene_cli, self.ik_cli, self.cart_cli):
            if not client.wait_for_service(timeout_sec=60):
                raise SystemExit('MoveIt is not running')
        self.move_ac.wait_for_server(timeout_sec=60)
        while self.joint_state is None:
            rclpy.spin_once(self, timeout_sec=0.1)

    def log(self, text):
        pass

    def forget(self, thing):
        for change in (PlanningScene(robot_state=RobotState(is_diff=True, attached_collision_objects=[AttachedCollisionObject(
                link_name=demo.EE_LINK, object=CollisionObject(id=thing, operation=CollisionObject.REMOVE))])),
                       PlanningScene(world=PlanningSceneWorld(collision_objects=[CollisionObject(id=thing, operation=CollisionObject.REMOVE)]))):
            change.is_diff = change.robot_state.is_diff = True
            self.wait(self.scene_cli.call_async(demo.ApplyPlanningScene.Request(scene=change)))       # false when it was not there

    def be_at(self, plan):
        joints.update(zip(plan.joint_names, plan.points[-1].positions))
        time.sleep(0.08)        # until MoveIt knows

    def _run_move(self, goal, label):
        goal.planning_options.plan_only = True
        began = time.monotonic()
        result = self.wait(self.wait(self.move_ac.send_goal_async(goal)).get_result_async(), 120.0).result
        self.seconds = max(self.seconds, time.monotonic() - began)
        if result.error_code.val != 1:
            raise RuntimeError(f'{label}: no way found')
        self.be_at(result.planned_trajectory.joint_trajectory)

    def cartesian(self, xyz, label, collisions=True):
        ask = demo.GetCartesianPath.Request(group_name=demo.ARM_GROUP, link_name=demo.EE_LINK, max_step=0.005, avoid_collisions=collisions)
        ask.header.frame_id, target = demo.FRAME, Pose(orientation=self.down)
        target.position.x, target.position.y, target.position.z = xyz
        ask.waypoints = [target]
        answer = self.wait(self.cart_cli.call_async(ask))
        if answer.fraction < 0.99:
            raise RuntimeError(f'{label}: only {100 * answer.fraction:.0f}% of the straight line')
        self.be_at(answer.solution.joint_trajectory)

    def gripper(self, q, label):
        joints.update(zip(demo.FINGER_JOINTS, (q, -q)))
        time.sleep(0.05)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out', type=Path)
    p.add_argument('rounds', type=int, nargs='?', default=3)
    a = p.parse_args()
    rclpy.init()
    threading.Thread(target=pretend_to_be_the_arm, daemon=True).start()
    rng, done, failed, slowest = random.Random(3), 0, collections.Counter(), 0.0

    def program(thing, start, end):
        radius, height, _ = OBJECTS[thing]
        return argparse.Namespace(stage='pick', cube_x=start[0], cube_y=start[1], place_x=end[0], place_y=end[1], speed=0.2,
                                  object_id=thing, object_shape='cylinder', object_radius=radius, object_height=height,
                                  grasp_yaw=0.0, grasp_q=None, obstacle=None)
    arm = OnlyPlans(program('bottle', AREAS['left'][0], TRAY))
    arm.wait_ready()
    for k in range(a.rounds):
        for thing in OBJECTS:
            for area, (spot, _) in AREAS.items():
                for onto in ('the tray', 'the table'):
                    x, y = (round(v + rng.uniform(-0.1, 0.1), 3) for v in TRAY)
                    yaw = math.pi + rng.uniform(-0.1, 0.1)
                    vehicle = demo.box('vehicle', VEHICLE, (x, y, VEHICLE[2] / 2))
                    vehicle.primitive_poses[0].orientation.z, vehicle.primitive_poses[0].orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
                    for old in OBJECTS:          # as the coordinator does: what was left from the last time is forgotten
                        arm.forget(old)
                    scene = PlanningScene()
                    scene.world.collision_objects = [vehicle]
                    arm.apply_scene(scene)
                    arm.args = program(thing, *((spot, (x, y)) if onto == 'the tray' else ((x, y), spot)))
                    arm.grasp_q, arm.seconds = min(0.04, 0.061 - arm.args.object_radius + 0.005), 0.0
                    joints.update(START)
                    time.sleep(0.1)
                    done += 1
                    try:
                        arm.run()
                    except RuntimeError as e:
                        failed[f'{thing} from/to {area}, onto {onto}: {e}'] += 1
                        print('FAIL', thing, area, onto, (x, y), e, flush=True)
                    slowest = max(slowest, arm.seconds)
        print(f'{done - sum(failed.values())}/{done}', flush=True)
    summary = {'found': f'{done - sum(failed.values())}/{done}', 'slowest_plan_s': round(slowest, 2), 'failed': dict(failed)}
    print('SUMMARY', json.dumps(summary), flush=True)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(summary, indent=1) + '\n')
    os._exit(0)


if __name__ == '__main__':
    main()
