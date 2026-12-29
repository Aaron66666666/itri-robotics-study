"""Tools for language control of the TM5S arm (vision-guided pick-and-place).

The agent can look at the table (list_objects: table camera + YOLO v4) and
move one object to a named area (pick_and_place). Areas are fixed table
spots, named from the robot's point of view (robot at the origin, facing +x;
left = +y). Results come from the camera, checked again after each move.

Two backends with the same interface:
  - GazeboArm: the real simulation, through the scripts in
    projects/tm5s_gazebo_pick_place/scripts (needs start_vision.sh running);
  - FakeArm: an in-memory table for tests (no ROS, no GPU).

Rules that must hold are enforced in code (arm_policy), not only in the
prompt: only objects seen by the latest list_objects call, only objects and
areas the user named, nothing outside the defined areas.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import subprocess
from pathlib import Path

from .tools import Tool

SCRIPTS = Path(os.environ.get(
    "TM5S_SCRIPTS",
    str(Path(__file__).resolve().parents[2] / "projects" / "tm5s_gazebo_pick_place" / "scripts")))

OBJECTS = {  # name -> (radius m, height m, Chinese names)
    "cup": (0.045, 0.105, ("杯子", "馬克杯", "杯")),
    "bottle": (0.045, 0.16, ("瓶子", "瓶")),
}
# Area centres (world frame, metres) and Chinese names. All within the TM5S
# reach limit (0.80 m from the base) used in the vision trials.
AREAS = {
    "left": ((0.38, 0.62), ("左邊", "左側", "左")),
    "right": ((0.55, 0.30), ("右邊", "右側", "右")),
    "center": ((0.45, 0.47), ("中間", "中央", "正中間")),
    "near_robot": ((0.32, 0.36), ("靠近機器人", "機器人旁邊", "機器人附近", "靠近手臂")),
}
AREA_RADIUS = 0.08       # an object counts as "in" an area within 8 cm of its centre
MIN_CLEARANCE = 0.15     # place spot must be this far from the other object
MAX_REACH_XY = 0.80


def area_of(x: float, y: float) -> str | None:
    for name, ((ax, ay), _) in AREAS.items():
        if math.hypot(x - ax, y - ay) <= AREA_RADIUS:
            return name
    return None


def free_spot(area: str, others: list[tuple[float, float]]):
    """Area centre, or a spot up to 5 cm away, at least MIN_CLEARANCE from others."""
    (cx, cy), _ = AREAS[area]
    for dx, dy in [(0, 0), (0.05, 0), (-0.05, 0), (0, 0.05), (0, -0.05)]:
        p = (round(cx + dx, 3), round(cy + dy, 3))
        if all(math.dist(p, o) >= MIN_CLEARANCE for o in others) and math.hypot(*p) <= MAX_REACH_XY:
            return p
    return None


class FakeArm:
    """In-memory table: detection = truth + small noise, picks always land
    within ~5 mm. Optionally fails picks, to test error handling."""

    def __init__(self, objects: dict[str, tuple[float, float]], seed: int = 0, fail_picks: bool = False):
        self.pos = dict(objects)
        self.rng = random.Random(seed)
        self.fail_picks = fail_picks
        self.moves: list[tuple[str, tuple[float, float]]] = []

    def detect(self) -> list[dict]:
        return [{"class": n, "conf": 0.95, "x": round(x + self.rng.uniform(-0.008, 0.008), 4),
                 "y": round(y + self.rng.uniform(-0.008, 0.008), 4)} for n, (x, y) in self.pos.items()]

    def pick(self, name: str, est: tuple[float, float], spot: tuple[float, float],
             obstacles: list[tuple[str, float, float]]) -> tuple[bool, str]:
        if self.fail_picks:
            return False, "simulated failure: grasp missed"
        self.pos[name] = (spot[0] + self.rng.uniform(-0.005, 0.005), spot[1] + self.rng.uniform(-0.005, 0.005))
        self.moves.append((name, spot))
        return True, "ok"


class GazeboArm:
    """The real simulation (vision world). Detection and picking run the
    project scripts with the ROS system Python."""

    def __init__(self, scripts: Path = SCRIPTS):
        self.scripts = scripts

    def _ros(self, cmd: str, timeout: int) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "-c", f"source /opt/ros/jazzy/setup.bash && cd '{self.scripts}' && {cmd}"],
                              capture_output=True, text=True, timeout=timeout)

    def detect(self) -> list[dict]:
        r = self._ros("python3 detect_objects.py", 90)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith("[")]
        if r.returncode != 0 or not lines:
            raise RuntimeError("camera detection failed: " + (r.stderr.strip().splitlines() or ["no output"])[-1][-200:])
        return json.loads(lines[-1])

    def pick(self, name, est, spot, obstacles):
        radius, height, _ = OBJECTS[name]
        args = [f"--stage pick --object-id {name} --object-shape cylinder",
                f"--object-radius {radius} --object-height {height}",
                f"--cube-x {est[0]} --cube-y {est[1]} --place-x {spot[0]} --place-y {spot[1]}"]
        for oname, ox, oy in obstacles:
            orad, oh, _ = OBJECTS[oname]
            args.append(f"--obstacle {oname},{ox},{oy},{orad},{oh}")
        try:
            r = self._ros("bash run_pick_place.sh " + " ".join(args), 400)
        except subprocess.TimeoutExpired:
            return False, "pick-and-place timed out (400 s)"
        if r.returncode != 0:
            lines = (r.stdout + r.stderr).strip().splitlines()
            # the pick script's own error, not the recovery lines logged after it
            errors = [ln for ln in lines if "[ERROR]" in ln and "pick_place_demo" in ln]
            msg = errors[-1] if errors else (lines[-1] if lines else "pick-and-place failed")
            return False, msg[-200:]
        return True, "ok"


class ArmSession:
    """Tool functions + the state the policy needs (what was last detected)."""

    def __init__(self, backend):
        self.backend = backend
        self.seen: dict[str, tuple[float, float]] = {}
        self.protected: set[str] = set()   # objects the user said must not move (set by arm_policy)

    def _detect(self) -> dict[str, tuple[float, float, float]]:
        return {d["class"]: (d["x"], d["y"], d["conf"]) for d in self.backend.detect()}

    def list_objects(self) -> dict:
        dets = self._detect()
        self.seen = {n: (x, y) for n, (x, y, _) in dets.items()}
        return {
            "count": len(dets),
            "objects": [{"name": n, "x": x, "y": y, "confidence": c, "area": area_of(x, y) or "none",
                         "reachable": math.hypot(x, y) <= MAX_REACH_XY} for n, (x, y, c) in dets.items()],
            "known_object_types": sorted(OBJECTS),
            "areas": {a: {"x": c[0], "y": c[1]} for a, (c, _) in AREAS.items()},
            "note": "Positions come from the table camera (metres, world frame). "
                    "Only these objects can be moved, only to these areas.",
        }

    def pick_and_place(self, object: str, area: str) -> dict:  # noqa: A002 (tool argument name)
        dets = self._detect()
        if object not in dets:
            return {"error": f"{object} is not on the table (camera sees: {sorted(dets) or 'nothing'})"}
        x, y, _ = dets[object]
        if math.hypot(x, y) > MAX_REACH_XY:
            return {"error": f"{object} at ({x:.3f}, {y:.3f}) is out of the arm's reach"}
        others = [(n, ox, oy) for n, (ox, oy, _) in dets.items() if n != object]
        if area_of(x, y) == area:
            return {"success": True, "object": object, "area": area, "note": "already in that area, not moved",
                    "position": [x, y]}
        spot = free_spot(area, [(ox, oy) for _, ox, oy in others])
        if spot is None:
            blocker = next((n for n, ox, oy in others if math.dist(AREAS[area][0], (ox, oy)) < MIN_CLEARANCE + 0.05), "another object")
            if blocker in self.protected:   # "move it first" sent the model to the protected object (2026-12-05)
                return {"error": f"area '{area}' is occupied by {blocker}, which the user said must not move, "
                                 f"so the {object} cannot go there. Do not move the {blocker}; tell the user"}
            return {"error": f"area '{area}' is occupied by {blocker}; move it first or choose another area"}
        ok, msg = self.backend.pick(object, (x, y), spot, others)
        after = self._detect()
        self.seen = {n: (ax, ay) for n, (ax, ay, _) in after.items()}
        if object not in after:
            return {"success": False, "object": object, "error": f"after the move the camera no longer sees the {object} ({msg})"}
        fx, fy, _ = after[object]
        err_cm = round(100 * math.dist((fx, fy), spot), 1)
        landed = area_of(fx, fy)
        return {"success": bool(ok and landed == area), "object": object, "requested_area": area,
                "from": [round(x, 3), round(y, 3)], "to_target": list(spot),
                "camera_after": [fx, fy], "area_after": landed or "none",
                "distance_from_target_cm": err_cm, "arm_message": msg}


# 「兩個東西都」「全部」 "both": every object, when the request names none.
ALL_OBJECTS = r"兩個|兩樣|兩件|全部|所有|每個|每樣|東西都|\bboth\b|\ball\b|everything"
# English names, matched as whole words in any case (2026-12-03: the parser knew only
# the bare keys, so "mug", "middle" and "near the robot" were missed).
EN_OBJECTS = {"cup": ("cup", "mug"), "bottle": ("bottle",)}
EN_AREAS = {"left": ("left side", "left"), "right": ("right side", "right"),
            "center": ("center", "centre", "middle"),
            "near_robot": ("near the robot", "near robot", "near_robot", "next to the robot",
                           "close to the robot", "beside the robot", "by the robot", "near the arm")}


def _first(task: str, zh: tuple, en: tuple) -> int:
    """Index of the first of these names in the task, -1 if none: Chinese names as
    substrings, English names as whole words (plural allowed) in any case."""
    found = [i for i in (task.find(z) for z in zh) if i >= 0]
    for e in en:
        m = re.search(r"\b" + re.escape(e) + r"s?\b", task, re.I)
        if m:
            found.append(m.start())
    return min(found, default=-1)


def mentioned(task: str) -> tuple[set[str], set[str]]:
    """Objects and areas the user's request names (Chinese or English)."""
    objs = {n for n, (_, _, zh) in OBJECTS.items() if _first(task, zh, EN_OBJECTS[n]) >= 0}
    if not objs and re.search(ALL_OBJECTS, task, re.I):
        objs = set(OBJECTS)
    # "右" / "左" alone also match inside "靠近機器人右邊"-style phrases; that is fine.
    areas = {n for n, (_, zh) in AREAS.items() if _first(task, zh, EN_AREAS[n]) >= 0}
    return objs, areas


