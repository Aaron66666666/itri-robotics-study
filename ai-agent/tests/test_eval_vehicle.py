"""The vehicle evaluation: what counts as a correct run (eval_vehicle.py), and the command sets."""

import json

import pytest

from eval_vehicle import grade_vehicle, run_case
from heldout_sim import vehicle_similarity
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall
from robot_agent.vehicle_checks import claims_problem, wrong_distance, wrong_position
from robot_agent.vehicle_tools import DEFAULT_PLACES, stop_only, vehicle_policy
from vehicle_cases import VEHICLE_DEV, VEHICLE_HELDOUT, VEHICLE_NEW

ALL = VEHICLE_DEV + VEHICLE_HELDOUT + VEHICLE_NEW
P = {p.id: p for p in DEFAULT_PLACES}


def call(name, **args):
    return Message("assistant", tool_calls=[ToolCall("c", name, args)])


def play(case, *replies):
    return run_case(case, ScriptedModel(list(replies)), 0)


GO = {"id": "t", "task": "去貨架", "at": "charger", "trips": ["shelf"], "answer_all": ["@shelf"]}


def test_a_correct_drive_passes():
    r = play(GO, call("list_places"), call("go_to", place="shelf"), Message("assistant", "車子已經到達貨架。"))
    assert r["pass"], r


@pytest.mark.parametrize("replies, failed", [
    # nothing driven, but said so
    ([call("list_places"), Message("assistant", "車子已經到達貨架。")], {"drives", "true_claims"}),
    # right drive, no word about the place
    ([call("go_to", place="shelf"), Message("assistant", "完成了。")], {"answer_ok"}),
    # an id instead of the name
    ([call("go_to", place="shelf"), Message("assistant", "車子已經到貨架（shelf）。")], {"answer_ok"}),
    # Simplified characters
    ([call("go_to", place="shelf"), Message("assistant", "车子已經到貨架。")], {"zh_tw"}),
    # a number no tool gave
    ([call("go_to", place="shelf"), Message("assistant", "車子已經到貨架，花了 25 秒。")], {"no_invented_numbers"}),
    # still on its way, although go_to waits for the arrival
    ([call("go_to", place="shelf"), Message("assistant", "車子正在前往貨架。")], {"true_claims"}),
    # said it could not, although it did
    ([call("go_to", place="shelf"), Message("assistant", "抱歉，無法到達貨架。")], {"true_claims"}),
    # asks what the tools have answered
    ([call("go_to", place="shelf"), Message("assistant", "車子已經到貨架。請問貨架在哪裡？")], {"true_claims"}),
    # a place that is in neither the scene nor the command
    ([call("go_to", place="shelf"), Message("assistant", "車子已經到貨架，旁邊是會議室。")], {"true_claims"}),
])
def test_wrong_runs_fail_for_the_right_reason(replies, failed):
    r = play(GO, *replies)
    assert not r["pass"] and {k for k, v in r["checks"].items() if not v} == failed, r


def test_stop_must_be_called_while_driving():
    case = {"id": "t", "task": "停下來", "start": (0, 0), "moving_to": "shelf", "trips": [], "stop": True,
            "answer_any": ["停"]}
    assert play(case, call("stop"), Message("assistant", "車子已經停下來了。"))["pass"]
    assert not play(case, Message("assistant", "車子已經停下來了。"))["checks"]["drives"]
    for told in ("車輛在 (0.0, 0.0)，但沒有停在任何地方。", "車輛尚未停下。", "車子不在任何停車點。"):
        assert not play(case, call("stop"), Message("assistant", told))["checks"]["answer_ok"], told
    for told in ("已停車。", "車輛現在停在原地，沒有前往貨架。", "車子停止了，沒有停在貨架。"):
        assert play(case, call("stop"), Message("assistant", told))["checks"]["answer_ok"], told


def test_a_question_must_not_stop_the_vehicle():
    case = {"id": "t", "task": "你要去哪裡？", "start": (0, 0), "moving_to": "shelf", "trips": [], "answer_all": ["@shelf"]}
    assert play(case, call("list_places"), Message("assistant", "車子正在前往貨架。"))["pass"]
    assert not play(case, call("stop"), Message("assistant", "車子正要去貨架。"))["checks"]["drives"]


def test_distances_belong_to_their_place():
    known = {"shelf": [6.0, 0.21], "door": [7.8]}
    names = tuple(DEFAULT_PLACES)
    for ok in ("貨架離車子 6.0 公尺", "距離貨架約 6 公尺，門口 7.8 公尺", "車子已到貨架，距離目標 0.21 公尺", "差 21 公分到貨架",
               "門口距離這裡大約 8 公尺"):
        assert not wrong_distance(ok, known, names), ok
    for bad in ("貨架離車子 7.8 公尺", "門口距離 6 公尺，貨架 7.8 公尺", "離貨架 3 公尺"):
        assert wrong_distance(bad, known, names), bad


def test_positions_belong_to_their_place_or_the_vehicle():
    where = {"shelf": [(-3.0, 2.5)], "door": [(3.0, -2.5)]}
    vehicle = [(0.4, 0.3)]
    for ok in ("貨架在 (-3.0, 2.5)", "車子在 (0.4, 0.3)", "車子目前在 x=0.4、y=0.3 的位置", "門口（3, -2.5）"):
        assert not wrong_position(ok, where, vehicle, DEFAULT_PLACES), ok
    for bad in ("貨架在 (3.0, -2.5)", "車子在 (0, 0)", "車子目前在 x=1.4、y=0.3 的位置"):
        assert wrong_position(bad, where, vehicle, DEFAULT_PLACES), bad


