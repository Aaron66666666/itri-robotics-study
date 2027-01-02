"""The order of the steps and the checks between them, with machines and cameras that only exist in memory.
Needs a sourced ROS 2 with the arm's packages (scripts/env.sh), because the real classes are imported; starts nothing."""
from collections import deque
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip('rclpy')
pytest.importorskip('moveit_msgs')
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
import carry  # noqa: E402
from carry import ARM, Cell, Trouble  # noqa: E402
from carry_tools import CellSession  # noqa: E402
import fake_cell  # noqa: E402
from fake_cell import TRAY_IN_ARM_FRAME  # noqa: E402
from robot_agent import vehicle_tools  # noqa: E402


@pytest.fixture
def cell(monkeypatch):
    monkeypatch.setattr(carry.time, 'sleep', lambda s: None)
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', 0.10)       # the small robot; 0.34 m belongs to an older, bigger one
    return fake_cell.make()


def test_a_whole_round(cell):
    cell.deliver('bottle', 'shelf')
    assert cell.eyes.where['bottle'][0] == 'tray' and cell.vehicle.trips == [ARM, 'shelf']
    assert cell.fetch_back(None, 'right') == 'bottle'
    assert cell.eyes.where['bottle'][0] == 'table' and cell.vehicle.trips == [ARM, 'shelf', ARM]


def test_parked_too_far_away(cell, monkeypatch):
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', 0.0)
    drive = cell.vehicle.drive

    def far(p):
        result = drive(p)
        cell.vehicle.x -= 0.4
        return result
    cell.vehicle.drive = far
    with pytest.raises(Trouble, match='沒有停好'):
        cell.deliver('bottle', 'shelf')
    assert cell.arm.moves == []


def test_the_vehicle_waits_for_the_arm(cell, monkeypatch):
    clock = iter(range(0, 10000, 5))
    monkeypatch.setattr(carry.time, 'monotonic', lambda: next(clock))     # 20 s of waiting without waiting
    cell.arm.busy = True
    with pytest.raises(Trouble, match='手臂沒有回到'):
        cell.drive('shelf')
    assert cell.vehicle.trips == []


def test_the_arm_says_it_worked_but_the_camera_sees_nothing(cell):
    cell.arm.works = False
    with pytest.raises(Trouble, match='沒有放好'):
        cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips == [ARM]          # it did not drive off with an empty tray


def test_somebody_took_it_on_the_way(cell):
    cell.deliver('bottle', 'shelf')
    del cell.eyes.where['bottle']
    with pytest.raises(Trouble, match='沒有看到'):
        cell.fetch_back(None, 'right')
    assert len(cell.arm.moves) == 1


def falls_off(cell, while_driving):
    """The bottle is gone from the tray during the second drive. while_driving: the fake drive waits until somebody stops it"""
    drive, stopped = cell.vehicle.drive, threading.Event()
    stop = cell.vehicle.stop
    cell.vehicle.stop = lambda: (stopped.set(), stop())

    def drop(place):
        if place.id == ARM or cell.eyes.where['bottle'][0] != 'tray':
            return drive(place)
        cell.vehicle.moving_to = place.id
        cell.eyes.where['bottle'] = ('floor', (2.0, -2.0))
        if while_driving:
            return (False, vehicle_tools.STOPPED_ON_THE_WAY) if stopped.wait(5) else drive(place)
        return drive(place)
    cell.vehicle.drive = drop


def test_it_falls_off_on_the_way_and_the_vehicle_stops(cell):
    falls_off(cell, while_driving=True)
    with pytest.raises(Trouble, match='瓶子.*半路'):
        cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips == [ARM]
    cell.drive('charger')          # the tray is known to be empty now: driving on is no second alarm
    assert cell.vehicle.trips[-1] == 'charger'


def test_the_scale_goes_silent_on_the_way_and_the_vehicle_stops(cell):
    falls_off(cell, while_driving=True)
    weight, drive = cell.weight, cell.vehicle.drive

    def silent():
        raise Trouble('車上的重量感測器沒有回應')

    def then(place):
        if place.id != ARM:
            cell.weight = silent
        return drive(place)
    cell.vehicle.drive = then
    with pytest.raises(Trouble, match='重量感測器沒有回應'):
        cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips == [ARM] and cell.vehicle.stops == 1
    cell.weight = weight


def test_it_is_gone_on_arrival(cell, monkeypatch):
    monkeypatch.setattr(Cell, '_watch_cargo', lambda self, arrived, alarm: None)
    falls_off(cell, while_driving=False)
    with pytest.raises(Trouble, match='瓶子'):
        cell.deliver('bottle', 'shelf')


