"""The MCP server without Gazebo: what it lets through, and that nothing keeps driving when nobody watches.

  cd projects/vehicle_mcp && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ~/mcp_venv/bin/python -m pytest -q -p no:cacheprovider tests
"""
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import anyio
import pytest

pytest.importorskip("mcp")
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from mcp import Client, StdioServerParameters, stdio_client  # noqa: E402
import server  # noqa: E402
from robot_agent.vehicle_tools import BLOCKED_ON_THE_WAY, STOPPED_ON_THE_WAY, FakeVehicle  # noqa: E402


class SlowVehicle(FakeVehicle):
    """Every drive takes `seconds`, and ends at once when it is stopped."""

    def __init__(self, seconds=30.0, **kw):
        super().__init__(**kw)
        self.seconds, self._stop, self.on_progress, self.closed = seconds, threading.Event(), None, False

    def drive(self, place):
        self._stop.clear()
        if self.halted:
            return False, STOPPED_ON_THE_WAY
        self.moving_to = place.id
        end = time.time() + self.seconds
        while time.time() < end:
            if self.on_progress:
                self.on_progress(place, end - time.time())
            if self._stop.wait(0.02):
                self.moving_to = None
                return False, STOPPED_ON_THE_WAY
        return super().drive(place)

    def stop(self):
        super().stop()
        self._stop.set()

    def close(self):
        self.closed = True


def car(vehicle=None, **kw):
    vehicle = vehicle or FakeVehicle(**kw)
    return server.Car(lambda: vehicle), vehicle


def wait_for(what, seconds=5.0):
    end = time.time() + seconds
    while not what() and time.time() < end:
        time.sleep(0.01)
    return what()


# ---- the checks of the original program hold here too

def test_drives_to_the_place_the_user_asked_for():
    c, v = car()
    out = c.go_to("貨架", "幫我去貨架")
    assert out["success"] and out["at"] == "貨架" and v.trips == ["shelf"]


@pytest.mark.parametrize("place,command", [
    ("門口", "去貨架"),                 # not asked for
    ("門口", "不要去門口"),             # ruled out
    ("貨架", "貨架離這裡多遠？"),       # a question
    ("貨架", "停下來"),                 # a stop
    ("倉庫", "去倉庫"),                 # no such place
    ("貨架", ""),                       # the user's words are missing
])
def test_refuses_what_the_user_did_not_ask_for(place, command):
    c, v = car()
    out = c.go_to(place, command)
    assert out["refused"] and "success" not in out and v.trips == []


def test_several_places_only_in_the_order_the_user_means():
    c, v = car()
    command = "去貨架之前先去工作桌"
    assert "工作桌" in c.go_to("貨架", command)["refused"]
    assert c.go_to("工作桌", command)["success"] and c.go_to("貨架", command)["success"]
    assert v.trips == ["workbench", "shelf"]


def test_does_not_drive_on_after_a_place_that_was_not_reached():
    c, v = car(cut_short={"shelf": BLOCKED_ON_THE_WAY})
    command = "先去貨架，再去門口"
    assert c.go_to("貨架", command)["success"] is False
    assert "did not get to" in c.go_to("門口", command)["refused"] and v.trips == []


def test_the_same_words_again_are_a_new_command():
    c, v = car()
    command = "先去貨架，再去工作桌"
    for _ in range(2):
        assert "before" in c.go_to("工作桌", command)["refused"]
        assert c.go_to("貨架", command)["success"] and c.go_to("工作桌", command)["success"]
    assert v.trips == ["shelf", "workbench"] * 2


def test_the_same_words_work_after_a_stop():
    c, v = car(SlowVehicle(seconds=0.1))
    c.stop()
    assert c.go_to("門口", "去門口")["success"]
    c.go_to("貨架", "去貨架")
    c.stop()
    assert c.go_to("貨架", "去貨架")["success"]


# ---- stopping

def test_stop_ends_a_drive_at_once():
    c, v = car(SlowVehicle())
    out = {}
    t = threading.Thread(target=lambda: out.update(c.go_to("貨架", "去貨架")))
    t.start()
    assert wait_for(lambda: v.moving_to)
    began = time.time()
    assert c.stop()["was_moving_to"] == "貨架"
    t.join(2)
    assert time.time() - began < 1 and out["success"] is False and out["error"] == STOPPED_ON_THE_WAY


def test_a_brake_while_still_connecting_prevents_the_drive():
    v, go = SlowVehicle(), threading.Event()
    c = server.Car(lambda: go.wait(5) and v)
    out = {}
    t = threading.Thread(target=lambda: out.update(c.go_to("貨架", "去貨架")))
    t.start()
    time.sleep(0.1)
    c.brake()
    go.set()
    t.join(2)
    assert not t.is_alive() and out["refused"] and v.trips == []


def test_a_second_drive_does_not_start_while_the_first_runs(monkeypatch):
    monkeypatch.setattr(server, "WAIT_FOR_DRIVE", 0.1)
    c, v = car(SlowVehicle())
    t = threading.Thread(target=c.go_to, args=("貨架", "去貨架"))
    t.start()
    assert wait_for(lambda: v.moving_to)
    assert "still driving" in c.go_to("門口", "去門口")["refused"] and v.moving_to == "shelf"
    c.brake()
    t.join(2)


def test_close_stops_the_vehicle_first():
    c, v = car(SlowVehicle())
    t = threading.Thread(target=c.go_to, args=("貨架", "去貨架"))
    t.start()
    assert wait_for(lambda: v.moving_to)
    c.close()
    t.join(2)
    assert v.closed and v.halted and v.trips == []


# ---- the simulation is not running, or was started again

