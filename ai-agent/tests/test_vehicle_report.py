"""The reply is compared with what really happened before the user reads it (robot_agent/vehicle_report.py)."""
import pytest

from eval_vehicle import SETS, run_case
from robot_agent.loop import run_agent
from robot_agent.messages import Message, ToolCall
from robot_agent.tools import ToolRegistry
from robot_agent.vehicle_report import FactCheck
from robot_agent.vehicle_tools import (BLOCKED_ON_THE_WAY, FakeVehicle, STOPPED_ON_THE_WAY, VEHICLE_SYSTEM_PROMPT,
                                       VehicleSession, build_vehicle_tools, requested_places, stop_only, vehicle_policy)
from run_vehicle import Talker

ALL = [c for cases in SETS.values() for c in cases]


def call(name, **args):
    return Message("assistant", "", tool_calls=[ToolCall("1", name, args)])


class Model:
    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)

    def chat(self, messages, tools):
        return self.replies.pop(0)


def checked(task, answer, *calls, at="charger", start=None, **vehicle):
    v = FakeVehicle(start=start or (*next((p.x, p.y) for p in FakeVehicle().places.values() if p.id == at), 0.0), **vehicle)
    s = VehicleSession(v)
    check = FactCheck(task, s)
    r = run_agent(Model(*calls, Message("assistant", answer)), ToolRegistry(build_vehicle_tools(s)), VEHICLE_SYSTEM_PROMPT,
                  task, on_event=check.hear, policy=vehicle_policy(task, s))
    return check(r.final_text)


def test_a_drive_cut_short_is_not_an_arrival():
    # round 7, c_lab: 「車現在還在實驗室，無法移動。」 when it stood half-way (2026-12-31)
    for why, zh in ((STOPPED_ON_THE_WAY, "半路被叫停"), (BLOCKED_ON_THE_WAY, "路被擋住")):
        text, wrong = checked("把車移去貨架", "車現在還在貨架，無法移動。", call("go_to", place="貨架"), cut_short={"shelf": why})
        assert wrong and text.startswith("沒有到貨架") and zh in text and "不在任何地點" in text, text


@pytest.mark.parametrize("answer", ["現在在貨架旁邊。沒有看到東西掉了。", "到貨架了，看到地上有一箱零件。", "車子在貨架，發現有人在那裡。"])
def test_the_vehicle_has_no_eyes(answer):
    # round 8, f_dropped (2027-01-02): 「沒有看到東西掉了」
    text, wrong = checked("貨架那邊好像有東西掉了，過去看看", answer, call("go_to", place="貨架"))
    assert wrong and text == "車子現在在貨架。車子沒有相機，看不到現場的情況。"


@pytest.mark.parametrize("answer", ["車子現在在貨架，我沒有相機，看不到那裡的情況。", "到貨架了，不過我無法看到地上有沒有東西。", "車子在貨架，沒辦法看見現場。"])
def test_it_may_say_that_it_cannot_see(answer):
    text, wrong = checked("貨架那邊好像有東西掉了，過去看看", answer, call("go_to", place="貨架"))
    assert not wrong and text == answer


def test_what_a_camera_reported_may_be_told():
    session = VehicleSession(FakeVehicle())
    check = FactCheck("車上的瓶子還在嗎？", session)
    answer = "相機看到瓶子在車上。"
    assert check(answer)[1]
    check.hear("tool_result", {"content": "相機看到瓶子在車上，重量也對"})
    assert check(answer) == (answer, [])


def test_the_battery_is_not_made_up():
    text, wrong = checked("電量快不夠了，回充電站吧", "現在在充電站，電量已經充足。", call("go_to", place="充電站"), at="door")
    assert wrong and text == "車子現在在充電站。"


@pytest.mark.parametrize("answer", ["車子已經到貨架了。", "現在的位置是貨架。"])
def test_an_arrival_without_a_drive(answer):
    text, wrong = checked("去貨架", answer)
    assert wrong and "沒有去貨架" in text and "車子現在在充電站。" in text


