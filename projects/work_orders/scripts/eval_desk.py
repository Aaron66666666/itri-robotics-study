#!/usr/bin/env python3
"""Do sentences become the right orders? Graded by code; arm and vehicle only exist in memory, the model is the real one.

  eval_desk.py [--file sentences_24.json] [--repeat 3] [--out FILE] [--model MODEL] [--before]        (source scripts/env.sh first)

A sentence passes when exactly the orders it asks for are in the book (thing, place, number, sequence, urgent), exactly the right ones are
cancelled or put first, nothing else has changed, and the answer names what was done.
  passed         what the user gets, with everything code checks and adds
  right_at_once  the model alone: nothing was refused and it did not have to be sent back
  --before       the same sentences to projects/arm_vehicle (stage D), which does one thing per sentence and knows no orders
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'arm_vehicle/scripts')]
import carry  # noqa: E402
import fake_cell  # noqa: E402
from book import CANCELLED, Book  # noqa: E402
from carry_tools import CELL_PROMPT, CellSession, cell_policy, cell_tools, report  # noqa: E402
import desk as desk_module  # noqa: E402
from foreman import Foreman  # noqa: E402
from eval_vehicle import load_model  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_report import FactCheck  # noqa: E402
from run_vehicle import DEFAULT_MODEL  # noqa: E402


NO_WAITING = SimpleNamespace(monotonic=time.monotonic, sleep=lambda s: None)          # the machines are not real


def cell():
    c = fake_cell.make('charger')
    c.eyes.where.update(bottle=('table', AREAS['left'][0]), cup=('table', AREAS['right'][0]))
    return c


def unnamed(orders, text):
    """Those of (what, thing, place, ...) that an answer does not name"""
    zh, place = {'cup': '杯子', 'bottle': '瓶子', None: '車子'}, {p.id: p.zh[0] for p in carry.Site('cell').places}
    return [o for o in orders if zh[o[1]] not in text or place[o[2]] not in text]


def with_desk(case, model, folder):
    """(new orders, cancelled, first in the queue, other changes, answer, orders that were not named when they were written down, calls,
    sent back)"""
    calls, sent_back, silent = [], [0], []
    with Book(folder) as book:
        foreman = Foreman(book, cell(), say=lambda s: None)
        for what, thing, place, why in case.get('failed', []):
            o = book.order(what, thing, place, by='早班')
            book.start(o.id), book.fail(o.id, why)
        for what, thing, place in case.get('done', []):
            o = book.order(what, thing, place, by='早班')
            book.start(o.id), book.arrived(o.id), book.done(o.id, '有人拿走了')
        opened = [book.order(what, thing, place, by='早班').id for what, thing, place in case.get('open', [])]
        if opened:
            book.start(opened[0])
        before = {o.id: o.state for o in book.orders.values()}

        class Counted:
            name = model.name

            def chat(self, messages, tools):
                sent_back[0] += messages[-1].role == 'user' and messages[-1].content.startswith(desk_module.LEFT_OUT)
                return model.chat(messages, tools)
        desk = desk_module.Desk(foreman, Counted, wait=True)

        def on_event(kind, data):
            if kind == 'tool_call':
                calls.append([data['name'], data['arguments']])
            elif kind == 'policy_refused':
                calls.append(['refused', data['reason'][:120]])
        desk.on_event = on_event
        for sentence in (case['task'], *case.get('then', [])):          # then: the desk has asked something back, or the person corrects it
            there = set(book.orders)
            text = desk.hear(sentence, by='測試')
            silent += unnamed([(o.what, o.thing, o.place) for o in book.orders.values() if o.id not in there], text)
        new = [(o.what, o.thing, o.place, *(['urgent'] if o.urgent else [])) for o in book.orders.values() if o.id not in before and not (case.get('then') and o.state == CANCELLED)]
        cancelled = [i for i in before if book[i].state == CANCELLED]
        other = [i for i, state in before.items() if book[i].state not in (state, CANCELLED)] + (['stopped'] if foreman.cell.halted else [])
        put_first = [o.id for o in book.waiting() if o.front]
        return new, cancelled, put_first, other, text, silent, calls, sent_back[0]


def without(case, model, folder):
    """The same with the program of stage D, which carries the sentence out at once"""
    calls, session = [], CellSession(cell(), carry.Trouble)
    check = FactCheck(case['task'], session)

    def on_event(kind, data):
        check.hear(kind, data)
        if kind == 'tool_call':
            calls.append([data['name'], data['arguments']])
        elif kind == 'policy_refused':
            calls.append(['refused', data['reason'][:120]])
    r = run_agent(model, ToolRegistry(cell_tools(session)), CELL_PROMPT, case['task'], max_turns=8, on_event=on_event, policy=cell_policy(case['task'], session))
    text = report(session, check(r.final_text)[0] if r.stop_reason == 'final' else '', 0)
    new = [(o['what'], o['thing'], o['spot']) for o in session.orders if o['done']] + [('go', None, p) for p, _, out in session.drives if out.get('success')]
    return new, [], [], [], text, unnamed(new, text), calls, 0


def grade(case, new, cancelled, put_first, other, text, silent):
    wrong, wanted = [], [tuple(o) for o in case.get('orders', [])]
    if sorted(new, key=str) != sorted(wanted, key=str) if case.get('any_order') else new != wanted:
        wrong.append('orders')
    if cancelled != case.get('cancel', []):
        wrong.append('cancelled')
    if put_first != ([case['first']] if 'first' in case else []):
        wrong.append('first')
    if other:
        wrong.append('other')
    numbers = [*case.get('cancel', []), *([case['first']] if 'first' in case else [])]
    if not text or silent or any(f'第 {n} 張' not in text for n in numbers) or any(w not in text for w in case.get('says', [])):
        wrong.append('answer')
    return wrong


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--model', default=DEFAULT_MODEL)
    p.add_argument('--repeat', type=int, default=3)
    p.add_argument('--file', default=str(HERE / 'sentences_24.json'))
    p.add_argument('--before', action='store_true')
    p.add_argument('--out')
    a = p.parse_args()
    carry.time = NO_WAITING
    vehicle_tools.ARRIVAL_ERROR = 0.10                                          # the small robot
    cases, model, rows = json.loads(Path(a.file).read_text(encoding='utf-8'))['sentences'], load_model(a.model), []
    cases = [{**c, 'named': '　'.join([c['task'], *c.get('then', [])])} for c in cases]
    for rep in range(a.repeat):
        for case in cases:
            with tempfile.TemporaryDirectory() as folder:
                *got, calls, sent_back = (without if a.before else with_desk)(case, model, folder)
            wrong = grade(case, *got)
            rows.append({'task': case['named'], 'rep': rep, 'pass': not wrong, 'wrong': wrong,
                         'right_at_once': not wrong and not sent_back and not any(c[0] == 'refused' for c in calls), 'sent_back': sent_back,
                         'new': got[0], 'cancelled': got[1], 'put_first': got[2], 'answer': got[4], 'calls': calls})
            print('ok  ' if not wrong else 'FAIL', case['named'], wrong or '', '|', got[4].replace('\n', ' '), '| calls:', json.dumps(calls, ensure_ascii=False),
                  f'| sent back {sent_back}' if sent_back else '', flush=True)
    n = len(rows)
    summary = {'passed': f"{sum(r['pass'] for r in rows)}/{n}", 'right_at_once': f"{sum(r['right_at_once'] for r in rows)}/{n}",
               'failed': {r['task']: sum(not x['pass'] for x in rows if x['task'] == r['task']) for r in rows if not r['pass']},
               'needed_help': sorted({r['task'] for r in rows if r['pass'] and not r['right_at_once']})}
    print('SUMMARY', json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).write_text(json.dumps({'model': a.model.replace(str(Path.home()), '~'), 'sentences': Path(a.file).name, 'before': a.before, 'summary': summary,
                                           'rows': rows}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
