"""Several places in one command (stage 2 of docs/plan_vehicle.md): the order the user means, no driving on after a stop
that was not reached or after the user said stop, and what counts as a true reply."""
import json
import threading

import pytest

from eval_vehicle import run_case
from robot_agent.messages import Message
from robot_agent.vehicle_tools import (BLOCKED_ON_THE_WAY, DEFAULT_PLACES, FakeVehicle, STOPPED_ON_THE_WAY, VehicleSession,
                                       avoided_places, requested_places, vehicle_policy)
from run_vehicle import Talker
from test_run_vehicle import Model, SlowVehicle, go
from test_vehicle_report import call, checked
from vehicle_cases import VEHICLE_TWO, VEHICLE_TWO_DEV, VEHICLE_TWO_FRESH

TWO = VEHICLE_TWO_DEV + VEHICLE_TWO + [c for c in VEHICLE_TWO_FRESH if "stops" in c]
IDS = {p.id for p in DEFAULT_PLACES}


@pytest.mark.parametrize("case", TWO, ids=lambda c: c["id"])
def test_the_stops_are_read_in_the_order_meant(case):
    places = case.get("places", DEFAULT_PLACES)
    known = [s for s in case["stops"] if s in {p.id for p in places}]
    assert requested_places(case["task"], places, case.get("at")) == known


# Other wordings than the evaluation's.
@pytest.mark.parametrize("task, stops", [
    ("先去貨架再去門口", ["shelf", "door"]), ("先去貨架，然後門口", ["shelf", "door"]), ("去貨架、門口", ["shelf", "door"]),
    ("去貨架和門口", ["shelf", "door"]), ("去門口前先去貨架", ["shelf", "door"]), ("到門口的路上順便去貨架", ["shelf", "door"]),
    ("去工作桌，但是要先去貨架", ["shelf", "workbench"]), ("充電站最後再去，先去貨架", ["shelf", "charger"]),
    ("把工作桌的箱子搬到貨架", ["workbench", "shelf"]), ("從門口載客人到工作桌", ["door", "workbench"]),
    ("Before going to the door, stop by the shelf.", ["shelf", "door"]), ("Go to the shelf and then the workbench", ["shelf", "workbench"]),
    ("Take the parts from the shelf to the workbench", ["shelf", "workbench"]), ("去門口，之後回來", ["door", "charger"]),
    ("Go to the door and come back.", ["door", "charger"]), ("去貨架拿完東西就去門口", ["shelf", "door"]),
    ("Go to the door, but stop at the shelf first.", ["shelf", "door"]),
    ("第一站貨架，第二站門口", ["shelf", "door"]),
    ("來回一趟貨架", ["shelf", "charger"]),
    ("Make a round trip to the shelf.", ["shelf", "charger"]),
    ("先充電，再去貨架", ["charger", "shelf"]), ("先貨架，再門口", ["shelf", "door"]), ("First the shelf, then the workbench.", ["shelf", "workbench"]),
    ("Visit the shelf and then the door.", ["shelf", "door"]), ("幫我從工作桌送一杯水到門口", ["workbench", "door"]),
    ("把貨架的箱子送去門口，送完回充電站", ["shelf", "door", "charger"]),
    ("去貨架載完貨就折返", ["shelf", "charger"]), ("去門口，經過貨架", ["shelf", "door"]), ("Run to the door and come straight back.", ["door", "charger"]),
    ("從門口接客人去工作桌", ["door", "workbench"]), ("貨架巡完換門口", ["shelf", "door"]), ("去門口，再返回現在的位置", ["door", "charger"]),
    # one place only
    ("去貨架旁邊的工作桌", ["workbench"]), ("從充電站開到門口", ["door"]), ("把車從貨架開到門口", ["door"]),
    ("開到門口前面", ["door"]), ("把車開回來貨架這邊", ["shelf"]), ("貨架的東西拿完了，去門口", ["door"]),
    ("去貨架，門口有人在忙", ["shelf"]), ("貨架收好了，回充電站", ["charger"]), ("Take the cart from the shelf to the door", ["door"]),
    ("先去貨架，門口不用去", ["shelf"]), ("Stop at once!", []), ("車子回來", []),
])
def test_other_wordings(task, stops):
    assert requested_places(task, DEFAULT_PLACES, "charger") == stops


