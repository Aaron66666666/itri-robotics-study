#!/usr/bin/env python3
"""Write worlds/diff_drive_camera_cup_person_lidar.sdf: the person world plus a
360-degree 2D lidar on vehicle_blue (scan plane 0.9 m above the ground, above
the chassis, the cup on its table and the parked vehicle; people are taller).
Everything else is unchanged, so baseline / team / team_lidar runs compare in
the same world.

--clutter also writes ..._lidar_clutter.sdf: the same plus two pillars beside
the path (one next to the vehicle, one ahead on the right) and a wall behind,
all taller than the scan plane, i.e. static things a lidar sees in a real room.

--room also writes ..._lidar_room.sdf for Nav2 (SLAM / AMCL): the clutter
world closed into a room (walls at x = -4.5 and 6.5, y = -2.5 and 6.0, with
two short wall segments inside so the walls are not one plain rectangle),
and the lidar publishes frame_id vehicle_blue/lidar (a plain TF name instead
of Gazebo's scoped vehicle_blue::chassis::lidar_360).
"""
import sys
from pathlib import Path

WS = Path(__file__).resolve().parents[2]
SRC = WS / 'worlds' / 'diff_drive_camera_cup_person.sdf'
DST = WS / 'worlds' / 'diff_drive_camera_cup_person_lidar.sdf'
LIDAR = """
<!-- 360-degree 2D lidar (added by tools/team/make_lidar_world.py): chassis
     centre, 0.4 m above it = 0.9 m above the ground. -->
        <sensor name="lidar_360" type="gpu_lidar">
          <pose>0 0 0.4 0 0 0</pose>
          <always_on>true</always_on>
          <update_rate>10</update_rate>
          <visualize>false</visualize>
          <topic>/vehicle_blue/scan</topic>
          <lidar>
            <scan>
              <horizontal>
                <samples>720</samples>
                <resolution>1</resolution>
                <min_angle>-3.14159</min_angle>
                <max_angle>3.14159</max_angle>
              </horizontal>
              <vertical>
                <samples>1</samples>
                <resolution>1</resolution>
                <min_angle>0</min_angle>
                <max_angle>0</max_angle>
              </vertical>
            </scan>
            <range>
              <min>0.3</min>
              <max>10.0</max>
              <resolution>0.01</resolution>
            </range>
          </lidar>
        </sensor>
"""


CLUTTER = """
    <!-- Static obstacles taller than the scan plane (make_lidar_world.py --clutter). -->
    <model name="pillar_left"><static>true</static><pose>0.3 2.95 0.6 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><cylinder><radius>0.15</radius><length>1.2</length></cylinder></geometry></collision>
        <visual name="v"><geometry><cylinder><radius>0.15</radius><length>1.2</length></cylinder></geometry>
          <material><ambient>0.5 0.5 0.5 1</ambient><diffuse>0.6 0.6 0.6 1</diffuse></material></visual></link></model>
    <model name="pillar_right"><static>true</static><pose>1.2 0.8 0.6 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><cylinder><radius>0.15</radius><length>1.2</length></cylinder></geometry></collision>
        <visual name="v"><geometry><cylinder><radius>0.15</radius><length>1.2</length></cylinder></geometry>
          <material><ambient>0.5 0.5 0.5 1</ambient><diffuse>0.6 0.6 0.6 1</diffuse></material></visual></link></model>
    <model name="wall_back"><static>true</static><pose>-4.5 2.0 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>0.1 4.0 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>0.1 4.0 1.5</size></box></geometry>
          <material><ambient>0.7 0.7 0.65 1</ambient><diffuse>0.8 0.8 0.75 1</diffuse></material></visual></link></model>
"""


ROOM = """
    <!-- Room for Nav2 (make_lidar_world.py --room); the clutter's back wall stays. -->
    <model name="wall_back_ext"><static>true</static><pose>-4.5 2.0 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>0.1 8.5 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>0.1 8.5 1.5</size></box></geometry>
          <material><ambient>0.7 0.7 0.65 1</ambient><diffuse>0.8 0.8 0.75 1</diffuse></material></visual></link></model>
    <model name="wall_front"><static>true</static><pose>6.5 2.0 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>0.1 8.5 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>0.1 8.5 1.5</size></box></geometry>
          <material><ambient>0.7 0.7 0.65 1</ambient><diffuse>0.8 0.8 0.75 1</diffuse></material></visual></link></model>
    <model name="wall_left"><static>true</static><pose>1.0 6.0 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>11.0 0.1 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>11.0 0.1 1.5</size></box></geometry>
          <material><ambient>0.7 0.7 0.65 1</ambient><diffuse>0.8 0.8 0.75 1</diffuse></material></visual></link></model>
    <model name="wall_right"><static>true</static><pose>1.0 -2.5 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>11.0 0.1 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>11.0 0.1 1.5</size></box></geometry>
          <material><ambient>0.7 0.7 0.65 1</ambient><diffuse>0.8 0.8 0.75 1</diffuse></material></visual></link></model>
    <model name="wall_stub_a"><static>true</static><pose>4.6 5.2 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>0.1 1.6 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>0.1 1.6 1.5</size></box></geometry>
          <material><ambient>0.6 0.6 0.55 1</ambient><diffuse>0.7 0.7 0.65 1</diffuse></material></visual></link></model>
    <model name="wall_stub_b"><static>true</static><pose>-2.6 -1.8 0.75 0 0 0</pose>
      <link name="l"><collision name="c"><geometry><box><size>1.4 0.1 1.5</size></box></geometry></collision>
        <visual name="v"><geometry><box><size>1.4 0.1 1.5</size></box></geometry>
          <material><ambient>0.6 0.6 0.55 1</ambient><diffuse>0.7 0.7 0.65 1</diffuse></material></visual></link></model>
"""


def main():
    s = SRC.read_text()
    anchor = '<sensor name="front_camera" type="camera">'
    i = s.index(anchor)
    j = s.index('</sensor>', i) + len('</sensor>')
    assert s.count(anchor) == 1
    out = s[:j] + '\n' + LIDAR + s[j:]
    DST.write_text(out)
    print(f'wrote {DST}')
    if '--clutter' in sys.argv or '--room' in sys.argv:
        dst = DST.with_name(DST.stem + '_clutter.sdf')
        dst.write_text(out.replace('  </world>', CLUTTER + '  </world>'))
        print(f'wrote {dst}')
    if '--room' in sys.argv:
        dst = DST.with_name(DST.stem + '_room.sdf')
        room = out.replace('<topic>/vehicle_blue/scan</topic>',
                           '<topic>/vehicle_blue/scan</topic>\n          <gz_frame_id>vehicle_blue/lidar</gz_frame_id>')
        # DiffDrive integrates the motion of the wheel axle (0.554 m ahead of the model
        # origin, 0.705 m ahead of the chassis centre) but names it after the chassis
        # link: in turns that put the chassis 0.7 m x angle off. Name it base_link.
        anchor = '<odom_publish_frequency>20</odom_publish_frequency>'
        assert room.count(anchor) == 1
        room = room.replace(anchor, anchor + '\n        <child_frame_id>vehicle_blue/base_link</child_frame_id>')
        dst.write_text(room.replace('  </world>', CLUTTER + ROOM + '  </world>'))
        print(f'wrote {dst}')


if __name__ == '__main__':
    main()
