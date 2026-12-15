"""check_set5: the user's own set 5 (heldout5_cases.py) is checked for its shape only, and no
message quotes a case's words, so the checks can run without anyone else reading the set
(2026-12-15)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_set5 import problems  # noqa: E402
from heldout_cases import LEFT, RIGHT  # noqa: E402

GOOD = {"id": "s5_01", "task": "秘密的句子", "setup": {"cup": LEFT, "bottle": RIGHT},
        "expect": {"cup": "center"}, "answer_all": ["秘密"]}


def test_a_good_set_has_no_problems():
    other = dict(GOOD, id="s5_02", expect={}, one_in=("right", ["cup", "bottle"]), answer_any=["秘密"],
                 expect_team={"bottle": "not:left"}, answer_coords="cup", answer_none=["秘密"])
    assert problems([GOOD, other]) == []


def test_each_kind_of_mistake_is_found_without_quoting_the_case():
    no_expect = {k: v for k, v in GOOD.items() if k != "expect"}
    bad = [GOOD,
           dict(GOOD),                                             # 2: the same id again
           dict(GOOD, id="s5_03", task=""),                        # 3: no command
           dict(GOOD, id="s5_04", setup={"cup": LEFT}),            # 4: the bottle has no place
           dict(GOOD, id="s5_05", expect={"cup": "kitchen"}),      # 5: no such area
           dict(GOOD, id="s5_06", answer_all="秘密"),              # 6: a word, not a list of words
           dict(GOOD, id="s5_07", setup={"cup": (0.5,), "bottle": RIGHT}),   # 7: not x, y
           dict(GOOD, id="s5_08", one_in=("left", ["phone"])),     # 8: no such object
           dict(no_expect, id="s5_09"),                            # 9: expect is missing
           dict(GOOD, id="s5_10", colour="red"),                   # 10: unknown field
           dict(GOOD, id="s5_11", setup={"cup": (1.7, 0.4), "bottle": RIGHT})]   # 11: off the table
    found = problems(bad)
    assert sorted({int(p.split(":")[0].split()[1]) for p in found}) == list(range(2, 12))
    assert not any("秘密" in p for p in found)


def test_the_number_of_cases_is_only_a_note():
    assert problems([dict(GOOD, id=f"s5_{i}") for i in range(3)]) == []
