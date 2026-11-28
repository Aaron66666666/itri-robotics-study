"""Speech -> Traditional Chinese command text, fully local (faster-whisper).

The recogniser runs in its own venv (~/voice_venv: faster-whisper, CTranslate2)
on the CPU, so it never competes with Gazebo / YOLO / training for the GPU.
It is given the table vocabulary as a prompt, and its output is converted to
Traditional characters with the same table as the team's reporter.
"""

from __future__ import annotations

import re
import time
import wave

import numpy as np

from .zh import to_traditional

# Words the commands use: biases the recogniser towards them (whisper prompt).
VOCAB = "杯子、瓶子、左邊、右邊、中間、靠近機器人、交換位置、放到、移到、桌上有什麼"


class Transcriber:
    def __init__(self, model: str = "small", device: str = "cpu", compute_type: str = "int8"):
        from faster_whisper import WhisperModel   # only in ~/voice_venv
        t0 = time.time()
        self.model = WhisperModel(model, device=device, compute_type=compute_type)
        self.load_seconds = round(time.time() - t0, 1)

    def __call__(self, wav_path: str) -> tuple[str, float]:
        """-> (Traditional Chinese text, seconds spent transcribing)."""
        t0 = time.time()
        segments, _ = self.model.transcribe(load_wav(wav_path), language="zh", beam_size=5,
                                            initial_prompt=VOCAB, vad_filter=True)
        text = "".join(s.text for s in segments).strip()
        return clean(text), round(time.time() - t0, 2)


def load_wav(path: str, rate: int = 16000) -> np.ndarray:
    """16-bit PCM WAV -> mono float32 at 16 kHz (no PyAV: its 1.2 / 16.x API
    mismatch broke faster-whisper's own decoder, 2026-11-28)."""
    with wave.open(path, "rb") as w:
        sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"{path}: expected 16-bit PCM, got {8 * width}-bit")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != rate:
        n = int(round(len(x) * rate / sr))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def clean(text: str) -> str:
    """Traditional characters, no spaces between Chinese characters."""
    text = to_traditional(text)
    return re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", text).strip()


def main():
    """python -m robot_agent.voice [--model small] A.wav [B.wav ...]  (in ~/voice_venv)
    Prints one JSON line per file: {"wav", "text", "seconds"}."""
    import argparse
    import json
    p = argparse.ArgumentParser()
    p.add_argument("wavs", nargs="+")
    p.add_argument("--model", default="small")
    a = p.parse_args()
    tr = Transcriber(a.model)
    for w in a.wavs:
        text, sec = tr(w)
        print(json.dumps({"wav": w, "text": text, "seconds": sec}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
