#!/usr/bin/env python3
"""Draw a site as the vehicle knows it: the map, the marked areas, the parking spots and, if given, driven ways.

  draw_site.py SITE OUT.png [EVIDENCE.json ...]       ways come from the files scripts/test_places.sh writes

With the metre grid it is also the picture a person needs to mark keep-out areas in site.yaml.
"""
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Polygon  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from site_data import Site, load_map, to_world  # noqa: E402

INK, SOFT, BLUE, RED = '#191919', '#666666', '#257de0', '#dc3c3d'
FONTS = ['/mnt/c/Windows/Fonts/msjh.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']


def main():
    site, out = Site(sys.argv[1]), sys.argv[2]
    font = next((f for f in FONTS if Path(f).exists()), None)
    if font:
        font_manager.fontManager.addfont(font)
        plt.rcParams['font.family'] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams['axes.unicode_minus'] = False
    img, meta = load_map(site.map)
    r, (x0, y0, _) = meta['resolution'], meta['origin']
    x1, y1 = x0 + img.shape[1] * r, y0 + img.shape[0] * r
    fig, ax = plt.subplots(figsize=(11, 11 * (y1 - y0) / (x1 - x0) + 1.1), dpi=130)
    rgb = np.full((*img.shape, 3), 255, np.uint8)
    rgb[(img >= 100) & (img < 230)] = 232           # never seen
    rgb[img < 100] = 25                             # wall
    ax.imshow(rgb, extent=(x0, x1, y0, y1), interpolation='nearest', zorder=1)
    plt.rcParams['hatch.color'], plt.rcParams['hatch.linewidth'] = RED, 1.0
    for name, area in site.keepout.items():
        ax.add_patch(Polygon(area, closed=True, fc='#fbe3e3', ec=RED, hatch='////', lw=1.2, zorder=2))
        cx, cy = np.mean(area, 0)
        ax.text(cx, cy, name, ha='center', va='center', fontsize=8.5, color=INK, zorder=7,
                bbox={'fc': 'white', 'ec': 'none', 'alpha': 0.8, 'pad': 1})
    drives = [d for f in sys.argv[3:] for d in json.loads(Path(f).read_text())['drives'] if d['drive'] == 'full']
    for d in drives:
        p = np.array(d['path'])
        ax.plot(p[:, 0], p[:, 1], color=BLUE, lw=1.6, alpha=0.5, zorder=3, solid_capstyle='round')
    for p in site.places:
        pts = [to_world(a, b, 0, (p.x, p.y, p.yaw))[:2] for a, b in
               ((site.rear, -site.half), (site.front, -site.half), (site.front, site.half), (site.rear, site.half))]
        ax.add_patch(Polygon(pts, closed=True, fc=(1, 1, 1, 0.8), ec=INK, lw=1.4, zorder=4))
        ax.annotate('', (p.x + 0.55 * math.cos(p.yaw), p.y + 0.55 * math.sin(p.yaw)), (p.x, p.y), zorder=5,
                    arrowprops={'arrowstyle': '-|>', 'color': INK, 'lw': 1.6, 'mutation_scale': 14, 'shrinkA': 0, 'shrinkB': 0})
        below = math.sin(p.yaw) > -0.5
        ax.text(p.x, p.y + (-0.42 if below else 0.42), p.zh[0], ha='center', va='center', fontsize=12.5, color=INK, zorder=8,
                bbox={'fc': 'white', 'ec': 'none', 'alpha': 0.85, 'pad': 1.5})
    shown = [Patch(fc=INK, label='光達掃到的牆和家具'), Patch(fc='#fbe3e3', ec=RED, hatch='////', label='人工標的禁止區'),
             Patch(fc='white', ec=INK, label='停車點，箭頭是車頭')]
    shown += [Line2D([], [], color=BLUE, lw=2, label=f'實際開過的 {len(drives)} 趟')] if drives else []
    fig.legend(handles=shown, loc='lower center', ncol=4, frameon=False, fontsize=11)
    ax.set(xlim=(x0, x1), ylim=(y0, y1), aspect='equal', xlabel='x（公尺）', ylabel='y（公尺）')
    ax.set_xticks(np.arange(math.ceil(x0), x1, 1)), ax.set_yticks(np.arange(math.ceil(y0), y1, 1))
    ax.grid(color='#000000', alpha=0.08, lw=0.8, zorder=1.5)
    ax.set_axisbelow(False)
    ax.xaxis.label.set_color(SOFT), ax.yaxis.label.set_color(SOFT)
    ax.tick_params(colors=SOFT, length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.subplots_adjust(left=0.06, right=0.99, top=0.99, bottom=1.0 / fig.get_figheight())
    fig.savefig(out)
    print(f'wrote {out}')


if __name__ == '__main__':
    main()
