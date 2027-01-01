#!/usr/bin/env python3
"""The two fixed cameras at the arm: one over its table, one over the spot where the vehicle stops.

Finding things in a picture is projects/tm5s_gazebo_pick_place/scripts/detect_objects.py, used unchanged: YOLO finds the
cup and the bottle, and the middle of the box becomes a position on the plane they stand on (0.70 m, table and tray alike).
Only which camera it was is new. Positions are metres in the arm's frame, the arm's foot is (0, 0).

YOLO needs the system's Python, the language model another one. So the cameras run as a program of their own:
Eyes() starts it and asks it through its input and output, whichever Python the caller uses.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


class Eyes:
    def __init__(self):
        self.program = subprocess.Popen(['/usr/bin/python3', str(Path(__file__).resolve())], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, start_new_session=True)
        if self._answer() != 'ready':
            raise RuntimeError('the cameras did not start')

    def _answer(self):
        for line in self.program.stdout:            # YOLO may print lines of its own
            if line.startswith('EYES '):
                return json.loads(line[5:])
        raise RuntimeError('the program with the cameras has ended')

    def look(self, camera, save=None):
        """{thing: (x, y, how sure 0..1)} of what the camera ('table' or 'tray') sees right now"""
        self.program.stdin.write(json.dumps([camera, save and str(save)]) + '\n')
        self.program.stdin.flush()
        answer = self._answer()
        if isinstance(answer, str):
            raise RuntimeError(answer)
        return {name: tuple(p) for name, p in answer.items()}


def serve():
    from cv_bridge import CvBridge
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(REPO / 'projects/tm5s_gazebo_pick_place/scripts')]
    import detect_objects
    from make_extra import TRAY_CAM_POS, TRAY_CAM_TARGET
    camera = detect_objects.world                  # the module detect_objects takes the camera's position from
    poses = {'table': (camera.CAM_POS, camera.CAM_TARGET), 'tray': (TRAY_CAM_POS, TRAY_CAM_TARGET)}
    rclpy.init()
    node, frames, bridge = rclpy.create_node('arm_cameras'), {}, CvBridge()
    for name in poses:
        node.create_subscription(Image, f'/{name}_camera/image', lambda m, n=name: frames.setdefault(n, []).append(m), qos_profile_sensor_data)

    def picture(name, timeout=15.0):
        """A picture taken after this call: whatever was waiting is thrown away, and so is the next one"""
        end = time.monotonic() + 0.05
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.01)
        frames.clear()
        end = time.monotonic() + timeout
        while len(frames.get(name, [])) < 2:
            if time.monotonic() > end:
                raise RuntimeError(f'no picture from the {name} camera')
            rclpy.spin_once(node, timeout_sec=0.1)
        return bridge.imgmsg_to_cv2(frames[name][-1], desired_encoding='bgr8')

    def look(name, save):
        camera.CAM_POS, camera.CAM_TARGET = poses[name]
        frame = picture(name)
        found = detect_objects.detect(frame)
        if save:
            detect_objects.annotate(frame, found, save)
        return {d['class']: (d['x'], d['y'], d['conf']) for d in found}

    detect_objects.detect(picture('table'))        # loads YOLO, so that the first real look is quick
    print('EYES "ready"', flush=True)
    for line in sys.stdin:
        try:
            answer = look(*json.loads(line))
        except Exception as e:  # noqa: BLE001 - the caller decides what a blind camera means
            answer = f'{type(e).__name__}: {e}'
        print('EYES ' + json.dumps(answer), flush=True)


if __name__ == '__main__':
    serve()
