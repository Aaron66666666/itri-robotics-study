"""ROS 2 nodes of the vehicle team (logic in team_logic.py)."""
# team_tracker    /yolo/detections (+ /vehicle_blue/scan) + odometry -> /team/tracks
# team_predictor  /team/tracks + odometry     -> /team/prediction (10 Hz)
# team_commander  /autonomy/cmd_vel_raw + /team/prediction -> vehicle cmd_vel (20 Hz)

import json
import math
import time

from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from .team_logic import (assess, cluster_scan, CommanderLogic, lidar_to_odom,
                         PersonTracker, StaticMap, transform_2d)

ODOM = '/model/vehicle_blue/odometry'


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


class _OdomMixin:
    def _init_odom(self):
        self.pose = (0.0, 0.0, 0.0)
        self.speed = 0.0
        # Where the odometry point is in the vehicle_blue model frame. team_logic
        # works with the model origin; with the DiffDrive child frame set to the
        # wheel axle (room world, Nav2) this is 0.554.
        self.declare_parameter('odom_reference_x', 0.0)
        self.odom_ref = float(self.get_parameter('odom_reference_x').value)
        self.create_subscription(Odometry, ODOM, self._on_odom, qos_profile_sensor_data)

    def _on_odom(self, m):
        p = m.pose.pose
        yaw = yaw_of(p.orientation)
        self.pose = (p.position.x - self.odom_ref * math.cos(yaw),
                     p.position.y - self.odom_ref * math.sin(yaw), yaw)
        self.speed = m.twist.twist.linear.x


class TrackerNode(Node, _OdomMixin):
    def __init__(self):
        super().__init__('team_tracker')
        self._init_odom()
        self.declare_parameter('use_lidar', False)
        self.declare_parameter('scan_topic', '/vehicle_blue/scan')
        self.declare_parameter('static_map', '')
        self.tracker = PersonTracker()
        path = self.get_parameter('static_map').value
        self.static_map = StaticMap.load(path) if path else None
        self.tf_buffer = None
        if self.static_map:
            n = len(self.static_map.cells)
            frame = self.static_map.frame
            self.get_logger().info(f'Team tracker: static map {path} ({n} cells, {frame} frame)')
            if self.static_map.frame == 'map':
                # A Nav2 map: lidar points go to the map frame through TF (AMCL).
                from tf2_ros import Buffer, TransformListener
                self.tf_buffer = Buffer()
                self.tf_listener = TransformListener(self.tf_buffer, self)
        self.pub = self.create_publisher(String, '/team/tracks', 10)
        self.create_subscription(String, '/yolo/detections', self._on_det, 10)
        if self.get_parameter('use_lidar').value:
            topic = self.get_parameter('scan_topic').value
            self.create_subscription(LaserScan, topic, self._on_scan, qos_profile_sensor_data)
            self.get_logger().info(f'Team tracker: lidar positions from {topic}, camera labels')

    def _on_det(self, msg):
        try:
            dets = json.loads(msg.data).get('detections', [])
        except (ValueError, AttributeError):
            return
        t = time.monotonic()
        self._publish(self.tracker.update(dets, t, self.pose), t)

    def _on_scan(self, m):
        t = time.monotonic()
        clusters = cluster_scan(m.ranges, m.angle_min, m.angle_increment,
                                max(0.3, m.range_min), m.range_max, with_points=True)
        centres = lidar_to_odom([(c[0], c[1]) for c in clusters], self.pose)
        static = None
        # A cluster mostly on the static map is a pillar or a wall.
        if self.static_map and self.static_map.frame == 'odom':
            static = [self.static_map.fraction(lidar_to_odom(c[2], self.pose)) >= 0.6
                      for c in clusters]
        elif self.static_map:
            tf = self._lidar_in_map(m.header.frame_id)
            if tf is not None:   # not localised yet: nothing is static (conservative)
                static = [self.static_map.fraction(transform_2d(c[2], *tf)) >= 0.6
                          for c in clusters]
        self._publish(self.tracker.update_lidar(centres, t, static), t)

    def _lidar_in_map(self, frame):
        try:
            t = self.tf_buffer.lookup_transform('map', frame, Time())
        except Exception:  # noqa: BLE001  (no localisation yet)
            return None
        q = t.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        return t.transform.translation.x, t.transform.translation.y, yaw

    def _publish(self, tracks, t):
        out = {'t': t, 'lidar_t': self.tracker.lidar_time, 'tracks': []}
        for tr in tracks:
            x, y, vx, vy = tr.kf.state_at(t)
            out['tracks'].append({'id': tr.tid, 'x': round(x, 3), 'y': round(y, 3),
                                  'vx': round(vx, 3), 'vy': round(vy, 3), 'n': tr.n,
                                  'label': tr.label, 'source': tr.source,
                                  'static': tr.static,
                                  'still_s': round(t - tr.still_since, 2)
                                  if tr.still_since is not None else 0.0})
        self.pub.publish(String(data=json.dumps(out)))


