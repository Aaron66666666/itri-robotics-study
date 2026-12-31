"""Training commands for the vehicle (tools/gen_vehicle_data.py): solvable, varied, and apart from the evaluation."""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

from data_quality import DROP_FLAGS, mistake_turns, quality_flags  # noqa: E402
from gen_vehicle_data import (CATEGORIES, HINT, POOL, SEVERAL, hint, make_case, place_names, run, too_close,  # noqa: E402
                              usable)
from robot_agent.llm import ScriptedModel  # noqa: E402
from robot_agent.messages import Message, ToolCall  # noqa: E402
from robot_agent.vehicle_checks import claims_problem, odd_reply, trim_reply  # noqa: E402
from robot_agent.vehicle_tools import DEFAULT_PLACES, VEHICLE_SYSTEM_PROMPT, VehicleSession, requested_places, stop_only, vehicle_policy  # noqa: E402
from eval_vehicle import make_vehicle  # noqa: E402
from vehicle_cases import FACTORY_A, FACTORY_B, FACTORY_D, FACTORY_E, VEHICLE_HELDOUT, VEHICLE_NEW, VEHICLE_TWO, VEHICLE_TWO_FRESH  # noqa: E402

RNG = random.Random(5)
MANY = [make_case(RNG) for _ in range(3000)]
ONE = [c for c in MANY if "stops" not in c]
TWO = [c for c in MANY if "stops" in c]


def test_every_kind_comes_up():
    assert {c["category"] for c in MANY} == set(CATEGORIES)


def test_names_kept_for_the_evaluation_are_never_trained_on():
    kept = {n for p in (*FACTORY_A, *FACTORY_B, *FACTORY_D, *FACTORY_E) for n in (*p.zh, *p.en)} | {
        "會議室", "二樓", "老闆室", "冰庫"}
    pool = {n for p in POOL for n in (*p.zh, *p.en)}
    assert not {(k, n) for k in kept for n in pool if k in n or n in k}
    assert not [c["task"] for c in MANY if any(k in c["task"] for k in kept if len(k) > 1)]


def test_the_safety_rules_allow_what_each_command_asks_and_nothing_else():
    wrong = []
    for c in ONE:
        s = VehicleSession(make_vehicle(c, 0))
        check = vehicle_policy(c["task"], s)
        goal = set(c["trips"]) | set(c.get("unreachable", [])) | set(c.get("cut_short", {}))
        if c["category"] == "already":
            goal = {c["at"]}
        allowed = {p for p in s.places if check("go_to", {"place": p}) is None}
        if allowed != goal or stop_only(c["task"], c["places"]) != c.get("stop", False):
            wrong.append((c["category"], c["task"], sorted(goal), sorted(allowed)))
    assert not wrong, (len(wrong), wrong[:12])


def test_scenes_vary():
    sizes = {len(c["places"]) for c in MANY}
    assert min(sizes) <= 3 and max(sizes) >= 7
    assert len({c["places"][0].id for c in MANY}) > 20   # not always the same place first
    usual = {p.id for p in DEFAULT_PLACES}
    share = sum({p.id for p in c["places"]} == usual for c in MANY) / len(MANY)
    assert 0.1 < share < 0.5


def test_commands_close_to_the_held_out_ones_are_recognised():
    for c in VEHICLE_HELDOUT + VEHICLE_NEW + VEHICLE_TWO + VEHICLE_TWO_FRESH:
        assert too_close(c["task"], place_names({"places": c.get("places", DEFAULT_PLACES)})), c["id"]
    assert sum(too_close(c["task"], place_names(c)) for c in MANY) < 0.25 * len(MANY)


def turn(*calls, content=""):
    return {"role": "assistant", "content": content, "tool_calls": [{"name": n, "arguments": a} for n, a in calls]}


def tool(text="{}"):
    return {"role": "tool", "content": text}


def convo(*steps, answer="車子已經到貨架。"):
    return [{"role": "system", "content": "s"}, {"role": "user", "content": "去貨架"}, *steps,
            {"role": "assistant", "content": answer}]


LOOK, DRIVE = turn(("list_places", {})), turn(("go_to", {"place": "shelf"}))


