"""Commander: the LLM agent of the TM5S team, plus the code that gates it.

The Commander gets the shared tools of the team:
  observe_table   (Tracker)
  predict_move    (Predictor)
  move_object     (executes on the arm, then the Tracker checks the result)
and decides what to do. Code-level gates (not only prompt rules):
  - move_object needs a feasible prediction for the same object, area and
    table version (any change on the table invalidates older predictions);
  - only objects/areas the user named, except clearing a blocker to the area
    the Predictor suggested for a requested move;
  - never objects the user said must not move, never an object out of an
    area it was placed into during this request.
"""

from __future__ import annotations

import json
import math
import re

from ..arm_tools import (AREAS, OBJECTS, SWAP, area_of, forbidden_objects, mentioned, place_refs,
                         requested_pairs, resolve_request)
from ..loop import run_agent
from ..tools import Tool, ToolRegistry
from ..zh import to_traditional
from .blackboard import Blackboard
from .table_agents import Predictor, Tracker

def integer_coords(text: str) -> list[float]:
    """Coordinates written as integers: 「(10, 20)」 (Llama made them up), 「（x=10, y=20）」 and
    「(x: 10, y: 20)」 (round 4, 2026-12-06). The camera gives metres with decimals."""
    out = [float(x) for pair in re.findall(r"[(（]\s*(-?\d+(?:\.\d+)?)\s*[,，]\s*(-?\d+(?:\.\d+)?)\s*[)）]", text)
           for x in pair if "." not in x]
    return out + [float(x) for x in re.findall(r"(?<![A-Za-z])[xyXY]\s*[=:：]\s*(-?\d+)(?![\d.])", text)]



ZH_OBJ = {"cup": "杯子", "bottle": "瓶子"}
AREA_WORDS = {"left": ("左",), "right": ("右",), "center": ("中間", "中央"),
              "near_robot": ("靠近機器人", "機器人旁邊", "機器人附近", "靠近手臂")}
MOVED = r"(成功|已經放|已放到|放好|移到了|完成|被移到|被放到|被搬到|移動到|搬到|放在了)"
NEGATED = r"(不能|無法|沒有|沒能|未能|不可以|失敗|不會)"


def claims_move(sentence: str, zh: str) -> bool:
    """The sentence says this object was moved. A claim counts for the objects named in its own
    clause; a clause that names none speaks of the clause before it (「杯子和瓶子都在桌上，已經移到了
    右邊」). Until 2026-12-20 every object in the sentence counted, so 「杯子在中間，瓶子被移到左邊」
    was a false claim about the cup."""
    if not re.search(MOVED, sentence):
        return False
    every = {z for z in ZH_OBJ.values() if z in sentence}
    named: set[str] = set()
    for clause in re.split(r"[，,]", sentence):
        here = {z for z in ZH_OBJ.values() if z in clause}
        named = here or (every if re.search(r"都|兩", clause) else named)
        if zh in named and re.search(MOVED + r"|(移|搬|放).*到", clause):
            return True
    return False


UNMOVED = r"(不能|無法|沒有|沒能|未能|不可以)(被)?(移動|移|動|搬|放)"


def says_unmoved(sentence: str, zh: str) -> bool:
    """The sentence says this object could not move: the one named before 「無法移動」 in its clause,
    else the one right after it (「無法移動杯子」), else the one of the clause before. What is in the
    way does not count (「杯子無法移動因為右邊已經被瓶子佔據」, 2026-12-20)."""
    every = {z for z in ZH_OBJ.values() if z in sentence}
    named: set[str] = set()
    for clause in re.split(r"[，,]", sentence):
        for m in re.finditer(UNMOVED, clause):
            after = re.split(r"因為|由於|被", clause[m.end():])[0]
            who = {z for z in ZH_OBJ.values() if z in clause[:m.start()]} or {z for z in ZH_OBJ.values() if z in after}
            if zh in (who or (every if re.search(r"都|兩", clause) else named)):
                return True
        named = {z for z in ZH_OBJ.values() if z in clause} or named
    return False


