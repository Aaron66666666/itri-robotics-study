"""What a person does with the terminal must not reach the machines: real pseudo terminals, no ROS"""
import io
import os
import pty
import signal
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'scripts'))
from screen import Screen  # noqa: E402
from terminal import Window, alive, everything_below  # noqa: E402

AT_MOST = 0.2       # s that saying something may take


@pytest.fixture
def terminal():
    keys, screen = pty.openpty()
    out = os.fdopen(screen, 'w')
    yield keys, out
    for end in (lambda: os.close(keys), out.close):
        try:
            end()
        except OSError:
            pass


def said(screen, text):
    a = time.monotonic()
    screen(text)
    return time.monotonic() - a


def test_it_prints_in_the_order_in_which_it_was_said(terminal):
    keys, out = terminal
    screen = Screen(out)
    for n in range(5):
        screen(f'第 {n} 張')
    assert screen.last(2.0)
    assert os.read(keys, 1000).decode().split('\r\n')[:5] == [f'第 {n} 張' for n in range(5)]


def test_ctrl_s_holds_up_the_terminal_and_nobody_else(terminal):
    keys, out = terminal
    termios.tcflow(out.fileno(), termios.TCOOFF)                # what Ctrl+S does
    screen = Screen(out)
    assert max(said(screen, f'第 {n} 張做完了') for n in range(200)) < AT_MOST
    assert not screen.last(0.2)                                  # and the end of the program does not wait for ever either
    termios.tcflow(out.fileno(), termios.TCOON)                 # Ctrl+Q: now it can be read what happened meanwhile
    text = b''
    while text.count(b'\r\n') < 200:
        text += os.read(keys, 65536)
    assert screen.last(2.0) and '第 199 張做完了' in text.decode()


def test_a_closed_window_is_no_error(terminal):
    keys, out = terminal
    os.close(keys)
    screen = Screen(out)
    assert max(said(screen, '第 1 張做完了') for _ in range(3)) < AT_MOST
    assert screen.last(2.0)
    screen('還在')                                               # the thread that prints is still there
    assert screen.last(2.0)


LEAVES = '''
import signal, sys, time
sys.path.insert(0, sys.argv[1])
from screen import leave_once, no_ctrl_z
leave_once()
no_ctrl_z()
try:
    print('ready', flush=True)
    time.sleep(30)
except KeyboardInterrupt:
    pass
finally:
    print('puts away', flush=True)
    time.sleep(0.6)
    print('machines stopped', flush=True)
'''


@pytest.mark.parametrize('first', [signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
def test_only_the_first_request_to_leave_counts(first):
    """Ctrl+C reaches the watcher and the foreman, and the watcher then asks him to end as well: the second one must not interrupt the putting away"""
    p = subprocess.Popen([sys.executable, '-c', LEAVES, str(HERE / 'scripts')], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert p.stdout.readline() == 'ready\n'
    p.send_signal(first)
    assert p.stdout.readline() == 'puts away\n'
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        p.send_signal(s)
    out, err = p.communicate(timeout=10)
    assert out == 'machines stopped\n' and not err and p.returncode == 0


def test_ctrl_z_freezes_neither_him_nor_what_he_starts():
    """The watcher ignores it, and what he starts inherits that"""
    mask = ".split('SigIgn:')[1].split()[0], flush=True)\n"
    code = LEAVES.replace('try:\n', 'import subprocess\nprint(open("/proc/self/status").read()' + mask
                          + 'print(subprocess.run(["cat", "/proc/self/status"], capture_output=True, text=True).stdout' + mask + 'try:\n')
    p = subprocess.Popen([sys.executable, '-c', code, str(HERE / 'scripts')], stdout=subprocess.PIPE, text=True)
    masks = [int(p.stdout.readline(), 16) for _ in range(2)]
    p.kill()
    p.wait()
    assert all(m >> (signal.SIGTSTP - 1) & 1 for m in masks)


def test_the_programs_print_through_it():
    """A print() of their own would hold up the machines again"""
    for name in ('work.py', 'watch.py', 'foreman.py', 'desk.py', 'server.py', 'triggers.py', 'book.py'):
        text = (HERE / 'scripts' / name).read_text(encoding='utf-8')
        assert 'print(' not in text, name


# The watcher's whole program, with a foreman who only counts, and brakes that write down when they were used
PROGRAM = '''
import sys, time
scripts, folder = sys.argv[1:3]
sys.path.insert(0, scripts)
import watch
FOREMAN = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from screen import Screen, leave_once
from watch import Beat
screen, beat = Screen(), Beat()
leave_once()
try:
    for n in range(3000):
        screen(f'order {n} ' + 'x' * 200)
        open(sys.argv[2] + '/orders', 'w').write(str(n))
        beat.write()
        time.sleep(0.02)
finally:
    time.sleep(0.3)
    open(sys.argv[2] + '/put_away', 'a').write('once ')
    screen.last(0.2)
    os._exit(0)
"""
watch.Brakes = lambda say: lambda: (say('the brakes'), open(folder + '/brakes', 'a').write(f'{time.monotonic()} '))
watch.foreman = lambda options: [sys.executable, '-c', FOREMAN, scripts, folder]
sys.exit(watch.main())
'''


class Running:
    def __init__(self, folder):
        self.folder, self.log = folder, io.StringIO()
        self.window = Window([sys.executable, '-c', PROGRAM, str(HERE / 'scripts'), str(folder)], self.log)
        self.until(lambda: self.orders() > 5)
        self.programs = everything_below(self.window.pid)
        assert len(self.programs) == 2

    def read(self, name):
        p = self.folder / name
        return p.read_text() if p.exists() else ''

    def orders(self):
        return int(self.read('orders') or 0)

    def until(self, what, seconds=10.0):
        end = time.monotonic() + seconds
        while not what():
            assert time.monotonic() < end, self.log.getvalue()[-2000:]
            time.sleep(0.02)

    def gone(self):
        return not any(map(alive, self.programs))


@pytest.mark.parametrize('how', ['Ctrl+C', 'Ctrl+C twice', 'Ctrl+\\', 'the window is closed', 'ended from outside while the terminal is held up'])
def test_leaving_stops_the_machines_and_leaves_nothing_behind(tmp_path, how):
    r, a = Running(tmp_path), time.monotonic()
    if how == 'the window is closed':
        r.window.close()
    elif 'held up' in how:
        r.window.ctrl('s')
        time.sleep(0.3)
        os.kill(r.window.pid, signal.SIGTERM)
    else:
        r.window.ctrl('\\' if '\\' in how else 'c')
        if 'twice' in how:
            time.sleep(0.1)
            r.window.ctrl('c')
    r.until(r.gone)
    assert time.monotonic() - a < 4.0                            # it does not wait for the window either
    assert r.read('put_away') == 'once ' and len(r.read('brakes').split()) == 1
    if 'window' not in how:
        r.window.ctrl('q')                                       # what the shell says about how it ended
        time.sleep(0.5)
    assert not any(word in r.log.getvalue() for word in ('Traceback', 'Fatal', 'Abort'))
    r.window.close()


@pytest.mark.parametrize('key', ['s', 'z'])
def test_the_keys_that_are_pressed_by_accident_do_not_stop_the_work(tmp_path, key):
    r = Running(tmp_path)
    r.window.ctrl(key)
    time.sleep(0.5)
    n = r.orders()
    r.until(lambda: r.orders() > n + 50)
    assert not r.read('brakes') and everything_below(r.window.pid) == r.programs
    r.window.ctrl('c')
    r.until(r.gone)
    r.window.close()
