#!/usr/bin/env python3
"""Can the vehicle work at this site? Checked from its data alone, before anything drives.

  check_site.py SITE

It uses only what there is at a real site too: the map, the marked areas, the parking spots and the vehicle's size.
  1. at every parking spot the vehicle has ROOM on all sides, on floor the lidar has seen
  2. from the charger (the map's 0, 0) there is a way to every spot, and the narrowest place on it is wide enough
Exit code 0 = no problem.
"""
import heapq
import math
import sys

import numpy as np
from scipy import ndimage
from site_data import Site, load_map

ROOM = 0.25        # m around a parked vehicle: the largest parking error allowed (docs/plan_factory.md)
SPARE = 0.10       # m on each side in the narrowest place


def clearance_map(site):
    """Distance (m) from every square to the nearest one that is a wall, unknown or marked; and the map's settings"""
    img, meta = load_map(site.map)
    mask, _ = load_map(site.keepout_map)
    free = (img > 230) & (mask > 100)
    # the distance goes to the middle of the next square: half a square less is the edge of it
    return np.maximum(ndimage.distance_transform_edt(free) * meta['resolution'] - meta['resolution'] / 2, 0), meta


def square(x, y, shape, meta):
    r, (x0, y0, _) = meta['resolution'], meta['origin']
    return shape[0] - 1 - math.floor((y - y0) / r), math.floor((x - x0) / r)


def outline_points(site, place, step=0.02):
    """Points along the edge of the vehicle parked at the place"""
    xs, ys = np.arange(site.rear, site.front + step / 2, step), np.arange(-site.half, site.half + step / 2, step)
    edge = [(x, s * site.half) for x in xs for s in (-1, 1)] + [(x, y) for x in (site.rear, site.front) for y in ys]
    c, s = math.cos(place.yaw), math.sin(place.yaw)
    return [(place.x + c * x - s * y, place.y + s * x + c * y) for x, y in edge]


def widest_way(room, start):
    """For every square: the clearance at the tightest point of the best way there from the start"""
    best = np.zeros(room.shape)
    best[start] = room[start]
    todo = [(-best[start], start)]
    while todo:
        d, (r, c) = heapq.heappop(todo)
        if -d < best[r, c]:
            continue
        for q in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1), (r + 1, c + 1), (r + 1, c - 1), (r - 1, c + 1), (r - 1, c - 1)):
            if 0 <= q[0] < room.shape[0] and 0 <= q[1] < room.shape[1]:
                v = min(-d, room[q])
                if v > best[q]:
                    best[q] = v
                    heapq.heappush(todo, (-v, q))
    return best


def check(site):
    room, meta = clearance_map(site)
    way = widest_way(room, square(0.0, 0.0, room.shape, meta))
    bad = 0
    for p in site.places:
        spots = [square(x, y, room.shape, meta) for x, y in outline_points(site, p)]
        on_map = all(0 <= r < room.shape[0] and 0 <= c < room.shape[1] for r, c in spots)
        around = min(room[s] for s in spots) if on_map else 0.0
        narrow = 2 * way[square(p.x, p.y, room.shape, meta)] if on_map else 0.0
        need = 2 * (site.half + SPARE)
        problems = ([] if around >= ROOM else [f'only {around:.2f} m of room around it']) + \
                   ([] if narrow >= need else [f'the way there is {narrow:.2f} m wide, it needs {need:.2f} m' if narrow else 'no way there'])
        bad += bool(problems)
        print(f'{"PROBLEM" if problems else "ok     "} {p.id:12s} room {around:.2f} m, narrowest place on the way {narrow:.2f} m  {"; ".join(problems)}')
    print(f'{site.id}: {len(site.places) - bad} of {len(site.places)} places are usable for a vehicle {2 * site.half:.2f} m wide')
    return int(bad > 0)


if __name__ == '__main__':
    sys.exit(check(Site(sys.argv[1])))
