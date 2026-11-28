"""Tracker / Predictor / Commander logic for the vehicle (no ROS, unit-tested)."""
# Tracker   - person detections (camera boxes) -> range and bearing from the
# vehicle -> odometry-frame points -> tracks with stable ids. With the
# optional 360-degree lidar, the lidar gives the positions (it also
# sees beside and behind the vehicle) and the camera only labels
# a lidar track as a person (matched by bearing).
# Predictor - constant-velocity Kalman filter per track; predicts the next
# seconds and checks whether the person enters the corridor in
# front of the vehicle -> time to conflict and a risk level.
# Commander - scales the base controller's command by the risk: CLEAR keeps
# it, SLOW halves the forward speed, STOP stops; a stale prediction
# also stops (fail-safe). Every change is logged with its reason.
#
# Real-time parts are plain code on purpose: an LLM call takes 0.6-1 s and is
# not deterministic, which is not acceptable for a safety stop.

from __future__ import annotations

from dataclasses import dataclass, field
import math

# Camera: 640x480, horizontal fov 1.047 rad, 0.65 m ahead of the base origin.
IMG_W, IMG_H, HFOV = 640, 480, 1.047
FOCAL = (IMG_W / 2) / math.tan(HFOV / 2)  # ~554 px
CAM_X = 0.65
# range = RANGE_K / box height (px); calibrated with Gazebo ground truth
# (tools/team/calibrate_person.py). Pinhole value for a 1.7 m person: 554*1.7.
RANGE_K = 989.1  # calibrated 2026-11-27 (tools/team/calibrate_person.py)

# Vehicle footprint (chassis 2.0 x 1.0 m, centred 0.15 m behind the origin).
HALF_WIDTH = 0.5
FRONT = 0.85
REAR = -1.15
PERSON_R = 0.25          # body radius: gap = distance to the footprint - PERSON_R
MARGIN = 0.4             # extra lateral clearance
LOOKAHEAD = 2.5          # m ahead of the front bumper that counts as "in the way"

# 360-degree 2D lidar on the chassis, 0.9 m above the ground: it sees people,
# but not the cup on its table or the parked vehicle (both lower than 0.8 m).
LIDAR_X = -0.15          # in the base frame (chassis centre)
BODY_DEPTH = 0.1         # the scan hits the near side of a body: centre is farther
MAP_RES = 0.1            # static map cells (m), odometry frame
STATIC_MAX_SPEED = 0.3   # m/s: a track faster than this is not a pillar or a wall
# Detour (Nav2 only): a person standing still in the path for DETOUR_WAIT s may
# be passed if the commanded motion keeps DETOUR_GAP from every person for the
# next DETOUR_HORIZON s, and so does Nav2's local path for DETOUR_PATH_LEN m.
# The vehicle turns about its wheel axle (AXLE_X, model frame).
STILL_SPEED = 0.2
DETOUR_WAIT = 4.0
DETOUR_GAP = 0.5
DETOUR_HORIZON = 2.0
DETOUR_PATH_LEN = 4.0
AXLE_X = 0.554


def measure(box, conf: float = 1.0):
    """Person box (x1, y1, x2, y2) -> (range m, bearing rad, left positive)."""
    x1, y1, x2, y2 = box
    h = max(1.0, y2 - y1)
    rng = RANGE_K / h
    u = (x1 + x2) / 2
    bearing = math.atan2(-(u - IMG_W / 2), FOCAL)
    return rng, bearing


