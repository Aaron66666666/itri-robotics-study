#!/usr/bin/env python3
"""The foreman's program: connects everything, serves the page and reads the keyboard. scripts/work.sh starts it under the watcher.

  work.py [--name 林] [--port 8090] [--records FOLDER] [--rules rules.json] [--patience 60] [--model MODEL | --no-model] [--scan TOPIC]
"""
import argparse
import getpass
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'arm_vehicle/scripts')]
from book import Book  # noqa: E402
from carry import Cell  # noqa: E402
from desk import Desk  # noqa: E402
from foreman import PATIENCE, Foreman  # noqa: E402
from picture import map_picture  # noqa: E402
from screen import Screen, leave_once  # noqa: E402
from server import Server  # noqa: E402
from triggers import Triggers  # noqa: E402
from watch import CANNOT_START, NEW_SCENE, Beat  # noqa: E402
from where import Where, opened_again  # noqa: E402
from rclpy.clock import Clock, ClockType  # noqa: E402


class Alive:
    """The sign of life for the watcher. It comes from the two threads that carry all messages of the machines: when one of them
    hangs, the signs stop. By the steady clock, because the simulation's may stand still"""

    def __init__(self, nodes, beat, alone, clock):
        self.ticked, self.beat, self.alone = dict.fromkeys(nodes, 0.0), beat, alone
        self.scene = opened_again(clock, lambda: os._exit(NEW_SCENE))         # the book loses nothing: every line is on the disk already
        self.timers = [n.create_timer(0.5, partial(self.tick, n), clock=Clock(clock_type=ClockType.STEADY_TIME)) for n in nodes]

    def tick(self, node):
        now = self.ticked[node] = time.monotonic()
        if all(now - t < 2.0 for t in self.ticked.values()) and not self.beat.write():
            self.alone()


def get_model(name):
    """Loaded beside the work: the libraries of the language model need some seconds"""
    from eval_vehicle import load_model
    from run_vehicle import DEFAULT_MODEL
    return load_model(name or DEFAULT_MODEL)


def address_for_windows():
    """Windows does not always find a program in WSL by localhost, but always by WSL's own address. In the network mode 'nat' only this
    computer can reach that address; in every other case it would be one of the whole network, and there is no login"""
    try:
        if subprocess.run(['wslinfo', '--networking-mode'], capture_output=True, text=True, timeout=5).stdout.strip() != 'nat':
            return ()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))                 # sends nothing, only chooses the address
            return (s.getsockname()[0],)
    except (OSError, subprocess.TimeoutExpired):
        return ()


def keyboard(desk, name):
    """Until somebody leaves. Without a keyboard, or when its window is gone, he works on: the page is still there"""
    try:
        for line in sys.stdin:
            if line.strip().lower() in ('q', 'quit', 'exit', '離開'):
                return
            desk.type(line, name)
    except OSError:
        pass
    while True:
        time.sleep(3600)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--name', default=getpass.getuser(), help='who types here; it is written down with every order')
    p.add_argument('--port', type=int, default=8090)
    p.add_argument('--records', default=str(HERE / 'records'), help='where the order book lies')
    p.add_argument('--rules', default=str(HERE / 'rules.json'), help='the orders that nobody has to give, see triggers.py')
    p.add_argument('--patience', type=float, default=PATIENCE, help='seconds the vehicle waits for somebody to take the thing')
    p.add_argument('--model', help='the language model, as in ai-agent/run_vehicle.py')
    p.add_argument('--no-model', action='store_true', help='only buttons and the interface, no sentences')
    p.add_argument('--scan', default='/vehicle_blue/scan', help="the topic of the vehicle's laser")
    a = p.parse_args()

    screen = Screen()

    def say(text):
        screen(time.strftime('%H:%M:%S ') + text)

    def cannot(why):
        screen(f'不能開始：{why}')
        screen.last()
        return CANNOT_START
    leave_once()
    hint = threading.Timer(25.0, say, ['[工頭] 還在等。如果忘了開模擬，請在另一個終端機執行 projects/work_orders/scripts/start.sh'])
    hint.daemon = True
    try:
        book = Book(a.records)
        say('[工頭] 等手臂、車子和相機準備好…')
        hint.start()
        cell = Cell(say)
        where = Where(cell, a.scan).ready()
    except RuntimeError as e:
        return cannot(re.sub('projects/factory_scene/', 'projects/work_orders/', str(e)))
    finally:
        hint.cancel()
    foreman = Foreman(book, cell, say, a.patience, where)
    try:
        triggers = Triggers(foreman, json.loads(Path(a.rules).read_text(encoding='utf-8')))
    except (OSError, ValueError) as e:
        cell.close()
        if isinstance(e, json.JSONDecodeError):
            e = f'第 {e.lineno} 行第 {e.colno} 個字附近寫錯了，常見的是少了逗號或引號'
        return cannot(f'{a.rules}：{e}')
    if os.environ.get('AFTER') and not book.paused:
        book.pause(os.environ['AFTER'])
    alive = Alive((cell.node, cell.vehicle.node), Beat(), foreman.alone, cell.vehicle.node.get_clock())
    desk = Desk(foreman, None if a.no_model else partial(get_model, a.model), say)
    png, size = map_picture(cell.site)
    try:
        server = Server(foreman, desk, a.port, triggers, {'/map.png': png, 'map': {'url': '/map.png', **size}}, address_for_windows()).begin()
    except RuntimeError as e:
        cell.close()
        return cannot(e)
    foreman.begin()
    triggers.begin()
    say(f'[工頭] 準備好了。網頁：{server.urls[-1]}　這裡也可以直接打字，離開請打 q')
    if book.paused:
        say(f'[需要人] {foreman.needs()[0]["text"].rstrip("。")}。確認之後按「繼續」，單子會接著做')
    try:
        keyboard(desk, a.name)
    except KeyboardInterrupt:
        pass
    finally:
        say('[工頭] 結束，機器停住')
        del alive
        foreman.end()
        server.end()
        cell.close()
        book.close()
        screen.last()
    return 0


if __name__ == '__main__':
    try:
        code = main()
    except KeyboardInterrupt:            # Ctrl+C while he was still getting ready
        code = 0
    os._exit(code)           # threads that still wait for a camera or a browser would keep the program alive
