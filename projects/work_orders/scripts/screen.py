"""What the foreman and his watcher print, and what the keys of a terminal may do to them.

A terminal can hold up whoever prints into it: Ctrl+S stops the output until Ctrl+Q, a click into an old Windows console does the same,
and a window that has been closed gives an error. The machines must never wait for that, so one thread does nothing but print.
"""
import queue
import signal
import sys
import threading
import time

LEAVE = signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP      # Ctrl+C; Ctrl+\; the watcher, or the computer shuts down; the window is closed


class Screen:
    def __init__(self, out=None):
        self.out, self.lines = out or sys.stdout, queue.Queue()
        threading.Thread(target=self._print, daemon=True).start()

    def __call__(self, text):
        self.lines.put(text)

    def _print(self):
        while True:
            text = self.lines.get()
            try:
                print(text, file=self.out, flush=True)
            except (OSError, ValueError):
                pass                                            # the window has been closed
            self.lines.task_done()

    def last(self, seconds=1.0):
        """Before the program ends: a moment for what is still to be printed. False when it was not enough"""
        end = time.monotonic() + seconds
        while self.lines.unfinished_tasks:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)
        return True


def leave_once():
    """All of them end the foreman the same way, and only the first one counts: another one while he stops the machines and puts everything
    away would interrupt just that"""
    def leave(*_):
        for s in LEAVE:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt
    for s in LEAVE:
        signal.signal(s, leave)


def no_ctrl_z():
    """It would freeze the foreman and his watcher, while the vehicle drives on. Whoever is started afterwards inherits this"""
    signal.signal(signal.SIGTSTP, signal.SIG_IGN)
