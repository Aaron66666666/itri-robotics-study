# ARCHITECTURE

這個 repo 是 ITRI 機器人自學專案：五個子系統，全部在模擬裡（Gazebo、MuJoCo），所有 AI 都在本機執行（Ollama、YOLO、faster-whisper），不使用付費 API。

| 子系統 | 位置 | 主要技術 |
|---|---|---|
| 自走車：相機 + YOLO + 三代理 + 光達 + Nav2 | `projects/diff_drive_yolo/` | ROS 2 Jazzy、Gazebo Harmonic、Ultralytics YOLO26n、Nav2、slam_toolbox |
| 達明 TM5S-900 取放（視覺、語言） | `projects/tm5s_gazebo_pick_place/` | MoveIt 2、gz_ros2_control、YOLO（桌面 v4） |
| UR5e 取放 | `projects/ur5e_gazebo_pick_place/` | MoveIt 2 |
| AI Agent（單一、三代理、語音） | `ai-agent/` | Ollama（Llama 3.1 8B）、faster-whisper |
| microduck 強化學習 | `projects/microduck_rl_study/` | mjlab（MuJoCo Warp）、rsl_rl PPO（上游程式碼不在本 repo） |

## 1. 自走車（`projects/diff_drive_yolo/`，工作 workspace 為 `~/robot_ws`）

```text
Gazebo 世界（worlds/*.sdf）
 ├─ 前方相機 /vehicle_blue/camera/image ─ ros_gz_image ─> camera_yolo（camera_subscriber.py，yolo_model:=v3|v5|coco）
 │                                                         └─> /yolo/detections（JSON）
 ├─ 360° 光達 /vehicle_blue/scan（光達世界）
 └─ DiffDrive 里程計 /model/vehicle_blue/odometry、TF

相機控制：autonomy_controller（找杯子、置中、接近、停車）──┐
Nav2 控制：AMCL + 規劃 + RPP（vehicle_nav.launch.py）─ cmd_relay ┤
                                                               v
三代理（team_nodes.py，邏輯在 team_logic.py，有單元測試）
  Tracker   相機框 + 光達分群 → 軌跡（固定障礙物地圖：JSON 或 Nav2 地圖）
  Predictor 卡爾曼濾波 → 會不會進入車前通道、距離 → CLEAR / SLOW / STOP
  Commander 依風險縮放或停止速度指令（預測過期就停車）→ /model/vehicle_blue/cmd_vel
```

- Launch：`autonomous_yolo.launch.py`（原控制器）、`autonomous_team.launch.py`（三代理，`lidar:=true`、`static_map:=...`）、`vehicle_nav.launch.py`（`mode:=slam|nav`、`team:=true`）。
- 工具：`tools/acceptance/`（閉環驗收）、`tools/team/`（行人場景、隨機路線、地圖、Nav2 測試、分析）、`tools/dataset/`（Gazebo 自動標註、YOLO 訓練）。
- 座標：DiffDrive 的里程計點是前輪軸。房間世界把它命名為 `vehicle_blue/base_link`，車身中心和光達在它後面 0.705 m；三代理節點的 `odom_reference_x` 參數處理這個偏移。

## 2. TM5S 取放（`projects/tm5s_gazebo_pick_place/`）

```text
vision_world.sdf：TM5S + 夾爪 + 桌子 + 固定桌面相機（+ demo 世界多一台錄影相機）
start_vision.sh ─> MoveIt 2（move_group）+ 控制器 + 相機橋接
detect_objects.py：YOLO v4（桌面視角）→ 射線和物體半高平面相交 → 桌面座標（誤差約 1 cm）
pick_place_demo.py：夾取、附著、搬運、放置、放開；失敗時放開、解除附著、回到待命
```

## 3. AI Agent（`ai-agent/`）

```text
使用者指令（打字，或 voice_command.py：麥克風 → faster-whisper → 正體中文）
 └─> 單一 Agent：run_agent（loop.py）+ 工具（arm_tools.py：list_objects、pick_and_place）+ 程式規則 arm_policy
 └─> 三代理（team/）：
       Tracker（table_agents.py）  相機觀察、軌跡、版本號
       Predictor（table_agents.py）可不可行、被誰擋住、建議清空到哪、成功率
       Commander（commander.py，Llama）決策；程式規則：解析（resolve_request：交換、用位置指物體）、
                 安全規則、Supervisor 交回未完成的要求、事實檢查（移動、數字、位置）、正體轉換
       訊息板（blackboard.py）記錄每一則訊息
 後端：FakeArm（假桌面，快）或 GazeboArm（真的相機 + 夾取）
```

評估：`eval_team.py`（原本 12 句、第 1–3 組沒看過的指令）、`eval_arm_agent.py`、`eval_voice.py`；結果在 `eval_results/`。

## 4. microduck（`projects/microduck_rl_study/`）

上游 `~/rl/microduck_rl`（不在本 repo，機器人網格為 CC BY-NC-SA）。本 repo 只有包裝腳本：訓練（`train_tracking_v3.py`、`train_cadence_f.py`、`train_symmetric_f2.py`）、評估（`eval_fixed_cmd.py`、`probe_cmd_grid.py`、`gait_analysis.py`）、指令校正表（`cmd_remap.py`），以及評估結果和訓練紀錄（`docs/`）。

## 5. 文件與證據

- `docs/progress.md`（進度）、`docs/three_agents_results.md`（三代理與後續所有實驗的結果）、`docs/troubleshooting.md`（問題與排除）、`docs/plan_*.md`（每次的規劃與成功標準）。
- 每個實驗的原始紀錄在對應專案的 `docs/evidence*/`（log、真實位置 CSV、指標 JSON）。
