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
                     ("bottle at (0.700, 0.100) is out of the arm's reach", "far")]:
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
