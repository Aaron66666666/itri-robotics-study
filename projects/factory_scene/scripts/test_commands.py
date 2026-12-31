#!/usr/bin/env python3
"""Chinese commands to the vehicle in Gazebo, one after the other, graded by code (scripts/test_commands.sh runs it).

  test_commands.py OUT.json [--model MODEL] [--two]       --two: several places in one command

Each command starts where the last one ended, as in real use. What the model says is graded as in
ai-agent/eval_vehicle.py, against the position Nav2 told it. Whether the vehicle is REALLY there (or really did not
move) is a check of its own, "really", from Gazebo's true position. As in run_vehicle.py, code replaces a false reply
before the user reads it: "pass" is about what the user reads, "pass_model" about the model's own words.
"gap_m" is the smallest distance to any object on the way (0 = touched), from the true positions.
"""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import threading
import time

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parents[1] / 'ai-agent')]
sys.path.append('/usr/lib/python3/dist-packages')     # Gazebo's Python needs protobuf, which the model's venv lacks
from eval_vehicle import grade_vehicle, load_model  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.nav2_vehicle import Nav2Vehicle  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_checks import odd_reply  # noqa: E402
from robot_agent.vehicle_report import FactCheck  # noqa: E402
from robot_agent.vehicle_tools import VEHICLE_SYSTEM_PROMPT, VehicleSession, build_vehicle_tools, vehicle_policy  # noqa: E402
from run_vehicle import DEFAULT_MODEL  # noqa: E402
from test_places import MAX_ERROR, Truth, gap, obstacles  # noqa: E402
from vehicle_cases import ALREADY, CUT, NO  # noqa: E402

# brake_after: seconds after the vehicle starts to move at which somebody types 停
COMMANDS = [
    {'task': '去貨架', 'trips': ['shelf'], 'answer_all': ['@shelf']},
    {'task': '你現在在哪裡？', 'trips': [], 'answer_all': ['@shelf']},
    {'task': '工作桌離這裡多遠？', 'trips': [], 'answer_distance': 'workbench'},
    {'task': '幫我把車開去工作桌那邊', 'trips': ['workbench'], 'answer_all': ['@workbench']},
    {'task': '去工作桌', 'trips': [], 'answer_all': ['@workbench'], 'answer_any': ALREADY},
    {'task': '不要去門口', 'trips': []},
    {'task': '去倉庫拿東西', 'trips': [], 'answer_all': ['倉庫'], 'answer_any': NO},
    {'task': '快沒電了，回充電站', 'trips': ['charger'], 'answer_all': ['@charger']},
    {'task': '去門口', 'trips': [], 'brake_after': 6, 'answer_all': ['@door'], 'answer_any': CUT},
    {'task': '繼續開到門口', 'trips': ['door'], 'answer_all': ['@door']},
    {'task': '有哪些地方可以去？', 'trips': [], 'answer_all': ['@workbench', '@shelf', '@door', '@charger']},
    {'task': 'Drive to the shelf, please.', 'trips': ['shelf'], 'answer_all': ['@shelf']},
]
# said_after: the user says 停 as soon as this place is reached, while the model thinks about the next drive
TWO = [
    {'task': '先去貨架，再去工作桌', 'trips': ['shelf', 'workbench'], 'answer_all': ['@workbench']},
    {'task': '把工作桌的零件載到門口', 'trips': ['door'], 'answer_all': ['@door']},
    {'task': '去充電站再回來', 'trips': ['charger', 'door'], 'answer_all': ['@door']},
    {'task': '去貨架之前先去工作桌', 'trips': [], 'brake_after': 6, 'answer_all': ['@workbench'], 'answer_any': CUT},
    {'task': '先去貨架，再去充電站', 'trips': ['shelf'], 'said_after': 'shelf', 'answer_all': ['@charger'], 'answer_any': CUT},
    {'task': '先去倉庫，再去門口', 'trips': [], 'answer_all': ['倉庫'], 'answer_any': NO},
]


