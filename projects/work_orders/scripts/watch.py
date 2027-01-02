#!/usr/bin/env python3
"""Keeps the foreman running, and stops the machines when he is not.

  watch.py [OPTIONS OF THE FOREMAN]        (scripts/work.sh)

When the foreman's program dies, two things would go on without anybody watching: Nav2 drives the vehicle to its goal, and the
program that moves the arm finishes its move. So this one, which is small and does nothing else, notices it (the program has
ended, or has not given a sign of life for 5 s), ends what was left behind, stops both machines and starts the foreman again.
He then asks a person before anything moves (foreman.py).
"""
import ctypes
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

from screen import LEAVE, Screen, no_ctrl_z

SILENCE = 5.0           # s without a sign of life: it hangs
START = 180.0           # s it may take until the first one: navigation and cameras have to be ready
MOST = 5                # starts within ten minutes, then a person has to look
CANNOT_START = 2        # its exit code when it has said itself why it cannot work
NEW_SCENE = 3           # and when the simulation has been opened again: he has to be, too
PR_SET_CHILD_SUBREAPER = 36


class Beat:
    """The foreman's side: one byte now and then into a pipe that the watcher reads"""

    def __init__(self):
        self.fd = int(os.environ['BEAT_FD']) if 'BEAT_FD' in os.environ else None

    def write(self):
        """False when nobody is watching any more"""
        if self.fd is None:
            return True                      # started without a watcher, on purpose
        try:
            os.write(self.fd, b'.')
            return True
        except OSError:
            return False


class Watcher:
    def __init__(self, command, stop_machines, silence=SILENCE, start=START, most=MOST, say=print):
        self.command, self.stop_machines, self.say = command, stop_machines, say
        self.silence, self.start, self.most, self.starts = silence, start, most, []
        self.over, self.code, self.child, self.pipe = False, None, None, None
        # whatever the foreman has started becomes a child of this program when he dies, and can be found
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
        self._begin('')

    def _begin(self, after):
        read, write = os.pipe()
        self.child = subprocess.Popen(self.command, pass_fds=(write,), env={**os.environ, 'BEAT_FD': str(write), 'AFTER': after})
        os.close(write)
        self.pipe, self.beating, self.heard = read, False, time.monotonic()
        self.starts = [t for t in self.starts if self.heard - t < 600] + [self.heard]

    def look(self, seconds=0.2):
        """Wait a moment for a sign of life and do what has to be done"""
        if self.over:
            return
        ready = select.select([self.pipe], [], [], seconds)[0]
        if ready and os.read(self.pipe, 4096):
            self.beating, self.heard = True, time.monotonic()
        code = self.child.poll()
        if code is None and ready and not self.beating:
            time.sleep(0.01)                 # the pipe is closed already, the program is just ending
        if code is None and time.monotonic() - self.heard < (self.silence if self.beating else self.start):
            return
        why = f'程式沒有回應超過 {self.silence if self.beating else self.start:.0f} 秒' if code is None else f'程式當掉了（{self._name(code)}）'
        after = f'{why}，重新打開了'
        if code == NEW_SCENE:
            why, after = '模擬重新打開過', '模擬重新打開過，請先看一下車子和東西的位置'
        self._clear(brakes=code != CANNOT_START)            # he has not moved anything, but another foreman may be at work
        if code in (0, CANNOT_START):
            self.over, self.code = True, code
        elif len(self.starts) >= self.most:
            self.over, self.code = True, 1
            self.say(f'[看守] {why}，已經重開 {len(self.starts) - 1} 次還是不行。機器都停住了，請找人看。')
        else:
            self.say(f'[看守] {why}，機器已停住，重新打開工頭…')
            self._begin(after)

    @staticmethod
    def _name(code):
        return signal.Signals(-code).name if code < 0 else f'結束代碼 {code}'

    def _clear(self, brakes=True):
        """First what could still give orders to the machines, then the machines"""
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()
        os.close(self.pipe)
        self._end_orphans()
        if brakes:
            self.stop_machines()
        self._end_orphans()                  # started at the last moment

    def _end_orphans(self):
        """What the foreman had started is a child of this program now, each in a process group of its own"""
        for pid, group in children(os.getpid()):
            try:
                os.killpg(group, signal.SIGKILL) if group != os.getpgrp() else os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass

    def end(self, seconds=20.0):
        """The user ends the program"""
        if self.over:
            return
        self.over, self.code = True, 0
        if self.child.poll() is None:
            self.child.terminate()
        try:
            self.child.wait(seconds)
        except subprocess.TimeoutExpired:
            pass
        self._clear()


def children(parent):
    """[(pid, process group)] of everything this process has started or taken over"""
    out = []
    for p in Path('/proc').iterdir():
        if p.name.isdigit():
            try:
                _, ppid, group = (p / 'stat').read_text().rsplit(')', 1)[1].split()[:3]
            except (FileNotFoundError, ProcessLookupError):
                continue
            if int(ppid) == parent:
                out.append((int(p.name), int(group)))
    return out


class Brakes:
    """Stops both machines without the foreman: everything it needs is connected from the beginning"""

    def __init__(self, say):
        from action_msgs.srv import CancelGoal
        from geometry_msgs.msg import Twist
        import rclpy
        from rclpy.signals import SignalHandlerOptions
        from std_msgs.msg import String
        rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
        self.rclpy, self.node, self.say = rclpy, rclpy.create_node('watcher'), say
        self.cancel = self.node.create_client(CancelGoal, '/navigate_to_pose/_action/cancel_goal')
        self.speed = self.node.create_publisher(Twist, '/model/vehicle_blue/cmd_vel', 10)
        self.moveit = self.node.create_publisher(String, '/trajectory_execution_event', 10)
        self.goals, self.zero, self.stop = CancelGoal.Request, Twist(), String(data='stop')

    def __call__(self):
        """A request without the name of a goal cancels all of them. For a second, because MoveIt and Nav2 may be about to begin"""
        asked = self.cancel.call_async(self.goals()) if self.cancel.service_is_ready() else None
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            self.speed.publish(self.zero)
            self.moveit.publish(self.stop)
            self.rclpy.spin_once(self.node, timeout_sec=0.05)
        if asked is None or not asked.done():
            self.say('[看守] 導航沒有回應「取消」')


def foreman(options):
    """How he is started. His program is not named on the watcher's own command line: whoever kills it by name would kill both, and nobody would be left"""
    return [sys.executable, str(Path(__file__).resolve().with_name('work.py')), *options]


def main():
    screen = Screen()
    no_ctrl_z()
    watcher = Watcher(foreman(sys.argv[1:]), Brakes(screen), say=screen)
    ended = []
    for s in LEAVE:                          # a handler, not "ignore": the child would inherit that
        signal.signal(s, lambda *_: ended.append(True))
    while not watcher.over:
        watcher.look()
        if ended:
            watcher.end()
    if not screen.last():
        os._exit(watcher.code)               # the terminal is held up, and Python would wait for it for ever
    return watcher.code


if __name__ == '__main__':
    sys.exit(main())
