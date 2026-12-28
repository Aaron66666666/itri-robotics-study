#!/usr/bin/env python3
"""Draw the keep-out map: everything in the scene the vehicle must not enter but its lidar cannot see.

  make_keepout.py [WORLD.sdf] [OUT_PREFIX]      (default: worlds/factory.sdf -> maps/keepout.{pgm,yaml})

The lidar scans one flat plane 0.9 m above the floor. A model whose boxes all end below that plane
(table 0.75 m, charger 0.6 m) is invisible, so SLAM never puts it on the map and Nav2 would plan a
path straight through it. This script reads the scene and marks such models as forbidden (black).
Run it again whenever something in the scene moves.
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
LIDAR_Z = 0.9          # m above the floor
MARGIN = 0.10          # m added on every side
RES = 0.05             # m per pixel, the same as the SLAM map
X0, Y0, X1, Y1 = -8.5, -6.5, 8.5, 6.5     # area covered (the room is x -8..8, y -6..6)
# Not an object, but the vehicle must stay in the room: a strip across the open door.
EXTRA = {'door line': (-8.2, -1.3, -7.8, 1.3)}


def numbers(text, n):
    values = [float(v) for v in (text or '').split()]
    return values + [0.0] * (n - len(values))


def boxes(model):
    """(x min, y min, z min, x max, y max, z max) of every collision box, in the world frame."""
    mx, my, mz, *turn = numbers(model.findtext('pose'), 6)
    if any(turn):
        raise ValueError(f"{model.get('name')}: turned models are not supported")
    for c in model.iter('collision'):
        size = c.findtext('geometry/box/size')
        if size is None:
            continue
        x, y, z, *turn = numbers(c.findtext('pose'), 6)
        if any(turn):
            raise ValueError(f"{model.get('name')}/{c.get('name')}: turned boxes are not supported")
        sx, sy, sz = numbers(size, 3)
        yield (mx + x - sx / 2, my + y - sy / 2, mz + z - sz / 2, mx + x + sx / 2, my + y + sy / 2, mz + z + sz / 2)


def hidden_models(world_file):
    """{model name: (x min, y min, x max, y max)} of the static models the lidar plane passes over."""
    out = {}
    for model in ET.parse(world_file).getroot().iter('model'):
        parts = list(boxes(model)) if model.findtext('static') == 'true' else []
        if parts and not any(b[2] <= LIDAR_Z <= b[5] for b in parts):
            out[model.get('name')] = (min(b[0] for b in parts), min(b[1] for b in parts),
                                      max(b[3] for b in parts), max(b[4] for b in parts))
    return out


def draw(areas):
    """White image (free) with every area, grown by MARGIN, in black. Row 0 is the north edge."""
    img = np.full((round((Y1 - Y0) / RES), round((X1 - X0) / RES)), 254, np.uint8)
    for x0, y0, x1, y1 in areas:
        c0, c1 = round((x0 - MARGIN - X0) / RES), round((x1 + MARGIN - X0) / RES)
        r0, r1 = round((Y1 - y1 - MARGIN) / RES), round((Y1 - y0 + MARGIN) / RES)
        img[max(r0, 0):r1, max(c0, 0):c1] = 0
    return img


def main():
    world = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'worlds/factory.sdf'
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / 'maps/keepout'
    hidden = hidden_models(world)
    for name, a in {**hidden, **EXTRA}.items():
        print(f'{name:12s} x {a[0]:6.2f} .. {a[2]:6.2f}   y {a[1]:6.2f} .. {a[3]:6.2f}')
    img = draw([*hidden.values(), *EXTRA.values()])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix('.pgm').write_bytes(b'P5\n%d %d\n255\n' % (img.shape[1], img.shape[0]) + img.tobytes())
    out.with_suffix('.yaml').write_text(
        f'image: {out.name}.pgm\nmode: trinary\nresolution: {RES}\norigin: [{X0}, {Y0}, 0]\n'
        'negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')
    print(f'wrote {out}.pgm and .yaml')


if __name__ == '__main__':
    main()
