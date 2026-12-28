#!/usr/bin/env python3
"""Drive the vehicle once around the room so that slam_toolbox sees every wall.

Follows a fixed list of points using the wheel odometry only (there is no map yet). The points stay
away from the table and the charger, which the lidar cannot see. Prints "done" at the end.
"""
import math
import sys
import time

from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
import rclpy
from rclpy.signals import SignalHandlerOptions

# (x, y) of the wheel axle; the vehicle starts at (0, 0) facing east (+x)
# and passes close to the open door: from further away the lidar sees nothing there, not even free floor.
LOOP = [(1.5, -0.6), (3.0, -1.6), (4.6, -1.4), (5.2, -0.2), (4.2, 0.9), (2.0, 1.4), (0.0, 2.2), (-2.5, 2.6),
        (-4.8, 2.4), (-6.0, 1.4), (-6.3, 0.0), (-5.9, -1.5), (-4.4, -2.6), (-2.0, -2.4), (0.0, -1.6), (1.0, 0.0)]
SPEED, TURN = 0.4, 0.6        # m/s, rad/s
NEAR = 0.5                    # m: take the next point when this close


def main():
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)     # so that Ctrl+C still stops the vehicle below
    node = rclpy.create_node('drive_for_map')
    pub = node.create_publisher(Twist, '/model/vehicle_blue/cmd_vel', 10)
    here = {}

    def on_odom(m):
        p, q = m.pose.pose.position, m.pose.pose.orientation
        here['pose'] = (p.x, p.y, math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2)))
    node.create_subscription(Odometry, '/model/vehicle_blue/odometry', on_odom, 10)
    end = time.time() + 240
    ok = True
    try:
        for i, (gx, gy) in enumerate(LOOP):
            while True:
                rclpy.spin_once(node, timeout_sec=0.05)
                if time.time() > end:
                    ok = False
                    break
                if 'pose' not in here:
                    continue
                x, y, yaw = here['pose']
                if math.hypot(gx - x, gy - y) < NEAR:
                    print(f'point {i + 1}/{len(LOOP)}: x={x:.2f} y={y:.2f}', flush=True)
                    break
                a = math.atan2(gy - y, gx - x) - yaw
                a = math.atan2(math.sin(a), math.cos(a))      # -pi .. pi
                cmd = Twist()
                cmd.linear.x = SPEED * max(0.2, math.cos(a))   # slower in turns
                cmd.angular.z = max(-TURN, min(TURN, 1.2 * a))
                pub.publish(cmd)
            if not ok:
                break
    finally:
        for _ in range(10):       # the vehicle keeps its last speed, so stop it explicitly
            pub.publish(Twist())
            time.sleep(0.05)
    print('done' if ok else 'timeout', flush=True)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
