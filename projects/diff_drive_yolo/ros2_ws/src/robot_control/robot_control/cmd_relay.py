"""Forward Twist messages from one topic to another (Nav2 output -> vehicle or team)."""

from geometry_msgs.msg import Twist
import rclpy
from rclpy.node import Node


class CmdRelay(Node):
    """Republish in_topic on out_topic; publish zero if the input stops for 0.5 s."""

    def __init__(self):
        super().__init__('cmd_relay')
        self.declare_parameter('in_topic', '/nav_cmd_vel')
        self.declare_parameter('out_topic', '/model/vehicle_blue/cmd_vel')
        self.pub = self.create_publisher(Twist, self.get_parameter('out_topic').value, 10)
        self.create_subscription(Twist, self.get_parameter('in_topic').value, self._on_cmd, 10)
        self.last = self.get_clock().now()
        self.create_timer(0.1, self._watchdog)

    def _on_cmd(self, msg):
        self.last = self.get_clock().now()
        self.pub.publish(msg)

    def _watchdog(self):
        if (self.get_clock().now() - self.last).nanoseconds > 5e8:
            self.pub.publish(Twist())


def main():
    rclpy.init()
    node = CmdRelay()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.pub.publish(Twist())
        node.destroy_node()
        rclpy.try_shutdown()