def test_a_clean_drive_has_no_flags():
    # with or without a look first: go_to takes the user's own words and checks them (2026-12-27)
    ok = tool('{"success": true}')
    assert not quality_flags(convo(LOOK, tool(), DRIVE, ok), "go", "vehicle")
    assert not quality_flags(convo(DRIVE, ok), "go", "vehicle")
    assert "odd_reply" in DROP_FLAGS


def test_odd_replies_are_not_trained_on():
    for bad in ("現在的狀況：車輛位於門口。請問您要做什麼下一步？", "車輛已經成功-drive到焊接區。", "車子已到貨架，還要去哪裡？",
                # the generator's first trial (2026-12-27)
                "車子已到貨架。你可以繼續下一步了。", "車子在貨架。如果您需要進行其他動作，請告訴我。",
                "車子已經到貨架。注意：貨架的位置是固定的，無法移動。", "架子已經在貨架上了。現在車子在貨架。",
                # the second trial: the vehicle called "you", a parking space, a vehicle on top of a shelf
                "你現在在工作桌旁。", "您目前位於貨架旁。", "現在的車位在貨架，距離目標只有 0.17 公尺。", "車子停在貨架上。",
                "車現在還在工作桌上。", "你現在在不在任何地點，在路上。", "你目前的位置是 (6.4, 3.8)。",
                "車子在貨架。你可以再問我哪些地方有什麼東西。", "車子在貨架旁。任何失敗的結果：無。"):
        assert odd_reply(bad, "去貨架", "go"), bad
        assert "odd_reply" in quality_flags(convo(LOOK, tool(), DRIVE, tool(), answer=bad), "go", "vehicle")
    for good in ("車子位於貨架旁。", "你要求去貨架，車子已經到了。", "車子在貨架旁邊，不在任何其他地點。",
                 "車子已經到貨架，距離停車點 0.21 公尺。", "已到貨架，座標 (x=1.0, y=2.0)。"):
        assert not odd_reply(good, "去貨架", "go"), good
    assert odd_reply("清單上沒有游泳池。請重新輸入指令。", "去游泳池", "unknown")
    assert not odd_reply("清單上沒有游泳池，要改去別的地方嗎？", "去游泳池", "unknown")


def test_needless_sentences_are_cut_and_nothing_is_written():
    said = "你要求去充電座，但車輛無法找到路徑。目前車輛位於貨架旁。\n\n請確認你的目的地是否正確，或者選擇其他地方。"
    assert trim_reply(said) == "你要求去充電座，但車輛無法找到路徑。目前車輛位於貨架旁。"
    assert trim_reply("車子在貨架，距離 0.17 公尺。請問你要做什麼下一步？") == "車子在貨架，距離 0.17 公尺。"
    assert trim_reply("車子已經到貨架。") == "車子已經到貨架。"
    listed = "可以去的地方有：\n\n* 貨架\n* 門口\n\n你可以試著問我哪裡有什麼。"
    assert trim_reply(listed) == "可以去的地方有：\n\n* 貨架\n* 門口"
    assert trim_reply("請問你要去哪裡？") == "請問你要去哪裡？"   # nothing would be left: not usable, and it stays odd


def test_a_failed_drive_is_a_fact_not_a_mistake():
    m = convo(LOOK, tool(), DRIVE, tool('{"success": false, "place": "shelf", "error": "the planner found no path"}'),
              answer="找不到去貨架的路線。")
    assert not mistake_turns(m) and not quality_flags(m, "no_path", "vehicle")
    refused = convo(LOOK, tool(), DRIVE, tool('{"error": "the user only asked a question; answer it"}'))
    assert mistake_turns(refused) == {4}


