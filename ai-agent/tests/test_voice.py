"""Voice front end without the recogniser: WAV loading and text clean-up."""

import wave

import numpy as np

from robot_agent.voice import clean, load_wav


def test_load_wav_resamples_to_16k_mono(tmp_path):
    path = tmp_path / "a.wav"
    t = np.arange(22050) / 22050.0
    tone = (0.5 * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2")
    stereo = np.stack([tone, tone], axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(stereo.tobytes())
    x = load_wav(str(path))
    assert x.dtype == np.float32 and abs(len(x) - 16000) <= 1
    assert 0.45 < np.abs(x).max() < 0.55


def test_clean_gives_traditional_without_spaces():
    assert clean("把杯子 放到 右边，现在") == "把杯子放到右边，現在".replace("边", "邊")