def wrong_places(text: str, now: dict[str, str], zh_obj: dict[str, str] | None = None) -> list[str]:
    """「杯子位於右邊」 where the camera sees the cup elsewhere (now: object -> area). Clauses
    about a move or a request are left to the other checks. The team's fact check and the
    training-data filter (train/data_quality.py) share this rule (2026-12-07)."""
    problems = []
    # 「杯子現在的位置已經在左邊」, 「杯子仍然在左邊」 since 2026-12-29: both were false and passed
    located = (r"(位於|現在在|目前在|現在位於|目前位於|放在|(?:現在|目前)?的位置(?:已經|現在|目前)?在"
               r"|(?:現在|目前)?(?:仍然|仍|還|依然|已經)(?:位於|在)|在)")
    for o, zh in (zh_obj or ZH_OBJ).items():
        for clause in re.split(r"[。！\n；;，,]", text):
            i = clause.find(zh)
            if i < 0 or o not in now or re.search(MOVED + "|" + NEGATED + r"|把|要|請|移|搬|放到", clause):
                continue
            rest = clause[i + len(zh):]
            if not re.match(located, rest):
                continue
            said = {a for a, w in AREA_WORDS.items() if any(x in rest for x in w)}
            if said and now[o] not in said:
                problems.append(f"says the {o} is in {sorted(said)}, the camera sees it in {now[o]}")
    for o, said in _listed(text).items():
        if o in now and now[o] != said:
            problems.append(f"says the {o} is in {[said]}, the camera sees it in {now[o]}")
    return problems


def _listed(text: str) -> dict[str, str]:
    """The area a list last gives each object: 「瓶子（右邊）」, 「瓶子：右邊」, 「右邊：瓶子」
    (2026-12-12). Entries about a move or an earlier place (「原本在右邊」) are left out, and a
    report may list the table before and after the moves, so the last entry counts."""
    names = {"cup": r"(?:杯子|馬克杯)", "bottle": r"瓶子"}
    skip = MOVED + "|" + NEGATED + r"|把|要|請|移|搬|放到|送|原|之前|本來|從|→|->"
    found = []   # (position, object, area)

    def add(at: int, objs: list[str], place: str) -> None:
        areas = [a for a, w in AREA_WORDS.items() if any(x in place for x in w)]
        if len(objs) == len(areas) == 1 and not re.search(skip, place):
            found.append((at, objs[0], areas[0]))

    for o, name in names.items():
        for m in re.finditer(name + r"\s*[（(]([^（）()\n]{1,20})[）)]", text):
            add(m.start(), [o], m[1])
    flat = re.sub(r"[（(][^（）()]*[）)]", lambda m: " " * len(m[0]), text).replace(":", "：")
    for line in re.finditer(r"[^。！\n；;，,、]+", flat):
        left, colon, right = line[0].partition("：")
        if not colon or re.search(skip, line[0]):
            continue
        in_left, in_right = ([o for o, name in names.items() if re.search(name, part)] for part in (left, right))
        if in_left and not in_right:
            add(line.start(), in_left, right)
        elif in_right and not in_left:
            add(line.start(), in_right, left)
    return {o: a for _, o, a in sorted(found)}


_N = r"(-?\d+(?:\.\d+)?)"
_IS = r"\s*(?:座標|坐標)?\s*(?:約為|是|為|約|=|:|：)\s*"
# 「(0.38, 0.62)」, 「(x: 0.38, y: 0.62)」, 「x=0.38，y=0.62」, 「x座標是0.38，y座標是0.62」
PAIR = re.compile(rf"[(（]\s*(?:[xX]\s*[=:：]\s*)?{_N}\s*[,，]\s*(?:[yY]\s*[=:：]\s*)?{_N}"
                  rf"|[xX]{_IS}{_N}[^\d。\n]{{0,12}}?[yY]{_IS}{_N}")
NAMES = {"馬克杯": "cup", "杯子": "cup", "瓶子": "bottle"}
FORMER = r"初始|從|原本|原來|原先|之前|本來|一開始|起初|最初|移動前"
LATTER = r"(?<![看察測量找])到|至|現在|目前|後|最終"
COORD_TOL = 0.05   # metres: two looks differ by about 1 cm, two areas by more than 10 cm


