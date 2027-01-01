"""Ways to ask for a place that the first new site (a home, 2027-01-02) brought up. The model had understood all of them;
the rules had not, and refused the drive. And one drive that should have been refused: 「開到浴室門口」 is not 「門口」."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot_agent.vehicle_tools import DEFAULT_PLACES, FakeVehicle, VehicleSession, avoided_places, requested_places, vehicle_policy  # noqa: E402


@pytest.mark.parametrize("task, places", [
    # where somebody stands, and then "come"
    ("我在貨架這邊，過來一下", ["shelf"]),
    ("我人在貨架，你過來", ["shelf"]),
    ("貨架這邊需要你，過來吧", ["shelf"]),
    ("I'm at the shelf, come over here.", ["shelf"]),
    ("你可以過來嗎？我在貨架", ["shelf"]),
    ("小陳在貨架，把這個拿給他", ["shelf"]),
    # a correction
    ("不是貨架，是門口啦", ["door"]),
    ("不是貨架，是門口才對", ["door"]),
    ("不對，我說的是門口，不是貨架", ["door"]),
    ("我要的不是貨架，而是工作桌", ["workbench"]),
    ("不是叫你去貨架，是門口", ["door"]),
    ("剛剛說錯了，是門口", ["door"]),
    ("改成貨架好了", ["shelf"]),
    # a round
    ("工作桌、貨架都繞一圈，最後回充電站", ["workbench", "shelf", "charger"]),
    ("到處繞一下，貨架跟工作桌都要", ["shelf", "workbench"]),
    # no 去 or 到 between the verb and the place
    ("把這箱料送貨架", ["shelf"]),
    ("這個放貨架", ["shelf"]),
    ("這個放貨架就好了", ["shelf"]),
    ("東西幫我拿門口", ["door"]),
    ("往貨架", ["shelf"]),
    ("快來貨架", ["shelf"]),
    ("停貨架旁邊", ["shelf"]),
    ("麻煩貨架一趟", ["shelf"]),
    ("下一站貨架", ["shelf"]),
    ("在貨架待命", ["shelf"]),
    ("貨架有人叫車", ["shelf"]),
    # something is there, and then "fetch it"
    ("貨架那邊有一箱料，去載一下", ["shelf"]),
    ("工具放在貨架，幫我去拿", ["shelf"]),
    ("貨架有一箱零件，去載來工作桌", ["shelf", "workbench"]),
    ("工作桌在等零件，去貨架拿到工作桌", ["shelf", "workbench"]),
    ("貨架拿一箱料，送去門口", ["shelf", "door"]),
    ("貨架拿了一箱料，送去門口", ["door"]),
    ("工作桌的燈還開著，去關一下", ["workbench"]),
    ("除了貨架，還要去門口", ["shelf", "door"]),
])
def test_asks_for(task, places):
    assert requested_places(task, DEFAULT_PLACES, "charger") == places


@pytest.mark.parametrize("task", [
    "貨架那邊有人在工作", "我把東西放貨架了", "貨架是空的", "貨架好亂", "門口是不是開著？", "你剛剛是從貨架來的嗎？", "這箱料昨天就送貨架了",
    "先去一趟倉庫，我在貨架", "車子不是在門口，是在貨架", "車子不是在門口，是貨架", "大門開著嗎？", "貨架那邊沒有人在等你", "你繞了好大一圈",
])
def test_does_not_ask_for_a_drive(task):
    assert requested_places(task, DEFAULT_PLACES, "charger") == []


@pytest.mark.parametrize("task", ["去大門口", "把垃圾拿去大門口", "從大門口開到貨架"])
def test_overlapping_names_do_not_crash(task):
    """大門 and 門口 are both names of the door, and 「大門口」 holds both: the rules raised StopIteration until 2027-01-02."""
    assert requested_places(task, DEFAULT_PLACES, "charger") == (["shelf"] if "貨架" in task else ["door"])


@pytest.mark.parametrize("task", ["不是貨架，是門口啦", "除了貨架，其他地方都去一下", "除貨架以外都可以去"])
def test_rules_out(task):
    assert avoided_places(task, DEFAULT_PLACES) == {"shelf"}


@pytest.mark.parametrize("task, places", [
    ("開到倉庫門口", []), ("去會議室門口等我", []), ("電梯門口有人在等，過去一下", []), ("Go to the meeting room door.", []),
    ("Drive to the office entrance, please.", []),
    ("去門口", ["door"]), ("把貨架的料載到門口", ["shelf", "door"]), ("Go to the door.", ["door"]), ("貨架和門口都去一下", ["shelf", "door"]),
])
def test_the_door_of_another_room_is_not_the_door(task, places):
    assert requested_places(task, DEFAULT_PLACES, "charger") == places


def test_the_door_of_another_room_is_on_no_list():
    session = VehicleSession(FakeVehicle())
    assert session.resolve("倉庫門口") is None and session.resolve("門口") == "door" and session.resolve("大門口") == "door"
    assert "there is no place '倉庫門口'" in vehicle_policy("開到倉庫門口", session)("go_to", {"place": "倉庫門口"})
