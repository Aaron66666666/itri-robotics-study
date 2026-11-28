#!/usr/bin/env python3
"""Open-loop drive for mapping: drive.py "v,w,seconds;v,w,seconds;..." (publishes the vehicle cmd_vel)."""
import sys
import time

from geometry_msgs.msg import Twist
import rclpy

rclpy.init()
node = rclpy.create_node('map_drive')
pub = node.create_publisher(Twist, '/model/vehicle_blue/cmd_vel', 10)
for seg in sys.argv[1].split(';'):
    v, w, sec = (float(x) for x in seg.split(','))
    t_end = time.time() + sec
    while time.time() < t_end:
        m = Twist()
        m.linear.x, m.angular.z = v, w
        pub.publish(m)
        time.sleep(0.05)
pub.publish(Twist())
time.sleep(0.5)
