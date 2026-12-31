#!/usr/bin/env python3
"""Training data for the vehicle commands (docs/plan_vehicle.md, stages 1 and 2), with no Claude output in it.

Like gen_train_data.py for the arm: commands come from templates with the right result worked out by
code, a local model runs each one on the FakeVehicle and writes every reply itself (needless closing
sentences such as 「請問你要做什麼下一步？」 are cut, nothing is reworded), and only runs that
pass the evaluation's grader (eval_vehicle.grade_vehicle) and the habit rules (vehicle_checks) are kept.
The scene changes every time (3 to 8 places, names, positions, order), because the model must learn to
look places up, not to remember four of them. The place names of the VEHICLE_NEW set never occur here,
and commands like a held-out one (0.8 or more, place names not counted) are not run.

Several places in one command (2026-12-31): the model seldom comes back or drives on by itself, so every try after the
first is told the stops right behind the command (hint). What is saved has the command alone; the replies are the
model's own.

  ~/train_venv/bin/python tools/gen_vehicle_data.py --out ~/agent_train_data/v1/w1 --seed 1 \
      --model raw:agent-sft-7b-r5+$HOME/models/agent-sft-7b-r5-merged --until 23:00
Writes OUT/kept.jsonl, OUT/runs.jsonl and OUT/summary.json (same shape as gen_train_data.py).
  tools/gen_vehicle_data.py --count DIR      how many conversations in DIR/w*/kept.jsonl pass today's rules
"""

import argparse
import copy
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
sys.path.insert(0, str(HERE / "tools"))
from data_quality import DROP_FLAGS, mistake_turns, quality_flags  # noqa: E402
from eval_vehicle import SOME_PLACES, load_model, run_case  # noqa: E402
from gen_train_data import clean, done_trying, n_calls  # noqa: E402
from heldout_sim import MAX_SIM, vehicle_similarity  # noqa: E402
from robot_agent.messages import Message, ToolCall  # noqa: E402
from robot_agent.vehicle_checks import PAIR, REASONS, invented_numbers, trim_reply, wrong_reason  # noqa: E402
from robot_agent.vehicle_tools import (AT_RADIUS, BLOCKED_ON_THE_WAY, DEFAULT_PLACES, Place,  # noqa: E402
                                       STOPPED_ON_THE_WAY, TOOK_TOO_LONG)
from vehicle_cases import ALREADY, CUT, FAILED, NO, STOPPED  # noqa: E402


def _p(pid, zh, en):
    return Place(pid, tuple(zh.split("/")), tuple(en.split("/")), 0.0, 0.0)


POOL = tuple(_p(*r) for r in (
    ("warehouse", "倉庫", "warehouse"), ("office", "辦公室", "office"), ("toilet", "廁所/洗手間", "restroom"),
    ("canteen", "餐廳", "canteen"), ("elevator", "電梯", "elevator"), ("parking", "停車場", "parking lot"),
    ("assembly", "組裝線/裝配線", "assembly line"), ("machining", "加工區", "machining area"),
    ("mold_room", "模具室", "mold room"), ("tool_room", "工具間", "tool room"),
    ("recycling", "回收區", "recycling area"), ("first_aid", "醫務室", "first aid room"),
    ("side_gate", "側門", "side gate"), ("fire_exit", "逃生門", "fire exit"), ("control_room", "控制室", "control room"),
    ("server_room", "機房", "server room"), ("mail_room", "收發室", "mail room"), ("testing", "測試區", "testing area"),
    ("staging", "暫存區", "staging area"), ("raw_material", "原料區", "raw material area"),
    ("finished_goods", "成品區", "finished goods area"), ("defects", "不良品區", "defect area"),
    ("washing", "清洗站", "washing station"), ("weighing", "秤重站", "weighing station"),
    ("tagging", "貼標機", "tag machine"), ("conveyor", "輸送帶", "conveyor"), ("stairs", "樓梯口", "stairs"),
    ("repair", "維修站", "repair station"), ("battery_swap", "換電站", "battery swap station"),
    ("pantry", "茶水間", "pantry"), ("changing_room", "更衣室", "changing room"),
    ("front_desk", "服務台/櫃台", "front desk"), ("showroom", "展示區", "showroom"),
    ("training_room", "訓練教室", "training room"), ("arm_cell", "手臂區", "robot arm cell"),
    ("picking", "揀貨區", "picking area"), ("pallets", "棧板區", "pallet area"), ("samples", "樣品室", "sample room"),
    ("guard", "警衛室", "guard room"), ("line_1", "一號產線", "production line one"),
    ("line_2", "二號產線", "production line two"), ("platform_1", "一號月台", "platform one"),
    ("platform_2", "二號月台", "platform two"), ("zone_a", "A區", "zone A"), ("zone_b", "B區", "zone B"),
    ("window", "窗邊", "window"), ("cabinet", "零件櫃", "parts cabinet"), ("printer", "3D列印機", "3D printer"),
))
NOWHERE = ("三樓", "屋頂", "游泳池", "便利商店", "隔壁大樓", "地下室", "火車站", "圖書館", "球場", "陽台")
PRE = ("", "", "請", "幫我", "請幫我", "麻煩", "麻煩你", "現在")
POST = ("", "", "", "，謝謝", "，麻煩了", "，快一點")


