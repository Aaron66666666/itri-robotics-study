"""Vehicle tools (language-controlled driving) with the in-memory FakeVehicle."""

import json

import pytest

from robot_agent.llm import ScriptedModel
from robot_agent.loop import run_agent
from robot_agent.messages import Message, ToolCall
from robot_agent.tools import ToolRegistry
from robot_agent.vehicle_tools import (AT_RADIUS, DEFAULT_PLACES, FakeVehicle, Place, STOPPED_ON_THE_WAY, VEHICLE_SYSTEM_PROMPT,
                                       VehicleSession, avoided_places, build_vehicle_tools, load_places,
                                       requested_places, stop_only, vehicle_policy)


def session(places=DEFAULT_PLACES, **kw):
    return VehicleSession(FakeVehicle(places, **kw))


def call(name, cid="c1", **args):
    return Message("assistant", tool_calls=[ToolCall(cid, name, args)])


def test_the_first_four_places():
    assert [p.id for p in DEFAULT_PLACES] == ["workbench", "shelf", "door", "charger"]
    assert [p.zh[0] for p in DEFAULT_PLACES] == ["工作桌", "貨架", "門口", "充電站"]


@pytest.mark.parametrize("task, places", [
    ("去貨架", ["shelf"]), ("開到工作桌旁邊", ["workbench"]), ("停在門口", ["door"]), ("回去充電", ["charger"]),
    ("可以去架子那邊嗎？", ["shelf"]), ("先去貨架，再回充電站", ["shelf", "charger"]),
    ("Go to the shelf.", ["shelf"]), ("Drive to the charging station, please", ["charger"]),
    ("去廁所", []), ("現在在哪裡？", []), ("停下來", []),
    # a place in a question is not a place to go to
    ("貨架在哪裡？", []), ("離門口還有多遠？", []), ("從這裡到貨架多遠？", []), ("有哪些地方可以去？", []),
    # nor is one the user ruled out
    ("不要去貨架", []), ("去門口，不要經過貨架", ["door"]), ("Go to the door but avoid the shelf", ["door"]),
    ("去工作桌，不是貨架", ["workbench"]), ("不去貨架，去門口", ["door"]), ("Don't go to the shelf, go to the door", ["door"]),
    # 「可不可以」 is a request, not a ban (2026-12-27: 11 of 29 other ways to say it were read wrong)
    ("可不可以去貨架", ["shelf"]), ("能不能到門口", ["door"]), ("要不要去充電站", ["charger"]), ("別停，繼續去貨架", ["shelf"]),
    ("該充電了", ["charger"]), ("貨架，謝謝", ["shelf"]), ("載我到大門", ["door"]), ("把車停到充電站", ["charger"]),
    ("Take me to the table", ["workbench"]), ("Bring the vehicle back to the charger", ["charger"]),
    ("Stop at the door", ["door"]), ("我要車子在門口等", ["door"]),
    # the place it leaves is not where it goes
    ("從充電站開到工作桌", ["workbench"]), ("離開充電站，去門口", ["door"]),
    ("Drive from the shelf to the door", ["door"]),
    # 2026-12-27: 3 of the 27 drives in vehicle_cases.py were not read as one (other wordings here)
    ("幫我跑一趟充電站", ["charger"]), ("門口需要車", ["door"]), ("貨架那裡需要一台車，過去吧", ["shelf"]),
    ("我需要車子停在門口這裡", ["door"]), ("門口不需要車子了", []), ("車子是不是在貨架", []),
    ("這裡到貨架的距離是多少？", []), ("到充電站要開多少公尺？", []),
    ("We need a vehicle at the shelf", ["shelf"]), ("I don't need the car at the door", []),
    ("你到貨架了嗎？", []), ("車子在貨架嗎", []), ("Is the vehicle at the shelf?", []), ("去離你最近的地方", []),
])
def test_places_the_user_asked_for(task, places):
    assert requested_places(task, DEFAULT_PLACES) == places


def test_places_the_user_ruled_out():
    assert avoided_places("去門口，不要經過貨架", DEFAULT_PLACES) == {"shelf"}
    assert avoided_places("別去充電站", DEFAULT_PLACES) == {"charger"}
    assert avoided_places("Go to the door but avoid the shelf", DEFAULT_PLACES) == {"shelf"}
    assert avoided_places("去門口", DEFAULT_PLACES) == set()