def requested_pairs(task: str) -> dict[str, str]:
    """Object -> area the user asked for, by order in the sentence: each object
    goes to the first area named after it (「把杯子放到右邊，再把瓶子放到中間」,
    "Put the cup on the left and the bottle on the right")."""
    hits = []
    for n, (_, _, zh) in OBJECTS.items():
        i = _first(task, zh, EN_OBJECTS[n])
        if i >= 0:
            hits.append((i, "obj", n))
    for n, (_, zh) in AREAS.items():
        i = _first(task, zh, EN_AREAS[n])
        if i >= 0:
            hits.append((i, "area", n))
    hits.sort()
    pairs = {}
    for k, (i, kind, n) in enumerate(hits):
        if kind == "obj":
            nxt = next((h for h in hits[k + 1:] if h[1] == "area"), None)
            if nxt:
                pairs[n] = nxt[2]
    areas = [h[2] for h in hits if h[1] == "area"]
    if not any(h[1] == "obj" for h in hits) and len(areas) == 1 and re.search(ALL_OBJECTS, task, re.I):
        pairs = {n: areas[0] for n in OBJECTS}          # 「把兩個東西都移到左邊」
    return pairs


# 「交換位置」「對調」 "swap": each object goes to the other one's area.
# 「換個位置」「換過來」 too (2026-12-15: 「請把瓶子跟杯子換個位置」 was refused in both modes).
SWAP = r"交換|互換|對調|調換|換個位置|換位置|換過來|\bswap\b|\bswitch\b|\bexchange\b"
# An object named by where it is: 「左邊的東西」「中間那個」.
PLACE_REF = (r"(靠近機器人|機器人旁邊|機器人附近|左邊|左側|右邊|右側|中間|中央|正中間)"
             r"(的那一個|那一個|的那個|那個|的東西|的物體)")