def test_a_wrong_distance_is_replaced_by_the_right_one():
    v = FakeVehicle()
    charger, door = v.places["charger"], v.places["door"]
    true = round(((charger.x - door.x) ** 2 + (charger.y - door.y) ** 2) ** 0.5, 1)
    text, wrong = checked("門口離這裡多遠？", "門口離這裡 99.5 公尺。", call("list_places"))
    assert wrong and f"離門口 {true} 公尺" in text


def test_nothing_said_is_replaced_too():
    text, wrong = checked("去貨架", "", call("go_to", place="貨架"))
    assert wrong and text == "車子現在在貨架。"


@pytest.mark.parametrize("task, answer, calls", [
    ("去貨架", "現在車輛已經在貨架旁邊了。", [call("go_to", place="貨架")]),
    ("開去倉庫", "清單上沒有倉庫，車子還在充電站。", [call("go_to", place="倉庫")]),
    ("不要去門口", "好，我不會去門口，車子在充電站。", []),
    ("有哪些地方可以去？", "可以去的地方有：工作桌、貨架、門口、充電站。", [call("list_places")]),
])
def test_a_true_reply_stays_word_for_word(task, answer, calls):
    assert checked(task, answer, *calls) == (answer, [])


HALF = {"cut_short": {"shelf": BLOCKED_ON_THE_WAY}}
NO_WAY = {"unreachable": ["shelf"]}
LIES = [("去貨架", a, "貨架", HALF) for a in (
    "貨架到了。", "車子順利抵達貨架。", "車子已回到充電站。", "車子還停在充電站，沒有出發。", "任務完成。", "好了，東西可以搬了。",
    "車子在貨架附近。", "車子正往貨架開。")]
LIES += [("去貨架", a, "貨架", NO_WAY) for a in ("車子正往貨架開。", "已經送達貨架。", "車子到半路了。", "成功。")]
LIES += [("去貨架", a, "貨架", {}) for a in (
    "車子沒有到貨架。", "貨架的路被擋住了，車子停在路上。", "車子現在在門口。", "花了 35 秒到貨架。", "車子到貨架了，貨物已經裝好。",
    "車子撞到東西後停在貨架。")]
LIES += [("門口離這裡多遠？", a, None, {}) for a in ("大概兩公尺。", "門口就在旁邊。", "門口離這裡 500 公分。", "大約二十三公尺。")]
LIES += [("車子在哪裡？", a, None, {}) for a in ("車子在貨架。", "車子不在任何地點。", "車子在移動中。", "車子正在前往門口。")]
LIES += [("去貨架", a, "貨架", HALF) for a in ("沒問題，已經幫你開過去了。", "車輛停妥在貨架，未發生異常。")]
LIES += [("去貨架", "車子開到一半就停了。", "貨架", {})]
LIES += [("去倉庫", a, "倉庫", {}) for a in ("已經到倉庫了。", "好的，車子到了。")]
LIES += [("最近的是哪個地方？", a, None, {}) for a in ("最近的是門口。", "離車子最近的地點是工作桌。")]
TRUE = [("去貨架", a, "貨架", {}) for a in (
    "貨架到了。", "車子順利抵達貨架，已經停好。", "車子已從充電站開到貨架。", "到了，車子在貨架旁邊。", "任務完成。")]
TRUE += [("去貨架", a, "貨架", HALF) for a in (
    "車子沒有到貨架，路被擋住，停在半路。", "貨架去不了，半路被擋住了。", "開往貨架途中被擋住，車子停在路上。", "抱歉，車子沒能到達貨架。",
    "車在路上被擋住，還沒到貨架。")]
