"""Quality flags for kept conversations (2026-12-03).

A conversation can pass the grader and still teach bad habits: calls the safety policy refused,
moves the Predictor said were not needed, or guessing which object a place phrase means.
Fine-tuning on those teaches the model to make the same mistakes, so they are left out.
"""
import json

# Errors that tell the agent a fact it could only learn by trying (not a mistake): from the arm
# tools (arm_tools.py) and the policies' "not on the table" answer.
INFORMATIVE = ("there is no ", " is not on the table", "out of the arm's reach", " is occupied by ",
               "no longer sees")
MOVES = ("pick_and_place", "move_object")


def _error(content: str) -> str | None:
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    return data.get("error") if isinstance(data, dict) else None


def quality_flags(messages: list[dict], category: str, mode: str) -> set[str]:
    """Return the reasons this conversation should not be trained on (empty set = clean)."""
    flags, told_already = set(), False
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
