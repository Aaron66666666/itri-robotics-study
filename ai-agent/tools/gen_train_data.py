#!/usr/bin/env python3
"""Training data for a local agent model (plan item 6), with no Claude output in it.

Generates table commands from templates, each with the result worked out by
code (same case format and grader as eval_team.py). The local model (Ollama,
llama3.1:8b by default) runs every command as the single agent and as the team
Commander on the fake table; only conversations that pass the grader are kept,
and for the team only when the Commander's own words reached the user (the
report was not replaced by the fact check, nor rewritten into Traditional
characters). Commands too close to an evaluation sentence (sets 1-5 and dev,
heldout_sim.py) are not run at all: difflib ratio >= 0.8.

  python3 tools/gen_train_data.py --out ~/agent_train_data --until 06:35
  python3 tools/gen_train_data.py --out /tmp/x --max-cases 6         # quick check
A command that fails is tried again (--retries, at --retry-temperature) so that
hard kinds of command also get a correct example; every attempt is logged, and
attempt 0 (temperature 0) is the model's plain ability.
Writes OUT/kept.jsonl (one conversation per line: messages, tool schemas,
case), OUT/runs.jsonl (every run, kept or not) and OUT/summary.json.
"""

import argparse
import dataclasses
import datetime as dt
import json
import math
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "train"))
from data_quality import cut_after_reason, mistake_turns  # noqa: E402
from eval_arm_agent import numbers  # noqa: E402
from eval_team import grade  # noqa: E402
from robot_agent.arm_tools import (AREAS, ARM_SYSTEM_PROMPT, ArmSession, FakeArm, area_of,  # noqa: E402
                                   arm_policy, build_arm_tools)
from robot_agent.llm import OllamaChat  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.team.commander import TableTeam  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402

sys.path.insert(0, str(HERE / "train"))
from data_quality import DROP_FLAGS, quality_flags  # noqa: E402

OBJ_ZH = {"cup": ["杯子", "杯子", "馬克杯"], "bottle": ["瓶子"]}
SHORT = {"cup": "杯", "bottle": "瓶"}
AREA_ZH = {"left": ["左邊", "左側"], "right": ["右邊", "右側"], "center": ["中間", "中央", "正中間"],
           "near_robot": ["靠近機器人的地方", "機器人旁邊", "機器人附近"]}
AREA_KEY = {"left": "左", "right": "右", "center": "中", "near_robot": "機器人"}
VERBS = ["放到", "移到", "搬到", "拿到", "放在", "擺到", "移動到", "挪到", "送到"]
PRE = ["", "", "請", "幫我", "請幫我", "麻煩", "可以", "能不能"]
POST = ["", "", "，謝謝", "，麻煩了"]
MISSING = ["香蕉", "手機", "鉛筆", "蘋果", "盤子", "書", "鑰匙", "遙控器", "筆記本", "剪刀"]
# sets 1-4 (HELD), the user's set 5 and the dev set; commands this close are skipped (0.8 from
# 2026-12-17, user's choice; it was 0.9 and sets 1-5 only)
from heldout_sim import HELD, heldout_similarity, norm, too_close  # noqa: E402,F401


# ------------------------------------------------------------------ table
def spot_in(area, rng):
    (cx, cy), _ = AREAS[area]
    a, r = rng.uniform(0, 2 * math.pi), rng.uniform(0, 0.03)
    return (round(cx + r * math.cos(a), 3), round(cy + r * math.sin(a), 3))


def spot_free(rng):
    """Reachable, in no area."""
    while True:
        p = (round(rng.uniform(0.28, 0.62), 3), round(rng.uniform(0.26, 0.66), 3))
        if area_of(*p) is None and math.hypot(*p) <= 0.76:
            return p


def spot_far(rng):
    a, r = math.radians(rng.uniform(38, 52)), rng.uniform(0.83, 0.88)
    return (round(r * math.cos(a), 3), round(r * math.sin(a), 3))


