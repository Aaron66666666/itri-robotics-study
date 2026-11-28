"""Unit tests for the vehicle team logic (Tracker / Predictor / Commander)."""

import math

from robot_control.team_logic import (assess, AXLE_X, BODY_DEPTH, cluster_scan, CommanderLogic,
                                      DETOUR_WAIT, FRONT, in_corridor, KalmanCV, lidar_to_odom,
                                      LIDAR_X, measure, path_min_gap, people_disc_points,
                                      PEOPLE_LAYER_R, PersonTracker, RANGE_K, StaticMap,
                                      swept_min_gap, to_odom, transform_2d)


def person(box, conf=0.9):
    return {'class_name': 'person', 'confidence': conf, 'bbox_xyxy': box}


def tracked(points, step=0.1):
    """Feed a tracker (x, y) odometry-frame points with the pose at the origin."""
    tr = PersonTracker()
    for i, (x, y) in enumerate(points):
        rng = math.hypot(x - 0.65, y)
        bearing = math.atan2(y, x - 0.65)
        h = RANGE_K / rng
        u = 320 - math.tan(bearing) * 554.256
        tr.update([person([u - 20, 100, u + 20, 100 + h])], i * step, (0.0, 0.0, 0.0))
    return tr, len(points) * step - step


def test_measure_and_projection():
    rng, bearing = measure([300, 100, 340, 200])
    assert abs(rng - RANGE_K / 100) < 1e-9 and abs(bearing) < 1e-9
    _, left = measure([100, 100, 140, 200])
    assert left > 0                                  # left of the image = +y
    x, y = to_odom(2.0, 0.0, (1.0, 2.0, math.pi / 2))
    assert abs(x - 1.0) < 1e-9 and abs(y - (2.0 + 2.65)) < 1e-9


def test_kalman_estimates_velocity():
    kf = KalmanCV(0.0, 0.0, 0.0)
    for i in range(1, 21):
        kf.update(0.0, 1.0 * i * 0.1, i * 0.1)
    _, _, vx, vy = kf.state_at(2.0)
    assert abs(vx) < 0.15 and abs(vy - 1.0) < 0.15


def test_tracker_keeps_ids_and_drops_old_tracks():
    tr = PersonTracker()
    pose = (0.0, 0.0, 0.0)
    a, b = person([100, 100, 140, 250]), person([500, 100, 540, 250])
    tr.update([a, b], 0.0, pose)
    tr.update([a, b], 0.1, pose)
    assert sorted(t.n for t in tr.tracks.values()) == [2, 2]
    tr.update([], 2.0, pose)
    assert tr.tracks == {}
    tr.update([{'class_name': 'cup', 'confidence': 0.9, 'bbox_xyxy': [0, 0, 10, 10]}], 2.1, pose)
    assert tr.tracks == {}


def test_assess_risk_by_motion():
    pose = (0.0, 0.0, 0.0)
    # standing at the side of the path: clear
    side, t = tracked([(3.5, 2.0)] * 6)
    assert assess(side.tracks.values(), t, pose, 0.05)['risk'] == 'CLEAR'
    # walking parallel to the path, 1.8 m to the side: clear
    par, t = tracked([(4.0 - 0.05 * i, 1.8) for i in range(10)])
    assert assess(par.tracks.values(), t, pose, 0.05)['risk'] == 'CLEAR'
    # crossing towards the path 2.0 m ahead: stop before the person is in the path
    cross, t = tracked([(FRONT + 1.5, 2.4 - 0.08 * i) for i in range(10)])
    r = assess(cross.tracks.values(), t, pose, 0.05)
    assert r['risk'] == 'STOP' and r['ttc'] is not None and r['ttc'] > 0
    # already in the path ahead
    front, t = tracked([(FRONT + 1.0, 0.1)] * 4)
    assert assess(front.tracks.values(), t, pose, 0.05)['risk'] == 'STOP'
    # a person seen only once, close by: slow (velocity unknown)
    new, t = tracked([(2.5, 1.6)])
    assert assess(new.tracks.values(), t, pose, 0.05)['risk'] == 'SLOW'


def test_corridor():
    assert in_corridor(FRONT + 0.5, 0.0) and not in_corridor(FRONT + 0.5, 1.5)
    assert not in_corridor(0.0, 0.0)                    # behind the front bumper