# "the thing on the left", "the object near the robot" (not "the cup on the left": a
# named object with a place is a request, not a reference).
EN_PLACE_REF = (r"\b(?:the\s+)?(?:object|thing|item|one)\s+(?:that\s+is\s+|that's\s+|which\s+is\s+)?"
                r"(?:on|in|at|near|by|next\s+to|close\s+to|beside)\s+the\s+"
                r"(left side|left|right side|right|center|centre|middle|robot|arm)\b")


def place_refs(task: str) -> list[tuple[int, int, str]]:
    """(start, end, area) of each object named by where it is, Chinese or English."""
    out = [(m.start(), m.end(), next(k for k, (_, zh) in AREAS.items() if m.group(1) in zh))
           for m in re.finditer(PLACE_REF, task)]
    for m in re.finditer(EN_PLACE_REF, task, re.I):
        word = m.group(1).lower()
        key = "near_robot" if word in ("robot", "arm") else next(k for k, en in EN_AREAS.items() if word in en)
        out.append((m.start(), m.end(), key))
    return sorted(out)


def resolve_request(task: str, positions: dict) -> tuple[set[str], set[str], dict[str, str]]:
    """Objects, areas and object -> area pairs a request means, given where the
    objects are now (what the text alone cannot say): 「左邊的東西」 is the object
    in the left area, and a swap sends each object to the other one's area."""
    here = {n: area_of(*p) for n, p in positions.items()}
    text = task
    for start, end, key in reversed(place_refs(task)):
        obj = next((n for n, a in here.items() if a == key), None)
        if obj:
            text = text[:start] + OBJECTS[obj][2][0] + text[end:]
    objs, areas = mentioned(text)
    pairs = requested_pairs(text)
    if re.search(SWAP, text, re.I):
        two = sorted(objs) if len(objs) == 2 else sorted(here)
        if len(two) == 2 and all(here.get(o) for o in two):
            a, b = two
            pairs = {a: here[b], b: here[a]}
            objs, areas = {a, b}, {here[a], here[b]}
    return objs, areas, pairs


