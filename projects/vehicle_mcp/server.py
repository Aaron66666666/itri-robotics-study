#!/usr/bin/env python3
"""The vehicle as an MCP server: any AI program that speaks MCP (Claude Code, ...) can drive it.

  run.sh                      the vehicle in Gazebo (needs projects/factory_scene/scripts/start.sh in another terminal)
  run.sh --fake               no simulator: the vehicle only exists in memory
  run.sh --places FILE.json   another site: its places, same format as ai-agent/robot_agent/places.json

An extra next to the project's own agent: it imports the tools and checks of ai-agent/robot_agent and changes nothing there.

Who decides what:
  the AI             understands the user and picks a tool
  vehicle_policy     code: refuses every drive that the user's own words (`command`) do not ask for
  Nav2               path, speed, collisions
  brake              code: a cancelled call, a closed connection or the end of this program stops the vehicle
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import sys
import threading
import time

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import ToolAnnotations

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-agent"))
from robot_agent.vehicle_tools import (DEFAULT_PLACES, FakeVehicle, VehicleSession, load_places,  # noqa: E402
                                       requested_places, vehicle_policy)

WAIT_FOR_DRIVE = 5.0     # s; a cancelled drive needs up to 3 s to end
REPORT_EVERY = 2.0       # s between two reports of how far it still is

INSTRUCTIONS = """A self-driving vehicle in a simulated factory. It only drives to the places list_places names.
- Call go_to only when the user asks for a drive. `command` is the user's own words, copied exactly: code checks the
  drive against them. Never change them to get past a refusal; explain the refusal to the user instead.
- Several places in one request: one go_to after the other, in the order the user means, with the same `command`. If one
  is not reached, do not drive on.
- "Stop" means the tool stop, at once. Answer questions from list_places without driving.
- Report only what the tools returned, in the user's language. success=false means the vehicle did not arrive."""


class Car:
    """Three actions, and the checks before every drive. May be called from several threads."""

    def __init__(self, connect):
        self._connect = connect                  # makes the vehicle; RuntimeError with the reason if it cannot
        self.session: VehicleSession | None = None
        self.metres_left = 0.0
        self._connecting, self._driving = threading.Lock(), threading.Lock()
        self.last_brake = object()               # a new one with every brake: a drive asked for before it must not start
        self._command, self._check, self._todo, self._first = None, None, set(), 0

    # ---- the connection

    def _ready(self, driving: bool = False) -> VehicleSession:
        with self._connecting:
            vehicle = self.session and self.session.backend
            if vehicle and (driving or not self._driving.locked()) and (
                    getattr(vehicle, "restarted", False) or getattr(vehicle, "_not_ready", lambda: None)()):
                self._disconnect()
            if not self.session:
                self.session = VehicleSession(self._connect())
                self.session.backend.on_progress = self._progress
                self._command = None
            return self.session

    def _disconnect(self) -> None:
        vehicle, self.session = self.session.backend, None
        getattr(vehicle, "close", lambda: None)()

    def _progress(self, place, metres: float) -> None:
        self.metres_left = metres

    # ---- the tools

    def list_places(self) -> dict:
        try:
            return self._ready().list_places()
        except RuntimeError as e:
            return {"error": str(e)}

    def go_to(self, place: str, command: str, last_brake=None) -> dict:
        """last_brake: self.last_brake when the AI asked for this drive."""
        asked = last_brake or self.last_brake
        if not self._driving.acquire(timeout=WAIT_FOR_DRIVE):
            return {"refused": "the vehicle is still driving; wait until that drive has ended, or call stop"}
        try:
            self.metres_left = 0.0
            session = self._ready(driving=True)
            session.backend.resume()
            if self.last_brake is not asked:     # braked while this call waited or connected
                session.backend.halt()
            if not command.strip():
                return {"refused": "`command` is empty: give the user's own words. " + session.where_text()}
            if command != self._command:
                self._new_command(command, session)
            refused = self._check("go_to", {"place": place})
            if refused:
                return {"refused": refused}
            out = session.go_to(place)
            if self._todo <= {p for p, _, d in session.drives[self._first:] if d.get("success")}:
                self._command = None             # done: the same words again are a new command
            return out
        except RuntimeError as e:
            return {"error": str(e)}
        finally:
            if self.last_brake is not asked:
                self._command = None
            self._driving.release()

    def _new_command(self, command: str, session: VehicleSession) -> None:
        self._command, self._first = command, len(session.drives)
        self._check = vehicle_policy(command, session)
        self._todo = set(requested_places(command, tuple(session.places.values()), session.at()))

    def stop(self) -> dict:
        """Does not wait for anything: also while another thread drives or connects."""
        self.last_brake = object()
        self._command = None
        try:
            session = self.session if self._driving.locked() and self.session else self._ready()
            session.backend.halted = True
            return session.stop()
        except RuntimeError as e:
            return {"error": str(e)}

    def brake(self) -> None:
        """Nobody waits for the drive any more: end it. What the user says next is a new command."""
        self.last_brake = object()
        self._command = None
        session = self.session
        if session and self._driving.locked():
            session.backend.halt()

    def close(self) -> None:
        self.brake()
        if self._driving.acquire(timeout=WAIT_FOR_DRIVE):
            self._driving.release()
        if self.session:
            self._disconnect()


