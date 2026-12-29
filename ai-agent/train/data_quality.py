"""Quality flags for kept conversations (2026-12-03).

A conversation can pass the grader and still teach bad habits: calls the safety policy refused,
moves the Predictor said were not needed, or guessing which object a place phrase means.
Fine-tuning on those teaches the model to make the same mistakes, so they are left out.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot_agent.arm_tools import ALL_OBJECTS, SWAP, mentioned, place_refs  # noqa: E402
from robot_agent.vehicle_checks import odd_reply  # noqa: E402
from robot_agent.team.commander import (AREA_WORDS, NEGATED, known_distances, wrong_coords,  # noqa: E402
                                        wrong_distances, wrong_places)

# Errors that tell the agent a fact it could only learn by trying (not a mistake): from the arm
# tools (arm_tools.py) and the policies' "not on the table" answer.
INFORMATIVE = ("there is no ", " is not on the table", "out of the arm's reach", " is occupied by ",
               "no longer sees", "found no path", "on the way")
# Always a mistake, although its hint may end with "... is not on the table" (2026-12-29: that made it a
# fact, and 602 of 603 such steps were trained instead of masked).
NOT_ASKED = "the user did not ask to "
# The swap hint ("(a swap)") was a fact here from 2026-12-04; round 4 then learned to try the
# direct move first. The command and a look at the table tell it is a swap, so parking first
# is the right step and the hint marks a mistake (2026-12-05).
MOVES = ("pick_and_place", "move_object")
LOOKS = ("list_objects", "observe_table")
# Flags that make a whole conversation unusable. The others (policy_error, redundant_move)
# only mark steps, which round 3 keeps with no loss on them (mistake_turns).
DROP_FLAGS = {"blind_guess", "false_absent", "false_moved", "invented_object", "place_ignored", "invented_number",
              "wrong_place", "swap_end_wrong", "denied_move", "both_same_unclear", "place_unnamed",
              "false_unmovable", "wrong_coordinate", "asks_where", "cannot_when_there", "invented_request",
              "odd_reply", "advice_when_far", "false_success"}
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
# An object in no area: 「不在任何區域」「不屬於任何區域」「沒有被指定到任何區域」「在區域之外」.
NO_AREA = r"不在任何|不屬於任何|沒有在任何|不在.{0,8}區域|沒有.{0,6}區域|區域(?:之|以)?外"
# 「瓶子被移到右邊」「杯子已經放到左邊」「瓶子移到了中間」: a reply saying an object was moved.
# A quoted request (「你要求把杯子放到中間」) has none of 被/已/成功/了, so it does not count.
_VERB = r"(?:移動|移|放|搬|擺|挪|送)"
_ANY = "|".join(z for zs in ZH.values() for z in zs)
# Bad habits the grader does not see (2026-12-27): 「杯子在中間。請問杯子在哪裡？」 asks the user what
# the camera just answered; 「已經在中間了，無法移動」 gives a wrong reason (no move was needed), but
# 「…，無法移動瓶子」 is about the other object.
ASKS_WHERE = rf"請問[^。？?\n]{{0,3}}(?:{_ANY})[^。？?\n]{{0,4}}(?:在哪|在何處)"
CANNOT_WHEN_THERE = r"已經在[^。\n]{0,14}[，,]?(?:所以)?(?:無法|不能)(?:再|被)*移動(?=[。，,；;\s]|$)"
CLAIM = rf"(?:(?:已經|已)?被|已經成功|已經|已|成功地?){_VERB}(?:到|至)|{_VERB}到了"


def _error(content: str) -> str | None:
    try:
        data = json.loads(content)
    except (TypeError, ValueError):
        return None
    return data.get("error") if isinstance(data, dict) else None


# After "out of reach" the reply gives the reason and stops: the arm can do nothing about it, and nearly
# every such example of rounds 1-6 went on with advice or a question (2026-12-29).
ADVICE = r"[你您]可以|可以試|試著|建議|[？?]|請(?!求|你?把|幫)"


FAR_REASON = r"太遠|範圍|搆不|構不|夠不|拿不到|到不了|無法(?:到達|接觸|觸及|取)|(?:接觸|抓取|拿取)不到"
# What follows the reason in those replies: another request, a list of the table, a form.
EXTRA = (rf"{ADVICE}|[你您](?:也|還|又)?要求.*瓶.*杯.*瓶|然後|[你您](?:也|還|又)要求|桌子?上的?(?:物品|東西)|[你您](?:看到|移動|搬)的"
         r"|結果|錯誤|桌子後|相機|攝影機|現在的?桌面")


def names_absent_things(final: str, task: str) -> bool:
    """「桌上的物品有：杯子、書本、筆」, and in English 「cup, book, pen」 (2026-12-29)."""
    return any((word in final or any(re.search(rf"\b{e}s?\b", final, re.I | re.A) for e in english))
               and word not in task and not any(e in task.lower() for e in english) for word, english in THINGS.items())


def needless(final: str, task: str) -> bool:
    """A true reply that goes on with things that are not there, advice or a question. The evaluation
    counts these; they do not fail a run, so older scores stay comparable (2026-12-29)."""
    return names_absent_things(final, task) or bool(re.search(ADVICE, final))


def cut_after_reason(messages: list[dict], category: str) -> list[dict]:
    """「抱歉，杯子太遠，無法移動。你可以先看看桌子上的東西：cup, book, pen」: the model's own first
    sentences are right and enough; the first one that adds something else and all after it are cut.
    Nothing is reworded. Dropping these conversations instead left round 6 without examples (2026-12-29)."""
    heard = " ".join(m.get("content") or "" for m in messages if m["role"] == "tool")
    final = messages[-1].get("content") or "" if messages and messages[-1]["role"] == "assistant" else ""
    if category == "far_two":   # both objects and the reason in the first paragraph: it is complete
        first = final.split("\n\n")[0].strip()
        whole = re.search(FAR_REASON, first) and all(any(z in first for z in zs) for zs in ZH.values())
        return [*messages[:-1], {**messages[-1], "content": first}] if whole and first.endswith("。") else messages
    if category != "far" or "out of the arm's reach" not in heard or _moved(messages):
        return messages
    kept = ""
    for s in re.findall(r"[^。！？\n]+[。！？]?", final):
        things = any(w in s or re.search(rf"\b{e}s?\b", s, re.I | re.A) for w, es in THINGS.items() for e in es)
        if things or re.search(EXTRA, s):
            break
        kept += s.strip()
    if not re.search(FAR_REASON, kept) or not kept.endswith("。"):
        return messages
    return [*messages[:-1], {**messages[-1], "content": kept}]


def _mistake(err: str | None) -> bool:
    """The call was refused for what the model did, not for a fact it could only learn by trying."""
    return bool(err) and (NOT_ASKED in err or not any(s in err for s in INFORMATIVE))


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


def _table_now(messages: list[dict]) -> dict[str, str]:
    """Where each object is at the end of the conversation: the last look at the table, then the
    moves that succeeded after it, the Supervisor's clearing moves included."""
    now = {}
    for m in messages:
        content = m.get("content") or ""
        if m["role"] == "user" and "Supervisor" in content:
            now.update(re.findall(r"\b(cup|bottle) -> (\w+)", content))
        elif m["role"] == "tool":
            try:
                data = json.loads(content)
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            if isinstance(data.get("objects"), list):
                now = {o["name"]: o.get("area") or "none" for o in data["objects"] if isinstance(o, dict) and "name" in o}
            elif data.get("success") and data.get("object") and data.get("area_after"):
                now[data["object"]] = data["area_after"]
    return now


