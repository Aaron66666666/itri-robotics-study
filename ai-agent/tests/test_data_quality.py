"""Training-data quality filter (train/data_quality.py): passing conversations can still teach bad habits."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from data_quality import quality_flags  # noqa: E402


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
    out = subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"),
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
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"),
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
        subprocess.run([sys.executable, str(script), "--data", str(tmp_path), "--out", str(tmp_path / "sft"),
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
