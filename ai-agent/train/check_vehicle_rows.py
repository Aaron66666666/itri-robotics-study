"""Before a training starts by itself: is the vehicle's part of the training set what it should be?
Prints the counts and ends with an error if not (used by the unattended start of round 8, 2026-12-31).

  python3 train/check_vehicle_rows.py ~/agent_train_data/sft_7b_r8 [--several 1200] [--single 2500]
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE)]
from robot_agent.vehicle_tools import VEHICLE_SYSTEM_PROMPT  # noqa: E402
from vehicle_cases import FACTORY_A, FACTORY_B, FACTORY_D, FACTORY_E  # noqa: E402

EXAM_ONLY = ("熱處理爐", "鍍膜室", "發貨區", "空桶區", "值班室", "老闆室", "噴漆室", "冰庫")
HINTS = ("依序開到", "一站一站", "哪裡都不要開")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("--several", type=int, default=1200, help="at least this many with several places")
    p.add_argument("--single", type=int, default=2500, help="at least this many others")
    a = p.parse_args()
    exam = {z for f in (FACTORY_A, FACTORY_B, FACTORY_D, FACTORY_E) for q in f for z in q.zh}
    n, wrong, kinds = Counter(), [], Counter()
    for line in open(Path(a.data).expanduser() / "train.jsonl", encoding="utf-8"):
        r = json.loads(line)
        if r["mode"] != "vehicle":
            n["arm"] += 1
            continue
        m = r["messages"]
        text = json.dumps(m[1:], ensure_ascii=False)
        kinds[r["category"]] += 1
        n["several" if r["category"].startswith("two") or r["category"] == "three" else "single"] += 1
        if m[0]["content"] != VEHICLE_SYSTEM_PROMPT:
            wrong.append((r["id"], "not today's prompt"))
        if any(h in text for h in HINTS):
            wrong.append((r["id"], "has the hint in it"))
        if any(w in m[1]["content"] for w in EXAM_ONLY):
            wrong.append((r["id"], "a place of the exam"))
    print(dict(n), "|", dict(kinds.most_common()))
    print("exam names that also occur in training scenes are none of EXAM_ONLY:", not set(EXAM_ONLY) - exam - {"老闆室", "噴漆室", "冰庫"})
    if n["several"] < a.several or n["single"] < a.single:
        wrong.append(("-", f"too few: {dict(n)}"))
    print("wrong:", len(wrong), wrong[:5])
    sys.exit(bool(wrong))


if __name__ == "__main__":
    main()
