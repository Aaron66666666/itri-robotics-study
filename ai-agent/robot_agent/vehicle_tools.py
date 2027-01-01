"""Tools for language control of the self-driving vehicle (stages 1 and 2 of docs/plan_vehicle.md).

The agent can ask which places there are (list_places), drive to one (go_to) and stop.
Places are data (places.json), never named in the prompt or the code, so that a new place
in the scene needs only a new entry. The coordinates are parking spots in
projects/factory_scene (where the middle of the two big wheels stands), not the objects.

FakeVehicle is an in-memory vehicle for tests and training data (no ROS, no GPU).
Nav2Vehicle (nav2_vehicle.py) drives the one in Gazebo and has the same interface.

Rules that must hold are enforced in code (vehicle_policy), not only in the prompt: only
places on the list, only places the user asked for, never one the user ruled out, no
driving for a question or a "stop"; with several places in one command, the order the user
means, and no driving on after a stop that was not reached or after the user said stop.
The language model never sends speeds.
"""

from __future__ import annotations

import json
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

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
        self.halted = False      # the user said stop: no more driving until the next command

    def pose(self) -> tuple[float, float, float]:
        return self.x, self.y, self.yaw

    def drive(self, place: Place) -> tuple[bool, str]:
        self.moving_to = None
        if self.halted:
            return False, STOPPED_ON_THE_WAY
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

    def halt(self) -> None:
        self.halted = True
        self.stop()

    def resume(self) -> None:
        self.halted = False


class VehicleSession:
    """Tool functions over a backend (FakeVehicle or Nav2Vehicle)."""

    def __init__(self, backend):
        self.backend = backend
        self.drives: list[tuple[str | None, str, dict]] = []     # (place id, name given, answer) of every go_to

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
        out = self._go_to(place)
        self.drives.append((self.resolve(place), str(place), out))
        return out

    def _go_to(self, place: str) -> dict:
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


CLAUSE = r"[，。,.;；、！!？?\n]|然後|接著|(?<!最後)再|\bbut\b|\bthen\b|\band\b"
GO = (r"去|到|開(?!著|會|關|放|燈|門(?!口))|回|前往|移動|走|跑|巡|折返|返回|第[一二三四五]站|換(?!電)|經過|停在|停靠|靠近|過來|該充電|先充電|在.{1,8}等|需要(?:一台|這台|那台)?車|"
      r"\bneed (?:the|a|this) (?:car|vehicle|robot|cart)\b|\bround trip\b|\b(?:go|going|run|drive|move|head|return|park|come|get|take|bring|"
      r"(?:stop|swing|drop) (?:at|by)|pick up|visit|collect|fetch|deliver|finish|end)\b|在.{1,8}停|送(?:進|往)|運往|給.{1,8}|"
      r"繞(?:去|到|一[圈趟下])|在.{1,8}待命|叫車|直奔")
# ... and with the name of a place right behind the verb: 「把料送貨架」「快來貨架」「停貨架旁邊」, or right before 「一趟」 (2027-01-02).
# 「我把料送貨架了」 tells what is done already, 「放貨架就好了」 does not.
GO_NAME = (r"(?:送|載|運|搬|放|拿|帶|推|端|收|往|來|停|衝|奔|改成?|換成|下一?[站個]|下個點|目的地|目標)(?:是|：)?(?:{names})(?!(?:(?![就好]).)*了\s*$)|"
           r"(?:{names})(?:那邊|這邊)?一趟")
QUESTION = (r"多遠|比較近的是|多久|多少|幾公尺|距離|在哪|哪[裡些個幾一]|什麼地方|叫(?:做)?什麼|是不是|到.{0,8}了(?:嗎|沒)|在.{1,8}嗎|"
            r"\b(?:how far|how long|where|which|what)\b|^\s*(?:is|are|was|did|has)\b")
# 「可不可以」「要不要」 ask for something; 「不可以」「不要」 rule it out.
NOT = (r"(?<!要)不要|不准|(?<!可)不可以|(?<!想)不想|(?<!用)不用|不需要|(?<!去)不去|不是|(?<!特)別(?![的人])|避開|繞開|不經過|"
       r"\b(?:avoid|don['’]?t|do not|never|without|not)\b")
# The place a drive starts from: 「從充電站開到…」「離開充電站」 "from the shelf".
LEAVE = r"(?:從|離開|\b(?:from|leave)\s+(?:the\s+)?)$"
# Going to the place named in the clause before: 「充電站有人在等，快點過去」 (2026-12-29).
THERE = (r"過去(?:看|一下|一趟|吧|$)|去看(?:看|一下)|去幫忙|去一[下趟]|\bgo (?:over )?there\b|"
         r"過來(?!的)|去(?:拿|取|領|收|搬|載|接|找|幫|關|修|清|掃|擦|等|處理|整理|檢查|確認)|(?:拿|交|送|帶|遞)(?:過去|去)?給[他她]|\bcome (?:over|here)\b")
