#!/usr/bin/env python3
"""Table-camera frames with known answers, for testing a vision-language model.

  vlm_dataset.py OUT_DIR [N] [--seed S] [--jitter RAD]
(start_vision.sh first; ROS system Python)
For each of N seeded scenes: cup and bottle at random reachable spots, the cup
turned so its handle points toward / away from the camera or to the image
left / right (plus a random extra turn of up to +-RAD); saves frame_XX.png and
labels.json with the answers: count, bottle cap colour, whether the cup is
left or right of the bottle in the image (YOLO boxes), the handle direction,
and the YOLO boxes.
Seed 7 without jitter is the development set; seed 11 with jitter 0.3 is the
held-out test set (docs/three_agents_results.md).

The camera looks along -x, so the image right is world +y; the handle is at
the cup's local +x (yaw 0 = facing the camera, see make_vision_world.py).
"""
import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).parent))
import scene_tools as st  # noqa: E402
from detect_objects import detect, grab_frame  # noqa: E402

HANDLE = {0.0: '朝向相機', math.pi: '背對相機', math.pi / 2: '畫面右邊', -math.pi / 2: '畫面左邊'}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('out')
    p.add_argument('n', nargs='?', type=int, default=20)
    p.add_argument('--seed', type=int, default=7)
    p.add_argument('--jitter', type=float, default=0.0)
    a = p.parse_args()
    out, n = Path(a.out), a.n
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    labels = []
    for i in range(n):
        cup, bottle = st.random_placement(rng)
        yaw = rng.choice(list(HANDLE))
        turn = rng.uniform(-a.jitter, a.jitter) if a.jitter else 0.0
        st.set_pose('cup', cup[0], cup[1], yaw=yaw + turn)
        st.set_pose('bottle', bottle[0], bottle[1])
        time.sleep(2.0)
        frame = grab_frame()
        dets = {d['class']: d for d in detect(frame)}
        if not {'cup', 'bottle'} <= set(dets):
            print(f'frame {i}: YOLO did not see both objects, skipped', flush=True)
            continue
        cu = (dets['cup']['box'][0] + dets['cup']['box'][2]) / 2
        bu = (dets['bottle']['box'][0] + dets['bottle']['box'][2]) / 2
        name = f'frame_{i:02d}.png'
        cv2.imwrite(str(out / name), frame)
        labels.append({'image': name, 'cup': cup, 'bottle': bottle, 'cup_yaw': round(yaw + turn, 3),
                       'count': 2, 'cap_color': '紅', 'body_color': '綠',
                       'cup_side': '左邊' if cu < bu else '右邊', 'handle': HANDLE[yaw],
                       'boxes': {k: [round(v, 1) for v in dets[k]['box']] for k in ('cup', 'bottle')}})
        print(json.dumps(labels[-1], ensure_ascii=False), flush=True)
    (out / 'labels.json').write_text(json.dumps(labels, ensure_ascii=False, indent=1))
    print(f'{len(labels)} frames -> {out}')


if __name__ == '__main__':
    main()