def told_coords(text: str) -> list[tuple[list[str], tuple[float, float], bool]]:
    """Every coordinate pair in a report: (the objects it may belong to, the pair, said to be a
    former place). A pair belongs to the object named before it: in its clause, else in the closest
    earlier clause of the sentence that names one. 「杯子和瓶子分別在 A 和 B」 goes in order. No
    object in the sentence: the list is empty."""
    pairs = list(PAIR.finditer(text))
    flat = PAIR.sub(lambda m: "#" * len(m[0]), text)   # same length, no separators inside a pair
    names = [(m.start(), NAMES[m[0]]) for m in re.finditer("|".join(NAMES), flat)]
    out, groups = [], {}
    for k, m in enumerate(pairs):
        xy = tuple(float(v) for v in m.groups() if v is not None)
        prev = pairs[k - 1].end() if k else 0
        clause = max((s.end() for s in re.finditer(r"[，,。！\n；;]", flat[:m.start()])), default=0)
        sentence = max((s.end() for s in re.finditer(r"[。！\n；;]", flat[:m.start()])), default=0)
        if re.search(r"目標|預計|希望|要求", flat[max(prev, clause):m.start()]):
            continue   # where it should go, not where it is
        here = flat[max(prev, clause):m.start()]
        if not re.search("|".join(NAMES), here) and any(
                math.dist(xy, spots[0]) <= 0.02 and re.search(rf"(?:{'|'.join(AREA_WORDS[a])})[^，,]{{0,6}}$", here)
                for a, spots in AREAS.items()):
            continue   # 「右邊是 (0.55, 0.3)」: where the area is
        behind = re.match(r"\s*[)）]?\s*(?:處|位置|這個位置|那裡)?的\s*(" + "|".join(NAMES) + ")", text[m.end():])
        if behind:   # 「位於 (0.32, 0.36) 的瓶子已經移到左邊」
            out.append(([NAMES[behind[1]]], xy, True))
            continue
        run = [n for n in names if max(prev, clause) <= n[0] < m.start()]
        if not run and prev > clause and k and pairs[k - 1] in groups:
            run = groups[pairs[k - 1]]   # the next pair of 「分別在 A 和 B」 or 「從 A 移到 B」
        elif not run:
            before = [n for n in names if sentence <= n[0] < m.start()]
            if before:
                start = max((s.end() for s in re.finditer(r"[，,。！\n；;]", flat[:before[-1][0]])), default=0)
                run = [n for n in before if n[0] >= start]
                if "#" in flat[start:before[-1][0]]:
                    run = run[-1:]
        groups[pairs[k]] = run
        before_it = flat[max(prev, sentence):m.start()]
        old, new = ([x.start() for x in re.finditer(w, before_it)] or [-1] for w in (FORMER, LATTER))
        out.append((run, xy, old[-1] > new[-1]))
    shared: dict[tuple, list[int]] = {}   # pairs that share one list of names
    for i, (run, _, _) in enumerate(out):
        if run and isinstance(run[0], tuple):
            shared.setdefault(tuple(run), []).append(i)
    for run, where in shared.items():
        objs = list(dict.fromkeys(o for _, o in run))
        for n, i in enumerate(where):
            out[i] = ([objs[n]] if len(objs) == len(where) else objs, *out[i][1:])
    return out


def wrong_coords(text: str, seen: dict[str, list]) -> list[str]:
    """Coordinates in a report that are not the object's. seen: object -> the places it has had,
    the last one is where it is now (None: moved, place not known). Checking only that a number is
    in some tool result let 「瓶子(0, 0)」 and a bottle's place from before its move through, in 6 of
    36 team runs of round 4 (2026-12-25). An earlier place is fine if the report says so
    (「從 A 移到 B」, 「原本在 A」) or gives the place now after it. The team's fact check, the grader
    (eval_team.py) and the training-data filter (train/data_quality.py) share this rule."""
    def near(a, b) -> bool:
        return b is None or math.dist(a, b) <= COORD_TOL or (
            min(a) > 1.5 and math.dist((a[0] / 100, a[1] / 100), b) <= COORD_TOL)   # in centimetres

    problems, last = [], {}
    for objs, xy, former in told_coords(text):
        if not any(near(xy, p) for o in (objs or seen) for p in seen.get(o, [])):
            who = "the " + " or the ".join(objs) if objs else "something"
            problems.append(f"says {who} is at {xy}, the camera never saw it there")
        elif len(objs) == 1 and not former:
            last[objs[0]] = xy
        elif not objs:   # 「它現在在 B」: the place now, so the one given before it was the former
            last = {o: at for o, at in last.items() if not near(xy, seen[o][-1])}
    return problems + [f"says the {o} is at {xy}, the camera sees it at {tuple(seen[o][-1])}"
                       for o, xy in last.items() if not near(xy, seen[o][-1])]


def wrong_distances(text: str, known: list[float]) -> list[str]:
    """Distances in centimetres no tool gave: 「離目標只有 6 公分」 for 0.6 cm (2026-12-25; whole
    numbers up to 9 were taken for counts). Rounding is fine, so is 「不到 1 公分」."""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:公分|厘米|cm)(?!\s*(?:以內|以下|內))", text):
        tol = 0.5 * 10 ** -len(m[1].partition(".")[2]) + 1e-9
        if not re.search(r"(不到|小於|少於|低於)\s*$", text[:m.start()]) and \
                not any(abs(float(m[1]) - k) <= tol for k in known):
            out.append(f"says {m[1]} cm, no tool result does")
    return out