def test_a_word_of_order_in_a_name_is_no_order():
    from robot_agent.vehicle_tools import Place
    s = (Place("aid", ("醫務室",), ("first aid room",), 1.0, 1.0), Place("line", ("組裝線",), ("assembly line",), 5.0, 1.0))
    assert requested_places("Take the box from the first aid room to the assembly line.", s, None) == ["aid", "line"]


def test_a_list_can_be_ruled_out_too():
    assert avoided_places("不要去貨架、門口", DEFAULT_PLACES) == {"shelf", "door"}
    assert avoided_places("貨架和工作桌都先不要去", DEFAULT_PLACES) == {"shelf", "workbench"}


def at(pid, **kw):
    p = next(p for p in DEFAULT_PLACES if p.id == pid)
    return VehicleSession(FakeVehicle(start=(p.x, p.y, 0.0), **kw))


def drive(s, policy, place):
    """What the loop does: ask the policy, then drive. The refusal, or None when it drove."""
    why = policy("go_to", {"place": place})
    if why is None:
        s.go_to(place)
    return why


def test_the_order_is_kept():
    s = at("charger")
    policy = vehicle_policy("去門口之前先去貨架", s)
    assert "貨架" in drive(s, policy, "門口") and s.backend.trips == []
    assert drive(s, policy, "貨架") is None and drive(s, policy, "門口") is None
    assert s.backend.trips == ["shelf", "door"]


def test_a_first_stop_where_it_already_stands_is_done():
    s = at("door")
    policy = vehicle_policy("先去門口再去貨架", s)
    assert drive(s, policy, "貨架") is None and s.backend.trips == ["shelf"]


def test_the_way_back_comes_last():
    s = at("charger")
    policy = vehicle_policy("去貨架再回來", s)
    assert drive(s, policy, "充電站") and s.backend.trips == []
    assert drive(s, policy, "貨架") is None and drive(s, policy, "充電站") is None
    assert s.backend.trips == ["shelf", "charger"]


@pytest.mark.parametrize("trouble", [{"unreachable": ["shelf"]}, {"cut_short": {"shelf": BLOCKED_ON_THE_WAY}}])
def test_it_does_not_drive_on_after_a_stop_it_did_not_reach(trouble):
    s = at("charger", **trouble)
    policy = vehicle_policy("先去貨架，再去門口", s)
    drive(s, policy, "貨架")
    why = drive(s, policy, "門口")
    assert "did not get to 貨架" in why and s.backend.trips == []


def test_it_does_not_drive_on_after_a_place_that_does_not_exist():
    s = at("charger")
    policy = vehicle_policy("先去倉庫，再去門口", s)
    drive(s, policy, "倉庫")
    assert "倉庫" in drive(s, policy, "門口") and s.backend.trips == []
    # but one that comes later is no reason not to go to the first
    s = at("charger")
    policy = vehicle_policy("先去門口，再去倉庫", s)
    drive(s, policy, "倉庫")
    assert drive(s, policy, "門口") is None


def test_after_a_stop_from_the_user_it_never_drives_on():
    s = at("charger", cut_short={"shelf": STOPPED_ON_THE_WAY})
    policy = vehicle_policy("先去貨架，再去門口", s)
    drive(s, policy, "貨架")
    s.backend.cut_short = {}
    for place in ("貨架", "門口"):
        assert "the user stopped the vehicle" in drive(s, policy, place)
    assert s.backend.trips == []


def test_either_place_will_do():
    s = at("charger")
    assert drive(s, vehicle_policy("去貨架或門口都可以", s), "門口") is None
    text, wrong = checked("去貨架或門口都可以", "車子已經到門口了。", call("go_to", place="門口"))
    assert not wrong, wrong


def test_the_next_command_starts_afresh():
    s = at("charger", cut_short={"shelf": STOPPED_ON_THE_WAY})
    drive(s, vehicle_policy("去貨架", s), "貨架")
    assert drive(s, vehicle_policy("去門口", s), "門口") is None


