# itri-robotics-study

ITRI Robotics Self-Study: ROS 2, Gazebo, YOLO, AI Agents and reinforcement learning.

- 進度：[`docs/progress.md`](docs/progress.md)
- 接下來的規劃（全自動工廠，換到任何地方都能用）：[`docs/plan_factory.md`](docs/plan_factory.md)
- 問題與排除紀錄：[`docs/troubleshooting.md`](docs/troubleshooting.md)
- 三代理（Tracker／Predictor／Commander）結果：[`docs/three_agents_results.md`](docs/three_agents_results.md)
- ROS 2 架構筆記：[`docs/ros2-architecture.md`](docs/ros2-architecture.md)
- 專案文件：[`ARCHITECTURE.md`](ARCHITECTURE.md)（整體架構）、[`AGENTS.md`](AGENTS.md)（給 AI 寫程式助手的規則）、[`SECURITY.md`](SECURITY.md)（金鑰、授權、機器人安全規則）、[`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md)（報告、圖表、展示畫面的風格）

## 各階段的程式、測試與原始紀錄

| 階段 | 程式 | 測試／驗收腳本 | 原始紀錄（log、評估結果） |
|---|---|---|---|
| 自走車 + YOLO 自主控制 | [`projects/diff_drive_yolo/ros2_ws/src`](projects/diff_drive_yolo/ros2_ws/src)、[`worlds`](projects/diff_drive_yolo/worlds) | 單元測試：`ros2_ws/src/*/test`；閉環驗收：[`tools/acceptance`](projects/diff_drive_yolo/tools/acceptance) | [`docs/evidence/2026-11-24`](projects/diff_drive_yolo/docs/evidence/2026-11-24)：每個情境的 launch log、odometry CSV、Gazebo 實際位置、參數 |
| 工廠場景：自走車聽中文指令（Gazebo + Nav2） | [`projects/factory_scene`](projects/factory_scene)、[`ai-agent/run_vehicle.py`](ai-agent/run_vehicle.py) | [`scripts/test_places.sh`](projects/factory_scene/scripts/test_places.sh)（開車）、[`test_commands.sh`](projects/factory_scene/scripts/test_commands.sh)（中文指令） | [`docs/evidence`](projects/factory_scene/docs/evidence)：每趟的真實位置與誤差；說明：[`scene_guide.md`](docs/scene_guide.md) |
| 換場地：同一套程式和模型，換一個資料夾就換一個地方（家裡、診所、餐廳、手臂小工廠） | [`projects/any_site`](projects/any_site) | [`tests`](projects/any_site/tests)、`scripts/test_places.sh`（開車）、`scripts/test_commands.sh`（中文指令） | [`docs/evidence`](projects/any_site/docs/evidence)；規劃和標準：[`plan_factory.md`](docs/plan_factory.md) |
| 手臂裝卸貨：一句中文，手臂裝貨、車子送過去、回來再卸下（Gazebo + MoveIt 2 + Nav2） | [`projects/arm_vehicle`](projects/arm_vehicle) | [`tests`](projects/arm_vehicle/tests)、`scripts/rounds.sh`（連續 10 輪）、`scripts/test_orders.sh`（中文指令）、`scripts/test_stop.sh`（喊停） | [`docs/evidence`](projects/arm_vehicle/docs/evidence)；怎麼運作：[`any_place_guide.md`](docs/any_place_guide.md) |
| 額外：自走車的 MCP 伺服器（讓 Claude Code 這類 AI 程式指揮車子） | [`projects/vehicle_mcp`](projects/vehicle_mcp) | [`tests`](projects/vehicle_mcp/tests)（假車）、`tests/gazebo.sh`（Gazebo） | [`evidence`](projects/vehicle_mcp/evidence)；說明：[`README.md`](projects/vehicle_mcp/README.md) |
| UR5e 取放 | [`projects/ur5e_gazebo_pick_place/ros2_ws/src`](projects/ur5e_gazebo_pick_place/ros2_ws/src)（含場景與 URDF） | [`scripts/run_pick_place.sh`](projects/ur5e_gazebo_pick_place/scripts/run_pick_place.sh)、`check_environment.sh`、`cube_pose.sh` | [`docs/evidence_2026-11-24`](projects/ur5e_gazebo_pick_place/docs/evidence_2026-11-24)：每次取放的 log（含修正前失敗的紀錄） |
| 達明 TM5S-900 取放 | [`projects/tm5s_gazebo_pick_place/ros2_ws/src`](projects/tm5s_gazebo_pick_place/ros2_ws/src)（官方模型建置時下載） | [`scripts/demo_pick_place_gui.sh`](projects/tm5s_gazebo_pick_place/scripts/demo_pick_place_gui.sh)、`run_pick_place.sh --stage joints\|ee\|pick` | [`docs/evidence_2026-11-25`](projects/tm5s_gazebo_pick_place/docs/evidence_2026-11-25)：取放 log、末端路徑 CSV、結果圖 |
| 階段 1：AI Agent | [`ai-agent/robot_agent`](ai-agent/robot_agent)、`run_agent.py` | [`ai-agent/tests`](ai-agent/tests)（59 項）、`eval_models.py`、`eval_reviewer.py` | [`ai-agent/eval_results`](ai-agent/eval_results)：模型比較 JSON、真實工具實測紀錄 |
| 階段 2：YOLO 自訂資料訓練 | [`projects/diff_drive_yolo/tools/dataset`](projects/diff_drive_yolo/tools/dataset) | `eval_models.py`、閉環重跑：`tools/acceptance` | [`docs/evidence/2026-11-24/yolo_training`](projects/diff_drive_yolo/docs/evidence/2026-11-24/yolo_training)、[`v3_default`](projects/diff_drive_yolo/docs/evidence/2026-11-24/v3_default)；說明：[`yolo_training.md`](projects/diff_drive_yolo/docs/yolo_training.md) |
| 階段 4：microduck RL | [`projects/microduck_rl_study/scripts`](projects/microduck_rl_study/scripts)（上游程式碼不在本 repo） | `eval_fixed_cmd.py`、`check_onnx.py` | [`docs/eval`](projects/microduck_rl_study/docs/eval)（評估 JSON）、[`docs/raw_logs`](projects/microduck_rl_study/docs/raw_logs)（訓練 log、評估輸出、TensorBoard 數值 CSV，gzip 壓縮） |

不放進 repo 的檔案：模型權重（YOLO `.pt`、microduck `.pt`／`.onnx`）、影片、第三方上游程式碼與授權不允許散布的 3D 模型。取得或重新產生的方法寫在各專案的 README。
