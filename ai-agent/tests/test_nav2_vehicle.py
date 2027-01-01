"""The Nav2 backend without Gazebo: made-up maps and a stand-in for Nav2. Skipped when ROS 2 is not sourced."""
import math
import threading
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

pytest.importorskip("rclpy")
nav2 = pytest.importorskip("robot_agent.nav2_vehicle")
from robot_agent.vehicle_tools import (BLOCKED_ON_THE_WAY, DEFAULT_PLACES, NO_PATH,  # noqa: E402
                                       STOPPED_ON_THE_WAY, TOOK_TOO_LONG)

SHELF = next(p for p in DEFAULT_PLACES if p.id == "shelf")


def grid(a, x=0.0, y=0.0, res=0.05):
    return NS(data=np.asarray(a).ravel().tolist(), info=NS(height=len(a), width=len(a[0]), resolution=res,
                                                           origin=NS(position=NS(x=x, y=y))))


def test_keepout_areas_must_be_in_the_cost_map():
    mask = np.zeros((20, 30), int)
    mask[5:9, 10:16] = 100                                   # 24 forbidden squares
    cost = np.zeros((20, 30), int)
    assert nav2.keepout_missing(grid(mask), grid(cost)) == 24
    cost[5:9, 10:16] = 100
    assert nav2.keepout_missing(grid(mask), grid(cost)) == 0
    cost[6, 12] = 0
    assert nav2.keepout_missing(grid(mask), grid(cost)) == 1


def test_the_two_maps_may_start_at_different_corners():
    mask, cost = np.zeros((20, 30), int), np.zeros((40, 40), int)
    mask[5:9, 10:16] = 100
    cost[5 + 4:9 + 4, 10 + 6:16 + 6] = 100                   # the cost map starts 6 squares west, 4 south
    assert nav2.keepout_missing(grid(mask), grid(cost, x=-0.3, y=-0.2)) == 0
    assert nav2.keepout_missing(grid(mask), grid(cost)) > 0


def test_a_mask_that_misses_the_cost_map_completely_is_not_in_force():
    mask = np.zeros((20, 30), int)
    mask[5:9, 10:16] = 100
    assert nav2.keepout_missing(grid(mask), grid(np.zeros((5, 5), int), x=50.0)) == 24


@pytest.mark.parametrize("state, problem", [(nav2.State.PRIMARY_STATE_ACTIVE, None), (nav2.State.PRIMARY_STATE_INACTIVE, "啟動"),
                                            (nav2.State.TRANSITION_STATE_ACTIVATING, "啟動")])
def test_ready_only_when_the_navigation_is_switched_on(state, problem):
    v = nav2.Nav2Vehicle.__new__(nav2.Nav2Vehicle)
    mask = np.zeros((20, 30), int)
    mask[5:9, 10:16] = 100
    v._grids = {nav2.KEEPOUT: grid(mask), nav2.COSTMAP: grid(mask)}
    v._nav, v._position = NS(wait_for_server=lambda timeout_sec: True), lambda: (0.0, 0.0, 0.0)
    v._state = NS(wait_for_service=lambda timeout_sec: True, call_async=lambda request: Future(NS(current_state=NS(id=state))))
    said = v._not_ready()
    assert said is None if problem is None else problem in said


class Future:
    def __init__(self, value=None, ready=True):
        self.value, self.ready = value, ready

    def done(self):
        return self.ready

    def result(self):
        return self.value

    def add_done_callback(self, f):
        pass


def vehicle(result=None, moved=0.0):
    """A Nav2Vehicle whose Nav2 answers with this status (None: it drives and never arrives)."""
    v = nav2.Nav2Vehicle.__new__(nav2.Nav2Vehicle)
    v.places, v.moving_to, v.trips, v.stops, v.on_progress = {p.id: p for p in DEFAULT_PLACES}, None, [], 0, None
    v._stop, v.zeros, v.cancelled, v.halted = threading.Event(), 0, 0, False
    where = iter([(0.0, 0.0, 0.0)])
    v.pose = lambda: next(where, (moved, 0.0, 0.0))
    v._now = time.time
    v._goal = lambda place: place

    def cancel():
        v.cancelled += 1
        return Future()

    def zero():
        v.zeros += 1
    v._zero = zero
    done = Future(NS(status=result), ready=result is not None)
    v._nav = NS(send_goal_async=lambda goal, feedback_callback: Future(
        NS(accepted=True, get_result_async=lambda: done, cancel_goal_async=cancel)))
    return v


@pytest.mark.parametrize("status, moved, want", [
    (nav2.GoalStatus.STATUS_SUCCEEDED, 3.0, (True, "ok")),
    (nav2.GoalStatus.STATUS_ABORTED, 0.0, (False, NO_PATH)),
    (nav2.GoalStatus.STATUS_ABORTED, 2.0, (False, BLOCKED_ON_THE_WAY)),
])
def test_how_a_drive_ended(status, moved, want):
    v = vehicle(status, moved)
    assert v.drive(SHELF) == want
    assert v.trips == (["shelf"] if want[0] else []) and v.moving_to is None


def test_stop_ends_the_drive_and_the_speed_at_once():
    v = vehicle()
    threading.Timer(0.2, v.stop).start()
    start = time.time()
    assert v.drive(SHELF) == (False, STOPPED_ON_THE_WAY)
    assert time.time() - start < 1.0 and v.cancelled == 1 and v.zeros >= 1 and v.moving_to is None


def test_after_the_user_said_stop_no_drive_starts_until_the_next_command():
    # until 2026-12-31 drive() forgot a stop that came between two drives of one command
    v = vehicle(nav2.GoalStatus.STATUS_SUCCEEDED, 3.0)
    v.halt()
    assert v.drive(SHELF) == (False, STOPPED_ON_THE_WAY) and v.trips == [] and v.zeros == 1
    v.resume()
    assert v.drive(SHELF) == (True, "ok")


def test_a_drive_that_takes_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(nav2, "DRIVE_LIMIT", 0.2)
    v = vehicle()
    assert v.drive(SHELF) == (False, TOOK_TOO_LONG) and v.cancelled == 1 and v.zeros == 1


def test_ctrl_c_while_driving_stops_the_vehicle():
    v = vehicle()
    calls = iter([False, KeyboardInterrupt()])

    def wait(future, seconds):
        if future.done():
            return True
        x = next(calls)
        if isinstance(x, BaseException):
            raise x
        return x
    v._wait = wait
    with pytest.raises(KeyboardInterrupt):
        v.drive(SHELF)
    assert v.cancelled == 1 and v.zeros == 1 and v.moving_to is None


def test_the_goal_is_the_parking_spot_with_its_heading():
    v = nav2.Nav2Vehicle.__new__(nav2.Nav2Vehicle)
    v.node = NS(get_clock=lambda: NS(now=lambda: NS(to_msg=lambda: nav2.PoseStamped().header.stamp)))
    p = v._goal(SHELF).pose
    yaw = 2 * math.atan2(p.pose.orientation.z, p.pose.orientation.w)
    assert (p.pose.position.x, p.pose.position.y) == (SHELF.x, SHELF.y) and math.cos(yaw - SHELF.yaw) > 0.9999
    assert p.header.frame_id == "map"