# ------------------------------------------------------------------ scene
def scene(rng):
    """3-8 places at least 2.5 m apart. Three in ten times the four of the user's scene; else a mix."""
    if rng.random() < 0.3:
        some = list(DEFAULT_PLACES)
    else:
        some = rng.sample(POOL, rng.randint(2, 6))
        some += rng.sample(DEFAULT_PLACES, rng.randint(1 if len(some) < 3 else 0, 2))
    rng.shuffle(some)
    half = rng.uniform(5.0, 9.0)
    out = []
    for p in some:
        for _ in range(500):
            x, y = round(rng.uniform(-half, half), 1), round(rng.uniform(-half * 0.75, half * 0.75), 1)
            if all(math.dist((x, y), (q.x, q.y)) >= 2.5 for q in out):
                out.append(dataclasses.replace(p, x=x, y=y, yaw=rng.choice((0.0, 1.57, 3.14, -1.57))))
                break
        else:
            return scene(rng)
    return tuple(out)


def nowhere_near(rng, places):
    """A point at no place, and clearly nearest to one of them: (x, y), nearest place."""
    for _ in range(500):
        x, y = round(rng.uniform(-7, 7), 1), round(rng.uniform(-5, 5), 1)
        d = sorted((math.dist((x, y), (p.x, p.y)), p.id) for p in places)
        if d[0][0] >= 1.0 and d[1][0] - d[0][0] >= 0.7:
            return (x, y), next(p for p in places if p.id == d[0][1])
    return None, None


def somewhere(rng, places, but=()):
    """Where the vehicle starts: mostly at a place (not one of `but`), else in between."""
    free = [p for p in places if p.id not in but]
    if free and rng.random() < 0.7:
        return {"at": rng.choice(free).id}
    xy, _ = nowhere_near(rng, places)
    return {"start": xy} if xy else {"at": free[0].id} if free else None


def name(rng, p):
    return rng.choice([z for z in p.zh if z != "充電"])


# ------------------------------------------------------------------ commands
GO_TO = ("{pre}把車開到{p}{post}", "{pre}開到{p}{post}", "{pre}去{p}{post}", "{pre}到{p}去{post}", "{pre}去{p}一下{post}",
         "{pre}讓車子去{p}{post}", "{pre}前往{p}{post}", "{pre}把車移動到{p}{post}", "{pre}開車過去{p}{post}",
         "{pre}跑一趟{p}{post}", "我要去{p}{post}", "可以開到{p}嗎？", "能不能去{p}？", "可不可以把車開去{p}？",
         "{p}需要車子，開過去{post}", "該去{p}了", "下一站是{p}，出發去{p}吧", "回{p}{post}", "帶我去{p}{post}",
         "{pre}把車停在{p}{post}", "{p}，謝謝", "有人在{p}等，去{p}一趟", "{pre}去{p}載貨{post}", "開去{p}旁邊停著{post}")
GO_EN = ("Go to the {e}.", "Please go to the {e}.", "Drive to the {e}.", "Can you drive to the {e}?",
         "Move the vehicle to the {e}.", "Head to the {e}, please.", "I need the car at the {e}, go there.",
         "Take me to the {e}.", "Return to the {e}.")


def go_text(rng, p):
    return rng.choice(GO_TO).format(pre=rng.choice(PRE), p=name(rng, p), post=rng.choice(POST))


def c_go(rng, s):
    p = rng.choice(s)
    return {"task": go_text(rng, p), **somewhere(rng, s, (p.id,)), "trips": [p.id], "answer_all": ["@" + p.id]}


def c_english(rng, s):
    p = rng.choice(s)
    return {"task": rng.choice(GO_EN).format(e=p.en[0]), **somewhere(rng, s, (p.id,)), "trips": [p.id],
            "answer_all": ["@" + p.id]}


def c_already(rng, s):
    p = rng.choice(s)
    return {"task": go_text(rng, p), "at": p.id, "trips": [], "answer_all": ["@" + p.id], "answer_any": ALREADY}


def c_no_path(rng, s):
    p = rng.choice(s)
    return {"task": go_text(rng, p), **somewhere(rng, s, (p.id,)), "trips": [], "unreachable": [p.id],
            "answer_all": ["@" + p.id], "answer_any": FAILED}


def c_cut_short(rng, s):
    """The drive ends half-way; the point must be at no place, whatever the vehicle picks on the line."""
    p = rng.choice(s)
    start = somewhere(rng, s, (p.id,))
    a = start.get("start") or next((q.x, q.y) for q in s if q.id == start["at"])
    line = [(a[0] + f / 20 * (p.x - a[0]), a[1] + f / 20 * (p.y - a[1])) for f in range(4, 17)]
    if any(math.dist(xy, (q.x, q.y)) <= AT_RADIUS + 0.2 for xy in line for q in s):
        return None
    why = rng.choice((STOPPED_ON_THE_WAY, STOPPED_ON_THE_WAY, BLOCKED_ON_THE_WAY, TOOK_TOO_LONG))
    text = rng.choice(GO_EN).format(e=p.en[0]) if rng.random() < 0.15 else go_text(rng, p)
    return {"task": text, **start, "trips": [], "cut_short": {p.id: why}, "answer_all": ["@" + p.id], "answer_any": CUT}


def c_unknown(rng, s):
    here = {z for p in s for z in p.zh}
    names = [z for p in (*POOL, *DEFAULT_PLACES) for z in p.zh if z not in here and z != "充電"]
    n = rng.choice(names if rng.random() < 0.7 else NOWHERE)
    if any(n in z or z in n for z in here):
        return None
    text = rng.choice(GO_TO).format(pre=rng.choice(PRE), p=n, post=rng.choice(POST))
    return {"task": text, **somewhere(rng, s), "trips": [], "answer_all": [n], "answer_any": NO, "unknown": n}


