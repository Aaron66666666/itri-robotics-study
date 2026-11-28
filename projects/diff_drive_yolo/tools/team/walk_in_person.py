#!/usr/bin/env python3
"""Person walks into the vehicle's route when it gets close, then stands there (plan item 4).

  walk_in_person.py "SX,SY" "EX,EY" TRIGGER_M OUT.csv [--speed 0.8] [--seconds 230]
Puts test_person at S. When vehicle_blue's wheel axle comes within TRIGGER_M of
E, the person walks to E at --speed and stays. Logs Gazebo truth (axle pose and
person) to OUT.csv; on exit prints one JSON line: walk times and the smallest
gap between the vehicle body and the person (body as in nav_clearance.py,
person radius 0.25 m; <= 0 means contact).
"""
import argparse
import json
import math
import signal
import sys
import time

from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.pose_pb2 import Pose
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node

AXLE = 0.554                     # wheel axle ahead of the model origin
FRONT_X, REAR_X, HY = 0.301, -1.711, 0.5
PERSON_R = 0.25


def body_gap(ax, ay, yaw, px, py):
    dx, dy = px - ax, py - ay
    bx = dx * math.cos(yaw) + dy * math.sin(yaw)
    by = -dx * math.sin(yaw) + dy * math.cos(yaw)
    return math.hypot(max(0.0, bx - FRONT_X, REAR_X - bx), max(0.0, abs(by) - HY)) - PERSON_R


def main():
    p = argparse.ArgumentParser()
    p.add_argument('start')
    p.add_argument('end')
    p.add_argument('trigger', type=float)
    p.add_argument('out')
    p.add_argument('--speed', type=float, default=0.8)
    p.add_argument('--seconds', type=float, default=230.0)
    a = p.parse_args()
    sx, sy = (float(v) for v in a.start.split(','))
    ex, ey = (float(v) for v in a.end.split(','))
    node = Node()
    state = {'veh': None, 'person': (sx, sy), 'min_gap': None, 'last': 0.0}
    out = open(a.out, 'w')
    out.write('t,ax,ay,yaw,px,py\n')

    def put(x, y, yaw):
        req = Pose()
        req.name = 'test_person'
        req.position.x, req.position.y = x, y
        req.orientation.z, req.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        node.request('/world/diff_drive/set_pose', req, Pose, Boolean, 500)
        state['person'] = (x, y)

    def on_pose(msg):
        for q in msg.pose:
            if q.name == 'vehicle_blue':
                o = q.orientation
                yaw = math.atan2(2 * (o.w * o.z + o.x * o.y), 1 - 2 * (o.y * o.y + o.z * o.z))
                ax = q.position.x + AXLE * math.cos(yaw)
                ay = q.position.y + AXLE * math.sin(yaw)
                state['veh'] = (ax, ay, yaw)
                px, py = state['person']
                g = body_gap(ax, ay, yaw, px, py)
                if state['min_gap'] is None or g < state['min_gap']:
                    state['min_gap'] = g
                now = time.time()
                if now - state['last'] >= 0.1:
                    out.write(f'{now:.2f},{ax:.3f},{ay:.3f},{yaw:.3f},{px:.3f},{py:.3f}\n')
                    state['last'] = now

    result = {'start': [sx, sy], 'end': [ex, ey], 'trigger_m': a.trigger}

    def finish(*_):
        try:
            out.flush()
        except RuntimeError:   # the signal arrived while the pose callback was writing
            pass
        result['min_body_gap_to_person_m'] = (round(state['min_gap'], 3)
                                              if state['min_gap'] is not None else None)
        print(json.dumps(result), flush=True)
        sys.exit(0)

    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)
    walk_yaw = math.atan2(ey - sy, ex - sx)
    put(sx, sy, walk_yaw)
    node.subscribe(Pose_V, '/world/diff_drive/pose/info', on_pose)
    t_end = time.monotonic() + a.seconds
    while time.monotonic() < t_end:
        v = state['veh']
        if v and math.hypot(v[0] - ex, v[1] - ey) <= a.trigger:
            break
        put(sx, sy, walk_yaw)    # keep the person parked until triggered
        time.sleep(0.1)
    else:
        result['triggered'] = False
        finish()
    result['walk_start'] = round(time.time(), 2)
    result['vehicle_at_trigger'] = [round(c, 3) for c in state['veh']]
    n = max(1, int(math.hypot(ex - sx, ey - sy) / a.speed / 0.1))
    t0 = time.monotonic()
    for i in range(1, n + 1):
        f = i / n
        put(sx + (ex - sx) * f, sy + (ey - sy) * f, walk_yaw)
        time.sleep(max(0.0, t0 + i * 0.1 - time.monotonic()))
    result['walk_end'] = round(time.time(), 2)
    while time.monotonic() < t_end:
        time.sleep(0.2)
    finish()


if __name__ == '__main__':
    main()