def test_commander_modes_and_failsafe():
    c = CommanderLogic(clear_hold=0.0)
    assert c.decide(0.1, 0.2, None, 0.0, 1.0)[:2] == (0.0, 0.0)          # no prediction
    assert c.decide(0.1, 0.2, {'risk': 'CLEAR', 'reason': ''}, 1.0, 1.0)[:2] == (0.1, 0.2)
    assert c.decide(0.1, 0.2, {'risk': 'SLOW', 'reason': ''}, 1.0, 1.0)[:2] == (0.05, 0.2)
    assert c.decide(0.1, 0.2, {'risk': 'STOP', 'reason': ''}, 1.0, 1.0)[:2] == (0.0, 0.0)
    assert c.decide(0.1, 0.2, {'risk': 'CLEAR', 'reason': ''}, 1.0, 1.6)[:2] == (0.0, 0.0)  # stale


def test_stop_radius_conservative_mode():
    pose = (0.0, 0.0, 0.0)
    side, t = tracked([(FRONT + 0.5, 1.3)] * 5)          # 0.8 m beside the path, not in it
    assert assess(side.tracks.values(), t, pose, 0.05)['risk'] != 'STOP'
    assert assess(side.tracks.values(), t, pose, 0.05, stop_radius=1.0)['risk'] == 'STOP'


def test_commander_holds_stop_until_clear():
    c = CommanderLogic(clear_hold=1.0)
    stop, slow, clear = ({'risk': r, 'reason': ''} for r in ('STOP', 'SLOW', 'CLEAR'))
    assert c.decide(0.1, 0.0, stop, 0.0, 0.0)[0] == 0.0
    assert c.decide(0.1, 0.0, slow, 0.1, 0.1)[0] == 0.0       # SLOW does not release a stop
    assert c.decide(0.1, 0.0, clear, 0.2, 0.2)[0] == 0.0      # clear, but not for 1 s yet
    assert c.decide(0.1, 0.0, clear, 1.2, 1.25)[0] == 0.1     # clear for 1 s: move again


N_RAYS = 720
INC = 2 * math.pi / N_RAYS


def ray(angle):
    return int(round((angle + math.pi) / INC)) % N_RAYS


def scan_with(*objects):
    """objects: (range m, bearing rad, angular half width rad) or ('wall', i0, i1, r)."""
    ranges = [math.inf] * N_RAYS
    for o in objects:
        if o[0] == 'wall':
            for i in range(o[1], o[2]):
                ranges[i] = o[3]
            continue
        rng, bearing, half = o
        for k in range(-int(half / INC), int(half / INC) + 1):
            ranges[ray(bearing + k * INC)] = rng
    return ranges


def test_cluster_scan_people_not_walls_or_noise():
    ranges = scan_with((2.0, math.pi / 2, 0.1), ('wall', 100, 200, 3.0))
    ranges[300] = 1.0                                     # one stray ray
    pts = cluster_scan(ranges, -math.pi, INC)
    assert len(pts) == 1
    x, y = pts[0]
    assert abs(x) < 0.05 and abs(y - (2.0 + BODY_DEPTH)) < 0.05
    behind = cluster_scan(scan_with((3.0, math.pi, 0.06)), -math.pi, INC)  # wraps around
    assert len(behind) == 1 and abs(behind[0][0] + 3.0 + BODY_DEPTH) < 0.05


def test_lidar_positions_camera_labels():
    tr = PersonTracker()
    pose = (0.0, 0.0, 0.0)
    for i in range(3):                       # someone 3 m ahead, seen by the lidar
        tr.update_lidar(lidar_to_odom([(3.0 - LIDAR_X, 0.0)], pose), i * 0.1)
    (track,) = tr.tracks.values()
    assert track.label == 'object' and track.source == 'lidar'
    # the camera sees a person at that bearing (its range estimate is off): label only
    tr.update([person([300, 100, 340, 100 + RANGE_K / 2.0])], 0.25, pose)
    assert list(tr.tracks) == [track.tid] and track.label == 'person'
    x, _, _, _ = track.kf.state_at(0.25)
    assert abs(x - 3.0) < 0.1                # position still from the lidar
    # without a fresh scan the camera position is used, as in the camera-only team
    tr.update([person([100, 100, 140, 250])], 2.0, pose)
    assert [t.source for t in tr.tracks.values()] == ['camera']


def lidar_tracked(x, y, n=5):
    tr = PersonTracker()
    for i in range(n):
        tr.update_lidar([(x, y)], i * 0.1)
    return tr, (n - 1) * 0.1