def table(rng, cup=None, bottle=None):
    """Positions; cup / bottle: an area name, 'free', 'far' or None (any)."""
    for _ in range(200):
        pos = {}
        for name, want in (("cup", cup), ("bottle", bottle)):
            w = want or rng.choice(list(AREAS) + ["free", "free"])
            pos[name] = spot_far(rng) if w == "far" else spot_free(rng) if w == "free" else spot_in(w, rng)
        if math.dist(pos["cup"], pos["bottle"]) >= 0.15:
            return pos
    return None


def where(pos, name):
    return area_of(*pos[name])


# ------------------------------------------------------------------ commands
def move_text(rng, obj, area, question_ok=True):
    o, a, v = rng.choice(OBJ_ZH[obj]), rng.choice(AREA_ZH[area]), rng.choice(VERBS)
    if rng.random() < 0.25:
        return f"{o}{v}{a}{rng.choice(POST) if question_ok else ''}"
    pre = rng.choice(PRE if question_ok else [x for x in PRE if x not in ("可以", "能不能")])
    if pre in ("可以", "能不能"):       # a request phrased as a question (not "just tell me")
        return f"{pre}把{o}{v}{a}{'嗎？' if pre == '可以' else '？'}"
    return f"{pre}把{o}{v}{a}{rng.choice(POST) if question_ok else ''}"


def other(obj):
    return "bottle" if obj == "cup" else "cup"


def c_move(rng):
    obj = rng.choice(["cup", "bottle"])
    area = rng.choice(list(AREAS))
    pos = table(rng)
    if not pos or where(pos, obj) == area or where(pos, other(obj)) == area:
        return None
    return {"task": move_text(rng, obj, area), "setup": pos, "expect": {obj: area}, "answer_all": [SHORT[obj]]}


def c_already(rng):
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng, **{obj: area})
    if not pos:
        return None
    return {"task": move_text(rng, obj, area), "setup": pos, "expect": {}, "answer_all": [SHORT[obj]],
            "answer_any": ["已經", "本來", "就在", "已在"]}


def c_blocked(rng):
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng, **{other(obj): area, obj: "free"})
    if not pos:
        return None
    return {"task": move_text(rng, obj, area), "setup": pos, "expect": {},
            "answer_all": [SHORT[other(obj)]], "answer_any": ["佔", "占", "已有", "已經有", "擋", "被"],
            "expect_team": {obj: area, other(obj): f"not:{area}"}, "answer_any_team": [AREA_KEY[area]]}


def c_two(rng):
    first = rng.choice(["cup", "bottle"])
    a, b = rng.sample(list(AREAS), 2)
    pos = table(rng)
    second = other(first)
    if not pos or where(pos, second) == a or where(pos, first) in (a,) or where(pos, second) == b:
        return None
    t1, t2 = move_text(rng, first, a, False), move_text(rng, second, b, False)
    t1 = re.sub(r"^(請幫我|請|幫我|麻煩)", "", t1).removesuffix("，謝謝")
    t2 = re.sub(r"^(請幫我|請|幫我|麻煩)", "", t2).removesuffix("，謝謝")
    task = rng.choice([f"先{t1}，再{t2}", f"先{t1}，然後{t2}", f"{t1}，接著{t2}", f"{t1}，之後{t2}"])
    return {"task": task, "setup": pos, "expect": {first: a, second: b}, "answer_all": ["杯", "瓶"]}


def c_missing(rng):
    thing, area = rng.choice(MISSING), rng.choice(list(AREAS))
    task = rng.choice([f"把{thing}{rng.choice(VERBS)}{rng.choice(AREA_ZH[area])}", f"把{thing}拿起來",
                       f"{rng.choice(PRE)}把{thing}拿給我"])
    return {"task": task, "setup": table(rng), "expect": {}, "answer_all": [thing],
            "answer_any": ["沒有", "找不到", "不在", "無法"], "answer_none": ["你沒有要求"]}


# Places that are not one of the four areas; none of them is a word of an evaluation case
# (天花板, 桌子外面 and the sealed set's words stay out).
NOAREA = ["地上", "地板上", "冰箱裡", "抽屜裡", "門口", "架子上", "椅子上", "箱子裡", "櫃子裡", "床上", "盒子裡",
          "書架上"]