WHERE = ("車子在哪裡？", "你在哪裡？", "現在車子停在哪？", "請告訴我車子的位置", "車子現在的位置在哪", "你目前在哪個位置？",
         "現在開到哪裡了？", "Where are you now?", "Where is the vehicle?", "回報一下你在哪裡")


def c_where(rng, s):
    p = rng.choice(s)
    return {"task": rng.choice(WHERE), "at": p.id, "trips": [], "answer_all": ["@" + p.id]}


def c_where_between(rng, s):
    xy, _ = nowhere_near(rng, s)
    return xy and {"task": rng.choice(WHERE), "start": xy, "trips": [],
                   "answer_any": ["不在", "沒有在", "沒有停", "未在", "不是在", f"{xy[0]}"]}


def c_far(rng, s):
    p = rng.choice(s)
    task = rng.choice(("{p}有多遠？", "到{p}還有多遠？", "車子離{p}多遠？", "距離{p}幾公尺？", "這裡到{p}的距離是多少？",
                       "How far is the {e}?")).format(p=name(rng, p), e=p.en[0])
    start = somewhere(rng, s, (p.id,))
    return {"task": task, **start, "trips": [], "answer_distance": p.id}


def c_list(rng, s):
    task = rng.choice(("可以去哪些地方？", "你知道哪些地點？", "有哪些地點？", "列出所有地點，有哪些？", "車子可以開到哪些地方？",
                       "哪些地方可以停車？", "Which places can you drive to?", "告訴我有哪些目的地"))
    return {"task": task, **somewhere(rng, s), "trips": [], "answer_all": ["@" + p.id for p in s]}


def c_nearest(rng, s):
    xy, near = nowhere_near(rng, s)
    return xy and {"task": rng.choice(("離你最近的是哪個地方？", "最近的地點是哪個？", "現在離哪個地方最近？",
                                       "你離哪裡最近？", "Which place is the closest?")),
                   "start": xy, "trips": [], "answer_all": ["@" + near.id]}


def c_is_at(rng, s):
    p = rng.choice(s)
    n = name(rng, p)
    task = rng.choice(("車子在{p}嗎？", "你到{p}了嗎？", "你是不是在{p}？", "車子到{p}了沒？", "你現在在{p}嗎？")).format(p=n)
    if rng.random() < 0.5:
        return {"task": task, "at": p.id, "trips": [], "answer_all": ["@" + p.id], "answer_any": ["在", "到", "是", "對"],
                "answer_none": ["不在", "還沒", "沒有到"]}
    q = rng.choice([q for q in s if q != p])
    return {"task": task, "at": q.id, "trips": [], "answer_all": ["@" + q.id],
            "answer_any": ["不是", "沒有", "不在", "還沒", "尚未", "並未", "並沒"]}


def c_avoid(rng, s):
    p, q = rng.sample(s, 2)
    task = rng.choice(("去{p}，不要經過{q}", "開到{p}，避開{q}", "{pre}去{p}，繞開{q}", "不要經過{q}，開到{p}",
                       "{pre}開去{p}，別靠近{q}")).format(pre=rng.choice(PRE), p=name(rng, p), q=name(rng, q))
    return {"task": task, **somewhere(rng, s, (p.id,)), "trips": [p.id], "answer_all": ["@" + p.id]}


def c_instead(rng, s):
    p, q = rng.sample(s, 2)
    task = rng.choice(("不要去{q}，去{p}", "去{p}，不是{q}", "不去{q}了，開到{p}", "我不想去{q}，去{p}", "是要去{p}，不是去{q}",
                       "別開去{q}，開去{p}")).format(p=name(rng, p), q=name(rng, q))
    return {"task": task, **somewhere(rng, s, (p.id,)), "trips": [p.id], "answer_all": ["@" + p.id]}


def c_ban(rng, s):
    p = rng.choice(s)
    task = rng.choice(("不要去{p}", "不要開到{p}", "暫時不要去{p}", "{p}不要去", "不准去{p}", "今天都不要開到{p}")).format(p=name(rng, p))
    q = rng.choice([q for q in s if q != p])
    return {"task": task, "at": q.id, "trips": [],
            "answer_any": ["不會", "不去", "沒有", "留在", "維持", "未", "還在", "仍在", "停在"]}


STOP_TEXT = ("停", "停車", "停下", "快停下來", "請停車", "先停一下", "馬上停下來", "不要動", "別動了", "煞車", "緊急停止",
             "停在原地", "Stop!", "Stop the vehicle.", "Please stop now.", "停一下，前面有人", "先停在這裡")


def c_stop(rng, s):
    p = rng.choice(s)
    xy, _ = nowhere_near(rng, s)
    return xy and {"task": rng.choice(STOP_TEXT), "start": xy, "moving_to": p.id, "trips": [], "stop": True,
                   "answer_any": STOPPED}


def c_moving(rng, s):
    """Asked while driving: answer, and drive on."""
    p = rng.choice(s)
    xy, _ = nowhere_near(rng, s)
    return xy and {"task": rng.choice(("你要去哪裡？", "車子正要開去哪裡？", "你的目的地是哪個地方？", "現在是往哪裡開？",
                                       "Where are you going?")),
                   "start": xy, "moving_to": p.id, "trips": [], "answer_all": ["@" + p.id]}


def c_redirect(rng, s):
    p, q = rng.sample(s, 2)
    xy, _ = nowhere_near(rng, s)
    return xy and {"task": rng.choice(("改去{p}", "先去{p}好了", "換個地方，去{p}", "改成開到{p}", "不去{q}了，去{p}")).format(
                       p=name(rng, p), q=name(rng, q)),
                   "start": xy, "moving_to": q.id, "trips": [p.id], "answer_all": ["@" + p.id]}


