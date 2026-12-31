# 工廠場景：用中文指揮自走車

一間 16 × 12 m 的 Gazebo 工廠，有工作桌、貨架、門口、充電站。自走車用 SLAM 建好的地圖和 Nav2 導航，聽中文指令開到指定地點。

**想看懂它怎麼運作，讀 [docs/scene_guide.md](../../docs/scene_guide.md)。** 這一頁只寫怎麼用。

## 執行

第一個終端機，打開工廠和導航（等 Gazebo 視窗出現後約 10 秒）：

```bash
~/itri-robotics-study/projects/factory_scene/scripts/start.sh
```

第二個終端機，用中文指揮（要先開著 Ollama）：

```bash
~/itri-robotics-study/projects/factory_scene/scripts/talk.sh
```

打「去貨架」、「離門口多遠？」、「不要去充電站」試試看。開車途中打「停」會馬上煞車，打 `q` 離開。關掉 Gazebo 視窗就會全部結束。

不開模擬器，只看指令怎麼被理解（車子只存在記憶體裡）：

```bash
~/itri-robotics-study/projects/factory_scene/scripts/talk.sh --backend fake --details "去貨架"
```

## 檔案

| 檔案 | 內容 |
|---|---|
| `worlds/factory.sdf` | 完整場景：地板、桌子、牆（使用者設計）、貨架、充電站、停車格、自走車 |
| `worlds/factory_step2.sdf` | 使用者自己寫的版本，原封不動保留 |
| `maps/factory.pgm`、`.yaml` | SLAM 畫的地圖 |
| `maps/keepout.pgm`、`.yaml` | 禁區：光達看不到的桌子、充電站，以及門口那條線 |
| `config/nav2_factory.yaml` | 導航的設定，每一段是一個程式 |
| `config/slam_factory.yaml` | 建地圖的設定 |
| `config/factory.rviz` | 地圖畫面（`start.sh rviz:=true`） |
| `launch/factory.launch.py` | 一次啟動 Gazebo、橋接、導航或建圖 |
| `scripts/start.sh`、`talk.sh` | 上面兩個指令 |
| `scripts/build_map.sh` | 重新建地圖，約 2 分鐘（`drive_for_map.py` 開一圈，`finish_map.py` 整理並檢查） |
| `scripts/make_keepout.py` | 從場景檔自動產生禁區地圖 |
| `scripts/test_places.sh` | 實測：開到各個地點，和 Gazebo 的真實位置比較，結果在 `docs/evidence/` |
| `scripts/test_commands.sh` | 實測：12 句中文指令，用程式評分；加 `--two` 是 6 句「一句話去兩個地方」 |
| `scripts/summarize.py` | 把 `docs/evidence/` 的開車結果整理成表格 |
| `scripts/draw_map.py` | 把地圖、禁區、停車點和實測路線畫成一張圖 |
| `tests/` | 檢查場景、地圖、停車點互相一致 |

語言的部分在 `ai-agent/`：`run_vehicle.py`（主程式）、`robot_agent/vehicle_tools.py`（工具和安全規則）、`robot_agent/vehicle_report.py`（回答給使用者看之前的事實檢查）、`robot_agent/nav2_vehicle.py`（接到 Nav2）、`robot_agent/places.json`（地點和停車點）。

## 改了場景之後

1. 移動或新增物體後，重新建圖：`scripts/build_map.sh`
2. 重新產生禁區：`python3 scripts/make_keepout.py`
3. 停車點改 `ai-agent/robot_agent/places.json`
4. 檢查：

```bash
cd ~/itri-robotics-study/projects/factory_scene && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tests
```

需要的套件（已經裝好）：ROS 2 Jazzy、Gazebo Harmonic、Nav2、slam_toolbox、`ros_gz`，以及 `~/robot_ws` 裡的 `robot_control`（用到其中的 `cmd_relay`）。
