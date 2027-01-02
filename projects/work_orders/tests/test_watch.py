"""The watcher with a small program in the place of the foreman; no ROS"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from watch import Watcher  # noqa: E402

# Beats like the foreman, and has started a program in a session of its own, like the one that moves the arm
FAKE = '''
import os, subprocess, sys, time
folder, how = sys.argv[1:3]
n = len(os.listdir(folder))
arm = subprocess.Popen(['sleep', '60'], start_new_session=True)
open(f'{folder}/{n}', 'w').write(f'{os.getpid()} {arm.pid} {os.environ.get("AFTER", "")}')
beat = int(os.environ['BEAT_FD'])
if how == 'never':
    time.sleep(60)
for k in range(600):
    os.write(beat, b'.')
    time.sleep(0.02)
    if how.startswith('ends') and k == 5:
        arm.kill()
        sys.exit(int(how[4:]))
    if how == 'dies' and k == 5:
        os.abort()
'''


class Run:
    def __init__(self, tmp_path, how, **more):
        self.folder, self.stops = tmp_path / 'runs', []
        self.folder.mkdir()
        self.watcher = Watcher([sys.executable, '-c', FAKE, str(self.folder), how], lambda: self.stops.append(time.monotonic()),
                               **{'silence': 0.4, 'start': 3.0, 'say': lambda s: None, **more})

    def runs(self):
        return [(*map(int, f.read_text().split()[:2]), ' '.join(f.read_text().split()[2:])) for f in sorted(self.folder.iterdir())]

    def until(self, what, seconds=5):
        end = time.monotonic() + seconds
        while not what():
            assert time.monotonic() < end, 'it did not happen'
            self.watcher.look(0.05)


def alive(pid):
    try:
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z'
    except FileNotFoundError:
        return False


@pytest.fixture
def run(tmp_path):
    made = []

    def make(how, **more):
        made.append(Run(tmp_path, how, **more))
        return made[-1]
    yield make
    for r in made:
        r.watcher.end(1.0)


@pytest.mark.parametrize('how, within', [(signal.SIGKILL, 0.5), (signal.SIGSEGV, 0.5), (signal.SIGSTOP, 1.0)])
def test_dead_or_stuck_the_machines_stop_and_it_starts_again(run, how, within):
    r = run('beats')
    r.until(lambda: len(r.runs()) == 1 and r.watcher.beating)
    foreman, arm, after = r.runs()[0]
    assert after == '' and alive(arm) and not r.stops
    t0 = time.monotonic()
    os.kill(foreman, how)
    r.until(lambda: len(r.runs()) == 2)
    assert r.stops and r.stops[0] - t0 < within
    assert not alive(foreman) and not alive(arm)          # the arm's program must not go on without him
    assert r.runs()[1][2] != ''                           # the new one knows that there was one before


def test_it_ended_by_itself(run):
    r = run('ends0')
    r.until(lambda: r.watcher.over)
    assert len(r.runs()) == 1 and r.watcher.code == 0 and r.stops


def test_could_not_start(run):
    """Another foreman may be at work already: his machines must not stop because somebody has opened the program twice"""
    r = run('ends2')
    r.until(lambda: r.watcher.over)
    assert len(r.runs()) == 1 and r.watcher.code == 2 and not r.stops


def test_it_does_not_start_again_for_ever(run):
    r = run('dies', most=3)
    r.until(lambda: r.watcher.over, 10)
    assert len(r.runs()) == 3 and r.watcher.code == 1 and len(r.stops) >= 3


def test_never_ready(run):
    r = run('never', start=0.5, most=1)
    r.until(lambda: r.watcher.over)
    assert r.watcher.code == 1 and not alive(r.runs()[0][0]) and not alive(r.runs()[0][1])


def test_nothing_is_left_when_it_ends(run):
    r = run('beats')
    r.until(lambda: r.watcher.beating)
    pids = r.runs()[0][:2]
    r.watcher.end(1.0)
    assert not any(alive(p) for p in pids) and r.stops


def test_the_foreman_notices_when_the_watcher_is_gone(tmp_path):
    """Killed from outside: the next beat cannot be written, and the foreman must know"""
    code = ('import os, sys, time\nsys.path.insert(0, sys.argv[1])\nfrom watch import Beat\nb = Beat()\n'
            'while b.write():\n    time.sleep(0.02)\nopen(sys.argv[2], "w").write("alone")')
    mark = tmp_path / 'mark'
    parent = ('import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom watch import Watcher\n'
              f'w = Watcher([sys.executable, "-c", {code!r}, sys.argv[1], sys.argv[2]], lambda: None, silence=5, start=5)\n'
              'while True:\n    w.look(0.05)\n    print("beating" if w.beating else "", flush=True)')
    p = subprocess.Popen([sys.executable, '-c', parent, str(HERE / 'scripts'), str(mark)], stdout=subprocess.PIPE, text=True)
    while p.stdout.readline().strip() != 'beating':
        pass
    p.kill()
    p.wait()
    end = time.monotonic() + 3
    while not mark.exists() and time.monotonic() < end:
        time.sleep(0.02)
    assert mark.exists()
