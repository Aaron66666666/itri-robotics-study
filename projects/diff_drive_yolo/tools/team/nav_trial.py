#!/usr/bin/env python3
"""One Nav2 trial: set the AMCL initial pose, send a goal, wait, report.

  nav_trial.py START_X START_Y START_YAW GOAL_X GOAL_Y GOAL_YAW OUT_PREFIX
Poses are the vehicle_blue CHASSIS in the Gazebo world frame. The map frame is
the odometry frame of the mapping run, i.e. the chassis start pose of the
default world (-0.151, 2.0, yaw 0) - MAP_IN_WORLD below.
Writes OUT_PREFIX.nav.json (result, time, AMCL error at the end) and logs the
Gazebo truth of the vehicle to OUT_PREFIX.truth.csv for the collision check.
"""
import json
import math
import os
import sys
import threading
import time

from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node as GzNode
from nav2_simple_commander.robot_navigator import BasicNavigator, TaskResult
import rclpy
from rclpy.executors import SingleThreadedExecutor
from tf2_ros import Buffer, TransformListener

MAP_IN_WORLD = (0.554, 2.0)    # base_link (wheel axle) at the mapping run's start (yaw 0)
AXLE_X = 0.554                 # wheel axle in the vehicle_blue model frame = base_link


def world_to_map(x, y):
    return x - MAP_IN_WORLD[0], y - MAP_IN_WORLD[1]


def pose(nav, x, y, yaw):
    p = PoseStamped()
    p.header.frame_id = 'map'
    p.header.stamp = nav.get_clock().now().to_msg()
    p.pose.position.x, p.pose.position.y = world_to_map(x, y)
    p.pose.orientation.z, p.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    return p


def _with_cov(p):
    msg = PoseWithCovarianceStamped()
    msg.header = p.header
    msg.pose.pose = p.pose
    msg.pose.covariance[0] = msg.pose.covariance[7] = 0.01    # 10 cm
    msg.pose.covariance[35] = 0.005                            # ~4 deg
    return msg


