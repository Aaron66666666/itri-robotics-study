#!/usr/bin/env python3
"""停, typed while the arm or the vehicle works: does everything stand still, stay so, and go on afterwards?

  stop.py OUT.json        (scripts/test_stop.sh opens the cell and runs this)

  reaching   the open gripper is around the bottle on the table. Nothing may move, no new order may begin until somebody has
             looked (看過了); then the arm goes back to its waiting position without knocking the bottle over
  holding    the bottle is in the air. 看過了 is refused because the gripper is closed; 放開 opens it; then as above
  driving    the vehicle is 1 m on its way with the bottle. The bottle stays on the tray, and the next order goes on
Everything is typed into the same program the user types into; only the model is a script that always asks for the delivery.
Times are seconds of the simulation, movements are measured by Gazebo.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from arm_numbers import READY  # noqa: E402
from carry import Cell  # noqa: E402
from scene import Collisions, Scene, put  # noqa: E402
import talk  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402
from robot_agent.llm import ScriptedModel  # noqa: E402
from robot_agent.messages import Message, ToolCall  # noqa: E402
import rclpy  # noqa: E402
from sensor_msgs.msg import JointState  # noqa: E402
from tf2_ros import Buffer, TransformListener  # noqa: E402

ORDER = '把瓶子送到貨架'
SCRIPT = [Message('assistant', '', [ToolCall('1', 'deliver', {'object': 'bottle', 'place': '貨架'})]), Message('assistant', '好')]
WATCH = 10.0      # s after the stop in which nothing may move
STILL = {'arm': 0.002, 'vehicle': 0.002}      # rad and m: less than this within 0.2 s is standing still


def last_moved(rows, t0, least):
    """Seconds from t0 on until nothing changes by more than `least` within the next 0.2 s any more. rows: [(t, [values])]"""
    after = [r for r in rows if r[0] >= t0]
    last, i = 0.0, 0
    for t, values in after:
        while i < len(after) - 1 and after[i][0] < t + 0.2:
            i += 1
        if max(abs(a - b) for a, b in zip(values, after[i][1])) > least:
            last = t - t0
    return round(last, 2)


class Test:
    def __init__(self):
        self.scene, self.joints, self.said = Scene(), [], []
        self.cell = cell = Cell(say=lambda s: print('   ', s, flush=True))
        cell.node.create_subscription(JointState, '/joint_states', self._on_joints, 50)
        self.frames = Buffer()
        self.listener = TransformListener(self.frames, cell.node)
        self.collisions = Collisions(self.scene, cell)
        talk.use(lambda: cell)
        self.talker = talk.CellTalker(talk.run_vehicle.make_vehicle('nav2'), ScriptedModel(SCRIPT * 10), say=self._say)

    def _say(self, text):
        self.said.append(text)
        print('   ', text, flush=True)

    def _on_joints(self, m):
        now = dict(zip(m.name, m.position))
        if all(j in now for j in READY):
            self.joints.append((m.header.stamp.sec + m.header.stamp.nanosec / 1e9, [now[j] for j in READY]))

    def type(self, text):
        """Typed, and done"""
        print('>>>', text, flush=True)
        self.talker.hear(text)
        self.talker.wait()
        return self.said[-1]

    def order_until(self, what, seconds=150):
        """Type the order, wait for the moment"""
        print('>>>', ORDER, flush=True)
        self.talker.hear(ORDER)
        end = time.monotonic() + seconds
        while not what():
            if time.monotonic() > end or not self.talker.busy:
                raise SystemExit('it did not get that far')
            time.sleep(0.01)

    def on_its_way(self, metres=1.0):
        """Type the order, wait until the vehicle has driven off with the bottle"""
        began = []

        def far_enough():
            v = self.scene.now['vehicle_blue']
            if self.cell.vehicle.moving_to != 'shelf':
                return False
            began.append((v['x'], v['y']))
            return math.dist(began[0], began[-1]) > metres
        self.order_until(far_enough)

    def finger_tips(self):
        """Metres above the table"""
        return self.frames.lookup_transform('world', 'left_finger', rclpy.time.Time()).transform.translation.z - 0.09 - 0.70

    def stop_and_watch(self):
        print('>>> 停', flush=True)
        return self.do_and_watch(lambda: self.talker.hear('停'))

    def do_and_watch(self, what):
        t0, before = self.scene.now['t'], dict(self.scene.now)
        what()
        while self.scene.now['t'] < t0 + WATCH:
            time.sleep(0.05)
        self.talker.wait()
        with self.scene.lock:          # a look, not take(): the collision check needs these rows as well
            rows, now = list(self.scene.rows), dict(self.scene.now)
        vehicle = [(r['t'], [r['vehicle_blue']['x'], r['vehicle_blue']['y']]) for r in rows if 'vehicle_blue' in r]
        arm = last_moved(self.joints, t0, STILL['arm'])
        return {'arm_still_after_s': arm, 'vehicle_still_after_s': last_moved(vehicle, t0, STILL['vehicle']),
                'vehicle_metres_after': round(math.dist([before['vehicle_blue'][k] for k in 'xy'], [now['vehicle_blue'][k] for k in 'xy']), 3),
                'answer': self.said[-1]}

    def takes_no_order(self):
        """A new order is not even begun"""
        self.talker.hear(ORDER)
        return not self.talker.busy and '看過了' in self.said[-1]

    def home(self):
        end = time.monotonic() + 3
        while not self.cell.arm.out_of_the_way() and time.monotonic() < end:
            time.sleep(0.05)
        return self.cell.arm.out_of_the_way()

    def reaching(self):
        bottle = dict(self.scene.now['bottle'])
        self.order_until(lambda: self.finger_tips() < 0.12 and self.cell.arm.gripper_open())          # the bottle is 0.16 m high
        r = self.stop_and_watch()
        r['finger_tips_above_table_m'] = round(self.finger_tips(), 3)
        r['takes_no_order'] = self.takes_no_order()
        self.type('看過了')
        now = self.scene.now['bottle']
        r.update(home=self.home(), bottle_moved_cm=round(100 * math.dist([bottle[k] for k in 'xy'], [now[k] for k in 'xy']), 2),
                 bottle_upright=now['tilt'] < 5)
        return r, r['takes_no_order'] and r['home'] and r['bottle_moved_cm'] < 1 and r['bottle_upright']

    def holding(self):
        self.order_until(lambda: self.scene.now['bottle']['z'] > 0.78)
        r = self.stop_and_watch()
        r['bottle_still_held'] = self.scene.now['bottle']['z'] > 0.74
        r['takes_no_order'] = self.takes_no_order()
        r['stays_while_the_gripper_is_closed'] = '放開' in self.type('看過了')
        self.type('放開')
        time.sleep(1.0)
        now = self.scene.now['bottle']
        r['after_放開'] = {'gripper_open': self.cell.arm.gripper_open(), 'bottle_upright': now['tilt'] < 5, 'bottle_height_m': round(now['z'] - 0.70, 3)}
        put('bottle', *AREAS['left'][0])                 # somebody takes it
        self.type('看過了')
        r['home'] = self.home()
        return r, (r['bottle_still_held'] and r['takes_no_order'] and r['stays_while_the_gripper_is_closed']
                   and r['after_放開']['gripper_open'] and r['home'])

    def driving(self):
        self.on_its_way()
        r = self.stop_and_watch()
        r['bottle_on_the_tray'] = self.scene.on_tray('bottle')
        r['next_answer'] = self.type(ORDER)
        r['then_arrives'] = self.scene.parked(self.cell.vehicle.places['shelf'], self.cell.site) <= 0.25 and self.scene.on_tray('bottle')
        return r, r['bottle_on_the_tray'] and r['then_arrives']


def main():
    test = Test()
    time.sleep(1.0)
    put('cup', 0.95, 1.1)
    put('bottle', *AREAS['left'][0])
    time.sleep(1.0)
    test.collisions.take()
    result = {'passed': {}, 'collisions': 0}
    for name in ('reaching', 'holding', 'driving'):
        print(name, flush=True)
        r, good = getattr(test, name)()
        hit = test.collisions.take()
        result['collisions'] += hit['collision']
        result['passed'][name] = bool(good and max(r['arm_still_after_s'], r['vehicle_still_after_s']) <= 1.0 and not hit['collision'])
        result[name] = r
    print('SUMMARY', json.dumps(result, ensure_ascii=False), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
