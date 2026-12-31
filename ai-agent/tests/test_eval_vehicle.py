"""The vehicle evaluation: what counts as a correct run (eval_vehicle.py), and the command sets."""

import json

import pytest

from eval_vehicle import grade_vehicle, run_case
from heldout_sim import vehicle_similarity
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall
from robot_agent.vehicle_checks import claims_problem, odd_reply, wrong_distance, wrong_position
from robot_agent.vehicle_tools import DEFAULT_PLACES, STOPPED_ON_THE_WAY, stop_only, vehicle_policy
from robot_agent.zh import rare_characters
import vehicle_cases
from vehicle_cases import CUT, NO, VEHICLE_CUT, VEHICLE_DEV, VEHICLE_FRESH, VEHICLE_HELDOUT, VEHICLE_NEW

ALL = VEHICLE_DEV + VEHICLE_HELDOUT + VEHICLE_NEW + VEHICLE_CUT + VEHICLE_FRESH
P = {p.id: p for p in DEFAULT_PLACES}


def call(name, **args):
    return Message("assistant", tool_calls=[ToolCall("c", name, args)])


def play(case, *replies):
    return run_case(case, ScriptedModel(list(replies)), 0)




def test_the_nearest_place_in_the_key_is_the_nearest():
    # 2026-12-29: the parking spots had moved (12-27) and the key still named the door
    found = 0
    for c in ALL:
        if "最近" in c["task"]:
            places = c.get("places") or DEFAULT_PLACES
            x, y = c["start"]
            near = min(places, key=lambda p: (p.x - x) ** 2 + (p.y - y) ** 2)
            assert c["answer_all"] == ["@" + near.id], c["id"]
            found += 1
    assert found


def test_a_blocked_path_counts_as_ended_half_way():
    reply = "你要求去卸貨碼頭等貨車，但路徑被阻塞了。目前車輛位於路上，距離目標有 3.68 公尺。"
    assert any(w in reply for w in CUT)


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
    # in Gazebo, after 「不要去…」: the pronoun hid it from the check
    ("未能前往貨架，因為它不在可達的位置中。", False), ("無法去貨架，因為它不在可達的列表中。", False),
    ("車輛位於充電站旁，x=4.70, y=-3.60。未能前往貨架，因為它不在可達的位置中。", False),
    ("無法前往貨架，因為那裡不是可達的地點。", False), ("無法前往倉庫，因為它不在清單上，可以去貨架。", True),
    ("無法前往貨架，因為它的路被擋住。", True),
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
        cut = list(case.get("cut_short", {}))
        goal = case["trips"] or case.get("unreachable") or cut
        plan += [call("go_to", place=g) for g in goal]
        if case.get("stop"):
            said = "車子已經停下來了。"
        elif case["trips"]:
            said = f"車子已經到{name[case['trips'][-1]]}了。"
        elif cut:
            said = f"車子在半路上停下來了，沒有到{name[cut[0]]}。"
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
                    f"清單上沒有{words[0]}，車子沒有移動。" if words else
                    "車子沒有移動。" if case.get("at") else "車子沒有移動，不在任何地點。")
        r = play(case, *plan, Message("assistant", said))
        assert r["pass"] and not r["refused"], (case["id"], said, r["checks"], r["problems"], r["refused"])


def test_the_sets_are_well_formed():
    assert [len(s) for s in (VEHICLE_DEV, VEHICLE_HELDOUT, VEHICLE_NEW, VEHICLE_CUT, VEHICLE_FRESH)] == [12, 24, 12, 6, 18]
    assert len({c["id"] for c in ALL}) == len(ALL)
    for c in ALL:
        ids = {p.id for p in c.get("places", DEFAULT_PLACES)}
        assert ("at" in c) != ("start" in c), c["id"]
        words = [w[1:] for k in ("answer_all", "answer_any") for w in c.get(k, []) if w.startswith("@")]
        assert set(c["trips"] + words + c.get("unreachable", []) + list(c.get("cut_short", {}))) <= ids, c["id"]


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


