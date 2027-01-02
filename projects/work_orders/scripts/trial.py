#!/usr/bin/env python3
"""The foreman in Gazebo, tested from outside: orders, buttons and questions go through his interface like those of any other program,
the people are played by people.py, and what is true comes from Gazebo. Criteria: docs/plan_factory.md, stage E.

  trial.py OUT.json SCENARIO ...        (scripts/test_trial.sh opens the cell and runs this)

  ten      ten orders at once, and an urgent one, said as a sentence while the machines work
  trouble  the way is blocked; nobody takes it; a place that does not exist; and the order after them
  stops    停 while the arm holds a thing, while the vehicle drives, while it waits for somebody; typed, while the arm goes back after
           「看過了」; and 停, 繼續, 停 in one breath
  killed   kill -9 at the same three moments, and once the program hangs
  auto     orders by the clock and by "it is empty"; then the vehicle is carried away while it stands there
  blind    the vehicle's laser falls silent on the way
  missed   somebody pushes the cup aside when the arm comes for it: the gripper closes on nothing, and he has to try again
  alone    the watcher is killed on the way: nobody would stop the machines any more if the foreman died as well
  leaving  in a real terminal, with real keys: Ctrl+C while the arm moves and while the vehicle drives, the window closed, q; and the two
           keys one presses by accident, Ctrl+S and Ctrl+Z, after which everything has to go on
  hour     forty orders, drawn at random: about an hour in which nobody helps
Times until everything stands still are given twice: s by the clock of the simulation, real_s by the one on the wall (the simulation
is slower, so that is the larger one, and the one that is compared with the criteria).
"""
import csv
import io
import json
import math
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'arm_vehicle/scripts')]
from arm_numbers import READY  # noqa: E402
from people import People  # noqa: E402
from scene import Scene, clear_the_way, put, wall  # noqa: E402
from terminal import Window, alive, everything_below  # noqa: E402
import measure  # noqa: E402
from site_data import Site  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402
from watch import children  # noqa: E402
import rclpy  # noqa: E402
from rclpy.qos import qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import JointState, LaserScan  # noqa: E402

PORT = 8091
TURNED = {'bottle': 0.0, 'cup': -math.pi / 4}
USUAL = {'bottle': 'left', 'cup': 'right'}
WATCH = 10.0                                    # real s in which nothing may move
STILL = {'arm': 0.002, 'vehicle': 0.002}        # rad, m within 0.2 s
DOOR = (1.75, -3.95, 1.95, 2.15)                # a wall here: no way to the door and to the shelf


