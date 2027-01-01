"""How long until something stands still, from positions that are made up."""
import sys
from pathlib import Path

import pytest

pytest.importorskip('gz.transport13')
pytest.importorskip('moveit_msgs')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from stop import last_moved  # noqa: E402


def drive(until, again=None):
    """0.35 m/s, looked at 50 times a second for 10 s from t = 5 on; stands from `until` on; moves a little at `again`"""
    rows, x = [], 0.0
    for k in range(500):
        t = 5 + k / 50
        x += 0.35 / 50 if t < until or (again and again <= t < again + 0.1) else 0.0
        rows.append((t, [x, 1.0]))
    return rows


@pytest.mark.parametrize('until, seconds', [(6.3, 0.3), (6.0, 0.0), (7.5, 1.5)])
def test_until_it_stands_still(until, seconds):
    assert last_moved(drive(until), 6.0, 0.002) == pytest.approx(seconds, abs=0.05)


def test_moving_again_later_counts():
    assert last_moved(drive(6.3, again=12.0), 6.0, 0.002) == pytest.approx(6.1, abs=0.05)