def test_says_why_when_the_navigation_is_not_running_and_tries_again_next_time():
    tries = []

    def connect():
        tries.append(1)
        if len(tries) == 1:
            raise RuntimeError("導航沒有在執行")
        return FakeVehicle()
    c = server.Car(connect)
    assert "導航沒有在執行" in c.list_places()["error"]
    assert c.list_places()["vehicle"]


def test_connects_again_and_forgets_the_old_stops_after_the_simulation_was_started_again():
    vehicles = [SlowVehicle(seconds=0), SlowVehicle(seconds=0)]
    made = iter(vehicles)
    c = server.Car(lambda: next(made))
    command = "先去貨架，再去門口"
    assert c.go_to("貨架", command)["success"]
    vehicles[0].restarted = True
    assert "before" in c.go_to("門口", command)["refused"]
    assert vehicles[0].closed and c.session.backend is vehicles[1]


def test_remembers_the_stops_already_made_while_the_user_thinks(monkeypatch):
    c, v = car()
    command = "先去工作桌，再去貨架，最後去門口"
    assert c.go_to("工作桌", command)["success"] and c.go_to("貨架", command)["success"]
    now = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: now() + 600)       # ten minutes until the user allows the next drive
    assert c.go_to("門口", command).get("success") and v.trips == ["workbench", "shelf", "door"]


# ---- over the protocol

def run(test, srv_or_params, *args, **kw):
    async def main():
        with anyio.fail_after(30):
            async with Client(srv_or_params, **kw) as client:
                return await test(client, *args)
    return anyio.run(main)


def told(result) -> dict:
    """What the AI reads: one block of JSON, with readable Chinese."""
    (block,) = result.content
    assert not result.is_error and "\\u" not in block.text
    return json.loads(block.text)


def test_offers_three_tools_and_no_speeds():
    async def check(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == {"list_places", "go_to", "stop"}
        assert set(tools["go_to"].input_schema["properties"]) == {"place", "command"}
        assert tools["list_places"].annotations.read_only_hint and not tools["go_to"].annotations.read_only_hint
        places = told(await client.call_tool("list_places", {}))
        assert len(places["places"]) == 4
    run(check, server.build(car()[0]))


def test_cancelling_a_call_stops_the_vehicle():
    c, v = car(SlowVehicle())

    async def check(client):
        with anyio.move_on_after(0.5):
            await client.call_tool("go_to", {"place": "貨架", "command": "去貨架"})
        await anyio.sleep(0.5)
        assert v.halted and v.moving_to is None and v.trips == []
        again = told(await client.call_tool("list_places", {}))
        assert again["vehicle"]["moving_to"] == "none"
    run(check, server.build(c))


def test_a_cancelled_call_that_waited_for_its_turn_never_drives():
    c, v = car(SlowVehicle())

    async def check(client):
        with anyio.move_on_after(0.8):
            async with anyio.create_task_group() as tg:
                tg.start_soon(client.call_tool, "go_to", {"place": "貨架", "command": "去貨架"})
                await anyio.sleep(0.3)
                tg.start_soon(client.call_tool, "go_to", {"place": "門口", "command": "去門口"})
        await anyio.sleep(1.0)
        assert v.moving_to is None and v.trips == []
    try:
        run(check, server.build(c))
    finally:
        c.brake()


def test_reports_how_far_it_still_is(monkeypatch):
    monkeypatch.setattr(server, "REPORT_EVERY", 0.05)
    c, _ = car(SlowVehicle(seconds=0.5))
    heard = []

    async def note(progress, total, message):
        heard.append((progress, message))

    async def check(client):
        await client.call_tool("go_to", {"place": "貨架", "command": "去貨架"}, progress_callback=note)
    run(check, server.build(c))
    assert len(heard) >= 3 and "貨架" in heard[0][1] and [p for p, _ in heard] == sorted(p for p, _ in heard)


def test_run_sh_speaks_mcp_over_stdio():
    async def check(client):
        out = told(await client.call_tool("go_to", {"place": "the shelf", "command": "Go to the shelf"}))
        assert out["success"] and out["at"] == "貨架"
        assert "refused" in told(await client.call_tool("go_to", {"place": "門口", "command": "去貨架"}))
    run(check, stdio_client(StdioServerParameters(command="bash", args=[str(HERE / "run.sh"), "--fake"])))


SLOW = f"""
import sys; sys.path[:0] = [{str(HERE)!r}, {str(HERE / 'tests')!r}]
from test_server import SlowVehicle, server
class Loud(SlowVehicle):
    def stop(self):
        super().stop(); print("BRAKED", file=sys.stderr, flush=True)
server.serve(server.Car(Loud))
"""
HELLO = ('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},'
         '"clientInfo":{"name":"test","version":"1"}}}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
GO = ('{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"go_to",'
      '"arguments":{"place":"貨架","command":"去貨架"}}}\n')


@pytest.mark.parametrize("end", ["closed", "terminated", "killed in a hurry"])
def test_the_vehicle_stops_when_the_ai_program_goes_away(end):
    p = subprocess.Popen([sys.executable, "-c", SLOW], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    p.stdin.write(HELLO)
    p.stdin.flush()
    assert '"id":1' in p.stdout.readline()
    p.stdin.write(GO)
    p.stdin.flush()
    time.sleep(1.0)
    began = time.time()
    if end == "closed":
        p.stdin.close()
        p.stdin = None
    elif end == "terminated":
        p.send_signal(signal.SIGTERM)
    else:
        for s, wait in ((signal.SIGINT, 0.1), (signal.SIGTERM, 0.4), (signal.SIGKILL, 0)):
            p.send_signal(s)
            time.sleep(wait)
    _, err = p.communicate(timeout=15)
    assert "BRAKED" in err and time.time() - began < 8, err[-800:]
