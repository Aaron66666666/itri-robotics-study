"""The cell's data must fit the arm's project, whose programs are used unchanged. No ROS, no Gazebo."""
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'any_site/scripts')]
import make_extra  # noqa: E402
from site_data import Site, to_map, to_world  # noqa: E402
from robot_agent.arm_tools import AREAS, MAX_REACH_XY, OBJECTS  # noqa: E402
import arm_numbers as numbers  # noqa: E402

SITE = Site('cell')
DEMO = (HERE.parent / 'tm5s_gazebo_pick_place/ros2_ws/src/tm5s_gripper_demo/scripts/pick_place_demo.py').read_text()


def test_the_scene_is_up_to_date():
    assert make_extra.OUT.read_text() == make_extra.extra()


def test_the_arm_stands_where_the_map_says():
    assert to_world(*SITE.arm_foot, SITE.start)[:2] == pytest.approx((0, 0))


def test_the_vehicle_stops_under_the_tray_camera_within_reach():
    stop = next(p for p in SITE.places if p.id == 'arm')
    x, y, _ = to_map(stop.x, stop.y, stop.yaw, SITE.arm_foot)
    assert (x, y) == pytest.approx(make_extra.TRAY)
    # also when it parks 15 cm off in the worst direction
    assert numbers.REACH[0] < math.hypot(x, y) - 0.15 and math.hypot(x, y) + 0.15 <= numbers.REACH[1] + 1e-9


def test_tray_and_table_are_equally_high():
    model = ET.parse(SITE.dir.parents[1] / f'robots/{SITE.robot_id}/model.sdf').getroot().find('model')
    tray = model.find("link[@name='tray']")
    top = float(tray.findtext('pose').split()[2]) + float(tray.findtext('collision/geometry/box/size').split()[2]) / 2
    table = re.search(r'TABLE_TOP_CENTER = \(([^)]*)\)', DEMO).group(1).split(',')
    assert top == pytest.approx(eval(table[2]) + 0.06 / 2)
    assert numbers.VEHICLE[2] < top            # what MoveIt thinks the vehicle is must not touch what stands on it


def test_waiting_position_and_reach_are_those_of_the_arms_project():
    ready = [float(v) for v in re.search(r'^READY = \[([^\]]*)\]', DEMO, re.M).group(1).split(',')]
    assert list(numbers.READY.values()) == ready and numbers.REACH[1] == MAX_REACH_XY


def test_the_gripper_is_that_of_the_arms_project():
    assert f"FINGER_JOINTS = ['{numbers.FINGER}'" in DEMO and f'\nOPEN_Q = {numbers.OPEN}' in DEMO


@pytest.mark.parametrize('name', ['sentences.json', 'sentences_2.json'])
def test_the_sentences_use_what_there_is(name):
    places, areas, data = {p.id: p for p in SITE.places}, AREAS, json.loads((HERE / name).read_text(encoding='utf-8'))
    assert len(data['sentences']) == 6 and all(t in OBJECTS and a in AREAS for t, a in data['start'].items())
    assert {t for c in data['sentences'] for _, t, _ in c['orders']} <= set(data['start'])
    for c in data['sentences']:
        for what, thing, where in c['orders']:
            assert thing in OBJECTS and any(z in c['task'] for z in (places[where].zh if what == 'deliver' else areas[where][1]))
        if c.get('unknown'):
            assert c['unknown'] in c['task'] and not any(c['unknown'] in z or z in c['unknown'] for p in places.values() for z in p.zh)


def test_moveit_gets_the_narrow_joint_ranges():
    """Each joint may turn a full circle both ways, so most ways MoveIt tried to the tray were impossible (6 of 8 failed)."""
    text = (HERE / 'launch/cell.launch.py').read_text()
    assert 'JOINTS' in text and 'joint_limits' in text
    for joint, (low, high) in numbers.JOINTS.items():
        assert low <= numbers.READY[joint] <= high and high - low < 2 * math.pi, joint
    assert numbers.JOINTS.keys() == numbers.READY.keys()
