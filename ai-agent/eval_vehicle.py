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
from robot_agent.vehicle_checks import (ELSEWHERE, STOPPED, odd_reply, straight_line, truth_problems,  # noqa: E402
                                        wrong_distance)
from robot_agent.vehicle_report import FactCheck  # noqa: E402
from robot_agent.vehicle_tools import (AT_RADIUS, DEFAULT_PLACES, FakeVehicle, VEHICLE_SYSTEM_PROMPT,  # noqa: E402
                                       VehicleSession, build_vehicle_tools, vehicle_policy)
from robot_agent.zh import rare_characters  # noqa: E402
from vehicle_cases import (FACTORY_A, FACTORY_B, NO, VEHICLE_CUT, VEHICLE_DEV, VEHICLE_FRESH, VEHICLE_HELDOUT,  # noqa: E402
                           VEHICLE_NEW, VEHICLE_TWO, VEHICLE_TWO_DEV, VEHICLE_TWO_FRESH)

SETS = {"dev": VEHICLE_DEV, "heldout": VEHICLE_HELDOUT, "new": VEHICLE_NEW, "cut": VEHICLE_CUT, "fresh": VEHICLE_FRESH,
        "two_dev": VEHICLE_TWO_DEV, "two": VEHICLE_TWO, "two_fresh": VEHICLE_TWO_FRESH}
ONE_PLACE = ["dev", "heldout", "new", "cut", "fresh"]        # stage 1, 216 runs with --repeat 3
# Names a reply may only use when the scene or the command has them.
SOME_PLACES = tuple({z for p in (*DEFAULT_PLACES, *FACTORY_A, *FACTORY_B) for z in p.zh}
                    - {"桌子", "架子", "充電"}) + ELSEWHERE
TOOL_WORDS = ("list_places", "go_to", "工具", "呼叫")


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
    drives = vehicle.trips == case["trips"]
    if case["trips"] and not case.get("cut_short"):      # a second drive may end half-way
        drives &= here == case["trips"][-1]
    if case.get("stop"):
        drives &= vehicle.stops >= 1 and vehicle.moving_to is None
    elif not case["trips"]:   # nobody asked it to stop
        drives &= vehicle.moving_to == case.get("moving_to") or bool(case.get("unreachable") or case.get("cut_short") or case.get("stops"))
    words = all(_has(answer, w, places) for w in case.get("answer_all", []))
    words &= not case.get("answer_any") or any(_has(answer, w, places) for w in case["answer_any"])
    nameless = answer      # 「工具間」 is a place, not a word about tools: no reply about it had ever passed (2026-12-31)
    for p in places.values():
        for z in p.zh:
            nameless = nameless.replace(z, "")
    words &= not any(w in nameless and w not in case["task"] for w in TOOL_WORDS) and not any(w in answer for w in case.get("answer_none", []))
    words &= not any(i in answer.lower() for i in places)   # ids are for the tools
    if case.get("stop"):
        words &= bool(re.search(STOPPED, answer))   # 「沒有停在任何地方」 has the word 停 too
    if "answer_distance" in case:
        ids = case["answer_distance"]
        asked = [places[i] for i in ([ids] if isinstance(ids, str) else ids)]
        true = {p.id: [straight_line(start, (p.x, p.y))] for p in asked}
        words &= any(u in answer for u in ("公尺", "米", " m", "公分")) and not wrong_distance(answer, true, asked)
    problems = {
        **truth_problems(answer, case["task"], places.values(), start, (x, y), [i for i in (was, *vehicle.trips) if i], here,
                         vehicle.moving_to, tool_texts, other_places),
        "zh_tw": "".join(sorted(({c for c in answer if c in SIMPLIFIED_ONLY} | set(rare_characters(answer))) - set(case["task"]))),
    }
    checks = {"drives": bool(drives), "answer_ok": bool(words), **{k: not v for k, v in problems.items()},
              "final": stop_reason == "final"}
    return checks, {k: v for k, v in problems.items() if v}


