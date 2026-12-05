"""Quality flags for kept conversations (2026-12-03).

A conversation can pass the grader and still teach bad habits: calls the safety policy refused,
moves the Predictor said were not needed, or guessing which object a place phrase means.
Fine-tuning on those teaches the model to make the same mistakes, so they are left out.
"""
import json
import re

# Errors that tell the agent a fact it could only learn by trying (not a mistake): from the arm
# tools (arm_tools.py) and the policies' "not on the table" answer.
INFORMATIVE = ("there is no ", " is not on the table", "out of the arm's reach", " is occupied by ",
               "no longer sees")
# The swap hint ("(a swap)") was a fact here from 2026-12-04; round 4 then learned to try the
# direct move first. The command and a look at the table tell it is a swap, so parking first
# is the right step and the hint marks a mistake (2026-12-05).
MOVES = ("pick_and_place", "move_object")
# Flags that make a whole conversation unusable. The others (policy_error, redundant_move)
# only mark steps, which round 3 keeps with no loss on them (mistake_turns).
DROP_FLAGS = {"blind_guess", "false_absent"}
ZH = {"cup": ("杯子", "馬克杯"), "bottle": ("瓶子",)}


def _error(content: str) -> str | None:
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    return data.get("error") if isinstance(data, dict) else None


def quality_flags(messages: list[dict], category: str, mode: str, on_table=()) -> set[str]:
    """Return the reasons this conversation should not be trained on (empty set = clean).
    on_table: objects the case put on the table (to catch 「瓶子不在桌子上」 when it is)."""
    flags, told_already = set(), False
    final = messages[-1].get("content") or "" if messages and messages[-1]["role"] == "assistant" else ""
    for o in on_table:
        for z in ZH.get(o, ()):
            if re.search(re.escape(z) + r"[^。，,\n]{0,4}(不在桌|沒有在桌|不在檯)", final) or \
               re.search(r"(桌上|桌子上|桌面上)(並)?沒有" + re.escape(z), final):
                flags.add("false_absent")
    for m in messages:
        if m["role"] != "tool":
            continue
        content = m.get("content") or ""
        err = _error(content)
        if err and not any(s in err for s in INFORMATIVE):
            flags.add("policy_error")
        if '"not_moved": true' in content and told_already:
            flags.add("redundant_move")   # moved although the Predictor had said it was not needed
        if '"already_there"' in content and '"not_moved"' not in content:
            told_already = True
    if category == "placeref" and mode == "single":
        for m in messages:
            names = [c["name"] for c in m.get("tool_calls") or []]
            if m["role"] == "assistant" and names:
                if names[0] in MOVES:
                    flags.add("blind_guess")   # which object is "on the right" can't be known without a look
                break
    return flags


def mistake_turns(messages: list[dict]) -> set[int]:
    """Indices of the assistant messages whose calls were refused (not just told a fact)
    or moved something the Predictor had said needs no move. Round 3 keeps these
    conversations but puts no loss on these steps, so the model learns the recovery
    after a refusal without learning the mistake (dropping them cost round 2 the
    "keep" and swap examples, 2026-12-03)."""
    out, told_already, last = set(), False, None
    for i, m in enumerate(messages):
        if m["role"] == "assistant":
            last = i
            continue
        if m["role"] != "tool" or last is None:
            continue
        content = m.get("content") or ""
        err = _error(content)
        if (err and not any(s in err for s in INFORMATIVE)) or ('"not_moved": true' in content and told_already):
            out.add(last)
        if '"already_there"' in content and '"not_moved"' not in content:
            told_already = True
    return out
