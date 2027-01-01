"""The first drive watches itself: a jump of the position and a vehicle that gets nowhere end it."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
pytest.importorskip('tf2_ros')
from drive_for_map import STUCK, Watch  # noqa: E402


def test_a_normal_drive_is_no_problem():
    w = Watch()
    assert not any(w.look(k * 0.05, k * 0.0175, 0.0, 0.0) for k in range(2000))                  # 0.35 m/s
    assert not any(w.look(100 + k * 0.05, 35.0, 0.0, k * 0.04 - 3.14) for k in range(157))       # turning on the spot


def test_a_jump_means_the_map_is_wrong():
    w = Watch()
    w.look(0.0, -2.18, 0.41, 1.5)
    assert 'jumped by 1.5 m' in w.look(0.05, -3.03, 1.69, 1.6)        # the restaurant's kitchen, 2027-01-02


def test_a_flickering_position_does_not_hide_that_it_is_stuck():
    w = Watch()
    seen = [w.look(k * 0.05, -1.90 - 0.1 * (k % 2), 0.31, 0.33 + 0.037 * (k % 2)) for k in range(int(STUCK / 0.05) + 3)]
    assert seen[0] is None and 'stuck' in seen[-1]