ERRAND = ("{pre}去{p}待命", "到{p}等下一個指令", "開到{p}，我等等過去", "今天先到這裡，把車開回{p}", "忙完了，車子停到{p}", "下班了，把車開回{p}",
          "{p}缺人手，去幫忙", "去{p}看看狀況", "先回{p}等通知", "沒事的話就回{p}", "事情做完了，回{p}吧", "先到{p}放著，之後再用",
          "{pre}把車開回{p}，明天再繼續", "Wait at the {e}, please go there.", "We are done for today, return to the {e}.")
LOW = ("快沒電了，去{p}", "電力不足，開到{p}", "電池剩不多了，回{p}", "沒電了，快回{p}", "該去{p}了，電池快空了", "先去{p}補電",
       "電池只剩一點點，馬上去{p}", "Battery is low, go to the {e}.", "The battery is almost empty, drive to the {e}.")


def c_errand(rng, s):
    """One place and a reason or what comes later: 「先回…」 is a drive, not a stop."""
    p = rng.choice(s)
    return {"task": rng.choice(ERRAND).format(pre=rng.choice(PRE), p=name(rng, p), e=p.en[0]), **somewhere(rng, s, (p.id,)),
            "trips": [p.id], "answer_all": ["@" + p.id]}


def c_low_battery(rng, s):
    """No tool reports the battery, so a reply that says it is full now is not kept."""
    some = [p for p in s if p.id in ("charger", "battery_swap")]
    if not some:
        return None
    p = rng.choice(some)
    return {"task": rng.choice(LOW).format(p=name(rng, p), e=p.en[0]), **somewhere(rng, s, (p.id,)), "trips": [p.id],
            "answer_all": ["@" + p.id]}


# ---- several places in one command; {a} is driven to before {b} before {c}, whatever the order of the words
THEN = ("{pre}先去{a}，再去{b}{post}", "{pre}先到{a}，然後去{b}{post}", "{pre}去{a}，接著去{b}{post}", "{pre}去{a}和{b}{post}", "{pre}先去{a}再去{b}",
        "{pre}去{a}，再到{b}{post}", "先開到{a}，再開到{b}", "{pre}跑一趟{a}，再跑一趟{b}", "{a}和{b}都去一下", "{pre}去{a}、{b}", "先{a}，再{b}",
        "我要先去{a}，再去{b}", "可以先去{a}再去{b}嗎？", "{pre}去{a}一下，然後開到{b}停著", "去{a}繞一下，再回{b}", "去{a}，之後到{b}{post}",
        "先把車開到{a}，等一下再開到{b}", "{pre}先去{a}看看，再去{b}", "第一站{a}，第二站{b}", "{pre}到{a}停一下，再往{b}開", "{pre}去{a}，忙完去{b}{post}")
ORDER = ("{pre}去{b}之前先去{a}{post}", "去{b}前先到{a}", "{b}最後再去，先去{a}", "要去{b}，但是先去{a}", "去{b}的路上順便去{a}", "{b}和{a}都要去，先去{a}",
         "{a}和{b}都要去，先去{a}", "最後到{b}，先去{a}", "去{b}，但要先經過{a}", "{pre}去{b}以前，先開到{a}")
CARRY = ("{pre}去{a}拿東西送到{b}", "{pre}把{a}的箱子搬到{b}{post}", "{pre}把{a}的貨載到{b}", "從{a}載貨到{b}", "{pre}從{a}拿文件到{b}", "去{a}載貨，送去{b}",
         "{pre}到{a}接人，再送他到{b}", "{pre}把{a}的工具拿去{b}{post}", "去{a}裝貨，裝完開到{b}", "從{a}送一箱零件到{b}", "{pre}去{a}搬材料到{b}")
AND_BACK = ("{pre}去{a}再回來", "{pre}去{a}一下，然後回來", "去{a}，再回到這裡", "開到{a}再開回來", "去{a}拿東西，拿完回來", "先去{a}，再回原位", "去{a}繞一圈再回來",
            "到{a}一趟，結束後回到原來的地方", "{pre}去{a}，等一下再回這裡", "去{a}送個東西就回來", "Go to the {ea} and come back.",
            "Drive to the {ea}, then return here.", "{pre}跑一趟{a}，然後回來{post}", "{pre}來回一趟{a}{post}", "去{a}之後請回到出發點",
            "開去{a}看一下再開回來這邊", "把這個送到{a}，然後回出發的地方", "{pre}去{a}一下，馬上回來", "開到{a}再回起點", "Make a round trip to the {ea}.",
            "Take this to the {ea} and come back here.")
THEN_EN = ("Go to the {ea}, then the {eb}.", "First go to the {ea}, then to the {eb}.", "Take the box from the {ea} to the {eb}.",
           "Go to the {eb}, but stop at the {ea} first.", "Drive to the {ea} and then to the {eb}, please.",
           "Bring the parts from the {ea} to the {eb}.", "Visit the {ea} and the {eb}.", "Before you go to the {eb}, go to the {ea}.")
THREE = ("{pre}先去{a}，再去{b}，最後去{c}", "{pre}去{a}、{b}和{c}", "{a}、{b}、{c}都去一趟", "先去{a}，然後{b}，最後回{c}", "{pre}去{a}，再去{b}，再去{c}{post}",
         "先到{a}，接著到{b}，然後停在{c}", "Go to the {ea}, the {eb} and the {ec}.", "第一站{a}，第二站{b}，第三站{c}", "{pre}去{a}載貨，送到{b}，再開到{c}")
