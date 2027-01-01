"""One site and its vehicle, read from a few small files. Needs neither ROS nor Gazebo.

  sites/NAME/site.yaml      keep-out areas, the mapping drive, which vehicle
  sites/NAME/places.json    where it can be sent, with the names people use and the parking spots
  sites/NAME/maps/          map (drawn by the lidar) and keepout (from site.yaml)
  robots/NAME/robot.yaml    the vehicle's outline, its lidar, and what differs in the navigation settings
"""
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]
FACTORY = REPO / 'projects/factory_scene'         # only read, never changed: its settings and map tools are the basis
sys.path[:0] = [str(FACTORY / 'scripts'), str(REPO / 'ai-agent')]
from finish_map import load_map  # noqa: E402  (re-exported for the other scripts)
from make_keepout import boxes  # noqa: E402
from robot_agent.vehicle_tools import load_places  # noqa: E402

__all__ = ['Site', 'cells', 'inside', 'load_map', 'merged', 'solid_boxes', 'to_map', 'to_world', 'write_map']


def merged(base, change):
    """base with the values of change put over it, block by block; neither is modified."""
    out = dict(base)
    for k, v in change.items():
        out[k] = merged(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def strip_ros(block, change):
    """robot.yaml leaves out the ros__parameters level, which every block of a ROS settings file has."""
    if 'ros__parameters' in block:
        return {**block, 'ros__parameters': merged(block['ros__parameters'], change)}
    return {k: strip_ros(v, change[k]) if k in change else v for k, v in block.items()}


class Site:
    def __init__(self, name):
        self.dir = HERE / 'sites' / name
        if not (self.dir / 'site.yaml').exists():
            known = ', '.join(sorted(p.parent.name for p in HERE.glob('sites/*/site.yaml')))
            raise SystemExit(f'there is no site "{name}"; sites: {known}')
        self.id, d = name, yaml.safe_load((self.dir / 'site.yaml').read_text(encoding='utf-8'))
        self.name, self.robot_id = d['name'], d['robot']
        self.keepout = {k['name']: corners(k) for k in d['keepout'] or []}
        self.rules = {k['name'] for k in d['keepout'] or [] if k.get('rule')}       # nothing is there, it is just not allowed
        self.mapping_drive = d['mapping_drive']
        self.arm_foot = d.get('arm_foot')             # only where an arm stands: projects/arm_vehicle
        self.places = load_places(self.dir / 'places.json')
        self.robot = yaml.safe_load((HERE / 'robots' / self.robot_id / 'robot.yaml').read_text())
        o = self.robot['outline']
        self.rear, self.front, self.half = o['rear'], o['front'], o['half_width']
        self.map, self.keepout_map = self.dir / 'maps/map.yaml', self.dir / 'maps/keepout.yaml'
        sim = d.get('simulation') or {}
        self.world = self.dir / sim['world'] if sim else None
        self.start = tuple(float(v) for v in sim.get('start', (0, 0, 0)))

    def nav2_settings(self):
        """The factory's navigation settings with this vehicle's changes."""
        base = yaml.safe_load((FACTORY / 'config/nav2_factory.yaml').read_text())
        for node, change in (self.robot.get('nav2_change') or {}).items():
            base[node] = strip_ros(base[node], change)
        for path, block in (self.robot.get('nav2_replace') or {}).items():
            node, key = path.split('.')
            base[node]['ros__parameters'][key] = block
        return base

    def slam_settings(self):
        base = yaml.safe_load((FACTORY / 'config/slam_factory.yaml').read_text())
        for node, change in (self.robot.get('slam_change') or {}).items():
            base[node] = strip_ros(base[node], change)
        return base


def corners(k):
    if 'corners' in k:
        return [tuple(map(float, c)) for c in k['corners']]
    x0, y0, x1, y1 = k['box']
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def to_map(x, y, yaw, start):
    """A pose in the simulated world as a pose on the map, whose (0, 0) is the start."""
    sx, sy, syaw = start
    c, s = math.cos(syaw), math.sin(syaw)
    return c * (x - sx) + s * (y - sy), -s * (x - sx) + c * (y - sy), math.remainder(yaw - syaw, 2 * math.pi)


def to_world(x, y, yaw, start):
    sx, sy, syaw = start
    c, s = math.cos(syaw), math.sin(syaw)
    return sx + c * x - s * y, sy + s * x + c * y, math.remainder(yaw + syaw, 2 * math.pi)


def write_map(path, img, resolution, origin):
    """Picture and settings in the form nav2_map_server reads; row 0 is the top (largest y)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix('.pgm').write_bytes(b'P5\n%d %d\n255\n' % (img.shape[1], img.shape[0]) + img.astype(np.uint8).tobytes())
    path.with_suffix('.yaml').write_text(f'image: {path.stem}.pgm\nmode: trinary\nresolution: {resolution}\n'
                                         f'origin: [{origin[0]}, {origin[1]}, 0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')


def cells(img, meta):
    """(x, y) of the middle of every square, as two arrays of the picture's shape"""
    r, (x0, y0, _) = meta['resolution'], meta['origin']
    h, w = img.shape
    return np.meshgrid(x0 + (np.arange(w) + 0.5) * r, y0 + (h - np.arange(h) - 0.5) * r)


def inside(x, y, polygon):
    """Which of the points lie in the polygon (even-odd rule)"""
    hit = np.zeros(np.shape(x), bool)
    for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]):
        if y1 != y2:
            hit ^= ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
    return hit


def solid_boxes(site):
    """[(model, x0, y0, z0, x1, y1, z1)] of everything fixed in the simulated scene. Only for measuring and tests: the
    programs that drive must work without this, as at a real site."""
    return [(m.get('name'), *b) for m in ET.parse(site.world).getroot().iter('model')
            if m.findtext('static') == 'true' and m.find('.//collision') is not None for b in boxes(m)]