def _places(messages: list[dict]) -> dict[str, list]:
    """Every place each object had in the conversation, the last one now; None after a move the
    Supervisor did in code, which gives no coordinates."""
    out = {}
    for m in messages:
        content = m.get("content") or ""
        if m["role"] == "user" and "Supervisor" in content:
            for o in re.findall(r"\b(cup|bottle) -> \w+", content):
                out.setdefault(o, []).append(None)
        elif m["role"] == "tool":
            try:
                data = json.loads(content)
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            for o in data["objects"] if isinstance(data.get("objects"), list) else []:
                if isinstance(o, dict) and {"name", "x", "y"} <= set(o):
                    out.setdefault(o["name"], []).append((o["x"], o["y"]))
            far = re.match(r"(cup|bottle) at \((\d+\.\d+), (\d+\.\d+)\) is out", str(data.get("error") or ""))
            if far:
                out.setdefault(far[1], []).append((float(far[2]), float(far[3])))
            if data.get("success") and data.get("object"):   # position: already there, not moved
                out.setdefault(data["object"], []).extend(
                    tuple(data[k]) for k in ("from", "position", "camera_after") if data.get(k))
    return out


def _last_said_area(final: str) -> dict[str, str]:
    """The area each object is last put in by the reply: in 「瓶子從右邊移到左邊」 that is the left.
    Words after an object's name belong to it up to the next name (「瓶子（位於中間）和杯子（位於右邊）」),
    a clause with no name continues the one before (「瓶子原本在右邊，現在在左邊」), and
    「杯子和瓶子已經對調」 says nothing about either."""
    out = {}
    text = re.sub(r"[(（]\s*-?\d+(?:\.\d+)?\s*[,，]\s*-?\d+(?:\.\d+)?\s*[)）]", "", final)   # (0.44, 0.47)
    for sentence in re.split(r"[。！\n；;]", text):
        subject = None
        for clause in re.split(r"[，,]", sentence):
            marks = sorted((m.start(), o) for o, words in ZH.items() for w in words for m in re.finditer(w, clause))
            if marks:
                segs = [(o, clause[i:marks[k + 1][0] if k + 1 < len(marks) else len(clause)])
                        for k, (i, o) in enumerate(marks)]
                subject = marks[-1][1] if len({o for _, o in marks}) == 1 else None
            else:
                segs = [(subject, clause)] if subject else []
            for o, seg in segs:
                hits = [(seg.rfind(w), a) for a, words in AREA_WORDS.items() for w in words if w in seg]
                if hits:
                    out[o] = max(hits)[1]
    return out


