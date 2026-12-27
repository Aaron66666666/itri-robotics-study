#!/usr/bin/env python3
"""Training data for the vehicle commands (docs/plan_vehicle.md, stage 1), with no Claude output in it.

Like gen_train_data.py for the arm: commands come from templates with the right result worked out by
code, a local model runs each one on the FakeVehicle and writes every reply itself (needless closing
sentences such as 「請問你要做什麼下一步？」 are cut, nothing is reworded), and only runs that
pass the evaluation's grader (eval_vehicle.grade_vehicle) and the habit rules (vehicle_checks) are kept.
The scene changes every time (3 to 8 places, names, positions, order), because the model must learn to
look places up, not to remember four of them. The place names of the VEHICLE_NEW set never occur here,
and commands like a held-out one (0.8 or more, place names not counted) are not run.

  ~/train_venv/bin/python tools/gen_vehicle_data.py --out ~/agent_train_data/v1/w1 --seed 1 \
      --model raw:agent-sft-7b-r5+$HOME/models/agent-sft-7b-r5-merged --until 23:00
Writes OUT/kept.jsonl, OUT/runs.jsonl and OUT/summary.json (same shape as gen_train_data.py).
"""

import argparse
import copy
import dataclasses
import datetime as dt
import json
import math
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "train"))
sys.path.insert(0, str(HERE / "tools"))
from data_quality import DROP_FLAGS, quality_flags  # noqa: E402
from eval_vehicle import SOME_PLACES, load_model, run_case  # noqa: E402
from gen_train_data import done_trying, pick_best  # noqa: E402
from heldout_sim import MAX_SIM, vehicle_similarity  # noqa: E402
from robot_agent.vehicle_checks import trim_reply  # noqa: E402
from robot_agent.vehicle_tools import DEFAULT_PLACES, Place  # noqa: E402
from vehicle_cases import ALREADY, FAILED, NO, STOPPED  # noqa: E402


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


CATEGORIES = {"go": (c_go, 30), "english": (c_english, 7), "already": (c_already, 8), "no_path": (c_no_path, 8),
              "unknown": (c_unknown, 10), "where": (c_where, 6), "where_between": (c_where_between, 4), "far": (c_far, 8),
              "list": (c_list, 5), "nearest": (c_nearest, 5), "is_at": (c_is_at, 6), "avoid": (c_avoid, 6),
              "instead": (c_instead, 6), "ban": (c_ban, 3), "stop": (c_stop, 6), "moving": (c_moving, 4),
              "redirect": (c_redirect, 4)}


def make_case(rng):
    while True:
        cat = rng.choices(list(CATEGORIES), weights=[w for _, w in CATEGORIES.values()])[0]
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


def run(case, model, seed):
    said = []

    def cut(answer):
        said.append(answer)
        return trim_reply(answer)
    r = run_case(case, model, seed, ALL_NAMES, edit=cut)
    flags = sorted(quality_flags(r["transcript"], case["category"], "vehicle"))
    keep = r["pass"] and not set(flags) & DROP_FLAGS
    return {"mode": "vehicle", "seconds": r["seconds"], "grade": r["checks"], "problems": r["problems"], "flags": flags,
            "keep": keep, "trimmed": bool(said) and said[0].strip() != r["answer"], "answer": r["answer"], "messages": r["transcript"] if keep else None,
            "tools": r["tools"] if keep else None}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--until", help="stop starting new cases at this local time, HH:MM")
    p.add_argument("--max-cases", type=int, default=100000)
    p.add_argument("--retries", type=int, default=4)
    p.add_argument("--retry-temperature", type=float, default=0.7)
    p.add_argument("--best-of", type=int, default=2)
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
            case = make_case(rng)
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
                r = run(case, model if attempt == 0 else retry_model, i * 10 + attempt)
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
                best = dict(pick_best(passed), candidates=len(passed))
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