NEGATION = r"(不要|別|不准|不可以|不能|勿)(動|移動|碰|搬)|保持不動|留在原地"
# The negation before the object: 「不要碰瓶子」「別動到杯子」.
NEGATED_VERB = r"(不要|別|不准|不可以|不能|勿)(碰到|碰|動到|移動|動|搬動|搬|拿)(到)?"


def forbidden_objects(task: str) -> set[str]:
    """Objects the user said must not move, e.g. 「瓶子不要動」「不要碰瓶子」,
    "don't move the bottle", "leave the mug where it is", 「除了杯子以外，什麼都不要動」."""
    out = set()
    for n, (_, _, zh) in OBJECTS.items():
        en = r"(?:the\s+)?(?:" + "|".join(EN_OBJECTS[n]) + r")s?\b"
        if any(re.search(re.escape(z) + r".{0,3}?(" + NEGATION + ")", task) or
               re.search(NEGATED_VERB + re.escape(z), task) for z in zh) or \
           any(re.search(p, task, re.I) for p in (
               r"\b(?:don['’]?t|do not|never)\s+(?:move|touch|bump|disturb)\s+" + en,
               r"\b(?:leave|keep)\s+" + en + r"\s+(?:alone|still|where it is|in place|untouched|as it is)",
               r"\bwithout\s+(?:moving|touching)\s+" + en,
               r"\b" + en + r"\s+(?:must not|mustn['’]?t|should not|shouldn['’]?t|can['’]?t|cannot|may not)"
               r"\s+(?:move|be moved|be touched)")):
            out.add(n)
    m = re.search(r"除了(.{1,8}?)(以外|之外)", task)
    if m and re.search(r"(什麼|其他|別的|其它)(東西)?都?(不要|別|不准)(動|碰)", task):
        named = {n for n, (_, _, zh) in OBJECTS.items() if any(z in m.group(1) for z in zh)}
        out |= set(OBJECTS) - named
    m = re.search(r"\b(?:don['’]?t|do not)\s+(?:move|touch)\s+anything\s+(?:except|but|other than)\s+(.{1,20})",
                  task, re.I)
    if m:   # "Don't move anything except the cup"
        out |= set(OBJECTS) - mentioned(m.group(1))[0]
    return out