# 「未能完成任何移動」「移動結果：無」: a reply saying nothing was moved at all.
NOTHING_DONE = r"(?:未能|沒有|沒能|無法|未)(?:完成|執行|進行)?任何(?:的)?(?:移動|動作|操作)|移動(?:的)?結果[:：]\s*無|沒有移動任何"
# Why the second of two objects is not in the area (round 6's replies, 2026-12-12).
ONE_ONLY = r"空間|放不下|占|佔|擋|已經有|已有|只能|無法|不能|沒辦法"


def _denies_a_move(final: str, now: dict[str, str], moved: set[str]) -> bool:
    """The reply says nothing was moved, or that an object could not go where it was put:
    「無法將瓶子移到左邊，因為左邊已經有瓶子了」 with the bottle on the left."""
    if not moved:
        return False
    if re.search(NOTHING_DONE, final) or re.search(rf"都(?:無法|不能|沒辦法|未能)(?:被)?{_VERB}", final):
        return True
    for o in moved & set(now) & set(ZH):
        for z in ZH[o]:
            for m in re.finditer(rf"(?:無法|不能|沒辦法|未能)(?:再)?(?:將|把)?{z}{_VERB}(?:動)?(?:到|至|在)([^。，,\n]+)"
                                 rf"|{z}(?:就)?(?:無法|不能|沒辦法|未能)(?:再)?(?:被)?{_VERB}(?:動)?(?:到|至|在)([^。，,\n]+)", final):
                place = m[1] or m[2]
                if now[o] in AREA_WORDS and any(w in place for w in AREA_WORDS[now[o]]):
                    return True
    return False


def _both_same_unclear(final: str, now: dict[str, str], moved: set[str]) -> bool:
    """Both objects asked into one area: one goes in, the other stays. The reply must give the
    reason, must not tell the user to take away what the arm just put there, and the places
    it gives must be the real ones."""
    if not re.search(ONE_ONLY, final):
        return True
    for o in moved & set(ZH):
        if re.search(rf"(?:請|可以|需要|必須)?先(?:將|把)(?:{'|'.join(ZH[o])})(?:移|搬|拿|挪|放)", final):
            return True
    told = "。".join(c for c in re.split(r"[。！\n；;，,]", final)
                    if not re.search(NEGATED + r"|要求|希望|想|試圖|嘗試|佔|占|擋|因為", c))
    return any(o in now and now[o] != a for o, a in _last_said_area(told).items())


