#!/usr/bin/env python3
"""Write projects/any_site/sites/cell/extra.sdf: what the small factory has because of the arm.

Taken unchanged from projects/tm5s_gazebo_pick_place, so that its programs fit: the arm's foot and table, the table
camera, the cup and the bottle. New is a second camera of the same kind over the spot where the vehicle stops: the
same distance and angle as the table camera, so that YOLO sees the things the way it was trained.
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TM5S = REPO / 'projects/tm5s_gazebo_pick_place'
OUT = REPO / 'projects/any_site/sites/cell/extra.sdf'
sys.path.insert(0, str(TM5S / 'scripts'))
import make_vision_world as vision  # noqa: E402

TRAY = (0.12, -0.62)                     # where the middle of the tray is when the vehicle stands at the arm
TRAY_CAM_POS = (TRAY[0] + vision.CAM_POS[0] - vision.CAM_TARGET[0], TRAY[1], vision.CAM_POS[2])
TRAY_CAM_TARGET = (*TRAY, vision.CAM_TARGET[2])


def tray_camera():
    keep = vision.CAM_POS, vision.CAM_TARGET
    vision.CAM_POS, vision.CAM_TARGET = TRAY_CAM_POS, TRAY_CAM_TARGET
    try:
        return vision.camera().replace('table_camera', 'tray_camera')
    finally:
        vision.CAM_POS, vision.CAM_TARGET = keep


def extra():
    world = ET.parse(TM5S / 'ros2_ws/src/tm5s_gripper_demo/worlds/pick_place_world.sdf').getroot().find('world')
    fixed = [ET.tostring(m, encoding='unicode').strip() for m in world.iter('model') if m.get('name') in ('robot_pedestal', 'work_table')]
    parts = [*fixed, vision.camera(), tray_camera(), vision.cup('cup', 0.40, 0.55, '0.92 0.92 0.92 1'),
             vision.bottle('bottle', 0.50, 0.35, '0.08 0.65 0.12 1', '0.8 0.1 0.1 1')]
    return '    <!-- Made by projects/arm_vehicle/scripts/make_extra.py -->\n' + ''.join(f'    {p}\n' for p in parts)


if __name__ == '__main__':
    OUT.write_text(extra())
    print(f'wrote {OUT}')
