"""Where everything really is in the simulated cell, straight from Gazebo. Only for measuring, never for deciding."""
import math
import subprocess
import sys
import threading
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[2] / 'any_site/scripts'))      # last: it has a talk.py as well
sys.path.append('/usr/lib/python3/dist-packages')     # Gazebo's Python needs protobuf, which the model's venv lacks
from gz.msgs10.pose_v_pb2 import Pose_V  # noqa: E402
from gz.transport13 import Node as GzNode  # noqa: E402
import measure  # noqa: E402
from site_data import to_map  # noqa: E402

WORLD, THINGS = 'cell', ('vehicle_blue', 'cup', 'bottle')


class Scene:
    def __init__(self):
        self.now, self.rows, self.lock, self.node = {}, [], threading.Lock(), GzNode()
        self.node.subscribe(Pose_V, f'/world/{WORLD}/pose/info', self._on_pose)

    def _on_pose(self, msg):
        t, row = msg.header.stamp.sec + msg.header.stamp.nsec / 1e9, {}
        for p in msg.pose:
            if p.name in THINGS and p.name not in row:
                q = p.orientation
                row[p.name] = {'x': p.position.x, 'y': p.position.y, 'z': p.position.z,
                               'yaw': math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2)),
                               # 0 = upright, 90 = lying down
                               'tilt': math.degrees(math.acos(max(-1.0, min(1.0, 1 - 2 * (q.x ** 2 + q.y ** 2)))))}
        with self.lock:
            self.now = {**self.now, **row, 't': t}
            self.rows.append({**row, 't': t})

    def take(self):
        """Everything reported since the last call"""
        with self.lock:
            rows, self.rows = self.rows, []
        return rows

    def on_tray(self, thing):
        """Does it really stand on the vehicle?"""
        t = self.now[thing]
        x, y = on_vehicle(t, self.now['vehicle_blue'])
        return abs(x) < 0.20 and abs(y) < 0.18 and 0.68 < t['z'] < 0.76 and t['tilt'] < 10

    def parked(self, place, site):
        """Metres between where the vehicle really stands and the parking spot"""
        v = self.now['vehicle_blue']
        return math.dist(to_map(v['x'], v['y'], v['yaw'], site.start)[:2], (place.x, place.y))


class Collisions:
    """What must never happen: something touched the vehicle, or the arm pushed it"""

    def __init__(self, scene, cell):
        self.scene, self.site, self.bumps, self.pushed = scene, cell.site, measure.Bumps(), 0.0
        self.boxes, move = measure.obstacles(cell.site), cell.arm.move

        def watched(*args):
            before = scene.now['vehicle_blue']
            try:
                return move(*args)
            finally:
                now = scene.now['vehicle_blue']
                self.pushed = max(self.pushed, math.dist((before['x'], before['y']), (now['x'], now['y'])))
        cell.arm.move = watched

    def take(self, more=()):
        """Since the last call. gap_m: the smallest distance to anything, also to the boxes in `more`; pushed_m: how far the
        vehicle moved while the arm worked; touched: from Gazebo's physics. Things on the tray are where they belong."""
        rows = [s for s in self.scene.take() if 'vehicle_blue' in s] or [{'t': 0.0, **self.scene.now}]      # asked twice in a row
        path = [(s['t'], *(s['vehicle_blue'][k] for k in ('x', 'y', 'yaw'))) for s in rows]
        gap, name, _ = measure.closest(path, self.site, [*self.boxes, *more])
        touched, pushed, self.pushed = [t for t in self.bumps.take() if t not in ('tray: cup', 'tray: bottle')], self.pushed, 0.0
        return {'collision': gap <= 0 or bool(touched) or pushed > 0.01, 'gap_m': round(gap, 3), 'gap_to': name, 'touched': touched,
                'pushed_m': round(pushed, 3)}

    def bumper_works(self):
        v = self.scene.now['vehicle_blue']
        return self.bumps.works(self.site, (v['x'], v['y'], v['yaw']))


def on_vehicle(thing, vehicle):
    """A thing's (x forward, y left) seen from the vehicle, metres"""
    c, s, dx, dy = math.cos(vehicle['yaw']), math.sin(vehicle['yaw']), thing['x'] - vehicle['x'], thing['y'] - vehicle['y']
    return c * dx + s * dy, -s * dx + c * dy


def from_vehicle(x, y, vehicle):
    c, s = math.cos(vehicle['yaw']), math.sin(vehicle['yaw'])
    return vehicle['x'] + c * x - s * y, vehicle['y'] + s * x + c * y


def ask(service, kind, req):
    r = subprocess.run(['gz', 'service', '-s', f'/world/{WORLD}/{service}', '--reqtype', f'gz.msgs.{kind}', '--reptype', 'gz.msgs.Boolean',
                        '--timeout', '3000', '--req', req], capture_output=True, text=True)
    if 'true' not in r.stdout:
        raise RuntimeError(f'Gazebo refused {service}: {r.stdout}{r.stderr}')


def put(name, x, y, z=0.702, yaw=0.0):
    """Move a thing by hand, to set up a test"""
    ask('set_pose', 'Pose', f"name: '{name}', position: {{x: {x}, y: {y}, z: {z}}}, "
                            f'orientation: {{x: 0, y: 0, z: {math.sin(yaw / 2)}, w: {math.cos(yaw / 2)}}}')


def wall(x0, y0, x1, y1, height=1.0):
    """Put a box in the way, as if something had fallen over"""
    size, pose = f'{x1 - x0} {y1 - y0} {height}', f'{(x0 + x1) / 2} {(y0 + y1) / 2} {height / 2} 0 0 0'
    shape = f'<geometry><box><size>{size}</size></box></geometry>'
    sdf = (f"<sdf version='1.9'><model name='in_the_way'><static>true</static><pose>{pose}</pose><link name='link'>"
           f"<collision name='c'>{shape}</collision><visual name='v'>{shape}</visual></link></model></sdf>")
    ask('create', 'EntityFactory', f'sdf: "{sdf}"')


def clear_the_way():
    ask('remove', 'Entity', 'name: "in_the_way", type: MODEL')
