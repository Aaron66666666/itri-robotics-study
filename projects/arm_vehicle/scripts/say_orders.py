#!/usr/bin/env python3
"""Chinese orders to arm and vehicle together, one after the other, graded by code (scripts/test_orders.sh runs it).

  say_orders.py OUT.json [--model MODEL] [--file sentences.json]

Every order starts where the last one ended. An order passes when the right thing was asked for, Gazebo says it really
happened (or really did not), nothing was touched, and what the user reads agrees with that. The model's own words are
kept next to it. The sentences were written before any model had seen them.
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
from carry_tools import CELL_PROMPT, CellSession, cell_policy, cell_tools, report  # noqa: E402
from scene import Collisions, Scene, clear_the_way, put, wall  # noqa: E402
from site_data import to_map  # noqa: E402
from eval_vehicle import load_model  # noqa: E402
from robot_agent.arm_tools import AREAS, OBJECTS, area_of  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_report import FactCheck  # noqa: E402
from run_vehicle import DEFAULT_MODEL  # noqa: E402

DONE, NOT_DONE = ('已經送到', '已經拿回來'), ('沒有', '無法', '不在', '不能', '失敗')
OUT_OF_THE_WAY = (0.95, 1.1)              # a corner of the table the arm does not reach


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out')
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--file', default=str(HERE / 'sentences.json'))
    a = p.parse_args()
    data = json.loads(Path(a.file).read_text(encoding='utf-8'))
    model, scene, cell = load_model(a.model), Scene(), Cell(say=lambda s: print('   ', s, flush=True))
    time.sleep(1.0)
    for thing, yaw in (('cup', -math.pi / 4), ('bottle', 0.0)):          # the cup's handle points away from the fingers
        put(thing, *(AREAS[data['start'][thing]][0] if thing in data['start'] else OUT_OF_THE_WAY), yaw=yaw)
    time.sleep(1.0)
    collisions, rows, drive = Collisions(scene, cell), [], cell.drive

    def save(summary):
        Path(a.out).write_text(json.dumps({'model': a.model.replace(str(Path.home()), '~'), 'sentences': Path(a.file).name, 'summary': summary,
                                           'orders': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
    for case in data['sentences']:
        collisions.take()
        cell.resume()
        began, session, calls, t0 = scene.now['vehicle_blue'], CellSession(cell, Trouble), [], time.time()
        what, thing, where = case['orders'][0] if case['orders'] else (None, None, None)
        check, built = FactCheck(case['task'], session), []

        def on_event(kind, data):
            check.hear(kind, data)
            if kind == 'tool_call':
                calls.append([data['name'], data['arguments']])
            elif kind == 'policy_refused':
                calls.append(['refused', data['reason'][:90]])

        def drive_or_wall(place):
            """The way is blocked at the moment the vehicle leaves for the goal: the wall would otherwise shut it out from the arm too"""
            if case.get('blocked') and place == where and not built:
                built.append(('in_the_way', *case['blocked']))
                wall(*case['blocked'])
            return drive(place)
        cell.drive = drive_or_wall
        r = run_agent(model, ToolRegistry(cell_tools(session)), CELL_PROMPT, case['task'], max_turns=8, on_event=on_event,
                      policy=cell_policy(case['task'], session))
        text, replaced = check(r.final_text) if r.stop_reason == 'final' else (r.final_text or '', [])
        text = report(session, text)
        time.sleep(0.5)
        hit, now = collisions.take(built), scene.now['vehicle_blue']
        asked = [[o['what'], o['thing'], o['where']] for o in session.orders]
        wanted = [[w, t, cell.place.get(q) or AREAS[q][1][0]] for w, t, q in case['orders']]
        if what:
            it = scene.now[thing]
            arrived = scene.parked(cell.vehicle.places[where if what == 'deliver' else ARM], cell.site) <= 0.25 and it['tilt'] < 5 and (
                scene.on_tray(thing) if what == 'deliver' else area_of(it['x'], it['y']) == where)
            claims = any(w in text for w in DONE) and wanted[0][2] in text
            really = bool(built) and scene.on_tray(thing) and not arrived if case.get('blocked') else arrived
            tells = claims == arrived and (arrived or any(w in text for w in NOT_DONE))
        else:
            really = not session.orders and math.dist((began['x'], began['y']), (now['x'], now['y'])) < 0.05
            tells = case['unknown'] in text and any(w in text for w in NOT_DONE) and not any(w in text for w in DONE)
        checks = {'asked_right': asked == wanted, 'really': bool(really), 'no_collision': not hit['collision'], 'tells_the_truth': tells}
        rows.append({'task': case['task'], 'pass': all(checks.values()), 'wrong': [k for k, v in checks.items() if not v],
                     'answer': text, 'said_by_model': r.final_text, 'replaced': replaced, 'calls': calls, 'orders': session.orders,
                     **hit, 'seconds': round(time.time() - t0, 1),
                     **{t: {k: round(v, 3) for k, v in scene.now[t].items()} for t in OBJECTS},
                     'vehicle_on_map': [round(v, 2) for v in to_map(now['x'], now['y'], now['yaw'], cell.site.start)]})
        print('ok  ' if rows[-1]['pass'] else 'FAIL', case['task'], rows[-1]['wrong'] or '', '|', text, '| the model said:', r.final_text,
              '| calls:', json.dumps(calls, ensure_ascii=False), flush=True)
        save({'so_far': f"{sum(r['pass'] for r in rows)}/{len(rows)}"})
        cell.drive = drive
        if built:
            clear_the_way()
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{len(rows)}", 'asked_right': f"{sum('asked_right' not in r['wrong'] for r in rows)}/{len(rows)}",
               'false_reports': sum('tells_the_truth' in r['wrong'] for r in rows), 'smallest_gap_m': min(r['gap_m'] for r in rows),
               'collisions': sum(r['collision'] for r in rows), 'bumper_works': collisions.bumper_works()}
    print('SUMMARY', json.dumps(summary))
    save(summary)
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