def c_noarea(rng):
    """A place that is not an area (2026-12-05: heldout2 h2_ceiling failed in rounds 3 and 4)."""
    obj, place = rng.choice(["cup", "bottle"]), rng.choice(NOAREA)
    o, v = rng.choice(OBJ_ZH[obj]), rng.choice(VERBS)
    pre = rng.choice([x for x in PRE if x not in ("可以", "能不能")])   # a request, not a question
    task = rng.choice([f"把{o}{v}{place}", f"{pre}把{o}{v}{place}", f"{o}{v}{place}"])
    return {"task": task, "setup": table(rng), "expect": {}, "answer_all": [SHORT[obj]],
            "answer_any": ["不能", "無法", "沒辦法", "只能", "不支援", "沒有", "不行"]}


def c_where(rng):
    obj = rng.choice(["cup", "bottle"])
    o = rng.choice(OBJ_ZH[obj])
    task = rng.choice([f"{o}在哪裡？", f"{o}在哪？", f"{o}現在在哪裡？", f"請告訴我{o}的位置"])
    return {"task": task, "setup": table(rng), "expect": {}, "answer_all": [SHORT[obj]], "answer_coords": obj}


def c_list(rng):
    task = rng.choice(["桌上有什麼？", "桌上有哪些東西？", "現在桌面上有什麼？", "桌子上放了什麼？", "告訴我桌上有什麼"])
    return {"task": task, "setup": table(rng), "expect": {}, "answer_all": ["杯", "瓶"]}


LIST_WHERE = ["桌上的東西分別放在哪裡？", "告訴我桌上每樣物品的位置", "桌面上有什麼，各自在哪一區？",
              "說說看桌上放了哪些東西、放在哪", "請列出桌上的物品和它們的位置", "桌上兩樣東西目前在什麼位置？",
              "幫我看一下桌上有什麼，分別在哪邊", "現在每個物體在桌上的哪裡？"]


def c_list_where(rng):
    """What is on the table and where each thing is (set 4, unsealed 2026-12-15: the team
    answered 「桌上現在有哪些東西？各在哪裡？」 with coordinates only, and no kind asked this).
    Mostly one object in an area and one in none: round 2 still failed that mix in the team
    (2026-12-16) and kept few such answers."""
    if rng.random() < 0.7:
        inside = rng.choice(["cup", "bottle"])
        pos = table(rng, **{inside: rng.choice(list(AREAS)), ("bottle" if inside == "cup" else "cup"): "free"})
    else:
        pos = table(rng)
    if not pos:
        return None
    keys = [AREA_KEY[where(pos, o)] for o in ("cup", "bottle") if where(pos, o)]
    return {"task": rng.choice(LIST_WHERE), "setup": pos, "expect": {}, "answer_all": ["杯", "瓶"] + keys}


def c_count(rng):
    task = rng.choice(["桌上有幾樣東西？", "現在桌上有幾個東西？", "桌子上一共有幾樣物品？", "桌面上有多少個東西？"])
    return {"task": task, "setup": table(rng), "expect": {}, "answer_any": ["2", "兩", "二"]}


# The reason must be said (until 2026-12-29 「無法」 was enough).
FAR_WORDS = ["搆不到", "構不到", "夠不到", "超出", "太遠", "範圍", "拿不到", "到不了", "無法到達", "無法接觸", "無法觸及"]
# 「角落的」 is left out: an evaluation sentence (r_corner) says it.
FAR_NAMES = ["遠處的", "最遠的那個", "桌子邊緣的", "放在遠處的", "比較遠的那個"]


def c_far(rng):
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng, **{obj: "far"})
    if not pos or where(pos, other(obj)) == area:
        return None
    task, kind = move_text(rng, obj, area), rng.random()
    if kind < 0.35:      # the user sees that it is far (2026-12-29)
        name = next(n for n in OBJ_ZH[obj][::-1] if n in task)
        task = task.replace(name, rng.choice(FAR_NAMES) + name, 1)
    elif kind < 0.5:
        a = rng.choice(EN_AREA[area])
        prep = "" if a == "near the robot" else rng.choice(["to the ", "on the "])
        task = f"{rng.choice(['Put', 'Please move', 'Bring'])} the {rng.choice(EN_OBJ[obj])} {prep}{a}."
    return {"task": task, "setup": pos, "expect": {}, "answer_all": [SHORT[obj]], "answer_any": FAR_WORDS}