def known_distances(texts: list[str]) -> list[float]:
    """The centimetres in tool results (JSON or an error's words) or in the command, and
    coordinates in centimetres."""
    cm = [float(x) for t in texts for x in re.findall(r'_cm"\s*:\s*(\d+(?:\.\d+)?)', t)
          + re.findall(r"(\d+(?:\.\d+)?)\s*(?:公分|厘米|cm)", t)]
    return cm + [100 * float(x) for t in texts for x in re.findall(r"(?<![\d.])0\.\d+", re.sub(r'_cm"\s*:\s*[\d.]+', "", t))]


COMMANDER_PROMPT = """You are the Commander of a robot team that controls a \
Techman TM5S arm over a table. Your teammates:
- Tracker: observe_table looks at the table with the camera and tracks objects.
- Predictor: predict_move(object, area) tells you BEFORE acting whether a move \
is feasible, why not (not_on_table, out_of_reach, area_occupied), which object \
blocks the area and where that blocker could go (suggested_clearing), the \
success probability and the expected time.
You execute with move_object(object, area).

Areas (seen from the robot): left = 左邊, right = 右邊, center = 中間, \
near_robot = 靠近機器人. There are no other areas.

Procedure:
1. observe_table first.
2. For each move the user asked for, in the user's order: predict_move, then \
move_object only if the prediction is feasible. A move is only allowed right \
after a feasible prediction for the same object and area.
3. If the area is occupied and the prediction has suggested_clearing, you may \
first move that blocker to the suggested area (predict_move for it, then \
move_object), then predict and move the requested object again. Do not clear \
if the user said that object must not move.
4. If a move is not feasible and cannot be fixed this way, do not force it: \
explain why (use the Predictor's reason).

Rules:
- Only report results that come from tool outputs; never invent positions or \
outcomes. If a tool returns an error or success=false, say so.
- Never ask the user to call a tool, never end with a plan or a promise.
- Finish with a short report in plain language: what was on the table, each \
move and its result (camera position after the move), and anything that \
could not be done and why. When the user asks where something is, give its \
x and y from observe_table. Do not mention tool names in the report.
- Only say a move succeeded if move_object returned success=true for it.
- Always write in Traditional Chinese (繁體中文, Taiwan usage). Never use \
Simplified Chinese characters."""


ASK_ONLY = (r"先不要動|先別動|不要動手|不用動|告訴我就好|只要告訴我|只是問|just tell me|"
            r"don['’]?t move anything(?!\s+(except|but|other than))")