def _place_unnamed(final: str, task: str, category: str, now: dict[str, str]) -> bool:
    """Asked where things are, the reply must name each one's area, or say it is in none.
    Coordinates alone answered 「桌上現在有哪些東西？各在哪裡？」 in the team for five models
    (set 4, unsealed 2026-12-15), as half the team's "where" examples did."""
    asked = [o for o in now if o in ZH and (category == "list_where" or any(z in task for z in ZH[o]))]
    for o in asked:
        if now[o] in AREA_WORDS:
            if not any(w in final for w in AREA_WORDS[now[o]]):
                return True
        elif not re.search(NO_AREA, final):
            return True
    return False


def _invented_request(final: str, task: str) -> bool:
    """「然後你要求把瓶子拿到左邊」 when the user only asked for the cup."""
    if re.search(ALL_OBJECTS, task, re.I) or re.search(SWAP, task, re.I) or place_refs(task):
        return False
    asked = mentioned(task)[0]
    if not asked:
        return False   # 「那個東西」: which one it means is not in the text
    said = {m.group(1) for m in re.finditer(rf"你(?:又|也|還|再)?(?:要求|希望|想)(?:我)?(?:把|將)({_ANY})", final)}
    return any(o not in asked for o, zs in ZH.items() if said & set(zs))


def look_first(messages: list[dict]) -> list[dict]:
    """The same conversation with every call after a look at the table in a later reply, so that it
    is chosen after the look's result; the second of two looks in a row replaces the first.
    In round 6, 79 % of the single-agent swaps (97-100 % of keep, two, placeref) looked and moved
    in one reply, and the model learned to guess the first move (2026-12-12)."""
    out, i = [], 0
    while i < len(messages):
        m, calls = messages[i], messages[i].get("tool_calls") or []
        results = messages[i + 1:i + 1 + len(calls)]
        i += 1
        if len(calls) < 2 or [r["role"] for r in results] != ["tool"] * len(calls):
            out.append(m)
            continue
        i += len(calls)
        pairs = [(c, r) for k, (c, r) in enumerate(zip(calls, results))
                 if not (c["name"] in LOOKS and k + 1 < len(calls) and calls[k + 1]["name"] in LOOKS)]
        groups = [[]]
        for c, r in pairs:
            if groups[-1] and groups[-1][-1][0]["name"] in LOOKS:
                groups.append([])
            groups[-1].append((c, r))
        for k, g in enumerate(groups):
            out.append({**m, "content": m.get("content") if k == 0 else "", "tool_calls": [c for c, _ in g]})
            out += [r for _, r in g]
    return out


def prune_refused(messages: list[dict]) -> list[dict]:
    """The conversation without the calls the policy refused and their results (facts only the arm
    can tell stay). A refused call changes nothing on the table, so the rest still holds; every
    single-agent swap of rounds 4-5 had one, often next to good calls in the same reply (2026-12-07)."""
    calls, drop_calls, drop_results = [], set(), set()
    for i, m in enumerate(messages):
        if m["role"] == "assistant":
            calls += [(i, k) for k in range(len(m.get("tool_calls") or []))]
        elif m["role"] == "tool":
            ref = calls.pop(0) if calls else None
            err = _error(m.get("content") or "")
            if ref and _mistake(err):
                drop_calls.add(ref)
                drop_results.add(i)
    out = []
    for i, m in enumerate(messages):
        if i in drop_results:
            continue
        if m["role"] == "assistant" and m.get("tool_calls"):
            kept = [c for k, c in enumerate(m["tool_calls"]) if (i, k) not in drop_calls]
            if not kept and not (m.get("content") or "").strip():
                continue
            m = {**m, "tool_calls": kept} if kept else {k: v for k, v in m.items() if k != "tool_calls"}
        out.append(m)
    return out


