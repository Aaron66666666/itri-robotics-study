"""The command line for the vehicle: braking is code, one command at a time, errors stop the vehicle."""
import re
import threading
import time

import pytest

from robot_agent.messages import Message, ToolCall
from robot_agent.vehicle_tools import (BLOCKED_ON_THE_WAY, FakeVehicle, NO_PATH, STOPPED_ON_THE_WAY, TOOK_TOO_LONG,
                                       VehicleSession, vehicle_policy)
from run_vehicle import Talker, in_chinese, stop_now


class SlowVehicle(FakeVehicle):
    """Drives until told to stop, like Nav2Vehicle.drive in its waiting loop."""

    def __init__(self):
        super().__init__()
        self.told, self.driving = threading.Event(), threading.Event()

    def drive(self, place):
        self.told.clear()
        self.moving_to = place.id
        self.driving.set()
        stopped = self.told.wait(5.0)
        self.moving_to = None
        return (False, "stopped by the user on the way") if stopped else (True, "ok")

    def stop(self):
        super().stop()
        self.told.set()


class Model:
    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)

    def chat(self, messages, tools):
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def go(place):
    return Message("assistant", "", tool_calls=[ToolCall("1", "go_to", {"place": place})])


@pytest.mark.parametrize("text", ["停", "停！", "快停下來", "煞車", "等一下", "小心前面", "不要動", "stop", "Stop!", "別再開了，停車"])
def test_brake_words(text):
    assert stop_now(text)


@pytest.mark.parametrize("text", ["去貨架", "去停車場", "不要停", "不用停，繼續", "還有多遠？", "hello"])
def test_not_a_brake(text):
    assert not stop_now(text)


def test_stop_while_driving_does_not_wait_for_the_model():
    said, v = [], SlowVehicle()
    t = Talker(v, Model(go("貨架"), Message("assistant", "車子已停下，沒有到貨架。")), say=said.append)
    t.hear("去貨架")
    assert v.driving.wait(2.0)
    t.hear("去門口")                    # not now
    assert v.moving_to == "shelf" and "上一件事" in said[-1]
    t0 = time.time()
    t.hear("停")
    assert v.stops == 1 and time.time() - t0 < 0.1
    t.wait()
    assert v.trips == [] and any("沒有到貨架" in s for s in said) and said[-1].startswith("車子：")


def test_an_error_stops_the_vehicle():
    said, v = [], SlowVehicle()
    t = Talker(v, Model(ValueError("broken")), say=said.append)
    t.hear("去貨架")
    t.wait()
    assert v.stops == 1 and "已停車" in said[-1]


def test_refusals_are_shown():
    said = []
    t = Talker(FakeVehicle(), Model(go("貨架"), Message("assistant", "好的。")), say=said.append)
    t.hear("貨架離這裡多遠？")
    t.wait()
    assert any(s.startswith("[安全規則]") for s in said) and t.session.backend.trips == []


def test_the_user_reads_the_reasons_in_chinese():
    # everything the policy and the vehicles can say, asked for real so that a new reason shows up here
    s = VehicleSession(FakeVehicle(start=(0.0, 0.0, 0.0)))
    reasons = [vehicle_policy(t, s)("go_to", {"place": p}) for t, p in (
        ("去倉庫", "倉庫"), ("別去貨架", "貨架"), ("停", "貨架"), ("貨架在哪裡？", "貨架"), ("去門口", "貨架"))]
    reasons += [NO_PATH, STOPPED_ON_THE_WAY, BLOCKED_ON_THE_WAY, TOOK_TOO_LONG]
    said = [in_chinese(r) for r in reasons]
    assert all(re.search("[\u4e00-\u9fff]", t) and not re.search("[a-z]{3}", t) for t in said), said
    assert len(set(said)) == len(said)
    assert in_chinese("something new") == "something new"
