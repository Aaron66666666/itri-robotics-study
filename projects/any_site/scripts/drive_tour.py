#!/usr/bin/env python3
"""Drive to every place of a site, twice in different orders, and compare with Gazebo's true positions.

  drive_tour.py SITE OUT.json [PLACE ...]        (scripts/test_places.sh opens the site and runs this)

For each drive: did Nav2 say it arrived, how far from the parking spot the vehicle REALLY stands, how wrong its own
idea of the position was, and the smallest gap to anything on the way. A last drive is stopped half-way.
"""
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
from measure import Bumps, MAX_ERROR, MAX_TURN, Truth, closest, obstacles, on_map, parked
from site_data import Site
from robot_agent.nav2_vehicle import Nav2Vehicle


def main():
    site, out, tour = Site(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    ids = [p.id for p in site.places]
    if not tour:          # every place twice, never from and to the same pair in the same direction
        tour = ids[1:] + ids[:1] + ids[:0:-2] + ids[-2:0:-2] + ids[:1]
    truth, bumps, obs, rows, errors = Truth(site), Bumps(), obstacles(site), [], []
    v = Nav2Vehicle(site.places)

    def on_progress(place, left):          # the vehicle's own idea of its position against the truth
        if truth.rows:
            x, y, _ = on_map(truth.rows[-1], site)
            px, py, _ = v.pose()
            errors.append(math.hypot(px - x, py - y))
    v.on_progress = on_progress

    def record(kind, pid, ok, message):
        time.sleep(1.0)
        path = truth.take()
        off, turned = parked(path[-1], v.places[pid], site)
        g, name, where = closest(path, site, obs)
        r = {'drive': kind, 'to': pid, 'arrived': ok, 'message': message, 'sim_seconds': round(path[-1][0] - path[0][0], 1),
             'metres': round(sum(math.dist(a[1:3], b[1:3]) for a, b in zip(path, path[1:])), 1),
             'true_error_m': round(off, 3), 'true_turn_deg': round(turned, 1),
             'estimate_error_mean_m': round(float(np.mean(errors)), 3) if errors else None,
             'estimate_error_max_m': round(max(errors), 3) if errors else None,
             'smallest_gap_m': round(g, 3), 'gap_to': name, 'gap_at': where, 'touched': bumps.take()}
        errors.clear()
        print(json.dumps(r, ensure_ascii=False), flush=True)
        steps = [q for i, q in enumerate(path) if i == 0 or int(q[0] * 2) != int(path[i - 1][0] * 2)]
        rows.append({**r, 'path': [[round(k, 2) for k in on_map(q, site)] for q in steps]})       # twice a second, for drawing
        return path
    time.sleep(1.0)
    truth.take()
    bumps.take()
    for pid in tour:
        ok, message = v.drive(v.places[pid])
        record('full', pid, ok, message)
    pid, asked = next(i for i in ids if i != tour[-1]), {}

    def stop_later():
        time.sleep(6)
        asked['t'] = truth.rows[-1][0]
        v.stop()
    threading.Thread(target=stop_later).start()
    ok, message = v.drive(v.places[pid])
    path = record('stopped', pid, ok, message)
    after = [r for r in path if r[0] >= asked['t']]
    still = next((r for r, s in zip(after, after[12:]) if math.dist(r[1:3], s[1:3]) < 0.002 and abs(r[3] - s[3]) < 0.002), None)
    full = [r for r in rows if r['drive'] == 'full']
    good = [r for r in full if r['arrived'] and r['true_error_m'] <= MAX_ERROR and r['true_turn_deg'] <= MAX_TURN]
    summary = {'arrived': f'{len(good)}/{len(full)}', 'touched_something': sum(r['smallest_gap_m'] <= 0 or bool(r['touched']) for r in rows),
               'mean_error_m': round(float(np.mean([r['true_error_m'] for r in full])), 3),
               'worst_error_m': max(r['true_error_m'] for r in full), 'worst_turn_deg': max(r['true_turn_deg'] for r in full),
               'smallest_gap_m': min(r['smallest_gap_m'] for r in rows), 'metres': round(sum(r['metres'] for r in rows)),
               'stop': {'seconds_to_stand_still': round(still[0] - asked['t'], 2) if still else None,
                        'metres_after_stop': round(math.dist(after[0][1:3], path[-1][1:3]), 3)}}
    summary['bumper_works'] = bumps.works(site, path[-1][1:])
    print('SUMMARY', json.dumps(summary), flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'site': site.id, 'summary': summary, 'drives': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
