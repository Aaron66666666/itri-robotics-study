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


MOVE = {"id": "m", "task": "把瓶子移到左邊", "setup": {}, "expect": {"bottle": "left"}, "answer_all": ["瓶"]}
BEFORE = {"cup": (0.45, 0.47), "bottle": (0.32, 0.36)}
AFTER = {"cup": (0.45, 0.47), "bottle": (0.38, 0.62)}
TOOLS = ['{"objects": [{"name": "bottle", "x": 0.3187, "y": 0.3561}, {"name": "cup", "x": 0.4555, "y": 0.4741}]}',
         '{"success": true, "object": "bottle", "from": [0.325, 0.357], "camera_after": [0.3763, 0.6249], '
         '"distance_from_target_cm": 0.6, "moved_since_last_look_cm": 0.0}']


def test_a_coordinate_must_be_where_the_object_is():
    # 2026-12-25: both kinds passed 3 of 3 times on set 4; every number had been in some tool result
    for mode in ("single", "team"):
        for wrong in ("瓶子現在在 (0.3187, 0.3561)，已經移到左邊。", "瓶子移到左邊了。觀察桌面：瓶子(0, 0)"):
            g = grade(MOVE, mode, BEFORE, AFTER, wrong, TOOLS, "final", [])
            assert not g["true_coordinates"] and not g["pass"], wrong
        for right in ("瓶子現在在 (0.3763, 0.6249)。", "瓶子從 (0.3187, 0.3561) 移到左邊。", "瓶子在左邊。"):
            assert grade(MOVE, mode, BEFORE, AFTER, right, TOOLS, "final", [])["pass"], right


def test_a_distance_must_match_the_tool():
    assert not grade(MOVE, "single", BEFORE, AFTER, "瓶子移到左邊，離目標只有 6 公分。", TOOLS, "final")["pass"]
    assert grade(MOVE, "single", BEFORE, AFTER, "瓶子移到左邊，離目標只有 0.6 公分。", TOOLS, "final")["pass"]


def test_a_false_place_fails():
    # 2026-12-29: round 6 said this of a cup out of reach at no area, and it passed
    far, table = {"cup": (0.601, 0.601), "bottle": (0.45, 0.47)}, ['{"x": 0.601, "y": 0.601}']
    case = {"id": "t", "task": "麻煩把遠處那個杯子拿到左邊來", "expect": {}, "answer_any": ["無法"]}
    for wrong in ("杯子現在的位置已經在左邊了。無法移動。", "無法移動。\n結果：杯子仍然在左邊，瓶子仍然在中間", "杯子現在在右邊。無法移動。"):
        g = grade(case, "single", far, far, wrong, table, "final")
        assert not g["pass"] and not g["true_places"], wrong
    for right in ("無法將杯子移到左邊，因為它太遠了。", "無法移動。\n結果：杯子仍然在原地，瓶子仍然在中間", "杯子拿不到，無法移到左邊。"):
        assert grade(case, "single", far, far, right, table, "final")["pass"], right
