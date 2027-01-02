"""The foreman with arm, vehicle, scale and cameras that only exist in memory, and a clock that runs as fast as it is asked"""
import math
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'arm_vehicle/scripts')]
import carry  # noqa: E402
import fake_cell  # noqa: E402
import foreman as foreman_module  # noqa: E402
from book import Book  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402
from robot_agent.arm_tools import AREAS  # noqa: E402


class Clock:
    """sleep() costs no time, but the clock goes on, and whatever was planned for that moment happens"""

    def __init__(self):
        self.now, self.plan = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        assert self.now < 1000.0 + 3 * 3600, 'it waits for ever'
        for when, what in [p for p in self.plan if p[0] <= self.now]:
            self.plan.remove((when, what))
            what()

    def after(self, seconds, what):
        self.plan.append((self.now + seconds, what))


class Where:
    """The check whether the vehicle stands where it believes to be"""

    def __init__(self):
        self.lost, self.blind, self.told = False, False, []

    def problem(self):
        return '雷射看到的和地圖對不起來' if self.lost else None

    def silent(self):
        return self.blind

    def wait(self):
        pass

    def is_at(self, place):
        self.told.append(place.id)


class Shop:
    """Everything together, and a person who takes what arrives"""

    def __init__(self, folder, clock):
        self.folder, self.clock, self.where, self.said = folder, clock, Where(), []
        self.cell = fake_cell.make('charger')
        self.things = self.cell.eyes.where
        self.things.update(bottle=('table', AREAS['left'][0]), cup=('table', AREAS['right'][0]))
        self.taken, self.takes_after, self.nobody_at = [], 5.0, set()       # nobody_at: places where nobody takes anything
        self.open()
        drive = self.cell.vehicle.drive

        def then_somebody_comes(place):
            ok, message = drive(place)
            if ok and place.id not in ('arm', 'charger', *self.nobody_at):
                self.clock.after(self.takes_after, lambda: self.take(place.id))
            return ok, message
        self.cell.vehicle.drive = then_somebody_comes

    def open(self):
        self.book = Book(self.folder)
        self.foreman = foreman_module.Foreman(self.book, self.cell, say=self.said.append, patience=60, where=self.where)

    def on_tray(self):
        return next((t for t, (spot, _) in self.things.items() if spot == 'tray'), None)

    def take(self, place):
        thing, spot = self.on_tray(), self.cell.vehicle.places[place]
        if thing and math.dist(self.cell.vehicle.pose()[:2], (spot.x, spot.y)) < 0.25:
            self.taken.append((thing, place))
            self.things[thing] = ('table', AREAS['left' if thing == 'bottle' else 'right'][0])

    def order(self, *orders):
        return [self.book.order('deliver' if thing else 'go', thing, place, by='林', urgent='urgent' in more).id for thing, place, *more in orders]

    def work(self, steps=100):
        """Until there is nothing more to do, or a person has to come"""
        for _ in range(steps):
            if not self.foreman.step():
                return
        raise AssertionError('it never ends')

    def states(self):
        return [o.state for o in self.book.orders.values()]


@pytest.fixture
def shop(tmp_path, monkeypatch):
    clock = Clock()
    alone = threading.current_thread()           # the thread that watches the cargo during a drive must not turn the clock
    monkeypatch.setattr(carry, 'time', SimpleNamespace(
        monotonic=clock.monotonic, sleep=lambda s: clock.sleep(s) if threading.current_thread() is alone else time.sleep(0.001)))
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', 0.10)
    s = Shop(tmp_path, clock)
    monkeypatch.setattr(foreman_module, 'time', SimpleNamespace(monotonic=s.clock.monotonic, sleep=s.clock.sleep))
    yield s
    s.book.close()
