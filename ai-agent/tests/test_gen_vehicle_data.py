"""Training commands for the vehicle (tools/gen_vehicle_data.py): solvable, varied, and apart from the evaluation."""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

from data_quality import DROP_FLAGS, mistake_turns, quality_flags  # noqa: E402
from gen_vehicle_data import CATEGORIES, POOL, make_case, place_names, run, too_close  # noqa: E402
from robot_agent.llm import ScriptedModel  # noqa: E402
from robot_agent.messages import Message, ToolCall  # noqa: E402
from robot_agent.vehicle_checks import odd_reply, trim_reply  # noqa: E402
from robot_agent.vehicle_tools import DEFAULT_PLACES, VehicleSession, stop_only, vehicle_policy  # noqa: E402
from eval_vehicle import make_vehicle  # noqa: E402
from vehicle_cases import FACTORY_A, FACTORY_B, VEHICLE_HELDOUT, VEHICLE_NEW  # noqa: E402

RNG = random.Random(5)
MANY = [make_case(RNG) for _ in range(1500)]


def test_every_kind_comes_up():
    assert {c["category"] for c in MANY} == set(CATEGORIES)


def test_names_kept_for_the_evaluation_are_never_trained_on():
    kept = {n for p in (*FACTORY_A, *FACTORY_B) for n in (*p.zh, *p.en)} | {"會議室", "二樓"}
    pool = {n for p in POOL for n in (*p.zh, *p.en)}
    assert not {(k, n) for k in kept for n in pool if k in n or n in k}
    assert not [c["task"] for c in MANY if any(k in c["task"] for k in kept if len(k) > 1)]


def test_the_safety_rules_allow_what_each_command_asks_and_nothing_else():
    wrong = []
    for c in MANY:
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
    for c in VEHICLE_HELDOUT + VEHICLE_NEW:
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
