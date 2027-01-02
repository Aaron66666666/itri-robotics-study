"""Does the laser's picture fit the map? With pictures calculated from the map itself; real ones were used to choose the limits"""
import math

import numpy as np
import pytest

from site_data import Site
from where import ANGLES, Picture

SITE = Site('cell')
PICTURE = Picture(SITE)
SPOTS = [p for p in SITE.places]


def scan(pose, new_wall=None, noise=0.01, seed=0):
    """What the laser would measure at this pose"""
    x, y, a = pose
    lx, ly = x + PICTURE.ahead * math.cos(a), y + PICTURE.ahead * math.sin(a)
    r = np.arange(0.1, 10.0, 0.01)
    px, py = lx + r[None] * np.cos(a + ANGLES)[:, None], ly + r[None] * np.sin(a + ANGLES)[:, None]
    hit = PICTURE.wall(px, py)
    if new_wall:
        x0, y0, x1, y1 = new_wall
        hit |= (px >= x0) & (px <= x1) & (py >= y0) & (py <= y1)
    first = hit.argmax(1)
    return np.where(hit.any(1), r[first] + np.random.default_rng(seed).normal(0, noise, len(ANGLES)), np.inf)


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
