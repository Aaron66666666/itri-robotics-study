"""Tools for language control of the self-driving vehicle (stage 1 of docs/plan_vehicle.md).

The agent can ask which places there are (list_places), drive to one (go_to) and stop.
Places are data (places.json), never named in the prompt or the code, so that a new place
in the scene needs only a new entry. The coordinates are parking spots in
projects/factory_scene (where the middle of the two big wheels stands), not the objects.

FakeVehicle is an in-memory vehicle for tests and training data (no ROS, no GPU).
Nav2Vehicle (nav2_vehicle.py) drives the one in Gazebo and has the same interface.

Rules that must hold are enforced in code (vehicle_policy), not only in the prompt: only
places on the list, only places the user asked for, never one the user ruled out, no
driving for a question or a "stop". The language model never sends speeds.
"""

from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path

from .tools import Tool

AT_RADIUS = 0.5       # m; the vehicle is "at" a place within this distance of its parking spot
ARRIVAL_ERROR = 0.34  # m; the largest arrival error measured with Nav2 (2026-11-28, 0.20-0.34 m)

# Why a drive did not arrive. Both vehicles say it in the same words, so the model meets in training
# what it will hear in Gazebo.
NO_PATH = "the planner found no path"
STOPPED_ON_THE_WAY = "stopped by the user on the way"
BLOCKED_ON_THE_WAY = "stopped on the way: the way is blocked"
TOOK_TOO_LONG = "stopped on the way: the time limit was reached"


@dataclass(frozen=True)
class Place:
    id: str
    zh: tuple[str, ...]      # Chinese names, the first one is shown to the model
    en: tuple[str, ...]
    x: float
    y: float
    yaw: float = 0.0


def load_places(path) -> tuple[Place, ...]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    places = tuple(Place(r["id"], tuple(r["zh"]), tuple(r.get("en", ())), float(r["x"]), float(r["y"]),
                         float(r.get("yaw", 0.0))) for r in rows)
    names = [n for p in places for n in (*p.zh, *(e.lower() for e in p.en))]
    if not places or any(not p.zh for p in places):
        raise ValueError(f"{path}: needs at least one place, each with a Chinese name")
    if len({p.id for p in places}) != len(places) or len(set(names)) != len(names):
        raise ValueError(f"{path}: two places share an id or a name")
    return places


DEFAULT_PLACES = load_places(Path(__file__).with_name("places.json"))


class FakeVehicle:
    """In-memory vehicle: a drive ends within the arrival error measured with Nav2.
    unreachable: places the planner finds no path to; cut_short: {place id: why} drives that end half-way."""

    def __init__(self, places=DEFAULT_PLACES, start=(0.0, 0.0, 0.0), seed: int = 0,
                 unreachable=(), moving_to: str | None = None, cut_short=None):
        self.places = {p.id: p for p in places}
        self.x, self.y, self.yaw = start
        self.rng = random.Random(seed)
        self.unreachable = set(unreachable)
        self.cut_short = dict(cut_short or {})
        self.moving_to = moving_to
        self.trips: list[str] = []
        self.stops = 0

    def pose(self) -> tuple[float, float, float]:
        return self.x, self.y, self.yaw

    def drive(self, place: Place) -> tuple[bool, str]:
        self.moving_to = None
        if place.id in self.unreachable:
            return False, NO_PATH
        if place.id in self.cut_short:
            # the point on the straight line, not close to either end, that is furthest from every place
            line = [(self.x + f * (place.x - self.x), self.y + f * (place.y - self.y))
                    for f in (self.rng.uniform(0.2, 0.8) for _ in range(8))]
            self.x, self.y = max(line, key=lambda q: min(math.dist(q, (p.x, p.y)) for p in self.places.values()))
            return False, self.cut_short[place.id]
        r, a = self.rng.uniform(0.0, ARRIVAL_ERROR), self.rng.uniform(-math.pi, math.pi)
        self.x, self.y, self.yaw = place.x + r * math.cos(a), place.y + r * math.sin(a), place.yaw
        self.trips.append(place.id)
        return True, "ok"

    def stop(self) -> None:
        self.stops += 1
        self.moving_to = None