class _TrackView:
    """A published track, extrapolated like a Kalman state (for assess())."""

    class _KF:
        def __init__(self, d, t0):
            self.d, self.t0 = d, t0

        def state_at(self, t):
            dt = t - self.t0
            d = self.d
            return d['x'] + d['vx'] * dt, d['y'] + d['vy'] * dt, d['vx'], d['vy']

    def __init__(self, d, t0):
        self.tid, self.n, self.kf = d['id'], d['n'], self._KF(d, t0)
        self.label = d.get('label', 'person')
        self.static = d.get('static', False)
        self.still_s, self.t0 = d.get('still_s', 0.0), t0

    def still_for(self, now):
        return self.still_s + (now - self.t0 if self.still_s > 0 else 0.0)


class PredictorNode(Node, _OdomMixin):
    def __init__(self):
        super().__init__('team_predictor')
        self.declare_parameter('stop_radius', 0.0)
        self.declare_parameter('near_clearance', 0.75)
        self.declare_parameter('require_lidar', False)
        self.declare_parameter('approach_stop', False)
        self.declare_parameter('static_in_path_stop', True)
        self.stop_radius = float(self.get_parameter('stop_radius').value)
        self.near_clearance = float(self.get_parameter('near_clearance').value)
        self.require_lidar = bool(self.get_parameter('require_lidar').value)
        self.approach_stop = bool(self.get_parameter('approach_stop').value)
        self.static_stop = bool(self.get_parameter('static_in_path_stop').value)
        self._init_odom()
        self.tracks_msg = None
        self.tracks_time = None
        self.pub = self.create_publisher(String, '/team/prediction', 10)
        self.create_subscription(String, '/team/tracks', self._on_tracks, 10)
        self.create_timer(0.1, self._tick)

    def _on_tracks(self, msg):
        self.tracks_msg = json.loads(msg.data)
        self.tracks_time = time.monotonic()

    def _tick(self):
        now = time.monotonic()
        lidar_t = (self.tracks_msg or {}).get('lidar_t')
        if self.tracks_time is None or now - self.tracks_time > 1.0:
            pred = {'risk': 'STOP', 'ttc': None, 'track': None,
                    'reason': 'tracker silent (no camera detections for 1 s)'}
        elif self.require_lidar and (lidar_t is None or now - lidar_t > 1.0):
            pred = {'risk': 'STOP', 'ttc': None, 'track': None,
                    'reason': 'lidar silent for 1 s (fail-safe)'}
        else:
            views = [_TrackView(d, self.tracks_msg['t']) for d in self.tracks_msg['tracks']]
            pred = assess(views, now, self.pose, max(0.0, self.speed),
                          stop_radius=self.stop_radius, near_clearance=self.near_clearance,
                          approach_stop=self.approach_stop, static_stop=self.static_stop)
        pred['n_tracks'] = len(self.tracks_msg['tracks']) if self.tracks_msg else 0
        self.pub.publish(String(data=json.dumps(pred)))


class CommanderNode(Node):
    def __init__(self):
        super().__init__('team_commander')
        self.declare_parameter('cmd_vel_topic', '/model/vehicle_blue/cmd_vel')
        self.declare_parameter('detour', False)
        self.logic = CommanderLogic(detour=bool(self.get_parameter('detour').value))
        self.raw, self.raw_time = Twist(), None
        self.pred, self.pred_time = None, 0.0
        self.pub = self.create_publisher(Twist, self.get_parameter('cmd_vel_topic').value, 10)
        self.decision_pub = self.create_publisher(String, '/team/decision', 10)
        self.create_subscription(Twist, '/autonomy/cmd_vel_raw', self._on_raw, 10)
        self.create_subscription(String, '/team/prediction', self._on_pred, 10)
        self.create_timer(0.05, self._tick)
        self.get_logger().info(
            'Team commander: base controller /autonomy/cmd_vel_raw -> vehicle cmd_vel')

    def _on_raw(self, m):
        self.raw, self.raw_time = m, time.monotonic()

    def _on_pred(self, m):
        self.pred, self.pred_time = json.loads(m.data), time.monotonic()

    def _tick(self):
        now = time.monotonic()
        lin, ang = (self.raw.linear.x, self.raw.angular.z) if (
            self.raw_time and now - self.raw_time < 0.5) else (0.0, 0.0)
        out_lin, out_ang, changed = self.logic.decide(lin, ang, self.pred, self.pred_time, now)
        cmd = Twist()
        cmd.linear.x, cmd.angular.z = out_lin, out_ang
        self.pub.publish(cmd)
        if changed:
            self.get_logger().info(f'Team decision: {self.logic.mode} ({self.logic.reason})')
            self.decision_pub.publish(String(data=json.dumps(
                {'mode': self.logic.mode, 'reason': self.logic.reason,
                 'ttc': (self.pred or {}).get('ttc'), 'track': (self.pred or {}).get('track')})))


def _spin(node_cls):
    rclpy.init()
    node = node_cls()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if isinstance(node, CommanderNode):
            node.pub.publish(Twist())  # leave the vehicle stopped
        node.destroy_node()
        rclpy.try_shutdown()


def tracker_main():
    _spin(TrackerNode)


def predictor_main():
    _spin(PredictorNode)


def commander_main():
    _spin(CommanderNode)