def build(car: Car) -> MCPServer:
    server = MCPServer("vehicle", instructions=INSTRUCTIONS)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def list_places() -> dict:
        """The places the vehicle can drive to (name, position, distance) and where the vehicle is now."""
        return await anyio.to_thread.run_sync(car.list_places)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))      # so that the AI program asks the user first
    async def go_to(place: str, command: str, ctx: Context) -> dict:
        """Drive the vehicle to ONE place and wait until it arrives or fails (up to about a minute).

        place: the name of the place, as list_places gives it.
        command: the user's own words that ask for this drive, copied exactly: not translated, shortened or
        rewritten. If they are spread over several messages, join these messages.
        """
        async with anyio.create_task_group() as tg:
            tg.start_soon(_report, car, place, ctx)
            try:
                out = await anyio.to_thread.run_sync(car.go_to, place, command, car.last_brake, abandon_on_cancel=True)
            except anyio.get_cancelled_exc_class():
                car.brake()      # no await here: it must not be possible to cancel the brake
                raise
            tg.cancel_scope.cancel()
        _log(f"go_to {place} | {command} -> {out}")
        return out

    @server.tool()
    async def stop() -> dict:
        """Stop the vehicle where it is."""
        out = await anyio.to_thread.run_sync(car.stop)
        _log(f"stop -> {out}")
        return out

    return server


async def _report(car: Car, place: str, ctx: Context) -> None:
    began = time.monotonic()
    while True:
        await anyio.sleep(REPORT_EVERY)
        left = f"，還有 {car.metres_left:.1f} 公尺" if car.metres_left else ""
        await ctx.report_progress(round(time.monotonic() - began, 2), None, f"開往{place}{left}")


def _log(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, file=sys.stderr, flush=True)      # stdout belongs to the protocol


def serve(car: Car) -> None:
    def end(*_):
        car.close()
        os._exit(0)      # a normal exit would wait for the thread that reads stdin
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, end)
    try:
        build(car).run("stdio")
    finally:
        car.close()


def wait_until_it_takes_goals(vehicle, timeout: float) -> None:
    """Nav2 can be reached, and knows where the vehicle is, a few seconds before it is switched on and accepts a drive."""
    from lifecycle_msgs.msg import State
    from lifecycle_msgs.srv import GetState
    client, end = vehicle.node.create_client(GetState, "/bt_navigator/get_state"), time.monotonic() + timeout
    while time.monotonic() < end:
        if client.wait_for_service(0.5):
            answer = client.call_async(GetState.Request())       # the vehicle's own thread handles the answer
            while not answer.done() and time.monotonic() < end:
                time.sleep(0.02)
            if answer.done() and answer.result().current_state.id == State.PRIMARY_STATE_ACTIVE:
                return
        time.sleep(0.2)
    vehicle.close()
    raise RuntimeError("導航還在啟動，請等幾秒再試")


def connect_to_gazebo(places):
    from rclpy.clock import JumpThreshold                     # only here: needs ROS 2
    from rclpy.duration import Duration
    from robot_agent.nav2_vehicle import Nav2Vehicle
    vehicle = Nav2Vehicle(places, ready_timeout=20.0)
    wait_until_it_takes_goals(vehicle, 20.0)
    # This program outlives Gazebo. Started again, Gazebo's clock jumps back to 0 and every old position is wrong.
    back = JumpThreshold(min_forward=None, min_backward=Duration(seconds=-1), on_clock_change=False)
    vehicle.watch_clock = vehicle.node.get_clock().create_jump_callback(
        back, post_callback=lambda _: setattr(vehicle, "restarted", True))
    return vehicle


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fake", action="store_true", help="a vehicle in memory, no simulator")
    p.add_argument("--places", type=Path, help="the places of another site")
    a = p.parse_args()
    places = load_places(a.places) if a.places else DEFAULT_PLACES

    def connect():
        if a.fake:
            return FakeVehicle(places)
        return connect_to_gazebo(places)
    serve(Car(connect))


if __name__ == "__main__":
    main()
