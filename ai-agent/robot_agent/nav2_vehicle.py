"""The real (simulated) vehicle behind the vehicle tools: Nav2 driving in the Gazebo factory.

Same interface as FakeVehicle (places, pose, drive, stop, moving_to), so VehicleSession, the policy
and the model do not know which of the two they are talking to. Needs a sourced ROS 2 and the scene
running: projects/factory_scene/launch/factory.launch.py.

The model only ever picks a place. Path, speed and collision checks are Nav2's; stop() and the time
limit are plain code here.
"""

from __future__ import annotations

import math
import threading
import time

import numpy as np
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped, Twist
from lifecycle_msgs.msg import State
from lifecycle_msgs.srv import GetState
from nav_msgs.msg import OccupancyGrid
from nav2_msgs.action import NavigateToPose
import rclpy
from rclpy.action import ActionClient
from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.signals import SignalHandlerOptions
from tf2_ros import Buffer, TransformException, TransformListener

from .vehicle_tools import (BLOCKED_ON_THE_WAY, DEFAULT_PLACES, NO_PATH, Place, STOPPED_ON_THE_WAY,
                            TOOK_TOO_LONG)

MAP, BASE = "map", "vehicle_blue/base_link"       # base_link = the middle of the two big wheels
CMD = "/model/vehicle_blue/cmd_vel"
KEEPOUT, COSTMAP = "/keepout_mask", "/global_costmap/costmap"
DRIVE_LIMIT = 180.0     # s of simulation time for one drive; crossing the room takes about 60 s


def keepout_missing(mask, costmap) -> int:
    """How many forbidden squares of the keep-out map Nav2's cost map does not forbid (0 = all in force)."""
    m, c = (np.array(g.data, np.int16).reshape(g.info.height, g.info.width) for g in (mask, costmap))
    rows, cols = np.nonzero(m == 100)
    x = mask.info.origin.position.x + (cols + 0.5) * mask.info.resolution
    y = mask.info.origin.position.y + (rows + 0.5) * mask.info.resolution
    cc = np.floor((x - costmap.info.origin.position.x) / costmap.info.resolution).astype(int)
    cr = np.floor((y - costmap.info.origin.position.y) / costmap.info.resolution).astype(int)
    on = (cc >= 0) & (cr >= 0) & (cc < c.shape[1]) & (cr < c.shape[0])      # outside the cost map nobody can drive
    return int((c[cr[on], cc[on]] < 99).sum()) if on.any() else len(rows)


