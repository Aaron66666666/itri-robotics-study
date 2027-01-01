#!/usr/bin/env python3
"""On the way to the shelf something happens to the cargo: does the vehicle stop, and does the user read why?

  lost.py OUT.json        (scripts/test_lost.sh opens the cell and runs this)

  taken      somebody takes the bottle off the tray
  no_scale   the program that passes the scale's messages on ends: nobody can tell any more whether the bottle is there
Both when the vehicle is 1 m on its way. Wanted: it stands still within 3 s, stays there, and the answer names the reason.
Typed into the same program the user types into, as in stop.py. Seconds are those of the simulation.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from stop import Test, AREAS, put

WITHIN = 3.0      # s


def take_it():
    print('>>> the bottle is taken off the tray', flush=True)
    put('bottle', *AREAS['left'][0])


def end_the_scale():
    print('>>> the scale is gone', flush=True)
    for pid in subprocess.run(['pgrep', '-f', '[s]cale_bridge'], capture_output=True, text=True).stdout.split():
        os.kill(int(pid), signal.SIGKILL)


def main():
    test = Test()
    time.sleep(1.0)
    put('cup', 0.95, 1.1)
    put('bottle', *AREAS['left'][0])
    time.sleep(1.0)
    test.collisions.take()
    result = {'passed': {}}
    for name, what, reason in (('taken', take_it, '瓶子不在車上了'), ('no_scale', end_the_scale, '重量感測器沒有回應')):
        print(name, flush=True)
        test.on_its_way()
        r = test.do_and_watch(what)
        r.update(bottle_on_the_tray=test.scene.on_tray('bottle'), **test.collisions.take())
        result[name] = r
        result['passed'][name] = bool(r['vehicle_still_after_s'] <= WITHIN and reason in r['answer'] and not r['collision'])
    print('SUMMARY', json.dumps(result, ensure_ascii=False), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    os._exit(0)      # the gz-transport threads crash on a normal exit


if __name__ == '__main__':
    main()
