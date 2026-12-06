"""The evaluation's grade (eval_team.grade): what counts as a correct run."""
from eval_team import grade

CASE = {"id": "t", "task": "把杯子放到桌子外面", "setup": {}, "expect": {}, "answer_any": ["無法"]}
POS = {"cup": (0.50, 0.55)}


def test_integer_coordinates_are_invented_numbers():
    # round 4 (2026-12-06): 「杯子（x=10, y=20）」 counted as a correct run in 4 dev runs and
    # 3 runs of set 4; only decimals were checked
    for answer in ("無法放到外面。目前桌面上的物品： - 杯子（x=10, y=20）", "無法。杯子 (x: 10, y: 20)",
                   "無法。杯子在 (10, 20)"):
        g = grade(CASE, "team", POS, POS, answer, ['{"x": 0.5, "y": 0.55}'], "final", [0.5, 0.55])
        assert not g["no_invented_numbers"] and not g["pass"], answer
    g = grade(CASE, "team", POS, POS, "無法放到外面，杯子在 (0.50, 0.55)，約 25 秒。", ['{"x": 0.5, "y": 0.55}'],
              "final", [0.5, 0.55])
    assert g["pass"]
