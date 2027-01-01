"""How a drive is measured: the distance to the boxes and what the bumper reports. Needs a sourced ROS 2 (Gazebo's Python)."""
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
pytest.importorskip('gz.transport13')
import measure  # noqa: E402
from gz.msgs10.contacts_pb2 import Contacts  # noqa: E402

VEHICLE = SimpleNamespace(rear=-0.25, front=0.25, half=0.18)


@pytest.mark.parametrize('pose, distance', [((0, 0, 0), 0.75), ((0, 0, math.pi / 2), 0.82), ((0.8, 0, 0), 0.0), ((1.1, 0, math.pi / 4), 0.0)])
def test_gap_is_the_distance_from_the_outline(pose, distance):
    assert measure.gap(pose, VEHICLE, [('shelf', 1.0, -1.0, 2.0, 1.0)]) == (pytest.approx(distance, abs=1e-6), 'shelf')


def test_bumper_names_both_sides_once():
    bumps = object.__new__(measure.Bumps)
    bumps.touched = set()
    msg = Contacts()
    for a, b in (('vehicle_blue::base::body_collision', 'table::link::leg'), ('cup::link::body', 'vehicle_blue::tray::tray_collision'),
                 ('cup::link::body', 'vehicle_blue::tray::tray_collision')):
        contact = msg.contact.add()
        contact.collision1.name, contact.collision2.name = a, b
    bumps._on_contacts(msg)
    assert bumps.take() == ['body: table', 'tray: cup']
    assert bumps.take() == []
