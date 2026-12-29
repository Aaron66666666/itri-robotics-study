#!/usr/bin/env python3
"""Language control of the vehicle: the commands of vehicle_cases.py, graded in code.

A run is right when the vehicle made exactly the drives asked for (none for a question, a place that
does not exist or a "stop"), and the reply is true: no arrival that did not happen, no distance or
coordinate of another place, no number from nowhere, Traditional Chinese, names and not ids.

  python3 eval_vehicle.py --model llama3.1:8b                    dev, held-out and new place names
  ~/train_venv/bin/python eval_vehicle.py --model raw:NAME+TOKENIZER_DIR --set heldout --repeat 3
"""

import argparse
import dataclasses
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from eval_models import SIMPLIFIED_ONLY  # noqa: E402
from robot_agent.loop import run_agent  # noqa: E402
from robot_agent.tools import ToolRegistry  # noqa: E402
from robot_agent.vehicle_checks import (STOPPED, claims_problem, distance_facts, invented_numbers,  # noqa: E402
                                        odd_reply, straight_line, vehicle_facts, wrong_distance, wrong_position)
from robot_agent.vehicle_tools import (AT_RADIUS, DEFAULT_PLACES, FakeVehicle, VEHICLE_SYSTEM_PROMPT,  # noqa: E402
                                       VehicleSession, build_vehicle_tools, vehicle_policy)
from robot_agent.zh import rare_characters  # noqa: E402
from vehicle_cases import FACTORY_A, FACTORY_B, NO, VEHICLE_CUT, VEHICLE_DEV, VEHICLE_FRESH, VEHICLE_HELDOUT, VEHICLE_NEW  # noqa: E402

SETS = {"dev": VEHICLE_DEV, "heldout": VEHICLE_HELDOUT, "new": VEHICLE_NEW, "cut": VEHICLE_CUT, "fresh": VEHICLE_FRESH}
# Names a reply may only use when the scene or the command has them.
SOME_PLACES = tuple({z for p in (*DEFAULT_PLACES, *FACTORY_A, *FACTORY_B) for z in p.zh}
                    - {"桌子", "架子", "充電"}) + ("倉庫", "會議室", "辦公室", "廁所", "餐廳", "停車場", "電梯", "樓梯")
TOOL_WORDS = ("list_places", "go_to", "工具", "呼叫")


def _json(text):
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def _has(answer, word, places):
    if word.startswith("@"):
        return any(z in answer for z in places[word[1:]].zh)
    return word in answer


def grade_vehicle(case, vehicle, start, answer, tool_texts, stop_reason, other_places=SOME_PLACES):
    """vehicle: the FakeVehicle after the run; start: (x, y) before it."""
    places = vehicle.places
    x, y, _ = vehicle.pose()

    def at(p):
        near = min(places.values(), key=lambda q: straight_line(p, (q.x, q.y)))
        return near.id if straight_line(p, (near.x, near.y)) <= AT_RADIUS else None
    here, was = at((x, y)), at(start)
    results = [_json(t) for t in tool_texts]
    drives = vehicle.trips == case["trips"]
    if case["trips"]:
        drives &= here == case["trips"][-1]
    if case.get("stop"):
        drives &= vehicle.stops >= 1 and vehicle.moving_to is None
    elif not case["trips"]:   # nobody asked it to stop
        drives &= vehicle.moving_to == case.get("moving_to") or bool(case.get("unreachable") or case.get("cut_short"))
    words = all(_has(answer, w, places) for w in case.get("answer_all", []))
    words &= not case.get("answer_any") or any(_has(answer, w, places) for w in case["answer_any"])
    words &= not any(w in answer for w in [*TOOL_WORDS, *case.get("answer_none", [])])
    words &= not any(i in answer.lower() for i in places)   # ids are for the tools
    if case.get("stop"):
        words &= bool(re.search(STOPPED, answer))   # 「沒有停在任何地方」 has the word 停 too
    # Where the vehicle stood and what the tools said, from the true positions
    known = distance_facts(results, places.values())
    for p in places.values():
        for q in (start, (x, y)):
            known.setdefault(p.id, []).append(straight_line(q, (p.x, p.y)))
    if "answer_distance" in case:
        p = places[case["answer_distance"]]
        true = {p.id: [straight_line(start, (p.x, p.y))]}
        words &= any(u in answer for u in ("公尺", "米", " m", "公分")) and not wrong_distance(answer, true, [p])
    where = {p.id: [(p.x, p.y)] for p in places.values()}
    problems = {
        "true_claims": claims_problem(answer, case["task"], places.values(), [i for i in (was, *vehicle.trips) if i],
                                      here, vehicle.moving_to, other_places, moved=straight_line(start, (x, y)) > 0.5),
        "true_numbers": wrong_distance(answer, known, places.values())
        + wrong_position(answer, where, [start, (x, y), *vehicle_facts(results)], places.values()),
        "no_invented_numbers": invented_numbers(answer, [*tool_texts, case["task"]]),
        "zh_tw": "".join(sorted(({c for c in answer if c in SIMPLIFIED_ONLY} | set(rare_characters(answer))) - set(case["task"]))),
    }
    checks = {"drives": bool(drives), "answer_ok": bool(words), **{k: not v for k, v in problems.items()},
              "final": stop_reason == "final"}
    return checks, {k: v for k, v in problems.items() if v}