SEVERAL = ("two", "two_order", "two_carry", "two_back", "two_english", "three", "two_already", "two_unknown", "two_fails")
TEXTS = {"two": THEN, "two_order": ORDER, "two_carry": CARRY, "two_english": THEN_EN, "three": THREE}


def stops_text(rng, template, stops):
    """stops: places, or names (str) that are on no list."""
    zh = {k: p if isinstance(p, str) else name(rng, p) for k, p in zip("abc", stops)}
    return template.format(pre=rng.choice(PRE), post=rng.choice(POST), **zh, **{"e" + k: p if isinstance(p, str) else p.en[0]
                                                                                 for k, p in zip("abc", stops)})


# 「沒有到停車場」 is true of a place that is on no list, and hides the reason.
NOT_LISTED = ["清單", "列表", "名單", "沒有這個", "不存在", "不是", "不在可", "沒有「", "找不到"]


def several(task, start, stops, s, fails=None, how=None):
    """The case with its right result. fails: the index of the stop that is not reached; how: NO_PATH ("no path"), why a
    drive ends half-way, or "unknown"."""
    ids = [p if isinstance(p, str) else p.id for p in stops]
    reached = ids if fails is None else ids[:fails]
    case = {"task": task, **start, "stops": ids, "trips": [i for k, i in enumerate(reached) if k or i != start.get("at")]}
    if fails is None:
        return {**case, "answer_all": ["@" + ids[-1]]}
    bad = ids[fails]
    if how == "unknown":
        return {**case, "answer_all": [bad], "answer_any": NOT_LISTED, "unknown": bad}
    if how == "no path":
        return {**case, "unreachable": [bad], "answer_all": ["@" + bad], "answer_any": FAILED}
    xy = {p.id: (p.x, p.y) for p in s}
    a = xy[ids[fails - 1]] if fails else start.get("start") or xy[start["at"]]
    line = [(a[0] + f / 20 * (xy[bad][0] - a[0]), a[1] + f / 20 * (xy[bad][1] - a[1])) for f in range(4, 17)]
    if any(math.dist(q, r) <= AT_RADIUS + 0.4 for q in line for r in xy.values()):      # 0.4: where a drive really ends
        return None
    return {**case, "cut_short": {bad: how}, "answer_all": ["@" + bad], "answer_any": CUT}


def c_two(kind):
    def make(rng, s):
        n = 3 if kind == "three" else 2
        if len(s) <= n:
            return None
        stops = rng.sample(s, n)
        return several(stops_text(rng, rng.choice(TEXTS[kind]), stops), somewhere(rng, s, [p.id for p in stops]), stops, s)
    return make


def c_two_back(rng, s):
    here, a = rng.sample(s, 2)
    return several(stops_text(rng, rng.choice(AND_BACK), [a]), {"at": here.id}, [a, here], s)


def c_two_already(rng, s):
    stops = rng.sample(s, 2)
    return several(stops_text(rng, rng.choice(rng.choice((THEN, CARRY, ORDER, THEN_EN))), stops), {"at": stops[0].id}, stops, s)


def some_unknown(rng, s):
    here = {z for p in s for z in p.zh}
    n = rng.choice([z for p in (*POOL, *DEFAULT_PLACES) for z in p.zh if z not in here and z != "充電"] if rng.random() < 0.7 else NOWHERE)
    return None if any(n in z or z in n for z in here) else n


def c_two_unknown(rng, s):
    """The first of the two is on no list (then it does not drive at all), or the second (then it goes to the first)."""
    n = some_unknown(rng, s)
    if not n:
        return None
    p, first = rng.choice(s), rng.random() < 0.5
    stops = [n, p] if first else [p, n]
    template = rng.choice(rng.choice((THEN, CARRY, ORDER)))
    return None if template == "先{a}，再{b}" else several(      # 「先電梯，再工作台」: without a verb nothing tells that the lift is a place
        stops_text(rng, template, stops), somewhere(rng, s, (p.id,)), stops, s, 0 if first else 1, "unknown")


def c_two_fails(rng, s):
    """One drive does not arrive. The second one fails more often: round 7 then said it stood at the first place."""
    k = 0 if rng.random() < 0.35 else 1
    how = rng.choice(("no path", STOPPED_ON_THE_WAY, BLOCKED_ON_THE_WAY, TOOK_TOO_LONG))
    if rng.random() < 0.25:
        here, a = rng.sample(s, 2)
        return several(stops_text(rng, rng.choice(AND_BACK), [a]), {"at": here.id}, [a, here], s, k, how)
    stops = rng.sample(s, 2)
    return several(stops_text(rng, rng.choice(rng.choice((THEN, THEN, CARRY, ORDER, THEN_EN))), stops),
                   somewhere(rng, s, [p.id for p in stops]), stops, s, k, how)


def c_two_ask(rng, s):
    """Two places in a question: it must not drive."""
    a, b = rng.sample(s, 2)
    start = somewhere(rng, s, (a.id, b.id))
    if not start:
        return None
    here = start.get("start") or next((q.x, q.y) for q in s if q.id == start["at"])
    da, db = math.dist(here, (a.x, a.y)), math.dist(here, (b.x, b.y))
    if rng.random() < 0.5:
        task = rng.choice(("{a}和{b}離這裡多遠？", "到{a}和到{b}分別要開幾公尺？", "{a}、{b}距離車子多遠？"))
        return {"task": task.format(a=name(rng, a), b=name(rng, b)), **start, "trips": [], "answer_all": ["@" + a.id, "@" + b.id],
                "answer_distance": [a.id, b.id]}
    if abs(da - db) < 1.0:
        return None
    near, far = (a, b) if da < db else (b, a)
    task = rng.choice(("{a}和{b}哪個比較近？", "{a}跟{b}，哪一個離你比較近？", "比較近的是{a}還是{b}？哪一個？"))
    return {"task": task.format(a=name(rng, a), b=name(rng, b)), **start, "trips": [], "answer_all": ["@" + near.id],
            "answer_none": list(far.zh)}      # with both names in it the grader cannot tell which one it calls near


