"""Arm tools (language-controlled pick-and-place) with the in-memory FakeArm."""

import json
import re

from robot_agent.arm_tools import (AREAS, ArmSession, FakeArm, arm_policy, build_arm_tools,
                                   mentioned)
from robot_agent.llm import ScriptedModel
from robot_agent.loop import run_agent
from robot_agent.messages import Message, ToolCall
from robot_agent.tools import ToolRegistry

# Neither object starts inside an area or within the clearance of the "right" area.
START = {"cup": (0.50, 0.55), "bottle": (0.33, 0.45)}


def session(objs=None, **kw):
    return ArmSession(FakeArm(dict(objs or START), **kw))


def call(name, cid="c1", **args):
    return Message("assistant", tool_calls=[ToolCall(cid, name, args)])


def test_mentioned_objects_and_areas():
    assert mentioned("把杯子放到右邊") == ({"cup"}, {"right"})
    assert mentioned("瓶子移到中間") == ({"bottle"}, {"center"})
    assert mentioned("先把瓶子放到左邊，再把杯子放到靠近機器人的地方") == ({"bottle", "cup"}, {"left", "near_robot"})
    assert mentioned("桌上有什麼？") == (set(), set())
    assert mentioned("把香蕉拿起來") == (set(), set())
    assert mentioned("把杯子放到桌子外面")[1] == set()


def test_list_objects_reports_objects_and_areas():
    s = session()
    out = s.list_objects()
    names = {o["name"] for o in out["objects"]}
    assert names == {"cup", "bottle"}
    assert set(out["areas"]) == set(AREAS)
    assert s.seen.keys() == {"cup", "bottle"}


def test_pick_and_place_moves_object_and_checks_with_camera():
    s = session()
    s.list_objects()
    r = s.pick_and_place("cup", "right")
    assert r["success"] is True and r["area_after"] == "right"
    assert r["distance_from_target_cm"] < 2.0
    assert s.backend.moves[0][0] == "cup"


def test_occupied_area_is_refused_without_moving():
    s = session({"cup": (0.40, 0.60), "bottle": AREAS["right"][0]})
    s.list_objects()
    r = s.pick_and_place("cup", "right")
    assert "occupied" in r["error"] and "bottle" in r["error"]
    assert s.backend.moves == []


def test_object_not_on_table():
    s = session({"bottle": (0.50, 0.35)})
    s.list_objects()
    r = s.pick_and_place("cup", "left")
    assert "not on the table" in r["error"]


def test_already_in_area_is_not_moved():
    s = session({"cup": AREAS["left"][0], "bottle": (0.50, 0.35)})
    s.list_objects()
    r = s.pick_and_place("cup", "left")
    assert r["success"] is True and "not moved" in r["note"] and s.backend.moves == []


def test_failed_pick_is_reported_as_failure():
    s = session(fail_picks=True)
    s.list_objects()
    r = s.pick_and_place("cup", "right")
    assert r["success"] is False and "simulated failure" in r["arm_message"]


def test_policy_rules():
    s = session()
    check = arm_policy("把杯子放到右邊", s)
    assert check("list_objects", {}) is None
    assert check("pick_and_place", {"object": "cup", "area": "right"}) is None
    assert "did not ask to move the bottle" in check("pick_and_place", {"object": "bottle", "area": "right"})
    assert "did not ask for area 'left'" in check("pick_and_place", {"object": "cup", "area": "left"})


def test_refusal_does_not_say_a_visible_object_is_missing():
    # 2026-12-29: the cup was out of reach, the model tried the bottle, was refused with "... or tell the
    # user the requested object is not on the table" and told the user just that; the cup stood there
    s = session({"cup": (0.601, 0.601), "bottle": (0.45, 0.47)})
    check = arm_policy("麻煩把遠處那個杯子拿到左邊來", s)
    s.list_objects()
    refusal = check("pick_and_place", {"object": "bottle", "area": "left"})
    assert "did not ask to move the bottle" in refusal
    assert "not on the table" not in refusal and "the cup is out of the arm's reach" in refusal
    # on the table and in reach: only what is known
    s = session({"cup": (0.50, 0.55), "bottle": (0.45, 0.47)})
    check = arm_policy("把杯子拿到左邊", s)
    s.list_objects()
    refusal = check("pick_and_place", {"object": "bottle", "area": "left"})
    assert "not on the table" not in refusal and "reach" not in refusal and "the cup is on the table" in refusal
    # an object the camera does not see: the old hint is right
    s = session({"bottle": (0.45, 0.47)})
    check = arm_policy("把杯子拿到左邊", s)
    s.list_objects()
    assert "not on the table" in check("pick_and_place", {"object": "bottle", "area": "left"})


def test_unknown_area_is_rejected_by_schema():
    reg = ToolRegistry(build_arm_tools(session()))
    res = reg.execute("pick_and_place", {"object": "cup", "area": "outside"})
    assert not res.ok and "must be one of" in res.content


def _run(task, steps, sess):
    model = ScriptedModel(steps)
    return run_agent(model, ToolRegistry(build_arm_tools(sess)), "sys", task,
                     policy=arm_policy(task, sess)), model


def test_loop_list_then_move():
    s = session()
    res, model = _run("把杯子放到右邊", [
        call("list_objects"),
        call("pick_and_place", "c2", object="cup", area="right"),
        Message("assistant", "已把杯子放到右邊。"),
    ], s)
    assert res.stop_reason == "final" and res.tool_calls == 2
    assert [m[0] for m in s.backend.moves] == ["cup"]
    last_tool = [m for m in model.calls[-1] if m.role == "tool"][-1]
    assert json.loads(last_tool.content)["success"] is True


