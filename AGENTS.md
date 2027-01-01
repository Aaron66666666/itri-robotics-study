# AGENTS.md

給在這個 repo 工作的 AI 寫程式助手（Claude Code、Codex 等）的規則。每一條都來自這個專案實際踩過的問題。

## 溝通與文件

- 和使用者溝通、寫文件都用**繁體中文**（台灣用語）；程式碼註解和 commit 訊息用英文。
- 結果照實寫：沒達標就寫沒達標，附上原因和原始紀錄。修正前後的數字都要留。
- 改了之前寫過的結論，要在原處標註更正（例如 `⚠ 2026-11-28 更正`），不要默默改掉。

## 不能做的事

- 不使用付費 API（Claude API、OpenAI API 等），所有模型都在本機（Ollama、YOLO、faster-whisper）。
- 不 commit 模型權重（`*.pt`、`*.onnx`）、影片、資料集，以及授權不允許散布的檔案（microduck 的機器人網格是 CC BY-NC-SA）。
- 不重新安裝 ROS 2、Gazebo、YOLO 環境；需要 `sudo apt install` 的套件請使用者自己裝。
- 不覆蓋其他工具（例如 Codex）做的修改；有衝突先問。
- 自走車預設 YOLO 是 v3（使用者的決定），要改預設需要使用者同意。
- 不要用 Claude 的輸出當作訓練其他模型的資料（Anthropic 使用條款）。

## 執行環境的陷阱

- **pkill 誤殺自己**：腳本裡的 `pkill -f "pattern"` 會比對所有程序的命令列，包括正在執行這個腳本的 shell。如果你的指令裡出現同樣的字串（例如 `gz sim`、`nav_trial.py`），就會把自己殺掉（exit 144）。規則：pattern 用方括號（`[g]z sim`），停止邏輯放在獨立腳本，而且同一個指令裡不要提到要殺的程序名稱。
- `gz` 指令和 Gazebo 的 Python 模組需要先 `source /opt/ros/jazzy/setup.bash`；背景程序沒有載入環境時，讀 Gazebo 真實位置會默默得到空結果。
- 有計時的模擬（行人場景、閉環驗收）不要和 Ollama、強化學習訓練同時跑：顯示卡只有 8 GB，搶資源會改變相機頻率和結果。
- **WSL 的時鐘會跳**（2027-01-02 量到每 34 秒往前跳 1.9 秒）。算「過了多久」用 `time.monotonic()`，判斷感測器資料新不新用資料自己的時鐘（模擬時間），不要用 `time.time()`。記錄時間以 log 裡的時間戳為準。

## 測試與檢查

- 自走車套件：`cd ~/robot_ws && colcon build --packages-select robot_control`，再 `cd src/robot_control && python3 -m pytest -q test`（含 flake8：每行 ≤ 99 字元、import 排序；pep257：docstring 用單行）。
- AI Agent：`cd ai-agent && python3 -m pytest -q tests`（先 source ROS 2，否則 `test_nav2_vehicle.py` 會略過）。
- 工廠場景：`cd projects/factory_scene && python3 -m pytest -q tests`；改了導航設定或停車點，要再用 `scripts/test_places.sh` 實測。
- 換場地：`cd projects/any_site && python3 -m pytest -q tests`；改了場地的資料，再用 `scripts/test_places.sh <場地> <紀錄名稱>` 實測。
- 手臂裝卸貨：`cd projects/arm_vehicle && source scripts/env.sh && python3 -m pytest -q tests`；改了 `carry.py` 要再跑 `scripts/test_stop.sh` 和 `scripts/rounds.sh`，改了 `carry_tools.py` 要重跑 `scripts/eval_orders.py` 的**全部**題目。
- MCP：`cd projects/vehicle_mcp && ~/mcp_venv/bin/python -m pytest -q tests`。
- 改了行為就要重跑對應的評估，並和改之前比較：
  - 中文指令：`eval_team.py --set dev|heldout|heldout2|heldout3`；新功能要先寫「沒看過」的新指令，在修改前的程式跑一次，再實作。
  - 自走車中文指令：`eval_vehicle.py --set dev heldout new cut`（考題在 `vehicle_cases.py`）。
  - 自走車：`tools/team/run_scenario.sh`（行人場景）、`tools/team/run_nav_trial.sh`（Nav2）、`tools/acceptance/regress_model.sh`（閉環回歸）。
  - microduck：`eval_fixed_cmd.py` 的預設指令已經包含左右兩個方向；有推力時的跌倒次數雜訊很大，比較時用 256 隻以上。
- 每個實驗先寫好成功標準（在 `docs/plan_*.md`），結果寫進 `docs/three_agents_results.md` 或該專案的 README，原始紀錄放 `docs/evidence*/`（log、CSV 用 gzip）。

## 程式結構慣例

- 即時安全邏輯一律是程式（`team_logic.py`、`commander.py` 的 policy 和事實檢查），語言模型只負責理解和決策。
- 自走車工作目錄是 `~/robot_ws`，repo 裡是它的副本：改完要同步到 `projects/diff_drive_yolo/`，並用 `diff -rq` 確認一致。
- 架構說明見 `ARCHITECTURE.md`，安全規則見 `SECURITY.md`，報告與展示畫面的風格見 `DESIGN-SYSTEM.md`。
