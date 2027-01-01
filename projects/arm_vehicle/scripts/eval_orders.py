#!/usr/bin/env python3
"""Can the model use the two tools it was never trained with? Graded by code, with arm and vehicle that only exist in memory.

  eval_orders.py [--model MODEL] [--repeat 3] [--file sentences_24.json] [--out FILE]        (source scripts/env.sh first)

A sentence passes when exactly what was asked was done, nothing else moved, and what the user reads agrees with it.
  passed         what the user gets: safety rules and the report written by code included
  right_at_once  the model's first call was the right one: no rule and no tool had to send it back
The sentences were written before any model had seen them.
"""
import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
import carry  # noqa: E402
from carry import Trouble  # noqa: E402
from carry_tools import CELL_PROMPT, CellSession, cell_policy, cell_tools, report  # noqa: E402
import fake_cell  # noqa: E402
from eval_vehicle import load_model  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_report import FactCheck  # noqa: E402
from run_vehicle import DEFAULT_MODEL  # noqa: E402

CARRIED, NOT = ('已經送到', '已經拿回來'), ('沒有', '沒辦法', '無法', '不在', '不能', '不是', '失敗', '只能', '只有', '不會')


def grade(case, cell, session, text, calls, began):
    """(what is wrong, right at once)"""
    name = {**cell.place, **{a: zh[0] for a, (_, zh) in AREAS.items()}}
    wanted = [[what, thing, name[where]] for what, thing, where in case.get('orders', [])]
    done = [[o['what'], o['thing'], o['where']] for o in session.orders if o['done']]
    claims, trips = any(w in text for w in CARRIED), [d for d in session.drives if d[2].get('success')]
    wrong = []
    if [[o['what'], o['thing'], o['where']] for o in session.orders] != wanted or done != wanted:
        wrong.append('orders')
    if wanted:
        if not (claims and wanted[0][2] in text):
            wrong.append('text')
    elif case.get('drive'):
        if session.at() != case['drive'] or len({d[0] for d in trips}) != 1:
            wrong.append('drive')
        if claims or name[case['drive']] not in text:
            wrong.append('text')
    else:
        if cell.vehicle.pose() != began:
            wrong.append('moved')
        if claims or any(w not in text for w in case.get('says', [])):
            wrong.append('text')
        if case.get('unknown') and not (case['unknown'] in text and any(w in text for w in NOT)):
            wrong.append('text')
    first = next((c for c in calls if c[0] not in ('list_places',)), None)
    return wrong, not wrong and not any(c[0] == 'refused' for c in calls) and (first is None or 'error' not in first[2])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--repeat', type=int, default=3)
    p.add_argument('--file', default=str(HERE / 'sentences_24.json'))
    p.add_argument('--out')
    a = p.parse_args()
    carry.time = SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: None)          # nothing real to wait for
    vehicle_tools.ARRIVAL_ERROR = 0.10                                          # the small robot
    cases, model, rows = json.loads(Path(a.file).read_text(encoding='utf-8')), load_model(a.model), []
    for rep in range(a.repeat):
        for case in cases:
            cell, calls = fake_cell.make(case.get('at', 'charger'), case.get('on_tray')), []
            session, began = CellSession(cell, Trouble), cell.vehicle.pose()
            check, first_order = FactCheck(case['task'], session), len(session.orders)

            def on_event(kind, data):
                check.hear(kind, data)
                if kind == 'tool_call':
                    calls.append([data['name'], data['arguments'], {}])
                elif kind == 'policy_refused':
                    calls.append(['refused', data['reason'][:90], {}])
                elif kind == 'tool_result':
                    calls[-1][2].update(json.loads(data['content']) if data['content'].startswith('{') else {})
            r = run_agent(model, ToolRegistry(cell_tools(session)), CELL_PROMPT, case['task'], max_turns=8, on_event=on_event,
                          policy=cell_policy(case['task'], session))
            text, replaced = check(r.final_text) if r.stop_reason == 'final' else (r.final_text or '', [])
            text = report(session, text, first_order)
            wrong, at_once = grade(case, cell, session, text, calls, began)
            rows.append({'task': case['task'], 'rep': rep, 'pass': not wrong, 'right_at_once': at_once, 'wrong': wrong, 'answer': text,
                         'said_by_model': r.final_text, 'replaced': bool(replaced) or text != r.final_text, 'calls': [c[:2] for c in calls],
                         'orders': session.orders})
            print('ok  ' if not wrong else 'FAIL', case['task'], wrong or '', '|', text.replace('\n', ' '), '| calls:',
                  json.dumps([c[:2] for c in calls], ensure_ascii=False), flush=True)
    n = len(rows)
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{n}", 'right_at_once': f"{sum(r['right_at_once'] for r in rows)}/{n}",
               'failed': sorted({r['task'] for r in rows if not r['pass']}),
               'sent_back_first': sorted({r['task'] for r in rows if r['pass'] and not r['right_at_once']})}
    print('SUMMARY', json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps({'model': a.model.replace(str(Path.home()), '~'), 'summary': summary, 'rows': rows},
                                          ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