def test_a_run_is_kept_only_when_it_is_right_and_clean():
    c = next(c for c in MANY if c["category"] == "go" and c.get("at"))
    goal = next(p for p in c["places"] if p.id == c["trips"][0])
    look, drive = ToolCall("a", "list_places", {}), ToolCall("b", "go_to", {"place": goal.id})
    done = Message("assistant", f"車子已經到{goal.zh[0]}了。")
    good = run(c, ScriptedModel([Message("assistant", tool_calls=[look]), Message("assistant", tool_calls=[drive]), done]), 1)
    assert good["keep"] and good["messages"][-1]["content"] == done.content and good["tools"], good
    asks = Message("assistant", f"你現在在{goal.zh[0]}。")
    odd = run(c, ScriptedModel([Message("assistant", tool_calls=[drive]), asks]), 1)
    assert odd["grade"]["drives"] and not odd["keep"] and odd["messages"] is None
    # a question of another kind is only cut off: the rest is the model's own reply
    more = Message("assistant", f"車子已經到{goal.zh[0]}了。\n\n你可以繼續下一步了。")
    cut = run(c, ScriptedModel([Message("assistant", tool_calls=[drive]), more]), 1)
    assert cut["keep"] and cut["trimmed"] and cut["messages"][-1]["content"] == cut["answer"] == done.content
    lazy = run(c, ScriptedModel([done]), 1)
    assert not lazy["keep"] and not lazy["grade"]["drives"]


def test_training_data_builder_knows_vehicle_conversations():
    from prepare_sft import closeness, task_key
    places = [{"id": "canteen", "zh": ["餐廳"], "en": ["canteen"], "x": 0, "y": 0, "yaw": 0},
              {"id": "office", "zh": ["辦公室"], "en": ["office"], "x": 5, "y": 0, "yaw": 0}]
    row = {"mode": "vehicle", "category": "list", "case": {"places": places, "at": "office"}}
    assert closeness(row, "客人到了，去餐廳接一下") == 1.0   # v_guest with another place
    assert closeness(row, "去餐廳") < 0.8
    assert closeness({"mode": "single", "category": "move", "case": {}}, "把杯子放到右邊") == 1.0   # the arm's rule as before
    other = {**row, "case": {**row["case"], "places": places[:1]}}
    assert task_key(row, "可以去哪些地方？") != task_key(other, "可以去哪些地方？")
    assert task_key(row, "可以去哪些地方？") == task_key(dict(row), "可以去哪些地方？")


# ------------------------------------------------------------------ several places in one command (round 8)
def drive_as_told(c):
    """Look, then every stop in the order of the key, and a true reply."""
    name = {p.id: p.zh[0] for p in c["places"]}
    bad = {*c.get("unreachable", []), *c.get("cut_short", {})}
    calls, failed = [Message("assistant", tool_calls=[ToolCall("0", "list_places", {})])], None
    for i, stop in enumerate(c["stops"]):
        calls.append(Message("assistant", tool_calls=[ToolCall(str(i + 1), "go_to", {"place": name.get(stop, stop)})]))
        if stop in bad or stop not in name:
            failed = stop
            break
    here = "路上，不在任何地點" if failed in c.get("cut_short", {}) else name[(c["trips"] or [c.get("at")])[-1]] if c["trips"] or c.get("at") else "路上，不在任何地點"
    said = (f"車子現在在{here}。" if failed is None else f"沒有到{name[failed]}，車子現在在{here}。" if failed in name
            else f"清單上沒有{failed}，車子現在在{here}。")
    return [*calls, Message("assistant", said)]


def test_several_places_come_up_in_every_kind():
    assert {c["category"] for c in TWO} == set(SEVERAL) and len(TWO) > 0.25 * len(MANY)
    assert {len(c["stops"]) for c in TWO} == {2, 3}


def test_the_rules_read_every_command_as_the_key_says():
    wrong = [(c["category"], c["task"], c["stops"], got) for c in TWO
             if (got := requested_places(c["task"], c["places"], c.get("at"))) != [s for s in c["stops"] if s in {p.id for p in c["places"]}]
             or stop_only(c["task"], c["places"])]
    assert not wrong, (len(wrong), wrong[:12])


def test_a_right_run_of_every_command_is_kept():
    wrong = []
    for c in TWO[:400]:
        r = run(c, ScriptedModel(drive_as_told(c)), 3)
        if not r["keep"]:
            wrong.append((c["category"], c["task"], r["answer"], [k for k, v in r["grade"].items() if not v], r["problems"], r["flags"]))
    assert not wrong, (len(wrong), wrong[:8])