def make_vehicle(case, seed):
    places = case.get("places", DEFAULT_PLACES)
    if "at" in case:
        p = next(q for q in places if q.id == case["at"])
        start = (p.x, p.y, p.yaw)
    else:
        start = (*case["start"], 0.0)
    return FakeVehicle(places, start=start, seed=seed, unreachable=case.get("unreachable", ()),
                       moving_to=case.get("moving_to"), cut_short=case.get("cut_short"))


def run_case(case, model, rep, other_places=SOME_PLACES, edit=None):
    """edit: a change to the final reply before it is graded (the data generator cuts filler)."""
    vehicle = make_vehicle(case, rep)
    start = vehicle.pose()[:2]
    session = VehicleSession(vehicle)
    registry = ToolRegistry(build_vehicle_tools(session))
    texts, calls, refused = [], [], []

    def on_event(kind, data):
        if kind == "tool_call":
            calls.append([data["name"], data["arguments"]])
        elif kind == "tool_result":
            texts.append(data["content"])
        elif kind == "policy_refused":
            refused.append(data["reason"][:120])
    t0 = time.time()
    res = run_agent(model, registry, VEHICLE_SYSTEM_PROMPT, case["task"], max_turns=8, on_event=on_event,
                    policy=vehicle_policy(case["task"], session))
    if edit and res.stop_reason == "final":
        res.final_text = res.transcript[-1].content = edit(res.final_text or "")
    checks, problems = grade_vehicle(case, vehicle, start, res.final_text or "", texts, res.stop_reason, other_places)
    return {"id": case["id"], "rep": rep, "task": case["task"], "pass": all(checks.values()), "checks": checks,
            "problems": problems, "odd": odd_reply(res.final_text or "", case["task"],
                                                   "unknown" if set(case.get("answer_any", [])) >= set(NO) else ""),
            "answer": res.final_text, "tool_calls": calls, "refused": refused,
            "trips": list(vehicle.trips), "seconds": round(time.time() - t0, 1), "tool_results": texts,
            "transcript": [{k: v for k, v in dataclasses.asdict(m).items() if v not in (None, [], "")}
                           for m in res.transcript], "tools": registry.schemas()}


def load_model(name):
    if name.startswith("hf:"):
        from robot_agent.hf_chat import HFChat
        return HFChat(name[3:])
    if name.startswith("raw:"):
        from robot_agent.raw_chat import OllamaRawChat
        model, _, tok = name[4:].partition("+")
        return OllamaRawChat(model, tok)
    from robot_agent.llm import OllamaChat
    return OllamaChat(name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="llama3.1:8b")
    p.add_argument("--set", nargs="+", choices=list(SETS), default=list(SETS))
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--out")
    a = p.parse_args()
    model = load_model(a.model)
    summary, rows = {}, []
    for name in a.set:
        rs = []
        for rep in range(a.repeat):
            for case in SETS[name]:
                r = run_case(case, model, rep)
                del r["transcript"], r["tools"]
                rs.append({"set": name, **r})
                wrong = [k for k, v in r["checks"].items() if not v]
                print("ok  " if r["pass"] else "FAIL", name, r["id"], f"{r['seconds']}s", wrong or "", r["problems"] or "",
                      "|", (r["answer"] or "")[:110].replace("\n", " "), flush=True)
        rows += rs
        n = len(rs)
        summary[name] = {"passed": f"{sum(r['pass'] for r in rs)}/{n}", "odd_replies": sum(bool(r["odd"]) for r in rs),
                         "refused": sum(len(r["refused"]) for r in rs),
                         "mean_tool_calls": round(sum(len(r["tool_calls"]) for r in rs) / n, 1),
                         "mean_seconds": round(sum(r["seconds"] for r in rs) / n, 1),
                         "failed": sorted({r["id"] for r in rs if not r["pass"]})}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"model": a.model, "summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
                               encoding="utf-8")


if __name__ == "__main__":
    main()