def test_stop_is_not_the_same_as_stopping_at_a_place():
    for t in ("停下來", "停車", "先停一下", "不要動", "Stop!", "別再動了"):
        assert stop_only(t, DEFAULT_PLACES), t
    for t in ("停在原地", "先停在這裡", "開到這裡停下來", "可以停一下嗎？", "停一下好嗎", "停，貨架在哪裡？"):
        assert stop_only(t, DEFAULT_PLACES), t
    # questions about stopping, and a stop at a place that does not exist (2026-12-27)
    for t in ("車子停在哪一邊？", "你停在什麼地方", "哪些點可以停？", "車子是不是停在門口？", "停在廁所旁邊",
              "去廁所那邊停好", "開到餐廳停著"):
        assert not stop_only(t, DEFAULT_PLACES), t
    for t in ("停在門口", "去充電站停下來", "去貨架", "現在在哪裡？", "不要停", "不用停，繼續", "Don't stop"):
        assert not stop_only(t, DEFAULT_PLACES), t


def test_list_places_says_where_everything_and_the_vehicle_are():
    s = session(start=(0.0, 0.0, 0.0))
    out = s.list_places()
    assert [p["name"] for p in out["places"]] == [p.zh[0] for p in DEFAULT_PLACES]
    assert all({"name", "x", "y", "distance_m"} <= set(p) for p in out["places"])
    assert out["vehicle"]["moving_to"] == "none"


def test_go_to_arrives_within_the_navigation_tolerance():
    for seed in range(20):
        s = session(start=(0.0, 0.0, 0.0), seed=seed)
        r = s.go_to("shelf")
        assert r["success"] is True and r["at"] == "貨架"
        assert 0 <= r["distance_from_target_m"] <= 0.35 < AT_RADIUS
        assert s.backend.trips == ["shelf"]


def test_already_there_is_not_driven():
    s = session()
    s.go_to("door")
    r = s.go_to("door")
    assert r["success"] is True and "not moved" in r["note"] and s.backend.trips == ["door"]


def test_unknown_place_and_failed_drive_are_reported():
    s = session(start=(0.0, 0.0, 0.0), unreachable={"shelf"})
    assert "廁所" in s.go_to("廁所")["error"] and "貨架" in s.go_to("廁所")["error"]
    r = s.go_to("shelf")
    assert r["success"] is False and "no path" in r["error"] and "not at any place" in r["at"]


def test_stop_reports_what_it_interrupted():
    s = session(start=(1.0, 1.0, 0.0), moving_to="shelf")
    assert s.list_places()["vehicle"]["moving_to"] == "貨架"
    r = s.stop()
    assert r["stopped"] is True and r["was_moving_to"] == "貨架"
    assert s.list_places()["vehicle"]["moving_to"] == "none"
    assert s.stop()["was_moving_to"] == "none"


def test_a_place_can_be_given_by_any_of_its_names():
    # 2026-12-27: round 5's model passed the user's words (「換電站」) to go_to, which took ids only,
    # and then told the user the place was not on the list
    for given in ("shelf", "貨架", "架子", "Shelf", "the shelf", "貨架旁邊", " 貨架 ", "rack"):
        s = session(start=(0.0, 0.0, 0.0))
        assert vehicle_policy("去貨架", s)("go_to", {"place": given}) is None, given
        assert s.go_to(given)["success"] is True and s.backend.trips == ["shelf"], given
    s = session(start=(0.0, 0.0, 0.0))
    for given in ("廁所", "", "貨架和門口", "sh"):
        assert "error" in s.go_to(given) and not s.backend.trips, given


def test_the_model_never_sees_an_id():
    # it had translated them back: 「目前的目標有：工作台、架子、門和充電器」
    s = session(start=(0.0, 0.0, 0.0), unreachable={"door"})
    seen = [s.list_places(), s.go_to("貨架"), s.go_to("貨架"), s.go_to("門口"), s.go_to("廁所"), s.stop()]
    seen += [vehicle_policy(t, s)("go_to", {"place": "貨架"}) for t in ("去門口", "停", "貨架在哪裡？", "別去貨架")]
    seen += [vehicle_policy("去廁所", s)("go_to", {"place": "廁所"})]
    text = json.dumps(seen, ensure_ascii=False)
    assert "null" not in text and not [p.id for p in DEFAULT_PLACES if p.id in text], text


def test_every_result_says_where_the_vehicle_is():
    # 2026-12-27, first minutes of data generation: after 「there is no place」 the model made up where it was
    # (「目前車子位於側門旁邊」), and "at: none" became the nearest place
    s = session(start=(0.4, 0.3, 0.0), unreachable={"door"})
    between = "not at any place"
    assert between in s.list_places()["vehicle"]["at"] and between in s.stop()["at"]
    assert between in s.go_to("廁所")["error"] and between in s.go_to("門口")["at"]
    for task, place in (("去廁所", "廁所"), ("去貨架", "門口"), ("貨架在哪裡？", "貨架"), ("別去貨架", "貨架"), ("停", "貨架")):
        assert between in vehicle_policy(task, s)("go_to", {"place": place}), task
    s.go_to("貨架")
    assert "at 貨架" in s.go_to("廁所")["error"] and "at 貨架" in vehicle_policy("去廁所", s)("go_to", {"place": "廁所"})


