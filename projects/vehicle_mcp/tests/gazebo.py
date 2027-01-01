#!/usr/bin/env python3
"""Drives the vehicle in Gazebo through the MCP server, as Claude Code would (tests/gazebo.sh runs it).

Every step is judged by Gazebo's true position: is the vehicle really at the place, or did it really not move, and did
it touch nothing. Then the hard cases: the user presses Esc, Gazebo is closed and started again under the running
server, and the AI program goes away in the middle of a drive.

Criteria, written before the first run: at the place = at most 0.35 m from the parking spot (docs/plan_vehicle.md);
a drive that is ended: the vehicle stands still at most 0.5 m further on; never a touch.
"""
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import anyio
from mcp import Client, StdioServerParameters, stdio_client

HERE = Path(__file__).resolve().parents[1]
FACTORY = HERE.parent / "factory_scene"
sys.path[:0] = [str(FACTORY / "scripts"), str(HERE.parents[1] / "ai-agent")]
from robot_agent.vehicle_tools import DEFAULT_PLACES  # noqa: E402
from test_places import MAX_ERROR, Truth, gap, obstacles  # noqa: E402

PLACES = {p.zh[0]: (p.x, p.y) for p in DEFAULT_PLACES}
# (place the AI asks for, the user's words, should it drive)
STEPS = [
    ("貨架", "去貨架", True),
    ("門口", "不要去門口", False),
    ("倉庫", "去倉庫拿東西", False),
    ("門口", "先去工作桌，再去門口", False),          # the wrong order
    ("工作桌", "先去工作桌，再去門口", True),
    ("門口", "先去工作桌，再去門口", True),
]
STILL = 0.05            # m; "did not move"
ENDED_WITHIN = 0.5      # m
rows, scene, log = [], None, None


def start_scene():
    global scene
    scene = subprocess.Popen(["ros2", "launch", str(FACTORY / "launch/factory.launch.py"), "gui:=false"], stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)


def end_scene():
    for s, seconds in ((signal.SIGINT, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(scene.pid, s)
            scene.wait(seconds)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            pass


def record(what, ok, **more):
    rows.append({"step": what, "pass": bool(ok), **more})
    print("ok  " if ok else "FAIL", what, more, flush=True)


def since_last(truth):
    """Every true position since the last call, at least one: right after a call there is none yet"""
    end = time.time() + 10
    while not truth.rows and time.time() < end:
        time.sleep(0.005)
    return truth.take()


def told(result) -> dict:
    return json.loads(result.content[0].text)


async def main():
    truth, objects = Truth(), obstacles()

    async def call(tool, **arguments):
        return told(await client.call_tool(tool, arguments))

    async def drive(what, place, command, drives=True):
        before, began = since_last(truth)[-1][1:3], time.time()
        answer = await call("go_to", place=place, command=command)
        await anyio.sleep(0.5)
        path = [r[1:] for r in since_last(truth)]
        here, gap_m = path[-1][:2], min(gap(q, objects)[0] for q in path[::6])
        off = math.dist(here, PLACES[place]) if drives else None
        ok = (answer.get("success") is True and off <= MAX_ERROR and gap_m > 0 if drives
              else "refused" in answer and math.dist(before, here) <= STILL)
        record(what, ok, answer=answer, off_m=drives and round(off, 2), gap_m=round(gap_m, 2), seconds=round(time.time() - began, 1))

    async def judge_end(what, before, left):
        """left: where the vehicle was at the moment the drive was ended."""
        await anyio.sleep(6)
        path = since_last(truth)
        end, gap_m = path[-1], min(gap(r[1:], objects)[0] for r in path[::6])
        rolled = [r for r in path if r[0] > left[0] and math.dist(r[1:3], end[1:3]) > 0.005]
        drove, on = math.dist(before, left[1:3]), math.dist(left[1:3], end[1:3])
        late = [r for r in path if r[0] > end[0] - 2]
        record(what, drove > 0.3 and on <= ENDED_WITHIN and math.dist(late[0][1:3], end[1:3]) < 0.01 and gap_m > 0,
               drove_m=round(drove, 2), rolled_on_m=round(on, 2),
               stood_still_after_s=round(rolled[-1][0] - left[0], 1) if rolled else 0.0, gap_m=round(gap_m, 2))

    server = stdio_client(StdioServerParameters(command="bash", args=[str(HERE / "run.sh")], env=dict(os.environ)))
    async with Client(server) as client:
        places = await wait_until_ready(call)
        record("list_places", {p["name"] for p in places.get("places", ())} == set(PLACES), answer=places.get("error"))
        for place, command, drives in STEPS:
            await drive(f"{command} -> {place}", place, command, drives)
        before = since_last(truth)[-1][1:3]
        with anyio.move_on_after(8):
            await call("go_to", place="充電站", command="去充電站")
        await judge_end("Esc while driving", before, truth.rows[-1])
        await drive("a new command after Esc", "工作桌", "改去工作桌")
        end_scene()
        answer = await call("list_places")
        record("Gazebo is closed", "start.sh" in answer.get("error", ""), answer=answer)
        truth.take()
        start_scene()
        await wait_until_ready(call)
        await drive("Gazebo was started again", "貨架", "去貨架")
    for how in ("closed", "killed within half a second"):
        await judge_end(f"the AI program is {how} while driving", *leave_while_driving(how, truth))


async def wait_until_ready(call) -> dict:
    """Asks until the navigation runs, as a user would."""
    with anyio.move_on_after(120):
        while "error" in (answer := await call("list_places")):
            print("     ", answer["error"], flush=True)
    return answer


def leave_while_driving(how: str, truth):
    """Start a drive and go away without a word: now only the server itself can stop the vehicle."""
    p = subprocess.Popen(["bash", str(HERE / "run.sh")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def line(**kw):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", **kw}) + "\n")
        p.stdin.flush()
    line(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "test", "version": "1"}})
    p.stdout.readline()
    line(method="notifications/initialized")
    before = since_last(truth)[-1][1:3]
    line(id=2, method="tools/call", params={"name": "go_to", "arguments": {"place": "充電站", "command": "去充電站"}})
    end = time.time() + 40
    while math.dist(before, truth.rows[-1][1:3] if truth.rows else before) < 1.0 and time.time() < end:
        time.sleep(0.05)
    left = truth.rows[-1]
    if how == "closed":
        p.stdin.close()
    else:
        for s, wait in ((signal.SIGINT, 0.1), (signal.SIGTERM, 0.4), (signal.SIGKILL, 0)):
            p.send_signal(s)
            time.sleep(wait)
    return before, left


if __name__ == "__main__":
    out = Path(sys.argv[1])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    with open(sys.argv[2], "w") as log:
        try:
            start_scene()
            anyio.run(main)
        except BaseException as e:  # noqa: BLE001 - what was measured so far is kept
            record("the test itself", False, error=repr(e)[:400])
            raise
        finally:
            end_scene()
            summary = f"{sum(r['pass'] for r in rows)}/{len(rows)}"
            print("SUMMARY", summary, flush=True)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({"passed": summary, "steps": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    os._exit(0)      # the gz-transport threads crash on a normal exit