def test_near_clearance_beside_and_behind_the_vehicle():
    pose = (0.0, 0.0, 0.0)
    beside, t = lidar_tracked(0.0, 1.2)      # beside the body: gap 0.45 m
    r = assess(beside.tracks.values(), t, pose, 0.05, near_clearance=1.0)
    assert r['risk'] == 'SLOW' and abs(r['min_gap'] - 0.45) < 0.01
    far, t = lidar_tracked(0.0, 2.0)         # gap 1.25 m
    assert assess(far.tracks.values(), t, pose, 0.05, near_clearance=1.0)['risk'] == 'CLEAR'
    behind, t = lidar_tracked(-3.0, 0.0)     # 1.85 m behind the rear bumper
    r = assess(behind.tracks.values(), t, pose, 0.05, near_clearance=1.0)
    assert r['risk'] == 'CLEAR' and abs(r['min_gap'] - 1.6) < 0.01
    # the camera-only default (gap 0.75) is the earlier rule (1.0 m to the footprint)
    mid, t = lidar_tracked(0.0, 1.6)         # gap 0.85 m
    assert assess(mid.tracks.values(), t, pose, 0.05)['risk'] == 'CLEAR'
    assert assess(mid.tracks.values(), t, pose, 0.05, near_clearance=1.0)['risk'] == 'SLOW'


def test_stop_is_kept_while_a_person_is_near():
    c = CommanderLogic(clear_hold=1.0)
    pose = (0.0, 0.0, 0.0)
    front, t = lidar_tracked(FRONT + 0.5, 0.0)
    beside, _ = lidar_tracked(0.0, 1.2)
    stop = assess(front.tracks.values(), t, pose, 0.05, near_clearance=1.0)
    near = assess(beside.tracks.values(), t, pose, 0.05, near_clearance=1.0)
    assert c.decide(0.1, 0.0, stop, 0.0, 0.0)[0] == 0.0
    for k in range(1, 30):                   # left the path but still 0.45 m away
        assert c.decide(0.1, 0.0, near, k * 0.1, k * 0.1)[0] == 0.0


def test_approach_stop_only_for_people_walking_up_to_the_vehicle():
    pose = (0.0, 0.0, 0.0)

    def walker(x0, y0, vx, vy, n=8):
        tr = PersonTracker()
        for i in range(n):
            tr.update_lidar([(x0 + vx * i * 0.1, y0 + vy * i * 0.1)], i * 0.1)
        return tr, (n - 1) * 0.1
    # walking towards the vehicle 1.0 m beside its axis (passes 0.25 m from the body)
    up, t = walker(2.1, 1.0, -0.5, 0.0, n=12)
    assert assess(up.tracks.values(), t, pose, 0.05, near_clearance=1.0)['risk'] == 'SLOW'
    assert assess(up.tracks.values(), t, pose, 0.05, near_clearance=1.0,
                  approach_stop=True)['risk'] == 'STOP'
    # walking past 1.4 m beside the axis (0.65 m from the body all the way): only slow
    past, t = walker(1.4, 1.4, -0.4, 0.0, n=12)
    assert assess(past.tracks.values(), t, pose, 0.05, near_clearance=1.0,
                  approach_stop=True)['risk'] == 'SLOW'


def test_standing_person_beside_the_path_does_not_stop_the_vehicle():
    # A person standing ~0.6 m beside the body: the tracker's velocity for them is
    # noise (here a 0.05 m/s drift towards the vehicle, below STILL_SPEED). Taken
    # at face value it predicts them walking into the body and stops the vehicle
    # for good; that left it stuck next to a standing person after a detour
    # (2026-11-29, walk-in scenario). A standing person is predicted standing.
    pose = (0.0, 0.0, 0.0)
    tr = PersonTracker()
    for i in range(30):
        tr.update_lidar([(0.0, 1.45 - 0.005 * i)], i * 0.1)
    track = next(iter(tr.tracks.values()))
    assert track.still_since is not None
    r = assess(tr.tracks.values(), 2.9, pose, 0.05, near_clearance=0.75, approach_stop=True)
    assert r['risk'] == 'SLOW', r['reason']