def test_something_the_camera_does_not_know_is_on_the_tray(cell):
    cell.eyes.where['box'] = ('tray', TRAY_IN_ARM_FRAME)
    cell.eyes.look = lambda camera: {n: (*xy, 0.9) for n, (c, xy) in cell.eyes.where.items() if c == camera and n != 'box'}
    with pytest.raises(Trouble, match='有重量'):
        cell.deliver('bottle', 'shelf')
    assert cell.arm.moves == []


def test_the_camera_sees_it_but_the_scale_does_not(cell):
    cell.weight = lambda: cell.empty
    with pytest.raises(Trouble, match='重量'):
        cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips == [ARM]


@pytest.mark.parametrize('setup, problem', [
    (lambda w: w.where.pop('bottle'), '桌上沒有瓶子'),
    (lambda w: w.where.update(cup=('tray', TRAY_IN_ARM_FRAME)), '車上已經有東西'),
])
def test_what_is_wrong_before_it_starts(cell, setup, problem):
    setup(cell.eyes)
    with pytest.raises(Trouble, match=problem):
        cell.deliver('bottle', 'shelf')
    assert cell.arm.moves == []


def test_the_way_is_blocked(cell):
    cell.vehicle.unreachable = {'shelf'}
    with pytest.raises(Trouble, match='沒有開到貨架'):
        cell.deliver('bottle', 'shelf')
    assert cell.eyes.where['bottle'][0] == 'tray'


def test_stop_while_the_arm_moves(cell):
    cell.arm.during, cell.arm.works = lambda: threading.Thread(target=cell.halt).run(), False    # it never got there
    with pytest.raises(Trouble, match='喊停'):
        cell.deliver('bottle', 'shelf')
    assert cell.arm.stopped == 1 and cell.vehicle.trips == [ARM]
    with pytest.raises(Trouble, match='有人看過'):       # it may hold something: no new order by itself
        cell.resume()
    cell.arm.open = False                              # it does: going home now would carry the thing along, to drop it later
    with pytest.raises(Trouble, match='放開'):
        cell.looked_at()
    assert cell.arm.homes == 0
    cell.let_go()
    cell.arm.comes_home = False                        # stopped again on the way home, or something is in the way
    with pytest.raises(Trouble, match='回不到'):
        cell.looked_at()
    with pytest.raises(Trouble, match='有人看過'):
        cell.resume()
    cell.arm.comes_home = True
    cell.looked_at()
    cell.resume()
    cell.arm.works, cell.arm.during = True, lambda: None
    cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips[-1] == 'shelf'


def test_the_models_own_stop(cell):
    """「先停下來，再送去貨架」: it stops, but the next step may begin. Only while the arm moves it is as strict as the user's"""
    cell.stop()
    assert cell.vehicle.stops == 1 and cell.arm.stopped == 0
    cell.deliver('bottle', 'shelf')
    cell.arm.during = cell.stop
    with pytest.raises(Trouble, match='喊停'):
        cell.fetch_back(None, 'right')
    assert cell.arm.stopped == 1 and cell.hand_full


@pytest.mark.parametrize('camera, order', [('tray', 'deliver'), ('table', 'deliver'), ('tray', 'fetch_back'), ('table', 'fetch_back')])
def test_stop_while_a_camera_looks(cell, camera, order):
    """Nothing moves at that moment, and nothing may start to"""
    if order == 'fetch_back':
        cell.deliver('bottle', 'shelf')
        cell.drive(ARM)
        cell.arm.moves.clear()
    look = cell.eyes.look

    def while_looking(which):
        if which == camera:
            cell.halt()
        return look(which)
    cell.eyes.look = while_looking
    with pytest.raises(Trouble, match='喊停'):
        cell.deliver('bottle', 'shelf') if order == 'deliver' else cell.fetch_back(None, 'right')
    assert cell.arm.moves == []


def test_it_is_already_on_the_tray(cell):
    cell.deliver('bottle', 'shelf')
    cell.deliver('bottle', 'door')                # straight from the shelf, without a way back to the arm
    assert cell.vehicle.trips == [ARM, 'shelf', 'door'] and len(cell.arm.moves) == 1
    del cell.eyes.where['bottle']                 # taken, and put back on the table by somebody
    cell.eyes.where['bottle'] = ('table', (0.38, 0.62))
    cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips[-2:] == [ARM, 'shelf'] and len(cell.arm.moves) == 2


def test_the_arm_reports_a_failure(cell):
    cell.arm.works, move = False, cell.arm.move
    cell.arm.move = lambda *a: (move(*a), (False, '[ERROR] approach down: cartesian fraction 0.42'))[1]
    with pytest.raises(Trouble, match='手臂沒有做完') as e:
        cell.deliver('bottle', 'shelf')
    assert 'cartesian' not in str(e.value)