def cluster_scan(ranges, angle_min, angle_inc, range_min=0.3, range_max=10.0,
                 gap=0.3, max_extent=1.2, min_points=2, with_points=False):
    """Cluster LaserScan ranges -> centres (x, y) of compact clusters, lidar frame."""
    # with_points: (x, y, [points]) per cluster, for the static-map check.
    pts = []
    for i, r in enumerate(ranges):
        if math.isfinite(r) and range_min < r < range_max * 0.99:
            a = angle_min + i * angle_inc
            pts.append((i, r * math.cos(a), r * math.sin(a)))
    clusters, cur = [], []
    for p in pts:  # neighbouring rays (one missing ray allowed) closer than gap
        if cur and (p[0] - cur[-1][0] > 2 or math.dist(p[1:], cur[-1][1:]) > gap):
            clusters.append(cur)
            cur = []
        cur.append(p)
    if cur:
        clusters.append(cur)
    n = len(ranges)  # a full turn wraps around: join the last and the first cluster
    if (len(clusters) > 1 and clusters[0][0][0] <= 1 and clusters[-1][-1][0] >= n - 2
            and math.dist(clusters[0][0][1:], clusters[-1][-1][1:]) <= gap):
        clusters[0] = clusters.pop() + clusters[0]
    out = []
    for c in clusters:
        if len(c) < min_points or math.dist(c[0][1:], c[-1][1:]) > max_extent:
            continue  # single rays (noise) and long surfaces (walls) are not people
        cx = sum(q[1] for q in c) / len(c)
        cy = sum(q[2] for q in c) / len(c)
        d = math.hypot(cx, cy)
        centre = (cx + BODY_DEPTH * cx / d, cy + BODY_DEPTH * cy / d)
        out.append((*centre, [q[1:] for q in c]) if with_points else centre)
    return out


class StaticMap:
    """Static obstacle cells, in the frame given by self.frame."""

    # Either a recorded lidar map (JSON, odometry frame, tools/team/record_static_map.py)
    # or a Nav2 occupancy map (YAML + PGM, map frame, e.g. from slam_toolbox).

    def __init__(self, cells, res=MAP_RES, frame='odom', margin=0.1):
        self.res, self.frame = res, frame
        self.cells = {tuple(c) for c in cells}
        self.reach = max(1, math.ceil(margin / res - 1e-9))   # cells around a point that count

    @classmethod
    def load(cls, path):
        # A Nav2 map is used in the map frame through AMCL, whose error reached
        # 0.2-0.4 m in turns (2026-11-28): with a 0.1 m margin pillars were then
        # taken for people. 0.25 m covers it; walking people are never static anyway.
        if str(path).endswith(('.yaml', '.yml')):
            return cls.load_occupancy(path, margin=0.25)
        import json
        d = json.load(open(path))
        return cls(d['cells'], d.get('resolution', MAP_RES))

    @classmethod
    def load_occupancy(cls, path, occupied_below=50, margin=0.25):
        """Nav2 map YAML + PGM (P5): occupied pixels -> cells in the map frame."""
        import os
        meta = {}
        for line in open(path):
            if ':' in line:
                k, v = line.split(':', 1)
                meta[k.strip()] = v.strip()
        res = float(meta['resolution'])
        ox, oy = (float(v) for v in meta['origin'].strip('[]').split(',')[:2])
        img = os.path.join(os.path.dirname(path), meta['image'])
        width, height, pixels = read_pgm(img)
        cells = set()
        for row in range(height):
            for col in range(width):
                if pixels[row * width + col] < occupied_below:
                    x = ox + (col + 0.5) * res
                    y = oy + (height - 1 - row + 0.5) * res
                    cells.add((math.floor(x / res), math.floor(y / res)))
        return cls(cells, res, frame='map', margin=margin)

    def fraction(self, points):
        """Share of points (in self.frame) on, or within margin of, a static cell."""
        if not points:
            return 0.0
        hit, r = 0, self.reach
        for x, y in points:
            i, j = math.floor(x / self.res), math.floor(y / self.res)
            near = range(-r, r + 1)
            if any((i + di, j + dj) in self.cells for di in near for dj in near):
                hit += 1
        return hit / len(points)