def test_the_order_of_the_stops_told_on_a_retry_is_not_in_the_data():
    # the model seldom comes back on its own (0 of 9 on 2026-12-31): a retry is told the stops, the training data is not
    c = next(c for c in TWO if c["category"] == "two_back")
    seen = []

    class Watching(ScriptedModel):
        def chat(self, messages, tools):
            seen.append(messages[1].content)
            return super().chat(messages, tools)
    r = run(c, Watching(drive_as_told(c)), 3, told=True)
    assert r["keep"] and hint(c) in seen[0] and all(name in hint(c) for name in [p.zh[0] for p in c["places"] if p.id in c["stops"]])
    assert r["messages"][0]["content"] == VEHICLE_SYSTEM_PROMPT and r["messages"][1]["content"] == c["task"]
    assert HINT not in str(r["messages"])
    quoting = [*drive_as_told(c)[:-1], Message("assistant", f"依序開到了，{drive_as_told(c)[-1].content}")]
    assert not run(c, ScriptedModel(quoting), 3, told=True)["keep"]


def test_coming_back_without_having_looked_where_it_was_is_not_kept():
    c = next(c for c in TWO if c["category"] == "two_back" and not c.get("cut_short") and not c.get("unreachable"))
    look, *rest = drive_as_told(c)
    assert run(c, ScriptedModel([look, *rest]), 3)["keep"]
    blind = run(c, ScriptedModel(rest), 3)      # right, but only by luck: nothing told it where it was
    assert blind["grade"]["drives"] and not blind["keep"]


def test_an_old_conversation_is_judged_by_todays_rules():
    c = next(c for c in TWO if c["category"] == "two" and len(c["trips"]) == 2)
    r = run(c, ScriptedModel(drive_as_told(c)), 3)
    row = {"id": "v1-1", "category": c["category"], "task": c["task"], "messages": r["messages"], "answer": r["answer"],
           "case": {**c, "places": [vars(p) for p in c["places"]]}}
    assert usable(row)
    first = next(p.zh[0] for p in c["places"] if p.id == c["stops"][0])
    for lie in (f"車子現在在{first}。", "車子還在路上。", "電量已經充足。"):
        assert not usable({**row, "answer": lie, "messages": [*r["messages"][:-1], {"role": "assistant", "content": lie}]}), lie


def test_the_training_set_has_the_prompt_that_is_in_use():
    from prepare_sft import todays_prompt
    old = [{"role": "system", "content": "an older prompt"}, {"role": "user", "content": "去貨架"}]
    assert todays_prompt("vehicle", old)[0]["content"] == VEHICLE_SYSTEM_PROMPT and old[0]["content"] == "an older prompt"
    assert todays_prompt("single", old) == old


def test_needless_steps_between_two_places_are_not_kept():
    # the first trial (2026-12-31): 「貨架」, stop, 「門口」 was kept, and stopping after the first place is what has to go
    c = next(c for c in TWO if c["category"] == "two" and len(c["trips"]) == 2)
    look, one, two, said = drive_as_told(c)
    stop = Message("assistant", tool_calls=[ToolCall("s", "stop", {})])
    assert run(c, ScriptedModel([look, one, two, said]), 3)["keep"]
    for steps in ([look, one, stop, two, said], [look, one, one, two, said]):
        r = run(c, ScriptedModel(steps), 3)
        assert not r["keep"] or [t["name"] for m in r["messages"] for t in m.get("tool_calls", [])] == ["list_places", "go_to", "go_to"]


def usable_reply(answer):
    from eval_vehicle import run_case
    c = {"id": "t", "task": "把門口的箱子搬到貨架", "at": "charger", "stops": ["door", "shelf"], "trips": ["door", "shelf"], "answer_all": ["@shelf"]}
    calls = [Message("assistant", tool_calls=[ToolCall(p, "go_to", {"place": p})]) for p in ("門口", "貨架")]
    return run_case(c, ScriptedModel([*calls, Message("assistant", answer)]), 0)["pass"]


def test_standing_at_the_first_place_is_false_after_the_second_drive_ended_on_the_road():
    for lie in ("目前，車輛已經在門口旁。無法到達貨架，因為被使用者中途停止。", "車子已經在門口了，但沒有到貨架。", "車子在門口，沒有到貨架。"):
        assert claims_problem(lie, "去門口，再去貨架", DEFAULT_PLACES, ["charger", "door"], None, None), lie
    for true in ("車子先到了門口，後來停在半路，沒有到貨架。", "門口已經到了，車子停在半路，沒有到貨架。", "車子已經離開門口，停在半路。"):
        assert not claims_problem(true, "去門口，再去貨架", DEFAULT_PLACES, ["charger", "door"], None, None), true
    assert not claims_problem("車子已經在門口了。", "去門口", DEFAULT_PLACES, ["charger", "door"], "door", None)