class Nav2Vehicle:
    def __init__(self, places=DEFAULT_PLACES, ready_timeout: float = 60.0):
        self.places = {p.id: p for p in places}
        self.moving_to: str | None = None
        self.trips: list[str] = []
        self.stops = 0
        self.halted = False               # the user said stop: no more driving until the next command
        self.on_progress = None          # called with (place, metres left) about twice a second
        self._stop = threading.Event()
        self._own_ros = not rclpy.ok()
        if self._own_ros:
            # Without this, rclpy catches Ctrl+C first and closes the connection, so the "stop" sent
            # afterwards never reaches the vehicle and it drives on (seen 2026-12-27).
            rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        self.node = rclpy.create_node("language_vehicle", parameter_overrides=[Parameter("use_sim_time", value=True)])
        self._tf = Buffer()
        self._listener = TransformListener(self._tf, self.node)
        self._nav = ActionClient(self.node, NavigateToPose, "navigate_to_pose")
        self._state = self.node.create_client(GetState, "/bt_navigator/get_state")
        self._cmd = self.node.create_publisher(Twist, CMD, 10)
        self._grids = {}
        keep = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for topic in (KEEPOUT, COSTMAP):
            self.node.create_subscription(OccupancyGrid, topic, lambda m, t=topic: self._grids.update({t: m}), keep)
        # ROS messages are handled in their own thread, so stop() works while drive() is waiting
        self._executor = SingleThreadedExecutor()
        self._executor.add_node(self.node)
        self._thread = threading.Thread(target=self._executor.spin, daemon=True)
        self._thread.start()
        self._wait_ready(ready_timeout)

    def _wait_ready(self, timeout: float) -> None:
        """Refuse to drive (reason in Chinese, for the user) until Nav2 runs, knows where it is, and has the keep-out areas in its cost map.
        The lidar cannot see the table: without them Nav2 plans straight through it and only logs a warning."""
        end = time.time() + timeout
        while (problem := self._not_ready()) and time.time() < end:
            time.sleep(0.5)
        if problem:
            self.close()
            raise RuntimeError(problem)

    def _not_ready(self) -> str | None:
        if not self._nav.wait_for_server(timeout_sec=0.5):
            return "導航沒有在執行。請先在另一個終端機執行 projects/factory_scene/scripts/start.sh"
        if self._position() is None:
            return "導航還不知道車子在哪裡（amcl 沒有給位置）"
        if len(self._grids) < 2:
            return "沒有收到禁區地圖或代價地圖"
        n = keepout_missing(self._grids[KEEPOUT], self._grids[COSTMAP])
        if n:
            return f"禁區沒有生效（{n} 格應該禁止的地方可以開進去），開車不安全"
        return None if self._switched_on() else "導航還在啟動，請等幾秒再試"

    def _switched_on(self) -> bool:
        """Nav2 can be reached some seconds before it accepts a drive; the first command was refused then (2027-01-02)."""
        if not self._state.wait_for_service(timeout_sec=0.5):
            return False
        answer = self._state.call_async(GetState.Request())
        return self._wait(answer, 2.0) and answer.result().current_state.id == State.PRIMARY_STATE_ACTIVE

    def _position(self):
        """(x, y, yaw) on the map as Nav2 believes it (AMCL), or None before it knows."""
        try:
            t = self._tf.lookup_transform(MAP, BASE, rclpy.time.Time()).transform
        except TransformException:
            return None
        q = t.rotation
        return t.translation.x, t.translation.y, math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))

    def pose(self) -> tuple[float, float, float]:
        p = self._position()
        if p is None:
            raise RuntimeError("the vehicle's position on the map is unknown")
        return p

    def _goal(self, place: Place) -> NavigateToPose.Goal:
        p = PoseStamped()
        p.header.frame_id = MAP
        p.header.stamp = self.node.get_clock().now().to_msg()
        p.pose.position.x, p.pose.position.y = place.x, place.y
        p.pose.orientation.z, p.pose.orientation.w = math.sin(place.yaw / 2), math.cos(place.yaw / 2)
        return NavigateToPose.Goal(pose=p)

    def drive(self, place: Place) -> tuple[bool, str]:
        """Drive there and wait until it arrives, fails, is stopped or takes too long."""
        self._stop.clear()
        if self.halted:      # after the clear: a stop said at this very moment is seen here or in the loop below
            return False, STOPPED_ON_THE_WAY
        began = self.pose()
        self.moving_to = place.id
        goal = None
        try:
            sent = self._nav.send_goal_async(self._goal(place), feedback_callback=self._feedback)
            if not self._wait(sent, 10.0):
                # the goal may still arrive late: make sure it does not start a drive nobody waits for
                sent.add_done_callback(lambda f: f.result() and f.result().accepted and f.result().cancel_goal_async())
                return False, "the navigation did not answer"
            goal = sent.result()
            if not goal.accepted:
                return False, "the navigation refused the goal"
            done = goal.get_result_async()
            start = self._now()
            while not self._wait(done, 0.05):
                late = self._now() - start > DRIVE_LIMIT
                if self._stop.is_set() or late:
                    self._cancel(goal)
                    return False, TOOK_TOO_LONG if late else STOPPED_ON_THE_WAY
            if self._stop.is_set():
                return False, STOPPED_ON_THE_WAY
            if done.result().status == GoalStatus.STATUS_SUCCEEDED:
                self.trips.append(place.id)
                return True, "ok"
            return False, BLOCKED_ON_THE_WAY if math.dist(self.pose()[:2], began[:2]) > 0.3 else NO_PATH
        except BaseException:        # Ctrl+C while waiting: never leave a drive running that nobody watches
            if goal is not None:
                self._cancel(goal)
            raise
        finally:
            self.moving_to = None

    def _feedback(self, msg) -> None:
        if self.on_progress and self.moving_to:
            self.on_progress(self.places[self.moving_to], msg.feedback.distance_remaining)

    def _now(self) -> float:
        return self.node.get_clock().now().nanoseconds / 1e9

    @staticmethod
    def _wait(future, seconds: float) -> bool:
        """rclpy futures have no wait() that works next to another spinning thread."""
        end = time.time() + seconds
        while not future.done() and time.time() < end:
            time.sleep(0.01)
        return future.done()

    def _cancel(self, goal) -> None:
        self._wait(goal.cancel_goal_async(), 3.0)
        self._zero()

    def _zero(self) -> None:
        for _ in range(5):
            self._cmd.publish(Twist())
            time.sleep(0.02)

    def stop(self) -> None:
        """Stop where it is. May be called from another thread while drive() is waiting."""
        self.stops += 1
        self._stop.set()
        self._zero()      # do not wait for Nav2 to cancel

    def halt(self) -> None:
        """Stop, and do not start another drive before resume()."""
        self.halted = True
        self.stop()

    def resume(self) -> None:
        self.halted = False

    def close(self) -> None:
        self._executor.shutdown()
        self._thread.join(2.0)      # a thread still inside ROS crashes Python at the end
        self.node.destroy_node()
        if self._own_ros:
            rclpy.try_shutdown()