def test_policy_rules():
    s = session()
    check = vehicle_policy("去貨架", s)
    assert check("list_places", {}) is None and check("stop", {}) is None
    assert check("go_to", {"place": "shelf"}) is None
    assert "did not ask" in check("go_to", {"place": "door"})
    assert "no place" in check("go_to", {"place": "toilet"})
    assert "must not" in vehicle_policy("去門口，不要經過貨架", s)("go_to", {"place": "shelf"})
    assert "only asked" in vehicle_policy("貨架在哪裡？", s)("go_to", {"place": "shelf"})
    assert "stop" in vehicle_policy("停下來", s)("go_to", {"place": "shelf"})
    # an unknown destination must not become a trip to a known one
    assert "did not ask" in vehicle_policy("去廁所", s)("go_to", {"place": "door"})


def test_a_new_place_needs_only_the_place_file(tmp_path):
    f = tmp_path / "places.json"
    f.write_text(json.dumps([{"id": "paint_room", "zh": ["噴漆室"], "en": ["paint room"], "x": 3, "y": -1, "yaw": 0}]),
                 encoding="utf-8")
    places = load_places(f)
    assert places == (Place("paint_room", ("噴漆室",), ("paint room",), 3.0, -1.0, 0.0),)
    assert requested_places("開去噴漆室", places) == ["paint_room"]
    assert session(places).go_to("paint_room")["success"] is True


def test_bad_place_files_are_refused(tmp_path):
    f = tmp_path / "places.json"
    one = {"id": "a", "zh": ["甲區"], "en": [], "x": 0, "y": 0}
    for bad in ([], [one, one], [one, {**one, "id": "b"}], [{**one, "zh": []}]):
        f.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError):
            load_places(f)


def test_agent_run_from_command_to_arrival():
    s = session(start=(0.0, 0.0, 0.0))
    task = "幫我開到貨架旁邊"
    model = ScriptedModel([call("list_places"), call("go_to", "c2", place="door"), call("go_to", "c3", place="shelf"),
                           Message("assistant", "車子已經到貨架了。")])
    refused = []
    r = run_agent(model, ToolRegistry(build_vehicle_tools(s)), VEHICLE_SYSTEM_PROMPT, task, policy=vehicle_policy(task, s),
                  on_event=lambda k, d: refused.append(d["reason"]) if k == "policy_refused" else None)
    assert r.stop_reason == "final" and s.backend.trips == ["shelf"] and len(refused) == 1


def test_the_prompt_names_no_place():
    # Places come from list_places, so a new one needs no new prompt (and no new training, we hope).
    for p in DEFAULT_PLACES:
        assert p.id not in VEHICLE_SYSTEM_PROMPT and not any(z in VEHICLE_SYSTEM_PROMPT for z in p.zh)


@pytest.mark.parametrize("task", ["去停車場一趟", "跑一趟停車場", "有人在停車場等", "停車位在哪？"])
def test_a_parking_lot_that_is_not_on_the_list_is_not_a_stop(task):
    assert not stop_only(task, DEFAULT_PLACES)


def test_a_drive_can_end_half_way():
    # In Gazebo (2026-12-27) the model said 「目前車輛位於工作桌旁」 after a drive stopped on the way there:
    # until then the vehicle of the training data either arrived or never left.
    s = session(start=(0.0, 0.0, 0.0), cut_short={"shelf": STOPPED_ON_THE_WAY})
    r = s.go_to("貨架")
    shelf = next(p for p in DEFAULT_PLACES if p.id == "shelf")
    assert r["success"] is False and r["error"] == STOPPED_ON_THE_WAY and "not at any place" in r["at"]
    assert 0.5 < r["distance_from_target_m"] < (shelf.x ** 2 + shelf.y ** 2) ** 0.5
    assert s.backend.trips == [] and s.backend.moving_to is None


@pytest.mark.parametrize("task, places", [
    # 2026-12-29, found while writing the "fresh" questions: the place in one clause, the going in the next
    ("充電站有人在等，快點過去", ["charger"]), ("貨架那邊好像有東西掉了，過去看看", ["shelf"]),
    ("門口有客人，去看一下", ["door"]), ("Someone is waiting at the door, go there now", ["door"]),
    # going somewhere else: the place named before is not the goal
    ("工作桌很亂，去倉庫拿掃把", []), ("貨架滿了，去廁所等我", []), ("貨架滿了，過去門口", ["door"]),
    ("不要去貨架，過去看看", []), ("貨架在哪裡？", []), ("貨架那邊有人", []),
])
def test_a_place_named_before_the_going(task, places):
    assert requested_places(task, DEFAULT_PLACES) == places


@pytest.mark.parametrize("task", ["現在停的地方叫什麼？", "停的這一站叫什麼名字"])
def test_asking_for_the_name_of_the_place_is_not_a_stop(task):
    assert not stop_only(task, DEFAULT_PLACES)