I_AM_AT = r"(?:我們?|人)(?:現在|正)?在|\bI(?:['’]m| am) (?:in|at)\b"       # 「你可以過來嗎？我在書房」
# 「貨架有一箱料，去載來工作桌」: both places, the one named before comes first.
FETCH = r"去(?:拿|取|領|收|搬|載|接)(?:過?[來去]|到|回|給)"
# 「不是貨架，是門口啦」「我說的是門口，不是貨架」: only after or before a place that is ruled out, so that
# 「車子不是在門口，是在貨架」 stays a remark.
WRONG = r"不是[^在，,]{{0,4}}(?:{names})|[說講弄搞]錯"
CORRECTION = r"^\s*(?:不對|我|應該|而|其實|要)*(?:[說講指要]的?)?是"
PARTICLES = r"[啦喔哦呀啊吧耶嘛才對\s]+$"
# 「浴室門口」 is the door of a room, not the place called 「門口」.
DOORS = r"門口|大門|前門|後門|入口|出口|door|entrance|exit"
OF_A_ROOM = r"(?:[室房間廳館店院樓廠庫梯所校司]|\b(?:\w*room|office|lab|kitchen|hall|warehouse|store|shop|elevator|toilet|garage)\s+)$"
# 「停在原地」 is a stop, 「停在廁所」 and 「停車場」 are places to go to.
STOP = (r"(?<!不要)(?<!不用)(?<!別)停(?!靠|到|去|車[場位格點區]|在(?!原地|這|此))|不要再?動|別再?動|煞車|"
        r"(?<!don't )(?<!don’t )(?<!not )\b(?:stop(?! by| at (?!once))|halt|freeze)\b")
# ---- several places in one command (2026-12-31)
# Something is carried from the place, so it is a stop: 「從貨架搬一箱料去門口」, not 「把車從貨架開到門口」.
CARGO = (r"(?:搬|載|拿|取|領|運|送|接)(?!車)|\b(?:bring|take|carry|deliver|fetch|move)\b"
         r"(?!\s+(?:(?:the|this|my)\s+)?(?:car|vehicle|robot|cart|it)\b)")
THE_VEHICLE = r"(?:把|將|讓|叫)?(?:這[台輛])?車[子輛]?$"         # 「把車從…」: the vehicle itself is moved
# 「退貨口收完貨，直接送去…」 is a stop; 「貨架的東西拿完了」 tells what is done already.
WORK_THERE = r"(?:收|拿|裝|載|搬|領|取|看|弄|跑|卸|巡)完(?!了)"
# 「貨架拿一箱料，送去門口」: the same with something taken there, not yet taken 「貨架拿了一箱料」.
TAKEN_THERE = r"(?:{names})(?:那邊|那裡|這邊)?(?:拿|取|領|搬|載|裝)(?!.*了)"
BUT_NOT = r"除(?:了|去)?(?={names})"          # 「除了貨架，其他地方都去」, not 「除了貨架，還要去門口」
BESIDE_NEXT = r"^(?:那邊|那裡)?(?:旁邊|隔壁|對面|附近|後面|前面|左邊|右邊|旁)的(?:那[個張台])?$"     # 「貨架旁邊的工作桌」
BACK = (r"回來|回(?:到)?(?:這裡|這邊|原[位處地點]|原來|出發|起點)|來回(?!收)|回去(?=$|吧|了)|折返|原路返回|(?:返回|回到?)(?:目前|現在|剛才|剛剛)的(?:位置|地方)|"
        r"\b(?:come|get|drive|head) (?:right |straight )?back\b(?! to)|"
        r"\b(?:return|back) here\b|\bround trip\b")
ROUND_TRIP = r"來回|round"      # comes before the place: 「來回一趟貨架」
FIRST = r"先(?!生|前)|首先|(?<!不)經過|路過|\bfirst\b"
LAST = r"最後|\b(?:finally|finish|end|last)\b"
NOT_BEFORE = r"^(?:那邊|那裡)?(?:(?:之前|以前|前(?![面方往台門]))|的?(?:路上|途中)|最後)"       # after the name: 「去門口之前先…」
BEFORE_EN = r"\bbefore\s+(?:you\s+)?(?:go(?:ing)?\s+to\s+)?(?:the\s+)?$|\bon (?:your|the) way (?:back )?to (?:the )?$"
EITHER = r"或(?!許)|\bor\b"


def _find(text: str, places) -> list[tuple[int, str]]:
    """(position, place id) of every place named in the text; the longest name wins."""
    return [(i, pid) for i, _, pid in _named(text, places)]


