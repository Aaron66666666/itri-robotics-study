#!/usr/bin/env python3
"""The first drive through a site, while slam_toolbox draws the map: follows mapping_drive in site.yaml.

  drive_for_map.py SITE

This stands for a person steering the vehicle by hand. It looks at where slam_toolbox says the vehicle is, like the
person would look at the vehicle; the scene file is not used. Turns on the spot when the next point is to the side.
Like a person it waits while it cannot see where the vehicle is, and gives up when the vehicle pushes against something.
"""
import math
import sys
import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.parameter import Parameter
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from site_data import Site
from tf2_ros import Buffer, TransformException, TransformListener

SPEED, TURN = 0.35, 0.8       # m/s, rad/s
NEAR = 0.15                   # m: take the next point when this close
OLD = 0.4                     # s: slam_toolbox is busy for a second now and then; its last position is then out of date
STUCK = 8.0                   # s without getting anywhere
JUMP = 0.5                    # m from one look to the next: no vehicle moves like that, the map has gone wrong
LIMIT = 420                   # s for the whole drive


class Watch:
    """Is the drive still going well? Gets every look at the position; says what is wrong, or None."""

    def __init__(self):
        self.last, self.mark = None, None

    def look(self, now, x, y, yaw):
        last, self.last = self.last, (x, y)
        if last and math.dist(last, (x, y)) > JUMP:
            return f'the position jumped by {math.dist(last, (x, y)):.1f} m: one place was taken for another, this map is wrong'
        # a position that only flickers (10 cm, 2 degrees, seen 2027-01-02) is not getting anywhere
        if not self.mark or math.dist(self.mark[1], (x, y)) > 0.2 or abs(math.remainder(self.mark[2] - yaw, 2 * math.pi)) > 0.2:
            self.mark = now, (x, y), yaw
        elif now - self.mark[0] > STUCK:
            return f'stuck at x={x:.2f} y={y:.2f}: is something in the way?'
        return None


def main():
    points = Site(sys.argv[1]).mapping_drive
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)       # so that Ctrl+C still stops the vehicle below
    node = rclpy.create_node('drive_for_map', parameter_overrides=[Parameter('use_sim_time', value=True)])
    pub = node.create_publisher(Twist, '/model/vehicle_blue/cmd_vel', 10)
    tf = Buffer()
    TransformListener(tf, node)
    ex = SingleThreadedExecutor()
    ex.add_node(node)
    end, done, way, last, watch = time.monotonic() + LIMIT, 0, 0.0, None, Watch()
    try:
        while done < len(points) and time.monotonic() < end:
            ex.spin_once(timeout_sec=0.05)
            try:
                seen = tf.lookup_transform('map', 'vehicle_blue/base_link', rclpy.time.Time())
            except TransformException:
                continue
            if (node.get_clock().now() - Time.from_msg(seen.header.stamp)).nanoseconds > OLD * 1e9:
                pub.publish(Twist())
                continue
            t = seen.transform
            x, y, q = t.translation.x, t.translation.y, t.rotation
            yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
            way += math.dist(last, (x, y)) if last else 0.0
            last = (x, y)
            if problem := watch.look(time.monotonic(), x, y, yaw):
                print(f'on the way to point {done + 1}: {problem}', flush=True)
                break
            gx, gy = points[done]
            if math.dist((x, y), (gx, gy)) < NEAR:
                done += 1
                print(f'point {done}/{len(points)}: x={x:.2f} y={y:.2f}', flush=True)
                continue
            a = math.remainder(math.atan2(gy - y, gx - x) - yaw, 2 * math.pi)
            cmd = Twist()
            cmd.linear.x = 0.0 if abs(a) > 0.5 else SPEED * math.cos(a)
            cmd.angular.z = max(-TURN, min(TURN, 2.0 * a))
            pub.publish(cmd)
    finally:
        for _ in range(10):       # the vehicle keeps its last speed, so stop it explicitly
            pub.publish(Twist())
            time.sleep(0.05)
    print(f'{"done" if done == len(points) else "not finished"}: {way:.0f} m', flush=True)
    sys.exit(done < len(points))


if __name__ == '__main__':
    main()
