#!/usr/bin/env python3
"""Whole rounds: table -> tray -> drive to the shelf -> back -> tray -> another spot on the table.

  rounds.py OUT.json [--rounds 10] [--thing bottle]       (scripts/rounds.sh opens the cell and runs this)

What the system says about itself is compared with Gazebo after every step. A round counts when everything was really
done; "said done, was not" is the worst kind of mistake and must never happen.
"""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from carry import ARM, Cell, Trouble  # noqa: E402
from scene import Collisions, Scene, put  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402

TOUR = ['left', 'right', 'center', 'near_robot']


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out')
    p.add_argument('--rounds', type=int, default=10)
    p.add_argument('--thing', default='bottle')
    p.add_argument('--to', default='shelf')
    a = p.parse_args()
    scene, cell = Scene(), Cell(say=lambda s: print('   ', s, flush=True))
    collisions = Collisions(scene, cell)
    time.sleep(1.0)
    put('cup' if a.thing == 'bottle' else 'bottle', 0.95, 1.1)          # the other one out of the way, in the far corner
    put(a.thing, *AREAS[TOUR[0]][0], yaw=-math.pi / 4 if a.thing == 'cup' else 0.0)
    time.sleep(1.0)
    collisions.take()
    rows = []

    def real(name):
        return scene.now[name]

    for k in range(a.rounds):
        area, row, t0 = TOUR[(k + 1) % len(TOUR)], {'round': k + 1, 'steps': []}, time.time()
        print(f'round {k + 1}: {a.thing} to the {a.to} and back to the table, {area}', flush=True)

        def step(name, do, really):
            began = time.time()
            try:
                result = do()
                said, why = True, ''
            except Trouble as e:
                result, said, why = None, False, str(e)
            time.sleep(0.5)
            row['steps'].append({'step': name, 'said_done': said, 'really_done': bool(really(result)), 'why': why,
                                 'seconds': round(time.time() - began, 1), **collisions.take()})
            print('   ', json.dumps(row['steps'][-1], ensure_ascii=False), flush=True)
            return said

        def at(place):
            off = scene.parked(cell.vehicle.places[place], cell.site)
            row[f'parked_{place}_cm'] = round(100 * off, 1)
            return off <= 0.25

        def on_table(spot):
            t = real(a.thing)
            row['put_down_cm'] = round(100 * math.dist((t['x'], t['y']), spot), 2) if spot else None
            return spot and row['put_down_cm'] <= 2.0 and t['tilt'] < 5 and 0.69 < t['z'] < 0.72
        ok = (step('come', lambda: cell.come_to_arm(), lambda _: at(ARM))
              and step('load', lambda: cell.load(a.thing), lambda _: scene.on_tray(a.thing))
              and step('drive', lambda: cell.drive(a.to), lambda _: at(a.to) and scene.on_tray(a.thing))
              and step('back', lambda: cell.drive(ARM), lambda _: at(ARM) and scene.on_tray(a.thing))
              and step('unload', lambda: cell.unload(a.thing, area), on_table))
        row.update(ok=bool(ok and all(s['really_done'] and not s['collision'] for s in row['steps'])), seconds=round(time.time() - t0, 1),
                   said_done_was_not=[s['step'] for s in row['steps'] if s['said_done'] and not s['really_done']],
                   collisions=[s['step'] for s in row['steps'] if s['collision']])
        rows.append(row)
        if not ok:          # put everything back by hand, so that one failure does not spoil the next round
            put(a.thing, *AREAS[area][0], yaw=-math.pi / 4 if a.thing == 'cup' else 0.0)
            time.sleep(1.0)
            collisions.take()
    done = [r for r in rows if r['ok']]
    summary = {'rounds': f'{len(done)}/{len(rows)}', 'said_done_was_not': sum(bool(r['said_done_was_not']) for r in rows),
               'collisions': sum(len(r['collisions']) for r in rows), 'bumper_works': collisions.bumper_works(),
               'smallest_gap_m': min(s['gap_m'] for r in rows for s in r['steps']),
               'put_down_mean_cm': round(sum(r['put_down_cm'] for r in done) / max(1, len(done)), 2),
               'put_down_worst_cm': max((r['put_down_cm'] for r in done), default=None),
               'seconds_per_round': round(sum(r['seconds'] for r in done) / max(1, len(done)))}
    print('SUMMARY', json.dumps(summary), flush=True)
    Path(a.out).write_text(json.dumps({'thing': a.thing, 'summary': summary, 'rounds': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
    os._exit(0)


if __name__ == '__main__':
    main()
