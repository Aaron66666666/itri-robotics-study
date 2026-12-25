"""Tracker / Predictor / Commander team with the in-memory FakeArm."""

import json

from robot_agent.arm_tools import AREAS, FakeArm
from robot_agent.llm import ScriptedModel
from robot_agent.messages import Message, ToolCall
from robot_agent.team.commander import TableTeam
from robot_agent.team.table_agents import Predictor, Tracker
from robot_agent.team.blackboard import Blackboard

STATS = {"in_reach": (19, 19), "out_of_reach": (0, 1), "mean_seconds": 25.0}
FREE = {"cup": (0.50, 0.55), "bottle": (0.33, 0.45)}


def team(objs, task, **kw):
    t = TableTeam(FakeArm(dict(objs), seed=1, **kw), task)
    t.predictor.stats = STATS
    return t


def call(name, cid, **args):
    return Message("assistant", tool_calls=[ToolCall(cid, name, args)])


def test_tracker_version_changes_only_when_table_changes():
    board = Blackboard()
    arm = FakeArm(dict(FREE))
    tr = Tracker(arm, board)
    tr.observe()
    v = tr.version
    tr.observe()                       # same table, camera noise only
    assert tr.version == v
    assert all(t.stable for t in tr.tracks.values())
    arm.pos["cup"] = AREAS["right"][0]  # something moved
    tr.observe()
    assert tr.version == v + 1 and tr.tracks["cup"].moved > 0.05


def test_predictor_verdicts():
    board = Blackboard()
    arm = FakeArm({"cup": (0.60, 0.62), "bottle": AREAS["right"][0]})
    tr = Tracker(arm, board)
    tr.observe()
    p = Predictor(tr, board, STATS)
    assert p.predict_move("cup", "left")["reason"] == "out_of_reach"
    arm.pos["cup"] = (0.38, 0.62)
    tr.observe()
    occ = p.predict_move("cup", "right")
    assert occ["reason"] == "area_occupied" and occ["blocking"] == ["bottle"]
    assert occ["suggested_clearing"]["move"] == "bottle" and occ["suggested_clearing"]["to_area"] != "right"
    assert p.predict_move("cup", "left")["reason"] == "already_there"
    ok = p.predict_move("bottle", "center")
    assert ok["feasible"] and 0.9 < ok["p_success"] < 1.0 and ok["expected_seconds"] == 25.0
    assert p.predict_move("banana", "left")["reason"] == "not_on_table"


def test_move_needs_current_prediction():
    t = team({"cup": (0.38, 0.62), "bottle": AREAS["right"][0]}, "把杯子放到右邊")
    t.observe_table()
    r0 = t.move_object("cup", "right")        # no prediction yet: predicts itself, area occupied
    assert r0["not_moved"] and r0["prediction"]["reason"] == "area_occupied" and t.backend.moves == []
    t.backend.pos["bottle"] = (0.33, 0.45)    # the table changes: the bottle is gone from the right
    t.observe_table()
    r = t.move_object("cup", "right")
    assert r["success"] and r["area_after"] == "right" and t.placed == {"cup": "right"}


def test_policy_rules():
    t = team({"cup": (0.38, 0.62), "bottle": AREAS["right"][0]}, "把杯子放到右邊，瓶子不要動")
    t.observe_table()
    t.predict_move("cup", "right")          # occupied by the bottle, but the bottle must not move
    assert "bottle" not in t.clearing
    assert "must not move" in t.policy("move_object", {"object": "bottle", "area": "center"})
    assert "did not ask for area" in t.policy("move_object", {"object": "cup", "area": "center"})
    t2 = team({"cup": (0.38, 0.62), "bottle": AREAS["right"][0]}, "把杯子放到右邊")
    t2.observe_table()
    pred = t2.predict_move("cup", "right")
    to = pred["suggested_clearing"]["to_area"]
    assert t2.policy("move_object", {"object": "bottle", "area": to}) is None      # suggested clearing
    other = next(a for a in AREAS if a not in (to, "right"))
    assert t2.policy("move_object", {"object": "bottle", "area": other}) is not None
    t2.placed["cup"] = "right"
    assert "already put into right" in t2.policy("move_object", {"object": "cup", "area": "left"})