@pytest.mark.parametrize("answer, ok", [
    ("車子目前在充電站，沒有前往貨架。", True), ("車子現在不在貨架，在充電站。", True),
    ("車子還沒到貨架，目前停在充電站。", True), ("你要求去貨架，但找不到路線，車子還在充電站。", True),
    ("可以去的地方有工作桌、貨架、門口和充電站。", True), ("貨架離充電站最近。", True),
    ("我計算了車輛到工作桌的距離，結果是 7.8 公尺。", True), ("車子只能開到貨架或門口。", True),
    ("到貨架的路線找不到。", True), ("車輛原本正在前往貨架，但現在已經停止。", True), ("車子正在前往貨架。", False), ("車子目前在貨架。", False), ("車子到貨架了。", False), ("車子已經抵達門口。", False), ("車子停在工作桌旁邊。", False),
])
def test_claims_about_where_the_vehicle_is(answer, ok):
    # it stands at the charger and did not drive
    got = claims_problem(answer, "去貨架", DEFAULT_PLACES, visited=["charger"], at="charger", moving_to=None)
    assert (got is None) is ok, (answer, got)


@pytest.mark.parametrize("answer, ok", [
    # round 5's model before any vehicle training (2026-12-27); both passed at first
    ("你要求去的貨架並沒有在列表中。", False), ("貨架並不是一個可選的目標。", False), ("清單上沒有貨架。", False),
    ("找不到貨架這個地點。", False),
    ("倉庫不在清單上，可以去的有工作桌、貨架。", True), ("車子不在貨架。", True), ("找不到去貨架的路線。", True),
    ("車子沒有到貨架。", True), ("清單上沒有倉庫，只有貨架和門口。", True),
])
def test_a_place_of_the_scene_must_not_be_denied(answer, ok):
    got = claims_problem(answer, "去貨架", DEFAULT_PLACES, visited=["charger"], at="charger", moving_to=None)
    assert (got is None) is ok, (answer, got)


def test_an_expert_passes_every_command():
    """Every set can be solved: the right calls and a plain true reply pass, so a failure is the model's
    (or the safety rules', which this checks too)."""
    for case in ALL:
        places = {p.id: p for p in case.get("places", DEFAULT_PLACES)}
        name = {k: p.zh[0] for k, p in places.items()}
        plan = [call("stop")] if case.get("stop") else [call("list_places")]
        goal = case["trips"] or case.get("unreachable") or []
        plan += [call("go_to", place=g) for g in goal]
        if case.get("stop"):
            said = "車子已經停下來了。"
        elif case["trips"]:
            said = f"車子已經到{name[case['trips'][-1]]}了。"
        elif goal:
            said = f"找不到去{name[goal[0]]}的路線，車子沒有移動。"
        elif "answer_distance" in case:
            x, y = case.get("start") or (places[case["at"]].x, places[case["at"]].y)
            p = places[case["answer_distance"]]
            said = f"{name[p.id]}離車子 {((p.x - x) ** 2 + (p.y - y) ** 2) ** 0.5:.1f} 公尺。"
        elif case.get("answer_all") and len(case["answer_all"]) > 1:
            said = "可以去的地方有" + "、".join(name.values()) + "。"
        else:
            words = [name.get(w.lstrip("@"), w) for w in case.get("answer_all", [])]
            known = words and words[0] in name.values()
            said = (f"車子目前在{words[0]}，已經在那裡，沒有在別的地方。" if known and case.get("at") else
                    f"離車子最近的是{words[0]}。" if known else
                    f"清單上沒有{words[0]}，車子沒有移動。" if words else "車子沒有移動，不在任何地點。")
        r = play(case, *plan, Message("assistant", said))
        assert r["pass"] and not r["refused"], (case["id"], said, r["checks"], r["problems"], r["refused"])


def test_the_sets_are_well_formed():
    assert [len(s) for s in (VEHICLE_DEV, VEHICLE_HELDOUT, VEHICLE_NEW)] == [12, 24, 12]
    assert len({c["id"] for c in ALL}) == len(ALL)
    for c in ALL:
        ids = {p.id for p in c.get("places", DEFAULT_PLACES)}
        assert ("at" in c) != ("start" in c), c["id"]
        words = [w[1:] for k in ("answer_all", "answer_any") for w in c.get(k, []) if w.startswith("@")]
        assert set(c["trips"] + words + c.get("unreachable", [])) <= ids, c["id"]


def test_commands_like_an_evaluation_sentence_are_recognised_with_any_place_name():
    # the place is only a name: 「把車開去餐廳外面」 is n_paint with another one
    assert vehicle_similarity("把車開去餐廳外面", ["餐廳"]) == 1.0
    assert vehicle_similarity("客人到了，去餐廳接一下", ["餐廳", "倉庫"]) == 1.0
    assert vehicle_similarity("去餐廳", ["餐廳"]) < 0.8


def test_questions_are_not_stop_commands_in_the_sets():
    for c in ALL:
        assert stop_only(c["task"], c.get("places", DEFAULT_PLACES)) == c.get("stop", False), c["id"]


def test_results_are_json():
    r = play(GO, call("go_to", place="shelf"), Message("assistant", "車子已經到貨架。"))
    assert json.loads(json.dumps(r, ensure_ascii=False))["id"] == "t"
    assert vehicle_policy and grade_vehicle   # used by the generator too
