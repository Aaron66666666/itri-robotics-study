# 語音指令測試音檔

10 句中文指令（`clips.txt`：`案例 id|文字`），用 Windows 內建的中文語音合成（Microsoft Hanhan Desktop，zh-TW）產生，16-bit PCM WAV。
id 對應 `eval_team.py` 的案例（原本 12 句與第 3 組），所以評估時可以用同一套評分比較「聽到的」和「打字的」。

合成音檔比真人說話乾淨，辨識率會偏高。真人麥克風測試：`python3 eval_voice.py --record ~/voice_mic_test --out eval_results/voice_mic.json`，逐句顯示要念的句子並錄音（念錯可以重錄，次數會記在結果裡），再用同一套評分比較。錄音檔是使用者本人的聲音，放在 repo 外，不 commit；結果只存辨識出的文字。只測一句：`voice_command.py --mic 4 --asr-only`（4 是錄音秒數）。都需要 `pulseaudio-utils`。