class VehicleSession:
    """Tool functions over a backend (FakeVehicle or Nav2Vehicle)."""

    def __init__(self, backend):
        self.backend = backend

    @property
    def places(self) -> dict[str, Place]:
        return self.backend.places

    def _distance(self, p: Place) -> float:
        x, y, _ = self.backend.pose()
        return math.hypot(p.x - x, p.y - y)

    def at(self) -> str | None:
        near = min(self.places.values(), key=self._distance)
        return near.id if self._distance(near) <= AT_RADIUS else None

    def name(self, pid: str | None) -> str:
        """What the model sees: the Chinese name, never the id."""
        return self.places[pid].zh[0] if pid in self.places else "none"

    def at_text(self) -> str:
        """Where the vehicle is, for the model; between places it took "none" for the nearest one."""
        return self.name(self.at()) if self.at() else "not at any place (不在任何地點，在路上)"

    def where_text(self) -> str:
        x, y, _ = self.backend.pose()
        return f"The vehicle is {'at ' if self.at() else ''}{self.at_text()}, x={x:.2f}, y={y:.2f}."

    def resolve(self, given) -> str | None:
        """The place meant by any of its names (or its id): 「架子」, "the shelf", 「貨架旁邊」."""
        text = re.sub(r"^the\s+", "", str(given or "").strip(), flags=re.I).lower()
        for p in self.places.values():
            if text in (p.id.lower(), *(z.lower() for z in p.zh), *(e.lower() for e in p.en)):
                return p.id
        named = {pid for _, pid in _find(text, tuple(self.places.values()))}
        return named.pop() if len(named) == 1 else None

    def names(self) -> str:
        return "、".join(p.zh[0] for p in self.places.values())

    def list_places(self) -> dict:
        x, y, _ = self.backend.pose()
        return {
            "vehicle": {"x": round(x, 2), "y": round(y, 2), "at": self.at_text(),
                        "moving_to": self.name(self.backend.moving_to)},
            "places": [{"name": p.zh[0], "x": p.x, "y": p.y, "distance_m": round(self._distance(p), 1)}
                       for p in self.places.values()],
            "note": "Positions are parking spots on the map (metres); distances are straight lines. "
                    "The vehicle can only drive to these places.",
        }

    def go_to(self, place: str) -> dict:
        pid = self.resolve(place)
        if pid is None:
            return {"error": f"there is no place '{place}'; the places are {self.names()}. "
                             + self.where_text()}
        name = self.name(pid)
        if self.at() == pid:
            self.backend.stop()
            return {"success": True, "place": name, "at": name, "note": "already there, not moved"}
        ok, message = self.backend.drive(self.places[pid])
        out = {"success": ok and self.at() == pid, "place": name, "at": self.at_text(),
               "distance_from_target_m": round(self._distance(self.places[pid]), 2)}
        if not ok:
            out["error"] = message
        return out

    def stop(self) -> dict:
        was = self.name(self.backend.moving_to)
        self.backend.stop()
        x, y, _ = self.backend.pose()
        return {"stopped": True, "was_moving_to": was, "x": round(x, 2), "y": round(y, 2), "at": self.at_text()}


CLAUSE = r"[，。,.;；、！!？?\n]|然後|接著|再|\bbut\b|\bthen\b|\band\b"
GO = (r"去|到|開|回|前往|移動|走|跑|停在|停靠|靠近|過來|該充電|在.{1,8}等|需要(?:一台|這台|那台)?車|"
      r"\bneed (?:the|a|this) (?:car|vehicle|robot|cart)\b|\b(?:go|drive|move|head|return|park|come|get|take|bring|stop at)\b")
QUESTION = (r"多遠|多久|多少|幾公尺|距離|在哪|哪[裡些個幾一]|什麼地方|叫(?:做)?什麼|是不是|到.{0,8}了(?:嗎|沒)|在.{1,8}嗎|"
            r"\b(?:how far|how long|where|which|what)\b|^\s*(?:is|are|was|did|has)\b")
# 「可不可以」「要不要」 ask for something; 「不可以」「不要」 rule it out.
NOT = (r"(?<!要)不要|不准|(?<!可)不可以|(?<!想)不想|(?<!用)不用|不需要|(?<!去)不去|不是|(?<!特)別(?![的人])|避開|繞開|不經過|"
       r"\b(?:avoid|don['’]?t|do not|never|without|not)\b")
# The place a drive starts from: 「從充電站開到…」「離開充電站」 "from the shelf".
LEAVE = r"(?:從|離開|\b(?:from|leave)\s+(?:the\s+)?)$"
# Going to the place named in the clause before: 「充電站有人在等，快點過去」 (2026-12-29).
THERE = r"過去(?:看|一下|一趟|吧|$)|去看(?:看|一下)|去一[下趟]|\bgo (?:over )?there\b"
# 「停在原地」 is a stop, 「停在廁所」 and 「停車場」 are places to go to.
STOP = (r"(?<!不要)(?<!不用)(?<!別)停(?!靠|到|去|車[場位格點區]|在(?!原地|這|此))|不要再?動|別再?動|煞車|"
        r"(?<!don't )(?<!don’t )(?<!not )\b(?:stop|halt|freeze)\b")


def _find(text: str, places) -> list[tuple[int, str]]:
    """(position, place id) of every place named in the text; the longest name wins."""
    names = sorted(((n, p.id, zh) for p in places for zh, ns in ((True, p.zh), (False, p.en)) for n in ns),
                   key=lambda t: -len(t[0]))
    taken, out = [False] * len(text), []
    for name, pid, zh in names:
        pattern = re.escape(name) if zh else r"\b" + re.escape(name) + r"\b"
        for m in re.finditer(pattern, text, re.I):
            if not any(taken[m.start():m.end()]):
                taken[m.start():m.end()] = [True] * (m.end() - m.start())
                out.append((m.start(), pid))
    return sorted(out)