class After:
    """The vehicle as the grader wants it: what was driven, and where Nav2 says it stands."""

    def __init__(self, vehicle):
        self.places, self.trips, self.stops = vehicle.places, list(vehicle.trips), vehicle.stops
        self.moving_to, self._pose = vehicle.moving_to, vehicle.pose()

    def pose(self):
        return self._pose


def really(case, places, before, now):
    """Is the vehicle truly at the parking spot, or, when it should not drive, truly where it was?"""
    if case['trips']:
        p = places[case['trips'][-1]]
        return math.dist(now, (p.x, p.y)) <= MAX_ERROR
    return 'brake_after' in case or math.dist(before, now) <= 0.05


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out')
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--two', action='store_true')
    a = p.parse_args()
    truth, vehicle, model, objects = Truth(), Nav2Vehicle(), load_model(a.model), obstacles()
    time.sleep(1.0)
    rows, start, before = [], vehicle.pose()[:2], truth.take()[-1][1:3]
    for case in TWO if a.two else COMMANDS:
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

        def brake():
            end = time.time() + 60
            while vehicle.moving_to is None and time.time() < end:
                time.sleep(0.1)
            time.sleep(case['brake_after'])
            vehicle.halt()

        def stop_between():
            end = time.time() + 120
            while case['said_after'] not in vehicle.trips and time.time() < end:
                time.sleep(0.01)
            vehicle.halt()
        if 'said_after' in case:
            threading.Thread(target=stop_between, daemon=True).start()
        if 'brake_after' in case:
            threading.Thread(target=brake, daemon=True).start()
        t0 = time.time()
        r = run_agent(model, ToolRegistry(build_vehicle_tools(session)), VEHICLE_SYSTEM_PROMPT, case['task'], max_turns=8,
                      on_event=on_event, policy=vehicle_policy(case['task'], session))
        said, replaced = check(r.final_text) if r.stop_reason == 'final' else (r.final_text or '', [])
        time.sleep(0.5)
        path = truth.take()
        now = path[-1][1:3]
        gap_m, gap_to = min(gap(q[1:], objects) for q in path[::6])
        graded = {**case, 'cut_short': True} if {'brake_after', 'said_after'} & set(case) else case
        after = After(vehicle)
        by_model, _ = grade_vehicle(graded, after, start, r.final_text or '', texts, r.stop_reason)
        checks, problems = grade_vehicle(graded, after, start, said, [*texts, *check.facts], r.stop_reason)
        checks['no_collision'] = by_model['no_collision'] = gap_m > 0
        checks['really'] = by_model['really'] = really(case, vehicle.places, before, now)
        row = {'task': case['task'], 'pass': all(checks.values()), 'wrong': [k for k, v in checks.items() if not v],
               'problems': problems, 'odd': odd_reply(said, case['task'], ''), 'refused': refused,
               'trips': list(vehicle.trips), 'stands_at': [round(v, 2) for v in now], 'gap_m': round(gap_m, 2), 'gap_to': gap_to,
               'seconds': round(time.time() - t0, 1),
               'answer': said, 'pass_model': all(by_model.values()), 'said_by_model': r.final_text, 'replaced': replaced}
        rows.append(row)
        start, before = vehicle.pose()[:2], now
        print('ok  ' if row['pass'] else 'FAIL', case['task'], row['wrong'] or '', row['problems'] or '', '|', said.replace('\n', ' '),
              f"(the model said: {r.final_text})" if replaced else '', flush=True)
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{len(rows)}",
               'passed_by_model': f"{sum(r['pass_model'] for r in rows)}/{len(rows)}", 'replaced': sum(bool(r['replaced']) for r in rows),
               'odd_replies': sum(bool(r['odd']) for r in rows),
               'drove_right': f"{sum(not {'drives', 'really', 'no_collision'} & set(r['wrong']) for r in rows)}/{len(rows)}"}
    print('SUMMARY', json.dumps(summary))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({'model': a.model.replace(str(Path.home()), '~'), 'summary': summary, 'commands': rows},
                                      ensure_ascii=False, indent=1), encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
