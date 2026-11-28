#!/usr/bin/env python3
"""Speak a command to the TM5S team.

  python3 voice_command.py --mic 4                # record 4 s from the microphone (WSLg)
  python3 voice_command.py --wav voice_clips/cup_right.wav
  python3 voice_command.py --mic 4 --asr-only     # microphone test: only show the text
  --backend gazebo (default; start_vision.sh first) | fake

The recording uses parecord (sudo apt install pulseaudio-utils) through the
WSLg PulseAudio server; recognition runs locally on the CPU (~/voice_venv,
faster-whisper); the recognised text goes to the Tracker / Predictor /
Commander team exactly like a typed command, with the same live messages as
demo_team.py.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from demo_team import TM5S, watch  # noqa: E402
from eval_voice import transcribe  # noqa: E402
from robot_agent.arm_tools import FakeArm, GazeboArm  # noqa: E402
from robot_agent.llm import OllamaChat  # noqa: E402
from robot_agent.team.commander import TableTeam  # noqa: E402


def record(seconds: float) -> str:
    if not shutil.which("parecord"):
        sys.exit("parecord not found: sudo apt install pulseaudio-utils")
    path = tempfile.mktemp(suffix=".wav")
    print(f"錄音 {seconds:.0f} 秒，請說話……", flush=True)
    subprocess.run(["timeout", "-s", "INT", str(seconds), "parecord", "--channels=1", "--rate=16000",
                    "--format=s16le", "--file-format=wav", path])
    return path


def main():
    p = argparse.ArgumentParser()
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--mic", type=float, metavar="SECONDS")
    src.add_argument("--wav")
    p.add_argument("--backend", choices=["fake", "gazebo"], default="gazebo")
    p.add_argument("--model", default="llama3.1:8b")
    p.add_argument("--asr-only", action="store_true", help="only show what was heard (microphone test)")
    a = p.parse_args()
    wav = record(a.mic) if a.mic else a.wav
    t0 = time.time()
    heard = transcribe([wav])[0]
    print(f"聽到：{heard['text']}（辨識 {heard['seconds']} 秒，含載入 {time.time() - t0:.1f} 秒）", flush=True)
    if not heard["text"]:
        sys.exit("沒有聽到指令")
    if a.asr_only:
        return
    if a.backend == "fake":
        backend = FakeArm({"cup": (0.50, 0.55), "bottle": (0.32, 0.36)}, seed=1)
    else:
        sys.path.insert(0, str(TM5S))
        backend = GazeboArm()
    team = TableTeam(backend, heard["text"])
    stop = threading.Event()
    th = threading.Thread(target=watch, args=(team.board, stop), daemon=True)
    th.start()
    res = team.run(OllamaChat(a.model))
    stop.set()
    th.join()
    print("\n回報：" + (res.final_text or ""), flush=True)


if __name__ == "__main__":
    main()
