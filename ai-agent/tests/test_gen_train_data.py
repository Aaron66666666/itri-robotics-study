"""Training-data generator options for self-training (tools/gen_train_data.py)."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import gen_train_data as g  # noqa: E402


def calls(n):
    return [{"role": "assistant", "tool_calls": [{"id": "c", "name": "x", "arguments": {}}] * n},
            {"role": "assistant", "content": "好了"}]


def test_best_of_n_keeps_the_shortest_correct_conversation():
    cands = [{"attempt": 0, "messages": calls(4)}, {"attempt": 1, "messages": calls(2)},
             {"attempt": 2, "messages": calls(2)}]
    assert g.pick_best(cands)["attempt"] == 1          # fewest tool calls, then the earliest try


def test_category_weights_steer_the_mix():
    w = g.parse_weights("placeref=50,english=50,move=0")   # other kinds keep their weights (66 in all)
    rng = random.Random(1)
    cats = [g.make_case(rng, w)["category"] for _ in range(200)]
    assert "move" not in cats
    assert cats.count("placeref") + cats.count("english") > 90   # about 60 %, default 9 %
    try:
        g.parse_weights("nosuch=3")
    except ValueError as e:
        assert "nosuch" in str(e)
    else:
        raise AssertionError("unknown category accepted")