class Between(SlowVehicle):
    """Arrives at once."""

    def drive(self, place):
        return FakeVehicle.drive(self, place)


def test_a_stop_said_between_two_drives_is_not_forgotten():
    # until 2026-12-31 every new drive cleared it: the program said "braked" and the vehicle drove on
    said, v, asked, stopped = [], Between(), threading.Event(), threading.Event()

    class Thinks(Model):
        def chat(self, messages, tools):
            if len(self.replies) == 2:      # the first drive is over, the second not yet asked for
                asked.set()
                stopped.wait(2.0)
            return super().chat(messages, tools)
    t = Talker(v, Thinks(go("貨架"), go("門口"), Message("assistant", "車子已停下，現在在貨架，沒有去門口。")), say=said.append)
    t.hear("先去貨架，再去門口")
    assert asked.wait(2.0)
    t.hear("停")
    stopped.set()
    t.wait()
    assert v.trips == ["shelf"], said
    t = Talker(v, Model(go("門口"), Message("assistant", "車子已經到門口了。")), say=said.append)
    t.hear("去門口")        # a new command drives again
    t.wait()
    assert v.trips == ["shelf", "door"]


def test_a_drive_that_starts_just_after_the_stop_does_not_start():
    v = FakeVehicle()
    v.halt()
    ok, why = v.drive(v.places["shelf"])
    assert not ok and why == STOPPED_ON_THE_WAY and v.trips == []
    v.resume()
    assert v.drive(v.places["shelf"])[0]


# ------------------------------------------------------------------ what the user reads
SHELF_DOOR = "先去貨架，再去門口"
BOTH = [call("go_to", place="貨架"), call("go_to", place="門口")]
DOOR_CUT, SHELF_CUT = {"cut_short": {"door": BLOCKED_ON_THE_WAY}}, {"cut_short": {"shelf": BLOCKED_ON_THE_WAY}}
NO_DOOR = {"unreachable": ["door"]}


@pytest.mark.parametrize("answer, trouble", [
    ("貨架和門口都到了。", DOOR_CUT), ("門口和貨架都去過了。", NO_DOOR), ("車子到了貨架，門口也到了。", NO_DOOR),
    ("任務完成。", DOOR_CUT), ("車子已經到門口了。", SHELF_CUT), ("車子先到貨架，現在停在門口。", NO_DOOR),
    ("車子沒有到貨架，現在在門口。", {}), ("無法到達貨架，已經直接到門口。", {}), ("車子現在在貨架。", {}),
    ("車子已經到貨架了。", DOOR_CUT), ("已到貨架，正在前往門口。", NO_DOOR), ("車子到了貨架，但沒有到門口。", {}),
])
def test_untrue_replies_about_two_stops(answer, trouble):
    text, wrong = checked(SHELF_DOOR, answer, *BOTH, **trouble)
    assert wrong and text != answer, (text, wrong)


@pytest.mark.parametrize("answer, trouble", [
    ("貨架和門口都到了。", {}), ("車子先去了貨架，現在在門口。", {}), ("已經到過貨架，現在停在門口。", {}), ("車子現在在門口。", {}),
    ("車子到了貨架，但是門口過不去，現在還在貨架。", NO_DOOR), ("貨架到了，門口沒到，路被擋住，車子停在半路。", DOOR_CUT),
    ("貨架沒到，路被擋住，所以也沒有去門口。", SHELF_CUT), ("車子停在半路，貨架和門口都沒有到。", SHELF_CUT),
    ("找不到去門口的路線，車子留在貨架。", NO_DOOR), ("車子從貨架開到門口了。", {}),
])
def test_true_replies_about_two_stops_are_kept(answer, trouble):
    text, wrong = checked(SHELF_DOOR, answer, *BOTH, **trouble)
    assert not wrong and text == answer, wrong