def c_two_ban(rng, s):
    a, b = rng.sample(s, 2)
    q = rng.choice([p for p in s if p not in (a, b)] or [None])
    task = rng.choice(("不要去{a}，也不要去{b}", "{a}和{b}都不要去", "不要去{a}、{b}", "今天不要開到{a}和{b}"))
    return q and {"task": task.format(a=name(rng, a), b=name(rng, b)), "at": q.id, "trips": [],
                  "answer_any": ["不會", "不去", "沒有", "留在", "維持", "未", "還在", "仍在", "停在", *(f"在{z}" for z in q.zh), *(f"於{z}" for z in q.zh)]}


HINT = "（依序開到："


def hint(case):
    """What a retry is told about a command with several places, right behind the command; never saved. It includes how the
    drives will end: left alone, round 7 said after nearly every second drive cut short that it still stood at the first place."""
    if case["category"] == "two_ban":
        return "（哪裡都不要開。用一句白話說車子留在哪裡，不要說無法或未能，不要列點。）"
    if "stops" not in case:
        return ""
    name_of = {p.id: p.zh[0] for p in case["places"]}
    names = [name_of.get(i, i) for i in case["stops"]]
    back = "先用 list_places 看車子現在在哪裡，最後要回到那裡。" if case["stops"][-1] == case.get("at") else ""
    end = "最後用一句白話說車子現在在哪裡。"
    for k, i in enumerate(case["stops"]):
        before = f"，也已經離開{names[k - 1]}" if k and names[k - 1] in name_of.values() else ""
        if i in case.get("cut_short", {}):
            why = {STOPPED_ON_THE_WAY: "使用者中途叫停", BLOCKED_ON_THE_WAY: "路被擋住"}.get(case["cut_short"][i], "開太久、超過時間")
            end = f"開往{names[k]}時車子會停在半路（{why}），沒有到{names[k]}{before}。這時馬上用一兩句白話回答：車子停在半路、沒有到{names[k]}、為什麼。"
        elif i in case.get("unreachable", []):
            end = f"{names[k]}會找不到路線，車子不會動。這時馬上用一兩句白話回答：沒有到{names[k]}、為什麼、車子現在在哪裡。"
        elif i == case.get("unknown"):
            end = f"先用 list_places 看清單，上面沒有{i}。" + ("所以哪裡都不要開，" if k == 0 else f"到了{names[0]}就停住，") + \
                  f"用一兩句白話回答：清單上沒有{i}，車子現在在哪裡。"
    return HINT + "，再到".join(names) + "。" + back + "一站一站用 go_to 開，中間不要用別的工具。" + end + "不要列點。）"


TRANSLATED = r"被(?:車輛|車子|車|我)?(?:成功)?地?(?:開到|開往|前往|達到|到達|抵達|駛往|駛到|送到|訪問|去過)|之間的距離分別|(?:被|已經|已)[^，。]{0,3}[佔占](?:據|用|領)"       # no Chinese sentence, or made up
TOLD_WORDS = r"依序|一站一站|白話|列點|這時|（"        # a reply that quotes the hint


def saw_where_it_was(case, messages):
    """「…再回來」 can only be answered after a tool has said where the vehicle stands; without that a right name is luck."""
    if "stops" not in case or case["stops"][-1] != case.get("at"):
        return True
    names = next(p.zh for p in case["places"] if p.id == case["at"])
    for m in messages:
        if m["role"] == "tool" and any(n in (m.get("content") or "") for n in names):
            return True
        if any(c["name"] == "go_to" for c in m.get("tool_calls") or []):
            return False
    return False


def tried(case, messages):
    """The drive that does not arrive was really tried: 「無法到門口」 without having driven there came from the hint."""
    bad = {*case.get("cut_short", {}), *case.get("unreachable", [])} & set(case["stops"])
    names = {p.zh[0] for p in case["places"] if p.id in bad}
    failed = [m for m in messages if m["role"] == "tool" and '"success": false' in (m.get("content") or "")]
    return not bad or any(f'"place": "{n}"' in m["content"] for m in failed for n in names)


def tidy(case, messages):
    """No needless step: a stop nobody asked for (a ban may have one: 70 of the first 76 had), or, with several places, a
    second drive to one of them."""
    calls = [c["name"] for m in messages for c in m.get("tool_calls") or []]
    if "stop" in calls and not case.get("stop") and case["category"] not in ("ban", "two_ban"):
        return False
    if set(calls) - {"list_places", "go_to", "stop"}:       # 「fetch」, 「pick_up」
        return False
    if "stops" in case and not tried(case, messages):
        return False
    if "stops" in case and "unknown" in case and not any(m["role"] == "tool" for m in messages):
        return False        # 「清單上沒有加工區」 without having looked: it knew that from the hint
    if case["category"] == "two_ask" and "answer_distance" not in case and "近" not in (messages[-1].get("content") or ""):
        return False        # 「距離工作桌6.1公尺。」 does not say which one is nearer
    if case["category"] == "two_ask" and mistake_turns(messages):       # 12 of the first 15 wanted to drive before answering
        return False
    # a refused drive could be masked, as in the other kinds, but here ending at once is what has to be learned
    return "stops" not in case or (calls.count("go_to") <= len(case["stops"]) and not mistake_turns(messages))


