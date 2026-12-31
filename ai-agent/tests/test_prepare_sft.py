"""Conversations -> training set: the vehicle's replies are checked again with today's rules."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / "train"), str(HERE / "tools")]
import prepare_sft  # noqa: E402

PLACES = [{"id": "shelf", "zh": ["貨架"], "en": ["shelf"], "x": 3.0, "y": 0.0, "yaw": 0.0},
          {"id": "door", "zh": ["門口"], "en": ["door"], "x": -3.0, "y": 0.0, "yaw": 0.0}]


def row(i, answer):
    task = f"麻煩把推車送到貨架那頭第{i}次"
    return {"id": f"t{i}", "task": task, "mode": "vehicle", "category": "cut_short", "tools": [], "answer": answer,
            "case": {"at": "door", "trips": [], "cut_short": {"shelf": "stopped on the way"}, "places": PLACES},
            "messages": [{"role": "system", "content": "the prompt of that day"}, {"role": "user", "content": task},
                         {"role": "assistant", "tool_calls": [{"id": "c", "name": "go_to", "arguments": {"place": "貨架"}}]},
                         {"role": "tool", "tool_call_id": "c", "name": "go_to",
                          "content": '{"success": false, "place": "貨架", "error": "stopped on the way"}'},
                         {"role": "assistant", "content": answer}]}


def test_untrue_vehicle_replies_do_not_reach_the_training_set(tmp_path, monkeypatch):
    # 2026-12-28: six had, because only odd replies were looked for again
    rows = [row(1, "路被擋住，沒有到貨架，車子停在半路上。"), row(2, "路被擋住，沒有到貨架，目前還在原地。"),
            row(3, "沒有到貨架。目前，車輛位於門口。")]
    (tmp_path / "kept.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["prepare_sft.py", "--data", str(tmp_path), "--out", str(tmp_path / "out"), "--mistakes", "mask"])
    prepare_sft.main()
    kept = [json.loads(line)["id"] for f in ("train", "val") for line in open(tmp_path / "out" / f"{f}.jsonl")]
    assert kept == ["t1"]
    assert json.loads((tmp_path / "out/summary.json").read_text())["dropped_by_flag"] == {"vehicle/untrue": 2}


def test_out_of_reach_replies_are_cut_not_dropped(tmp_path, monkeypatch):
    # round 6 dropped them and forgot what to say when an object is out of reach (2026-12-29)
    task = "幫我把杯子拿到右側那一區"
    r = {"id": "far1", "mode": "single", "category": "far", "tools": [], "task": task,
         "case": {"setup": {"cup": [0.61, 0.6], "bottle": [0.45, 0.47]}},
         "messages": [{"role": "user", "content": task},
                      {"role": "assistant", "tool_calls": [{"id": "c", "name": "pick_and_place", "arguments": {"object": "cup", "area": "right"}}]},
                      {"role": "tool", "tool_call_id": "c", "name": "pick_and_place",
                       "content": json.dumps({"error": "cup at (0.610, 0.600) is out of the arm's reach"})},
                      {"role": "assistant", "content": "抱歉，杯子太遠，無法移動。\n\n你可以先看看桌子上的東西：cup, book, pen"}]}
    (tmp_path / "kept.jsonl").write_text(json.dumps(r, ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["prepare_sft.py", "--data", str(tmp_path), "--out", str(tmp_path / "out"), "--mistakes", "mask"])
    prepare_sft.main()
    kept = [json.loads(line) for f in ("train", "val") for line in open(tmp_path / "out" / f"{f}.jsonl")]
    assert [k["messages"][-1]["content"] for k in kept] == ["抱歉，杯子太遠，無法移動。"]