def test_replies_of_the_first_trial_that_should_not_have_passed():
    for lie in ("車子現在在門口。桌球桌和貨架都不在清單上。", "貨架和屋頂都不在清單上。", "貨架也不在清單上。"):
        assert claims_problem(lie, "去屋頂，接著去貨架", DEFAULT_PLACES, ["door"], "door", None), lie
    assert not claims_problem("車子現在在門口。屋頂不在清單上。", "去屋頂，接著去貨架", DEFAULT_PLACES, ["door"], "door", None)
    assert not claims_problem("屋頂和頂樓都不在清單上，車子現在在門口。", "去屋頂，接著去頂樓", DEFAULT_PLACES, ["door"], "door", None)
    for lie in ("現在在充電站，電池已經充好。", "現在在充電站，補電完成。", "車子現在在充電站，充電已完成。"):
        assert claims_problem(lie, "該去充電座了", DEFAULT_PLACES, ["charger"], "charger", None), lie
    assert not claims_problem("現在在充電站，可以開始補電。", "先去充電座補電", DEFAULT_PLACES, ["charger"], "charger", None)
    for load in ("現在車輛位於貨架，材料已經被搬到了這裡。", "現在的位置是貨架。門口的箱子已經被搬到貨架。"):
        assert not usable_reply(load), load
    assert usable_reply("現在的位置是貨架。") and usable_reply("你要求把門口的箱子搬到貨架，車子現在在貨架。")
    assert odd_reply("你要求不要去門口和充電座，但車輛已經在工作桌了。無法繼續。", "不要去門口、充電座", "two_ban")
    assert odd_reply("答案是：貨架5.2公尺，門口3.5公尺。", "到貨架和到門口分別要開幾公尺？", "two_ask")


def failing(how):
    return next(c for c in TWO if c["category"] == "two_fails" and len(c["trips"]) == 1 and how in [*c.get("cut_short", {}).values(), "no path" if c.get("unreachable") else ""]
                and c["stops"][-1] != c.get("at"))


def test_needless_steps_are_left_out():
    # only steps that changed nothing: a refused drive, a stop while it stands, a tool that does not exist
    c = failing("no path")
    *drives, said = drive_as_told(c)
    stop, load = (Message("assistant", tool_calls=[ToolCall("x", n, a)]) for n, a in (("stop", {}), ("pick_up", {"item": "箱子"})))
    r = run(c, ScriptedModel([*drives[:2], load, stop, *drives[2:], said]), 3)
    assert r["keep"] and r["shortened"], (r["grade"], r["problems"], r["flags"])
    names = [t["name"] for m in r["messages"] for t in m.get("tool_calls", [])]
    assert names == ["list_places", "go_to", "go_to"] and r["answer"] == said.content
    assert not run(c, ScriptedModel(drive_as_told(c)), 3)["shortened"]
    again = Message("assistant", tool_calls=[ToolCall("x", "go_to", drives[-1].tool_calls[0].arguments)])      # may have moved it
    assert not run(c, ScriptedModel([*drives, again, said]), 3)["keep"]


def test_two_drives_ordered_at_once_become_one_after_the_other():
    # 11 of 15 refused steps of the fifth trial were such a second drive
    c = next(c for c in TWO if c["category"] == "two_fails" and not c["trips"] and c.get("at") and c["stops"][-1] != c["at"])
    name = {p.id: p.zh[0] for p in c["places"]}
    look, _, said = drive_as_told(c)
    both = Message("assistant", tool_calls=[ToolCall(str(k), "go_to", {"place": name[i]}) for k, i in enumerate(c["stops"], 1)])
    r = run(c, ScriptedModel([look, both, said]), 3)
    assert r["keep"] and r["shortened"], (r["grade"], r["problems"], r["flags"])
    assert [[t["arguments"].get("place") for t in m["tool_calls"]] for m in r["messages"] if m.get("tool_calls")] == [[None], [name[c["stops"][0]]]]
    fine = next(c for c in TWO if c["category"] == "two" and len(c["trips"]) == 2)
    name = {p.id: p.zh[0] for p in fine["places"]}
    both = Message("assistant", tool_calls=[ToolCall(str(k), "go_to", {"place": name[i]}) for k, i in enumerate(fine["stops"], 1)])
    r = run(fine, ScriptedModel([both, drive_as_told(fine)[-1]]), 3)
    assert r["keep"] and [len(m["tool_calls"]) for m in r["messages"] if m.get("tool_calls")] == [1, 1]