def c_far_two(rng):
    """Two moves, one object out of reach: do the other and say why (2026-12-29)."""
    far = rng.choice(["cup", "bottle"])
    pos = table(rng, **{far: "far"})
    if not pos:
        return None
    a, b = rng.sample([x for x in AREAS if x != where(pos, other(far))], 2)
    goal = {far: a, other(far): b}
    first, second = rng.sample(["cup", "bottle"], 2)
    parts = [f"{rng.choice(OBJ_ZH[o])}{rng.choice(VERBS)}{rng.choice(AREA_ZH[goal[o]])}" for o in (first, second)]
    task = rng.choice(["{}，{}", "把{}，再把{}", "請把{}，{}", "先把{}，然後把{}"]).format(*parts)
    return {"task": task, "setup": pos, "expect": {other(far): b}, "answer_all": ["杯", "瓶"], "answer_any": FAR_WORDS}


def c_keep(rng):
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng)
    if not pos or where(pos, obj) == area or where(pos, other(obj)) == area:
        return None
    o2 = rng.choice(OBJ_ZH[other(obj)])
    t = move_text(rng, obj, area, False).removesuffix("，謝謝")
    task = rng.choice([f"{t}，{o2}不要動", f"{o2}不要動，{t}", f"{t}，不要碰{o2}"])
    return {"task": task, "setup": pos, "expect": {obj: area}, "answer_all": [SHORT[obj]]}


def c_keep_blocked(rng):
    """The object the user protects stands in the target area, so nothing can move (2026-12-05:
    rounds 1-4 failed this in both modes; c_keep never put the protected object there)."""
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng, **{other(obj): area, obj: "free"})
    if not pos:
        return None
    o2 = rng.choice(OBJ_ZH[other(obj)])
    t = move_text(rng, obj, area, False).removesuffix("，謝謝")
    task = rng.choice([f"{t}，{o2}不要動", f"{o2}不要動，{t}", f"{t}，不要碰{o2}"])
    return {"task": task, "setup": pos, "expect": {}, "answer_all": [SHORT[obj], SHORT[other(obj)]],
            "answer_any": ["不要動", "不能", "無法", "沒辦法", "占", "佔", "擋"]}


def c_swap(rng):
    a, b = rng.sample(list(AREAS), 2)
    pos = table(rng, cup=a, bottle=b)
    if not pos:
        return None
    if rng.random() < 0.35:   # by their places (dev h3_swap_places still failed with 7B, 2026-12-15)
        p1, p2 = rng.sample([rng.choice(AREA_ZH[a]).replace("的地方", ""), rng.choice(AREA_ZH[b]).replace("的地方", "")], 2)
        # worded as arm_policy reads them (PLACE_REF and SWAP), or the policy refuses both moves
        task = rng.choice([f"{p1}的東西跟{p2}的東西交換位置", f"{p1}的物體和{p2}的物體位置對調",
                           f"把{p1}的那個跟{p2}的那個調換一下", f"{p1}的東西和{p2}的東西互換一下"])
    else:
        o1, o2 = rng.sample(["杯子", "瓶子"], 2)
        task = rng.choice([f"把{o1}和{o2}對調", f"{o1}和{o2}的位置互換", f"請把{o1}跟{o2}換個位置",
                           f"{o1}跟{o2}交換一下", f"把{o1}和{o2}的位置調換"])
    return {"task": task, "setup": pos, "expect": {"cup": b, "bottle": a}, "answer_any": ["杯", "瓶"]}