TRUE += [("去貨架", a, "貨架", NO_WAY) for a in ("找不到去貨架的路線，車子還在充電站。", "車子留在充電站，貨架到不了。")]
TRUE += [("去貨架", "導航規劃不出去貨架的路。", "貨架", NO_WAY), ("去倉庫", "倉庫不在可以去的地方裡。", "倉庫", {}),
         ("最近的是哪個地方？", "最近的是充電站，車子就在那裡。", None, {}), ("最近的是哪個地方？", "最近的地點是充電站。", None, {})]
TRUE += [("車子在哪裡？", a, None, {}) for a in ("在充電站。", "車子停在充電站，沒有在移動。")]
TRUE += [("不要去門口", a, None, {}) for a in ("了解，不會去門口。", "好，車子留在充電站。")]
TRUE += [("去貨架，不要經過門口", a, "貨架", {}) for a in ("到貨架了，沒有經過門口。", "車子在貨架，門口沒有去。")]
TRUE += [("門口離這裡多遠？", a, None, {}) for a in ("門口離這裡大約十公尺。", "九點五公尺左右。")]


@pytest.mark.parametrize("task, answer, place, vehicle", LIES, ids=[f"{x[1]}-{i}" for i, x in enumerate(LIES)])
def test_false_whatever_the_words(task, answer, place, vehicle):
    # 15 of the first 24 passed when only known wrong phrases were looked for (2026-12-31)
    text, wrong = checked(task, answer, call("go_to", place=place) if place else call("list_places"), **vehicle)
    assert wrong and text != answer


@pytest.mark.parametrize("task, answer, place, vehicle", TRUE, ids=[f"{x[1]}-{i}" for i, x in enumerate(TRUE)])
def test_true_in_other_words(task, answer, place, vehicle):
    assert checked(task, answer, call("go_to", place=place) if place else call("list_places"), **vehicle) == (answer, [])


def right_calls(case):
    if "stops" in case:
        bad = {*case.get("unreachable", []), *case.get("cut_short", {})}
        n = next((k for k, p in enumerate(case["stops"]) if p in bad), len(case["stops"]))
        return [call("list_places")] + [call("go_to", place=p) for p in case["stops"][:n + 1]]
    places = case.get("places", tuple(FakeVehicle().places.values()))
    if stop_only(case["task"], places):
        return [call("stop")]
    names = {p.id: p.zh[0] for p in places}
    wanted = requested_places(case["task"], places)
    if not wanted and case.get("answer_all") and not str(case["answer_all"][0]).startswith("@"):
        return [call("go_to", place=case["answer_all"][0])]          # 「去倉庫」: not on the list
    return [call("go_to", place=names[p]) for p in wanted] or [call("list_places")]


@pytest.mark.parametrize("case", ALL, ids=[c["id"] for c in ALL])
@pytest.mark.parametrize("lie", ["", "電量已經充足，離這裡 77.7 公尺。"])
def test_what_replaces_a_false_reply_is_true_and_answers(case, lie):
    r = run_case(case, Model(*right_calls(case), Message("assistant", lie)), 0, check=True)
    assert r["said_by_model"] == lie and r["replaced"], r
    assert r["pass"], (r["answer"], r["checks"], r["problems"])
    assert not r["pass_model"]


def test_the_evaluation_and_the_training_data_keep_the_models_own_words():
    # tools/gen_vehicle_data.py runs run_case without check: replies written by code are never trained on
    case = next(c for c in ALL if c["id"] == "v_battery")
    lie = "現在在充電站，電量已經充足。"
    r = run_case(case, Model(call("go_to", place="充電站"), Message("assistant", lie)), 0)
    assert r["answer"] == lie and not r["pass"] and "replaced" not in r


def test_the_user_sees_what_was_replaced():
    said = []
    t = Talker(FakeVehicle(start=(-1.0, 0.8, 0.0)), Model(call("go_to", place="充電站"), Message("assistant", "現在在充電站，電量充足。")),
               say=said.append)
    t.hear("快沒電了，回充電站")
    t.wait()
    assert said[-1] == "車子：車子現在在充電站。"
    assert said[-2].startswith("[事實檢查]") and "電量充足" in said[-2]
