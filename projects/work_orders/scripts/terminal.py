"""A terminal for the tests, with real keys. Used by trial.py and tests/test_screen.py"""
import os
import pty
import select
import shlex
import subprocess
import threading
import time
from pathlib import Path

from watch import children


class Window:
    """A terminal with a shell in it, as a person has it on the screen: real keys go in, and it can be closed. Otherwise used like a Popen"""

    def __init__(self, command, log):
        self.log, self.stdin, self.closing = log, self, False
        self.keys, screen = pty.openpty()
        self.shell = subprocess.Popen(['setsid', '--ctty', 'bash', '--norc', '-i'], stdin=screen, stdout=screen, stderr=screen)
        os.close(screen)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.write(shlex.join(command).encode() + b'\n')
        while not children(self.shell.pid):
            time.sleep(0.02)
        self.pid = children(self.shell.pid)[0][0]

    def _read(self):
        while not self.closing:
            if select.select([self.keys], [], [], 0.1)[0]:
                try:
                    self.log.write(os.read(self.keys, 65536).decode(errors='replace'))
                    self.log.flush()
                except OSError:
                    return

    def write(self, keys):
        os.write(self.keys, keys)

    def flush(self):
        pass

    def ctrl(self, letter):
        self.write(bytes([ord(letter) & 31]))

    def close(self):
        """A click on the cross"""
        if not self.closing:
            self.closing = True
            self.reader.join()
            os.close(self.keys)

    def terminate(self):
        self.close()

    def wait(self, seconds=40.0):
        end = time.monotonic() + seconds
        while alive(self.pid):
            if time.monotonic() > end:
                raise subprocess.TimeoutExpired('the foreman', seconds)
            time.sleep(0.02)
        self.close()
        self.shell.wait(10)
        return 0


def alive(pid):
    """Is there, and has not only not been waited for by the one who started it"""
    try:
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0] != 'Z'
    except (FileNotFoundError, ProcessLookupError):
        return False


def everything_below(pid):
    """A program and all that it has started, and that these have started"""
    return [pid, *(p for child, _ in children(pid) for p in everything_below(child))]
