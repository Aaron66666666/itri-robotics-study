"""The truth about a drive, from Gazebo itself: where the vehicle really is and how close it came to anything.
Only for measuring; the navigation never sees any of this. Needs a sourced ROS 2 (Gazebo's Python)."""
import math
import subprocess
import sys
import threading
import time
import xml.etree.ElementTree as ET

import numpy as np
from site_data import solid_boxes, to_map

sys.path.append('/usr/lib/python3/dist-packages')     # Gazebo's Python needs protobuf, which the model's venv lacks
from gz.msgs10.contacts_pb2 import Contacts  # noqa: E402
from gz.msgs10.pose_v_pb2 import Pose_V  # noqa: E402
from gz.transport13 import Node as GzNode  # noqa: E402

MAX_ERROR, MAX_TURN = 0.25, 15.0       # m and degrees, the success criteria of docs/plan_factory.md, stage C


def stopping(path, told):
    """How long and how far the vehicle still moved after it was told to stop at time `told`; None when that drive was over before"""
    after = [r for r in path if told is not None and r[0] >= told]
    if not after:
        return None
    still = next((r for r, s in zip(after, after[12:]) if math.dist(r[1:3], s[1:3]) < 0.002 and abs(r[3] - s[3]) < 0.002), None)
    return {'seconds_to_stand_still': round(still[0] - told, 2) if still else None,
            'metres_after_stop': round(math.dist(after[0][1:3], path[-1][1:3]), 3)}


def obstacles(site):
    """What the vehicle can hit: everything that is not higher than it is"""
    return [(b[0], b[1], b[2], b[4], b[5]) for b in solid_boxes(site) if b[3] < site.robot['height']]


def gap(pose, site, obs):
    """Smallest distance (m) between the vehicle standing at pose (simulated world) and the boxes; 0 = touching"""
    x, y, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    xs, ys = np.linspace(site.rear, site.front, 21), np.linspace(-site.half, site.half, 21)
    edge = np.concatenate([np.stack([xs, np.full(21, k)], 1) for k in (-site.half, site.half)]
                          + [np.stack([np.full(21, k), ys], 1) for k in (site.rear, site.front)])
    pts = np.stack([x + c * edge[:, 0] - s * edge[:, 1], y + s * edge[:, 0] + c * edge[:, 1]], 1)
    best, name = math.inf, ''
    for model, x0, y0, x1, y1 in obs:
        out = np.maximum(np.maximum(np.array([x0, y0]) - pts, pts - np.array([x1, y1])), 0)
        d = np.hypot(out[:, 0], out[:, 1]).min()
        k = np.array([[x0, y0], [x0, y1], [x1, y0], [x1, y1]]) - (x, y)       # its corners, seen from the vehicle
        kx, ky = k @ (c, s), k @ (-s, c)
        d = min(d, np.hypot(np.maximum(np.maximum(site.rear - kx, kx - site.front), 0), np.maximum(np.abs(ky) - site.half, 0)).min())
        if d < best:
            best, name = d, model
    return float(best), name


class Truth:
    """Every position Gazebo reports for the vehicle: (seconds, x, y, direction) in the simulated world"""

    def __init__(self, site):
        self.rows, self.lock, self.node = [], threading.Lock(), GzNode()
        self.node.subscribe(Pose_V, f'/world/{world_name(site)}/pose/info', self._on_pose)

    def _on_pose(self, msg):
        for p in msg.pose:
            if p.name == 'vehicle_blue':
                q = p.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
                with self.lock:
                    self.rows.append((msg.header.stamp.sec + msg.header.stamp.nsec / 1e9, p.position.x, p.position.y, yaw))

    def take(self):
        with self.lock:
            rows, self.rows = self.rows, []
        return rows


class Bumps:
    """What really touched the vehicle, according to Gazebo's physics: {'body: table', 'tray: cup'}"""

    def __init__(self):
        self.touched, self.node = set(), GzNode()
        for topic in ('bumper', 'tray_touch'):
            self.node.subscribe(Contacts, f'/vehicle_blue/{topic}', self._on_contacts)

    def _on_contacts(self, msg):
        for c in msg.contact:
            names = [c.collision1.name, c.collision2.name]          # vehicle_blue::base::body_collision, table::link::collision
            own = next((n for n in names if n.startswith('vehicle_blue::')), names[0])
            other = names[names[0] == own]
            self.touched.add(f"{own.split('::')[-1].removesuffix('_collision')}: {other.split('::')[0]}")

    def take(self):
        touched, self.touched = self.touched, set()
        return sorted(touched)

    def works(self, site, pose):
        """Puts a small box against the front of the standing vehicle: without this, "nothing touched it" proves nothing"""
        world, (x, y, yaw) = world_name(site), pose
        x, y = x + (site.front + 0.02) * math.cos(yaw), y + (site.front + 0.02) * math.sin(yaw)          # 5 mm inside
        sdf = (f"<sdf version='1.9'><model name='bumper_check'><static>true</static><pose>{x} {y} 0.135 0 0 {yaw}</pose><link name='link'>"
               "<collision name='c'><geometry><box><size>0.05 0.05 0.05</size></box></geometry></collision></link></model></sdf>")
        self.take()
        for service, kind, req in (('create', 'EntityFactory', f'sdf: "{sdf}"'), ('remove', 'Entity', 'name: "bumper_check", type: MODEL')):
            subprocess.run(['gz', 'service', '-s', f'/world/{world}/{service}', '--reqtype', f'gz.msgs.{kind}', '--reptype', 'gz.msgs.Boolean',
                            '--timeout', '3000', '--req', req], capture_output=True)
            time.sleep(1.0)
        return 'body: bumper_check' in self.take()


def world_name(site):
    return ET.parse(site.world).getroot().find('world').get('name')


def on_map(row, site):
    return to_map(*row[1:], site.start)


def parked(row, place, site):
    """(metres, degrees) between where the vehicle really stands and the parking spot"""
    x, y, yaw = on_map(row, site)
    return math.hypot(x - place.x, y - place.y), abs(math.degrees(math.remainder(yaw - place.yaw, 2 * math.pi)))


def closest(path, site, obs):
    """(smallest gap, which object, where) on a driven path, looked at about ten times a second"""
    step = max(1, len(path) // max(1, int((path[-1][0] - path[0][0]) * 10)))
    return min(((*gap(r[1:], site, obs), [round(v, 2) for v in on_map(r, site)]) for r in path[::step]), key=lambda g: g[0])
