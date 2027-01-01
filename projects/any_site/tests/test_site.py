"""Every site's data must fit together, and fit the simulated building it is tested in.

  cd projects/any_site && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tests

Only these tests and the measuring programs look at the scene file. They answer: did the person who marked the
keep-out areas forget anything, and is the map the lidar drew true?
"""
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
import yaml
from scipy import ndimage

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
import check_site  # noqa: E402
import make_maps  # noqa: E402
import make_world  # noqa: E402
import site_data  # noqa: E402
from site_data import Site, cells, inside, load_map, merged, solid_boxes, to_map, to_world  # noqa: E402

SITES = sorted(p.parent.name for p in HERE.glob('sites/*/site.yaml'))
MAPPED = [s for s in SITES if (HERE / 'sites' / s / 'maps/map.yaml').exists()]
LOW = 0.02        # m: what is flatter than this the wheels drive over


def rect(site, b, grow=0.0):
    """The outline of a box of the scene, on the map"""
    _, x0, y0, _, x1, y1, _ = b
    return [to_map(x, y, 0, site.start)[:2] for x, y in ((x0 - grow, y0 - grow), (x1 + grow, y0 - grow), (x1 + grow, y1 + grow), (x0 - grow, y1 + grow))]


def grid(site, step=0.02):
    """Points all over the building, on the map, and for each box of the scene which of them it covers"""
    b = solid_boxes(site)
    xs = np.arange(min(k[1] for k in b), max(k[4] for k in b), step)
    ys = np.arange(min(k[2] for k in b), max(k[5] for k in b), step)
    wx, wy = np.meshgrid(xs, ys)
    sx, sy, syaw = site.start
    c, s = math.cos(syaw), math.sin(syaw)
    x, y = c * (wx - sx) + s * (wy - sy), -s * (wx - sx) + c * (wy - sy)
    return b, x, y


@pytest.mark.parametrize('name', SITES)
def test_scene_is_up_to_date(name):
    site = Site(name)
    plan = yaml.safe_load((site.dir / 'building.yaml').read_text())
    assert site.world.read_text() == make_world.scene(site.dir)
    assert tuple(plan['start']) == site.start and plan['robot'] == site.robot_id


@pytest.mark.parametrize('name', SITES)
def test_nothing_hidden_from_the_lidar_was_forgotten(name):
    """Whatever the vehicle could hit and the lidar does not see must be marked (or be over something it does see)."""
    site = Site(name)
    b, x, y = grid(site)
    z, top = site.robot['lidar']['z'], site.robot['height']
    hit = [k for k in b if k[3] < top and k[6] > LOW]
    seen = np.any([inside(x, y, rect(site, k)) for k in hit if k[3] <= z <= k[6]], axis=0)
    marked = np.any([inside(x, y, a) for a in site.keepout.values()], axis=0)
    for k in hit:
        if not k[3] <= z <= k[6]:
            left = inside(x, y, rect(site, k)) & ~seen & ~marked
            assert not left.any(), f'{k[0]}: {left.sum() * 4} cm2 not marked'


@pytest.mark.parametrize('name', SITES)
def test_every_mark_is_there_for_a_reason(name):
    """Marking half the floor would pass the test above: most of each area must be over something real."""
    site = Site(name)
    b, x, y = grid(site)
    there = np.any([inside(x, y, rect(site, k, grow=0.06)) for k in b if k[3] < site.robot['height']], axis=0)
    for what, a in site.keepout.items():
        if what in site.rules:          # a line it must not cross: nothing stands there
            continue
        area = inside(x, y, a)
        assert area.any() and there[area].mean() > 0.6, what


@pytest.mark.parametrize('name', [s for s in SITES if (HERE / 'sites' / s / 'commands.json').exists()])
def test_sentences_use_places_of_the_site(name):
    site = Site(name)
    ids = {p.id for p in site.places}
    data = json.loads((site.dir / 'commands.json').read_text(encoding='utf-8'))
    for kind in ('fake', 'gazebo', 'gazebo_two'):
        for c in data[kind]:
            used = {*c['trips'], *([c['at']] if 'at' in c else []), *c.get('unreachable', []), *c.get('cut_short', {}),
                    *(w[1:] for w in c.get('answer_all', []) if w.startswith('@'))}
            assert used <= ids, c['task']
            assert set(c['trips']) <= set(c.get('stops', c['trips'])), c['task']


@pytest.mark.parametrize('name', SITES)
def test_settings_know_this_vehicle(name):
    site = Site(name)
    nav, factory = site.nav2_settings(), yaml.safe_load((site_data.FACTORY / 'config/nav2_factory.yaml').read_text())
    assert nav.keys() == factory.keys()
    for side in ('global_costmap', 'local_costmap'):
        pts = json.loads(nav[side][side]['ros__parameters']['footprint'])
        xs, ys = zip(*pts)
        assert min(xs) <= site.rear and max(xs) >= site.front and max(ys) >= site.half and min(ys) <= -site.half
        assert max(xs) <= site.front + 0.05 and max(ys) <= site.half + 0.05
        around = max(math.hypot(x, y) for x, y in pts)
        assert nav[side][side]['ros__parameters']['inflation_layer']['inflation_radius'] >= around
    # what robot.yaml does not name stays as in the factory
    assert nav['amcl']['ros__parameters']['z_hit'] == factory['amcl']['ros__parameters']['z_hit']
    assert nav['controller_server']['ros__parameters']['FollowPath']['desired_linear_vel'] == 0.4