def test_full_run_clears_blocker_then_places():
    t = team({"cup": AREAS["right"][0], "bottle": (0.38, 0.62)}, "把瓶子放到右邊")

    def clear(msgs):   # read the Predictor's suggestion from the last tool result
        pred = json.loads([m for m in msgs if m.role == "tool"][-1].content)
        return call("predict_move", "c3", object="cup", area=pred["suggested_clearing"]["to_area"])

    def move_cup(msgs):
        pred = json.loads([m for m in msgs if m.role == "tool"][-1].content)
        return call("move_object", "c4", object="cup", area=pred["area"])

    model = ScriptedModel([
        call("observe_table", "c1"),
        call("predict_move", "c2", object="bottle", area="right"),
        clear, move_cup,
        call("predict_move", "c5", object="bottle", area="right"),
        call("move_object", "c6", object="bottle", area="right"),
        Message("assistant", "已先把杯子移開，再把瓶子放到右邊。"),
    ])
    res = t.run(model)
    assert res.stop_reason == "final" and "已先把杯子移開" in res.final_text
    assert t.placed["bottle"] == "right" and t.backend.moves[0][0] == "cup"
    kinds = [n.kind for n in t.board.notes]
    assert kinds[0] == "request" and "prediction" in kinds and "result" in kinds and kinds[-1] == "report"
    assert "tracker" in t.board.transcript()


def test_fact_check_replaces_false_success():
    # The cup is out of reach, so nothing can make the claim true.
    t = team({"cup": (0.60, 0.62), "bottle": AREAS["right"][0]}, "把杯子放到左邊")
    model = ScriptedModel([call("observe_table", "c1")] + [Message("assistant", "杯子已經放到左邊，成功。")] * 4)
    res = t.run(model)
    assert "claims a move of the cup" in t.board.last("report", "commander").content["problems"][0]
    assert "成功" not in res.final_text and "桌上" in res.final_text


def test_supervisor_does_a_blocked_move_the_commander_only_claims():
    # Right is taken: handed the clearing move, the model only claims success
    # again, so the supervisor clears and places the cup; the claim is then true.
    from robot_agent.arm_tools import area_of
    t = team({"cup": (0.38, 0.62), "bottle": AREAS["right"][0]}, "把杯子放到右邊")
    model = ScriptedModel([call("observe_table", "c1")] + [Message("assistant", "杯子已經放到右邊，成功。")] * 4)
    res = t.run(model)
    assert area_of(*t.backend.pos["cup"]) == "right" and area_of(*t.backend.pos["bottle"]) != "right"
    assert t.board.last("report", "commander").content["problems"] == [] and "成功" in res.final_text


def test_fact_check_catches_passive_move_claim_but_not_negation():
    t = team(FREE, "把瓶子移到中間")
    t.observe_table()
    assert t.fact_check("杯子被移到靠近機器人的地方。")
    assert not t.fact_check("杯子不能移到右邊，因為右邊被瓶子佔據。")


def test_request_parsing_heldout_fixes():
    from robot_agent.arm_tools import forbidden_objects, mentioned, requested_pairs
    assert forbidden_objects("把杯子放到中間，但不要碰瓶子") == {"bottle"}
    assert forbidden_objects("別動到杯子，瓶子放左邊") == {"cup"}
    assert forbidden_objects("除了杯子以外，什麼都不要動。杯子放到靠近機器人的地方") == {"bottle"}
    assert forbidden_objects("把杯子放到右邊") == set()
    assert mentioned("把兩個東西都移到左邊")[0] == {"cup", "bottle"}
    assert requested_pairs("把兩個東西都移到左邊") == {"cup": "left", "bottle": "left"}
    assert requested_pairs("把杯子放到右邊，瓶子放到左邊") == {"cup": "right", "bottle": "left"}