def test_static_map_obstacles_are_not_people():
    pose = (0.0, 0.0, 0.0)
    pillar = (0.0, 1.0)                      # beside the vehicle, gap 0.25 m
    smap = StaticMap([(0, 9), (0, 10), (-1, 10)])
    assert smap.fraction([(0.02, 0.95), (0.05, 1.01)]) == 1.0
    assert smap.fraction([(3.0, 3.0)]) == 0.0
    tr = PersonTracker()
    for i in range(5):
        tr.update_lidar([pillar], i * 0.1, static=[True])
    r = assess(tr.tracks.values(), 0.4, pose, 0.05, near_clearance=1.0, approach_stop=True)
    assert r['risk'] == 'CLEAR' and r['min_gap'] is None
    # the same place without the map: a possible person 0.25 m away
    tr2 = PersonTracker()
    for i in range(5):
        tr2.update_lidar([pillar], i * 0.1)
    assert assess(tr2.tracks.values(), 0.4, pose, 0.05, near_clearance=1.0)['risk'] == 'SLOW'
    # a static obstacle in the path still stops the vehicle
    tr3 = PersonTracker()
    for i in range(5):
        tr3.update_lidar([(FRONT + 0.8, 0.0)], i * 0.1, static=[True])
    assert assess(tr3.tracks.values(), 0.4, pose, 0.05)['risk'] == 'STOP'
    # a track the camera confirmed as a person is never static
    tr4 = PersonTracker()
    for i in range(3):
        tr4.update_lidar(lidar_to_odom([(3.0 - LIDAR_X, 0.0)], pose), i * 0.1, static=[True])
    tr4.update([person([300, 100, 340, 100 + RANGE_K / 2.0])], 0.25, pose)
    tr4.update_lidar(lidar_to_odom([(3.0 - LIDAR_X, 0.0)], pose), 0.3, static=[True])
    assert [t.static for t in tr4.tracks.values()] == [False]


def test_occupancy_map_from_nav2_files(tmp_path):
    # 4 x 3 map, 0.5 m cells, origin (-1, -1): one occupied pixel (black) at
    # row 0 / col 3 -> centre (-1 + 3.5 * 0.5, -1 + (3 - 1 - 0 + 0.5) * 0.5) = (0.75, 0.25)
    pixels = bytes([254, 254, 254, 0, 254, 254, 254, 254, 205, 205, 254, 254])
    (tmp_path / 'm.pgm').write_bytes(b'P5\n# test\n4 3\n255\n' + pixels)
    (tmp_path / 'm.yaml').write_text('image: m.pgm\nresolution: 0.5\norigin: [-1.0, -1.0, 0]\n')
    smap = StaticMap.load(str(tmp_path / 'm.yaml'))
    assert smap.frame == 'map' and len(smap.cells) == 1
    assert smap.fraction([(0.7, 0.3)]) == 1.0
    assert smap.fraction([(-0.9, -0.9)]) == 0.0
    x, y = transform_2d([(1.0, 0.0)], 0.5, 0.0, math.pi / 2)[0]
    assert abs(x - 0.5) < 1e-9 and abs(y - 1.0) < 1e-9


def test_static_obstacle_in_path_is_left_to_nav2_when_asked():
    pose = (0.0, 0.0, 0.0)
    tr = PersonTracker()
    for i in range(5):
        tr.update_lidar([(FRONT + 0.8, 0.0)], i * 0.1, static=[True])
    assert assess(tr.tracks.values(), 0.4, pose, 0.05)['risk'] == 'STOP'
    assert assess(tr.tracks.values(), 0.4, pose, 0.05, static_stop=False)['risk'] == 'CLEAR'
    person = PersonTracker()                 # a person in the path still stops
    for i in range(5):
        person.update_lidar([(FRONT + 0.8, 0.0)], i * 0.1, static=[False])
    assert assess(person.tracks.values(), 0.4, pose, 0.05, static_stop=False)['risk'] == 'STOP'


def test_a_moving_object_on_the_map_is_not_static():
    tr = PersonTracker()
    for i in range(10):                      # walks at 0.8 m/s through mapped cells
        tr.update_lidar([(2.0, 1.0 - 0.08 * i)], i * 0.1, static=[True])
    assert [t.static for t in tr.tracks.values()] == [False]


