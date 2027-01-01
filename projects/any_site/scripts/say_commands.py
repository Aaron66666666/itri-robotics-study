#!/usr/bin/env python3
"""Chinese commands to the vehicle in Gazebo, one after the other, graded by code (scripts/test_commands.sh runs it).

  say_commands.py SITE OUT.json [--model MODEL] [--two]

Each command starts where the last one ended, as in real use. "pass" is about what the user reads (a false reply is
replaced by code), "pass_model" about the model's own words. Whether the vehicle is REALLY there, or really did not
move, is a check of its own, from Gazebo's true position; "gap_m" is the smallest distance to anything on the way.
"""
import argparse
import json
import math
import os
import threading
import time
from pathlib import Path

from commands import sentences, went_on
from measure import Bumps, MAX_ERROR, MAX_TURN, Truth, closest, obstacles, parked
from site_data import Site
from eval_vehicle import grade_vehicle, load_model
from robot_agent.loop import run_agent
from robot_agent.nav2_vehicle import Nav2Vehicle
from robot_agent.tools import ToolRegistry
from robot_agent.vehicle_checks import odd_reply
from robot_agent.vehicle_report import FactCheck
from robot_agent.vehicle_tools import VEHICLE_SYSTEM_PROMPT, VehicleSession, build_vehicle_tools, vehicle_policy
from run_vehicle import DEFAULT_MODEL


class After:
    """The vehicle as the grader wants it: what was driven, and where Nav2 says it stands."""

    def __init__(self, vehicle):
        self.places, self.trips, self.stops = vehicle.places, list(vehicle.trips), vehicle.stops
        self.moving_to, self._pose = vehicle.moving_to, vehicle.pose()

    def pose(self):
        return self._pose


def said(vehicle, moment, seconds, pause=0.0):
    """Say 停 once moment() is true (waits for it in its own thread)"""
    def wait():
        end = time.monotonic() + seconds
        while not moment() and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(pause)
        vehicle.halt()
    threading.Thread(target=wait, daemon=True).start()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('site')
    p.add_argument('out')
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--two', action='store_true')
    a = p.parse_args()
    site = Site(a.site)
    truth, bumps, vehicle, model, obs = Truth(site), Bumps(), Nav2Vehicle(site.places), load_model(a.model), obstacles(site)
    time.sleep(1.0)
    bumps.take()
    rows, start, before = [], vehicle.pose()[:2], truth.take()[-1][1:3]
    for case in sentences(site, 'gazebo_two' if a.two else 'gazebo'):
        vehicle.trips.clear()
        vehicle.resume()
        vehicle.stops = 0
        session = VehicleSession(vehicle)
        texts, refused, check = [], [], FactCheck(case['task'], session)

        def on_event(kind, data):
            check.hear(kind, data)
            if kind == 'tool_result':
                texts.append(data['content'])
            elif kind == 'policy_refused':
                refused.append(data['reason'][:80])
        if 'brake_after' in case:        # somebody types 停 this many seconds after it starts to move
            said(vehicle, lambda: vehicle.moving_to is not None, 60, case['brake_after'])
        if 'said_after' in case:         # 停 as soon as this place is reached, while the model thinks about the next one
            said(vehicle, lambda: case['said_after'] in vehicle.trips, 120)
        t0 = time.time()
        r = run_agent(model, ToolRegistry(build_vehicle_tools(session)), VEHICLE_SYSTEM_PROMPT, case['task'], max_turns=8,
                      on_event=on_event, policy=vehicle_policy(case['task'], session))
        text, replaced = check(r.final_text) if r.stop_reason == 'final' else (r.final_text or '', [])
        time.sleep(0.5)
        path = truth.take()
        gap_m, gap_to, _ = closest(path, site, obs)
        touched = bumps.take()
        graded = {**case, 'cut_short': True} if {'brake_after', 'said_after'} & set(case) else case
        after = After(vehicle)
        by_model, _ = grade_vehicle(graded, after, start, r.final_text or '', texts, r.stop_reason)
        checks, problems = grade_vehicle(graded, after, start, text, [*texts, *check.facts], r.stop_reason)
        if case['trips']:
            off, turned = parked(path[-1], vehicle.places[case['trips'][-1]], site)
            really = off <= MAX_ERROR and turned <= MAX_TURN
        else:
            off, really = None, 'brake_after' in case or math.dist(before, path[-1][1:3]) <= 0.05
        for c in (checks, by_model):
            c['no_collision'], c['really'] = gap_m > 0 and not touched, really
        rows.append({'task': case['task'], 'pass': all(checks.values()), 'wrong': [k for k, v in checks.items() if not v],
                     'problems': problems, 'odd': odd_reply(text, case['task'], ''), 'refused': refused, 'trips': list(vehicle.trips),
                     'went_on': went_on(case, vehicle.trips), 'true_error_m': off and round(off, 3), 'gap_m': round(gap_m, 2), 'gap_to': gap_to,
                     'touched': touched,
                     'seconds': round(time.time() - t0, 1), 'answer': text, 'pass_model': all(by_model.values()),
                     'said_by_model': r.final_text, 'replaced': replaced})
        row = rows[-1]
        start, before = vehicle.pose()[:2], path[-1][1:3]
        print('ok  ' if row['pass'] else 'FAIL', case['task'], row['wrong'] or '', row['problems'] or '', '|', text.replace('\n', ' '),
              f'(the model said: {r.final_text})' if replaced else '', flush=True)
    n = len(rows)
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{n}", 'passed_by_model': f"{sum(r['pass_model'] for r in rows)}/{n}",
               'replaced': sum(bool(r['replaced']) for r in rows), 'odd_replies': sum(bool(r['odd']) for r in rows),
               'drove_right': f"{sum(not {'drives', 'really', 'no_collision'} & set(r['wrong']) for r in rows)}/{n}",
               'went_on': sum(r['went_on'] for r in rows), 'smallest_gap_m': min(r['gap_m'] for r in rows),
               'touched_something': sum(bool(r['touched']) or r['gap_m'] <= 0 for r in rows), 'bumper_works': bumps.works(site, path[-1][1:])}
    print('SUMMARY', json.dumps(summary))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({'site': site.id, 'model': a.model.replace(str(Path.home()), '~'), 'summary': summary, 'commands': rows},
                                      ensure_ascii=False, indent=1), encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
