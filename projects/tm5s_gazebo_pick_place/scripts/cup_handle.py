#!/usr/bin/env python3
"""Which way does the cup handle point? Classical computer vision on the YOLO cup box.

  python3 cup_handle.py FRAMES_DIR [--debug OUT_DIR]
FRAMES_DIR holds frame_XX.png and labels.json from vlm_dataset.py (labels need
'boxes'). Prints the accuracy against the 'handle' labels.

Method (no learning):
1. Inside the cup box, keep the pale low-saturation pixels (the white cup) that
   are connected to the box centre; the brown table drops out.
2. Body edges come from the bottom rows, where the handle never reaches.
3. Pixels sticking out past those edges in the upper and middle rows are the
   handle seen from the side -> image left / image right.
4. Otherwise the handle faces the camera or away from it: a handle in front
   shows as a vertical strip with strong left/right edges in the middle of the
   body; a handle behind the cup is hidden, so the body face is smooth.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

SIDE_MIN_PX = 12      # protruding pixels needed to call image left / right
FRONT_MIN_EDGES = 0.06  # share of body-face pixels with a strong vertical edge
WALL_V = 191           # grey level of the back wall in the table camera


def cup_mask(crop):
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    pale = (hsv[..., 1] < 60) & (hsv[..., 2] > 110)
    # the back wall is a flat grey (value 191) that touches the top of the
    # crop when the cup stands near the far table edge: drop it
    flat = ((np.abs(hsv[..., 2].astype(int) - WALL_V) <= 2) & (hsv[..., 1] < 8)).astype(np.uint8)
    _, wl = cv2.connectedComponents(flat)
    wall = np.isin(wl, [v for v in np.unique(wl[0]) if v > 0])
    pale = (pale & ~wall).astype(np.uint8)
    n, lab = cv2.connectedComponents(pale)
    h, w = pale.shape
    centre = lab[h // 2, w // 2]
    if centre == 0:  # centre fell on a dark seam; take the biggest pale blob
        counts = np.bincount(lab.ravel())[1:]
        centre = 1 + int(np.argmax(counts)) if len(counts) else 0
    body = (lab == centre) & (centre > 0)
    # the handle is often split from the body by a thin shaded seam: add the
    # pale blobs that come within a few pixels of the body
    near = cv2.dilate(body.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    keep = set(np.unique(lab[near & (lab > 0)]))
    mask = np.isin(lab, list(keep)).astype(np.uint8)
    # thin horizontal strips (the lit front edge of the table, 2-3 px tall)
    # are not part of the cup: a vertical opening removes them
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 1), np.uint8)) > 0


def classify(frame, box, debug=None):
    """Return ('朝向相機'|'背對相機'|'畫面左邊'|'畫面右邊', details).

    details['body_u'] is the image column of the cup axis (rim centre), which
    unlike the box centre is not pulled sideways by a handle.
    """
    x1, y1, x2, y2 = (int(round(v)) for v in box)
    x1, y1 = max(x1 - 4, 0), max(y1 - 4, 0)
    x2, y2 = min(x2 + 4, frame.shape[1]), min(y2 + 4, frame.shape[0])
    crop = frame[y1:y2, x1:x2]
    m = cup_mask(crop)
    rows = np.where(m.any(axis=1))[0]
    top, bot = rows[0], rows[-1]
    hgt = bot - top + 1

    # seen from above, the cylinder is widest at its top rim and narrows
    # downward, so the rim's widest row bounds the body; the handle hangs
    # below the rim and sticks out past it
    width = []
    for r in range(top, top + int(0.45 * hgt)):
        c = np.where(m[r])[0]
        width.append((c[-1] - c[0] + 1, c[0], c[-1]) if len(c) else (0, 0, 0))
    # the rim ellipse widens row by row down to its middle, then the width
    # levels off; take the first level row, before any handle shows up
    i = next((k for k in range(2, len(width) - 2) if width[k + 2][0] - width[k][0] <= 1),
             len(width) - 1)
    rim_row = top + i
    _, bl, br = width[i]
    band = m[max(rim_row + 2, top + int(0.20 * hgt)): top + int(0.85 * hgt)]
    cols = np.arange(m.shape[1])
    left_px = int(band[:, cols < bl - 2].sum())
    right_px = int(band[:, cols > br + 2].sum())
    # rim centre column in the full image: the cup axis without the handle
    info = {'left_px': left_px, 'right_px': right_px, 'body_u': round(x1 + (bl + br) / 2, 1)}
    if max(left_px, right_px) >= SIDE_MIN_PX:
        ans = '畫面左邊' if left_px > right_px else '畫面右邊'
    else:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
        gx = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3))
        w = br - bl
        r0, r1 = top + int(0.35 * hgt), top + int(0.80 * hgt)
        c0, c1 = int(bl + 0.2 * w), int(br - 0.2 * w) + 1
        face = m[r0:r1, c0:c1]
        strong = (gx[r0:r1, c0:c1] > 40) & face
        share = float(strong.sum()) / max(int(face.sum()), 1)
        info['edge_share'] = round(share, 3)
        ans = '朝向相機' if share >= FRONT_MIN_EDGES else '背對相機'
    if debug is not None:
        vis = crop.copy()
        vis[m] = (0.5 * vis[m] + [0, 90, 0]).astype(np.uint8)
        cv2.line(vis, (int(bl), 0), (int(bl), vis.shape[0]), (255, 0, 0), 1)
        cv2.line(vis, (int(br), 0), (int(br), vis.shape[0]), (255, 0, 0), 1)
        cv2.imwrite(str(debug), cv2.resize(vis, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST))
    return ans, info


def main():
    p = argparse.ArgumentParser()
    p.add_argument('frames')
    p.add_argument('--debug')
    p.add_argument('--out')
    a = p.parse_args()
    d = Path(a.frames)
    labels = json.loads((d / 'labels.json').read_text())
    if a.debug:
        Path(a.debug).mkdir(parents=True, exist_ok=True)
    ok, rows = 0, []
    for lab in labels:
        frame = cv2.imread(str(d / lab['image']))
        dbg = Path(a.debug) / lab['image'] if a.debug else None
        ans, info = classify(frame, lab['boxes']['cup'], dbg)
        hit = ans == lab['handle']
        ok += hit
        rows.append({'image': lab['image'], 'answer': ans, 'truth': lab['handle'], 'ok': hit, **info})
        print(json.dumps(rows[-1], ensure_ascii=False))
    print(f'handle direction: {ok}/{len(labels)}')
    if a.out:
        Path(a.out).write_text(json.dumps({'correct': f'{ok}/{len(labels)}', 'rows': rows},
                                          ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
