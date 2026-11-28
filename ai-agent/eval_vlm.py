#!/usr/bin/env python3
"""Can a local vision-language model read the table camera? (multimodal, item 9)

  python3 eval_vlm.py FRAMES_DIR [--model qwen2.5vl:3b] [--prompt 1|2] [--out result.json]
FRAMES_DIR comes from projects/tm5s_gazebo_pick_place/scripts/vlm_dataset.py
(table-camera PNGs + labels.json). Each image gets five questions with a fixed
set of allowed answers; an answer counts when it contains the right option
and no other option.

--prompt 1: the whole image for every question (the first, pre-written test).
--prompt 2: count only what stands on the brown table top; ask which object
            is nearer the left edge instead of "left or right of"; for the
            handle question show the model only the cup, cut out with the YOLO
            box and enlarged 4x (needs 'boxes' in labels.json).
"""

import argparse
import base64
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from robot_agent.llm import find_ollama  # noqa: E402
from robot_agent.zh import to_traditional  # noqa: E402

QUESTIONS = [
    ("count", "桌上有幾個物體（不算機器手臂）？只回答一個阿拉伯數字。", ["1", "2", "3", "4"]),
    ("cap_color", "瓶子的蓋子是什麼顏色？只從「紅、綠、藍、白、黑」選一個字回答。", ["紅", "綠", "藍", "白", "黑"]),
    ("body_color", "瓶子的瓶身主要是什麼顏色？只從「紅、綠、藍、白、黑」選一個字回答。", ["紅", "綠", "藍", "白", "黑"]),
    ("cup_side", "從畫面上看，白色杯子在瓶子的左邊還是右邊？只回答「左邊」或「右邊」。", ["左邊", "右邊"]),
    ("handle", "白色杯子的把手朝向哪裡？只從「朝向相機、背對相機、畫面左邊、畫面右邊」選一個回答。",
     ["朝向相機", "背對相機", "畫面左邊", "畫面右邊"]),
]


QUESTIONS_2 = dict((k, (q, o)) for k, q, o in QUESTIONS)
QUESTIONS_2["count"] = ("這是機器手臂旁邊的桌子。棕色桌面上放了幾個物體？機器手臂、夾爪和底座不算。只回答一個阿拉伯數字。",
                        ["1", "2", "3", "4"])
# asking which object is further left works better than "is the cup left or right of the bottle"
QUESTIONS_2["cup_side"] = ("畫面中有一個白色杯子和一個綠色瓶子。哪一個比較靠近畫面的左邊緣？只回答「杯子」或「瓶子」。",
                           ["杯子", "瓶子"])
TRUTH_2 = {"cup_side": {"左邊": "杯子", "右邊": "瓶子"}}
QUESTIONS_2["handle"] = ("這張圖是一個白色馬克杯的特寫。把手在杯身的哪一邊？"
                         "把手伸出在杯身左側回答「畫面左邊」，伸出在右側回答「畫面右邊」，"
                         "在杯身正前方中間回答「朝向相機」，完全看不到把手回答「背對相機」。只回答這四個詞之一。",
                         ["朝向相機", "背對相機", "畫面左邊", "畫面右邊"])


def cup_crop_png(path, box, scale=4, margin=0.25):
    """Cut the cup out of the frame with its YOLO box, enlarge it and encode it as PNG."""
    import cv2
    img = cv2.imread(str(path))
    x1, y1, x2, y2 = box
    mx, my = margin * (x2 - x1), margin * (y2 - y1)
    x1, y1 = int(max(x1 - mx, 0)), int(max(y1 - my, 0))
    x2, y2 = int(min(x2 + mx, img.shape[1])), int(min(y2 + my, img.shape[0]))
    crop = cv2.resize(img[y1:y2, x1:x2], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.imencode(".png", crop)[1].tobytes()


def ask(url, model, image_b64, question):
    body = {"model": model, "stream": False, "options": {"temperature": 0, "num_predict": 20},
            "messages": [{"role": "user", "content": question, "images": [image_b64]}]}
    req = urllib.request.Request(url + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return to_traditional(json.loads(r.read())["message"]["content"].strip())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("frames")
    p.add_argument("--model", default="qwen2.5vl:3b")
    p.add_argument("--prompt", type=int, default=1, choices=(1, 2))
    p.add_argument("--out")
    a = p.parse_args()
    url = find_ollama()
    labels = json.loads((Path(a.frames) / "labels.json").read_text())
    rows, correct = [], {k: 0 for k, _, _ in QUESTIONS}
    t0 = time.time()
    for lab in labels:
        img = base64.b64encode((Path(a.frames) / lab["image"]).read_bytes()).decode()
        row = {"image": lab["image"]}
        for key, question, options in QUESTIONS:
            image = img
            if a.prompt == 2:
                question, options = QUESTIONS_2[key]
                if key == "handle":
                    png = cup_crop_png(Path(a.frames) / lab["image"], lab["boxes"]["cup"])
                    image = base64.b64encode(png).decode()
            ans = ask(url, a.model, image, question)
            truth = str(lab[key])
            if a.prompt == 2:
                truth = TRUTH_2.get(key, {}).get(truth, truth)
            hits = [o for o in options if o in ans]
            ok = hits == [truth]
            correct[key] += ok
            row[key] = {"answer": ans, "truth": truth, "ok": ok}
        rows.append(row)
        print(json.dumps({k: (v["answer"], v["ok"]) for k, v in row.items() if k != "image"}, ensure_ascii=False),
              flush=True)
    n = len(labels)
    summary = {"model": a.model, "prompt": a.prompt, "images": n,
               "per_question": {k: f"{v}/{n}" for k, v in correct.items()},
               "overall": f"{sum(correct.values())}/{n * len(QUESTIONS)}",
               "seconds_per_answer": round((time.time() - t0) / (n * len(QUESTIONS)), 2)}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if a.out:
        json.dump({"summary": summary, "rows": rows}, open(a.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
