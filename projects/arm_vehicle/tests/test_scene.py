"""What counts as a collision in the tests of the cell, with positions and contacts that are made up."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip('gz.transport13')
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'any_site/scripts')]
import scene as scene_module  # noqa: E402
from site_data import Site  # noqa: E402


@pytest.fixture
def cell(monkeypatch):
    """(scene, collisions, move the vehicle to, arm): the vehicle stands in the middle of the free floor"""
    monkeypatch.setattr(scene_module.measure, 'Bumps', lambda: SimpleNamespace(list=[], take=lambda: []))
    spot = {'x': 0.12, 'y': -2.0, 'yaw': 0.0}
    rows = [{'t': 1.0, 'vehicle_blue': dict(spot)}, {'t': 2.0, 'vehicle_blue': dict(spot)}]
    scene = SimpleNamespace(now={'vehicle_blue': spot}, take=lambda: rows)
    arm = SimpleNamespace(move=lambda *args: (True, 'ok'))
    return scene, scene_module.Collisions(scene, SimpleNamespace(site=Site('cell'), arm=arm)), spot, arm


def test_nothing_happened(cell):
    _, collisions, _, arm = cell
    assert arm.move('bottle', (0, 0), (1, 1), []) == (True, 'ok')
    assert not collisions.take()['collision']


def test_things_on_the_tray_belong_there_but_the_arm_does_not(cell):
    _, collisions, _, _ = cell
    collisions.bumps.take = lambda: ['tray: bottle', 'tray: cup']
    assert not collisions.take()['collision']
    collisions.bumps.take = lambda: ['tray: bottle', 'tray: tm5s']
    assert collisions.take()['touched'] == ['tray: tm5s'] and collisions.take()['collision']


def test_only_a_push_while_the_arm_works_counts(cell):
    scene, collisions, spot, _ = cell
    spot['x'] += 0.5                                    # the vehicle drove by itself
    assert not collisions.take()['collision']

    def pushing(*args):
        scene.now = {'vehicle_blue': {**spot, 'x': spot['x'] + 0.02}}          # Gazebo reports new positions, never changes old ones
        return True, 'ok'
    arm = SimpleNamespace(move=pushing)
    collisions = scene_module.Collisions(scene, SimpleNamespace(site=collisions.site, arm=arm))
    arm.move('bottle', (0, 0), (1, 1), [])
    hit = collisions.take()
    assert hit['collision'] and hit['pushed_m'] == pytest.approx(0.02)
    assert collisions.take()['pushed_m'] == 0.0         # only since the last call


def test_a_box_closer_than_the_outline_counts(cell):
    _, collisions, spot, _ = cell
    near = [('in_the_way', spot['x'] + 0.2, spot['y'] - 0.1, spot['x'] + 0.6, spot['y'] + 0.1)]
    hit = collisions.take(near)
    assert hit['collision'] and hit['gap_to'] == 'in_the_way'


def test_asked_twice_in_a_row(cell):
    """Nothing came in between: the vehicle still stands where it stood"""
    scene, collisions, _, _ = cell
    first = collisions.take()
    scene.take = lambda: []
    again = collisions.take()
    assert not again['collision'] and again['gap_m'] == first['gap_m']