def main():
    sx, sy, syaw, gx, gy, gyaw = (float(v) for v in sys.argv[1:7])
    out = sys.argv[7]
    truth = {'rows': []}
    csv = open(out + '.truth.csv', 'w')
    csv.write('t,x,y,yaw\n')

    def on_pose(msg):
        for p in msg.pose:
            if p.name == 'vehicle_blue':
                q = p.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                cx = p.position.x + AXLE_X * math.cos(yaw)
                cy = p.position.y + AXLE_X * math.sin(yaw)
                truth['rows'].append((time.time(), cx, cy, yaw))
                csv.write(f'{time.time():.3f},{cx:.4f},{cy:.4f},{yaw:.4f}\n')
    gz = GzNode()
    gz.subscribe(Pose_V, '/world/diff_drive/pose/info', on_pose)

    rclpy.init()
    nav = BasicNavigator()
    amcl = {}
    sub_node = rclpy.create_node('trial_amcl')
    sub_node.create_subscription(PoseWithCovarianceStamped, '/amcl_pose',
                                 lambda m: amcl.update(x=m.pose.pose.position.x, y=m.pose.pose.position.y), 10)
    # The localisation estimate is the TF map -> chassis (/amcl_pose is only
    # published after the robot moved 0.25 m, so it can be stale at the goal).
    tf_buf = Buffer()
    TransformListener(tf_buf, sub_node)
    errors, samples = [], []

    def sample():
        try:
            t = tf_buf.lookup_transform('map', 'vehicle_blue/base_link', rclpy.time.Time())
        except Exception:  # noqa: BLE001  (not localised yet)
            return
        ex = t.transform.translation.x + MAP_IN_WORLD[0]
        ey = t.transform.translation.y + MAP_IN_WORLD[1]
        if truth['rows']:
            _, tx, ty, tyaw = truth['rows'][-1]
            errors.append(math.hypot(ex - tx, ey - ty))
            samples.append((round(time.time(), 2), round(ex, 3), round(ey, 3), round(tx, 3), round(ty, 3),
                            round(tyaw, 3)))
            amcl['tf'] = (ex, ey)
    sub_node.create_timer(0.5, sample)
    executor = SingleThreadedExecutor()   # not the global one: BasicNavigator spins that
    executor.add_node(sub_node)
    threading.Thread(target=executor.spin, daemon=True).start()
    # AMCL waits for this pose (set_initial_pose is off in nav2_vehicle.yaml: a
    # fixed initial pose there made AMCL start at the default start whatever the
    # spawn, and the navigator then took that as localised, 2026-11-28).
    def localisation_error():
        if 'tf' not in amcl or not truth['rows']:
            return None
        _, tx, ty, _ = truth['rows'][-1]
        return math.hypot(amcl['tf'][0] - tx, amcl['tf'][1] - ty)
    # Localise BEFORE waiting for Nav2: the planner's global costmap needs the
    # map -> chassis TF (from AMCL) to activate, so waiting for Nav2 first was a
    # deadlock that timed the planner out (2026-11-28, runs A and C).
    init = pose(nav, sx, sy, syaw)
    t_loc = time.time()
    while True:
        err = localisation_error()
        if err is not None and err < 0.15:
            break
        if time.time() - t_loc > 60:
            rep = {'start': [sx, sy, syaw], 'goal': [gx, gy, gyaw], 'result': 'NOT_LOCALISED',
                   'succeeded': False, 'initial_localisation_error_m': None if err is None else round(err, 3)}
            json.dump(rep, open(out + '.nav.json', 'w'), indent=1)
            print(json.dumps(rep), flush=True)
            os._exit(0)
        init.header.stamp = nav.get_clock().now().to_msg()
        nav.initial_pose_pub.publish(_with_cov(init))
        time.sleep(1.0)
    initial_error = round(localisation_error(), 3)
    nav.waitUntilNav2Active(localizer='bt_navigator')   # localised already: lifecycle only
    errors.clear()
    t0 = time.time()
    nav.goToPose(pose(nav, gx, gy, gyaw))
    while not nav.isTaskComplete():
        if time.time() - t0 > 150:
            nav.cancelTask()
            break
        time.sleep(0.2)
    result = nav.getResult()
    seconds = round(time.time() - t0, 1)
    time.sleep(1.5)
    end = truth['rows'][-1] if truth['rows'] else None
    rep = {'start': [sx, sy, syaw], 'goal': [gx, gy, gyaw], 'result': str(result).split('.')[-1],
           'succeeded': result == TaskResult.SUCCEEDED, 'seconds': seconds,
           'initial_localisation_error_m': initial_error}
    if end:
        rep['final_truth'] = [round(end[1], 3), round(end[2], 3), round(end[3], 3)]
        rep['goal_error_m'] = round(math.hypot(end[1] - gx, end[2] - gy), 3)
        rep['goal_yaw_error_rad'] = round(abs(math.atan2(math.sin(end[3] - gyaw), math.cos(end[3] - gyaw))), 3)
        if 'tf' in amcl:
            ax, ay = amcl['tf']
            rep['localisation_final_world'] = [round(ax, 3), round(ay, 3)]
            rep['localisation_error_final_m'] = round(math.hypot(ax - end[1], ay - end[2]), 3)
        if errors:
            rep['localisation_error_mean_m'] = round(sum(errors) / len(errors), 3)
            rep['localisation_error_max_m'] = round(max(errors), 3)
            rep['localisation_samples'] = len(errors)
    csv.close()
    rep['localisation_samples_t_est_truth'] = samples
    json.dump(rep, open(out + '.nav.json', 'w'), indent=1)
    print(json.dumps(rep), flush=True)
    os._exit(0)   # rclpy + gz-transport threads crashed on a normal exit


if __name__ == '__main__':
    main()