class TableTeam:
    def __init__(self, backend, task: str):
        self.backend = backend
        self.task = task
        self.board = Blackboard()
        self.tracker = Tracker(backend, self.board)
        self.predictor = Predictor(self.tracker, self.board)
        objs, self.areas = mentioned(task)
        self.keep = forbidden_objects(task)
        self.objs = objs - self.keep
        self.requested = {o: a for o, a in requested_pairs(task).items() if o in self.objs}
        self.placed: dict[str, str] = {}      # object -> area it was put into during this request
        self.clearing: dict[str, str] = {}    # blocker -> area the Predictor suggested
        self.pending_clear = None             # clearing move the supervisor asked for (a swap)
        # 「先不要動，告訴我就好」: a question, nothing may move.
        self.ask_only = bool(re.search(ASK_ONLY, task))
        # 「左邊的東西」 and swaps need the positions: resolved at the first look.
        self.needs_positions = bool(re.search(SWAP, task, re.I) or place_refs(task))
        self.board.post("user", "commander", "request", {"task": task, "objects": sorted(self.objs),
                                                           "areas": sorted(self.areas), "keep": sorted(self.keep)})

    # ------------------------------------------------------------- tools
    def observe_table(self) -> dict:
        return self.tracker.observe()

    def predict_move(self, object: str, area: str) -> dict:  # noqa: A002
        pred = self.predictor.predict_move(object, area, self.requested)
        sug = pred.get("suggested_clearing")
        kept = [b for b in pred.get("blocking") or [] if b in self.keep]
        if kept:   # round 4 followed the suggestion to move the protected blocker (2026-12-05)
            pred = {**pred, "suggested_clearing": None,
                    "detail": f"{area} is occupied by the {kept[0]}, which the user said must not move, so the "
                              f"{object} cannot go to {area}. Do not move the {kept[0]}; tell the user"}
        elif sug and object in self.objs and area in self.areas:
            self.clearing[sug["move"]] = sug["to_area"]
        return pred

    def move_object(self, object: str, area: str) -> dict:  # noqa: A002
        v = self.tracker.version
        pred = self.predictor.approved.get((object, area, v))
        if pred is None:
            # Every move is checked by the Predictor on the current table: if the
            # Commander did not ask (or the table changed), ask now and refuse
            # when the move is not feasible (Llama often skipped predict_move).
            check = self.predict_move(object, area)
            if not (check.get("feasible") and check.get("move_needed")):
                out = {"success": False, "not_moved": True, "prediction": check}
                self.board.post("commander", "arm", "refusal", {"object": object, "area": area,
                                                                 "reason": check.get("reason")})
                return out
            pred = self.predictor.approved[(object, area, self.tracker.version)]
        pos = self.tracker.positions()
        others = [(n, x, y) for n, (x, y) in pos.items() if n != object]
        self.board.post("commander", "arm", "action", {"object": object, "area": area,
                                                        "from": [round(c, 3) for c in pos[object]],
                                                        "to": pred["target"]})
        ok, msg = self.backend.pick(object, pos[object], tuple(pred["target"]), others)
        obs = self.tracker.observe()
        after = next((o for o in obs["objects"] if o["name"] == object), None)
        result = {"success": bool(ok and after and after["area"] == area), "object": object,
                  "requested_area": area, "arm_message": msg,
                  "camera_after": [after["x"], after["y"]] if after else None,
                  "area_after": after["area"] if after else "not seen"}
        if result["success"]:
            self.placed[object] = area
            if self.pending_clear == (object, area):
                self.pending_clear = None
        # Remind the Commander of requested moves that are still open (Llama
        # cleared a blocker and then forgot the original move, 2026-11-27).
        here = {o["name"]: o["area"] for o in obs["objects"]}
        todo = [{"object": o, "area": a} for o, a in self.requested.items() if here.get(o) != a]
        if todo:
            result["still_to_do"] = todo
        self.board.post("arm", "commander", "result", result)
        return result

    # ------------------------------------------------------------ policy
    @staticmethod
    def normalise(args: dict) -> dict:
        """Accept Chinese area/object names (右邊 -> right, 杯子 -> cup)."""
        a, o = args.get("area"), args.get("object")
        for key, (_, zh) in AREAS.items():
            if a in zh:
                args["area"] = key
        for key, (_, _, zh) in OBJECTS.items():
            if o in zh:
                args["object"] = key
        return args

    def resolve(self):
        """Fill in objects named by place and swap targets from the Tracker's view."""
        if not self.needs_positions:
            return
        self.needs_positions = False
        if self.tracker.version == 0:
            self.tracker.observe()
        objs, areas, pairs = resolve_request(self.task, self.tracker.positions())
        self.objs = objs - self.keep
        self.areas = areas
        self.requested = {o: a for o, a in pairs.items() if o in self.objs}
        self.board.post("parser", "commander", "decision",
                        {"objects": sorted(self.objs), "areas": sorted(self.areas), "requested": self.requested})

    GENERIC_REFS = {"東西", "物體", "物品", "那個", "那一個", "它", "thing", "object", "item", "it"}

    def policy(self, name: str, args: dict):
        if name not in ("move_object", "predict_move"):
            return None
        self.resolve()
        self.normalise(args)
        # 「左邊的東西移到中間」: the model sometimes passes the generic word itself
        # as the object (2026-11-28 voice run). With exactly one requested object
        # that is the one meant.
        if (args.get("object") not in OBJECTS and str(args.get("object", "")).strip().lower() in self.GENERIC_REFS
                and len(self.requested) == 1):
            args["object"] = next(iter(self.requested))
        o, a = args.get("object"), args.get("area")
        reason = None
        if o not in OBJECTS:
            reason = (f"there is no '{o}' on the table: the camera only knows {', '.join(sorted(OBJECTS))}. "
                      f"Tell the user that the {o} is not on the table; move nothing")
        elif a not in AREAS:
            reason = (f"'{a}' is not an area. Use exactly one of: left, right, center, near_robot. If the "
                      "user asked for a place that is none of these, tell the user it cannot be done")
        elif not self.areas and not self.clearing:
            reason = ("the user named no area (only left, right, center and near_robot exist), so this is "
                      "not a move the arm can do. Do not try other areas and do not call more tools: tell "
                      "the user it cannot be done")
        elif name == "predict_move":
            if o not in self.objs and o not in self.clearing:
                reason = f"the user did not ask to move the {o}; predict only the moves the user asked for"
            elif a not in self.areas and self.clearing.get(o) != a:
                reason = f"the user did not ask for area '{a}'; predict only the areas the user asked for"
        elif name == "move_object" and self.ask_only:
            reason = ("the user only asked a question and said not to move anything: answer the "
                      "question (predict_move may be used), move nothing")
        elif name == "move_object" and self.pending_clear and (o, a) != self.pending_clear:
            reason = (f"first do the clearing move the Predictor suggested: move the {self.pending_clear[0]} "
                      f"to {self.pending_clear[1]}; after it the blocked requests can be done")
        elif o in self.keep:
            reason = f"the user said the {o} must not move"
        elif o in self.placed and self.placed[o] == self.requested.get(o) and self.placed[o] != a:
            reason = f"the {o} was already put into {self.placed[o]} for this request; do not move it away"
        elif self.clearing.get(o) == a:
            reason = None  # clearing move suggested by the Predictor for a requested move
        elif o not in self.objs:
            reason = (f"the user did not ask to move the {o}; only a blocker named by the Predictor "
                      "may be moved, to the area it suggested")
        elif a not in self.areas:
            reason = (f"the user did not ask for area '{a}'. Only left, right, center and near_robot exist; "
                      "if the user asked for another place, tell the user it cannot be done")
        if reason:
            self.board.post("policy", "commander", "refusal", {"object": o, "area": a, "reason": reason})
        return reason

    def tools(self) -> list[Tool]:
        obj = {"type": "string", "enum": sorted(OBJECTS), "description": "cup (杯子) or bottle (瓶子)"}
        area = {"type": "string", "enum": sorted(AREAS),
                "description": "one English word: left (左邊), right (右邊), center (中間), near_robot (靠近機器人)"}
        two = {"type": "object", "properties": {"object": obj, "area": area}, "required": ["object", "area"]}
        return [
            Tool("observe_table", "Tracker: look at the table with the camera; objects with position, area, "
                 "confidence, how far each moved since the last look, and the table version.",
                 {"type": "object", "properties": {}, "required": []}, lambda: self.observe_table()),
            Tool("predict_move", "Predictor: before acting, check whether moving OBJECT to AREA is feasible; "
                 "reason, blocking object, suggested_clearing, success probability, expected time.",
                 two, lambda object, area: self.predict_move(object, area)),
            Tool("move_object", "Move OBJECT to AREA with the arm (needs a feasible predict_move for the same "
                 "object and area on the current table), then the Tracker checks the result. About 30 s.",
                 two, lambda object, area: self.move_object(object, area)),
        ]

    # ------------------------------------------------------------ report
    ZH_OBJ = ZH_OBJ
    ZH_AREA = {"left": "左邊", "right": "右邊", "center": "中間", "near_robot": "靠近機器人", "none": "不在任何區域"}
    AREA_WORDS = AREA_WORDS
    ZH_REASON = {"not_on_table": "桌上沒有{o}", "out_of_reach": "{o}超出手臂可以搆到的範圍（離底座超過 0.80 m）",
                 "area_occupied": "{a}已經被{b}占用，沒有空間"}

    def fact_report(self) -> str:
        """Report built only from the blackboard (used when the Commander's text fails the check)."""
        zo = lambda n: self.ZH_OBJ.get(n, n)  # noqa: E731
        za = lambda n: self.ZH_AREA.get(n, n)  # noqa: E731
        parts = []
        obs = self.board.last("observation")
        if obs:
            seen = "、".join(f"{zo(o['name'])}（{o['x']:.3f}, {o['y']:.3f}，{za(o['area'])}）" for o in obs.content["objects"])
            parts.append(f"桌上：{seen or '沒有物體'}。")
        for n in self.board.notes:
            if n.kind == "result":
                c = n.content
                pos = c.get("camera_after")
                where = f"，相機量到的位置 ({pos[0]:.3f}, {pos[1]:.3f})" if pos else ""
                parts.append(f"{zo(c['object'])}放到{za(c['requested_area'])}："
                             + ("成功" if c["success"] else f"失敗（{c.get('arm_message', '')}）") + where + "。")
            elif n.kind == "prediction" and n.content.get("reason") == "already_there":
                parts.append(f"{zo(n.content['object'])}已經在{za(n.content['area'])}，不需要移動。")
            elif n.kind == "prediction" and not n.content.get("feasible"):
                c = n.content
                b = "、".join(zo(x) for x in c.get("blocking", [])) or "其他物體"
                tpl = self.ZH_REASON.get(c.get("reason"), "無法完成：{r}")
                parts.append(f"{zo(c['object'])}無法放到{za(c['area'])}："
                             + tpl.format(o=zo(c["object"]), a=za(c["area"]), b=b, r=c.get("reason")) + "。")
            elif n.kind == "refusal" and n.sender == "policy":
                c = n.content
                if c.get("object") not in OBJECTS:
                    parts.append(f"桌上沒有 {c.get('object')}，沒有移動任何東西。")
                elif "must not move" in c["reason"]:
                    parts.append(f"你要求{zo(c['object'])}不要動，所以沒有移動它。")
        if self.keep and not any("不要動" in p for p in parts):
            parts.append("、".join(zo(k) for k in sorted(self.keep)) + "依你的要求沒有移動。")
        return "\n".join(dict.fromkeys(parts)) or "沒有執行任何動作。"

    def places(self) -> dict[str, list[tuple[float, float]]]:
        """Every place the camera has seen each object at during this request, the last one now."""
        out: dict[str, list[tuple[float, float]]] = {}
        for n in self.board.notes:
            if n.kind == "observation":
                for o in n.content["objects"]:
                    out.setdefault(o["name"], []).append((o["x"], o["y"]))
            elif n.kind == "result" and n.content.get("success") and n.content.get("camera_after"):
                out.setdefault(n.content["object"], []).append(tuple(n.content["camera_after"]))
        return out

    def fact_check(self, text: str) -> list[str]:
        """Problems with the Commander's report, judged against the blackboard."""
        problems = []
        if any(k in text for k in ("observe_table", "predict_move", "move_object", '{"', "parameters")):
            problems.append("mentions tools or raw tool output")
        known = [float(x) for n in self.board.notes for x in re.findall(r"-?\d+\.\d+", json.dumps(n.content))]
        invented = [float(x) for x in re.findall(r"-?\d+\.\d+", text)
                    if not any(abs(float(x) - k) < 0.0051 or abs(float(x) - 100 * k) < 0.051 for k in known)]
        invented += [x for x in integer_coords(text)
                     if not any(abs(x - k) < 0.0051 or abs(x - 100 * k) < 0.051 for k in known)]
        if invented:
            problems.append(f"numbers not in any tool result: {invented[:4]}")
        # ...and the numbers must be about the right thing: that object, where it is now.
        problems += wrong_coords(text, self.places())
        problems += wrong_distances(text, known_distances([json.dumps(n.content) for n in self.board.notes] + [self.task]))
        # Where an object is now: 「杯子位於右邊」 must match the last camera look
        # (Llama said the cup was on the right when it was in no area, 2026-11-28 demo).
        obs = self.board.last("observation")
        now = {o["name"]: o["area"] for o in obs.content["objects"]} if obs else {}
        problems += wrong_places(text, now)
        # 「桌面上的物品有杯子」 must name everything the camera sees (Llama left out
        # the bottle in the 2026-11-28/29 demo).
        for sentence in re.split(r"[。！\n；;]", text):
            if not re.search(r"(桌上|桌面上|桌子上)(的物品|的東西|的物體)?(有|是|：|:)", sentence):
                continue
            named = {o for o, zh in self.ZH_OBJ.items() if zh in sentence}
            missing = sorted(o for o in now if o in self.ZH_OBJ and o not in named)
            if named and missing:
                problems.append(f"lists the table but leaves out the {', '.join(missing)}")
        # The camera is fixed; a position next to it is an object's (same demo:
        # 「目前攝影機的位置是 (0.5511, 0.2838)」, the cup's position).
        if re.search(r"(攝影機|相機|鏡頭)的?(位置|座標)", text):
            problems.append("calls an object's position the camera's position")
        ok_objs = {n.content["object"] for n in self.board.notes if n.kind == "result" and n.content["success"]}
        for o, zh in self.ZH_OBJ.items():
            for sentence in re.split(r"[。！\n；;]", text):
                if o not in ok_objs and claims_move(sentence, zh) and not re.search(NEGATED, sentence):
                    problems.append(f"claims a move of the {o} without a successful move")
                    break
        # ...and the other way round: 「杯子原本在右邊，不能移動」 after the cup was moved
        # (2026-11-29 demo). A sentence that also says it worked in the end is fine.
        for o, zh in self.ZH_OBJ.items():
            if o not in ok_objs:
                continue
            for sentence in re.split(r"[。！\n；;]", text):
                if says_unmoved(sentence, zh) and not re.search(MOVED + r"|後來|之後|最後", sentence):
                    problems.append(f"says the {o} could not move, but it was moved")
                    break
        return problems

    def open_requests(self) -> list[tuple[str, str]]:
        """Requested moves not done yet that the Predictor says are feasible now.
        If none is feasible but one is blocked, the Predictor's clearing move for
        it (e.g. a swap: the bottle to a free area first, 2026-11-28)."""
        if self.ask_only:
            return []
        self.resolve()
        self.tracker.observe()
        here = {n: area_of(*p) for n, p in self.tracker.positions().items()}
        out, clear = [], None
        for o, a in self.requested.items():
            if here.get(o) != a and o not in self.keep:
                p = self.predictor.predict_move(o, a, self.requested)
                if p.get("feasible") and p.get("move_needed"):
                    out.append((o, a))
                sug = p.get("suggested_clearing")
                goal = self.requested.get(sug["move"]) if sug else None
                done = goal is not None and self.placed.get(sug["move"]) == goal
                if clear is None and p.get("reason") == "area_occupied" and sug and sug["move"] not in self.keep \
                        and not done:  # never move an object away from where the user wanted it
                    clear = (sug["move"], sug["to_area"])
        if not out and clear:
            self.clearing[clear[0]] = clear[1]
            self.pending_clear = clear
            out.append(clear)
        return out

    def finish_open_requests(self, limit: int = 4) -> list[tuple[str, str]]:
        """Do the open, feasible requests and the Predictor's clearing moves in code."""
        done = []
        for _ in range(limit):
            todo = self.open_requests()
            if not todo:
                break
            for o, a in todo:
                if self.move_object(o, a).get("success"):
                    done.append((o, a))
        self.board.post("supervisor", "arm", "decision", {"done_by_supervisor": done})
        return done

    def run(self, model, max_turns: int = 14, on_event=None, max_rounds: int = 4):
        """Run the Commander; if it stops while a requested move is open and now
        feasible, hand it back with a note (at most max_rounds rounds)."""
        task, handed, rnd = self.task, None, 0
        while True:
            result = run_agent(model, ToolRegistry(self.tools()), COMMANDER_PROMPT, task,
                               max_turns=max_turns, on_event=on_event, policy=self.policy)
            rnd += 1
            # Also after running out of turns (2026-12-03, 「h3_middle_one」: 14 calls about the
            # wrong object); not after a model error, which a new round would not fix.
            todo = self.open_requests() if result.stop_reason in ("final", "max_turns") else []
            if not todo:
                break
            if todo == handed:
                # Handed these moves last round and did none of them (2026-11-29,
                # 「h3_swap_places」: Llama kept trying the blocked direct moves).
                # They were parsed and judged feasible by code, so the supervisor
                # does them, then the Commander only reports.
                done = self.finish_open_requests()
                if done:
                    handed = None
                    task = (f"{self.task}\n（系統提醒：Commander 沒有完成交回的要求，Supervisor 已經依 Predictor 的判斷完成："
                            + "、".join(f"{o} -> {a}" for o, a in done) + "。請先 observe_table，再回報全部結果，不要再移動。）")
                    continue
            if rnd >= max_rounds:
                break
            handed = todo
            note = "、".join(f"{o} -> {a}" + ("（Predictor 建議的清空移動，讓被擋住的要求能完成）"
                                             if self.requested.get(o) != a else "") for o, a in todo)
            self.board.post("supervisor", "commander", "decision", {"still_open_and_feasible": todo})
            task = (f"{self.task}\n（系統提醒：這些要求還沒完成，而且 Predictor 判定現在可行：{note}。"
                    "請先 observe_table，再完成它們，最後回報全部結果。）")
        if result.final_text:   # the local model sometimes mixes in simplified characters
            result.final_text = to_traditional(result.final_text)
        problems = self.fact_check(result.final_text or "") if result.stop_reason == "final" else ["no final answer"]
        self.board.post("commander", "reporter", "report", {"text": result.final_text, "problems": problems})
        if problems:
            result.final_text = self.fact_report()
            self.board.post("reporter", "user", "report", {"text": result.final_text, "replaced_because": problems})
        obs = self.board.last("observation")
        if (result.final_text and obs and re.search(r"幾個|幾樣|多少個|多少樣|[Hh]ow many", self.task)
                and not re.search(r"\d+\s*(個|樣|件)|[一兩二三]\s*(個|樣|件)", result.final_text)):
            # a count question is answered with the number, also after a fact report
            # (Llama listed the objects only; the first version added the count before
            # the fact check, so a replaced report lost it again, 2026-11-28)
            result.final_text += f"\n桌上共有 {obs.content.get('count', len(obs.content['objects']))} 樣東西。"
        return result