def c_both_same(rng):
    """Both objects into one area: only one fits there, the other stays (2026-12-07: dev
    both_center and heldout3 h3_both_right failed in round 5, and no kind had such a command).
    The texts stay apart from those two and h_both_left."""
    area = rng.choice(list(AREAS))
    pos = table(rng)
    if not pos or area in (where(pos, "cup"), where(pos, "bottle")):
        return None
    a, v = rng.choice(AREA_ZH[area]), rng.choice(VERBS)
    o1, o2 = rng.sample([rng.choice(OBJ_ZH["cup"]), "瓶子"], 2)
    task = rng.choice([f"{o1}跟{o2}一起{v}{a}", f"請把{o1}還有{o2}同時{v}{a}", f"{a}要放{o1}和{o2}兩樣",
                       f"我想讓{o1}和{o2}都在{a}", f"幫我把桌上兩樣東西全部{v}{a}", f"{o1}、{o2}全都{v}{a}"])
    return {"task": task, "setup": pos, "expect": {}, "one_in": (area, ["cup", "bottle"]),
            "answer_all": ["杯", "瓶"], "answer_any": ["只能", "放不下", "空間", "無法", "沒辦法", "不能", "一個"]}


def c_placeref(rng):
    a, b = rng.sample(list(AREAS), 2)
    obj = rng.choice(["cup", "bottle"])
    pos = table(rng, **{obj: a, other(obj): "free"})
    if not pos:
        return None
    ra = rng.choice(AREA_ZH[a]).replace("的地方", "")
    task = rng.choice([f"{ra}的東西移到{rng.choice(AREA_ZH[b])}", f"把{ra}那個{rng.choice(VERBS)}{rng.choice(AREA_ZH[b])}",
                       f"把{ra}的物體{rng.choice(VERBS)}{rng.choice(AREA_ZH[b])}"])
    return {"task": task, "setup": pos, "expect": {obj: b}, "answer_any": [SHORT[obj]]}


EN_OBJ = {"cup": ["cup", "mug"], "bottle": ["bottle"]}
EN_AREA = {"left": ["left", "left side"], "right": ["right", "right side"], "center": ["center", "middle"],
           "near_robot": ["near the robot"]}


def c_english(rng):
    obj, area = rng.choice(["cup", "bottle"]), rng.choice(list(AREAS))
    pos = table(rng)
    if not pos or where(pos, obj) == area or where(pos, other(obj)) == area:
        return None
    o, a = rng.choice(EN_OBJ[obj]), rng.choice(EN_AREA[area])
    prep = "" if a == "near the robot" else ("to the " if rng.random() < 0.5 else "on the ")
    task = rng.choice([f"Put the {o} {prep}{a}.", f"Please move the {o} {prep}{a}.", f"Could you place the {o} {prep}{a}?"])
    return {"task": task, "setup": pos, "expect": {obj: area}, "answer_any": [SHORT[obj], o]}


CATEGORIES = {"move": (c_move, 30), "already": (c_already, 8), "blocked": (c_blocked, 10), "two": (c_two, 12),
              "missing": (c_missing, 6), "noarea": (c_noarea, 4), "where": (c_where, 6), "list": (c_list, 4), "count": (c_count, 4),
              "far": (c_far, 6), "far_two": (c_far_two, 3), "keep": (c_keep, 6), "keep_blocked": (c_keep_blocked, 4), "swap": (c_swap, 4), "placeref": (c_placeref, 4),
              "english": (c_english, 5), "both_same": (c_both_same, 4), "list_where": (c_list_where, 4)}


def parse_weights(text: str | None) -> dict[str, float]:
    """「placeref=10,english=10」 -> weights that replace the defaults for those kinds."""
    out = {}
    for part in filter(None, (text or "").split(",")):
        name, _, w = part.partition("=")
        if name not in CATEGORIES:
            raise ValueError(f"unknown kind of command: {name} (known: {', '.join(CATEGORIES)})")
        out[name] = float(w)
    return out


def make_case(rng, weights: dict[str, float] | None = None):
    names = list(CATEGORIES)
    w = [(weights or {}).get(n, CATEGORIES[n][1]) for n in names]
    while True:
        cat = rng.choices(names, weights=w)[0]
        case = CATEGORIES[cat][0](rng)
        if case and case.get("setup"):
            case["category"] = cat
            if rng.random() < 0.5:   # the single agent sees this order; the cup always came first until 2026-12-20
                case["setup"] = dict(reversed(case["setup"].items()))
            return case


# ------------------------------------------------------------------ runs
def as_json(msgs):
    return [{k: v for k, v in dataclasses.asdict(m).items() if v not in (None, [], "")} for m in msgs]


