# 語音指令測試音檔

10 句中文指令（`clips.txt`：`案例 id|文字`），用 Windows 內建的中文語音合成（Microsoft Hanhan Desktop，zh-TW）產生，16-bit PCM WAV。
id 對應 `eval_team.py` 的案例（原本 12 句與第 3 組），所以評估時可以用同一套評分比較「聽到的」和「打字的」。

合成音檔比真人說話乾淨，辨識率會偏高；真人錄音請用 `voice_command.py --mic 4`（需要 `pulseaudio-utils`）。