def test_swept_gap_follows_the_commanded_motion():
    pose = (0.0, 0.0, 0.0)
    person = [(FRONT + 1.0, 0.0)]                       # 1 m in front of the bumper
    assert swept_min_gap(0.0, 0.0, pose, person) > 0.7  # standing still: gap 0.75
    assert swept_min_gap(0.3, 0.0, pose, person) < 0.2  # driving at it
    assert swept_min_gap(0.0, 0.5, pose, person) > 0.4  # turning in place instead
    # it turns about the front wheel axle: turning right swings the long rear to
    # the left, into a person standing beside the rear-left corner
    rear_left = [(-1.0, 1.2)]
    assert swept_min_gap(0.0, -0.5, pose, rear_left) < 0.0
    assert swept_min_gap(0.0, 0.5, pose, rear_left) > 0.0


def test_detour_only_around_a_person_standing_still():
    pose = (0.0, 0.0, 0.0)
    tr = PersonTracker()
    n = int((DETOUR_WAIT + 1.0) / 0.1)
    for i in range(n):                                   # stands 1.2 m ahead, in the path
        tr.update_lidar([(FRONT + 1.2, 0.3)], i * 0.1)
    t = (n - 1) * 0.1
    r = assess(tr.tracks.values(), t, pose, 0.0, near_clearance=1.0)
    assert r['risk'] == 'STOP' and r['detour_possible']
    c = CommanderLogic(detour=True)
    c.mode = 'STOP'
    lin, ang, _ = c.decide(0.3, 0.0, r, t, t)           # straight at the person: no
    assert (lin, ang) == (0.0, 0.0)
    lin, ang, _ = c.decide(0.0, -0.5, r, t, t)          # turning away in place: allowed
    assert c.mode == 'DETOUR' and ang == -0.5
    fresh = PersonTracker()                              # just arrived: wait first
    for i in range(5):
        fresh.update_lidar([(FRONT + 1.2, 0.3)], i * 0.1)
    assert not assess(fresh.tracks.values(), 0.4, pose, 0.0)['detour_possible']
    assert CommanderLogic().detour is False              # off unless asked (camera controller)


def standing(point, seconds=DETOUR_WAIT + 1.0):
    """Tracker with one person standing at an odometry-frame point for `seconds`."""
    tr = PersonTracker()
    n = int(seconds / 0.1)
    for i in range(n):
        tr.update_lidar([point], i * 0.1)
    return tr, (n - 1) * 0.1


def axle_path(side, length=4.0, bend=1.5, step=0.05):
    """Return a path shifting `side` m to the left over `bend` m, then straight."""
    # as Nav2's controller publishes it: wheel-axle poses (x, y, yaw), axle frame
    pts = []
    for k in range(int(round(length / step)) + 1):
        x = k * step
        s = min(x / bend, 1.0)
        slope = side * (6 * s - 6 * s * s) / bend if x < bend else 0.0
        pts.append((x, side * (3 * s * s - 2 * s ** 3), math.atan(slope)))
    return pts


def test_detour_follows_the_nav2_path_around_a_standing_person():
    # Walk-in run 2026-11-29 (fix 2), Gazebo truth: wheel axle (-0.916, 4.507),
    # yaw 0.057, person standing at (1.0, 4.0), 1.6 m ahead and 0.6 m to the right
    # in the straight corridor. Nav2's path bends left around them, but its
    # controller first turns gently (0.05 rad/s), so after 2 s the vehicle still
    # points at the person and the "heading clear" rule refused the detour: stuck
    # for 150 s. The check now follows Nav2's path instead.
    yaw = 0.057
    pose = (-0.916 - AXLE_X * math.cos(yaw), 4.507 - AXLE_X * math.sin(yaw), yaw)
    tr, t = standing((1.0, 4.0))
    r = assess(tr.tracks.values(), t, pose, 0.0, near_clearance=0.75, approach_stop=True,
               static_stop=False)
    assert r['risk'] == 'STOP' and r['detour_possible']
    around, through = axle_path(0.75), axle_path(0.0)
    assert path_min_gap(around, r['pose'], r['people']) > 0.5
    assert path_min_gap(through, r['pose'], r['people']) < 0.0
    c = CommanderLogic(detour=True)
    c.mode = 'STOP'
    assert c.decide(0.3, 0.05, r, t, t)[:2] == (0.0, 0.0)        # no path: as before
    lin, ang, _ = c.decide(0.3, 0.05, r, t, t, path=around)
    assert c.mode == 'DETOUR' and (lin, ang) == (0.15, 0.05), c.reason
    # a path through the person is refused even when the turn itself is clear
    c.mode = 'STOP'
    assert c.decide(0.3, 0.3, r, t, t, path=through)[:2] == (0.0, 0.0)
    assert c.mode == 'STOP' and 'Nav2 path' in c.reason, c.reason