def _named(text: str, places) -> list[tuple[int, int, str]]:
    """The same with the end of the name: (start, end, place id). Of two that overlap, 大門 and 門口 in 「大門口」, the first."""
    found = []
    for p in places:
        for zh, names in ((True, p.zh), (False, p.en)):
            for name in names:
                pattern = re.escape(name) if zh else r"\b" + re.escape(name) + r"\b"
                found += [(m.start() - m.end(), m.start(), m.end(), p.id, name) for m in re.finditer(pattern, text, re.I)]
    taken, out = [False] * len(text), []
    for _, start, end, pid, name in sorted(found):
        if not any(taken[start:end]):
            taken[start:end] = [True] * (end - start)
            if not (re.fullmatch(DOORS, name, re.I) and re.search(OF_A_ROOM, text[:start], re.I)):
                out.append((start, end, pid))
    return sorted(out)


class Reading(NamedTuple):
    wanted: list[str]        # places to go to, in the order to drive
    avoided: set[str]        # places ruled out
    drive: bool              # whether the user asks for a drive at all
    either: bool             # 「貨架或門口」: one of them is enough, in any order


def _only_names(clause: str, places) -> list[str]:
    """The places of a clause that has nothing but names in it: the 「門口」 of 「先去貨架，然後門口」."""
    named = _find(clause, places)
    rest = clause
    for p in places:
        for n in sorted((*p.zh, *p.en), key=len, reverse=True):
            rest = re.sub(re.escape(n), " ", rest, flags=re.I)
    return [pid for _, pid in named] if re.fullmatch(r"(?:那邊|那裡|[都也]要|\bto\b|\bthe\b|[和跟與都\s])*", rest, re.I) else []


def _read(task: str, places, start: str | None = None) -> Reading:
    """What the user asks for. start: where the vehicle stands, for 「去貨架再回來」."""
    any_name = "|".join(sorted((re.escape(n) for p in places for n in (*p.zh, *p.en)), key=len, reverse=True))
    task = re.sub(rf"({any_name})\s*、\s*(?={any_name})", r"\1和", task, flags=re.I)      # a list, not two clauses
    go = GO + "|" + GO_NAME.format(names=any_name)
    stops: dict[str, list[bool]] = {}      # place id -> [said to be first, said to be last], in the order of the words
    avoided, drive, come, named, worked = set(), False, False, [], []

    def add(pid, first=False, last=False):
        old = stops.setdefault(pid, [False, False])
        stops[pid] = [old[0] or first, old[1] or last]
    but = BUT_NOT.format(names="(?:" + any_name + ")")
    too = bool(re.search(r"[還也]", task))
    ruling_out = NOT if too else NOT + "|" + but
    for clause in re.split(CLAUSE, task, flags=re.I):
        no = re.search(ruling_out, clause, re.I)
        before = clause[:no.start()] if no else clause
        found = _named(before, places)
        if no:
            ruled_out = {pid for _, pid in _find(clause[no.start():], places)}
            if not ruled_out and not re.search(go, before, re.I) and re.search(r"(?:去|到|過去|靠近)了?$", clause):
                ruled_out = {pid for _, _, pid in found}      # 「貨架不要去」
            avoided |= ruled_out
        if re.search(QUESTION, clause, re.I):
            continue
        here = []
        for k, (i, end, pid) in enumerate(found):
            leaves = re.search(LEAVE, before[:i], re.I)
            if leaves and not (re.search(CARGO, before, re.I) and not re.search(THE_VEHICLE, before[:leaves.start()])
                               and not leaves.group(0).startswith("離開")):
                continue
            if k + 1 < len(found) and re.search(BESIDE_NEXT, before[end:found[k + 1][0]]):
                continue
            here.append((i, end, pid))
        corrected = re.match(CORRECTION, before)
        if corrected and re.search(WRONG.format(names=any_name), task, re.I):
            for pid in _only_names(re.sub(PARTICLES, "", before[corrected.end():]), places):
                add(pid)
                drive = True
        if not re.search(go, before, re.I):
            first = re.match(rf"\s*(?:{FIRST})", before, re.I)       # 「先貨架，再門口」
            for pid in _only_names(before[first.end():] if first else before, places) if drive or first else ():
                add(pid)
                drive = True
            if re.search(WORK_THERE + "|" + TAKEN_THERE.format(names=any_name) + ("|" + but if too else ""), before, re.I):
                worked += [pid for _, _, pid in here]
            named = [pid for _, _, pid in here] or named
            if come and re.search(I_AM_AT, before, re.I):
                for _, _, pid in here:
                    add(pid)
            continue
        drive = True
        for pid in worked:
            add(pid)
        worked = []
        if not stops and re.search(FETCH if here else THERE, before.strip(), re.I):
            for pid in named[-1:]:
                add(pid)
            come = not here and not named and bool(re.search(r"過來|\bcome\b", before, re.I))
        for i, end, pid in here:
            so_far = re.sub(any_name, " ", before[:i], flags=re.I)       # "first aid room" says nothing about the order
            add(pid, bool(re.search(FIRST, so_far, re.I) or re.match(r"(?:那邊|那裡)?先|\s*first\b", before[end:], re.I)),
                bool(re.search(LAST, so_far, re.I) or re.search(NOT_BEFORE, before[end:]) or re.search(BEFORE_EN, before[:i], re.I)))
        back = re.search(BACK, before, re.I)
        if back and stops and start and start not in stops and (re.match(ROUND_TRIP, back.group(0), re.I) or not any(i > back.start() for i, _, _ in here)):
            add(start, last=True)
    if not drive and not avoided and not re.search(QUESTION, task, re.I):
        # 「貨架，謝謝」: a place and nothing else is a request to go there
        for pid in _only_names(re.split(CLAUSE, task, flags=re.I)[0], places):
            add(pid)
        drive = bool(stops)
    order = [p for p in stops if p not in avoided]
    firsts = [p for p in order if stops[p][0]]
    if firsts:      # 「兩個都要去，先去門口」
        order.remove(firsts[0])
        order.insert(0, firsts[0])
    order = [p for p in order if not stops[p][1]] + [p for p in order if stops[p][1]]
    return Reading(order, avoided, drive, bool(re.search(EITHER, task, re.I)))