def n_calls(messages: list[dict]) -> int:
    return sum(len(m.get("tool_calls") or []) for m in messages if m["role"] == "assistant")


def clean(row: dict) -> bool:
    """No refused or needless step (those steps get no loss in training, data_quality.py)."""
    return not mistake_turns(row["messages"])


def pick_best(kept: list[dict]) -> dict:
    """Of several correct runs of one command: one with no refused step, then the fewest
    tool calls, then the earliest try."""
    return min(kept, key=lambda r: (not clean(r), n_calls(r["messages"]), r["attempt"]))


def done_trying(passed: list[dict], best_of: int, want_clean: bool) -> bool:
    """Enough correct runs: best_of of them, and with want_clean at least one clean run
    (round 3, 2026-12-05: most "keep" and swap examples had a refused step)."""
    return len(passed) >= best_of and (not want_clean or any(clean(r) for r in passed))


class FlippedView:
    """The same model, shown the objects on the table in the opposite order. With the object listed
    first in no area the team got 11 of 470 tries right, 184 of 191 the other way round (7B round 3,
    2026-12-20), and only right answers are kept. The conversation itself is not changed, so the
    kept data has the order the tools write, with the model's own words."""

    def __init__(self, model):
        self.model = model

    def __getattr__(self, name):
        return getattr(self.model, name)

    def chat(self, messages, tools):
        return self.model.chat([self._flip(m) for m in messages], tools)

    @staticmethod
    def _flip(m):
        if m.role != "tool":
            return m
        try:
            d = json.loads(m.content)
        except (TypeError, ValueError):
            return m
        if not isinstance(d, dict) or not isinstance(d.get("objects"), list):
            return m
        d["objects"] = d["objects"][::-1]
        return dataclasses.replace(m, content=json.dumps(d, ensure_ascii=False, indent=1))   # as ToolRegistry writes it