def test_detour_releases_a_held_stop_beside_a_standing_person():
    # After a stop, SLOW does not release it (scenario S4). With a person standing
    # 0.55 m beside the body that is a dead end: they stay within near_clearance,
    # so the prediction never turns CLEAR. A detour past them is allowed when the
    # path keeps DETOUR_GAP; a person walking there still holds the stop.
    pose = (0.0, 0.0, 0.0)
    tr, t = standing((0.0, 1.3))
    r = assess(tr.tracks.values(), t, pose, 0.0, near_clearance=0.75, approach_stop=True)
    assert r['risk'] == 'SLOW' and r['detour_possible'], r
    c = CommanderLogic(detour=True)
    c.mode = 'STOP'
    lin, _, _ = c.decide(0.3, 0.0, r, t, t, path=axle_path(0.0))
    assert c.mode == 'DETOUR' and lin == 0.15, c.reason
    walker_tr = PersonTracker()
    for i in range(30):                                  # walking past at 0.5 m/s
        walker_tr.update_lidar([(-1.5 + 0.05 * i, 1.3)], i * 0.1)
    r = assess(walker_tr.tracks.values(), 2.9, pose, 0.0, near_clearance=0.75,
               approach_stop=True)
    assert r['risk'] == 'SLOW' and not r['detour_possible'], r
    c.mode = 'STOP'
    assert c.decide(0.3, 0.0, r, 2.9, 2.9, path=axle_path(0.0))[:2] == (0.0, 0.0)


def test_people_layer_disc_keeps_nav2_at_the_detour_gap():
    # Nav2 marks only the lidar-visible front of a standing person, so its path
    # came within the team's 0.5 m and the detour was refused for good (walk-in
    # runs, 2026-11-29: path gap -0.05 to -0.25 m). The team gives Nav2 a filled
    # disc around each standing person instead, shrunk near the vehicle so Nav2
    # never sees the vehicle itself in collision.
    pose = (0.0, 0.0, 0.0)
    far = people_disc_points([(4.0, 0.0)], pose)
    assert far and max(math.hypot(x - 4.0, y) for x, y in far) <= PEOPLE_LAYER_R + 1e-9
    assert min(math.hypot(x - 4.0, y) for x, y in far) < 0.05          # filled, not a ring
    assert PEOPLE_LAYER_R - 0.25 >= 0.5                                # person radius + gap
    # 0.7 m beside the axle-frame footprint (half width 0.55): shrunk to 0.6 m
    near = people_disc_points([(0.0, 1.25)], pose)
    assert near and max(math.hypot(x, y - 1.25) for x, y in near) <= 0.6 + 1e-9
    assert people_disc_points([(0.0, 0.9)], pose) == []                # touching: left out
    assert people_disc_points([], pose) == []


def test_turning_the_long_body_towards_a_near_person_is_stopped():
    # SLOW halves the forward speed but kept any turn. Nav2's spin recovery then
    # swung the 2.1 m body about the axle towards a person standing 0.6 m from
    # the rear corner, to 0.49 m (walk-in run with the people layer, 2026-11-29,
    # walkin_w_people_5). With Nav2 driving (detour on), a command whose swept
    # body comes within PASS_GAP of a person, and closer than now, is stopped.
    pose = (0.0, 0.0, 0.0)
    tr, t = standing((-1.0, -1.35))                        # 0.6 m right of the rear
    r = assess(tr.tracks.values(), t, pose, 0.0, near_clearance=0.75, approach_stop=True)
    assert r['risk'] == 'SLOW', r['reason']
    c = CommanderLogic(detour=True)
    c.mode = 'SLOW'
    assert c.decide(0.0, 0.5, r, t, t)[:2] == (0.0, 0.0)   # left: the rear swings right
    assert c.mode == 'STOP' and 'swept' in c.reason, c.reason
    c = CommanderLogic(detour=True)
    c.mode = 'SLOW'
    assert c.decide(0.0, -0.5, r, t, t)[:2] == (0.0, -0.5)  # right: the rear swings away
    c = CommanderLogic()                                    # camera controller: unchanged
    c.mode = 'SLOW'
    assert c.decide(0.0, 0.5, r, t, t)[:2] == (0.0, 0.5)
