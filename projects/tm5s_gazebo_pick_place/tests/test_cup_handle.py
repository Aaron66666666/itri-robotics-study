"""cup_handle.classify on drawn cups: brown table, pale cylinder, handle on one side or in front."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cup_handle  # noqa: E402

BROWN = (77, 109, 135)   # BGR of the table
BODY = (200, 200, 200)
RIM = (215, 215, 215)


def draw(handle, wall=False):
    img = np.full((240, 320, 3), BROWN, np.uint8)
    if wall:
        img[:60] = (191, 191, 191)
    cx, top, bottom, r = 160, 70, 170, 30
    cv2.rectangle(img, (cx - r, top), (cx + r, bottom), BODY, -1)
    cv2.ellipse(img, (cx, bottom), (r, 10), 0, 0, 180, BODY, -1)
    cv2.ellipse(img, (cx, top), (r, 10), 0, 0, 360, RIM, -1)
    if handle in ('left', 'right'):
        s = -1 if handle == 'left' else 1
        x0, x1 = cx + s * r, cx + s * (r + 18)
        cv2.rectangle(img, (min(x0, x1), 95), (max(x0, x1), 101), BODY, -1)
        cv2.rectangle(img, (min(x0, x1), 140), (max(x0, x1), 146), BODY, -1)
        xs = x1 - s * 6
        cv2.rectangle(img, (min(xs, x1), 95), (max(xs, x1), 146), BODY, -1)
    elif handle == 'front':
        cv2.rectangle(img, (cx - 4, 95), (cx + 4, 160), (235, 235, 235), -1)
        cv2.line(img, (cx - 5, 95), (cx - 5, 160), (120, 120, 120), 1)
        cv2.line(img, (cx + 5, 95), (cx + 5, 160), (120, 120, 120), 1)
    box = (cx - r - 22, top - 12, cx + r + 22, bottom + 12)
    return img, box


@pytest.mark.parametrize('handle,expected', [('left', '畫面左邊'), ('right', '畫面右邊'),
                                             ('front', '朝向相機'), ('none', '背對相機')])
@pytest.mark.parametrize('wall', [False, True])
def test_classify(handle, expected, wall):
    img, box = draw(handle, wall)
    assert cup_handle.classify(img, box)[0] == expected