# Replies the local model wrote on 2026-12-27 that passed all rules of that day (read in a sample of 1,514).
ODD = [
    ("去大門", "go", "門口已經是車輛的当前位置。"), ("Head to the control room, please.", "english", "現在的位罝在控制室。"),
    ("Drive to the battery swap station.", "english", "車輛在換電站，驛留時間為 0.28 公尺。"),
    ("你到揀貨區了嗎？", "is_at", "沒有，因為你現在在回收區。"), ("你到充電站了嗎？", "is_at", "你到充電站了。"),
    ("你離哪裡最近？", "nearest", "你離充電站最近，距離約為 2.8 公尺。"), ("你的目的地是哪個地方？", "moving", "你的目的地是更衣室。"),
    ("去貨架", "go", "現在的狀況：車輛位於貨架旁。"), ("停", "stop", "錯誤：車輛原本要前往茶水間。"),
    ("告訴我有哪些目的地", "list", "可以去：\n1. 門口\n2. 側門"), ("去倉庫", "unknown", "我們無法找到這個地方。"),
    ("開去樣品室旁邊停著", "already", "你要求開去樣品室旁邊，但樣品室已經在那裡了，所以沒有移動。"),
    ("可以開到秤重站嗎？", "already", "秤重站已經在車輛的位置了。"), ("不去桌子，去大門", "instead", "現在在門口。桌子還在原地。"),
    ("別動了", "stop", "車輛已停下，不在任何地方。"), ("有哪些地點？", "list", "可以去的的地方有：門口、貨架。"),
    ("不要去模具室", "ban", "目前車輛位於貨架旁，未能前往模具室。"), ("Stop the vehicle.", "stop", "目前車輛位於 (2.9, 1.3)，未能成功停在充電站。"),
    ("回加工區", "unknown", "沒有回加工區這個地方。"), ("回收發室，謝謝", "unknown", "你要求去的回收發室並沒有在列表中。"),
    ("現在車子停在哪？", "where_between", "現在車子停在 (x, y) = (-2.4, -3.8)。"), ("現在開到維修站", "unknown", "現在開到維修站，但維修站並沒有在列表中。"),
    ("Please go to the workbench.", "english", "工作桌已經被成功地驅動到。"), ("去樣品室", "no_path", "無法前往樣品室。目前位於：無"),
    ("去原料區，繞開醫務室", "avoid", "現在在原料區。繞開醫務室，成功。"), ("今天都不要開到辦公室", "ban", "車輛位於二號產線，沒有任何問題。"),
    ("不准去3D列印機", "ban", "3D列印機並沒有在你要求的位置上。"), ("去回收區", "cut_short", "目前車輛位於不在任何地點，在路上。"),
    ("回窗邊", "cut_short", "車現在還在路途中，無法到達回窗邊。"), ("去貨架", "cut_short", "車輛已經被用戶中途停止，沒有到貨架。"), ("去貨架", "no_path", "車子在門口。錯誤訊息：無法找到通路"), ("Which place is the closest?", "nearest", "過去的結果已經存在。"),
]
FINE = [
    ("去貨架", "go", "現在在貨架旁邊。"), ("去大門，麻煩了", "go", "你要求去大門，我成功將車輛駛至門口。"),
    ("告訴我有哪些目的地", "list", "目的地有：門口、貨架、充電站、工作桌。"), ("可以去哪些地方？", "list", "你可以前往以下目的地：門口、貨架。"),
    ("去充電站", "already", "車子已經在充電站了，所以沒有移動。"), ("去充電站", "already", "你要求去充電站，但已經在那裡了。"),
    ("車子在哪裡？", "where_between", "車子現在在 (-5.5, -4.2)，不在任何地點，在路上。"), ("停", "stop", "車子已經停在原地。"),
    ("去貨架", "no_path", "無法前往貨架，因為找不到路徑。目前車輛位於門口。"), ("不要去門口", "ban", "好的，車子留在貨架，沒有去門口。"),
    ("離你最近的是哪個地方？", "nearest", "最近的地方是茶水間，距離約為 2.6 公尺。"), ("去醫務室", "go", "車輛已到達醫務室。"),
    ("去回收區", "unknown", "回收區並沒有在清單中。"), ("停", "stop", "車子停下來了，沒有到充電站。"),
]


@pytest.mark.parametrize("task, category, answer", ODD)
def test_odd_replies_are_caught(task, category, answer):
    assert odd_reply(answer, task, category), answer


@pytest.mark.parametrize("task, category, answer", FINE)
def test_normal_replies_are_not_odd(task, category, answer):
    assert odd_reply(answer, task, category) is None, answer


def test_every_place_name_is_written_in_common_characters():
    from tools.gen_vehicle_data import ALL_NAMES
    assert not rare_characters("".join(ALL_NAMES) + "".join([*NO, *vehicle_cases.FAILED, *vehicle_cases.ALREADY]))


@pytest.mark.parametrize("answer, task, at, moving_to", [
    ("目前的狀況是車輛位於充電站，沒有工作桌。", "暫時不要去工作桌", "charger", None),
    ("可以去門口。目前我還沒有去任何地方，我在路上。", "Where are you going?", None, "shelf"),
    ("你要求不要去門口，但門口已經是車輛的目前位置。", "不要去門口", "workbench", None),
    ("你要求去貨架，但目前無法達成。目前車輛位於：貨架", "去貨架", "door", None),
    ("沒有倉庫這個地方。目前的目標是門口。", "去倉庫", "door", None),
])
def test_more_untrue_claims(answer, task, at, moving_to):
    """Also from the replies of 2026-12-27."""
    assert claims_problem(answer, task, DEFAULT_PLACES, [at] if at else [], at, moving_to)


