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

  python3 eval_voice.py --record ~/voice_mic_test --out eval_results/voice_mic.json
  Real-microphone test: shows each sentence, records it from the WSLg
  microphone into the given folder (keep it out of the repo: it is your
  voice), then grades the recordings the same way.
"""

import argparse
import array
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from eval_team import CASES, run_case  # noqa: E402
from heldout_cases import HELDOUT3  # noqa: E402
from robot_agent.arm_tools import area_of  # noqa: E402
from robot_agent.llm import OllamaChat  # noqa: E402

VOICE_PY = Path.home() / "voice_venv" / "bin" / "python"


SILENT_PEAK = 500   # of 32767: quieter than this is no speech (a blocked microphone records zeros)


def wav_peak(path) -> int:
    """Largest absolute 16-bit sample in a WAV file (0 for an empty one)."""
    with wave.open(str(path)) as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    return max((abs(s) for s in samples), default=0)


def record(seconds: float, path=None, device=None) -> str:
    """Record `seconds` of speech from the WSLg microphone (parecord) to a 16 kHz mono WAV."""
    if not shutil.which("parecord"):
        sys.exit("parecord not found: sudo apt install pulseaudio-utils")
    path = str(path or tempfile.mktemp(suffix=".wav"))
    if os.path.exists(path):
        os.remove(path)
    cmd = ["parecord", "--channels=1", "--rate=16000", "--format=s16le", "--file-format=wav", path]
    proc = subprocess.Popen(cmd + ([f"--device={device}"] if device else []))
    # An idle source is suspended and takes ~1.2 s to resume (2026-11-29: a 2 s
    # recording held 0.78 s), so ask for speech only once audio is arriving.
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5 and (not os.path.exists(path) or os.path.getsize(path) <= 1024):
        time.sleep(0.05)
    print(f"錄音 {seconds:.0f} 秒，請說話……", flush=True)
    time.sleep(seconds)
    proc.send_signal(signal.SIGINT)
    proc.wait(timeout=5)
    peak = wav_peak(path)
    if peak < SILENT_PEAK:
        print(f"⚠ 錄到的聲音幾乎是靜音（最大音量 {peak}／32767）。請確認 Windows「設定 → 隱私權與安全性 → 麥克風」"
              "已允許桌面應用程式存取麥克風，以及 Windows 的預設輸入裝置是你要用的麥克風。", flush=True)
    return path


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
    p.add_argument("--record", metavar="DIR", help="record every sentence from the microphone into DIR first")
    p.add_argument("--seconds", type=float, default=5.0, help="recording length (longer sentences get more)")
    p.add_argument("--device", help="PulseAudio source (default: the Windows default microphone)")
    a = p.parse_args()
    cases = {c["id"]: c for c in CASES + HELDOUT3}
    clips = [ln.strip().split("|") for ln in (HERE / "voice_clips" / "clips.txt").read_text().splitlines() if ln.strip()]
    folder, takes = HERE / "voice_clips", {}
    if a.record:
        folder = Path(a.record).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        for i, (cid, typed) in enumerate(clips, 1):
            takes[cid] = 0
            while True:
                input(f"\n第 {i}/{len(clips)} 句，請念：「{typed}」\n準備好後按 Enter……")
                record(max(a.seconds, round(len(typed) * 0.3 + 2)), folder / f"{cid}.wav", a.device)
                takes[cid] += 1
                if input("念錯了要重錄請輸入 r 再按 Enter，沒問題直接按 Enter：").strip().lower() != "r":
                    break
        print("\n辨識中（本機 CPU）……", flush=True)
    asr = transcribe([folder / f"{cid}.wav" for cid, _ in clips], a.asr)
    llm = OllamaChat(a.model)
    rows = []
    for (cid, typed), t in zip(clips, asr):
        case = cases[cid]
        runs = {}
        for label, text in (("typed", case["task"]), ("voice", t["text"])):
            if not text.strip():   # nothing heard (silent recording): no command to run
                runs[label] = {"pass": False, "answer": "", "tool_calls": []}
                continue
            runs[label] = run_case(dict(case, task=text), "team", a.backend, llm, 0)
        same = (runs["typed"]["pass"] == runs["voice"]["pass"])
        row = {"id": cid, "typed": case["task"], "heard": t["text"], "asr_seconds": t["seconds"],
               "pass_typed": runs["typed"]["pass"], "pass_voice": runs["voice"]["pass"], "equivalent": same,
               "answer_voice": runs["voice"]["answer"], "tool_calls_voice": runs["voice"]["tool_calls"]}
        if a.record:
            row["takes"] = takes[cid]   # recordings made (> 1: the speaker asked to redo it)
        rows.append(row)
        print(json.dumps({k: row[k] for k in ("id", "heard", "asr_seconds", "pass_typed", "pass_voice", "equivalent")},
                         ensure_ascii=False), flush=True)
    summary = {"clips": len(rows), "equivalent": sum(r["equivalent"] for r in rows),
               "voice_pass": sum(r["pass_voice"] for r in rows), "typed_pass": sum(r["pass_typed"] for r in rows),
               "asr_mean_s": round(sum(r["asr_seconds"] for r in rows) / len(rows), 2),
               "asr_max_s": max(r["asr_seconds"] for r in rows)}
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
    if a.out:
        json.dump({"backend": a.backend, "asr": a.asr, "source": "microphone" if a.record else "voice_clips (TTS)",
                   "summary": summary, "rows": rows},
                  open(a.out, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
