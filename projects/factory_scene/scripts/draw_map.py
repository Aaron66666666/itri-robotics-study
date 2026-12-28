#!/usr/bin/env python3
"""Draw what the vehicle knows: the map, the keep-out areas, the four parking spots and driven paths.

  draw_map.py OUT.png [EVIDENCE.json ...]       paths come from the files scripts/test_places.py writes
"""
import json
import math
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
from matplotlib import font_manager  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Polygon  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parents[1] / 'ai-agent')]
from finish_map import load_map  # noqa: E402
from robot_agent.vehicle_tools import load_places  # noqa: E402

INK, SOFT, BLUE, RED = '#191919', '#666666', '#257de0', '#dc3c3d'
# the real outline seen from above: body and the two big wheels (base_link is the origin)
BODY = [(-1.711, -0.5), (0.301, -0.5), (0.301, 0.5), (-1.711, 0.5)]
WHEELS = [[(-0.3, s * 0.5), (0.3, s * 0.5), (0.3, s * 0.925), (-0.3, s * 0.925)] for s in (-1, 1)]
LABEL_AT = {'workbench': (0.75, -1.35), 'shelf': (0.75, -1.35), 'door': (-0.75, -1.4), 'charger': (-0.75, 1.2)}
FONTS = ['/mnt/c/Windows/Fonts/msjh.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']


def extent(img, meta):
    x, y = meta['origin'][:2]
    return x, x + img.shape[1] * meta['resolution'], y, y + img.shape[0] * meta['resolution']


def outline(points, x, y, yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return [(x + c * a - s * b, y + s * a + c * b) for a, b in points]


def main():
    font = next((f for f in FONTS if Path(f).exists()), None)
    if font:
        font_manager.fontManager.addfont(font)
        plt.rcParams['font.family'] = font_manager.FontProperties(fname=font).get_name()
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax = plt.subplots(figsize=(11, 8.4), dpi=130)

    img, meta = load_map(HERE / 'maps/factory.yaml')
    rgb = np.full((*img.shape, 3), 255, np.uint8)
    rgb[(img >= 100) & (img < 230)] = 232           # never seen
    rgb[img < 100] = 25                             # wall
    ax.imshow(rgb, extent=extent(img, meta), interpolation='nearest', zorder=1)

    mask, meta = load_map(HERE / 'maps/keepout.yaml')
    x0, x1, y0, y1 = extent(mask, meta)
    n = meta['resolution']
    xs, ys = np.arange(x0 + n / 2, x1, n)[:mask.shape[1]], np.arange(y1 - n / 2, y0, -n)[:mask.shape[0]]
    dark = (mask < 100).astype(float)
    plt.rcParams['hatch.color'], plt.rcParams['hatch.linewidth'] = RED, 1.0
    ax.contourf(xs, ys, dark, levels=[0.5, 1.5], colors=['#fbe3e3'], hatches=['////'], zorder=2)
    ax.contour(xs, ys, dark, levels=[0.5], colors=[RED], linewidths=1.2, zorder=2)

    drives = [d for f in sys.argv[2:] for d in json.loads(Path(f).read_text())['drives'] if d['drive'] == 'full' and 'path' in d]
    for d in drives:
        p = np.array(d['path'])
        ax.plot(p[:, 0], p[:, 1], color=BLUE, lw=2, alpha=0.6, zorder=3, solid_capstyle='round')
        for k in (len(p) // 3, 2 * len(p) // 3):
            ax.annotate('', p[k + 1, :2], p[k, :2], zorder=3,
                        arrowprops={'arrowstyle': '-|>', 'color': BLUE, 'lw': 0, 'mutation_scale': 16})

    for p in load_places(HERE.parents[1] / 'ai-agent/robot_agent/places.json'):
        for part in (BODY, *WHEELS):
            ax.add_patch(Polygon(outline(part, p.x, p.y, p.yaw), closed=True, fc=(1, 1, 1, 0.75), ec=INK, lw=1.4, zorder=4))
        ax.plot(p.x, p.y, 'o', ms=8, color=INK, mec='white', mew=1.5, zorder=6)
        ax.annotate('', (p.x + 1.0 * math.cos(p.yaw), p.y + 1.0 * math.sin(p.yaw)), (p.x, p.y), zorder=5,
                    arrowprops={'arrowstyle': '-|>', 'color': INK, 'lw': 1.6, 'mutation_scale': 16, 'shrinkA': 0, 'shrinkB': 0})
        dx, dy = LABEL_AT.get(p.id, (0, -1.35))
        ax.text(p.x + dx, p.y + dy, f'{p.zh[0]}  ({p.x:g}, {p.y:g})', ha='center', va='center', fontsize=12, color=INK,
                zorder=7, bbox={'fc': 'white', 'ec': 'none', 'alpha': 0.85, 'pad': 2})

    for text, xy in (('桌子（光達看不到）', (5.0, 4.75)), ('充電座（光達看不到）', (4.0, -5.05)), ('門口：不准開出去', (-6.55, 1.15)),
                     ('貨架', (-3.0, 5.52))):
        ax.text(*xy, text, ha='center', va='center', fontsize=10.5, color=SOFT, zorder=7,
                bbox={'fc': 'white', 'ec': 'none', 'alpha': 0.8, 'pad': 1.5})
    shown = [Patch(fc=INK, label='牆和貨架（光達掃到的）'), Patch(fc='#fbe3e3', ec=RED, hatch='////', label='禁區（程式另外標的）'),
             Line2D([], [], marker='o', color=INK, mec='white', ms=9, lw=1.6, label='停車點和車頭方向')]
    shown += [Line2D([], [], color=BLUE, lw=2, label=f'實際開過的 {len(drives)} 趟')] if drives else []
    fig.legend(handles=shown, loc='lower center', ncol=4, frameon=False, fontsize=11)
    ax.set(xlim=(-8.35, 8.15), ylim=(-6.25, 6.2), aspect='equal', xlabel='x（公尺，往東）', ylabel='y（公尺，往北）')
    ax.xaxis.label.set_color(SOFT), ax.yaxis.label.set_color(SOFT)
    ax.tick_params(colors=SOFT, length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.subplots_adjust(left=0.06, right=0.99, top=0.99, bottom=0.12)
    fig.savefig(sys.argv[1])


if __name__ == '__main__':
    main()
