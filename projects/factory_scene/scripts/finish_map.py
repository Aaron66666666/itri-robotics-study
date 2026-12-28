#!/usr/bin/env python3
"""Turn the fine map slam_toolbox saved into the one Nav2 uses, and check that no wall is missing.

  finish_map.py RAW.yaml OUT_PREFIX       writes OUT_PREFIX.pgm and .yaml; exit code 0 = all walls there

slam_toolbox rounds its picture to whole squares and cuts off up to half a square at the edge, and with
5 cm squares that was the wall itself in 3 of 4 maps (2026-12-27). So it draws in 2.5 cm squares, where the
wall is thicker than what gets cut; here 2 x 2 squares become one of 5 cm, black if any of the four is black,
and a border of "unknown" is added around the picture.
"""
import sys
from pathlib import Path

import numpy as np
import yaml

FACTOR = 2                            # 2.5 cm -> 5 cm
BORDER = 4                            # squares of 5 cm
BLACK, GREY, WHITE = 0, 205, 254      # wall, unknown, free, as map_saver writes them
NEED = {'north': 0.8, 'south': 0.8, 'east': 0.8, 'west': 0.6}     # part of the side with wall; shelf and door allowed for
EDGE = BORDER + 6                     # squares from the edge in which the wall must be (west: 0.2 m of door frame first)


def load_map(path):
    """(picture as array [row, column], settings); row 0 is the north edge."""
    path = Path(path)
    meta = yaml.safe_load(path.read_text())
    data = (path.parent / meta['image']).read_bytes()
    head, i = [], 0
    while len(head) < 4:        # P5, width, height, 255; lines starting with # are comments
        end = data.index(b'\n', i)
        line = data[i:end]
        head += [] if line.startswith(b'#') else line.split()
        i = end + 1
    w, h = int(head[1]), int(head[2])
    return np.frombuffer(data[i:i + w * h], np.uint8).reshape(h, w), meta


def shrink(img):
    """FACTOR x FACTOR squares into one: black if any is black, else white if any is white. The south-west
    corner, which the map's origin refers to, stays where it is."""
    h, w = img.shape
    img = np.pad(img, ((-h % FACTOR, 0), (0, -w % FACTOR)), constant_values=GREY)
    blocks = img.reshape(img.shape[0] // FACTOR, FACTOR, img.shape[1] // FACTOR, FACTOR)
    black, white = (blocks < 100).any((1, 3)), (blocks > 230).any((1, 3))
    return np.where(black, BLACK, np.where(white, WHITE, GREY)).astype(np.uint8)


def wall_cover(img):
    """{side: part of it that shows a wall}, the border not counted"""
    dark = img[BORDER:-BORDER, BORDER:-BORDER] < 100
    n = EDGE - BORDER
    return {'north': dark[:n].any(0).mean(), 'south': dark[-n:].any(0).mean(),
            'west': dark[:, :n].any(1).mean(), 'east': dark[:, -n:].any(1).mean()}


def main():
    raw, meta = load_map(sys.argv[1])
    out = Path(sys.argv[2])
    img = np.pad(shrink(raw), BORDER, constant_values=GREY)
    res = round(meta['resolution'] * FACTOR, 4)
    x, y = (round(v - BORDER * res, 3) for v in meta['origin'][:2])
    out.with_suffix('.pgm').write_bytes(b'P5\n%d %d\n255\n' % (img.shape[1], img.shape[0]) + img.tobytes())
    out.with_suffix('.yaml').write_text(f'image: {out.name}.pgm\nmode: trinary\nresolution: {res}\norigin: [{x}, {y}, 0]\n'
                                        'negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')
    cover = wall_cover(img)
    print('walls found: ' + ', '.join(f'{k} {v:.0%}' for k, v in cover.items()))
    sys.exit(any(cover[k] < NEED[k] for k in NEED))


if __name__ == '__main__':
    main()
