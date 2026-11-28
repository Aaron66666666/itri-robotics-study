#!/usr/bin/env python3
"""Body gap between the vehicle and the walk-in person, from Gazebo truth.

  walkin_gap.py NAME.truth.csv NAME.walkin.csv
The vehicle comes from nav_trial.py's truth log (wheel axle, ~60 Hz); the
person from walk_in_person.py's log, whose px,py are the positions it set at
each row's time. (Its own vehicle columns, and the min_body_gap_to_person_m it
prints, can lag by seconds when its pose callback falls behind: 2026-11-29,
walkin_w_path_2 logged the vehicle 0.8 m behind where Gazebo had it.)
Prints one JSON line: the smallest gap, and the smallest while the vehicle
moved (faster than 0.05 m/s), with times from the start of the person log.
"""
import bisect
import csv
import json
import math
import sys

FRONT_X, REAR_X, HY = 0.301, -1.711, 0.5    # chassis box from the wheel axle (nav_clearance.py)
PERSON_R = 0.25


def gap(ax, ay, yaw, px, py):
    dx, dy = px - ax, py - ay
    bx = dx * math.cos(yaw) + dy * math.sin(yaw)
    by = -dx * math.sin(yaw) + dy * math.cos(yaw)
    return math.hypot(max(0.0, bx - FRONT_X, REAR_X - bx), max(0.0, abs(by) - HY)) - PERSON_R


def main():
    truth = [tuple(float(r[k]) for k in ('t', 'x', 'y', 'yaw')) for r in csv.DictReader(open(sys.argv[1]))]
    person = [tuple(float(r[k]) for k in ('t', 'px', 'py')) for r in csv.DictReader(open(sys.argv[2]))]
    pt = [p[0] for p in person]
    t0 = person[0][0]
    best, best_moving = None, None
    for i, (t, x, y, yaw) in enumerate(truth):
        k = bisect.bisect_right(pt, t) - 1
        if k < 0:
            continue
        g = gap(x, y, yaw, person[k][1], person[k][2])
        j = max(0, i - 12)    # ~0.2 s back
        dt = t - truth[j][0]
        speed = math.hypot(x - truth[j][1], y - truth[j][2]) / dt if dt > 0 else 0.0
        if best is None or g < best[0]:
            best = (g, t, speed)
        if speed > 0.05 and (best_moving is None or g < best_moving[0]):
            best_moving = (g, t, speed)
    out = {'min_gap_m': round(best[0], 3), 'at_s': round(best[1] - t0, 1),
           'speed_then': round(best[2], 2)}
    if best_moving:
        out.update(min_gap_moving_m=round(best_moving[0], 3), moving_at_s=round(best_moving[1] - t0, 1))
    print(json.dumps(out))


if __name__ == '__main__':
    main()