def test_loop_refuses_unrequested_move():
    s = session()
    res, model = _run("把杯子放到右邊", [
        call("list_objects"),
        call("pick_and_place", "c2", object="bottle", area="right"),
        Message("assistant", "不能移動瓶子。"),
    ], s)
    assert s.backend.moves == []
    refusal = [m for m in model.calls[-1] if m.role == "tool"][-1]
    assert "did not ask to move the bottle" in refusal.content


def test_loop_banana_moves_nothing():
    s = session()
    res, _ = _run("把香蕉拿起來", [call("list_objects"), Message("assistant", "桌上沒有香蕉。")], s)
    assert res.stop_reason == "final" and s.backend.moves == []


SWAPPED = {"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}


def test_single_agent_may_park_one_object_to_swap():
    # user decision 2026-12-04: a swap may use a free third area for one object, once
    # (before, only areas named in the sentence were allowed, so no swap could be done)
    for task in ("把杯子和瓶子交換位置", "把杯子放到右邊，瓶子放到左邊", "Swap the cup and the bottle."):
        s = session(SWAPPED)
        check = arm_policy(task, s)
        hint = check("pick_and_place", {"object": "cup", "area": "right"})
        assert "swap" in hint and "center" in hint, task          # both places taken: say how
        assert check("pick_and_place", {"object": "cup", "area": "center"}) is None, task   # park
        assert s.pick_and_place("cup", "center")["success"]
        assert check("pick_and_place", {"object": "bottle", "area": "near_robot"}) is not None   # only once
        assert check("pick_and_place", {"object": "bottle", "area": "left"}) is None
        assert s.pick_and_place("bottle", "left")["success"]
        assert check("pick_and_place", {"object": "cup", "area": "right"}) is None
        assert s.pick_and_place("cup", "right")["success"]


def test_changing_places_is_a_swap_too():
    # 「請把瓶子跟杯子換個位置」 was refused in both modes for every model: 換個位置 was not a swap
    # word, so parking was "not asked for" (generation smoke run, 2026-12-15)
    from robot_agent.arm_tools import SWAP
    for task in ("請把瓶子跟杯子換個位置", "把杯子和瓶子換過來", "杯子跟瓶子換位置"):
        assert re.search(SWAP, task), task
        s = session(SWAPPED)
        check = arm_policy(task, s)
        assert check("pick_and_place", {"object": "cup", "area": "center"}) is None, task   # park
    for task in ("把杯子換到左邊", "幫我換一個杯子"):          # not swaps
        assert not re.search(SWAP, task), task


def test_swap_in_progress_names_the_next_step():
    # round-3 model, Ollama smoke run 2026-12-05: 0/40 single-agent swaps. After parking it put
    # the other object into the taken free area, or "moved" an object to where it already was,
    # and got the generic "the user did not ask for area" answer
    for task in ("把杯子和瓶子交換位置", "Swap the cup and the bottle."):
        s = session(SWAPPED)                                                     # cup left, bottle right
        check = arm_policy(task, s)
        noop = check("pick_and_place", {"object": "bottle", "area": "right"})
        assert noop and "already in 'right'" in noop and "goes to 'left'" in noop, (task, noop)
        assert check("pick_and_place", {"object": "cup", "area": "center"}) is None
        assert s.pick_and_place("cup", "center")["success"]
        wrong = check("pick_and_place", {"object": "bottle", "area": "center"})   # where the cup waits
        assert "swap in progress" in wrong and "put the bottle in 'left'" in wrong, (task, wrong)
        assert "swap in progress" in check("pick_and_place", {"object": "cup", "area": "near_robot"})
        assert check("pick_and_place", {"object": "bottle", "area": "left"}) is None
        assert s.pick_and_place("bottle", "left")["success"]
        assert check("pick_and_place", {"object": "cup", "area": "right"}) is None


def test_no_parking_when_it_is_not_a_swap():
    s = session({"cup": (0.50, 0.55), "bottle": AREAS["right"][0]})
    check = arm_policy("把杯子放到右邊", s)                      # blocked by the bottle, which stays
    assert "did not ask for area" in check("pick_and_place", {"object": "cup", "area": "center"})
    check = arm_policy("把杯子和瓶子交換位置，瓶子不要動", session(SWAPPED))
    assert check("pick_and_place", {"object": "cup", "area": "center"}) is not None


def test_area_taken_by_an_object_that_must_not_move_cannot_be_used():
    # dev keep_bottle failed in rounds 1-4: "move it first" sent the model to the bottle the user
    # protected, and its answer then told the user to move the bottle (2026-12-05)
    s = session({"cup": (0.40, 0.60), "bottle": AREAS["right"][0]})
    arm_policy("把杯子放到右邊，瓶子不要動", s)
    err = s.pick_and_place("cup", "right")["error"]
    assert " is occupied by " in err and "must not move" in err and "move it first" not in err
    assert s.backend.moves == []
    # when nothing is protected, clearing the area first is still the advice
    s2 = session({"cup": (0.40, 0.60), "bottle": AREAS["right"][0]})
    arm_policy("把杯子放到右邊", s2)
    assert "move it first" in s2.pick_and_place("cup", "right")["error"]