def test_the_arms_program_is_ended_at_once(tmp_path):
    """The real one: a stop before, during and after the start of the program"""
    import time as clock
    from arm_side import StoppableArm
    arm = StoppableArm(tmp_path)
    arm.blocked = True
    t = clock.monotonic()
    assert arm._ros('sleep 20', 30).returncode != 0 and clock.monotonic() - t < 5
    arm.blocked = False
    timer = threading.Timer(1.0, arm.end)
    timer.start()
    t = clock.monotonic()
    assert arm._ros('sleep 20', 30).returncode != 0 and clock.monotonic() - t < 5
    assert arm._ros('true', 30).returncode == 0


def test_stop_while_the_vehicle_drives(cell):
    drive = cell.vehicle.drive
    cell.vehicle.drive = lambda p: (cell.halt(), drive(p))[1]
    with pytest.raises(Trouble, match='喊停'):
        cell.deliver('bottle', 'shelf')
    assert cell.arm.moves == []
    cell.vehicle.drive = drive
    cell.resume()
    cell.deliver('bottle', 'shelf')
    assert cell.vehicle.trips[-1] == 'shelf'


def test_waits_until_the_vehicle_knows_where_it_is(cell, monkeypatch):
    """Measured 2027-01-02: for a second after it stopped, its own idea of its position still moves by up to 2 cm."""
    waited, pose = [0.0], cell.vehicle.pose
    monkeypatch.setattr(carry.time, 'sleep', lambda s: waited.__setitem__(0, waited[0] + s))

    def settling():
        x, y, yaw = pose()
        return x + 0.02 * max(0.0, 1.2 - waited[0]), y, yaw
    cell.vehicle.pose = settling
    cell.load('bottle')
    assert cell.feels_cargo() and waited[0] >= 1.2


def test_arm_does_not_move_next_to_a_vehicle_that_never_stands_still(cell, monkeypatch):
    count, pose = [0], cell.vehicle.pose

    def rolling():
        count[0] += 1
        x, y, yaw = pose()
        return x + 0.006 * (count[0] % 2), y, yaw
    cell.vehicle.pose = rolling
    with pytest.raises(Trouble, match='沒有停好'):
        cell.load('bottle')
    assert not cell.arm.moves


# ---------- the model's plain go_to ----------
def test_a_plain_drive_obeys_the_same_rules(cell, monkeypatch):
    """「去門口」 carries nothing, but the vehicle may still stand under the arm, or have the bottle on it"""
    session = CellSession(cell, Trouble)
    monkeypatch.setattr(cell, 'wait_for_arm', lambda: (_ for _ in ()).throw(Trouble('手臂沒有回到等待的位置，車子不能開')))
    answer = session.go_to('門口')
    assert not answer['success'] and '手臂沒有回到' in answer['error'] and cell.vehicle.trips == []
    monkeypatch.undo()
    monkeypatch.setattr(carry.time, 'sleep', lambda s: None)
    monkeypatch.setattr(vehicle_tools, 'ARRIVAL_ERROR', 0.10)
    cell.load('bottle')
    assert cell.arm.boxes[-1] is not None
    assert session.go_to('門口')['success'] and cell.arm.boxes[-1] is None        # MoveIt knows that the vehicle is gone


def test_a_plain_drive_notices_when_the_thing_is_gone(cell):
    session = CellSession(cell, Trouble)
    cell.load('bottle')
    drive = cell.vehicle.drive

    def lost(place):
        cell.eyes.where['bottle'] = ('floor', (0, 0))
        return drive(place)
    cell.vehicle.drive = lost
    answer = session.go_to('門口')
    assert '瓶子不在車上了' in answer['error'] and not answer['success']


def test_somebody_has_put_it_on_the_vehicle_already(cell):
    cell.vehicle.x, cell.vehicle.y = (getattr(cell.vehicle.places[ARM], k) for k in 'xy')
    cell.eyes.where['bottle'] = ('tray', TRAY_IN_ARM_FRAME)
    cell.deliver('bottle', 'shelf')
    assert cell.arm.moves == [] and cell.vehicle.trips[-1] == 'shelf' and cell.cargo == 'bottle'


def test_a_jumping_clock_is_not_a_broken_scale(cell, monkeypatch):
    """「車上的重量感測器沒有回應」 after a perfect drive: WSL had set the computer's clock forward by 1.9 s at that moment.
    How old a reading is, is counted by the clock it was stamped with"""
    del cell.weight                                 # the real one
    now = [100.0]
    cell.clock, cell.forces = lambda: now[0], deque([(99.9, 14.7), (99.95, 14.7)])
    monkeypatch.setattr(carry.time, 'time', lambda: 1e9)
    assert cell.weight() == pytest.approx(14.7)
    now[0] = 101.5                                  # that clock goes on, but nothing comes from the scale: it is broken
    with pytest.raises(Trouble, match='重量感測器'):
        cell.weight()


