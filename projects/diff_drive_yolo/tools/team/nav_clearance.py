#!/usr/bin/env python3
"""Smallest clearance between vehicle_blue's body and the room's static obstacles.

  nav_clearance.py TRUTH.csv     (base_link = wheel axle pose t,x,y,yaw from nav_trial.py)
Body: the chassis box, 0.301 m ahead of and 1.711 m behind the axle, +-0.5 m. Obstacles (room world): pillars
(circles), walls and stubs (boxes). <= 0 means the body touched something.
"""
import csv
import math
import sys

PILLARS = [(0.3, 2.95, 0.15), (1.2, 0.8, 0.15)]
BOXES = [(-4.5, 2.0, 0.1, 8.5), (6.5, 2.0, 0.1, 8.5), (1.0, 6.0, 11.0, 0.1), (1.0, -2.5, 11.0, 0.1),
         (4.6, 5.2, 0.1, 1.6), (-2.6, -1.8, 1.4, 0.1)]   # centre x, y, size x, size y
FRONT_X, REAR_X, HY = 0.301, -1.711, 0.5


def to_body(px, py, x, y, yaw):
    dx, dy = px - x, py - y
    return dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw)


def point_box_dist(bx, by):
    return math.hypot(max(0.0, bx - FRONT_X, REAR_X - bx), max(0.0, abs(by) - HY))


def clearance(x, y, yaw):
    best = math.inf
    for px, py, r in PILLARS:
        best = min(best, point_box_dist(*to_body(px, py, x, y, yaw)) - r)
    for cx, cy, sx, sy in BOXES:   # sample the wall segment
        n = int(max(sx, sy) / 0.05) + 1
        for i in range(n + 1):
            f = i / n - 0.5
            px, py = (cx + f * sx, cy) if sx > sy else (cx, cy + f * sy)
            best = min(best, point_box_dist(*to_body(px, py, x, y, yaw)) - min(sx, sy) / 2)
    return best


rows = [r for r in csv.DictReader(open(sys.argv[1]))]
c = min(clearance(float(r['x']), float(r['y']), float(r['yaw'])) for r in rows[::5])
if len(sys.argv) > 2:   # PERSON x,y: also the body gap to that person (radius 0.25 m)
    qx, qy = (float(v) for v in sys.argv[2].split(','))
    g = min(point_box_dist(*to_body(qx, qy, float(r['x']), float(r['y']), float(r['yaw']))) - 0.25
            for r in rows)
    print(f'{c:.3f} person_gap={g:.3f}')
else:
    print(f'{c:.3f}')