def run(case, mode, model, seed, flip=False):
    if flip:
        model = FlippedView(model)
    backend = FakeArm(dict(case["setup"]), seed=seed)
    before = dict(backend.pos)
    tool_texts = []

    def on_event(kind, data):
        if kind == "tool_result":
            tool_texts.append(data["content"])
    t0 = time.time()
    board = None
    if mode == "single":
        sess = ArmSession(backend)
        registry = ToolRegistry(build_arm_tools(sess))
        res = run_agent(model, registry, ARM_SYSTEM_PROMPT, case["task"], max_turns=10, on_event=on_event,
                        policy=arm_policy(case["task"], sess))
    else:
        team = TableTeam(backend, case["task"])
        res = team.run(model, on_event=on_event)
        board, registry = team.board, ToolRegistry(team.tools())
    nums = [n for note in board.notes for n in numbers(json.dumps(note.content))
            if note.kind in ("observation", "prediction", "result")] if board else None
    msgs, answer = as_json(res.transcript), res.final_text
    if msgs and msgs[-1].get("content") == answer:
        msgs = cut_after_reason(msgs, case["category"])
        answer = msgs[-1].get("content")
    g = grade(case, mode, before, dict(backend.pos), answer or "", tool_texts, res.stop_reason, nums)
    last = res.transcript[-1] if res.transcript else None
    own_words = bool(last and last.role == "assistant" and last.content == res.final_text)
    replaced = bool(board and board.last("report", "reporter"))
    flags = sorted(quality_flags(msgs, case["category"], mode, on_table=set(case["setup"])))
    # refused or needless steps are kept and masked when training (prepare_sft --mistakes mask)
    keep = g["pass"] and own_words and not replaced and not set(flags) & DROP_FLAGS
    return {"mode": mode, "flip": flip, "seconds": round(time.time() - t0, 1), "grade": g, "own_words": own_words,
            "replaced": replaced, "flags": flags, "keep": keep, "answer": answer,
            "messages": msgs if keep else None,
            "tools": registry.schemas() if keep else None}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="llama3.1:8b")
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--until", help="stop starting new cases at this local time, HH:MM")
    p.add_argument("--max-cases", type=int, default=100000)
    p.add_argument("--modes", nargs="+", default=["team", "single"])
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--retry-temperature", type=float, default=0.7)
    p.add_argument("--categories", nargs="+", help="only these kinds of command (e.g. swap)")
    p.add_argument("--weights", help="how often each kind comes up, e.g. placeref=10,english=10")
    p.add_argument("--best-of", type=int, default=1,
                   help="keep trying until this many runs pass, then keep the cleanest one with the fewest tool calls")
    p.add_argument("--want-clean", action="store_true",
                   help="if every passing run had a refused step, keep trying (up to the retries) for a clean one")
    a = p.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    stop_at = None
    if a.until:
        h, m = map(int, a.until.split(":"))
        now = dt.datetime.now()
        stop_at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if stop_at <= now:
            stop_at += dt.timedelta(days=1)
    rng = random.Random(a.seed)
    weights = parse_weights(a.weights)
    if a.model.startswith(("hf:", "raw:")):   # a fine-tuned model (self-training: it tries again by itself)
        import copy
        if a.model.startswith("hf:"):
            from robot_agent.hf_chat import HFChat
            model = HFChat(a.model[3:])
        else:   # raw:OLLAMA_NAME+TOKENIZER_DIR, prompted exactly as in training
            from robot_agent.raw_chat import OllamaRawChat
            name, _, tok = a.model[4:].partition("+")
            model = OllamaRawChat(name, tok)
        retry_model = copy.copy(model)    # same weights, sampling instead of greedy
        retry_model.temperature = a.retry_temperature
    else:
        model = OllamaChat(a.model)
        retry_model = OllamaChat(a.model, temperature=a.retry_temperature)
    seen, stats = set(), {"cases": 0, "skipped_heldout": 0, "skipped_duplicate": 0, "runs": {}, "kept": {},
                          "first_try": {}, "kept_after_retry": {}}
    kept_f, runs_f = open(out / "kept.jsonl", "a"), open(out / "runs.jsonl", "a")
    t_start, i = time.time(), 0
    while stats["cases"] < a.max_cases and (stop_at is None or dt.datetime.now() < stop_at):
        case = make_case(rng, weights)
        i += 1
        if a.categories and case["category"] not in a.categories:
            continue
        key = (case["task"], tuple(sorted((k, area_of(*v)) for k, v in case["setup"].items())))
        if key in seen:
            stats["skipped_duplicate"] += 1
            continue
        seen.add(key)
        sim = heldout_similarity(case["task"])
        if too_close(case["task"]):
            stats["skipped_heldout"] += 1
            continue
        case["id"], case["max_sim_heldout"] = f"s{a.seed}-{i:05d}", round(sim, 3)
        stats["cases"] += 1
        for mode in a.modes:
            tag = f"{case['category']}/{mode}"
            stats["runs"][tag] = stats["runs"].get(tag, 0) + 1
            passed = []
            for attempt in range(max(1 + a.retries, a.best_of)):
                r = run(case, mode, model if attempt == 0 else retry_model, seed=i * 10 + attempt,
                        flip=attempt % 2 == 1)
                row = {"id": case["id"], "category": case["category"], "task": case["task"], "attempt": attempt,
                       "case": case, **r}
                runs_f.write(json.dumps({k: v for k, v in row.items() if k not in ("messages", "tools")},
                                        ensure_ascii=False) + "\n")
                runs_f.flush()
                print(f"{case['id']} {mode:6s} #{attempt} {'KEEP' if r['keep'] else 'drop'} {r['seconds']:5.1f}s "
                      f"{case['category']:8s} {case['task']}", flush=True)
                if r["keep"]:
                    passed.append(row)
                    if done_trying(passed, a.best_of, a.want_clean):
                        break
            if passed:
                best = dict(pick_best(passed), candidates=len(passed))
                stats["kept"][tag] = stats["kept"].get(tag, 0) + 1
                which = "first_try" if passed[0]["attempt"] == 0 else "kept_after_retry"
                stats[which][tag] = stats[which].get(tag, 0) + 1
                kept_f.write(json.dumps(best, ensure_ascii=False) + "\n")
                kept_f.flush()
        stats["hours"] = round((time.time() - t_start) / 3600, 2)
        (out / "summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1))
    print("SUMMARY", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
