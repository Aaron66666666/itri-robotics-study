# SECURITY

這是個人自學專案，全部在模擬裡執行；以下是資料、相依套件和機器人安全的規則。

## 金鑰與資料

- 不需要任何 API 金鑰：語言模型（Ollama）、物體辨識（YOLO）、語音辨識（faster-whisper）都在本機執行，資料不會傳到外部服務。
- repo 裡不放金鑰、密碼、個人資料。`.gitignore` 排除模型權重、影片和資料集。
- 語音指令的錄音只存在本機暫存檔，不上傳。

## 外部下載與授權

| 項目 | 來源 | 備註 |
|---|---|---|
| YOLO26n 權重、COCO128 | Ultralytics | 微調後的權重不放 repo |
| 人物模型 | Gazebo Fuel（OpenRobotics） | Gazebo 啟動時下載 |
| 達明 TM5S 模型 | 官方 tm2_ros2 | 建置時下載，見 `projects/tm5s_gazebo_pick_place/THIRD_PARTY_NOTICES.txt` |
| microduck 上游程式與網格 | pollen-robotics/microduck_rl | 網格為 CC BY-NC-SA，不放 repo |
| faster-whisper small | Hugging Face（Systran） | 獨立 venv（`~/voice_venv`） |
| Llama 3.1 8B | Ollama | 在 Windows 端執行 |

只從官方來源下載；新的相依套件裝在獨立的 venv，不改動系統環境。

## 機器人安全規則（程式保證，不靠語言模型）

- **自走車**：Commander 收不到新的預測（0.5 秒）就停車；Tracker 沒有相機或光達資料（1 秒）就停車；人進入車前通道就停車，停車後要連續 1 秒無風險才恢復；光達版另外在人進入 1 m 內而且會靠近時停車。
- **手臂**：每次移動前必須由 Predictor 判定可行（在 0.80 m 可及範圍內、目標位置沒被占用）；使用者說不能動的物體不會被移動；「先不要動」的指令只回答不動作；取放失敗時放開夾爪、回到待命姿態。
- **回報**：事實檢查會擋下「宣稱移動但沒有成功紀錄」「編造的數字或座標」「說錯物體位置」，改用由訊息板產生的事實報告。

## 已知限制

- 只在模擬中驗證，沒有實機安全認證；搬到實機前需要硬體急停、速度限制和現場風險評估。
- 自走車的光達看不到低於 0.9 m 的物體（桌子、低矮車輛）；相機只看得到前方 ±30°。
- 小型語言模型會誤解指令；安全由上面的程式規則把關，但仍可能做出「安全但不是使用者想要」的動作。

## 回報問題

請在 GitHub repo 開 issue，標題註明「security」。
