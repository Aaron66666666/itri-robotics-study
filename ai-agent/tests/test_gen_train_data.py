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


def refused_then_done():
    return [{"role": "assistant", "tool_calls": [{"id": "c", "name": "move_object", "arguments": {}}]},
            {"role": "tool", "content": '{"error": "the user said the bottle must not move"}'},
            {"role": "assistant", "content": "好了"}]


def test_best_of_n_prefers_a_run_with_no_refused_step():
    # round 3 (2026-12-05): over half of the team's "keep" and swap examples had a refused
    # step (masked in training), so the model rarely saw a clean run and still made the mistake
    cands = [{"attempt": 0, "messages": refused_then_done()}, {"attempt": 1, "messages": calls(3)}]
    assert g.pick_best(cands)["attempt"] == 1


def test_want_clean_keeps_trying_until_a_clean_run():
    dirty = {"attempt": 0, "messages": refused_then_done()}
    clean = {"attempt": 1, "messages": calls(2)}
    assert g.done_trying([dirty], best_of=1, want_clean=False)
    assert not g.done_trying([dirty], best_of=1, want_clean=True)
    assert g.done_trying([dirty, clean], best_of=1, want_clean=True)
    assert not g.done_trying([clean], best_of=2, want_clean=True)     # best-of still counts
