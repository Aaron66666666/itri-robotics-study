"""The navigation gives up although the vehicle stands in its place. Needs a sourced ROS 2, no simulation."""
import sys
import threading
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'scripts'), str(Path(__file__).resolve().parents[3] / 'ai-agent')]
pytest.importorskip('nav2_msgs')
from robot_agent.nav2_vehicle import Nav2Vehicle  # noqa: E402
from robot_agent.vehicle_tools import BLOCKED_ON_THE_WAY, NO_PATH, Place, STOPPED_ON_THE_WAY, TOOK_TOO_LONG  # noqa: E402
from site_vehicle import SiteVehicle  # noqa: E402

CHARGER = Place('charger', ('充電站',), ('charger',), -0.60, 0.64, -0.52)
NEAR, FAR, TURNED = (-0.51, 0.64, -0.50), (-0.30, 0.64, -0.52), (-0.58, 0.64, 0.2)


def drive(monkeypatch, answer, pose, halted=False):
    """What the vehicle says when Nav2 gave this answer and it stands at this pose"""
    monkeypatch.setattr(Nav2Vehicle, 'drive', lambda self, place: answer)
    v = SiteVehicle.__new__(SiteVehicle)
    v.trips, v.halted, v._stop, v.pose = [], halted, threading.Event(), lambda: pose
    return v.drive(CHARGER), v.trips


@pytest.mark.parametrize('message', [BLOCKED_ON_THE_WAY, NO_PATH])
def test_it_stands_in_its_place(monkeypatch, message):
    """Clinic, 2027-01-02: 9 cm from the parking spot, Nav2 wanted 8 and said after 15 s that the way was blocked"""
    assert drive(monkeypatch, (False, message), NEAR) == ((True, 'ok'), ['charger'])


@pytest.mark.parametrize('pose', [FAR, TURNED])
def test_it_is_really_not_there(monkeypatch, pose):
    assert drive(monkeypatch, (False, BLOCKED_ON_THE_WAY), pose) == ((False, BLOCKED_ON_THE_WAY), [])


@pytest.mark.parametrize('message', [STOPPED_ON_THE_WAY, TOOK_TOO_LONG, 'the navigation refused the goal'])
def test_another_reason_stays_as_it_is(monkeypatch, message):
    assert drive(monkeypatch, (False, message), NEAR) == ((False, message), [])


def test_the_user_said_stop_just_now(monkeypatch):
    assert drive(monkeypatch, (False, BLOCKED_ON_THE_WAY), NEAR, halted=True) == ((False, BLOCKED_ON_THE_WAY), [])


def test_an_arrival_is_counted_once(monkeypatch):
    assert drive(monkeypatch, (True, 'ok'), NEAR) == ((True, 'ok'), [])       # Nav2Vehicle itself has written it down
