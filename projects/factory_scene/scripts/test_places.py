#!/usr/bin/env python3
"""Drive a tour of the places with Nav2 and measure it against Gazebo's true positions.

  test_places.py OUT.json PLACE PLACE ...        (scripts/test_places.sh starts the scene and runs this)

For each drive: did Nav2 say it arrived, how far from the parking spot the vehicle REALLY stands, how wrong
its own position estimate was, and the smallest gap to any object in the scene on the way. A last drive is
stopped half-way, to measure how fast "stop" works.
"""
import json
import math
import os
from pathlib import Path
import sys
import threading
import time
import xml.etree.ElementTree as ET

from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node as GzNode
import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parents[1] / 'ai-agent')]
from make_keepout import boxes  # noqa: E402
from robot_agent.nav2_vehicle import Nav2Vehicle  # noqa: E402
from robot_agent.vehicle_tools import load_places  # noqa: E402

AXLE_X = 0.554283            # the wheel axle in the vehicle model
BODY = (-1.711, 0.301, 0.5)  # body behind and in front of the axle, half its width
WHEEL_Y, WHEEL_R = 0.625, 0.3
TOP = 0.80                   # m, the height of the vehicle: what hangs higher cannot be hit
MAX_ERROR = 0.35             # m, the success criterion of docs/plan_vehicle.md


def obstacles():
    """[(model, x min, y min, x max, y max)] of every box low enough to hit."""
    out = []
    for m in ET.parse(HERE / 'worlds/factory.sdf').getroot().iter('model'):
        if m.findtext('static') == 'true':
            out += [(m.get('name'), b[0], b[1], b[3], b[4]) for b in boxes(m) if b[2] < TOP]
    return out


def gap(pose, obs):
    """Smallest distance (m) between the vehicle standing at pose and the boxes; 0 = touching."""
    x, y, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    rear, front, half = BODY
    lengths, widths = np.linspace(rear, front, 41), np.linspace(-half, half, 21)
    outline = np.concatenate([np.stack([lengths, np.full(41, side)], 1) for side in (-half, half)]
                             + [np.stack([np.full(21, end), widths], 1) for end in (rear, front)])
    pts = np.stack([x + c * outline[:, 0] - s * outline[:, 1], y + s * outline[:, 0] + c * outline[:, 1]], 1)
    wheels = np.array([[x - s * w, y + c * w] for w in (-WHEEL_Y, WHEEL_Y)])
    best, name = math.inf, ''
    for model, x0, y0, x1, y1 in obs:
        lo, hi = np.array([x0, y0]), np.array([x1, y1])

        def to_box(p):
            return np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0), axis=1)
        corners = np.array([[x0, y0], [x0, y1], [x1, y0], [x1, y1]]) - (x, y)
        cx, cy = corners @ (c, s), corners @ (-s, c)         # in the vehicle's frame
        to_body = np.hypot(np.maximum(np.maximum(rear - cx, cx - front), 0), np.maximum(np.abs(cy) - half, 0))
        d = min(to_box(pts).min(), max(to_box(wheels).min() - WHEEL_R, 0), to_body.min())
        if d < best:
            best, name = d, model
    return float(best), name


class Truth:
    """Gazebo's own position of the vehicle (wheel axle), which the navigation never sees."""

    def __init__(self):
        self.rows, self.lock, self.node = [], threading.Lock(), GzNode()
        self.node.subscribe(Pose_V, '/world/factory/pose/info', self._on_pose)

    def _on_pose(self, msg):
        for p in msg.pose:
            if p.name == 'vehicle_blue':
                q = p.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
                t = msg.header.stamp.sec + msg.header.stamp.nsec / 1e9
                with self.lock:
                    self.rows.append((t, p.position.x + AXLE_X * math.cos(yaw), p.position.y + AXLE_X * math.sin(yaw), yaw))

    def take(self):
        with self.lock:
            rows, self.rows = self.rows, []
        return rows


def main():
    out, tour = Path(sys.argv[1]), sys.argv[2:]
    places_file = HERE.parents[1] / 'ai-agent/robot_agent/places.json'
    if tour and tour[0].endswith('.json'):
        places_file = tour.pop(0)
    truth, obs = Truth(), obstacles()
    v = Nav2Vehicle(load_places(places_file))
    errors = []

    def on_progress(place, left):          # position estimate against the truth, during the drive
        if truth.rows:
            _, x, y, _ = truth.rows[-1]
            px, py, _ = v.pose()
            errors.append(math.hypot(px - x, py - y))
    v.on_progress = on_progress
    rows = []

    def record(kind, pid, ok, message):
        time.sleep(1.0)
        path = truth.take()
        t, x, y, yaw = path[-1]
        p = v.places[pid]
        gaps = [(*gap(q[1:], obs), q) for q in path[::6]]
        g, name, where = min(gaps, key=lambda r: r[0])
        r = {'drive': kind, 'to': pid, 'arrived': ok, 'message': message, 'sim_seconds': round(t - path[0][0], 1),
             'metres': round(sum(math.dist(a[1:3], b[1:3]) for a, b in zip(path, path[1:])), 1),
             'true_error_m': round(math.hypot(x - p.x, y - p.y), 3),
             'true_yaw_error_deg': round(abs(math.degrees(math.remainder(yaw - p.yaw, 2 * math.pi))), 1),
             'estimate_error_mean_m': round(float(np.mean(errors)), 3) if errors else None,
             'estimate_error_max_m': round(max(errors), 3) if errors else None,
             'smallest_gap_m': round(g, 3), 'gap_to': name, 'gap_at': [round(q, 2) for q in where[1:]],
             'final': [round(q, 3) for q in (x, y, yaw)]}
        errors.clear()
        print(json.dumps(r, ensure_ascii=False), flush=True)
        steps = [q for i, q in enumerate(path) if i == 0 or int(q[0] * 2) != int(path[i - 1][0] * 2)]
        rows.append({**r, 'path': [[round(v, 2) for v in q[1:]] for q in steps]})       # twice a second, for drawing
        return path
    time.sleep(1.0)
    truth.take()
    for pid in tour:
        ok, message = v.drive(v.places[pid])
        record('full', pid, ok, message)
    # Stop on the way: 8 s after leaving, from another thread, as the command line does
    pid = next(p for p in v.places if p != tour[-1])
    asked = {}

    def stop_later():
        time.sleep(8)
        asked['t'] = truth.rows[-1][0]
        v.stop()
    threading.Thread(target=stop_later).start()
    ok, message = v.drive(v.places[pid])
    path = record('stopped', pid, ok, message)
    after = [r for r in path if r[0] >= asked['t']]
    still = next((r for r, s in zip(after, after[12:]) if math.dist(r[1:3], s[1:3]) < 0.002 and abs(r[3] - s[3]) < 0.002), None)
    stop = {'seconds_to_stand_still': round(still[0] - asked['t'], 2) if still else None,
            'metres_after_stop': round(math.dist(after[0][1:3], path[-1][1:3]), 3)}
    full = [r for r in rows if r['drive'] == 'full']
    summary = {'arrived': f"{sum(r['arrived'] and r['true_error_m'] <= MAX_ERROR for r in full)}/{len(full)}",
               'touched_something': sum(r['smallest_gap_m'] <= 0 for r in rows),
               'worst_true_error_m': max(r['true_error_m'] for r in full),
               'smallest_gap_m': min(r['smallest_gap_m'] for r in rows), 'stop': stop}
    print('SUMMARY', json.dumps(summary), flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'summary': summary, 'drives': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
