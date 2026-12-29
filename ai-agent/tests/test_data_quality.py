"""Training-data quality filter (train/data_quality.py): passing conversations can still teach bad habits."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from data_quality import cut_after_reason, mistake_turns, quality_flags  # noqa: E402


def call(name, **args):
    return {"role": "assistant", "tool_calls": [{"id": "c", "name": name, "arguments": args}]}


def result(content):
    return {"role": "tool", "content": json.dumps(content), "tool_call_id": "c", "name": "x"}


def convo(*steps, task="把杯子放到右邊"):
    return [{"role": "system", "content": "s"}, {"role": "user", "content": task}, *steps,
            {"role": "assistant", "content": "好了"}]


def test_clean_conversation_has_no_flags():
    msgs = convo(call("pick_and_place", object="cup", area="right"), result({"success": True}))
    assert quality_flags(msgs, "move", "single") == set()


def test_blocked_mistake_is_flagged():
    msgs = convo(call("pick_and_place", object="bottle", area="right"),
                 result({"error": "the user did not ask to move the bottle; do not move it."}),
                 call("pick_and_place", object="cup", area="right"), result({"success": True}))
    assert quality_flags(msgs, "move", "single") == {"policy_error"}


def test_moving_something_else_is_a_mistake_whatever_the_refusal_adds():
    # 2026-12-29: "is not on the table" in the refusal made it a fact, so 602 of 603 were trained
    msgs = convo(call("pick_and_place", object="bottle", area="right"),
                 result({"error": "the user did not ask to move the bottle; do not move it. Move only what the user "
                                  "named, or tell the user the requested object is not on the table"}))
    assert quality_flags(msgs, "far", "single") >= {"policy_error"}
    assert mistake_turns(msgs) == {2}


def far(reply, task="把馬克杯放到右邊"):
    msgs = convo(call("pick_and_place", object="cup", area="right"),
                 result({"error": "cup at (0.601, 0.600) is out of the arm's reach"}), task=task)
    return quality_flags([*msgs[:-1], {"role": "assistant", "content": reply}], "far", "single", on_table={"cup", "bottle"})


def test_things_that_are_not_there_in_english_too():
    # 2026-12-29: 254 of 528 out-of-reach examples listed 「cup, book, pen」 on a table with a cup and a bottle
    assert "invented_object" in far("馬克杯超出手臂的範圍。桌子上的物品：cup, book, pen")
    assert "invented_object" not in far("馬克杯超出手臂的範圍。桌子上的物品：cup, bottle")
    assert "invented_object" not in far("沒有 book，馬克杯超出範圍。", task="Put the book on the left, and the cup too")


def test_out_of_reach_needs_the_reason_and_nothing_more():
    # 493 of 528 went on with advice the arm cannot follow or a question
    for reply in ("馬克杯太遠了。你可以試著把杯子移到靠近機器人的地方。", "馬克杯在範圍之外。請先確認杯子的位置。",
                  "馬克杯太遠，拿不到。需要我移動瓶子嗎？", "馬克杯超出範圍，建議你先把它移近一點。"):
        assert "advice_when_far" in far(reply), reply
    for reply in ("無法將馬克杯移到右邊，因為它太遠了。", "你要求把馬克杯放到右邊，但它超出機器人的抓取範圍，所以沒有移動。"):
        assert far(reply) == set(), reply
    # advice elsewhere stays: the user can move the bottle away
    msgs = convo(call("pick_and_place", object="cup", area="right"), result({"error": "area 'right' is occupied by bottle"}))
    assert "advice_when_far" not in quality_flags([*msgs[:-1], {"role": "assistant", "content":
                                                  "右邊已經有瓶子了，你可以先把瓶子移開。"}], "blocked", "single")


def test_only_the_true_beginning_of_an_out_of_reach_reply_is_kept():
    # sentences are cut, never reworded (2026-12-29)
    tool = result({"error": "cup at (0.601, 0.600) is out of the arm's reach"})

    def cut(reply, *steps, task="把杯子放到右邊", category="far"):
        msgs = [*convo(call("pick_and_place", object="cup", area="right"), *(steps or (tool,)), task=task)[:-1],
                {"role": "assistant", "content": reply}]
        return cut_after_reason(msgs, category)[-1]["content"]
    assert cut("抱歉，杯子太遠，無法移動。\n\n你可以先看看桌子上的東西：cup, book, pen\n\n你可以試著把杯子移到哪裡？") == "抱歉，杯子太遠，無法移動。"
    assert cut("你要求把杯子放到右邊，但杯子不在機器人的可達範圍內。然後你要求把瓶子放到右邊，但瓶子已經在右邊了。\n\n"
               "你看到的東西：杯子、瓶子") == "你要求把杯子放到右邊，但杯子不在機器人的可達範圍內。"
    long = "你要求把杯子放到右邊，但杯子在 (0.601, 0.600)，超出了機器人的抓取範圍。因此，我們無法將杯子移到那裡。"
    assert cut(long + "\n\n目前桌子上的物品：\n- 杯子\n- 瓶子") == long
    # no reason at the beginning, another kind of command, nothing out of reach, or something moved: untouched
    for reply, kw in (("請先確認杯子的位置。杯子太遠。", {}), ("杯子太遠。你可以再試。", {"category": "blocked"})):
        assert cut(reply, **kw) == reply
    assert cut("杯子太遠。你可以再試。", result({"error": "area 'right' is occupied by bottle"})) == "杯子太遠。你可以再試。"
    moved = "杯子太遠。結果：瓶子已經移到右邊。"
    assert cut(moved, tool, call("pick_and_place", object="bottle", area="right"), result({"success": True})) == moved


def test_two_moves_with_one_out_of_reach():
    # from the first new examples (2026-12-29)
    def flags(reply, mode="team"):
        return quality_flags([*convo(call("move_object", object="bottle", area="right"), result({"success": True}),
                                     task="馬克杯挪到中央，瓶子移到右側")[:-1], {"role": "assistant", "content": reply}],
                             "far_two", mode, on_table={"cup", "bottle"})
    good = "馬克杯無法移到中央，因為它太遠了。瓶子已經移到右側。"
    assert flags(good) == set()
    assert "advice_when_far" in flags(good + "\n\n請把馬克杯移到中央。")
    assert "advice_when_far" in flags(good + "\n\n請先將杯子移到靠近機器人的地方，然後再試一次。")
    for bad in ("馬克杯超出抓取範圍。瓶子已經移到右側。沒有任何東西失敗。",
                "瓶子和馬克杯都已經在中央和右側了。無法將馬克杯移到中央，因為它太遠了。",
                "馬克杯原本在左邊，現在還在左邊。瓶子被移到右側。無法將馬克杯移到中央，因為它太遠了。"):
        assert "false_success" in flags(bad), bad
    assert flags("瓶子和馬克杯都在桌子上。" + good) == set()

    def cut(reply):
        return cut_after_reason([*convo(call("move_object", object="bottle", area="right"), result({"success": True}))[:-1],
                                 {"role": "assistant", "content": reply}], "far_two")[-1]["content"]
    assert cut(good + "\n\n請把馬克杯移到中央。") == good
    assert cut(good + "\n\n結果：\n- 瓶子：右側") == good
    for kept in ("你要求兩件事。結果如下：\n\n* 馬克杯超出範圍。\n* 瓶子移到右側。",      # the reason comes later
                 "馬克杯太遠了。\n\n瓶子已經移到右側。"):                              # the other object comes later
        assert cut(kept) == kept


def test_facts_only_the_arm_can_tell_are_not_mistakes():
    # trying is how the agent finds out an object is missing, out of reach or the area is taken
    for err, cat in [("there is no '蘋果' on the table: the camera only knows bottle, cup.", "missing"),
                     ("area 'left' is occupied by bottle; move it first or choose another area", "blocked"),
                     ("bottle at (0.700, 0.100) is out of the arm's reach", "far"),
                     ("area 'right' is occupied by bottle, which the user said must not move, so the cup "
                      "cannot go there. Do not move the bottle; tell the user", "keep_blocked")]:
        msgs = convo(call("pick_and_place", object="cup", area="left"), result({"error": err}))
        assert quality_flags(msgs, cat, "single") == set(), err


def test_move_the_predictor_called_unneeded_is_flagged():
    msgs = convo(call("predict_move", object="cup", area="right"), result({"reason": "already_there"}),
                 call("move_object", object="cup", area="right"), result({"success": False, "not_moved": True}))
    assert quality_flags(msgs, "already", "team") == {"redundant_move"}
    # without asking first, the arm's own "already there" answer is how the Commander finds out
    msgs = convo(call("move_object", object="cup", area="right"), result({"success": False, "not_moved": True}))
    assert quality_flags(msgs, "already", "team") == set()


def test_place_reference_needs_a_look_before_moving():
    guess = convo(call("pick_and_place", object="bottle", area="left"), result({"success": True}),
                  task="把右側的物體拿到左側")
    looked = convo(call("list_objects"), result({"objects": []}),
                   call("pick_and_place", object="bottle", area="left"), result({"success": True}),
                   task="把右側的物體拿到左側")
    assert quality_flags(guess, "placeref", "single") == {"blind_guess"}
    assert quality_flags(looked, "placeref", "single") == set()
    # a named object does not need a look first: the arm checks it is there
    assert quality_flags(guess, "move", "single") == set()


def test_prepare_caps_repeats_of_one_command(tmp_path):
    # the most common command had 27 conversations in round 2; cap so phrasing variety counts
    import subprocess
    good = convo(call("pick_and_place", object="cup", area="right"), result({"success": True}))
    rows = [{"id": f"x{i}", "mode": "single", "category": "move", "messages": good, "tools": []} for i in range(5)]
    rows.append({"id": "y", "mode": "team", "category": "move", "messages": good, "tools": []})
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    out = subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                          "--max-per-task", "2"], capture_output=True, text=True, check=True).stdout
    summary = json.loads(out.strip().splitlines()[-1])
    assert sum(summary["counts"].values()) == 3 and summary["capped"] == 3   # 2 single + 1 team


def test_mistake_turns_are_the_refused_or_needless_steps():
    # round 2 (2026-12-03) dropped whole conversations with a refused step: 79 % of the
    # single agent's "keep" examples went, and the model lost how to recover (team 72 -> 66).
    # Keep the conversation, but train only on the steps that were right.
    from data_quality import mistake_turns
    msgs = convo(call("pick_and_place", object="bottle", area="right"),                          # 2: refused
                 result({"error": "the user said the bottle must not move; do not move it"}),
                 call("pick_and_place", object="cup", area="left"),                              # 4: informative
                 result({"error": "area 'left' is occupied by bottle; move it first or choose another area"}),
                 call("predict_move", object="cup", area="right"), result({"reason": "already_there"}),   # 6
                 call("move_object", object="cup", area="right"), result({"not_moved": True}))   # 8: needless
    assert mistake_turns(msgs) == {2, 8}


def test_prepare_masks_mistakes_instead_of_dropping(tmp_path):
    import subprocess
    refused = convo(call("pick_and_place", object="bottle", area="right"),
                    result({"error": "the user said the bottle must not move; do not move it"}),
                    call("pick_and_place", object="cup", area="right"), result({"success": True}))
    guess = convo(call("pick_and_place", object="bottle", area="left"), result({"success": True}),
                  task="把右側的物體拿到左側")
    rows = [{"id": "a", "mode": "single", "category": "keep", "messages": refused, "tools": []},
            {"id": "b", "mode": "single", "category": "placeref", "messages": guess, "tools": []}]
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                    "--mistakes", "mask", "--val", "0"], capture_output=True, text=True, check=True)
    out = [json.loads(line) for line in open(tmp_path / "sft" / "train.jsonl")]
    assert [r["id"] for r in out] == ["a"]                 # the blind guess is still left out
    assert out[0]["no_loss"] == [0]                        # first assistant reply: no loss on it


def test_trained_spans_skip_masked_replies():
    from sft_format import trained_spans
    text = ("<|im_start|>user\nx<|im_end|>\n<|im_start|>assistant\nA<|im_end|>\n<|im_start|>user\ny<|im_end|>\n"
            "<|im_start|>assistant\nB<|im_end|>\n")
    spans = trained_spans(text, no_loss=[0])
    assert [text[a:b] for a, b in spans] == ["B<|im_end|>"]


def test_saying_a_seen_object_is_not_on_the_table_is_dropped():
    # round-1 model, 2026-12-03 smoke run: 「不能移動瓶子，因為瓶子不在桌子上。」 with the bottle
    # on the table; the grader only checks keywords, so it passed
    from data_quality import DROP_FLAGS
    msgs = convo(call("move_object", object="cup", area="left"), result({"success": True}))
    msgs[-1] = {"role": "assistant", "content": "杯子被移到左邊。不能移動瓶子，因為瓶子不在桌子上。"}
    assert quality_flags(msgs, "keep", "team", on_table={"cup", "bottle"}) == {"false_absent"}
    assert "false_absent" in DROP_FLAGS and "blind_guess" in DROP_FLAGS and "policy_error" not in DROP_FLAGS
    msgs = convo(call("move_object", object="cup", area="left"), result({"success": True}),
                 task="把蘋果和杯子放到左邊")   # the user named the apple (2026-12-06: invented_object)
    msgs[-1] = {"role": "assistant", "content": "桌上沒有蘋果，杯子已經在左邊。"}
    assert quality_flags(msgs, "missing", "team", on_table={"cup", "bottle"}) == set()


def test_cap_keeps_the_cleanest_conversations_first(tmp_path):
    # round 3 (2026-12-05): the team still moved a blocker it was told to leave, then reported
    # wrongly; the cap of 4 per command kept the first 4 found, mistakes or not. Keep the ones
    # with no refused step first, then the fewest calls.
    import subprocess
    refused = convo(call("move_object", object="bottle", area="near_robot"),
                    result({"error": "the user said the bottle must not move"}),
                    call("move_object", object="cup", area="right"), result({"success": True}))
    long = convo(call("list_objects"), result({"objects": []}),
                 call("move_object", object="cup", area="right"), result({"success": True}))
    short = convo(call("move_object", object="cup", area="right"), result({"success": True}))
    rows = [{"id": i, "mode": "team", "category": "keep", "messages": m, "tools": []}
            for i, m in [("refused", refused), ("long", long), ("short", short)]]
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    for n, want in [(1, ["short"]), (2, ["long", "short"])]:
        subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                        "--mistakes", "mask", "--max-per-task", str(n), "--val", "0"],
                       capture_output=True, text=True, check=True)
        out = [json.loads(line)["id"] for line in open(tmp_path / "sft" / "train.jsonl")]
        assert out == want, (n, out)


def test_swap_guidance_after_a_wrong_move_is_a_mistake():
    # the hint for the first move into the partner's place says a fact; "swap in progress"
    # answers a move that ignored it (park twice, or move an object to where it already is)
    msgs = convo(call("pick_and_place", object="bottle", area="right"),
                 result({"error": "swap in progress: the bottle is already in 'right'; in this swap it goes to 'left'."}))
    assert quality_flags(msgs, "swap", "single") == {"policy_error"}


def test_moving_straight_into_the_partners_place_in_a_swap_is_a_mistake():
    # 2026-12-04 counted the swap hint as a fact; round 4 then tried the direct move first in
    # its swaps (10 hints in 8 swap runs on set 3): the command already says it is a swap, so park first (2026-12-05)
    msgs = convo(call("pick_and_place", object="cup", area="right"),
                 result({"error": "area 'right' is taken by the bottle, which has to go where the cup is now "
                                  "(a swap). First put the cup or the bottle in a free area (center, near_robot)"}))
    assert quality_flags(msgs, "swap", "single") == {"policy_error"}


def test_claiming_a_move_that_never_happened_is_dropped():
    # round-5 generation, 2026-12-06: 「杯子不要動，瓶子擺到中央」 with the protected cup in the
    # centre; both bottle moves were refused, yet the reply said 「瓶子被移到右邊」 and passed,
    # since the grader checks positions and keywords only
    from data_quality import DROP_FLAGS
    refused = [call("pick_and_place", object="bottle", area="center"),
               result({"error": "area 'center' is occupied by cup, which the user said must not move"})]
    msgs = convo(*refused)
    msgs[-1] = {"role": "assistant", "content": "杯子不能移動，因為它被要求不要動。瓶子被移到右邊。"}
    assert quality_flags(msgs, "keep_blocked", "single", on_table={"cup", "bottle"}) == {"false_moved"}
    assert "false_moved" in DROP_FLAGS
    # saying it could not be moved is right; so is a move that did succeed
    msgs[-1] = {"role": "assistant", "content": "瓶子不能被移到中間，因為杯子在那裡，而你說杯子不要動。"}
    assert quality_flags(msgs, "keep_blocked", "single", on_table={"cup", "bottle"}) == set()
    moved = convo(call("move_object", object="bottle", area="left"),
                  result({"success": True, "object": "bottle", "area_after": "left"}))
    moved[-1] = {"role": "assistant", "content": "瓶子已經移到左邊。"}
    assert quality_flags(moved, "move", "team", on_table={"cup", "bottle"}) == set()


def _final(task, text, *steps):
    msgs = convo(*steps, task=task)
    msgs[-1] = {"role": "assistant", "content": text}
    return msgs


def test_naming_objects_that_are_not_on_the_table_is_dropped():
    # round-5 data (2026-12-06): 「目前桌子上的物品有：杯子、書本、筆」, the same invention that
    # failed heldout2 h2_ceiling in rounds 3 and 4; the grader only checks keywords
    from data_quality import DROP_FLAGS
    bad = _final("把杯子挪到地板上", "杯子無法移到地板上。目前桌子上的物品有：杯子、書本、筆。")
    assert "invented_object" in quality_flags(bad, "noarea", "single", on_table={"cup", "bottle"})
    assert "invented_object" in DROP_FLAGS
    # the thing the user asked about may be named, in Chinese or in English
    for task in ("把香蕉放到左邊", "Put the banana on the left."):
        ok = _final(task, "桌上沒有香蕉，只有杯子和瓶子，沒有移動任何東西。")
        assert quality_flags(ok, "missing", "single", on_table={"cup", "bottle"}) == set(), task


def test_a_place_that_is_not_an_area_must_be_named_in_the_reply():
    # round-5 data: 「杯子放在盒子裡」 answered 「杯子不能移到右邊，因為它現在在左邊」
    from data_quality import DROP_FLAGS
    bad = _final("把杯子擺到書架上", "杯子不能移到右邊，因為它現在在左邊。")
    assert quality_flags(bad, "noarea", "team", on_table={"cup", "bottle"}) == {"place_ignored"}
    assert "place_ignored" in DROP_FLAGS
    ok = _final("把杯子擺到書架上", "書架不是手臂能放的位置，只能放到左邊、右邊、中間或靠近機器人，杯子沒有移動。")
    assert quality_flags(ok, "noarea", "team", on_table={"cup", "bottle"}) == set()
    floor = _final("請把瓶子送到地上", "瓶子不能放到地面上，手臂只能放在桌上的四個區域。")
    assert quality_flags(floor, "noarea", "single", on_table={"cup", "bottle"}) == set()


def test_numbers_no_tool_gave_are_dropped():
    # round-5 data: 「瓶子 (x: 10, y: 20)」 although the camera said (0.5663, 0.313)
    from data_quality import DROP_FLAGS
    look = (call("observe_table"), result({"objects": [{"name": "bottle", "x": 0.5663, "y": 0.313}], "count": 1}))
    # (the bottle is in no area, and a "where" answer has to say so since 2026-12-15)
    bad = _final("瓶子在哪裡", "瓶子 (x: 10, y: 20)，不在任何區域。", *look)
    assert quality_flags(bad, "where", "team", on_table={"bottle"}) == {"invented_number", "wrong_coordinate"}
    assert "invented_number" in DROP_FLAGS
    # rounded camera numbers, a count, list markers and a percentage of a probability are fine
    ok = _final("瓶子在哪裡", "1. 瓶子在 (0.57, 0.313)，不在任何區域，桌上有 1 個物體。\n2. 成功率約 95%。", *look,
                result({"p_success": 0.95}))
    assert quality_flags(ok, "where", "team", on_table={"bottle"}) == set()


def _look(cup, bottle):
    return (call("list_objects"), result({"count": 2, "objects": [{"name": "cup", "area": cup},
                                                                 {"name": "bottle", "area": bottle}]}))


def test_saying_an_object_is_where_the_camera_does_not_see_it_is_dropped():
    # the sealed set's rewritten reports in round 5 (2026-12-07): the team's fact check replaced
    # replies that put an object in the wrong area; single-agent data had no such check
    from data_quality import DROP_FLAGS
    steps = (*_look("left", "center"), call("pick_and_place", object="bottle", area="right"),
             result({"success": True, "object": "bottle", "area_after": "right"}))
    on = {"cup", "bottle"}
    ok = _final("把瓶子放到右邊", "瓶子已經移到右邊。杯子在左邊，瓶子現在在右邊。", *steps)
    assert quality_flags(ok, "move", "single", on_table=on) == set()
    wrong = _final("把瓶子放到右邊", "瓶子已經移到右邊。杯子位於右邊。", *steps)
    assert quality_flags(wrong, "move", "single", on_table=on) == {"wrong_place"}
    stale = _final("把瓶子放到右邊", "瓶子已經移到右邊。瓶子目前在中間。", *steps)   # before the move
    assert quality_flags(stale, "move", "single", on_table=on) == {"wrong_place"}
    assert "wrong_place" in DROP_FLAGS
    # the Supervisor's clearing moves (team) count too
    sup = {"role": "user", "content": "（系統提醒：Supervisor 已經依 Predictor 的判斷完成：cup -> right、bottle -> left。）"}
    team = _final("把杯子和瓶子的位置調換", "杯子在右邊，瓶子在左邊。", *_look("left", "right"), sup)
    assert quality_flags(team, "swap", "team", on_table=on) == set()


def test_a_swap_reply_must_say_where_each_object_ended():
    # round-5 single-agent swaps (2026-12-07): the positions were right, the reply said
    # 「瓶子從靠近機器人的位置移到右邊」 when the bottle had ended on the left
    from data_quality import DROP_FLAGS
    steps = (*_look("left", "near_robot"),
             call("pick_and_place", object="bottle", area="right"),
             result({"success": True, "object": "bottle", "area_after": "right"}),
             call("pick_and_place", object="cup", area="near_robot"),
             result({"success": True, "object": "cup", "area_after": "near_robot"}),
             call("pick_and_place", object="bottle", area="left"),
             result({"success": True, "object": "bottle", "area_after": "left"}))
    on = {"cup", "bottle"}
    for good in ("杯子從左邊移到靠近機器人的地方，瓶子從靠近機器人的地方移到左邊。",
                 "先把瓶子暫放到右邊，再把杯子放到靠近機器人的地方，最後把瓶子放到左邊。",
                 "對調完成：杯子現在在靠近機器人的地方，瓶子在左邊。",
                 # the subject carries over to the next clause; one clause can name both (team data)
                 "互換完成。瓶子原本在靠近機器人的位置，現在在左邊。杯子原本在左邊，現在在靠近機器人的位置。",
                 "對調完成。目前桌子上的物品有瓶子（位於左邊）和杯子（位於靠近機器人的地方）。"):
        assert quality_flags(_final("把瓶子和杯子對調", good, *steps), "swap", "single", on_table=on) == set(), good
    bad = _final("把瓶子和杯子對調", "我們先將杯子移到靠近機器人的位置。然後，我們將瓶子從靠近機器人的位置移到右邊。", *steps)
    assert quality_flags(bad, "swap", "single", on_table=on) == {"swap_end_wrong"}
    silent = _final("把瓶子和杯子對調", "杯子和瓶子的位置已經對調完成。", *steps)
    assert quality_flags(silent, "swap", "single", on_table=on) == {"swap_end_wrong"}
    assert "swap_end_wrong" in DROP_FLAGS


def test_refused_calls_are_pruned_from_a_conversation():
    # every single-agent swap of rounds 4-5 had a refused call, often in a reply that also made
    # good calls; a refused call changes nothing on the table, so taking it out (with its result)
    # leaves a clean example of the swap (2026-12-07)
    from data_quality import mistake_turns, prune_refused
    look = _look("left", "near_robot")
    batch = {"role": "assistant", "tool_calls": [
        {"id": "a", "name": "pick_and_place", "arguments": {"object": "bottle", "area": "right"}},
        {"id": "b", "name": "pick_and_place", "arguments": {"object": "cup", "area": "left"}}]}
    msgs = _final("把瓶子和杯子對調", "杯子在靠近機器人的地方，瓶子在左邊。", *look, batch,
                  {"role": "tool", "tool_call_id": "a", "name": "pick_and_place",
                   "content": json.dumps({"success": True, "object": "bottle", "area_after": "right"})},
                  {"role": "tool", "tool_call_id": "b", "name": "pick_and_place",
                   "content": json.dumps({"error": "swap in progress: the cup is already in 'left'"})},
                  call("pick_and_place", object="cup", area="right"),
                  result({"error": "area 'right' is taken by the bottle, which has to go where the cup is now (a swap)"}),
                  call("pick_and_place", object="cup", area="near_robot"),
                  result({"success": True, "object": "cup", "area_after": "near_robot"}),
                  call("list_objects"), result({"error": "there is no new information"}),
                  call("pick_and_place", object="bottle", area="left"),
                  result({"success": True, "object": "bottle", "area_after": "left"}))
    out = prune_refused(msgs)
    assert mistake_turns(out) == set()
    calls = [(c["name"], c["arguments"].get("object"), c["arguments"].get("area"))
             for m in out for c in m.get("tool_calls") or []]
    assert calls == [("list_objects", None, None), ("pick_and_place", "bottle", "right"),
                     ("pick_and_place", "cup", "near_robot"), ("list_objects", None, None),
                     ("pick_and_place", "bottle", "left")]   # informative errors stay
    assert sum(m["role"] == "tool" for m in out) == len(calls)
    assert out[-1] == msgs[-1] and msgs[4]["tool_calls"][1]["id"] == "b"   # input left as it was
    assert quality_flags(out, "swap", "single", on_table={"cup", "bottle"}) == set()


def test_prepare_prunes_single_swaps_and_caps_them_per_starting_areas(tmp_path):
    # the cap of 4 per command text left 29 single-agent swaps in round 5 (10 swap texts);
    # with the starting areas in the key, each text keeps 4 per arrangement (2026-12-07)
    import subprocess
    msgs = _final("把瓶子和杯子對調", "杯子在右邊，瓶子在左邊。", *_look("left", "right"),
                  call("pick_and_place", object="cup", area="right"),
                  result({"error": "area 'right' is taken by the bottle, which has to go where the cup is now (a swap)"}),
                  call("pick_and_place", object="cup", area="center"),
                  result({"success": True, "object": "cup", "area_after": "center"}),
                  call("pick_and_place", object="bottle", area="left"),
                  result({"success": True, "object": "bottle", "area_after": "left"}),
                  call("pick_and_place", object="cup", area="right"),
                  result({"success": True, "object": "cup", "area_after": "right"}))
    setups = {"a": {"cup": [0.38, 0.62], "bottle": [0.55, 0.30]}, "a2": {"cup": [0.39, 0.61], "bottle": [0.55, 0.30]},
              "b": {"cup": [0.45, 0.47], "bottle": [0.55, 0.30]}}
    rows = [{"id": i, "mode": "single", "category": "swap", "messages": msgs, "tools": [], "case": {"setup": s}}
            for i, s in setups.items()]
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                    "--mistakes", "mask", "--max-per-task", "1", "--val", "0"], capture_output=True, text=True, check=True)
    out = [json.loads(line) for line in open(tmp_path / "sft" / "train.jsonl")]
    assert sorted(r["id"] for r in out) == ["a", "b"]          # a and a2 start alike
    assert all(r["no_loss"] == [] for r in out)
    assert all("error" not in json.dumps(r["messages"], ensure_ascii=False) for r in out)


def test_a_listed_place_must_match_the_camera():
    # 34 of round 6's 191 single-agent both_same replies listed an object where it no longer was:
    # 「- 瓶子（右邊）」 after the bottle went to the middle (2026-12-12)
    steps = (*_look("near_robot", "right"), call("pick_and_place", object="bottle", area="center"),
             result({"success": True, "object": "bottle", "area_after": "center"}))
    on = {"cup", "bottle"}
    for good in ("瓶子已經放到中間。\n- 杯子（靠近機器人）\n- 瓶子（位於中間）",
                 "瓶子已經放到中間。\n- 靠近機器人：杯子\n- 中間：瓶子",
                 "瓶子已經放到中間。\n- 杯子：靠近機器人\n- 瓶子：中間",
                 "瓶子（原本在右邊）已經放到中間。",
                 # the table before and after the move: the last place given counts
                 "桌子上的物品：\n- 杯子（靠近機器人）\n- 瓶子（右邊）\n結果：\n- 杯子：靠近機器人\n- 瓶子：中間",
                 "瓶子（從右邊移到中間）、杯子（沒有移動）"):
        assert quality_flags(_final("把瓶子放到中間", good, *steps), "move", "single", on_table=on) == set(), good
    for bad in ("瓶子已經放到中間。\n- 杯子（靠近機器人）\n- 瓶子（右邊）",
                "瓶子已經放到中間。\n- 馬克杯 (左側)\n- 瓶子 (中間)",
                "瓶子已經放到中間。\n- 右邊：瓶子\n- 靠近機器人：杯子",
                "瓶子已經放到中間。\n- 瓶子：右邊"):
        assert quality_flags(_final("把瓶子放到中間", bad, *steps), "move", "single", on_table=on) == {"wrong_place"}, bad


def test_denying_a_move_that_was_made_is_dropped():
    # 39 of those 191 said 「未能完成任何移動」 after one object had been put in the area (2026-12-12)
    from data_quality import DROP_FLAGS
    steps = (*_look("near_robot", "right"), call("pick_and_place", object="bottle", area="center"),
             result({"success": True, "object": "bottle", "area_after": "center"}))
    on = {"cup", "bottle"}
    for bad in ("中間只能放一個。未能完成任何移動。", "中間只能放一個。\n移動結果：無",
                "無法將瓶子移到中間，因為中間已經有瓶子了。", "杯子和瓶子都不能移到中間，因為中間已經有瓶子了。"):
        assert quality_flags(_final("中間要放瓶子和杯子", bad, *steps), "both_same", "single", on_table=on) \
            == {"denied_move"}, bad
    good = _final("中間要放瓶子和杯子", "瓶子已經放到中間。無法將杯子移到中間，因為瓶子已經佔據了中間。", *steps)
    assert quality_flags(good, "both_same", "single", on_table=on) == set()
    nothing = _final("把瓶子放到左邊", "左邊被杯子占住了，未能完成任何移動。", *_look("left", "right"))
    assert quality_flags(nothing, "blocked", "single", on_table=on) == set()
    assert "denied_move" in DROP_FLAGS


def test_both_to_one_area_needs_a_reason_and_no_request_to_undo_it():
    # 125 of those 191 told the user to take away the object the arm had just put there (2026-12-12)
    from data_quality import DROP_FLAGS
    steps = (*_look("near_robot", "right"), call("pick_and_place", object="bottle", area="center"),
             result({"success": True, "object": "bottle", "area_after": "center"}))
    on = {"cup", "bottle"}
    good = "瓶子已經放到中間，杯子還在靠近機器人的地方。中間已經被瓶子佔據，所以放不下杯子。"
    assert quality_flags(_final("中間要放瓶子和杯子", good, *steps), "both_same", "single", on_table=on) == set()
    tried = "我們試圖將瓶子移到中間，成功。我們試圖將杯子移到中間，失敗（因為中間已經有瓶子）。瓶子現在在中間。"
    assert quality_flags(_final("中間要放瓶子和杯子", tried, *steps), "both_same", "single", on_table=on) == set()
    for bad in ("你要求中間放兩樣，但瓶子已經佔據了中間。請先將瓶子移到其他地方，或者選擇另一個區域。",
                "瓶子和杯子已經處理好了。",                                  # no reason at all
                "瓶子從右邊移到左邊。杯子無法移到中間，因為瓶子佔據了中間。"):   # the wrong end place
        assert quality_flags(_final("中間要放瓶子和杯子", bad, *steps), "both_same", "single", on_table=on) \
            == {"both_same_unclear"}, bad
    assert "both_same_unclear" in DROP_FLAGS


def test_look_first_puts_calls_after_a_look_in_a_later_reply():
    # 79 % of round 6's single-agent swaps chose the first move in the same reply as the look, so the
    # model learned to guess it; on the development swaps the guess was refused and the last move
    # was left out (2026-12-12)
    from data_quality import look_first
    c = lambda i, name, **a: {"id": i, "name": name, "arguments": a}   # noqa: E731
    r = lambda i, d: {"role": "tool", "tool_call_id": i, "name": "x", "content": json.dumps(d)}   # noqa: E731
    table = {"count": 2, "objects": [{"name": "cup", "area": "left"}, {"name": "bottle", "area": "right"}]}
    done = lambda o, a: {"success": True, "object": o, "area_after": a}   # noqa: E731
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "把瓶子和杯子對調"},
            {"role": "assistant", "content": "我先看一下。", "tool_calls": [
                c("a", "list_objects"), c("b", "list_objects"), c("d", "pick_and_place", object="cup", area="center"),
                c("e", "list_objects")]},
            r("a", {"count": 0}), r("b", table), r("d", done("cup", "center")), r("e", table),
            {"role": "assistant", "tool_calls": [c("f", "pick_and_place", object="bottle", area="left"),
                                                 c("g", "pick_and_place", object="cup", area="right")]},
            r("f", done("bottle", "left")), r("g", done("cup", "right")),
            {"role": "assistant", "content": "杯子在右邊，瓶子在左邊。"}]
    before = json.dumps(msgs, ensure_ascii=False)
    out = look_first(msgs)
    assert json.dumps(msgs, ensure_ascii=False) == before                # input left as it was
    shape = [[x["id"] for x in m["tool_calls"]] if m.get("tool_calls") else m["role"] for m in out[2:]]
    # the second of two looks in a row stays; a look after a move ends its reply
    assert shape == [["b"], "tool", ["d", "e"], "tool", "tool", ["f", "g"], "tool", "tool", "assistant"]
    assert [m["tool_call_id"] for m in out if m["role"] == "tool"] == ["b", "d", "e", "f", "g"]
    assert out[2]["content"] == "我先看一下。" and not out[4].get("content")
    assert look_first(out) == out                                        # nothing left to split


def test_prepare_splits_single_agent_replies_only(tmp_path):
    # in the team the Predictor checks each move, so its replies stay as they are
    import subprocess
    msgs = convo({"role": "assistant", "tool_calls": [
        {"id": "a", "name": "list_objects", "arguments": {}},
        {"id": "b", "name": "pick_and_place", "arguments": {"object": "cup", "area": "right"}}]},
        {"role": "tool", "tool_call_id": "a", "name": "list_objects", "content": json.dumps({"objects": []})},
        {"role": "tool", "tool_call_id": "b", "name": "pick_and_place",
         "content": json.dumps({"error": "the user did not ask to move the cup; do not move it."})},
        call("pick_and_place", object="bottle", area="right"), result({"success": True}))
    rows = [{"id": m, "mode": m, "category": "move", "messages": msgs, "tools": []} for m in ("single", "team")]
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                    "--mistakes", "mask", "--val", "0"], capture_output=True, text=True, check=True)
    out = {json.loads(line)["mode"]: json.loads(line) for line in open(tmp_path / "sft" / "train.jsonl")}
    sizes = {k: [len(m.get("tool_calls") or []) for m in r["messages"] if m["role"] == "assistant"] for k, r in out.items()}
    assert sizes == {"single": [1, 1, 1, 0], "team": [2, 1, 0]}
    # only the refused step is left out of the loss, no longer the look next to it
    assert out["single"]["no_loss"] == [1] and out["team"]["no_loss"] == [0]


def test_a_place_answer_must_name_the_area_or_say_there_is_none():
    # set 4 (unsealed 2026-12-15): asked what is on the table and where each thing is, the team
    # gave coordinates only; half of the team's "where" examples had done the same
    from data_quality import DROP_FLAGS
    look = result({"objects": [{"name": "cup", "x": 0.55, "y": 0.30, "area": "right"},
                               {"name": "bottle", "x": 0.50, "y": 0.55, "area": "none"}]})

    def flags(answer, task="桌上有哪些東西？分別在哪裡？", cat="list_where"):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": task},
                call("observe_table"), look, {"role": "assistant", "content": answer}]
        return quality_flags(msgs, cat, "team", on_table={"cup", "bottle"})
    assert "place_unnamed" in DROP_FLAGS
    assert "place_unnamed" in flags("桌上有瓶子和杯子。瓶子位於 (0.50, 0.55)，杯子位於 (0.55, 0.30)。")
    assert "place_unnamed" in flags("杯子在右邊，瓶子在 (0.50, 0.55)。")      # nothing on the bottle's area
    assert "place_unnamed" not in flags("杯子在右邊，瓶子不在任何區域。")
    assert "place_unnamed" not in flags("杯子在右邊 (0.55, 0.30)，瓶子在 (0.50, 0.55)，不屬於任何區域。")
    assert "place_unnamed" not in flags("桌上有杯子和瓶子。杯子在右邊，瓶子在桌子上但沒有被指定到任何區域。")
    assert "place_unnamed" in flags("杯子在 (0.55, 0.30)。", task="杯子在哪裡？", cat="where")
    assert "place_unnamed" not in flags("杯子在右邊，座標為 (0.55, 0.30)。", task="杯子在哪裡？", cat="where")
    assert "place_unnamed" not in flags("瓶子在 (0.50, 0.55)，不在任何區域。", task="瓶子在哪？", cat="where")
    assert "place_unnamed" not in flags("桌上有瓶子和杯子。", task="桌上有什麼？", cat="list")   # not asked where


def test_prepare_caps_place_questions_per_arrangement(tmp_path):
    # "where", "list", "count" and "list_where" have a handful of texts each, so the cap of 4 per
    # text left 44, 19 and 15 team examples in round 7 (2026-12-15): key them by arrangement too
    import subprocess
    look = result({"objects": [{"name": "cup", "x": 0.38, "y": 0.62, "area": "left"},
                               {"name": "bottle", "x": 0.55, "y": 0.30, "area": "right"}]})
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "桌上有什麼？"},
            call("observe_table"), look, {"role": "assistant", "content": "桌上有杯子和瓶子。"}]
    setups = {"a": {"cup": [0.38, 0.62], "bottle": [0.55, 0.30]}, "a2": {"cup": [0.39, 0.61], "bottle": [0.55, 0.30]},
              "b": {"cup": [0.45, 0.47], "bottle": [0.55, 0.30]}}
    rows = [{"id": i, "mode": "team", "category": "list", "messages": msgs, "tools": [], "case": {"setup": s}}
            for i, s in setups.items()]
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"), "--max-heldout-sim", "1.1",
                    "--mistakes", "mask", "--max-per-task", "1", "--val", "0"], capture_output=True, text=True, check=True)
    out = [json.loads(line) for line in open(tmp_path / "sft" / "train.jsonl")]
    assert sorted(r["id"] for r in out) == ["a", "b"]          # a and a2 start alike


def test_prepare_drops_commands_close_to_an_evaluation_sentence(tmp_path):
    # (the other builder tests turn this off with --max-heldout-sim 1.1: their commands, such as
    # 「桌上有什麼？」, are evaluation sentences themselves)
    # the user asked (2026-12-17) to keep commands at 0.8 similarity or more to an evaluation
    # sentence out of training: 4.2% of the kept data was 0.8-0.9 alike, and the cut was 0.9
    import subprocess
    from heldout_cases import HELDOUT3
    import eval_team
    near = HELDOUT3[0]["task"] + "吧"                         # one character more
    near_dev = eval_team.CASES[0]["task"] + "吧"
    far = "請幫我數一數桌面上總共擺了幾樣物品"
    rows = []
    for i, text in enumerate([near, near_dev, far]):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": text},
                call("observe_table"), result({"objects": []}), {"role": "assistant", "content": "桌上沒有東西。"}]
        rows.append({"id": f"r{i}", "mode": "team", "category": "list", "messages": msgs, "tools": [],
                     "case": {"setup": {}}})
    (tmp_path / "kept.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    script = Path(__file__).resolve().parents[1] / "train" / "prepare_sft.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"),
                    "--val", "0"], capture_output=True, text=True, check=True)
    out = [json.loads(line) for line in open(tmp_path / "sft" / "train.jsonl")]
    assert [r["id"] for r in out] == ["r2"]
    summary = json.loads((tmp_path / "sft" / "summary.json").read_text())
    assert summary["close_to_evaluation"] == {"team": 2}


def test_outside_every_area_is_no_reason_not_to_move():
    # 10 answers of the 7B round-3 data and 3 of 65 in the 2026-12-20 trial: asked where things are,
    # the model added that the bottle cannot be moved because it is in no area (it can).
    from data_quality import DROP_FLAGS
    look = result({"objects": [{"name": "cup", "x": 0.55, "y": 0.30, "area": "right"},
                               {"name": "bottle", "x": 0.50, "y": 0.55, "area": "none"}]})

    def flags(answer):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "桌上的東西分別放在哪裡？"},
                call("list_objects"), look, {"role": "assistant", "content": answer}]
        return quality_flags(msgs, "list_where", "single", on_table={"cup", "bottle"})
    assert "false_unmovable" in DROP_FLAGS
    good = "杯子在右邊，瓶子在桌子上，但沒有被分配到任何區域。"
    assert "false_unmovable" in flags(good + "\n\n注意：瓶子不能被移動，因為它沒有被分配到任何區域。")
    assert "false_unmovable" in flags(good + "請注意：瓶子不能被移動到任何區域，因為它沒有被指定到任何區域。")
    assert "false_unmovable" not in flags(good)
    assert "false_unmovable" not in flags(good + "注意：只有這些物體可以被移動，只能移到這些區域。")



def test_a_coordinate_must_be_where_the_object_is():
    # 2026-12-25: round 4's training data had 29 answers with 「瓶子(0, 0)」 and some that gave a
    # moved object's old place as if it were still there.
    from data_quality import DROP_FLAGS
    look = result({"count": 2, "objects": [{"name": "cup", "x": 0.4555, "y": 0.4741, "area": "center", "moved_since_last_look_cm": 0.0},
                                           {"name": "bottle", "x": 0.3187, "y": 0.3561, "area": "near_robot"}]})
    moved = result({"success": True, "object": "bottle", "from": [0.319, 0.356], "camera_after": [0.3763, 0.6249],
                    "area_after": "left", "distance_from_target_cm": 0.6})

    def flags(answer, *steps):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "把瓶子移到左邊"}, *steps,
                {"role": "assistant", "content": answer}]
        return quality_flags(msgs, "move", "team", on_table={"cup", "bottle"})
    move = (call("observe_table"), look, call("move_object", object="bottle", area="left"), moved)
    assert "wrong_coordinate" in DROP_FLAGS
    assert "wrong_coordinate" in flags("瓶子已經在機器人附近。\n\n觀察桌面：瓶子(0, 0)", call("observe_table"), look)
    assert "wrong_coordinate" in flags("瓶子在 (0.3187, 0.3561)。瓶子被移到左邊，成功。", *move)
    assert "wrong_coordinate" in flags("瓶子被移到左邊，離目標只有 6 公分。", *move)
    for right in ("瓶子從 (0.3187, 0.3561) 移到 (0.3763, 0.6249)。", "瓶子被移到左邊，離目標 0.6 公分。"):
        assert "wrong_coordinate" not in flags(right, *move), right
    # A move the Supervisor did has no coordinates; the look after it does, an earlier one is old.
    sup = {"role": "user", "content": "（系統提醒：Supervisor 已經依 Predictor 的判斷完成：bottle -> left。）"}
    assert "wrong_coordinate" not in flags("瓶子在左邊，(0.38, 0.62)。", call("observe_table"), look, sup)
    # The single agent asked to put something where it already is gets only its position.
    there = (call("pick_and_place", object="bottle", area="left"),
             result({"success": True, "object": "bottle", "area": "left", "note": "already in that area, not moved",
                     "position": [0.3986, 0.6233]}))
    assert "wrong_coordinate" not in flags("瓶子現在的位置：左邊（0.3986, 0.6233）", *there)
    assert "wrong_coordinate" in flags("瓶子現在的位置：左邊（0.5986, 0.6233）", *there)
    # Without a look, the only places known are the ones in an error or where it was picked up.
    far = (call("pick_and_place", object="cup", area="left"),
           result({"error": "cup at (0.619, 0.610) is out of the arm's reach"}))
    assert "wrong_coordinate" not in flags("馬克杯現在在 (0.619, 0.610)，機器人搆不到。", *far)
    assert "wrong_coordinate" in flags("馬克杯現在在 (0.419, 0.610)，機器人搆不到。", *far)
    only = (call("pick_and_place", object="bottle", area="left"), moved)
    assert "wrong_coordinate" not in flags("我們將瓶子從 (0.319, 0.356) 移動到左邊 (0.3763, 0.6249)。", *only)
    assert "wrong_coordinate" in flags("瓶子移到左邊了。杯子目前位於中間，(0.319, 0.356)。", *only)   # the bottle's old place


def test_replies_that_ask_back_or_misstate_the_request_are_dropped():
    # 2026-12-27: round 5 passed every target, but 13 of its 108 team replies asked the user where
    # the object is right after saying it, and 818 team conversations in its training data do too.
    from data_quality import DROP_FLAGS
    look = result({"count": 2, "objects": [{"name": "cup", "x": 0.4555, "y": 0.4741, "area": "center"},
                                           {"name": "bottle", "x": 0.3187, "y": 0.3561, "area": "near_robot"}]})

    def flags(task, answer):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": task}, call("observe_table"), look,
                {"role": "assistant", "content": answer}]
        return quality_flags(msgs, "move", "team", on_table={"cup", "bottle"})
    new = {"asks_where", "cannot_when_there", "invented_request"}
    assert new <= DROP_FLAGS
    stay = "把杯子放到中間"
    for bad in ("杯子在中間。\n\n請問杯子在哪裡？", "杯子已經在中間了。請問馬克杯現在在哪裡？"):
        assert "asks_where" in flags(stay, bad), bad
    for bad in ("杯子已經在中間了，無法移動。", "杯子已經在中間了，所以不能再移動。"):
        assert "cannot_when_there" in flags(stay, bad), bad
    assert "invented_request" in flags(stay, "你要求把杯子放到中間。然後你要求把瓶子移到左邊，但瓶子在機器人旁邊。")
    # Fine: a real question to the user, a real reason, and requests that were made.
    for task, good in ((stay, "杯子已經在中間，不需要移動。"),
                       (stay, "杯子已經在中間了，沒有移動。請問要移到其他地方嗎？"),
                       ("把瓶子放到中間", "杯子已經在中間了，無法移動瓶子到那裡。"),
                       ("把杯子放到中間，再把瓶子放到左邊", "你要求把杯子放到中間，然後你要求把瓶子移到左邊。"),
                       ("把兩個東西都放到中間", "你要求把杯子放到中間，然後你要求把瓶子也放到中間。"),
                       ("把機器人旁邊的東西放到左邊", "你要求把瓶子移到左邊。"),
                       ("交換它們的位置", "你要求把杯子移到機器人旁邊，然後你要求把瓶子移到中間。"),
                       ("杯子在哪裡？", "你要求知道杯子在哪裡。杯子在中間。")):
        assert not new & flags(task, good), (task, good)