def test_merging_changes_neither_input():
    base, change = {'a': {'b': 1, 'c': 2}, 'd': [1]}, {'a': {'b': 3}, 'e': 4}
    assert merged(base, change) == {'a': {'b': 3, 'c': 2}, 'd': [1], 'e': 4}
    assert base == {'a': {'b': 1, 'c': 2}, 'd': [1]} and change == {'a': {'b': 3}, 'e': 4}


def test_map_and_world_poses_are_each_others_inverse():
    start = (3.0, -2.0, 2.1)
    for pose in ((0, 0, 0), (1.5, 2.5, -3.0), (-4, 1, 1)):
        back = to_world(*to_map(*pose, start), start)
        assert back[:2] == pytest.approx(pose[:2]) and math.cos(back[2] - pose[2]) == pytest.approx(1)
    assert to_map(*start, start) == pytest.approx((0, 0, 0))


@pytest.mark.parametrize('robot', sorted(p.parent.name for p in HERE.glob('robots/*/robot.yaml')))
def test_outline_and_lidar_are_those_of_the_model(robot):
    spec = yaml.safe_load((HERE / f'robots/{robot}/robot.yaml').read_text())
    model = ET.parse(HERE / f'robots/{robot}/model.sdf').getroot().find('model')
    xs, ys = [], []
    for link in model.iter('link'):
        lx, ly = [float(v) for v in (link.findtext('pose') or '0 0').split()[:2]]
        for c in link.findall('collision'):
            cx, cy = [float(v) for v in (c.findtext('pose') or '0 0').split()[:2]]
            size, r, length = c.findtext('geometry/box/size'), c.findtext('.//radius'), c.findtext('.//length')
            hx, hy = [float(v) / 2 for v in size.split()[:2]] if size else (float(r), float(length or 2 * float(r)) / 2)
            xs += [lx + cx - hx, lx + cx + hx]
            ys += [ly + cy - hy, ly + cy + hy]
    o = spec['outline']
    assert (o['rear'], o['front'], o['half_width']) == pytest.approx((min(xs), max(xs), max(ys)))
    if 'tray_weighs' in spec:
        assert float(model.findtext("link[@name='tray']/inertial/mass")) * 9.8 == pytest.approx(spec['tray_weighs'])
    watched = [(link.get('name'), c.text) for link in model.iter('link') for c in link.findall('sensor/contact/collision')]
    assert all(model.find(f"link[@name='{link}']/collision[@name='{part}']") is not None for link, part in watched)
    sensor = model.find(".//sensor[@type='gpu_lidar']")
    assert [float(v) for v in sensor.findtext('pose').split()[:3]] == pytest.approx([spec['lidar'][k] for k in 'xyz'])


# ---------- once the map has been drawn ----------

@pytest.mark.parametrize('name', MAPPED)
def test_map_shows_what_the_lidar_could_see(name):
    """Every wall and every piece of furniture at the lidar's height is on the map, at most 10 cm from where it is."""
    site = Site(name)
    img, meta = load_map(site.map)
    x, y = cells(img, meta)
    z = site.robot['lidar']['z']
    real = [rect(site, k) for k in solid_boxes(site) if k[3] <= z <= k[6]]
    near = np.zeros(img.shape, bool)
    edge = ndimage.distance_transform_edt(img >= 100) * meta['resolution']        # distance to the next black square
    for k, polygon in zip([k for k in solid_boxes(site) if k[3] <= z <= k[6]], real):
        core = inside(x, y, polygon)
        if core.sum() >= 2:
            assert edge[core].min() <= 0.10, f'{k[0]} is missing on the map'
        near |= inside(x, y, rect(site, k, grow=0.10))
    dark = img < 100
    assert near[dark].mean() >= 0.98, f'{(~near[dark]).sum()} of {dark.sum()} black squares have nothing there'


@pytest.mark.parametrize('name', MAPPED)
def test_keepout_map_is_up_to_date(name):
    site = Site(name)
    img, meta = load_map(site.map)
    mask, mask_meta = load_map(site.keepout_map)
    assert np.array_equal(mask, make_maps.keepout_picture(site, img, meta))
    assert mask_meta['origin'] == meta['origin'] and mask_meta['resolution'] == meta['resolution']


@pytest.mark.parametrize('name', MAPPED)
def test_the_vehicle_can_work_there(name):
    assert check_site.check(Site(name)) == 0


def test_check_finds_a_closed_door_and_a_tight_spot(tmp_path, monkeypatch):
    """A made-up room with a wall across it: the far place has no way to it, the near one is too close to the wall."""
    img = np.zeros((60, 100), np.uint8)
    img[1:-1, 1:-1] = 254
    img[:, 50] = 0
    (tmp_path / 'maps').mkdir()
    site_data.write_map(tmp_path / 'maps/map', img, 0.05, (-1.0, -1.5))
    site_data.write_map(tmp_path / 'maps/keepout', np.full_like(img, 254), 0.05, (-1.0, -1.5))
    site = Site(SITES[0])
    place = type(site.places[0])
    monkeypatch.setattr(site, 'map', tmp_path / 'maps/map.yaml')
    monkeypatch.setattr(site, 'keepout_map', tmp_path / 'maps/keepout.yaml')
    monkeypatch.setattr(site, 'places', (place('ok', ('好',), (), 0.5, 0.0, 0.0),))
    assert check_site.check(site) == 0
    monkeypatch.setattr(site, 'places', (place('far', ('遠',), (), 2.5, 0.0, 0.0),))
    assert check_site.check(site) == 1
    monkeypatch.setattr(site, 'places', (place('tight', ('擠',), (), 1.2, 0.0, 0.0),))
    assert check_site.check(site) == 1
