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
DROP_FLAGS = {"blind_guess", "false_absent", "false_moved", "invented_object", "place_ignored", "invented_number"}
# Things that are never on the table (the camera knows a cup and a bottle), with English names.
# Naming one the user did not mention is an invention: 「桌上的物品有：杯子、書本、筆」 (2026-12-06).
THINGS = {"書本": ("book",), "書": ("book",), "筆記本": ("notebook",), "鉛筆": ("pencil",), "筆": ("pen",),
          "紙盒": ("box",), "盒子": ("box",), "紙": ("paper",), "手機": ("phone",), "蘋果": ("apple",),
          "香蕉": ("banana",), "盤子": ("plate",), "鑰匙": ("key",), "遙控器": ("remote",), "剪刀": ("scissors",),
          "碗": ("bowl",), "玩具": ("toy",), "電腦": ("computer", "laptop"), "滑鼠": ("mouse",),
          "鍵盤": ("keyboard",)}
# The places of the noarea commands (tools/gen_train_data.py NOAREA) and the words that name them.
NOAREA_WORDS = {"地板上": ("地板", "地上", "地面"), "地上": ("地上", "地面", "地板"), "冰箱裡": ("冰箱",),
                "抽屜裡": ("抽屜",), "門口": ("門口",), "架子上": ("架子",), "椅子上": ("椅子",),
                "箱子裡": ("箱子",), "櫃子裡": ("櫃子",), "床上": ("床",), "盒子裡": ("盒子",), "書架上": ("書架",)}
ZH = {"cup": ("杯子", "馬克杯"), "bottle": ("瓶子",)}
# 「瓶子被移到右邊」「杯子已經放到左邊」「瓶子移到了中間」: a reply saying an object was moved.
# A quoted request (「你要求把杯子放到中間」) has none of 被/已/成功/了, so it does not count.
_VERB = r"(?:移動|移|放|搬|擺|挪|送)"
CLAIM = rf"(?:(?:已經|已)?被|已經成功|已經|已|成功地?){_VERB}(?:到|至)|{_VERB}到了"


def _error(content: str) -> str | None:
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    return data.get("error") if isinstance(data, dict) else None


def _moved(messages: list[dict]) -> set[str]:
    """Objects really moved: a move call that succeeded, a clearing move the Supervisor did in code
    (its note to the Commander), or an earlier move the policy mentions ("already put into")."""
    out, calls = set(), []
    for m in messages:
        content = m.get("content") or ""
        if m["role"] == "assistant":
            calls += [(c["name"], c["arguments"].get("object")) for c in m.get("tool_calls") or []]
        elif m["role"] == "user" and "Supervisor" in content:
            out |= set(re.findall(r"\b(cup|bottle) ->", content))
        elif m["role"] == "tool":
            name, obj = calls.pop(0) if calls else (None, None)
            out |= set(re.findall(r"the (cup|bottle) was already put into", content))
            try:
                data = json.loads(content)
            except (TypeError, ValueError):
                continue
            if name in MOVES and isinstance(data, dict) and data.get("success") \
                    and "not moved" not in str(data.get("note", "")):
                out.add(data.get("object") or obj)
    return out


def _invented_number(final: str, messages: list[dict]) -> bool:
    """A number in the reply that no tool gave (nor the user): 「瓶子 (x: 10, y: 20)」 (2026-12-06).
    Rounding is fine, so is a probability as a percentage; 0-9 are counts and list markers."""
    texts = [m.get("content") or "" for m in messages[:-1] if m["role"] in ("tool", "user")]
    known = [float(x) for t in texts for x in re.findall(r"\d+(?:\.\d+)?", t)]
    for n in re.findall(r"\d+(?:\.\d+)?", final):
        v, dec = float(n), len(n.partition(".")[2])
        if not dec and v <= 9:
            continue
        tol = 0.5 * 10 ** -dec + 1e-9
        if not any(abs(v - k) <= tol or abs(v - 100 * k) <= tol for k in known):
            return True
    return False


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
    task = next((m.get("content") or "" for m in messages if m["role"] == "user"), "")
    for word, english in THINGS.items():
        if word in final and word not in task and not any(e in task.lower() for e in english):
            flags.add("invented_object")
    if category == "noarea":
        place = next((p for p in NOAREA_WORDS if p in task), None)
        if place and not any(w in final for w in NOAREA_WORDS[place]):
            flags.add("place_ignored")   # 「杯子放在盒子裡」 answered 「杯子不能移到右邊，因為它現在在左邊」
    if _invented_number(final, messages):
        flags.add("invented_number")
    moved = _moved(messages)
    for o in set(on_table) - moved:
        # round-5 generation (2026-12-06): 「瓶子被移到右邊」 after both bottle moves were refused
        for z in ZH.get(o, ()):
            for hit in re.finditer(re.escape(z) + f"(?:{CLAIM})", final):
                if not re.search(r"(要求|希望|想要|請|讓)[^。，,\n]{0,6}$", final[:hit.start()]):   # a quoted request
                    flags.add("false_moved")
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