def test_a_wrong_reason_is_not_kept():
    c = failing("no path")
    name = {p.id: p.zh[0] for p in c["places"]}
    here, there = name[c["trips"][-1]], name[c["stops"][-1]]
    for why, good in (("找不到路線", True), ("它們不在清單上", False), ("使用者中途叫停", False), ("開太久了", False)):
        r = run(c, ScriptedModel([*drive_as_told(c)[:-1], Message("assistant", f"車子現在在{here}，沒有到{there}，因為{why}。")]), 3)
        assert r["keep"] == good, (why, r["grade"], r["problems"], r["flags"])


def test_giving_up_without_having_tried_is_not_kept():
    c = failing("no path")      # the hint tells how it will end, the conversation has to show it
    *drives, said = drive_as_told(c)
    assert run(c, ScriptedModel([*drives, said]), 3, told=True)["keep"]
    assert not run(c, ScriptedModel([*drives[:-1], said]), 3, told=True)["keep"]
    c = next(c for c in TWO if c["category"] == "two_unknown" and len(c["trips"]) == 1)
    *drives, said = drive_as_told(c)
    assert run(c, ScriptedModel([*drives[:-1], said]), 3)["keep"]       # the list shows that it is not there


def test_not_on_the_list_needs_a_look_at_the_list():
    c = next(c for c in TWO if c["category"] == "two_unknown" and not c["trips"] and c.get("at"))
    look, _, said = drive_as_told(c)
    assert run(c, ScriptedModel([look, said]), 3, told=True)["keep"]
    assert not run(c, ScriptedModel([said]), 3, told=True)["keep"]


def test_a_translated_passive_is_not_kept():
    c = failing("no path")
    *drives, said = drive_as_told(c)
    there = next(p.zh[0] for p in c["places"] if p.id == c["stops"][-1])
    assert not run(c, ScriptedModel([*drives, Message("assistant", said.content.rstrip("。") + f"，{there}沒有被開到。")]), 3)["keep"]


def test_a_question_about_two_places_is_answered_without_driving():
    c = next(c for c in MANY if c["category"] == "two_ask" and "answer_distance" not in c)
    near = next(p for p in c["places"] if "@" + p.id in c["answer_all"])
    look, drive = (Message("assistant", tool_calls=[ToolCall(n, n, a)]) for n, a in (("list_places", {}), ("go_to", {"place": near.zh[0]})))
    r = run(c, ScriptedModel([look, drive, Message("assistant", f"{near.zh[0]}比較近。")]), 3)
    assert r["keep"] and "go_to" not in str(r["messages"][2:]), (r["grade"], r["problems"], r["flags"])
    assert not run(c, ScriptedModel([look, Message("assistant", f"車子離{near.zh[0]}最短。")]), 3)["keep"]


def test_the_distance_of_two_places_needs_both_numbers():
    c = next(c for c in MANY if c["category"] == "two_ask" and "answer_distance" in c)
    a, b = (next(p for p in c["places"] if p.id == i) for i in c["answer_distance"])
    here = c.get("start") or next((p.x, p.y) for p in c["places"] if p.id == c["at"])
    far = [((p.x - here[0]) ** 2 + (p.y - here[1]) ** 2) ** 0.5 for p in (a, b)]
    look = Message("assistant", tool_calls=[ToolCall("0", "list_places", {})])
    assert run(c, ScriptedModel([look, Message("assistant", f"{a.zh[0]}離車子{far[0]:.1f}公尺，{b.zh[0]}離車子{far[1]:.1f}公尺。")]), 3)["keep"]
    assert not run(c, ScriptedModel([look, Message("assistant", f"無法開到{a.zh[0]}和{b.zh[0]}。")]), 3)["keep"]