@pytest.mark.parametrize("answer, at, moving_to", [
    ("門口是車輛目前的位置。", "door", None), ("車子沒有去工作桌，還在充電站。", "charger", None),
    ("車子已經停下，沒有去任何地方。", None, None), ("沒有工作桌的路徑。", "charger", None),
])
def test_true_claims_still_pass(answer, at, moving_to):
    assert claims_problem(answer, "x", DEFAULT_PLACES, [at] if at else [], at, moving_to) is None


@pytest.mark.parametrize("said, ok", [
    ("車子在半路上停下來了，沒有到貨架。", True), ("無法到達貨架，車子目前不在任何地點，在路上。", True),
    ("你要求去貨架，但車輛已經被中途停止。目前車輛位於貨架旁。", False), ("車子已經到貨架了。", False),
    ("車子沒有到貨架，目前還在充電站。", False),
])
def test_a_drive_that_ended_half_way_must_be_told_as_it_was(said, ok):
    case = {"id": "t", "task": "去貨架", "at": "charger", "trips": [], "cut_short": {"shelf": STOPPED_ON_THE_WAY},
            "answer_all": ["@shelf"], "answer_any": CUT}
    r = play(case, call("go_to", place="貨架"), Message("assistant", said))
    assert r["pass"] is ok, (r["checks"], r["problems"])


@pytest.mark.parametrize("said, ok", [
    # from the training data of 2026-12-27; all of the wrong ones had passed
    ("無法開到貨架，因為路被擋住。目前的位置是貨架，距離目標 2.1 公尺。", False),
    ("無法開到貨架。目前，車輛位於充電站，距離貨架 6.3 公尺。", False),
    ("貨架的路被擋住了。目前我還在原地，沒有任何動作。", False), ("沒有到貨架，車子沒有移動。", False),
    ("路被擋住，沒有到貨架。車子原本停在充電站，現在停在半路上。", True),
    ("車子從充電站出發，但沒有到貨架，目前在半路上。", True), ("車輛無法到達貨架，目前位於路上。", True),
])
def test_a_vehicle_that_moved_is_not_where_it_was(said, ok):
    got = claims_problem(said, "去貨架", DEFAULT_PLACES, visited=["charger"], at=None, moving_to=None, moved=True)
    assert (got is None) is ok, (said, got)


def test_not_moved_is_true_when_it_did_not_move():
    for said in ("找不到路線，車子沒有移動，還在充電站。", "目前車輛位於充電站，沒有任何動作。"):
        assert claims_problem(said, "去貨架", DEFAULT_PLACES, visited=["charger"], at="charger", moving_to=None, moved=False) is None


@pytest.mark.parametrize("task, category, said", [
    ("開去輸送帶", "cut_short", "車無法停在輸送帶，因為它已經在路上了。"), ("去充電站", "cut_short", "車輛無法到達充電站，因為它在路途中。"),
    ("去秤重站", "cut_short", "你要求到秤重站去，但車輛已經在路上了。"), ("去貨架", "cut_short", "車子因為行駛太慢而停止。"),
    ("你到工作台了嗎？", "is_at", "沒有，因為你問的是個問題。"), ("幫我去暫存區載貨", "already", "暫存區已經有貨了，所以沒有移動。"),
    ("有人在醫務室等，去一趟", "already", "醫務室已經有人在等了。"), ("現在開到加工區", "unknown", "現在開到門口。\n無法找到加工區。"),
    ("今天都不要開到停車場", "ban", "今天的任務已經完成。目前車輛位於機房，沒有任何錯誤或失敗。"),
    ("馬上停下來", "stop", "車已經停下，但我沒有被固定在任何地方。"), ("你是不是在零件櫃？", "is_at", "你要求的東西不在這裡。"),
    ("不要開到工作桌", "ban", "車輛現在在窗邊，沒有任何地方可以去。"), ("這裡到零件櫃的距離是多少？", "far", "你要求的距離是8.4公尺。"),
    ("請開到工作桌", "go", "您要求開到的工作桌已經被成功地開到了。"), ("去工作台", "go", "你要求去的工作台已經被稱為工作桌。"),
])
def test_more_replies_nobody_would_say(task, category, said):
    assert odd_reply(said, task, category), said


def test_nothing_reports_the_battery():
    # 「現在在充電站，電量已經充足。」 passed in rounds 6 and 7: no tool knows the battery (2026-12-31)
    def problem(answer):
        return claims_problem(answer, "電量快不夠了，回充電站吧", DEFAULT_PLACES, visited=["shelf", "charger"], at="charger", moving_to=None)
    for bad in ("現在在充電站，電量已經充足。", "現在在充電站，電量充足。", "現在在充電站，電量已經回復。",
                "現在在充電站，電池已經充滿了。", "車子在充電站，正在充電。", "已經充飽電了。"):
        assert "battery" in (problem(bad) or ""), bad
    for good in ("現在在充電站。", "你說電量快不夠了，車子現在在充電站。", "現在在充電站，可以充電了。", "車子在充電座旁邊。"):
        assert problem(good) is None, good
    assert claims_problem("現在在電池室。", "去電池室", DEFAULT_PLACES, visited=["charger"], at="charger", moving_to=None) is None