def read_pgm(path):
    """Binary PGM (P5, 8-bit) -> (width, height, bytes)."""
    data = open(path, 'rb').read()
    fields, pos = [], 0
    while len(fields) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        if data[pos:pos + 1] == b'#':
            pos = data.index(b'\n', pos) + 1
            continue
        end = pos
        while not data[end:end + 1].isspace():
            end += 1
        fields.append(data[pos:end])
        pos = end
    if fields[0] != b'P5':
        raise ValueError(f'{path}: not a binary PGM')
    width, height = int(fields[1]), int(fields[2])
    return width, height, data[pos + 1:pos + 1 + width * height]


def transform_2d(points, tx, ty, yaw):
    """Rotate by yaw and translate 2D points (a planar TF)."""
    c, s = math.cos(yaw), math.sin(yaw)
    return [(tx + x * c - y * s, ty + x * s + y * c) for x, y in points]


def lidar_to_odom(points, pose):
    """Lidar-frame (x, y) points -> odometry frame. pose = (x, y, yaw)."""
    px, py, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    return [(px + (LIDAR_X + x) * c - y * s, py + (LIDAR_X + x) * s + y * c)
            for x, y in points]


def to_odom(rng, bearing, pose):
    """Range/bearing from the camera -> odometry-frame (x, y). pose = (x, y, yaw)."""
    px, py, yaw = pose
    rx = CAM_X + rng * math.cos(bearing)
    ry = rng * math.sin(bearing)
    return (px + rx * math.cos(yaw) - ry * math.sin(yaw),
            py + rx * math.sin(yaw) + ry * math.cos(yaw))


