#!/usr/bin/env python3
"""Check the shape of set 5 (heldout5_cases.py, written by the user, 2026-12-15) without
showing its words: every message names a case only by its number in the list and the field
that is wrong, so the checks can be run by someone who must not read the set.

  python3 check_set5.py        -> "set 5: 15 cases, no problems" or one line per problem
Fields are those eval_team.py reads; see docs/set5_guide.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from robot_agent.arm_tools import AREAS  # noqa: E402

OBJECTS = ("cup", "bottle")
WORD_LISTS = {f"{k}{m}" for k in ("answer_all", "answer_any", "answer_none") for m in ("", "_single", "_team")}
EXPECTS = {"expect", "expect_single", "expect_team"}
FIELDS = {"id", "task", "setup", "one_in", "answer_coords"} | WORD_LISTS | EXPECTS


def _place_ok(p):
    return (isinstance(p, (tuple, list)) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)
            and all(0.0 <= v <= 1.0 for v in p))


def _expect_ok(e):
    if not isinstance(e, dict):
        return False
    for obj, want in e.items():
        area = want[4:] if isinstance(want, str) and want.startswith("not:") else want
        if obj not in OBJECTS or not (want == "same" or area in AREAS):
            return False
    return True


def problems(cases):
    out, seen = [], set()
    if not isinstance(cases, list):
        return ["HELDOUT5 is not a list"]
    for i, c in enumerate(cases, 1):
        def bad(what):
            out.append(f"case {i}: {what}")
        if not isinstance(c, dict):
            bad("not a {...} entry")
            continue
        if not isinstance(c.get("id"), str) or not c["id"]:
            bad("id is missing")
        elif c["id"] in seen:
            bad("id is used by an earlier case")
        else:
            seen.add(c["id"])
        if not isinstance(c.get("task"), str) or not c["task"].strip():
            bad("task (the command) is missing")
        setup = c.get("setup")
        if not isinstance(setup, dict) or set(setup) != set(OBJECTS):
            bad("setup must give a place for both cup and bottle")
        elif not all(_place_ok(p) for p in setup.values()):
            bad("a setup place is not (x, y) on the table (numbers from 0 to 1)")
        if "expect" not in c:
            bad("expect is missing (use {} when nothing should move)")
        for k in EXPECTS & set(c):
            if not _expect_ok(c[k]):
                bad(f"{k} names an unknown object or area")
        for k in WORD_LISTS & set(c):
            if not isinstance(c[k], list) or not c[k] or not all(isinstance(w, str) and w for w in c[k]):
                bad(f"{k} must be a list of words, like [\"杯\"]")
        if "one_in" in c:
            o = c["one_in"]
            if not (isinstance(o, (tuple, list)) and len(o) == 2 and o[0] in AREAS and isinstance(o[1], list)
                    and o[1] and all(x in OBJECTS for x in o[1])):
                bad("one_in must be (area, [objects])")
        if "answer_coords" in c and c["answer_coords"] not in OBJECTS:
            bad("answer_coords must be \"cup\" or \"bottle\"")
        unknown = set(c) - FIELDS
        if unknown:
            bad(f"{len(unknown)} unknown field(s)")
    return out


def main():
    try:
        from heldout5_cases import HELDOUT5
    except ImportError as e:
        sys.exit(f"cannot load HELDOUT5 from heldout5_cases.py ({type(e).__name__})")
    except Exception as e:   # a syntax error: say where, not what the line says
        line = getattr(e, "lineno", None)
        sys.exit(f"heldout5_cases.py does not run: {type(e).__name__}" + (f" at line {line}" if line else ""))
    found = problems(HELDOUT5)
    n = len(HELDOUT5) if isinstance(HELDOUT5, list) else 0
    note = "" if 12 <= n <= 20 else " (the plan asks for 12-20)"
    print(f"set 5: {n} cases{note}, " + (f"{len(found)} problem(s)" if found else "no problems"))
    for p in found:
        print("  " + p)
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
