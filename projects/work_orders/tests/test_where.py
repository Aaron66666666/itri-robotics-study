"""Does the laser's picture fit the map? With pictures calculated from the map itself; real ones were used to choose the limits"""
from collections import deque
import math
from types import SimpleNamespace

import numpy as np
import pytest

from site_data import Site
from where import ANGLES, Picture, Where, opened_again

SITE = Site('cell')
PICTURE = Picture(SITE)
SPOTS, scan = SITE.places, PICTURE.scan


@pytest.mark.parametrize('p', SPOTS, ids=lambda p: p.id)
def test_it_stands_where_it_believes(p):
    pose = (p.x, p.y, p.yaw)
    for error in ((0, 0, 0), (0.06, 0, 0), (0, -0.06, 0.03)):              # as far off as the navigation itself
        assert PICTURE.fits((pose[0] + error[0], pose[1] + error[1], pose[2] + error[2]), scan(pose))[0]


@pytest.mark.parametrize('p', SPOTS, ids=lambda p: p.id)
def test_something_new_in_the_room_is_not_a_wrong_position(p):
    for wall in ((p.x + 1.0, p.y - 1.5, p.x + 1.1, p.y + 1.5), (p.x - 1.0, p.y + 0.6, p.x + 1.0, p.y + 0.8)):
        assert PICTURE.fits((p.x, p.y, p.yaw), scan((p.x, p.y, p.yaw), wall))[0]


def test_carried_from_any_place_to_any_other():
    """The vehicle stands at one place and believes to be at another one"""
    for p in SPOTS:
        real = scan((p.x, p.y, p.yaw))
        for q in SPOTS:
            if p != q:
                assert not PICTURE.fits((q.x, q.y, q.yaw), real)[0], f'at {p.id}, believes {q.id}'


@pytest.mark.parametrize('turn', [30, 90, 180, -90])
def test_turned_by_hand(turn):
    for p in SPOTS:
        assert not PICTURE.fits((p.x, p.y, p.yaw), scan((p.x, p.y, p.yaw + math.radians(turn))))[0], p.id


def test_a_covered_laser_is_noticed():
    for ranges in (np.full(len(ANGLES), np.inf), np.full(len(ANGLES), 0.05), np.full(len(ANGLES), np.nan)):
        assert not PICTURE.fits((0.1, 0.0, 0.0), ranges)[0]


# ---- with a clock
@pytest.fixture
def where():
    """The check as it is used, with messages of the laser that come from here"""
    w = Where.__new__(Where)
    w.now, w.at = 100.0, (0.0, 0.0, 0.0)
    w.cell = SimpleNamespace(clock=lambda: w.now, vehicle=SimpleNamespace(pose=lambda: w.at, moving_to=None, stop=lambda: w.stopped.append(w.now)))
    w.picture, w.scan, w.poses, w.stopped = PICTURE, None, deque(maxlen=40), []

    def passes(seconds, real=None, turning=0.0):
        """The laser turns ten times a second; real: where the vehicle really stands"""
        for _ in range(round(seconds * 10)):
            w.now += 0.1
            w.at = (*w.at[:2], w.at[2] + turning)
            w.scan = w.now, scan(real or w.at)
            w.poses.append((w.now, w.at))
    w.passes = passes
    return w


def test_it_says_so_when_it_stands_somewhere_else(where):
    where.passes(1.5)
    assert where.problem() is None and where.stands()
    where.passes(1.5, real=(1.0, -0.6, 1.0))
    assert '地圖' in where.problem()


def test_no_false_alarm_while_it_moves_or_has_just_stopped(where):
    """Picture and position are a moment apart then, and turning by 5 degrees in that moment looks like standing somewhere else"""
    where.passes(1.0, real=(0.0, 0.0, 0.4), turning=0.1)
    assert where.problem() is None and not where.stands()
    where.passes(0.5, real=(0.0, 0.0, 1.4))
    assert where.problem() is None


def test_a_laser_that_says_nothing(where):
    assert where.silent() and where.problem() is None                 # broken, which is not the same as being somewhere else
    where.passes(1.5)
    assert not where.silent()
    where.now += 2.0
    assert where.silent() and where.problem() is None


def test_blind_while_it_drives(where):
    where.passes(1.5)
    where.cell.vehicle.moving_to = 'shelf'
    where.look_after_it()
    assert not where.stopped
    where.now += 1.5
    where.look_after_it()
    assert where.stopped


def test_the_clock_of_a_simulation_that_was_opened_again():
    """It starts at zero. With what was learned from the old one he believed for ever that the vehicle stood at the shelf (2027-01-02)"""
    from rclpy.clock import ClockType, ROSClock
    from rclpy.time import Time
    clock, out = ROSClock(), []
    clock._set_ros_time_is_active(True)
    keep = opened_again(clock, lambda: out.append(clock.now().nanoseconds / 1e9))
    for seconds in (100.0, 100.05, 99.9, 160.0):                       # goes on, is a moment out of order, or has been held up
        clock.set_ros_time_override(Time(seconds=seconds, clock_type=ClockType.ROS_TIME))
    assert not out and keep
    clock.set_ros_time_override(Time(seconds=0.05, clock_type=ClockType.ROS_TIME))
    assert out == [0.05]