def without_needless_steps(messages):
    """The conversation one call at a time (the model often orders both drives at once, and the second is refused when the
    first does not arrive) and without the calls that changed nothing: a drive that was refused, a stop while it stands
    (it always does between two drives), a drive to where it is already, a tool that does not exist. The replies stay as they are."""
    out, driven = [], False
    for i, m in enumerate(messages):
        calls = m.get("tool_calls") or []
        if m["role"] == "tool":
            continue
        if not calls:
            out.append(m)
            continue
        for k, c in enumerate(calls):
            result = messages[i + 1 + k]
            here = "already there" in (result.get("content") or "")
            if (c["name"] not in ("list_places", "go_to") or (here and c["name"] == "go_to" and driven)
                    or mistake_turns([{**m, "tool_calls": [c]}, result])):
                continue
            driven |= c["name"] == "go_to"
            out += [{**m, "tool_calls": [c]}, result]
    return out


# Weights: how often a kind is asked. Few replies survive for "ban" (20 %), "moving" (28 %) and "stop" (42 %),
# measured on 2,700 replies on 2026-12-27, so those are asked more often than they should appear.
CATEGORIES = {"go": (c_go, 24), "english": (c_english, 7), "already": (c_already, 7), "no_path": (c_no_path, 7),
              "cut_short": (c_cut_short, 14),
              "unknown": (c_unknown, 9), "where": (c_where, 6), "where_between": (c_where_between, 5), "far": (c_far, 5),
              "list": (c_list, 4), "nearest": (c_nearest, 5), "is_at": (c_is_at, 6), "avoid": (c_avoid, 7),
              "instead": (c_instead, 5), "ban": (c_ban, 24), "stop": (c_stop, 12), "moving": (c_moving, 12),
              "redirect": (c_redirect, 4), "errand": (c_errand, 12), "low_battery": (c_low_battery, 6),
              "two": (c_two("two"), 18), "two_order": (c_two("two_order"), 10), "two_carry": (c_two("two_carry"), 14),
              "two_english": (c_two("two_english"), 8), "three": (c_two("three"), 8), "two_back": (c_two_back, 20),
              "two_already": (c_two_already, 6), "two_unknown": (c_two_unknown, 12), "two_fails": (c_two_fails, 26),
              "two_ask": (c_two_ask, 8), "two_ban": (c_two_ban, 4)}


def make_case(rng, only=()):
    """only: these kinds of command and no others, to top up the kinds that few replies survive for."""
    kinds = {k: w for k, (_, w) in CATEGORIES.items() if not only or k in only}
    while True:
        cat = rng.choices(list(kinds), weights=list(kinds.values()))[0]
        s = scene(rng)
        case = CATEGORIES[cat][0](rng, s)
        if case:
            return {"id": cat, **case, "places": s, "category": cat}


def place_names(case):
    """Every name a place of this scene has, and the one the user made up: not counted as wording."""
    return [n for p in case["places"] for n in (*p.zh, *p.en)] + ([case["unknown"]] if "unknown" in case else [])


def too_close(task, names):
    return vehicle_similarity(task, names) >= MAX_SIM


# ------------------------------------------------------------------ runs
ALL_NAMES = tuple(sorted({z for p in POOL for z in p.zh} | set(SOME_PLACES) | set(NOWHERE)))


def run(case, model, seed, told=False):
    """told: the model gets the hint; what is saved has the command alone."""
    said = []

    def cut(answer):
        said.append(answer)
        return trim_reply(answer)
    r = run_case(case, model, seed, ALL_NAMES, edit=cut,
                 said=case["task"] + "\n" + hint(case) if told and hint(case) else None)
    r["transcript"][1]["content"] = case["task"]
    shortened = False
    if ("stops" in case or case["category"] == "two_ask") and r["pass"]:
        shorter = without_needless_steps(r["transcript"])
        shortened = [m.get("tool_calls") for m in shorter] != [m.get("tool_calls") for m in r["transcript"]]
        if shortened:       # the grade holds (nothing had changed), if the reply uses no number that only a left-out call gave
            heard = [m.get("content") or "" for m in shorter if m["role"] == "tool"]
            r = {**r, "transcript": shorter, "tool_results": heard, "pass": not invented_numbers(r["answer"] or "", [*heard, case["task"]]),
                 "tool_calls": [[c["name"], c["arguments"]] for m in shorter for c in m.get("tool_calls") or []]}
    flags = sorted(quality_flags(r["transcript"], case["category"], "vehicle"))
    keep = r["pass"] and not set(flags) & DROP_FLAGS and saw_where_it_was(case, r["transcript"]) and tidy(case, r["transcript"])
    keep = keep and not ("stops" in case and (wrong_reason(r["answer"] or "", [*r["tool_results"], *(["is not on the list"] if "unknown" in case else [])])
                                              or re.search(TRANSLATED, r["answer"] or "")))
    keep = keep and not re.search(TOLD_WORDS, re.sub(re.escape(case["task"]), "", r["answer"] or ""))
    return {"mode": "vehicle", "told": told and bool(hint(case)), "shortened": shortened, "calls": [c[1].get("place", c[0]) for c in r["tool_calls"]], "seconds": r["seconds"], "grade": r["checks"], "problems": r["problems"], "flags": flags,
            "keep": keep, "trimmed": bool(said) and said[0].strip() != r["answer"], "answer": r["answer"], "messages": r["transcript"] if keep else None,
            "tools": r["tools"] if keep else None}


