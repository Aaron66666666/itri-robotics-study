#!/usr/bin/env python3
"""Write the two maps of a site that Nav2 loads, then check that the vehicle can work with them.

  make_maps.py SITE RAW.yaml      after the mapping drive: RAW is what slam_toolbox saved (2.5 cm squares)
  make_maps.py SITE               only the keep-out areas again, after a change in site.yaml

maps/map.pgm      walls and furniture as the lidar saw them, 5 cm squares
maps/keepout.pgm  the areas a person marked in site.yaml, black; the same size and place as the map
Exit code 0 = the check found no problem.
"""
import sys

import numpy as np
from check_site import check
from finish_map import BLACK, BORDER, FACTOR, GREY, WHITE, shrink
from site_data import Site, cells, inside, load_map, write_map


def keepout_picture(site, img, meta):
    """White with every area in black: squares whose middle lies in the area or within half a square of it"""
    x, y = cells(img, meta)
    h = meta['resolution'] / 2
    out = np.full(img.shape, WHITE, np.uint8)
    for polygon in site.keepout.values():
        for dx, dy in ((0, 0), (-h, -h), (-h, h), (h, -h), (h, h)):
            out[inside(x + dx, y + dy, polygon)] = BLACK
    return out


def main():
    site = Site(sys.argv[1])
    if len(sys.argv) > 2:
        raw, meta = load_map(sys.argv[2])
        img = np.pad(shrink(raw), BORDER, constant_values=GREY)
        res = round(meta['resolution'] * FACTOR, 4)
        write_map(site.map, img, res, [round(v - BORDER * res, 3) for v in meta['origin'][:2]])
    img, meta = load_map(site.map)
    write_map(site.keepout_map, keepout_picture(site, img, meta), meta['resolution'], meta['origin'][:2])
    print(f'wrote {site.map.parent}: map and keepout, {img.shape[1]} x {img.shape[0]} squares')
    sys.exit(check(site))


if __name__ == '__main__':
    main()