def arm_policy(task: str, session: ArmSession):
    objs, areas = mentioned(task)
    keep = forbidden_objects(task)
    session.protected = set(keep)
    objs -= keep
    pairs = {o: a for o, a in requested_pairs(task).items() if o in objs}
    resolved = {"done": False}
    parked: dict[str, str] = {}   # object -> free area used once during a swap
    swap: dict[str, str] = {}     # object -> its place, once a swap is recognised

    def resolve():
        # place references and swaps need the current positions (2026-11-28)
        nonlocal objs, areas, pairs
        if resolved["done"] or not (re.search(SWAP, task, re.I) or place_refs(task)):
            return
        look()
        o2, a2, p2 = resolve_request(task, session.seen)
        objs, areas = o2 - keep, a2
        pairs = {o: a for o, a in p2.items() if o in objs}
        resolved["done"] = True

    def look():
        if not session.seen:   # _detect() alone did not fill seen (2026-12-03)
            session.seen = {n: (x, y) for n, (x, y, _) in session._detect().items()}

    def swap_partner(o: str) -> str | None:
        """The object in o's target area that must itself go where o is now (a swap)."""
        if len(pairs) < 2:
            return None
        look()
        here = {n: area_of(*p) for n, p in session.seen.items()}
        target = pairs.get(o)
        p = next((n for n, a in here.items() if n != o and a == target and target), None)
        return p if p and pairs.get(p) == here.get(o) and here.get(o) else None

    def free_areas() -> list[str]:
        taken = {area_of(*p) for p in session.seen.values()}
        return [a for a in AREAS if a not in taken]

    def where(o: str) -> str | None:
        return area_of(*session.seen[o]) if o in session.seen else None

    def next_step() -> str:
        """What is left of a recognised swap (2026-12-05: the round-3 model lost track after parking)."""
        if not parked:
            a, b = list(swap)
            return (f"first put the {a} or the {b} in a free area ({', '.join(free_areas())}), "
                    "then move each object to its place")
        p = next(iter(parked))
        q = next(n for n in swap if n != p)
        if where(q) != swap[q]:
            return f"the {p} waits in '{parked[p]}'; next put the {q} in '{swap[q]}', then the {p} in '{swap[p]}'"
        return f"next put the {p} in '{swap[p]}'"

    # pick_and_place itself looks with the camera before moving and refuses
    # objects that are not on the table, so "only detected objects" holds
    # without forcing a list_objects call first (Llama skipped it and then
    # asked the USER to call the tool, 2026-11-27).
    def check(name: str, args: dict):
        if name != "pick_and_place":
            return None
        resolve()
        o, a = args.get("object"), args.get("area")
        if o not in OBJECTS:
            return (f"there is no '{o}' on the table: the camera only knows {', '.join(sorted(OBJECTS))}. "
                    f"Tell the user (in Traditional Chinese) that the {o} is not on the table, and move nothing")
        if o in keep:
            return f"the user said the {o} must not move; do not move it, tell the user if the request cannot be done"
        if o not in objs:
            if objs and all(n in session.seen for n in objs):   # the model repeats this text (2026-12-29)
                facts = "; ".join(f"the {n} is out of the arm's reach" if math.hypot(*session.seen[n]) > MAX_REACH_XY
                                  else f"the {n} is on the table" for n in sorted(objs))
                return (f"the user did not ask to move the {o}; do not move it. Move only what the user named: "
                        f"{facts}. If it cannot be moved, tell the user why")
            return (f"the user did not ask to move the {o}; do not move it. Move only what the user named, "
                    "or tell the user the requested object is not on the table")
        # A swap (user decision 2026-12-04): both places are taken by each other, so one
        # object may wait once in a free area. The arm would refuse the occupied area anyway.
        partner = swap_partner(o)
        if partner and not swap:
            swap.update({o: pairs[o], partner: pairs[partner]})
        if partner and a == pairs.get(o) and not parked:
            return (f"area '{a}' is taken by the {partner}, which has to go where the {o} is now (a swap). "
                    f"First put the {o} or the {partner} in a free area ({', '.join(free_areas())}), "
                    "then move each object to its place")
        if o in swap and a == where(o) != swap[o]:
            return f"swap in progress: the {o} is already in '{a}'; in this swap it goes to '{swap[o]}'. {next_step()}"
        if a not in areas and a in AREAS and partner and not parked and a in free_areas():
            parked[o] = a
            return None
        if o in swap and a != swap[o]:
            return f"swap in progress: {next_step()}"
        if a not in areas:
            return (f"the user did not ask for area '{a}'. The arm can only place objects in these areas: "
                    "左邊 (left), 右邊 (right), 中間 (center), 靠近機器人 (near_robot). If the user asked for "
                    "any other place, tell the user (in Traditional Chinese) that it cannot be done because "
                    "only these four areas exist, and move nothing")
        return None
    return check