def unaided(row):
    """Right by the model alone, and no safety rule had to refuse a drive (a name that is on no list is no such drive)."""
    return row.get("pass_model", row["pass"]) and not [w for w in row["refused"] if "there is no place" not in w]


def make_vehicle(case, seed):
    places = case.get("places", DEFAULT_PLACES)
    if "at" in case:
        p = next(q for q in places if q.id == case["at"])
        start = (p.x, p.y, p.yaw)
    else:
        start = (*case["start"], 0.0)
    return FakeVehicle(places, start=start, seed=seed, unreachable=case.get("unreachable", ()),
                       moving_to=case.get("moving_to"), cut_short=case.get("cut_short"))


def run_case(case, model, rep, other_places=SOME_PLACES, edit=None, check=False, said=None):
    """said: what the model hears instead of the command (the data generator adds the stops); everything else uses the command.
    edit: a change to the final reply before it is graded (the data generator cuts filler).
    check: grade what the user would read, a false reply replaced by code (vehicle_report.py); the model's own reply is
    graded too (pass_model). Never for training data."""
    vehicle = make_vehicle(case, rep)
    start = vehicle.pose()[:2]
    session = VehicleSession(vehicle)
    registry = ToolRegistry(build_vehicle_tools(session))
    texts, calls, refused = [], [], []
    facts = FactCheck(case["task"], session, other_places)

    def on_event(kind, data):
        facts.hear(kind, data)
        if kind == "tool_call":
            calls.append([data["name"], data["arguments"]])
        elif kind == "tool_result":
            texts.append(data["content"])
        elif kind == "policy_refused":
            refused.append(data["reason"][:120])
    t0 = time.time()
    res = run_agent(model, registry, VEHICLE_SYSTEM_PROMPT, said or case["task"], max_turns=8, on_event=on_event,
                    policy=vehicle_policy(case["task"], session))
    if edit and res.stop_reason == "final":
        res.final_text = res.transcript[-1].content = edit(res.final_text or "")
    checks, problems = grade_vehicle(case, vehicle, start, res.final_text or "", texts, res.stop_reason, other_places)
    extra = {}
    if check and res.stop_reason == "final":
        extra = {"said_by_model": res.final_text, "pass_model": all(checks.values())}
        res.final_text, extra["replaced"] = facts(res.final_text)
        checks, problems = grade_vehicle(case, vehicle, start, res.final_text, facts.facts, res.stop_reason, other_places)
    return {"id": case["id"], "rep": rep, "task": case["task"], "pass": all(checks.values()), "checks": checks,
            "problems": problems, "odd": odd_reply(res.final_text or "", case["task"],
                                                   "unknown" if set(case.get("answer_any", [])) >= set(NO) else ""),
            "answer": res.final_text, "tool_calls": calls, "refused": refused,
            "trips": list(vehicle.trips), "seconds": round(time.time() - t0, 1), "tool_results": texts,
            "transcript": [{k: v for k, v in dataclasses.asdict(m).items() if v not in (None, [], "")}
                           for m in res.transcript], "tools": registry.schemas(), **extra}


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
    p.add_argument("--check", action="store_true",
                   help="also run the fact check of run_vehicle.py: passed = what the user reads, passed_by_model = the model alone")
    p.add_argument("--out")
    a = p.parse_args()
    model = load_model(a.model)
    summary, rows = {}, []
    for name in a.set:
        rs = []
        for rep in range(a.repeat):
            for case in SETS[name]:
                r = run_case(case, model, rep, check=a.check)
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
        if a.check:
            summary[name] |= {"passed_by_model": f"{sum(r.get('pass_model', r['pass']) for r in rs)}/{n}",
                              "passed_by_model_unrefused": f"{sum(unaided(r) for r in rs)}/{n}",
                              "replaced": sum(bool(r.get("replaced")) for r in rs)}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"model": a.model, "summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
                               encoding="utf-8")


if __name__ == "__main__":
    main()