@pytest.mark.parametrize('error', [RuntimeError('no picture from the table camera'), BrokenPipeError(32, 'Broken pipe')])
def test_a_blind_camera_stops_the_order(cell, error):
    """Said in Chinese, and as Trouble: anything else would leave the order without a report"""
    def blind(camera, save=None):
        raise error
    cell.eyes = type('Blind', (), {'look': staticmethod(blind)})()
    for order in (lambda: cell.deliver('bottle', 'shelf'), lambda: cell.fetch_back(None, 'left')):
        with pytest.raises(Trouble, match='相機沒有回應'):
            order()
    assert cell.arm.moves == [] and cell.vehicle.trips == [ARM]


def test_a_jolt_is_not_a_lost_cup(cell):
    """Seen in Gazebo: when the vehicle jolts, a single reading jumps to 4.8 N below empty. With the light cup on the tray two
    of them pulled the mean down to empty, and the vehicle was stopped in front of its goal"""
    del cell.weight
    cell.clock = lambda: 100.0
    cell.forces = deque((99.5 + k / 20, cell.empty + w) for k, w in enumerate([1.48, 1.46, 1.46, -4.79, 1.48, 1.48, -4.09, 1.33, 1.46, 1.46]))
    assert cell.feels_cargo() and cell.weight() - cell.empty == pytest.approx(1.46, abs=0.05)
    cell.forces = deque((99.5 + k / 20, cell.empty + w) for k, w in enumerate([0.02, -0.05, 0.04, 6.0, 0.0, 0.03, 5.1, -0.02, 0.01, 0.0]))
    assert not cell.feels_cargo()


def shaky(cell, times, meanwhile=lambda: None):
    """During the first drives to the shelf the scale says empty although the bottle is there, until the vehicle is stopped"""
    drive, stop, weight, stopped, tries = cell.vehicle.drive, cell.vehicle.stop, cell.weight, threading.Event(), []
    cell.vehicle.stop = lambda: (stopped.set(), stop())

    def go(place):
        if place.id == ARM or len(tries) >= times:
            return drive(place)
        tries.append(place.id)
        stopped.clear()
        cell.vehicle.moving_to, cell.weight = place.id, lambda: cell.empty
        assert stopped.wait(5)
        cell.weight = weight
        meanwhile()
        return False, vehicle_tools.STOPPED_ON_THE_WAY
    cell.vehicle.drive = go
    return tries


def test_the_scale_is_wrong_for_a_moment(cell):
    """The vehicle stops, looks again, and drives on by itself. Before, the user read 「半路被叫停」 and nobody had said stop"""
    said, tries = [], shaky(cell, 1)
    cell.say = said.append
    cell.deliver('bottle', 'shelf')
    assert len(tries) == 1 and cell.vehicle.trips == [ARM, 'shelf']
    assert any('瓶子還在車上' in s and '繼續' in s for s in said)


def test_a_scale_that_does_not_calm_down(cell):
    tries = shaky(cell, 99)
    with pytest.raises(Trouble, match='重量感測器'):
        cell.deliver('bottle', 'shelf')
    assert len(tries) == 3 and cell.vehicle.trips == [ARM]


def test_stop_wins_over_driving_on(cell):
    tries = shaky(cell, 99, meanwhile=cell.halt)
    with pytest.raises(Trouble, match='喊停'):
        cell.deliver('bottle', 'shelf')
    assert len(tries) == 1 and cell.vehicle.trips == [ARM]


CLOSED = """
import sys, threading, types
sys.path[:0] = ['scripts']
import carry, rclpy
from carry_tools import Machines
from rclpy.executors import SingleThreadedExecutor

class Vehicle:                      # starts and ends ROS 2, as SiteVehicle does, but needs no navigation
    def __init__(self, places, ready_timeout):
        rclpy.init()

    def close(self):
        rclpy.try_shutdown()
carry.SiteVehicle, carry.Eyes = Vehicle, object
machines = Machines(carry.Cell(), carry.Trouble)
machines.close()                    # what run_vehicle does at the end
print('still running:', [t.name for t in threading.enumerate() if t is not threading.main_thread()])
"""


def test_it_ends_without_a_word():
    """The user typed q and read a screenful of errors: ROS 2 was ended while the cell's own thread was still inside it"""
    for _ in range(3):              # it is a race
        r = subprocess.run([sys.executable, '-c', CLOSED], cwd=HERE, capture_output=True, text=True, timeout=60,
                           env={**os.environ, 'ROS_DOMAIN_ID': '97'})
        assert r.returncode == 0 and r.stderr == '' and 'still running: []' in r.stdout, r.stdout + r.stderr[-1500:]
