#!/usr/bin/env python3
"""Can the arm load the vehicle? The checks of docs/plan_factory.md, stage D, that need the simulation.

  feasibility.py OUT.json [together] [ride] [camera]        (scripts/feasibility.sh opens the cell and runs this)

  together   the arm's controllers and the vehicle's navigation in one Gazebo: one move each, alone and at the same time,
             and how fast the simulation runs compared with real time
  ride       the bottle on the tray while the vehicle drives more than 10 m and brakes hard once: how far it slides,
             and whether the scale feels it all the time
  camera     20 random places on the tray of the parked vehicle, for the bottle and the cup: camera against Gazebo
"""
import json
import math
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'any_site/scripts')]
from scene import Scene, from_vehicle, on_vehicle, put  # noqa: E402
from site_data import Site  # noqa: E402
from robot_agent.nav2_vehicle import Nav2Vehicle  # noqa: E402

ARM = ['bash', str(HERE.parent / 'tm5s_gazebo_pick_place/scripts/run_pick_place.sh'), '--stage', 'joints']


def arm_moves():
    """Three joint goals with MoveIt, as in the arm's own project; True = all reached"""
    return subprocess.run(ARM, capture_output=True, text=True, timeout=300).returncode == 0


def together(scene, vehicle, go):
    t0, w0 = scene.now['t'], time.time()
    arm_alone, vehicle_alone, both = arm_moves(), go('shelf'), {}
    other = threading.Thread(target=lambda: both.update(arm=arm_moves()))
    other.start()
    both['vehicle'] = go('arm')
    other.join()
    return {'arm_alone': arm_alone, 'vehicle_alone': vehicle_alone, 'at_the_same_time': both,
            'simulation_speed': round((scene.now['t'] - t0) / (time.time() - w0), 2)}


def ride(scene, vehicle, go):
    from geometry_msgs.msg import WrenchStamped
    go('arm')
    put('bottle', *from_vehicle(0.0, 0.0, scene.now['vehicle_blue']))
    time.sleep(1.5)
    forces = []
    vehicle.node.create_subscription(WrenchStamped, '/vehicle_blue/tray_load', lambda m: forces.append(abs(m.wrench.force.z)), 10)
    scene.take()
    began = on_vehicle(scene.now['bottle'], scene.now['vehicle_blue'])
    threading.Timer(7.0, vehicle.stop).start()                   # the hard brake, on the first leg
    braked = not go('packing')
    legs = [go(p) for p in ('packing', 'shelf', 'arm')]
    time.sleep(1.0)
    path = [r for r in scene.take() if 'bottle' in r and 'vehicle_blue' in r]
    slid = [math.dist(on_vehicle(r['bottle'], r['vehicle_blue']), began) for r in path]
    at = [(r['vehicle_blue']['x'], r['vehicle_blue']['y']) for r in path]
    half = [sum(forces[i:i + 10]) / 10 for i in range(0, len(forces) - 10, 5)]        # the mean of half a second, as in carry.py
    return {'braked_hard': braked, 'arrived': legs, 'metres': round(sum(math.dist(a, b) for a, b in zip(at, at[1:])), 1),
            'slid_at_most_cm': round(100 * max(slid), 2), 'slid_in_the_end_cm': round(100 * slid[-1], 2),
            'tilted_at_most_deg': round(max(r['bottle']['tilt'] for r in path), 1), 'still_on_the_tray': scene.on_tray('bottle'),
            'scale_N': [round(min(half), 2), round(max(half), 2)] if half else None}


def camera(scene, vehicle, go):
    from eyes import Eyes
    go('arm')
    eyes, rng, rows, v = Eyes(), random.Random(7), [], scene.now['vehicle_blue']
    for k in range(20):
        name, hidden = ('bottle', 'cup') if k % 2 == 0 else ('cup', 'bottle')
        put(hidden, 0.95, 1.1)                                   # the other one far away on the table
        x, y = from_vehicle(rng.uniform(-0.13, 0.13), rng.uniform(-0.12, 0.12), v)
        put(name, x, y, yaw=-math.pi / 4 + math.radians(rng.uniform(-14, 14)) if name == 'cup' else 0.0)
        time.sleep(1.0)
        seen, real = eyes.look('tray', HERE / f'docs/evidence/tray_{name}.png' if k < 2 else None), scene.now[name]
        rows.append({'thing': name, 'x': round(real['x'], 3), 'y': round(real['y'], 3), 'upright': real['tilt'] < 5,
                     'seen': name in seen, 'sure': seen.get(name, (0, 0, 0))[2],
                     'error_cm': round(100 * math.dist(seen[name][:2], (real['x'], real['y'])), 2) if name in seen else None})
        print('camera', json.dumps(rows[-1]), flush=True)
    errors = [r['error_cm'] for r in rows if r['seen']]
    return {'seen': f'{len(errors)}/{len(rows)}', 'mean_error_cm': round(sum(errors) / max(1, len(errors)), 2),
            'worst_error_cm': max(errors, default=None), 'rows': rows}


def main():
    out, parts = Path(sys.argv[1]), sys.argv[2:] or ['together', 'ride', 'camera']
    result = json.loads(out.read_text()) if out.exists() else {}
    scene, vehicle = Scene(), Nav2Vehicle(Site('cell').places, ready_timeout=90)
    for part in parts:
        r = result[part] = {'together': together, 'ride': ride, 'camera': camera}[part](
            scene, vehicle, lambda place: vehicle.drive(vehicle.places[place])[0])
        print('SUMMARY', part, json.dumps({a: b for a, b in r.items() if a != 'rows'}), flush=True)
        out.write_text(json.dumps(result, indent=1))
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