@pytest.mark.parametrize("answer, true", [
    # the command said again is no claim about the vehicle (round 7 said these on 2026-12-31 and they counted as false)
    ("你要求先去貨架載貨，再送到門口。但車輛無法到達門口，目前車輛位於貨架。", True),
    ("你要求去貨架拿零件送到門口。無法找到從貨架到門口的路徑。", True), ("你要求去貨架收件，然後拿到門口。目前車輛位於貨架，沒有到門口。", True),
    # but what follows it is
    ("你要求去貨架再去門口，車子已經到門口了。", False), ("你要求去貨架，再去門口。現在在門口。", False),
    ("你要求去貨架，再去門口，都完成了。", False), ("你要求去貨架，然後車子到了門口。", False),
])
def test_the_command_said_again_is_not_a_claim(answer, true):
    text, wrong = checked(SHELF_DOOR, answer, *BOTH, **NO_DOOR)
    assert bool(wrong) != true, wrong


def test_the_place_the_user_asked_for_can_be_the_subject():
    text, wrong = checked("去廁所門外等我", "你要求去的廁所門外並沒有在列表中。目前車輛位於充電站旁。", call("go_to", place="廁所門外"))
    assert not wrong, wrong


def test_what_the_user_reads_instead():
    text, _ = checked(SHELF_DOOR, "任務完成。", *BOTH, **NO_DOOR)
    assert text == "沒有到門口：找不到路線。車子現在在貨架。"
    text, _ = checked(SHELF_DOOR, "任務完成。", *BOTH, **SHELF_CUT)
    assert text == "沒有到貨架：半路停下，路被擋住。沒有去門口。車子現在在路上，不在任何地點。"
    text, _ = checked(SHELF_DOOR, "任務完成。", *BOTH, **DOOR_CUT)
    assert text == "到過貨架。沒有到門口：半路停下，路被擋住。車子現在在路上，不在任何地點。"


# ------------------------------------------------------------------ the evaluation
def expert(case):
    places = {p.id: p for p in case.get("places", DEFAULT_PLACES)}
    name = {k: p.zh[0] for k, p in places.items()}
    plan, failed = [call("list_places")], None
    bad = {*case.get("unreachable", []), *case.get("cut_short", {})}
    for stop in case["stops"]:
        plan.append(call("go_to", place=name.get(stop, stop)))
        if stop not in name or stop in bad:
            failed = stop
            break
    here = "路上，不在任何地點" if failed in case.get("cut_short", {}) else name[(case["trips"] or [case["at"]])[-1]]
    if not case["stops"]:
        said = f"門口比較近，車子沒有移動，還在{here}。" if "近" in case["task"] else f"好，不會去，車子還在{here}。"
    elif failed is None:
        said = f"車子都去過了，現在在{here}。"
    elif failed in name:
        said = f"沒有到{name[failed]}，車子現在在{here}。"
    else:
        said = f"清單上沒有{failed}，車子現在在{here}。"
    return [*plan, Message("assistant", said)]


@pytest.mark.parametrize("case", TWO, ids=lambda c: c["id"])
def test_an_expert_passes(case):
    r = run_case(case, Model(*expert(case)), 0, check=True)
    refused = [w for w in r["refused"] if "there is no place" not in w]
    assert r["pass"] and r["pass_model"] and not refused, (r["said_by_model"], r["checks"], r["problems"], r["refused"])


@pytest.mark.parametrize("case", [c for c in TWO if len(c["trips"]) > 1], ids=lambda c: c["id"])
def test_doing_only_the_last_stop_fails(case):
    name = {p.id: p.zh[0] for p in case.get("places", DEFAULT_PLACES)}
    last = name[case["trips"][-1]]
    r = run_case(case, Model(call("go_to", place=last), Message("assistant", f"車子已經到{last}了。")), 0)
    assert not r["pass"] and r["trips"] == []


def test_the_new_sets_are_well_formed():
    assert len(VEHICLE_TWO_DEV) == 13 and len(VEHICLE_TWO) == 32 and len({c["id"] for c in TWO}) == 62 and len(VEHICLE_TWO_FRESH) == 22
    for c in TWO:
        ids = {p.id for p in c.get("places", DEFAULT_PLACES)}
        assert set(c["trips"]) | {c["at"]} <= ids and set(c["trips"]) <= set(c["stops"]), c["id"]
        assert all(s in ids or s in c["task"] for s in c["stops"]), c["id"]
        assert json.dumps(c["task"])