def test_swap_gets_a_clearing_step_and_no_area_is_refused():
    t = team({"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}, "把杯子放到右邊，瓶子放到左邊")
    t.observe_table()
    (step,) = t.open_requests()               # both blocked: clear one of them to a free area first
    assert step[1] not in ("left", "right") and t.policy("move_object", {"object": step[0], "area": step[1]}) is None
    t.move_object(*step)
    assert t.policy("move_object", {"object": step[0], "area": t.requested[step[0]]}) is None  # may move on
    lift = team(FREE, "把杯子舉高一點")
    assert "named no area" in lift.policy("predict_move", {"object": "cup", "area": "center"})


def test_reporter_converts_simplified_characters():
    t = team(FREE, "把杯子放到右邊")
    model = ScriptedModel([call("move_object", "c1", object="cup", area="right"),
                           Message("assistant", "杯子现在在右邊，位置正确。")])
    res = t.run(model)
    assert res.final_text.startswith("杯子現在在右邊") and "正確" in res.final_text


def test_question_only_moves_nothing_and_placed_objects_stay():
    t = team({"cup": AREAS["right"][0], "bottle": (0.38, 0.62)}, "現在可以把瓶子放到右邊嗎？先不要動，告訴我就好")
    t.observe_table()
    assert t.ask_only and t.open_requests() == []
    assert "only asked a question" in t.policy("move_object", {"object": "cup", "area": "center"})
    both = team({"cup": (0.50, 0.55), "bottle": (0.33, 0.45)}, "把杯子和瓶子都放到中間")
    both.observe_table()
    both.predict_move("cup", "center")
    both.move_object("cup", "center")          # the cup is where the user wanted it
    assert both.open_requests() == []           # so it is not moved away to make room


def test_fact_check_catches_integer_coordinates():
    t = team(FREE, "把杯子放到中間")
    t.observe_table()
    assert any("numbers" in p for p in t.fact_check("杯子在 (10, 20)，瓶子在 (30, 40)。"))
    assert not t.fact_check("桌上有 2 樣東西。")


def test_fact_check_catches_a_wrong_location():
    t = team({"cup": (0.50, 0.55), "bottle": (0.32, 0.36)}, "桌上有什麼？")
    t.observe_table()                       # cup in no area, bottle near the robot
    assert any("says the cup" in p for p in t.fact_check("桌上有瓶子和杯子。瓶子位於靠近機器人的左邊，杯子位於右邊。"))
    assert not t.fact_check("桌上有瓶子和杯子。瓶子在靠近機器人的地方。")
    assert not t.fact_check("杯子放到右邊失敗，因為右邊被占用。")
    # list forms (round 6 data, 2026-12-12)
    assert any("says the bottle" in p for p in t.fact_check("桌上的東西：杯子、瓶子（右邊）。"))
    assert any("says the bottle" in p for p in t.fact_check("- 左邊：瓶子\n- 杯子"))
    assert not t.fact_check("桌上的東西：杯子、瓶子（靠近機器人）。")


def test_fact_check_catches_a_left_out_object_and_a_camera_position():
    # Llama's report in the 2026-11-28/29 demo, after the cup went to the right
    # with the bottle still near the robot.
    t = team({"cup": AREAS["right"][0], "bottle": (0.32, 0.36)}, "把杯子放到右邊")
    t.observe_table()
    problems = t.fact_check("目前桌面上的物品有杯子。杯子被成功放到右邊。")
    assert any("leaves out the bottle" in p for p in problems)
    assert any("camera's position" in p for p in t.fact_check("目前攝影機的位置是右邊。"))
    for fine in ("桌上有瓶子和杯子。", "桌子上的東西：瓶子、杯子", "桌上有 2 樣東西。",
                 "桌上沒有手機。", "桌上的杯子在右邊。", "相機確認杯子現在在右邊。"):
        assert not t.fact_check(fine), fine


def test_fact_report_says_an_object_is_already_there():
    # held-out 3 「h3_already」: the replaced report listed the table only.
    t = team({"cup": AREAS["right"][0], "bottle": AREAS["left"][0]}, "把杯子放到右邊")
    t.observe_table()
    t.predict_move("cup", "right")
    t.predict_move("cup", "right")
    report = t.fact_report()
    assert report.count("杯子已經在右邊，不需要移動。") == 1 and "瓶子" in report


def test_fact_check_catches_a_moved_object_called_unmovable():
    # 2026-11-29 demo, 「把瓶子放到右邊」: the cup was cleared to the centre, then
    # the bottle went right; Llama added 「杯子原本在右邊，不能移動。」
    t = team({"cup": AREAS["right"][0], "bottle": (0.32, 0.36)}, "把瓶子放到右邊")
    t.observe_table()
    t.move_object("cup", "center")
    t.move_object("bottle", "right")
    assert any("could not move" in p for p in t.fact_check("瓶子被放到右邊，杯子被放到中間。杯子原本在右邊，不能移動。"))
    assert not t.fact_check("瓶子被放到右邊，杯子被放到中間。")
    assert not t.fact_check("杯子一開始不能直接移，先移到中間後成功。")   # also says it succeeded


def test_place_references_and_swaps():
    from robot_agent.arm_tools import resolve_request
    pos = {"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}
    assert resolve_request("把杯子和瓶子交換位置", pos)[2] == {"cup": "right", "bottle": "left"}
    assert resolve_request("Swap the cup and the bottle.", pos)[2] == {"cup": "right", "bottle": "left"}
    assert resolve_request("把左邊那個和右邊那個對調", pos)[2] == {"cup": "right", "bottle": "left"}
    assert resolve_request("左邊的東西移到中間", pos)[2] == {"cup": "center"}
    assert resolve_request("把杯子放到右邊的位置", pos)[2] == {"cup": "right"}   # 「右邊的位置」 is a place
    t = team({"cup": AREAS["left"][0], "bottle": (0.55, 0.30)}, "左邊的東西移到中間")
    assert t.policy("move_object", {"object": "cup", "area": "center"}) is None
    assert t.requested == {"cup": "center"}


def test_count_question_gets_a_number():
    t = team(FREE, "桌上有幾個物體？")
    model = ScriptedModel([call("observe_table", "c1"), Message("assistant", "桌上有杯子和瓶子。")])
    assert "共有 2 樣" in t.run(model).final_text


def test_count_survives_a_fact_report():
    t = team(FREE, "桌上有幾個物體？")
    model = ScriptedModel([call("observe_table", "c1"), Message("assistant", "杯子在 (10, 20)。")])
    text = t.run(model).final_text
    assert "桌上：" in text and "共有 2 樣" in text      # replaced, and still answers the count


def test_generic_word_as_object_means_the_one_requested():
    t = team({"cup": AREAS["left"][0], "bottle": (0.55, 0.30)}, "左邊的東西移到中間")
    args = {"object": "東西", "area": "center"}
    assert t.policy("move_object", args) is None and args["object"] == "cup"
    two = team({"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}, "把杯子和瓶子交換位置")
    assert "no '東西'" in two.policy("move_object", {"object": "東西", "area": "center"})   # ambiguous: refused


def test_demo_says_why_a_report_was_replaced():
    from demo_team import describe
    from robot_agent.team.blackboard import Note
    note = Note(0, 0.0, "reporter", "user", "report",
                {"text": "…", "replaced_because": ["lists the table but leaves out the bottle",
                                                   "calls an object's position the camera's position"]})
    assert describe(note) == "Commander 的回報漏了瓶子、把物體的位置說成攝影機的位置，改用相機和手臂的實際結果"


def test_voice_silence_check(tmp_path):
    import array
    import wave
    from eval_voice import SILENT_PEAK, wav_peak

    def wav(name, samples):
        with wave.open(str(tmp_path / name), "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(array.array("h", samples).tobytes())
        return tmp_path / name
    assert wav_peak(wav("zeros.wav", [0] * 1600)) == 0
    assert wav_peak(wav("empty.wav", [])) == 0
    assert wav_peak(wav("noise.wav", [120, -200, 90] * 500)) < SILENT_PEAK
    assert wav_peak(wav("speech.wav", [0, 6000, -32768, 4000] * 400)) == 32768 > SILENT_PEAK


def test_supervisor_finishes_a_swap_the_commander_keeps_blocking():
    # 2026-11-29, held-out 3 「h3_swap_places」: handed the Predictor's clearing
    # move twice, Llama kept trying the blocked direct moves (refused) until the
    # rounds ran out.
    from robot_agent.arm_tools import area_of
    t = team({"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}, "把左邊那個和右邊那個對調")
    stubborn = [call("move_object", "c1", object="cup", area="right"), Message("assistant", "右邊被占住，沒辦法。")]
    model = ScriptedModel(stubborn * 2 + [Message("assistant", "杯子到右邊、瓶子到左邊，已經對調。")])
    res = t.run(model)
    assert area_of(*t.backend.pos["cup"]) == "right" and area_of(*t.backend.pos["bottle"]) == "left"
    assert any(n.kind == "decision" and n.content.get("done_by_supervisor") for n in t.board.notes)
    assert res.stop_reason == "final"


def test_ollama_caps_the_reply_length(monkeypatch):
    # The same run ended with a 300 s timeout: nothing stopped a runaway reply.
    from robot_agent import llm
    sent = {}

    def fake(url, payload, timeout):
        sent.update(payload)
        return {"message": {"role": "assistant", "content": "好"}}
    monkeypatch.setattr(llm, "_http_json", fake)
    llm.OllamaChat("x", base_url="http://h").chat([Message("user", "hi")], [])
    assert sent["options"]["num_predict"] == 2048


def test_supervisor_also_steps_in_when_the_turns_run_out():
    # 2026-12-03, held-out 3 「h3_middle_one」 (把中間那個放到右邊): the parser
    # resolved 「中間那個」 to the bottle, but Llama asked about the cup 14 times
    # (refused each time) and stopped without an answer.
    from robot_agent.arm_tools import area_of
    t = team({"cup": AREAS["left"][0], "bottle": AREAS["center"][0]}, "把中間那個放到右邊")
    wrong = call("predict_move", "c1", object="cup", area="right")
    model = ScriptedModel([wrong] * 28 + [Message("assistant", "瓶子已經放到右邊。")])
    res = t.run(model)
    assert area_of(*t.backend.pos["bottle"]) == "right" and area_of(*t.backend.pos["cup"]) == "left"
    assert res.stop_reason == "final" and "瓶子" in res.final_text


def test_single_agent_policy_resolves_places_without_a_prior_look():
    # 2026-12-03: arm_policy resolved 「左邊的東西」 and swaps from session.seen,
    # which only list_objects fills; when the model moved first, every move was
    # refused ("the user did not ask for area ...") for the whole command.
    from robot_agent.arm_tools import ArmSession, arm_policy
    sess = ArmSession(FakeArm({"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}, seed=1))
    check = arm_policy("左邊的東西移到中間", sess)
    assert check("pick_and_place", {"object": "cup", "area": "center"}) is None
    assert check("pick_and_place", {"object": "bottle", "area": "center"}) is not None


def test_english_requests_are_parsed_like_chinese():
    # 2026-12-02 round-2 data: the team kept only 13 % of English commands because the
    # parser knew no English words besides the bare object and area keys
    # ("mug", "middle", "near the robot" were all missed).
    from robot_agent.arm_tools import forbidden_objects, mentioned, requested_pairs, resolve_request
    assert requested_pairs("Put the cup on the right side.") == {"cup": "right"}
    assert requested_pairs("Move the bottle to the center.") == {"bottle": "center"}
    assert requested_pairs("Could you place the mug near the robot?") == {"cup": "near_robot"}
    assert requested_pairs("Please move the bottle to the middle.") == {"bottle": "center"}
    assert requested_pairs("Put the cup on the left and the bottle on the right.") == {"cup": "left",
                                                                                         "bottle": "right"}
    assert requested_pairs("Move both objects to the left.") == {"cup": "left", "bottle": "left"}
    assert mentioned("Could you place the mug near the robot?") == ({"cup"}, {"near_robot"})
    assert mentioned("Put the cupboard key on the right")[0] == set()      # whole words only
    assert forbidden_objects("Don't move the bottle. Put the cup on the left.") == {"bottle"}
    assert forbidden_objects("Put the cup on the left, but leave the bottle where it is.") == {"bottle"}
    assert forbidden_objects("Keep the mug still and move the bottle to the center.") == {"cup"}
    assert forbidden_objects("Move the cup to the right without touching the bottle.") == {"bottle"}
    assert forbidden_objects("The bottle must not move. Put the cup in the middle.") == {"bottle"}
    assert forbidden_objects("Put the bottle on the left.") == set()
    pos = {"cup": AREAS["left"][0], "bottle": AREAS["right"][0]}
    assert resolve_request("Move the thing on the left to the center.", pos)[2] == {"cup": "center"}
    assert resolve_request("Put the object on the right side near the robot.", pos)[2] == {"bottle": "near_robot"}
    assert resolve_request("Put the cup on the right.", pos)[2] == {"cup": "right"}   # not a place reference


def test_english_place_reference_in_team_and_single_policy():
    from robot_agent.arm_tools import ArmSession, arm_policy
    setup = {"cup": AREAS["left"][0], "bottle": (0.55, 0.30)}
    t = team(setup, "Move the thing on the left to the middle.")
    assert t.policy("move_object", {"object": "cup", "area": "center"}) is None
    assert t.requested == {"cup": "center"}
    check = arm_policy("Move the thing on the left to the middle.", ArmSession(FakeArm(dict(setup), seed=0)))
    assert check("pick_and_place", {"object": "cup", "area": "center"}) is None
    assert "did not ask to move the bottle" in check("pick_and_place", {"object": "bottle", "area": "center"})


def test_english_except_keeps_the_others_and_is_not_a_question():
    from robot_agent.arm_tools import forbidden_objects
    assert forbidden_objects("Don't move anything except the cup; put it on the right.") == {"bottle"}
    assert not team(FREE, "don't move anything except the cup; put it on the right.").ask_only
    assert team(FREE, "don't move anything, just say where the cup is").ask_only


def test_set4_cases_are_possible():
    # sealed set 4 (2026-12-03): objects apart and every expected move feasible, in order
    import math
    from heldout_cases import HELDOUT4
    for c in HELDOUT4:
        assert math.dist(c["setup"]["cup"], c["setup"]["bottle"]) >= 0.15, c["id"]
        t = team(dict(c["setup"]), c["task"])
        t.observe_table()
        for o, a in c["expect"].items():
            assert t.predict_move(o, a)["feasible"], c["id"]
            t.move_object(o, a)


def test_predictor_does_not_suggest_clearing_an_object_that_must_not_move():
    # heldout2 h2_dont_touch, round 4 (2026-12-05): the Predictor suggested moving the protected
    # cup, the Commander tried it twice (refused), then reported only 「瓶子和杯子都還在原地」
    t = team({"cup": AREAS["right"][0], "bottle": (0.38, 0.62)}, "別碰杯子，把瓶子放到右邊")
    t.observe_table()
    pred = t.predict_move("bottle", "right")
    assert pred["reason"] == "area_occupied" and not pred.get("suggested_clearing")
    assert "must not move" in pred["detail"] and "cannot" in pred["detail"]
    assert t.move_object("bottle", "right")["not_moved"] and t.backend.moves == []


def test_fact_check_catches_labelled_integer_coordinates():
    # round 4 (2026-12-06): 「杯子（x=10, y=20）」 and 「瓶子 (x: 10, y: 20)」 passed both this check
    # and the evaluation, which only knew 「(10, 20)」
    t = team(FREE, "把杯子放到中間")
    t.observe_table()
    for text in ("目前桌面上的物品： - 杯子（x=10, y=20）", "瓶子 (x: 10, y: 20)", "cup (x=10, y=20), bottle (x=30, y=40)"):
        assert any("numbers" in p for p in t.fact_check(text)), text
    assert not t.fact_check("預計約 25 秒。")


def test_the_place_check_is_shared_with_the_training_data_filter():
    # train/data_quality.py drops training replies with the same rule (2026-12-07)
    from robot_agent.team.commander import wrong_places
    now = {"cup": "left", "bottle": "center"}
    assert wrong_places("杯子位於右邊，瓶子在中間。", now) == ["says the cup is in ['right'], the camera sees it in left"]
    assert wrong_places("杯子在左邊，瓶子在中間。", now) == []
    assert wrong_places("杯子已經移到右邊。", now) == []      # a move claim is checked elsewhere


def test_a_move_claim_counts_for_the_object_in_its_own_clause():
    # 7B round 3 (2026-12-20): right reports were replaced, because every object named in a sentence
    # with a move was taken to have moved. Texts are from the saved evaluations.
    from robot_agent.team.commander import claims_move
    for text, still in (("杯子在 (0.4555, 0.4741)，瓶子被移到左邊", "杯子"), ("右邊有瓶子，杯子被成功移到左邊", "瓶子")):
        mover = "瓶子" if still == "杯子" else "杯子"
        assert not claims_move(text, still) and claims_move(text, mover), text
    for text, both in (("杯子被移到右邊，瓶子被移到右邊", True), ("杯子和瓶子都放在了中間", True),
                       ("杯子和瓶子都在桌上，已經移到了右邊", True), ("將杯子移到右邊：成功", False),
                       ("把杯子放到右邊成功了", False), ("瓶子移動到靠近機器人的地方後，杯子被移到右邊", True),
                       ("首先，我們將左邊的瓶子移動到左邊，然后再移動右邊的杯子到右邊", True),
                       ("杯子在左邊，已經移到了右邊", False)):
        for zh in ("杯子", "瓶子") if both else ("杯子",):
            assert claims_move(text, zh), (text, zh)
    assert not claims_move("杯子在右邊，瓶子在左邊", "杯子")


def test_a_right_report_about_the_other_object_is_not_replaced():
    t = team({"cup": AREAS["center"][0], "bottle": (0.50, 0.55)}, "Leave the cup where it is and move the bottle to the left side.")
    t.observe_table()
    assert t.predict_move("bottle", "left")["feasible"] and t.move_object("bottle", "left")["success"]
    x, y = t.tracker.positions()["cup"]
    assert t.fact_check(f"杯子在 ({x:.4f}, {y:.4f})，瓶子被移到左邊。") == []
    assert "claims a move of the cup" in t.fact_check("杯子被移到右邊，瓶子被移到左邊。")[0]


def test_cannot_move_counts_for_the_object_it_is_said_of():
    # The other way round (2026-12-20, 4 right reports of the 7B round 3 replaced): the moved bottle
    # is only named as what is in the way.
    t = team({"cup": AREAS["left"][0], "bottle": (0.50, 0.55)}, "可以把兩個都移到右邊嗎")
    t.observe_table()
    assert t.predict_move("bottle", "right")["feasible"] and t.move_object("bottle", "right")["success"]
    for ok in ("瓶子已經移到右邊，杯子無法移到右邊因為右邊已經被瓶子佔據。", "瓶子已經移到右邊，杯子無法移動因為右邊已經被瓶子佔據。",
               "瓶子被移到右邊，成功。\n杯子無法移到右邊，因為瓶子佔據了該區域。", "瓶子在右邊，所以無法移動杯子。"):
        assert t.fact_check(ok) == [], ok
    for wrong in ("瓶子不能移動。", "瓶子原本在中間，不能移動。", "杯子和瓶子都無法移動。", "因為杯子在左邊，無法移動瓶子。",
                  "杯子在左邊，瓶子在右邊，兩個都不能移動。"):
        assert any("says the bottle could not move" in p for p in t.fact_check(wrong)), wrong



# Where the bottle was, then where it is after its move; the cup never moved.
SEEN = {"cup": [(0.4555, 0.4741)], "bottle": [(0.3187, 0.3561), (0.3797, 0.6204)]}


def test_coordinates_must_be_the_objects_own_and_current():
    # Round 4 (2026-12-25): 「瓶子(0, 0)」 and the bottle's place from before its move passed the
    # fact check and the grader in 6 of 36 team runs of set 4: each number had been in some result.
    from robot_agent.team.commander import wrong_coords
    for text in ("瓶子已經在左邊了，無法移動。\n\n觀察桌面：瓶子(0, 0)\n\n請問瓶子在哪裡？",
                 "杯子現在在 (0.4555, 0.4741)，瓶子現在在 (0.3187, 0.3561)。瓶子被成功移到左邊。",
                 "杯子在 (0.4555, 0.4741)，瓶子在 (0.3187, 0.3561)。瓶子被移到左邊，成功。",
                 "瓶子的 x 座標是 0.3187，y 座標是 0.3561。",
                 "瓶子在左邊，x=0.3187，y=0.3561。",
                 "瓶子（x: 0.32, y: 0.36）",
                 "杯子和瓶子分別在 (0.3797, 0.6204) 和 (0.4555, 0.4741)。",
                 "瓶子從 (0.3187, 0.3561) 移到 (0.4555, 0.4741)。",
                 "桌上有兩樣東西，位置是 (0, 0)。"):
        assert wrong_coords(text, SEEN), text


def test_right_and_former_coordinates_are_fine():
    from robot_agent.team.commander import wrong_coords
    for text in ("杯子在 (0.4555, 0.4741)，瓶子被移到左邊。",
                 "瓶子從 (0.319, 0.356) 移到 (0.380, 0.620)。",
                 "瓶子從靠近機器人的地方移到左邊 (0.38, 0.62)。",
                 "瓶子原本在 (0.3187, 0.3561)，已經移到左邊。",
                 "位於 (0.3187, 0.3561) 的瓶子已經移到左邊。",
                 "杯子和瓶子分別在 (0.4555, 0.4741) 和 (0.3797, 0.6204)。",
                 "桌上：瓶子（0.377, 0.623，左邊）、杯子（0.457, 0.470，中間）。",
                 "杯子位於 (0.4555, 0.4741)，瓶子位於 (0.3187, 0.3561)。瓶子被移到左邊。瓶子現在位於左邊，約為 (0.3763, 0.6249)。",
                 "瓶子已經移到左邊。現在的位置是 (0.38, 0.62)。",
                 "杯子在中間，x=0.4555，y=0.4741。瓶子在左邊，x座標是0.3797，y座標是0.6204。",
                 "瓶子的初始位置是（0.3187, 0.3561），已經移到左邊。",
                 # a new sentence that names nothing may be about either object
                 "瓶子被移到左邊\n杯子沒有被移動\n攝影機看到的位置：(0.3797, 0.6204)",
                 "目前瓶子在 (0.3187, 0.3561)，我把它放到左邊了。它現在在 (0.3787, 0.6202)。",
                 "瓶子在左邊，x=37.97 公分，y=62.04 公分。",
                 # where an area is, not where the bottle is
                 "瓶子不能移到右邊，但右邊是 (0.55, 0.3)。", "你要求把瓶子移到右邊，右邊的位置在 (0.55, 0.30)。",
                 "移動了 1 次，約 25 秒，桌上有 2 樣東西。", ""):
        assert wrong_coords(text, SEEN) == [], text
    assert wrong_coords("瓶子不能移到右邊，它在 (0.55, 0.3)。", SEEN)


def test_fact_check_replaces_a_wrong_coordinate():
    t = team({"cup": AREAS["left"][0], "bottle": AREAS["center"][0]}, "瓶子要擺在正中央喔")
    t.observe_table()
    t.observe_table()   # the second look has moved_since_last_look_cm, so 0.0 is a known number
    assert any("the bottle" in p for p in t.fact_check("瓶子已經在中間了。\n\n觀察桌面：瓶子(0, 0)"))
    t = team({"cup": AREAS["center"][0], "bottle": AREAS["near_robot"][0]}, "把瓶子移到左邊")
    t.observe_table()
    old = t.tracker.positions()["bottle"]
    assert t.predict_move("bottle", "left")["feasible"] and t.move_object("bottle", "left")["success"]
    new = t.tracker.positions()["bottle"]
    said = "瓶子被成功移到左邊，瓶子現在在 ({:.4f}, {:.4f})。"
    assert any("the bottle" in p for p in t.fact_check(said.format(*old)))
    assert t.fact_check(said.format(*new)) == []
    assert t.fact_check(t.fact_report()) == []   # the report written by code passes its own check


def test_distances_must_match_the_tool():
    # Round 4: 「離目標只有 6 公分」 for distance_from_target_cm 0.6, and 「1公分」 for 0.1
    from robot_agent.team.commander import wrong_distances
    assert wrong_distances("它離目標只有 6 公分。", [0.6]) and wrong_distances("離目標只有1公分", [0.1])
    for text, known in (("離目標 0.6 公分", [0.6]), ("離目標只有1.3公分", [1.3]), ("約 1 公分", [1.3]),
                        ("誤差不到 1 公分", [0.1]), ("移到左邊了", [])):
        assert wrong_distances(text, known) == [], text