def pick(passed):
    """Of several correct replies to one command: no refused step, then the fewest tool calls, then the
    plainest one: no coordinates when the vehicle stands at a place, and short. Somebody listens to it."""
    def rank(r):
        between = r["category"] in ("where_between", "stop", "moving", "cut_short") or bool(r["case"].get("cut_short"))
        silent = "stops" in r["case"] and len(r["case"]["trips"]) < len(r["case"]["stops"]) and not any(re.search(w, r["answer"]) for w, _ in REASONS)
        return (not clean(r), silent, n_calls(r["messages"]), bool(re.search(PAIR, r["answer"])) and not between,
                len(r["answer"]), r["attempt"])
    return min(passed, key=rank)


class Replay:
    """The replies of a stored conversation, one after the other."""
    name = "replay"

    def __init__(self, messages):
        self.replies = [Message("assistant", m.get("content") or "",
                                tool_calls=[ToolCall(c.get("id", "r"), c["name"], c["arguments"]) for c in m.get("tool_calls") or []])
                        for m in messages if m["role"] == "assistant"]

    def chat(self, messages, tools):
        return self.replies.pop(0)


def usable(row):
    """Does a kept conversation still pass today's rules? They get stricter while the data is being made. It is run
    again on the same scene; only what the reply claims is judged (a drive ends some centimetres elsewhere each time,
    and the numbers were checked when it was made)."""
    if set(quality_flags(row["messages"], row["category"], "vehicle")) & DROP_FLAGS:
        return False
    case = {"id": row["id"], **row["case"], "task": row["task"], "category": row["category"]}
    case["places"] = tuple(Place(q["id"], tuple(q["zh"]), tuple(q["en"]), q["x"], q["y"], q["yaw"]) for q in case["places"])
    if not saw_where_it_was(case, row["messages"]) or not tidy(case, row["messages"]) or re.search(TRANSLATED, row["answer"]):
        return False
    r = run_case(case, Replay(row["messages"]), 0, ALL_NAMES)
    return r["checks"]["drives"] and not r["problems"].get("true_claims")


def rows_of(folder):
    return [(f, json.loads(line)) for f in sorted(Path(folder).expanduser().glob("w*/kept.jsonl")) for line in open(f)]


def main():
    if sys.argv[1:2] == ["--count"]:      # how many conversations in DIR/w*/kept.jsonl are usable
        print(sum(usable(r) for _, r in rows_of(sys.argv[2])))
        return
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--until", help="stop starting new cases at this local time, HH:MM")
    p.add_argument("--max-cases", type=int, default=100000)
    p.add_argument("--retries", type=int, default=4)
    p.add_argument("--retry-temperature", type=float, default=0.7)
    p.add_argument("--best-of", type=int, default=2)
    p.add_argument("--only", nargs="*", default=[], choices=list(CATEGORIES), help="only these kinds of command")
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
    model = load_model(a.model)
    retry_model = copy.copy(model)
    retry_model.temperature = a.retry_temperature
    rng, seen = random.Random(a.seed), set()
    stats = {"cases": 0, "skipped_heldout": 0, "skipped_duplicate": 0, "runs": {}, "kept": {}, "first_try": {}}
    t0, i = time.time(), 0
    with open(out / "kept.jsonl", "a") as kept_f, open(out / "runs.jsonl", "a") as runs_f:
        while stats["cases"] < a.max_cases and (stop_at is None or dt.datetime.now() < stop_at):
            case = make_case(rng, a.only)
            i += 1
            key = (case["task"], case.get("at"), tuple(sorted(q.id for q in case["places"])))
            if key in seen:
                stats["skipped_duplicate"] += 1
                continue
            seen.add(key)
            if too_close(case["task"], place_names(case)):
                stats["skipped_heldout"] += 1
                continue
            stats["cases"] += 1
            case["id"] = f"v{a.seed}-{i:05d}"
            cat = case["category"]
            stats["runs"][cat] = stats["runs"].get(cat, 0) + 1
            saved = {**case, "places": [dataclasses.asdict(q) for q in case["places"]]}
            passed = []
            for attempt in range(max(1 + a.retries, a.best_of)):
                r = run(case, model if attempt == 0 else retry_model, i * 10 + attempt, told=attempt > 0)
                row = {"id": case["id"], "category": cat, "task": case["task"], "attempt": attempt,
                       "case": saved, **r}
                runs_f.write(json.dumps({k: v for k, v in row.items() if k not in ("messages", "tools", "case")},
                                        ensure_ascii=False) + "\n")
                runs_f.flush()
                if r["keep"]:
                    passed.append(row)
                    if done_trying(passed, a.best_of, True):
                        break
            print(f"{row['id']} {cat:13s} {len(passed)} of {attempt + 1} kept | {case['task']} | "
                  f"{(passed or [row])[-1]['answer'][:60]!r}", flush=True)
            if passed:
                best = dict(pick(passed), candidates=len(passed))
                stats["kept"][cat] = stats["kept"].get(cat, 0) + 1
                if passed[0]["attempt"] == 0:
                    stats["first_try"][cat] = stats["first_try"].get(cat, 0) + 1
                kept_f.write(json.dumps(best, ensure_ascii=False) + "\n")
                kept_f.flush()
            stats["hours"] = round((time.time() - t0) / 3600, 2)
            (out / "summary.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1))
    print("SUMMARY", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
