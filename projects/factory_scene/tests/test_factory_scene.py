"""The scene, its two maps and the place list must describe the same factory.

  cd projects/factory_scene && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tests
"""
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
import yaml

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
import finish_map  # noqa: E402
import make_keepout  # noqa: E402

WORLD = HERE / 'worlds/factory.sdf'
PLACES = json.loads((HERE.parents[1] / 'ai-agent/robot_agent/places.json').read_text(encoding='utf-8'))
NAV2 = yaml.safe_load((HERE / 'config/nav2_factory.yaml').read_text())
AXLE_TO_BODY = -0.705      # m, the body centre is behind the wheel axle


def load_map(name):
    return finish_map.load_map(HERE / f'maps/{name}.yaml')


def dark_points(name):
    """World (x, y) of the centre of every occupied pixel."""
    img, meta = load_map(name)
    rows, cols = np.nonzero(img < 100)
    r, (x0, y0, _) = meta['resolution'], meta['origin']
    return np.stack([x0 + (cols + 0.5) * r, y0 + (img.shape[0] - rows - 0.5) * r], 1)


def footprint(place):
    pts = json.loads(NAV2['global_costmap']['global_costmap']['ros__parameters']['footprint'])
    c, s = math.cos(place['yaw']), math.sin(place['yaw'])
    return [(place['x'] + c * x - s * y, place['y'] + s * x + c * y) for x, y in pts]


def inside(points, polygon):
    x, y = points[:, 0], points[:, 1]
    hit = np.zeros(len(points), bool)
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if y1 != y2:
            hit ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return hit


def edge_distance(points, polygon):
    """Distance from each point to the outline of the polygon."""
    best = np.full(len(points), np.inf)
    for a, b in zip(np.array(polygon), np.array(polygon[1:] + polygon[:1])):
        t = np.clip(((points - a) @ (b - a)) / ((b - a) @ (b - a)), 0, 1)
        best = np.minimum(best, np.linalg.norm(points - a - t[:, None] * (b - a), axis=1))
    return best


@pytest.mark.parametrize('side, axis, value', [('north', 1, 5.8), ('south', 1, -5.8), ('east', 0, 7.8), ('west', 0, -7.8)])
def test_map_walls_are_where_the_scene_has_them(side, axis, value):
    p = dark_points('factory')
    wall = p[(np.abs(p[:, axis] - value) < 0.3) & (np.abs(p[:, 1 - axis]) > 1.4)]      # without the door
    wall = wall[np.abs(wall[:, 1 - axis]) < (7.8 if axis else 5.8) - 0.4]               # without the corners
    if side == 'north':
        wall = wall[np.abs(wall[:, 0] + 3) > 1.1]                                        # without the shelf
    assert len(wall) > 100, side
    assert abs(np.median(wall[:, axis]) - value) <= 0.08, side
    # straight, not doubled or bent
    assert np.percentile(np.abs(wall[:, axis] - value), 95) <= 0.15, side


def test_map_check_finds_a_cut_off_wall():
    img, _ = load_map('factory')
    cover = finish_map.wall_cover(img)
    assert all(cover[k] >= v for k, v in finish_map.NEED.items()), cover
    cut = img.copy()
    cut[:finish_map.EDGE] = 254          # what slam_toolbox did to the north wall
    assert finish_map.wall_cover(cut)['north'] < finish_map.NEED['north']


def test_shrinking_keeps_thin_walls_and_the_south_west_corner():
    raw = np.full((5, 5), 254, np.uint8)
    raw[0], raw[:, 0] = 0, 205          # a wall one fine square thick in the north, unknown in the west
    small = finish_map.shrink(raw)
    assert small.shape == (3, 3)
    assert (small[0] == 0).all() and (small[1:, 1:-1] == 254).all()


def test_map_has_the_shelf_and_the_open_door():
    p = dark_points('factory')
    shelf = p[(np.abs(p[:, 0] + 3) < 1.0) & (p[:, 1] > 5.0) & (p[:, 1] < 5.45)]
    assert len(shelf) > 20
    assert not len(p[(p[:, 0] < -7.5) & (np.abs(p[:, 1]) < 1.0)])


def test_keepout_map_is_up_to_date_and_covers_what_the_lidar_cannot_see():
    hidden = make_keepout.hidden_models(WORLD)
    assert set(hidden) == {'workbench', 'charger'}
    img, _ = load_map('keepout')
    assert np.array_equal(img, make_keepout.draw([*hidden.values(), *make_keepout.EXTRA.values()]))


@pytest.mark.parametrize('place', PLACES, ids=[p['id'] for p in PLACES])
def test_parked_vehicle_has_room(place):
    poly = footprint(place)
    points = np.concatenate([dark_points('factory'), dark_points('keepout')])
    assert not inside(points, poly).any()
    assert edge_distance(points, poly).min() >= 0.35     # the largest arrival error allowed


@pytest.mark.parametrize('place', PLACES, ids=[p['id'] for p in PLACES])
def test_floor_mark_is_under_the_parked_body(place):
    marks = {v.get('name'): v for m in ET.parse(WORLD).getroot().iter('model') if m.get('name') == 'parking_marks'
             for v in m.iter('visual')}
    x, y = [float(v) for v in marks[place['id'] + '_mark'].findtext('pose').split()[:2]]
    assert x == pytest.approx(place['x'] + AXLE_TO_BODY * math.cos(place['yaw']), abs=0.02)
    assert y == pytest.approx(place['y'] + AXLE_TO_BODY * math.sin(place['yaw']), abs=0.02)


def test_both_cost_maps_have_the_same_rules():
    a, b = (NAV2[k][k]['ros__parameters'] for k in ('global_costmap', 'local_costmap'))
    for key in ('footprint', 'resolution', 'obstacle_layer', 'keepout_layer', 'inflation_layer'):
        assert a[key] == b[key], key


def test_footprint_covers_the_wheels():
    """The wheels stick out of the body; an outline of only the body let them hit things (found 2026-12-27)."""
    vehicle = next(m for m in ET.parse(WORLD).getroot().iter('model') if m.get('name') == 'vehicle_blue')
    axle = float(vehicle.find("link[@name='left_wheel']").findtext('pose').split()[0])
    corners = []
    for link in vehicle.iter('link'):
        x, y = [float(v) for v in link.findtext('pose').split()[:2]]
        size, radius = link.findtext('collision/geometry/box/size'), link.findtext('collision/geometry/sphere/radius')
        hx, hy = [float(v) / 2 for v in size.split()[:2]] if size else [float(radius)] * 2
        corners += [(x - axle + a * hx, y + b * hy) for a in (-1, 1) for b in (-1, 1)]
    poly = footprint({'x': 0, 'y': 0, 'yaw': 0})
    assert inside(np.array(corners), poly).all()