def _read(task: str, places) -> tuple[list[str], set[str], bool]:
    """(places to go to in order, places ruled out, whether the user asks for a drive at all)."""
    wanted, avoided, drive, named = [], set(), False, []
    for clause in re.split(CLAUSE, task, flags=re.I):
        no = re.search(NOT, clause, re.I)
        before = clause[:no.start()] if no else clause
        if no:
            avoided |= {pid for _, pid in _find(clause[no.start():], places)}
        if re.search(QUESTION, clause, re.I):
            continue
        here = [pid for i, pid in _find(before, places) if not re.search(LEAVE, before[:i], re.I)]
        if not re.search(GO, before, re.I):
            named = here or named
            continue
        drive = True
        if not here and not wanted and re.search(THERE, before.strip(), re.I):
            here = named[-1:]
        wanted += [pid for pid in dict.fromkeys(here) if pid not in wanted]
    if not drive and not avoided and not re.search(QUESTION, task, re.I):
        # 「貨架，謝謝」: a place and nothing else is a request to go there
        first = re.split(CLAUSE, task, flags=re.I)[0]
        wanted = [pid for _, pid in _find(first, places)][:1] if any(first.strip() in p.zh for p in places) else []
        drive = bool(wanted)
    return [p for p in wanted if p not in avoided], avoided, drive


def requested_places(task: str, places) -> list[str]:
    return _read(task, places)[0]


def avoided_places(task: str, places) -> set[str]:
    return _read(task, places)[1]


def stop_only(task: str, places) -> bool:
    """「停下來」, not 「停在門口」, 「去充電站停下來」 or a question 「哪些點可以停？」."""
    told = any(re.search(STOP, c, re.I) and not re.search(QUESTION + r"|(?:去|到|前往)(?!這|此|了).*停", c, re.I)
               for c in re.split(r"[，。,.;；、！!？?\n]", task))
    return told and not requested_places(task, places)


def vehicle_policy(task: str, session: VehicleSession):
    places = tuple(session.places.values())
    wanted, avoided, drive = _read(task, places)
    stop = stop_only(task, places)

    def check(name: str, args: dict):
        if name != "go_to":
            return None   # looking and stopping are always allowed
        reason = why_not(args)
        return f"{reason}. {session.where_text()}" if reason else None

    def why_not(args: dict):
        place = session.resolve(args.get("place"))
        if place is None:
            return (f"there is no place '{args.get('place')}'; the places are {session.names()}. If the user wants "
                    "to go anywhere else, tell the user (in Traditional Chinese) that it is not on the list")
        name = session.name(place)
        if place in avoided:
            return f"the user said the vehicle must not go to {name}; do not drive there"
        if stop:
            return "the user only said to stop; call stop and do not drive anywhere"
        if not drive:
            return "the user only asked a question; answer it and do not drive anywhere"
        if place not in wanted:
            return (f"the user did not ask to go to {name}; do not drive there. If the place the user wants is not "
                    "on the list, tell the user (in Traditional Chinese) and do not drive")
        return None
    return check


def build_vehicle_tools(session: VehicleSession) -> list[Tool]:
    nothing = {"type": "object", "properties": {}, "required": []}
    return [
        Tool("list_places",
             "Returns the places the vehicle can drive to (name, position, distance) and where the vehicle is now.",
             nothing, lambda: session.list_places()),
        Tool("go_to",
             "Drive the vehicle to ONE place and wait until it arrives or fails.",
             {"type": "object", "properties": {"place": {"type": "string", "description": "the name of the place, as the user said it"}},
              "required": ["place"]},
             lambda place: session.go_to(place)),
        Tool("stop", "Stop the vehicle where it is.", nothing, lambda: session.stop()),
    ]


VEHICLE_SYSTEM_PROMPT = """You control a self-driving vehicle in a simulated \
factory. You can ask which places there are and where the vehicle is \
(list_places), drive to one place (go_to) and stop (stop).

Rules:
- To drive, call go_to with the name of the place the user asked for. If \
there is no such place, the tool says so and names the places there are: then \
do not drive anywhere, and tell the user.
- Only drive to a place the user asked for. For a command to stop, call stop \
at once.
- For a question, call list_places, answer from it, and do not drive or stop.
- If a tool returns an error or a refusal, read it and act on it yourself \
(call the right tool, or explain the problem to the user). Never ask the user \
to call a tool, and never end with a plan or a promise.
- Only report results that come from tool outputs; never invent positions, \
distances or outcomes. If go_to returns success=false, report that honestly.
- Finish with one or two short sentences: where the vehicle is now and \
anything that failed. Then stop: no question, no advice, no offer of more help.
- Always write in Traditional Chinese (繁體中文, Taiwan usage). Never use \
Simplified Chinese characters. Use the names of the places exactly as the \
tools give them."""