def _vehicle_flags(messages: list[dict], category: str) -> set[str]:
    """The vehicle's conversations (tools/gen_vehicle_data.py). Whether the reply is true was graded when
    they were made; here: refused calls (masked in training) and habits of the reply."""
    flags = set()
    for m in messages:
        if m["role"] == "tool":
            err = _error(m.get("content") or "")
            if _mistake(err):
                flags.add("policy_error")
    task = next((m.get("content") or "" for m in messages if m["role"] == "user"), "")
    if odd_reply(messages[-1].get("content") or "", task, category):
        flags.add("odd_reply")
    return flags


def quality_flags(messages: list[dict], category: str, mode: str, on_table=()) -> set[str]:
    """Return the reasons this conversation should not be trained on (empty set = clean).
    on_table: objects the case put on the table (to catch 「瓶子不在桌子上」 when it is)."""
    if mode == "vehicle":
        return _vehicle_flags(messages, category)
    flags, told_already = set(), False
    final = messages[-1].get("content") or "" if messages and messages[-1]["role"] == "assistant" else ""
    for o in on_table:
        for z in ZH.get(o, ()):
            if re.search(re.escape(z) + r"[^。，,\n]{0,4}(不在桌|沒有在桌|不在檯)", final) or \
               re.search(r"(桌上|桌子上|桌面上)(並)?沒有" + re.escape(z), final):
                flags.add("false_absent")
    task = next((m.get("content") or "" for m in messages if m["role"] == "user"), "")
    if names_absent_things(final, task):
        flags.add("invented_object")
    if category == "noarea":
        place = next((p for p in NOAREA_WORDS if p in task), None)
        if place and not any(w in final for w in NOAREA_WORDS[place]):
            flags.add("place_ignored")   # 「杯子放在盒子裡」 answered 「杯子不能移到右邊，因為它現在在左邊」
    if _invented_number(final, messages):
        flags.add("invented_number")
    heard = [m.get("content") or "" for m in messages[:-1] if m["role"] in ("tool", "user")]
    if wrong_coords(final, _places(messages)) or wrong_distances(final, known_distances(heard)):
        flags.add("wrong_coordinate")   # 「瓶子(0, 0)」, a place from before the move, 6 cm for 0.6 (2026-12-25)
    if re.search(ASKS_WHERE, final):
        flags.add("asks_where")
    if re.search(CANNOT_WHEN_THERE, final):
        flags.add("cannot_when_there")
    if _invented_request(final, task):
        flags.add("invented_request")
    if category in ("far", "far_two") or any("out of the arm's reach" in h for h in heard):
        if re.search(ADVICE, final) or re.search(r"(?:^|[。！\n])\s*請", final):
            flags.add("advice_when_far")
        if re.search(r"沒有任何(?:東西|動作|事情|任務|物體)?失敗|(?:全部|全都|都)(?:已經)?(?:成功|完成)"
                     r"|都(?:已經)?在(?:了)?(?:中|正中|左|右|靠近)|現在還在(?:左|右|中|正中|靠近)", final):
            flags.add("false_success")
    now = _table_now(messages)
    if final and wrong_places(final, now):
        flags.add("wrong_place")   # the sealed set's rewritten reports in round 5 (2026-12-07)
    if category == "swap":
        said = _last_said_area(final)
        if any(said.get(o) != a for o, a in now.items() if o in ZH):
            flags.add("swap_end_wrong")   # 「瓶子從靠近機器人的位置移到右邊」, the bottle ended on the left
    if category in ("where", "list_where") and final and _place_unnamed(final, task, category, now):
        flags.add("place_unnamed")
    # 「瓶子不能被移動，因為它沒有被分配到任何區域」 in an answer to a question (2026-12-20): it can be moved
    if category in ("where", "list", "list_where", "count") and re.search(
            r"(不能|無法|不可以)(被)?(移|搬)[^。\n]*(因為|由於)[^。\n]*(沒有被|不在|不屬於)[^。\n]*區域", final):
        flags.add("false_unmovable")
    moved = _moved(messages)
    if _denies_a_move(final, now, moved):
        flags.add("denied_move")
    elif category == "both_same" and _both_same_unclear(final, now, moved):
        flags.add("both_same_unclear")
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
        if _mistake(err):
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
        if _mistake(err) or ('"not_moved": true' in content and told_already):
            out.add(last)
        if '"already_there"' in content and '"not_moved"' not in content:
            told_already = True
    return out
