#!/usr/bin/env python3
"""Does the vehicle stand where it believes to stand?

Nav2 follows the position from the last known one, by the wheels and the laser. When somebody carries the vehicle away while it stands,
neither notices: it would plan its way from the wrong spot and drive into what it takes for free floor. So before every drive the
laser's picture is laid over the map at the believed position. Every ray can
  end on a wall of the map           good
  end before the wall                something new stands there, which says nothing about the position
  go through a wall of the map       bad: new things block light, they never let it through a wall
The limits come from 299 pictures of the standing vehicle in Gazebo (2027-01-02): at the right place, also with a new wall 6 m long in
the room, never more than 7 % bad. Carried away by 0.5 m or more, or turned by 10 degrees: found in 99 to 100 of 100 cases, and in 93
when there is such a new wall as well. Only 0.2 m away: in about half of them.

  where.py 0 5 10 20 30 50        what it says when the vehicle stands so many cm away from where it believes to be
"""
from collections import deque
import math
from pathlib import Path
import sys
import time

import numpy as np

sys.path.append(str(Path(__file__).resolve().parents[2] / 'any_site/scripts'))
from site_data import Site, cells, load_map  # noqa: E402

ANGLES = np.linspace(-2.35619, 2.35619, 541)          # of the rays, 0 = forward
SEEN = (0.12, 9.9)        # m, what this laser can measure
NEAR = 0.15               # m: this close to a wall of the map counts as on it (the map itself is up to 9 cm wrong)
THROUGH = 0.30            # m behind a wall: through it
BAD, GOOD = 0.12, 0.40    # lost when more than 12 % of the rays that say something are bad, or fewer than 40 % of all are good


class Picture:
    """The walls of the map, and how well a picture of the laser fits them"""

    def __init__(self, site):
        img, meta = load_map(site.map)
        self.size, (self.x0, self.y0, _), self.walls, self.ahead = meta['resolution'], meta['origin'], img < 100, site.robot['lidar']['x']
        x, y = cells(img, meta)
        wx, wy = x[self.walls], y[self.walls]
        self.distance = np.min([np.hypot(x[..., None] - wx[k:k + 200], y[..., None] - wy[k:k + 200]).min(-1) for k in range(0, len(wx), 200)], axis=0)

    def _look_up(self, table, x, y, outside):
        h, w = table.shape
        col, row = np.floor((x - self.x0) / self.size).astype(int), h - 1 - np.floor((y - self.y0) / self.size).astype(int)
        ok, out = (col >= 0) & (col < w) & (row >= 0) & (row < h), np.full(np.shape(x), outside, dtype=table.dtype)
        out[ok] = table[row[ok], col[ok]]
        return out

    def wall(self, x, y):
        return self._look_up(self.walls, x, y, False)

    def scan(self, pose, new_wall=None, noise=0.01, seed=0):
        """What the laser would measure at this pose, by the map; new_wall: (x0, y0, x1, y1)"""
        x, y, yaw = pose
        x, y, r = x + self.ahead * math.cos(yaw), y + self.ahead * math.sin(yaw), np.arange(0.1, 10.0, 0.01)
        px, py = x + r[None] * np.cos(yaw + ANGLES)[:, None], y + r[None] * np.sin(yaw + ANGLES)[:, None]
        hit = self.wall(px, py)
        if new_wall:
            hit |= (px >= new_wall[0]) & (px <= new_wall[2]) & (py >= new_wall[1]) & (py <= new_wall[3])
        return np.where(hit.any(1), r[hit.argmax(1)] + np.random.default_rng(seed).normal(0, noise, len(ANGLES)), np.inf)

    def fits(self, pose, ranges):
        """(yes or no, share of the rays that end on a wall, share that go through one)"""
        x, y, yaw = pose
        x, y = x + self.ahead * math.cos(yaw), y + self.ahead * math.sin(yaw)
        ranges = np.asarray(ranges, dtype=float)
        seen = np.isfinite(ranges) & (ranges > SEEN[0]) & (ranges < SEEN[1])
        if seen.mean() < 0.2:
            return False, 0.0, 0.0
        r, c, s = ranges[seen], np.cos(yaw + ANGLES[seen]), np.sin(yaw + ANGLES[seen])
        good = (self._look_up(self.distance, x + r * c, y + r * s, 9.0) < NEAR).mean()
        steps = np.arange(0.2, SEEN[1], self.size / 2)[None]
        bad = (self.wall(x + steps * c[:, None], y + steps * s[:, None]) & (steps < r[:, None] - THROUGH)).any(1).mean()
        return bool(good >= GOOD and bad <= BAD * (good + bad)), float(good), float(bad)