def requested_places(task: str, places, start: str | None = None) -> list[str]:
    return _read(task, places, start).wanted


def one_is_enough(task: str, places) -> bool:
    return _read(task, places).either


def avoided_places(task: str, places) -> set[str]:
    return _read(task, places).avoided


def stop_only(task: str, places) -> bool:
    """「停下來」, not 「停在門口」, 「去充電站停下來」 or a question 「哪些點可以停？」."""
    told = any(re.search(STOP, c, re.I) and not re.search(QUESTION + r"|(?:去|到|前往)(?!這|此|了).*停", c, re.I)
               for c in re.split(r"[，。,.;；、！!？?\n]", task))
    return told and not requested_places(task, places)


def vehicle_policy(task: str, session: VehicleSession):
    places = tuple(session.places.values())
    was, begin = session.at(), len(session.drives)
    wanted, avoided, drive, either = _read(task, places, was)
    stop = stop_only(task, places)
    unknown: list[str] = []      # names asked for that are on no list

    def check(name: str, args: dict):
        if name != "go_to":
            return None   # looking and stopping are always allowed
        reason = why_not(args)
        return f"{reason}. {session.where_text()}" if reason else None

    def why_not(args: dict):
        driven = session.drives[begin:]      # in this command
        if session.backend.halted or any(d.get("error") == STOPPED_ON_THE_WAY for _, _, d in driven):
            return "the user stopped the vehicle; do not drive on, tell the user where it stands"
        place = session.resolve(args.get("place"))
        if place is None:
            unknown.append(str(args.get("place")))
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
        return None if either else not_yet(place, name, driven)

    def not_yet(place: str, name: str, driven):
        """Several places: the order the user means, and no driving on after a stop that was not reached."""
        reached = {p for p, _, d in driven if d.get("success")}
        for p in wanted[:wanted.index(place)]:
            if p in reached or (p == was and p == wanted[0]):
                continue
            if any(q == p for q, _, _ in driven):
                return (f"the vehicle did not get to {session.name(p)}, so do not drive on to {name}; "
                        "tell the user which places were not reached")
            return f"the user wants to go to {session.name(p)} before {name}; drive to {session.name(p)} first"
        for given in unknown:
            if _comes_before(given, place, task, places):
                # not the words "there is no": in training those mark a fact, and this refusal marks a mistake
                return (f"the user wants to go to '{given}' before {name}, but '{given}' is not on the list, so do not drive "
                        f"on to {name}; tell the user (in Traditional Chinese)")
        return None
    return check


def _comes_before(given: str, place: str, task: str, places) -> bool:
    """Is a name that is on no list, as the user wrote it, a stop before this place?"""
    i = task.find(given)
    where = [k for k, pid in _find(task, places) if pid == place]
    if i < 0 or not given or not where:
        return False
    clause = re.split(CLAUSE, task[:i], flags=re.I)[-1]
    return i < where[0] or bool(re.search(FIRST, clause, re.I))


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
- If the user asks for several places, drive to all of them: call go_to for \
one after the other, in the order the user means, and do not stop in \
between. Fetching something at one place and bringing it to another means \
both places. Coming back means the place where the vehicle was at first. If \
one is not reached, do not drive on; say which places were not reached.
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