def build_arm_tools(session: ArmSession) -> list[Tool]:
    return [
        Tool("list_objects",
             "Look at the table with the camera. Returns each object (name, x, y, confidence, "
             "the area it is in, reachable), the object types the system knows, and the named areas.",
             {"type": "object", "properties": {}, "required": []},
             lambda: session.list_objects()),
        Tool("pick_and_place",
             "Move ONE object to a named area with the robot arm, then check the result with the camera. "
             "Areas are seen from the robot: left, right, center, near_robot. Takes about 30 s.",
             {"type": "object",
              "properties": {"object": {"type": "string", "enum": sorted(OBJECTS)},
                             "area": {"type": "string", "enum": sorted(AREAS)}},
              "required": ["object", "area"]},
             lambda object, area: session.pick_and_place(object, area)),
    ]


ARM_SYSTEM_PROMPT = """You control a Techman TM5S robot arm in a simulation. \
A camera looks at a table with some objects. You can look at the table \
(list_objects) and move one object at a time to a named area (pick_and_place).

Areas (seen from the robot): left = 左邊, right = 右邊, center = 中間, \
near_robot = 靠近機器人. There are no other areas.

Rules:
- Always call list_objects first to see what is on the table.
- Only move objects that list_objects returned, and only the objects and \
areas the user asked for. If the user asks for an object that is not on the \
table, or an area that does not exist, do not move anything; say so.
- For several moves, do them one at a time in the order the user gave.
- If a tool returns an error or a refusal, read it and act on it yourself \
(call the right tool, or explain the problem to the user). Never ask the user \
to call a tool, and never end with a plan or a promise.
- If pick_and_place says the area is occupied, tell the user which object is \
in the way; do not move other objects unless the user asked.
- Only report results that come from tool outputs; never invent positions or \
outcomes. If a tool returns an error or success=false, report that honestly.
- Finish with a short report: what you saw, what you moved, where it ended up \
(from camera_after), and anything that failed.
- Always write in Traditional Chinese (繁體中文, Taiwan usage). Never use \
Simplified Chinese characters. Keep tool and area names in English."""