def opened_again(clock, what):
    """what() is called when the simulation has been closed and opened again: its clock starts at zero then, and everything that was learned
    from the old one is wrong, first of all where the vehicle stands. Keep what this returns"""
    from rclpy.clock import JumpThreshold
    from rclpy.duration import Duration
    return clock.create_jump_callback(JumpThreshold(min_forward=None, min_backward=Duration(seconds=-1), on_clock_change=False),
                                      post_callback=lambda jump: what())


class Where:
    """The same with the real laser and the real position"""

    def __init__(self, cell, scan='/vehicle_blue/scan'):
        from geometry_msgs.msg import PoseWithCovarianceStamped
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
        from std_srvs.srv import Empty
        self.cell, self.picture, self.Pose, self.Empty = cell, Picture(cell.site), PoseWithCovarianceStamped, Empty
        self.scan, self.poses = None, deque(maxlen=40)          # the last picture; where the vehicle believed to be at the last ones
        cell.node.create_subscription(LaserScan, scan, self._on_scan, qos_profile_sensor_data)
        cell.node.create_timer(0.2, self.look_after_it)
        self.tell = cell.node.create_publisher(PoseWithCovarianceStamped, '/initialpose', 1)
        self.look_again = cell.node.create_client(Empty, '/request_nomotion_update')

    def _on_scan(self, m):
        self.scan = m.header.stamp.sec + m.header.stamp.nanosec / 1e9, m.ranges
        try:
            self.poses.append((self.scan[0], self.cell.vehicle.pose()))
        except RuntimeError:
            self.poses.clear()

    def ready(self, seconds=20):
        """At the start: wait for the first second of pictures"""
        end = time.monotonic() + seconds
        while self.silent() or not self.stands():
            if time.monotonic() > end:
                raise RuntimeError('車上的雷射沒有回應，或導航不知道位置')
            time.sleep(0.1)
        return self

    def silent(self):
        return self.scan is None or self.cell.clock() - self.scan[0] > 1.0

    def look_after_it(self):
        """Without the laser the vehicle would drive blind"""
        if self.cell.vehicle.moving_to and self.silent():
            self.cell.vehicle.stop()

    def stands(self, seconds=0.9):
        """Has it believed to be at the same spot during the last second?"""
        rows = list(self.poses)
        last = [p for t, p in rows if rows[-1][0] - t <= seconds + 0.15]
        return bool(rows) and rows[-1][0] - rows[0][0] >= seconds and all(
            math.dist(p[:2], last[-1][:2]) < 0.01 and abs(math.remainder(p[2] - last[-1][2], 2 * math.pi)) < 0.01 for p in last)

    def wait(self, seconds=4):
        """After a drive its own idea of where it is still moves for a second"""
        end = time.monotonic() + seconds
        while not self.stands() and time.monotonic() < end:
            time.sleep(0.1)

    def problem(self):
        """Why the vehicle is not where it believes to be, in Chinese, or None. Only when it stands can that be said: while it turns,
        picture and position are a moment apart, and that looks the same"""
        if self.silent() or not self.stands():
            return None
        good, on, _ = self.picture.fits(self.poses[-1][1], self.scan[1])
        return None if good else f'雷射掃到的只有 {on:.0%} 和地圖對得上'

    def is_at(self, place):
        """A person says that it stands at this place, about: the laser then finds out exactly"""
        m = self.Pose()
        m.header.frame_id, m.header.stamp = 'map', self.cell.node.get_clock().now().to_msg()
        m.pose.pose.position.x, m.pose.pose.position.y = place.x, place.y
        m.pose.pose.orientation.z, m.pose.pose.orientation.w = math.sin(place.yaw / 2), math.cos(place.yaw / 2)
        m.pose.covariance[0] = m.pose.covariance[7] = 0.15 ** 2
        m.pose.covariance[35] = math.radians(8) ** 2
        self.tell.publish(m)
        time.sleep(0.5)
        for _ in range(15):                  # the navigation only compares laser and map again when it is asked to, or drives
            self.look_again.call_async(self.Empty.Request())
            time.sleep(0.2)
        self.wait()


if __name__ == '__main__':
    picture, real = Picture(Site('cell')), (0.5, 0.0, 0.0)
    for cm in map(float, sys.argv[1:] or (0, 5, 10, 20, 30, 50)):
        ok, good, bad = picture.fits((real[0] + cm / 100, *real[1:]), picture.scan(real))
        print(f'差 {cm:3.0f} 公分：{good:4.0%} 的光線打在牆上，{bad:4.0%} 穿過了牆　→　{"可以開" if ok else "不開，請人處理"}')
