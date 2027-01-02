#!/usr/bin/env python3
"""The people of the simulated factory: they take what the vehicle brings, and put a new one on the arm's table.

  people.py [--after 4] [--new-after 1] [--nobody-at door]        (scripts/start.sh starts it)

Only for the simulation; at a real place people do this. They go by what anybody can see who stands there: the vehicle has stopped
at my place and something is on it.
"""
import argparse
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE.parent / 'arm_vehicle/scripts')]
from scene import Scene, put  # noqa: E402
from arm_numbers import ARM  # noqa: E402
from robot_agent.arm_tools import AREAS, free_spot  # noqa: E402
from site_data import Site  # noqa: E402

CHARGER = 'charger'
USUAL = {'bottle': 'left', 'cup': 'right'}                  # where a new one is put, unless something stands there
TURNED = {'bottle': 0.0, 'cup': -math.pi / 4}               # the cup's handle points away from the fingers
TAKEN_TO = {'shelf': (3.2, -3.75, 1.502), 'packing': (-2.8, 1.6, 0.752)}          # on top of them; elsewhere it is carried out


class People:
    def __init__(self, scene, site, after=4.0, new_after=1.0, nobody_at=(), say=print):
        self.scene, self.site, self.after, self.new_after, self.nobody_at, self.say = scene, site, after, new_after, set(nobody_at), say
        self.events = []                                    # (seconds of the simulation, 'took' or 'brought', thing, where)
        self.stood, self.since, self.gone = None, 0.0, {}

    def place(self):
        """The place the vehicle stands at, and for how long (s)"""
        now, v = self.scene.now['t'], self.scene.now['vehicle_blue']
        if not self.stood or math.dist(self.stood, (v['x'], v['y'])) > 0.01:
            self.stood, self.since = (v['x'], v['y']), now
        near = min(self.site.places, key=lambda p: self.scene.parked(p, self.site))
        return near.id if self.scene.parked(near, self.site) < 0.35 else None, now - self.since

    def look(self):
        """Call this some times a second"""
        now = self.scene.now
        if not {'t', 'vehicle_blue', *USUAL} <= set(now):
            return
        place, seconds = self.place()
        if place not in (None, ARM, CHARGER) and place not in self.nobody_at and seconds >= self.after:
            for thing in USUAL:
                if thing not in self.gone and self.scene.on_tray(thing):
                    put(thing, *TAKEN_TO.get(place, (5.0, -1.0 + 0.3 * (thing == 'cup'), 0.002)))
                    self.gone[thing] = now['t']
                    self._note('took', thing, place)
        for thing, when in list(self.gone.items()):
            if now['t'] - when >= self.new_after and place != ARM:          # never while the arm may be moving over its table
                others = [(now[t]['x'], now[t]['y']) for t in USUAL if t != thing]
                area = next((a for a in (USUAL[thing], *AREAS) if free_spot(a, others)), None)
                if area:
                    put(thing, *free_spot(area, others), yaw=TURNED[thing])
                    del self.gone[thing]
                    self._note('brought', thing, area)

    def _note(self, what, thing, where):
        self.events.append((round(self.scene.now['t'], 1), what, thing, where))
        zh = {'bottle': '瓶子', 'cup': '杯子'}[thing]
        spot = next((p.zh[0] for p in self.site.places if p.id == where), where)
        self.say(f'[模擬的人] 在{spot}拿走{zh}' if what == 'took' else f'[模擬的人] 在手臂的桌上補了一個{zh}')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--after', type=float, default=4.0, help='seconds until somebody takes the thing')
    p.add_argument('--new-after', type=float, default=1.0, help='seconds until a new one stands on the table')
    p.add_argument('--nobody-at', nargs='*', default=[], help='places where nobody takes anything')
    a = p.parse_args()
    scene = Scene()
    people = People(scene, Site('cell'), a.after, a.new_after, a.nobody_at, say=lambda s: print(s, flush=True))
    while not {'t', *USUAL} <= set(scene.now):
        time.sleep(0.5)
    for thing, area in USUAL.items():                       # in the beginning both stand within the arm's reach
        put(thing, *AREAS[area][0], yaw=TURNED[thing])
    while True:
        people.look()
        scene.take()                                        # nobody else needs the rows
        time.sleep(0.1)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
