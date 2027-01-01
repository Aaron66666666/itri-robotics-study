#!/usr/bin/env python3
"""Build the Gazebo scene of a site from its list of walls and furniture. Simulation only.

  make_world.py SITE          sites/SITE/building.yaml (and extra.sdf, if there is one) -> sites/SITE/world.sdf
"""
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parents[1]
COLORS = {'wall': (0.80, 0.80, 0.78), 'floor': (0.62, 0.60, 0.56), 'wood': (0.55, 0.36, 0.20), 'white': (0.9, 0.9, 0.9),
          'fabric': (0.42, 0.50, 0.60), 'dark': (0.18, 0.18, 0.20), 'green': (0.20, 0.55, 0.30), 'metal': (0.6, 0.6, 0.65)}
LEG = 0.05      # m, thickness of table and chair legs

HEAD = '''<?xml version="1.0"?>
<!-- Made by scripts/make_world.py from building.yaml: change that file, not this one. -->
<sdf version="1.10">
  <world name="{world}">
    <physics name="1ms" type="ignored"><max_step_size>0.001</max_step_size><real_time_factor>1.0</real_time_factor></physics>
    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
    <plugin filename="gz-sim-forcetorque-system" name="gz::sim::systems::ForceTorque"/>
    <plugin filename="gz-sim-contact-system" name="gz::sim::systems::Contact"/>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <light name="sun" type="directional">
      <cast_shadows>true</cast_shadows><pose>0 0 10 0 0 0</pose><diffuse>0.9 0.9 0.9 1</diffuse><direction>-0.4 0.2 -0.9</direction>
    </light>
'''


def f(*values):
    return ' '.join(f'{v:.4f}'.rstrip('0').rstrip('.') for v in values)


def part(name, x0, y0, z0, x1, y1, z1, color):
    """One box, both the shape you see and the one you can hit."""
    pose = f((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
    box = f'<geometry><box><size>{f(x1 - x0, y1 - y0, z1 - z0)}</size></box></geometry>'
    c = f(*COLORS[color]) + ' 1'
    return (f'        <collision name="{name}_c"><pose>{pose} 0 0 0</pose>{box}</collision>\n'
            f'        <visual name="{name}"><pose>{pose} 0 0 0</pose>{box}<material><ambient>{c}</ambient><diffuse>{c}</diffuse></material></visual>\n')


def boxes_of(thing):
    """[(name, x0, y0, z0, x1, y1, z1)] around the middle of one piece of furniture"""
    hx, hy = (v / 2 for v in thing['size'])
    z0, z1 = thing['z']
    out = [('top', -hx, -hy, z0, hx, hy, z1)]
    if thing['kind'] in ('table', 'chair'):
        for i, (sx, sy) in enumerate([(-1, -1), (-1, 1), (1, -1), (1, 1)]):
            x, y = sx * (hx - LEG / 2), sy * (hy - LEG / 2)
            out.append((f'leg{i}', x - LEG / 2, y - LEG / 2, 0, x + LEG / 2, y + LEG / 2, z0))
    elif thing['kind'] == 'desk':       # a board at both ends instead of legs
        for i, x in enumerate((-hx, hx - LEG)):
            out.append((f'side{i}', x, -hy, 0, x + LEG, hy, z0))
    elif thing['kind'] != 'box':
        raise ValueError(f"unknown kind {thing['kind']}")
    return out


def model(name, x, y, parts):
    return (f'    <model name="{name}">\n      <static>true</static>\n      <pose>{f(x, y)} 0 0 0 0</pose>\n      <link name="link">\n'
            + ''.join(parts) + '      </link>\n    </model>\n')


def world(b, extra=''):
    x0, y0, x1, y1 = b['floor']
    plane = f'<geometry><plane><normal>0 0 1</normal><size>{f(x1 - x0, y1 - y0)}</size></plane></geometry>'
    c = f(*COLORS['floor']) + ' 1'
    out = [HEAD.format(world=b['world']),
           f'    <model name="floor">\n      <static>true</static>\n      <pose>{f((x0 + x1) / 2, (y0 + y1) / 2)} 0 0 0 0</pose>\n'
           f'      <link name="link">\n        <collision name="floor_c">{plane}</collision>\n        <visual name="floor">{plane}'
           f'<material><ambient>{c}</ambient><diffuse>{c}</diffuse></material></visual>\n      </link>\n    </model>\n',
           model('walls', 0, 0, [part(f'wall{i}', w[0], w[1], 0, w[2], w[3], b['wall_height'], 'wall') for i, w in enumerate(b['walls'])])]
    out += [model(name, *t['at'], [part(*p, t['color']) for p in boxes_of(t)]) for name, t in b['things'].items()]
    x, y, yaw = b['start']
    out.append(extra)
    out.append(f'    <include>\n      <uri>model://{b["robot"]}</uri>\n      <name>vehicle_blue</name>\n'
               f'      <pose>{f(x, y)} 0 0 0 {yaw}</pose>\n    </include>\n  </world>\n</sdf>\n')
    return ''.join(out)


def scene(folder):
    extra = folder / 'extra.sdf'
    return world(yaml.safe_load((folder / 'building.yaml').read_text()), extra.read_text() if extra.exists() else '')


def main():
    site = HERE / 'sites' / sys.argv[1]
    (site / 'world.sdf').write_text(scene(site))
    print(f'wrote {site}/world.sdf')


if __name__ == '__main__':
    main()