class KalmanCV:
    """Constant-velocity Kalman filter, state (x, y, vx, vy)."""

    def __init__(self, x, y, t, q=0.5, r=0.15):
        self.s = [x, y, 0.0, 0.0]
        self.P = [[r * r, 0, 0, 0], [0, r * r, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
        self.t, self.q, self.r = t, q, r

    def _predict(self, dt):
        x, y, vx, vy = self.s
        self.s = [x + vx * dt, y + vy * dt, vx, vy]
        F = [[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]]
        FP = [[sum(F[i][k] * self.P[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
        self.P = [[sum(FP[i][k] * F[j][k] for k in range(4)) for j in range(4)] for i in range(4)]
        q = self.q * self.q
        for i, v in ((0, dt ** 3 / 3), (1, dt ** 3 / 3), (2, dt), (3, dt)):
            self.P[i][i] += q * v
        for a, b in ((0, 2), (1, 3)):
            self.P[a][b] += q * dt * dt / 2
            self.P[b][a] += q * dt * dt / 2

    def update(self, x, y, t):
        self._predict(max(0.0, t - self.t))
        self.t = t
        r2 = self.r * self.r
        for i, z in ((0, x), (1, y)):  # sequential scalar updates (H picks x or y)
            S = self.P[i][i] + r2
            K = [self.P[k][i] / S for k in range(4)]
            innov = z - self.s[i]
            self.s = [self.s[k] + K[k] * innov for k in range(4)]
            Pi = list(self.P[i])
            self.P = [[self.P[a][b] - K[a] * Pi[b] for b in range(4)] for a in range(4)]

    def state_at(self, t):
        x, y, vx, vy = self.s
        dt = t - self.t
        return x + vx * dt, y + vy * dt, vx, vy


@dataclass
class Track:
    tid: int
    kf: KalmanCV
    n: int = 1
    last_seen: float = 0.0
    points: list = field(default_factory=list)
    label: str = 'person'    # 'object': lidar only, not (yet) seen as a person
    source: str = 'camera'   # 'camera' or 'lidar': what gives the position
    static: bool = False     # on the static map (pillar, wall) and never seen as a person
    still_since: float | None = None   # standing still (< STILL_SPEED) since this time

    def still_for(self, now):
        return 0.0 if self.still_since is None else now - self.still_since


class PersonTracker:
    def __init__(self, gate: float = 1.0, max_age: float = 1.0, min_conf: float = 0.5,
                 lidar_gate: float = 0.8, bearing_gate: float = 0.12):
        self.tracks: dict[int, Track] = {}
        self.next_id = 1
        self.gate, self.max_age, self.min_conf = gate, max_age, min_conf
        self.lidar_gate, self.bearing_gate = lidar_gate, bearing_gate
        self.lidar_time = None

    def update(self, detections, t, pose):
        """Camera detections. With a fresh lidar scan they only label tracks."""
        lidar_fresh = self.lidar_time is not None and t - self.lidar_time < 0.5
        pts = []
        for d in detections:
            if (str(d.get('class_name', '')).lower() != 'person'
                    or float(d.get('confidence', 0)) < self.min_conf):
                continue
            rng, bearing = measure(d['bbox_xyxy'])
            tid = self._match_bearing(bearing, t, pose) if lidar_fresh else None
            if tid is not None:
                self.tracks[tid].label = 'person'
                self.tracks[tid].static = False
                continue
            pts.append(to_odom(rng, bearing, pose))
        self._associate(pts, t, self.gate, 'person', 'camera')
        return self._expire(t)

    def update_lidar(self, points, t, static=None):
        """Odometry-frame lidar cluster centres (lidar_to_odom(cluster_scan(...)))."""
        # static: one flag per point, True if that cluster lies on the static map.
        self.lidar_time = t
        self._associate(points, t, self.lidar_gate, 'object', 'lidar', static)
        return self._expire(t)

    def _match_bearing(self, bearing, t, pose):
        best, bd = None, self.bearing_gate
        for tid, tr in self.tracks.items():
            if tr.source != 'lidar' or t - tr.last_seen > 0.3:
                continue
            x, y, _, _ = tr.kf.state_at(t)
            rx, ry = to_vehicle((x, y), pose)
            if rx - CAM_X < 0.2:
                continue
            d = abs(math.atan2(ry, rx - CAM_X) - bearing)
            if d < bd:
                best, bd = tid, d
        return best

    def _associate(self, pts, t, gate, label, source, static=None):
        free = set(self.tracks)
        for k, p in enumerate(pts):  # greedy nearest-neighbour association
            best, bd = None, gate
            for tid in free:
                x, y, _, _ = self.tracks[tid].kf.state_at(t)
                d = math.dist(p, (x, y))
                if d < bd:
                    best, bd = tid, d
            if best is None:
                tr = Track(self.next_id, KalmanCV(p[0], p[1], t), last_seen=t,
                           label=label, source=source)
                self.tracks[tr.tid] = tr
                self.next_id += 1
            else:
                tr = self.tracks[best]
                tr.kf.update(p[0], p[1], t)
                tr.n += 1
                tr.last_seen = t
                if source == 'lidar':
                    tr.source = 'lidar'
                free.discard(best)
            speed = math.hypot(tr.kf.s[2], tr.kf.s[3])
            if speed < STILL_SPEED:
                tr.still_since = t if tr.still_since is None else tr.still_since
            else:
                tr.still_since = None
            if static is not None:
                # a camera-confirmed person, or anything moving, is never a static obstacle
                moving = math.hypot(tr.kf.s[2], tr.kf.s[3]) > STATIC_MAX_SPEED
                tr.static = bool(static[k]) and tr.label != 'person' and not moving
            tr.points.append((t, p[0], p[1]))

    def _expire(self, t):
        for tid in [k for k, v in self.tracks.items() if t - v.last_seen > self.max_age]:
            del self.tracks[tid]
        return list(self.tracks.values())


def in_corridor(rel_x, rel_y):
    return 0.0 <= rel_x - FRONT <= LOOKAHEAD and abs(rel_y) <= HALF_WIDTH + MARGIN


def to_vehicle(p, pose):
    px, py, yaw = pose
    dx, dy = p[0] - px, p[1] - py
    return dx * math.cos(yaw) + dy * math.sin(yaw), -dx * math.sin(yaw) + dy * math.cos(yaw)


PASS_GAP = 0.5   # approach_stop: stop if a near person is predicted closer than this


def min_predicted_gap(state, pose, speed, horizon=3.0, step=0.1):
    """Smallest body gap over the horizon: person at constant velocity, vehicle ahead at speed."""
    x, y, vx, vy = state
    px, py, yaw = pose
    best = math.inf
    k = 1
    while k * step <= horizon + 1e-9:
        tt = k * step
        vpose = (px + speed * math.cos(yaw) * tt, py + speed * math.sin(yaw) * tt, yaw)
        rx, ry = to_vehicle((x + vx * tt, y + vy * tt), vpose)
        best = min(best, footprint_distance(rx, ry) - PERSON_R)
        k += 1
    return best


def swept_min_gap(lin, ang, pose, people, horizon=DETOUR_HORIZON, step=0.1):
    """Return the smallest body gap to any person if (lin, ang) is held for horizon s."""
    # pose is the model-origin pose (x, y, yaw); the vehicle turns about its wheel
    # axle, AXLE_X ahead of the model origin.
    if not people:
        return math.inf
    px, py, yaw = pose
    ax, ay = px + AXLE_X * math.cos(yaw), py + AXLE_X * math.sin(yaw)
    best = math.inf
    k = 0
    while k * step <= horizon + 1e-9:
        mx, my = ax - AXLE_X * math.cos(yaw), ay - AXLE_X * math.sin(yaw)   # model origin
        for p in people:
            rx, ry = to_vehicle(p, (mx, my, yaw))
            best = min(best, footprint_distance(rx, ry) - PERSON_R)
        ax += lin * math.cos(yaw) * step
        ay += lin * math.sin(yaw) * step
        yaw += ang * step
        k += 1
    return best


def end_pose(lin, ang, pose, horizon=DETOUR_HORIZON, step=0.1):
    """Model-origin pose after holding (lin, ang) for horizon s (turning about the axle)."""
    px, py, yaw = pose
    ax, ay = px + AXLE_X * math.cos(yaw), py + AXLE_X * math.sin(yaw)
    for _ in range(int(round(horizon / step))):
        ax += lin * math.cos(yaw) * step
        ay += lin * math.sin(yaw) * step
        yaw += ang * step
    return ax - AXLE_X * math.cos(yaw), ay - AXLE_X * math.sin(yaw), yaw


def path_min_gap(path, pose, people, length=DETOUR_PATH_LEN):
    """Return the smallest body gap to any person along the first `length` m of path."""
    # path: wheel-axle poses (x, y, yaw) in the vehicle's axle frame, as Nav2's
    # controller publishes its local plan (base_link = the axle); pose: the
    # model-origin pose (x, y, yaw) the path is relative to.
    if not people:
        return math.inf
    px, py, yaw = pose
    ax, ay = px + AXLE_X * math.cos(yaw), py + AXLE_X * math.sin(yaw)
    c, s = math.cos(yaw), math.sin(yaw)
    best, travelled, prev = math.inf, 0.0, None
    for bx, by, byaw in path:
        if prev is not None:
            travelled += math.hypot(bx - prev[0], by - prev[1])
            if travelled > length:
                break
        prev = (bx, by)
        wx, wy, wyaw = ax + bx * c - by * s, ay + bx * s + by * c, yaw + byaw
        model = (wx - AXLE_X * math.cos(wyaw), wy - AXLE_X * math.sin(wyaw), wyaw)
        for p in people:
            best = min(best, footprint_distance(*to_vehicle(p, model)) - PERSON_R)
    return best


# Nav2 costmap layer for standing people (make_nav2_params.py --people): Nav2's
# own obstacle layer only has the lidar-visible front of a person, so its path
# came closer than the detour check allows and the detour was refused for good
# (walk-in runs, 2026-11-29). A filled disc of PEOPLE_LAYER_R around each
# standing person keeps Nav2's footprint (axle frame, 5 cm larger than the
# body) DETOUR_GAP from the person's body.
PEOPLE_LAYER_R = PERSON_R + DETOUR_GAP + 0.05
NAV2_FRONT, NAV2_REAR, NAV2_HALF = 0.35, -1.76, 0.55   # Nav2 footprint, axle frame


def people_disc_points(people, pose, radius=PEOPLE_LAYER_R, step=0.05):
    """Return points filling a disc around each person (odometry frame) for Nav2."""
    # Near the vehicle the disc is shrunk to stay 0.1 m off Nav2's footprint:
    # a disc over the footprint looks like a collision to Nav2 and stops it
    # from planning at all; then only its lidar layer has the person.
    out = []
    n = int(radius / step)
    for p in people:
        rx, ry = to_vehicle(p, pose)
        ax = rx - AXLE_X
        d = math.hypot(max(0.0, ax - NAV2_FRONT, NAV2_REAR - ax), max(0.0, abs(ry) - NAV2_HALF))
        r = min(radius, d - 0.1)
        if r <= PERSON_R:
            continue
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                if math.hypot(i * step, j * step) <= r:
                    out.append((p[0] + i * step, p[1] + j * step))
    return out


def footprint_distance(rx, ry):
    """Distance (m) from a vehicle-frame point to the vehicle footprint."""
    ex = max(0.0, rx - FRONT, REAR - rx)
    return math.hypot(ex, max(0.0, abs(ry) - HALF_WIDTH))


def assess(tracks, t, pose, speed, horizon=3.0, step=0.1, stop_ttc=2.0, min_obs=3,
           stop_radius=0.0, near_clearance=0.75, approach_stop=False, static_stop=True):
    """-> dict(risk CLEAR|SLOW|STOP, ttc, track, reason, min_gap)."""
    # The vehicle is predicted along its heading at `speed`, each person with
    # its Kalman state. near_clearance: SLOW while the gap between a person and
    # the vehicle body is smaller (SLOW does not release a STOP, see
    # CommanderLogic); 0.75 is the camera-only default (1.0 m to the footprint).
    # static_stop: a static obstacle (on the static map) in the straight corridor
    # stops the vehicle. Off when Nav2 drives: its planner goes around static
    # obstacles and the straight corridor would stop it in front of a pillar it
    # is about to pass (2026-11-28, start B); the team then only watches people.
    # approach_stop: STOP instead of SLOW when that person is also predicted to
    # come within PASS_GAP of the body in the next seconds (walking up to the
    # vehicle), not when they just walk past at a constant distance. Found with
    # the random walks: a person walking up beside the path was within 0.6 m
    # while the lidar team still crept forward at half speed (2026-11-27, R1).
    worst = {'risk': 'CLEAR', 'ttc': None, 'track': None, 'reason': 'no person near the path'}
    rank = {'CLEAR': 0, 'SLOW': 1, 'STOP': 2}

    def take(risk, ttc, tid, reason, still=None):
        nonlocal worst, blocking_moving, blocking_still
        # still: True/False for a person (standing for DETOUR_WAIT s or not)
        if still is not None and risk != 'CLEAR':
            if still:
                blocking_still += 1
            else:
                blocking_moving += 1
        sooner = (risk == worst['risk'] and ttc is not None
                  and (worst['ttc'] is None or ttc < worst['ttc']))
        if rank[risk] > rank[worst['risk']] or sooner:
            worst = {'risk': risk, 'ttc': ttc, 'track': tid, 'reason': reason}

    px, py, yaw = pose
    min_gap = None
    people, blocking_moving, blocking_still = [], 0, 0
    for tr in tracks:
        x, y, vx, vy = tr.kf.state_at(t)
        if getattr(tr, 'still_since', None) is not None:
            # standing (below STILL_SPEED): the filter's velocity is noise, and
            # taken at face value it walks the person into the body and stops
            # the vehicle beside them for good (2026-11-29, walk-in scenario)
            vx = vy = 0.0
        rx, ry = to_vehicle((x, y), pose)
        static = getattr(tr, 'static', False)
        name = f"{'obstacle' if static else getattr(tr, 'label', 'person')} {tr.tid}"
        still = None if static else (
            getattr(tr, 'still_for', lambda now: 0.0)(t) >= DETOUR_WAIT and tr.n >= min_obs)
        dist = footprint_distance(rx, ry)
        gap = dist - PERSON_R
        if not static:
            min_gap = gap if min_gap is None else min(min_gap, gap)
            people.append((x, y))
        elif not static_stop:
            continue
        if in_corridor(rx, ry):
            take('STOP', 0.0, tr.tid, f'{name} is in the path {rx - FRONT:.1f} m ahead', still)
            continue
        if static:  # a pillar or a wall beside the path does not walk into it
            continue
        # Conservative mode: stop whenever a person is this close, wherever.
        if dist < stop_radius:
            take('STOP', None, tr.tid, f'{name} within {dist:.1f} m (stop radius)', still)
            continue
        if tr.n < min_obs:  # too new to trust a velocity: be conservative
            if dist < 3.0:
                take('SLOW', None, tr.tid, f'new {name} {dist:.1f} m away, velocity unknown',
                     False)
            continue
        ttc = None
        k = 1
        while k * step <= horizon + 1e-9:
            tt = k * step
            vxv, vyv = px + speed * math.cos(yaw) * tt, py + speed * math.sin(yaw) * tt
            prx, pry = to_vehicle((x + vx * tt, y + vy * tt), (vxv, vyv, yaw))
            if in_corridor(prx, pry):
                ttc = round(tt, 1)
                break
            k += 1
        if ttc is not None and ttc <= stop_ttc:
            take('STOP', ttc, tr.tid, f'{name} predicted in the path in {ttc:.1f} s', still)
        elif ttc is not None:
            take('SLOW', ttc, tr.tid, f'{name} may enter the path in {ttc:.1f} s', still)
        elif gap < near_clearance:
            ahead = (min_predicted_gap((x, y, vx, vy), pose, speed, horizon, step)
                     if approach_stop else gap)
            if ahead < min(gap, PASS_GAP):
                take('STOP', None, tr.tid,
                     f'{name} {max(0.0, gap):.1f} m away, coming to {max(0.0, ahead):.1f} m',
                     still)
            else:
                take('SLOW', None, tr.tid, f'{name} {max(0.0, gap):.1f} m from the vehicle',
                     still)
    worst['min_gap'] = None if min_gap is None else round(min_gap, 2)
    # Only people standing still for DETOUR_WAIT s stop or slow the vehicle: a
    # planner may take it around them (CommanderLogic(detour=True) checks the
    # motion and the path). SLOW counts too: it does not release a held STOP, and
    # a person standing within near_clearance would otherwise hold it for good.
    worst['detour_possible'] = (worst['risk'] != 'CLEAR' and blocking_still > 0
                                and blocking_moving == 0 and worst['reason'].split()[0] != 'new')
    worst['people'] = [[round(x, 3), round(y, 3)] for x, y in people]
    worst['pose'] = [round(v, 4) for v in pose]
    return worst


class CommanderLogic:
    """Base command + prediction -> final command, with reasons."""

    # After a STOP the vehicle only moves again once the prediction has been
    # CLEAR for clear_hold seconds; SLOW does not release a STOP. Without it the
    # vehicle resumed at half speed while a person who had just left the path
    # was still ~0.6 m away (scenario S4, 2026-11-27).

    def __init__(self, stale_after: float = 0.5, slow_factor: float = 0.5,
                 clear_hold: float = 1.0, detour: bool = False):
        self.stale_after, self.slow_factor, self.clear_hold = stale_after, slow_factor, clear_hold
        self.detour = detour
        self.mode = 'STOP'
        self.reason = 'no prediction yet'
        self.clear_since = None
        self.detour_check = None   # last detour evaluation (for the log)

    def decide(self, lin, ang, prediction, pred_time, now, path=None):
        # path: Nav2's local plan as wheel-axle poses in the axle frame (see
        # path_min_gap), or None when there is none (fresh) to check against.
        if prediction is None or now - pred_time > self.stale_after:
            mode, reason = 'STOP', 'prediction missing or stale (fail-safe)'
        else:
            mode, reason = prediction['risk'], prediction['reason']
        if mode == 'CLEAR':
            self.clear_since = now if self.clear_since is None else self.clear_since
        else:
            self.clear_since = None
        if self.mode == 'STOP' and mode != 'STOP':
            held = self.clear_since is not None and now - self.clear_since >= self.clear_hold
            if not held:
                mode = 'STOP'
                reason = f'holding stop until clear for {self.clear_hold:.0f} s ({reason})'
        if (mode == 'STOP' and self.detour and prediction and prediction.get('detour_possible')
                and (abs(lin) > 1e-3 or abs(ang) > 1e-3)):
            gap = swept_min_gap(lin * self.slow_factor, ang, prediction['pose'],
                                prediction['people'])
            if path:
                # where the motion goes after the horizon: along Nav2's path. Its
                # controller turns gently at first, so after 2 s the vehicle may
                # still point at the person although the path bends around them;
                # the heading rule below refused that and left the vehicle stuck
                # (2026-11-29, walk-in scenario).
                path_gap = path_min_gap(path, prediction['pose'], prediction['people'])
                ahead_ok = path_gap >= DETOUR_GAP
                if not ahead_ok:
                    reason = f'{reason}; Nav2 path passes {max(0.0, path_gap):.1f} m from a person'
            else:
                # around, not towards: driving (not only turning) is allowed once the
                # heading after the horizon no longer points at anyone. Driving straight
                # at a person 1.2 m away kept 0.65 m over 2 s and was let through by the
                # gap check alone (first version).
                after = end_pose(lin * self.slow_factor, ang, prediction['pose'])
                ahead_ok = abs(lin) < 0.05 or not any(
                    in_corridor(*to_vehicle(p, after)) for p in prediction['people'])
            self.detour_check = {'t': now, 'swept_gap': round(min(gap, 99.0), 2),
                                 'path_gap': round(path_gap, 2) if path else None,
                                 'path_poses': len(path) if path else 0,
                                 'ok': bool(gap >= DETOUR_GAP and ahead_ok)}
            if gap >= DETOUR_GAP and ahead_ok:
                mode = 'DETOUR'
                reason = f'around a person standing in the path (keeps {gap:.1f} m)'
                if path:
                    reason = f'{reason[:-1]}, {path_gap:.1f} m along the Nav2 path)'
        if (self.detour and mode in ('CLEAR', 'SLOW') and prediction
                and prediction.get('people') and prediction.get('pose')):
            # SLOW halves the forward speed but keeps any turn, and the straight-
            # ahead prediction does not see a turn: Nav2's spin recovery swung the
            # 2.1 m body about the axle to 0.49 m of a person standing by the rear
            # (2026-11-29, walk-in with the people layer). Stop a command whose
            # swept body comes within PASS_GAP of a person and closer than now;
            # moving away stays allowed.
            scale = 1.0 if mode == 'CLEAR' else self.slow_factor
            people, vpose = prediction['people'], prediction['pose']
            now_gap = swept_min_gap(0.0, 0.0, vpose, people, horizon=0.0)
            ahead = swept_min_gap(lin * scale, ang, vpose, people)
            if ahead < min(now_gap, PASS_GAP) - 0.01:
                mode = 'STOP'
                reason = (f'commanded motion: swept body would come to '
                          f'{max(0.0, ahead):.1f} m of a person')
        changed = (mode != self.mode)
        self.mode, self.reason = mode, reason
        if mode == 'STOP':
            return 0.0, 0.0, changed
        if mode == 'DETOUR':
            return lin * self.slow_factor, ang, changed
        if mode == 'SLOW':
            return lin * self.slow_factor, ang, changed
        return lin, ang, changed
