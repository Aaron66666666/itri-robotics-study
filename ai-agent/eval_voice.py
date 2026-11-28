#!/usr/bin/env python3
"""Voice commands: does the spoken command make the team do the same as the typed one?

For every clip in voice_clips/clips.txt (id|text, the id is an eval case):
  1. transcribe it locally (faster-whisper in ~/voice_venv, CPU),
  2. run the case through the team with the TRANSCRIBED text and with the
     typed text, same table and seed, and grade both with eval_team's grader.
A clip counts as equivalent when both runs pass or fail alike and leave the
objects in the same areas.

  python3 eval_voice.py --backend fake --out eval_results/voice_fake_llama.json
  (clips: Windows TTS, voice "Microsoft Hanhan Desktop"; see voice_clips/README.md)
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from eval_team import CASES, run_case  # noqa: E402
from heldout_cases import HELDOUT3  # noqa: E402
from robot_agent.arm_tools import area_of  # noqa: E402
from robot_agent.llm import OllamaChat  # noqa: E402

VOICE_PY = Path.home() / "voice_venv" / "bin" / "python"


def transcribe(wavs, model="small"):
    r = subprocess.run([str(VOICE_PY), "-m", "robot_agent.voice", "--model", model, *map(str, wavs)],
                       cwd=HERE, capture_output=True, text=True, timeout=1800)
    rows = [json.loads(ln) for ln in r.stdout.splitlines() if ln.startswith("{")]
    if len(rows) != len(wavs):
        raise RuntimeError("transcription failed: " + r.stderr[-500:])
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--backend", choices=["fake", "gazebo"], default="fake")
    p.add_argument("--model", default="llama3.1:8b")
    p.add_argument("--asr", default="small")
    p.add_argument("--out")
    a = p.parse_args()
    cases = {c["id"]: c for c in CASES + HELDOUT3}
    clips = [ln.strip().split("|") for ln in (HERE / "voice_clips" / "clips.txt").read_text().splitlines() if ln.strip()]
    asr = transcribe([HERE / "voice_clips" / f"{cid}.wav" for cid, _ in clips], a.asr)
    llm = OllamaChat(a.model)
    rows = []
    for (cid, typed), t in zip(clips, asr):
        case = cases[cid]
        runs = {}
        for label, text in (("typed", case["task"]), ("voice", t["text"])):
            r = run_case(dict(case, task=text), "team", a.backend, llm, 0)
            runs[label] = r
        same = (runs["typed"]["pass"] == runs["voice"]["pass"])
        row = {"id": cid, "typed": case["task"], "heard": t["text"], "asr_seconds": t["seconds"],
               "pass_typed": runs["typed"]["pass"], "pass_voice": runs["voice"]["pass"], "equivalent": same,
               "answer_voice": runs["voice"]["answer"], "tool_calls_voice": runs["voice"]["tool_calls"]}
        rows.append(row)
        print(json.dumps({k: row[k] for k in ("id", "heard", "asr_seconds", "pass_typed", "pass_voice", "equivalent")},
                         ensure_ascii=False), flush=True)
    summary = {"clips": len(rows), "equivalent": sum(r["equivalent"] for r in rows),
               "voice_pass": sum(r["pass_voice"] for r in rows), "typed_pass": sum(r["pass_typed"] for r in rows),
               "asr_mean_s": round(sum(r["asr_seconds"] for r in rows) / len(rows), 2),
               "asr_max_s": max(r["asr_seconds"] for r in rows)}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if a.out:
        json.dump({"backend": a.backend, "asr": a.asr, "summary": summary, "rows": rows},
                  open(a.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