class Trial:
    def __init__(self, folder):
        self.folder, self.site, self.scene, self.bumps = Path(folder), Site('cell'), Scene(), measure.Bumps()
        self.boxes, self.path, self.joints, self.clock, self.smallest = measure.obstacles(self.site), [], [], [], (math.inf, '')
        rclpy.init()
        self.node = rclpy.create_node('trial')
        self.node.create_subscription(JointState, '/joint_states', self._on_joints, 50)
        threading.Thread(target=rclpy.spin, args=(self.node,), daemon=True).start()
        self.people = People(self.scene, self.site, say=lambda s: print('   ', s, flush=True))
        self.process, self.slowest, self.seen_needs, self.both = None, 0.0, [], 0.0
        while not {'t', 'vehicle_blue', 'bottle', 'cup'} <= set(self.scene.now):
            time.sleep(0.2)

    def _on_joints(self, m):
        now = dict(zip(m.name, m.position))
        if all(j in now for j in READY):
            self.joints.append((m.header.stamp.sec + m.header.stamp.nanosec / 1e9, [now[j] for j in READY]))

    # ---------- the foreman's program ----------
    def begin(self, name, *more, model=False, rules=None, again=False, window=False):
        """again: the same book once more, and everything stays where it is. window: in a terminal of its own"""
        if not again:
            for thing, area in USUAL.items():
                put(thing, *AREAS[area][0], yaw=TURNED[thing])
            self.people.events, self.people.gone, self.people.nobody_at, self.records = [], {}, set(), self.folder / name
        rules_file = self.folder / f'{name}_rules.json'
        rules_file.write_text(json.dumps(rules or {}))
        command = [str(HERE / 'scripts/work.sh'), '--records', str(self.records), '--name', '測試', '--port', str(PORT), '--rules', str(rules_file),
                   *([] if model else ['--no-model']), *more]
        self.log = open(self.folder / f'{name}.log', 'a')
        self.process = Window(command, self.log) if window else subprocess.Popen(command, stdin=subprocess.PIPE, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)
        self.until(lambda s: s, 120, 'the foreman is there')
        if model:
            self.until(lambda s: '語言模型還在準備' not in self.ask('/say', {'text': '還有幾張單？'})['answer'], 120, 'the model is there')
        self.take()
        if not again:
            self.bumps.take()
            self.smallest, self.both = (math.inf, ''), 0.0

    def end(self):
        self.type('q')
        code = self.process.wait(40)
        self.log.close()
        return code

    def program(self):
        """The process id of work.py itself"""
        return next(iter(children(self.process.pid)), (None,))[0]

    def ask(self, path, body=None, raw=False, seconds=60):
        r = urllib.request.Request(f'http://localhost:{PORT}{path}', data=json.dumps({'by': '測試', **body}).encode() if body is not None else None,
                                   headers={'Content-Type': 'application/json'})
        data = urllib.request.urlopen(r, timeout=seconds).read()
        return data.decode('utf-8-sig') if raw else json.loads(data)

    def type(self, text):
        self.process.stdin.write(f'{text}\n'.encode())
        self.process.stdin.flush()

    def refused(self, path, body):
        """Why it was refused, or None"""
        try:
            self.ask(path, body)
        except urllib.error.HTTPError as e:
            return json.loads(e.read())['error']

    def order(self, *orders):
        return [self.ask('/orders', {'thing': thing, 'place': place})['id'] for thing, place in orders]

    def state(self):
        a = time.monotonic()
        try:
            s = self.ask('/state')
        except OSError:
            return None
        self.slowest = max(self.slowest, time.monotonic() - a)
        return s

    # ---------- time goes on ----------
    def take(self):
        """What Gazebo has reported since the last call"""
        rows = [(r['t'], *(r['vehicle_blue'][k] for k in ('x', 'y', 'yaw'))) for r in self.scene.take() if 'vehicle_blue' in r]
        self.clock.append((self.scene.now['t'], time.monotonic()))
        if rows:
            self.path += rows
            gap, name, _ = measure.closest(rows, self.site, [*self.boxes, *getattr(self, 'extra', [])])
            self.smallest = min(self.smallest, (round(gap, 3), name))

    def until(self, what, seconds, say):
        """Everybody does his part until what(state) is true. state is None while the program is not there"""
        end, state, last = time.monotonic() + seconds, None, 0.0
        while True:
            self.people.look()
            self.take()
            if time.monotonic() - last > 0.25:
                state, last = self.state(), time.monotonic()
                for n in (state or {}).get('needs', []):
                    if n['text'] not in self.seen_needs:
                        self.seen_needs.append(n['text'])
                        print('    needs:', n['text'], flush=True)
            if what(state):
                return state
            if time.monotonic() > end:
                raise SystemExit(f'waited {seconds} s in vain: {say}; {json.dumps({k: v for k, v in (state or {}).items() if k not in ("orders", "log")}, ensure_ascii=False)}')
            time.sleep(0.05)

    def all_done(self, s):
        return s and not s['needs'] and all(o['ended'] for o in s['orders'])

    # ---------- measuring ----------
    def real(self, t):
        """The clock on the wall at this moment of the simulation"""
        before = [c for c in self.clock if c[0] <= t] or self.clock[:1]
        after = [c for c in self.clock if c[0] > t] or self.clock[-1:]
        (a, x), (b, y) = before[-1], after[0]
        return x if b <= a else x + (y - x) * (t - a) / (b - a)

    def last_moved(self, rows, t0, least):
        after, last, i = [r for r in rows if r[0] >= t0], t0, 0
        for t, values in after:
            while i < len(after) - 1 and after[i][0] < t + 0.2:
                i += 1
            if max(abs(a - b) for a, b in zip(values, after[i][1])) > least:
                last = t
        return last

    def still(self, what):
        """Do it, watch for WATCH seconds, and say when arm and vehicle moved for the last time"""
        self.take()
        t0, real0, v0 = self.scene.now['t'], time.monotonic(), self.scene.now['vehicle_blue']
        what()
        while time.monotonic() < real0 + WATCH:
            self.take()                          # nobody does anything meanwhile
            time.sleep(0.05)
        vehicle, out = [(r[0], r[1:3]) for r in self.path], {}
        for name, rows in (('arm', self.joints), ('vehicle', vehicle)):
            last = self.last_moved(list(rows), t0, STILL[name])
            out[name] = {'s': round(last - t0, 2), 'real_s': round(self.real(last) - real0, 2) if last > t0 else 0.0}
        v = self.scene.now['vehicle_blue']
        out['vehicle_moved_cm'] = round(100 * math.dist((v0['x'], v0['y']), (v['x'], v['y'])), 1)
        return out

    def both_moved(self):
        """Seconds in which arm and vehicle moved at the same time, looked at every 0.1 s"""
        def moving(rows, least):
            out, last = set(), None
            for t, v in rows:
                if last is None or t - last[0] >= 0.1:
                    if last and max(abs(a - b) for a, b in zip(v, last[1])) > least:
                        out.add(round(t, 1))
                    last = (t, v)
            return out
        return round(0.1 * len(moving([(r[0], r[1:3]) for r in self.path], 0.003) & moving(self.joints, 0.003)), 1)

    def hits(self):
        touched = [t for t in self.bumps.take() if t not in ('tray: cup', 'tray: bottle')]
        return {'collision': bool(touched) or self.smallest[0] <= 0, 'gap_m': self.smallest[0], 'gap_to': self.smallest[1], 'touched': touched,
                'arm_and_vehicle_moved_together_s': self.both_moved()}

    def result(self, good, **more):
        """Together with what has to be true every time: what the book says is what people really got"""
        s, hit = self.state(), self.hits()
        said = [(o['thing'], o['place']) for o in sorted((o for o in s['orders'] if o['what'] == 'deliver' and o['state'] == 'done'), key=lambda o: o['ended'])]
        got = [(thing, where) for _, what, thing, where in self.people.events if what == 'took']
        orders = [[o['id'], o['text'], o['state'], o['why'], *((o[k] or '')[11:19] for k in ('ordered', 'started', 'arrived', 'ended'))] for o in s['orders']]
        out = {'passed': bool(good and said == got and not hit['collision']), 'book_is_true': said == got, **more, **hit, 'took': got, 'orders': orders,
               'needs': self.seen_needs, 'slowest_answer_s': round(self.slowest, 2), 'ended_with': self.end()}
        self.seen_needs, self.slowest, self.path, self.joints, self.clock = [], 0.0, self.path[-1:], [], self.clock[-1:]
        return out

    # ---------- the moments ----------
    def holding(self, thing):
        return lambda s: self.scene.now[thing]['z'] > 0.78 and s and s['arm'] == 'moving'

    def on_its_way(self, place, metres=1.0):
        began = []

        def far_enough(s):
            v = self.scene.now['vehicle_blue']
            if s and s['vehicle']['moving_to'] == place:
                began.append((v['x'], v['y']))
            return bool(began) and math.dist(began[0], (v['x'], v['y'])) > metres
        return far_enough

    def waits_at(self, place):
        return lambda s: s and s['running'] and s['orders'][s['running'] - 1]['arrived'] and s['orders'][s['running'] - 1]['place'] == place

    def arm_moves(self):
        start = self.joints[-1][1]
        return lambda s: max(abs(a - b) for a, b in zip(self.joints[-1][1], start)) > 0.05

    def free_the_arm(self, thing, go_back=True):
        """What a person does when the arm has stopped: 放開, take the thing away, 看過了"""
        told = self.refused('/do', {'do': 'go_on'})
        self.ask('/do', {'do': 'let_go'})
        time.sleep(1.5)
        put(thing, *AREAS[USUAL[thing]][0], yaw=TURNED[thing])
        if go_back:
            self.ask('/do', {'do': 'looked_at'})
        return bool(told) and '看過了' in told

    # ---------- the scenarios ----------
    def ten(self):
        self.begin('ten', model=True)
        orders = [('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'), ('cup', 'shelf'), ('cup', 'packing'), ('bottle', 'door'), ('bottle', 'shelf'), ('cup', 'door'),
                  ('bottle', 'packing'), ('cup', 'shelf')]
        self.order(*orders)
        self.until(lambda s: s['running'] == 3 and s['vehicle']['moving_to'], 600, 'the third one is on its way')
        a = time.monotonic()
        answer = []
        asking = threading.Thread(target=lambda: answer.append(self.ask('/say', {'text': '門口急著要一個杯子'})['answer']))
        asking.start()
        self.until(lambda s: answer, 60, 'an answer')
        seconds = round(time.monotonic() - a, 1)
        print('   ', answer, seconds, 's', flush=True)
        s = self.until(self.all_done, 1800, 'all are done')
        order = [o['id'] for o in sorted(s['orders'], key=lambda o: (o['started'] or '', o['ended'] or ''))]
        table = list(csv.reader(io.StringIO(self.ask('/orders.csv', raw=True))))
        done = sum(o['state'] == 'done' for o in s['orders'])
        return self.result(done >= 10 and order == [1, 2, 3, 11, 4, 5, 6, 7, 8, 9, 10] and len(table) == 12 and not self.seen_needs,
                           done=f'{done}/11', order=order, urgent_one=s['orders'][10]['text'], answer=answer[0], answer_after_s=seconds, table_rows=len(table) - 1)

    def trouble(self):
        self.begin('trouble')
        wall(*DOOR)
        self.extra = [('in_the_way', *DOOR)]
        unknown = self.refused('/orders', {'thing': 'cup', 'place': '會議室'})
        self.people.nobody_at = {'packing'}
        self.order(('cup', 'door'), ('bottle', 'packing'), ('cup', 'shelf'))
        s = self.until(lambda s: s['orders'][0]['ended'], 300, 'the first one has failed')
        blocked = s['orders'][0]
        clear_the_way()
        self.extra = []
        s = self.until(self.all_done, 500, 'all are done')
        nobody = s['orders'][1]
        waited = (datetime.fromisoformat(nobody['ended']) - datetime.fromisoformat(nobody['arrived'])).total_seconds()
        refusals = [json.loads(line) for line in (self.records / 'orders.jsonl').read_text().splitlines() if '"refused"' in line] if (self.records / 'orders.jsonl').exists() else []
        on_table = {t: round(100 * math.dist([self.scene.now[t][k] for k in 'xy'], AREAS[USUAL[t]][0]), 1) for t in USUAL}
        return self.result([o['state'] for o in s['orders']] == ['failed', 'failed', 'done'] and unknown and '會議室' in unknown, unknown_place=unknown,
                           refusals_in_the_book=len(refusals), blocked=blocked['why'], nobody_took_it=nobody['why'], from_arrival_until_it_was_back_s=waited,
                           cm_from_their_usual_place=on_table)

    def stops(self):
        self.begin('stops')
        self.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'))
        out = {}

        def stop():
            self.ask('/do', {'do': 'stop'})
        self.until(self.holding('bottle'), 200, 'the arm holds the bottle')
        out['arm'] = self.still(stop)
        out['arm']['held'] = self.scene.now['bottle']['z'] > 0.74
        out['arm']['first_a_look'] = self.free_the_arm('bottle', go_back=False)
        self.type('看過了')
        self.until(self.arm_moves(), 90, 'the arm goes back')
        out['arm_goes_back'] = self.still(lambda: self.type('停'))
        out['arm_goes_back']['needs_a_look'] = any(n['kind'] == 'arm' for n in self.state()['needs'])
        self.ask('/do', {'do': 'looked_at'})
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('door'), 400, 'the second one is on its way')
        out['driving'] = self.still(stop)
        out['driving']['still_on_the_tray'] = self.scene.on_tray('cup')
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('door', 0.5), 60, 'it drives on')
        stop()
        said = []
        threading.Thread(target=lambda: said.append(self.refused('/do', {'do': 'go_on'})), daemon=True).start()
        time.sleep(0.1)
        out['stop_go_on_stop'] = self.still(stop)
        out['stop_go_on_stop'].update(go_on_said=said and said[0], paused=self.state()['paused'])
        self.people.nobody_at = {'packing'}
        self.ask('/do', {'do': 'go_on'})
        self.until(self.waits_at('packing'), 400, 'the third one waits for somebody')
        out['waiting'] = self.still(stop)
        put('bottle', -2.8, 1.6, 0.752)                     # somebody takes it while everything stands still
        self.people.events.append((self.scene.now['t'], 'took', 'bottle', 'packing'))
        time.sleep(1.5)
        self.ask('/do', {'do': 'go_on'})
        s = self.until(self.all_done, 120, 'all are done')
        slowest = max(out[k][m]['real_s'] for k in out for m in ('arm', 'vehicle'))
        self.order(('cup', 'shelf'))
        time.sleep(0.3)                                     # he looks at the table and where the vehicle stands, then he would begin
        refused = self.refused('/orders/4', {'do': 'cancel'})
        time.sleep(4)
        s = self.state()
        out['cancelled_at_once'] = refused or s['broken'] or s['paused'] or s['running'] or 'nothing moved'
        return self.result([o['state'] for o in s['orders']] == ['done'] * 3 + ['cancelled'] and out['cancelled_at_once'] == 'nothing moved' and slowest <= 1.0
                           and out['arm']['held'] and out['arm']['first_a_look'] and out['arm_goes_back']['needs_a_look'] and out['driving']['still_on_the_tray'] and out['stop_go_on_stop']['paused'],
                           slowest_stop_real_s=slowest, **out)

    def killed(self):
        self.begin('killed')
        self.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'), ('cup', 'shelf'))
        out = {}

        def kill(how=signal.SIGKILL):
            self.old = self.program()
            os.kill(self.old, how)

        def again(word):
            """Back by itself, and nothing moves before a person says so"""
            a = time.monotonic()
            s = self.until(lambda s: s and self.program() not in (None, self.old), 120, 'the foreman is back')
            r = {'back_after_s': round(time.monotonic() - a + WATCH, 1), 'says': [n['text'] for n in s['needs']]}
            moved = self.still(lambda: None)
            r['waits_for_a_person'] = not moved['arm']['s'] and not moved['vehicle']['s'] and bool(s['needs']) and self.state()['paused'] is not None
            return r
        self.until(self.holding('bottle'), 200, 'the arm holds the bottle')
        out['arm'] = self.still(kill)
        out['arm'].update(again('arm'), held=self.scene.now['bottle']['z'] > 0.74, first_a_look=self.free_the_arm('bottle'))
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('door'), 400, 'the second one is on its way')
        out['driving'] = self.still(kill)
        out['driving'].update(again('driving'), still_on_the_tray=self.scene.on_tray('cup'))
        self.people.nobody_at = {'packing'}
        self.ask('/do', {'do': 'go_on'})
        self.until(self.waits_at('packing'), 400, 'the third one waits for somebody')
        out['waiting'] = self.still(kill)
        out['waiting'].update(again('waiting'))
        self.people.nobody_at = set()
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('shelf'), 400, 'the fourth one is on its way')
        out['hangs'] = self.still(lambda: kill(signal.SIGSTOP))
        out['hangs'].update(again('hangs'))
        self.ask('/do', {'do': 'go_on'})
        s = self.until(self.all_done, 300, 'all are done')
        dead, hangs = (max(out[k][m]['real_s'] for k in which for m in ('arm', 'vehicle')) for which in (('arm', 'driving', 'waiting'), ('hangs',)))
        return self.result([o['state'] for o in s['orders']] == ['done'] * 4 and dead <= 3.0 and hangs <= 8.0 and all(r['waits_for_a_person'] for r in out.values()),
                           slowest_after_kill_real_s=dead, after_hanging_real_s=hangs, **out)

    def auto(self):
        due = datetime.now() + timedelta(seconds=110)          # the minute begins 51 to 110 s from now
        self.begin('auto', rules={'at': [{'time': f'{due:%H:%M}', 'thing': 'cup', 'place': 'packing'}], 'refill': [{'place': 'shelf', 'thing': 'bottle', 'below': 1}]})
        with ThreadPoolExecutor(5) as five:                    # told five times at the same moment
            numbers = set(five.map(lambda _: self.ask('/stock', {'thing': 'bottle', 'place': 'shelf', 'left': 0})['order'], range(5)))
        nothing = self.ask('/stock', {'thing': 'bottle', 'place': 'shelf', 'left': 1})['order']
        s = self.until(lambda s: self.all_done(s) and len(s['orders']) == 2, 400, 'both are done')
        first = [(o['thing'], o['place'], o['by']) for o in s['orders']]
        late = (datetime.fromisoformat(s['orders'][1]['ordered']).replace(tzinfo=None) - due.replace(second=0, microsecond=0)).total_seconds()
        once = len(self.until(lambda s, end=time.monotonic() + 15: time.monotonic() > end and s, 30, '15 s')['orders']) == 2
        v = self.scene.now['vehicle_blue']                  # somebody carries it away: 1.2 m, and turned
        put('vehicle_blue', v['x'] + 1.0, v['y'] - 0.7, v['z'] + 0.01, v['yaw'] + 1.0)
        time.sleep(2.0)
        self.take()
        self.path = self.path[-1:]
        where = self.scene.now['vehicle_blue']
        self.order(('cup', 'door'))
        s = self.until(lambda s: any(n['kind'] == 'lost' for n in s['needs']), 30, 'it notices')
        noticed = [n['text'] for n in s['needs']]
        time.sleep(3)
        now = self.scene.now['vehicle_blue']
        stayed = math.dist((where['x'], where['y']), (now['x'], now['y'])) < 0.01
        refused, not_there = self.refused('/do', {'do': 'go_on'}), self.refused('/do', {'do': 'at_charger'})
        c, x, y = next(p for p in self.site.places if p.id == 'charger'), *self.site.start[:2]
        put('vehicle_blue', x + 0.08, y - 0.06, v['z'] + 0.01, self.site.start[2] + math.radians(5))            # pushed back by hand, not exactly
        time.sleep(2.0)
        self.take()
        self.path = self.path[-1:]
        self.smallest = (self.smallest[0], self.smallest[1])
        fits = self.ask('/do', {'do': 'at_charger'})
        self.ask('/do', {'do': 'go_on'})
        s = self.until(self.all_done, 300, 'the third one is done')
        return self.result(len(numbers) == 1 and nothing is None and once and first == [('bottle', 'shelf', '補貨'), ('cup', 'packing', '時間表')] and 0 <= late <= 3 and stayed
                           and refused and not_there and s['orders'][2]['state'] == 'done', one_refill_for_five_messages=len(numbers) == 1, late_s=late, no_order_twice=once,
                           noticed=noticed, stayed_where_it_was=stayed, go_on_refused=refused, button_refused_elsewhere=not_there, charger=c.id, button=fits)


    def blind(self):
        """The foreman gets the laser's pictures through this program, which stops passing them on. The navigation still sees"""
        eyes, passed_on = {'open': True}, self.node.create_publisher(LaserScan, '/trial/scan', qos_profile_sensor_data)
        self.node.create_subscription(LaserScan, '/vehicle_blue/scan', lambda m: passed_on.publish(m) if eyes['open'] else None, qos_profile_sensor_data)
        self.begin('blind', '--scan', '/trial/scan')
        self.order(('bottle', 'shelf'))
        self.until(self.on_its_way('shelf'), 400, 'it is on its way')
        on_the_way = self.still(lambda: eyes.update(open=False))
        says = [n['text'] for n in self.state()['needs']]
        self.ask('/do', {'do': 'go_on'})                    # a person who has not looked at it
        still_blind = self.still(lambda: None)
        again = [n['text'] for n in self.state()['needs']]
        eyes.update(open=True)
        time.sleep(2.0)
        self.ask('/do', {'do': 'go_on'})
        s = self.until(self.all_done, 300, 'it is done')
        return self.result(on_the_way['vehicle']['real_s'] <= 3.0 and not still_blind['vehicle']['s'] and all(any('雷射' in t for t in texts) for texts in (says, again))
                           and s['orders'][0]['state'] == 'done', on_the_way=on_the_way, says=says, go_on_while_blind=still_blind, says_again=again)

    def missed(self):
        self.begin('missed')
        self.order(('cup', 'door'), ('bottle', 'shelf'))
        self.until(self.arm_moves(), 200, 'the arm comes for the cup')
        put('cup', *AREAS['center'][0], yaw=TURNED['cup'])
        s = self.until(lambda s: s and any('再試一次' in line[1] for line in s['log']), 120, 'he says that he tries again')
        says = next(line[1] for line in s['log'] if '再試一次' in line[1])
        cup = self.scene.now['cup']
        stood_there = round(100 * math.dist((cup['x'], cup['y']), AREAS['center'][0]), 1)
        s = self.until(self.all_done, 500, 'both are done')
        return self.result([o['state'] for o in s['orders']] == ['done', 'done'] and stood_there < 2.0 and not self.seen_needs, says=says, cup_moved_by_the_first_try_cm=stood_there)

    def alone(self):
        self.begin('alone')
        self.order(('bottle', 'shelf'))
        self.until(self.on_its_way('shelf'), 400, 'it is on its way')
        foreman, out = Path(f'/proc/{self.program()}'), self.still(self.process.kill)
        says, refused = self.state()['broken'], self.refused('/do', {'do': 'go_on'})
        self.process.wait()
        self.type('q')                                       # he still has the keyboard
        end = time.monotonic() + 40
        while foreman.exists() and time.monotonic() < end:
            time.sleep(0.1)
        self.log.close()
        ended = not foreman.exists()
        self.begin('alone', again=True)
        asks = [n['text'] for n in self.state()['needs']]
        self.ask('/do', {'do': 'go_on'})
        s = self.until(self.all_done, 300, 'it is done')
        return self.result(out['vehicle']['real_s'] <= 3.0 and says and refused and ended and asks and [o['state'] for o in s['orders']] == ['done'], on_the_way=out,
                           says=says, go_on_refused=refused, opened_again=asks)

    def leaving(self):
        self.begin('leaving', window=True)
        self.order(('bottle', 'shelf'), ('cup', 'door'), ('bottle', 'packing'), ('cup', 'shelf'))
        out, keys = {}, {}

        def leave(how):
            """Everything has to stand still and to be gone; who opens it again is asked, and nothing moves before"""
            programs = everything_below(self.process.pid)
            r, a = self.still(how), time.monotonic()
            while any(map(alive, programs)) and time.monotonic() < a + 40:
                time.sleep(0.05)
            r['all_gone'] = not any(map(alive, programs))
            r['after_s'] = round(time.monotonic() - a + WATCH, 1) if time.monotonic() - a > 0.1 else f'less than {WATCH:.0f}'
            self.process.close()
            self.log.close()
            self.begin('leaving', again=True, window=True)
            moved, s = self.still(lambda: None), self.state()
            r['says'] = [n['text'] for n in s['needs']]
            r['waits_for_a_person'] = not moved['arm']['s'] and not moved['vehicle']['s'] and bool(s['needs']) and s['paused'] is not None
            return r

        def goes_on(letter, place):
            """He still answers, still drives, and still stops"""
            self.process.ctrl(letter)
            time.sleep(1.0)
            v, a = self.scene.now['vehicle_blue'], time.monotonic()
            time.sleep(2.0)
            w = self.scene.now['vehicle_blue']
            r = {'drove_on_m': round(math.dist((v['x'], v['y']), (w['x'], w['y'])), 2)}
            with ThreadPoolExecutor(1) as one:
                asked = one.submit(self.still, lambda: None)
                try:
                    self.ask('/do', {'do': 'stop'}, seconds=5)
                    r['stop_heard_after_s'] = round(time.monotonic() - a - 2.0, 2)
                except OSError:
                    r['stop_heard_after_s'] = None
                moved = asked.result()
            r['stood_still_real_s'] = max(moved[m]['real_s'] for m in ('arm', 'vehicle'))
            r['good'] = r['stop_heard_after_s'] is not None and r['stood_still_real_s'] <= 1.0
            self.process.ctrl('q')                           # the screen shows again what was said meanwhile
            if Path(f'/proc/{self.process.pid}/stat').read_text().rsplit(')', 1)[1].split()[0] == 'T':
                self.process.write(b'fg\n')                  # the shell wakes them up
                time.sleep(2.0)
            return r

        self.until(self.holding('bottle'), 200, 'the arm holds the bottle')
        out['ctrl_c_arm'] = leave(lambda: self.process.ctrl('c'))
        out['ctrl_c_arm']['first_a_look'] = self.free_the_arm('bottle')
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('door'), 400, 'the second one is on its way')
        out['ctrl_c_driving'] = leave(lambda: self.process.ctrl('c'))
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('door', 0.5), 60, 'it drives on')
        out['window_closed'] = leave(self.process.close)
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('packing'), 400, 'the third one is on its way')
        out['q'] = leave(lambda: self.type('q'))
        self.ask('/do', {'do': 'go_on'})
        self.until(self.on_its_way('shelf'), 400, 'the fourth one is on its way')
        for letter, name in (('s', 'ctrl_s'), ('z', 'ctrl_z')):
            keys[name] = goes_on(letter, 'shelf')
            if self.state()['paused']:
                self.ask('/do', {'do': 'go_on'})
            drives = self.on_its_way('shelf', 0.4)
            self.until(lambda s, drives=drives: drives(s) or s and s['orders'][3]['arrived'], 60, 'it drives on')
        s = self.until(self.all_done, 300, 'all are done')
        slowest = max(out[k][m]['real_s'] for k in out for m in ('arm', 'vehicle'))
        good = slowest <= 3.0 and all(r['all_gone'] and r['waits_for_a_person'] for r in out.values()) and out['ctrl_c_arm']['first_a_look'] and all(k['good'] for k in keys.values())
        return self.result(good and [o['state'] for o in s['orders']] == ['done'] * 4, slowest_stop_real_s=slowest, **out, **keys)

    def hour(self):
        self.begin('hour')
        a, r = time.monotonic(), random.Random(1)
        self.order(*((r.choice(('bottle', 'cup')), r.choice(('shelf', 'door', 'packing'))) for _ in range(40)))
        s = self.until(lambda s: s and (s['needs'] or all(o['ended'] for o in s['orders'])), 6000, 'all are done')
        done, hours = sum(o['state'] == 'done' for o in s['orders']), (time.monotonic() - a) / 3600
        return self.result(done >= 38 and not self.seen_needs, done=f'{done}/40', hours=round(hours, 2), orders_per_hour=round(done / hours, 1),
                           tried_again=(self.folder / 'hour.log').read_text(encoding='utf-8').count('再試一次'))


def main():
    out, results = Path(sys.argv[1]), {}
    trial = Trial(tempfile.mkdtemp(prefix='trial_', dir=os.environ.get('ANY_SITE_LOG')))
    print('logs in', trial.folder, flush=True)
    for name in sys.argv[2:]:
        print(f'== {name}', flush=True)
        a = time.monotonic()
        try:
            results[name] = getattr(trial, name)()
        except (Exception, SystemExit) as e:  # noqa: BLE001 - the other scenarios can still be measured
            results[name] = {'passed': False, 'error': f'{type(e).__name__}: {e}', 'needs': trial.seen_needs, 'state': (trial.state() or {}).get('orders')}
            trial.process.terminate()
            trial.process.wait(40)
        results[name]['minutes'] = round((time.monotonic() - a) / 60, 1)
        print('   ', json.dumps(results[name], ensure_ascii=False), flush=True)
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('SUMMARY', json.dumps({n: r['passed'] for n, r in results.items()}), flush=True)
    os._exit(0)                       # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
