# 換場地：同一個模型、同一套程式，只換資料

同一台會聽中文的自走車，換到一個新地方只要準備一個資料夾，不改程式，也不重新訓練模型。完整規劃和成功標準在 [docs/plan_factory.md](../../docs/plan_factory.md) 的階段 C。

## 結果（2027-01-02）

### 第一個場地：家裡

![家裡的地圖和實際開過的路線](docs/pictures/home.png)

| 項目 | 標準 | 結果 | |
|---|---|---|---|
| 地圖：牆和家具的位置 | 誤差 ≤ 10 公分 | 平均 1.0 公分，最差 9.1 公分 | ✅ |
| 光達看不到又會撞到的東西 | 100 % 有標禁止區 | 100 % | ✅ |
| 開車：6 個地點各 2 次，共 78 公尺 | 全部到達，0 碰撞，≤ 25 公分、≤ 15° | 12／12，0 碰撞，最差 9.9 公分、8.0° | ✅ |
| 聽指令：24 句沒看過的居家指令，各 3 次 | 使用者看到的 ≥ 65／72 | **第一次 57／72**，修好規則後 69／72 | ❌ → ✅ |
| 聽指令，在 Gazebo 裡真的開：單站 12 句 | ≥ 11，0 碰撞 | 12／12，0 碰撞 | ✅ |
| 聽指令，在 Gazebo 裡真的開：兩站 6 句 | ≥ 5，0 碰撞 | 6／6，0 碰撞 | ✅ |
| 前一站沒到或喊停後還繼續開 | 0 次 | 0 次 | ✅ |

**第一次為什麼沒過。** 語言模型沒有問題，是讀指令的安全規則不夠廣。錯的 5 句裡有 4 句，模型都選對了地點，卻被規則擋下或放錯：

| 說法 | 模型 | 規則（修之前） |
|---|---|---|
| 我在沙發這邊，過來一下 | 選對客廳 | 看不懂「過來」，擋掉 |
| 不是書房，是臥室啦 | 選對臥室 | 以為是問句，擋掉 |
| 客廳、廚房都繞一圈，最後回充電座 | 選對客廳 | 看不懂「繞」，擋掉 |
| 開到浴室門口 | 照著說 | 把「浴室門口」當成「門口」，**開到玄關去了** |
| 沒你的事了，回去充電吧 | 只停車，沒有去充電 | — |

規則在 `ai-agent/robot_agent/vehicle_tools.py`，所有場地共用，所以「一行都不改原本的程式」這一條**在語言的部分沒有做到**。補了約 30 種說法，7,889 句舊指令的讀法一句都沒有變。修的時候還發現「去大門口」會讓原本的程式當掉，一起修好了。

69／72 是同一批題目重考，只能證明修好了，不能證明新的說法也聽得懂。沒看過的成績看下面的場地。

## 試試看

第一個終端機，打開家裡（出現 Gazebo 視窗後等約 10 秒）：

```bash
~/itri-robotics-study/projects/any_site/scripts/start.sh home
```

第二個終端機，用中文指揮（要先開著 Ollama）：

```bash
~/itri-robotics-study/projects/any_site/scripts/talk.sh home
```

打「去廚房」、「咖啡放好了，送到書房」、「去臥室之前先去玄關」試試看。開車途中打「停」會馬上煞車，打 `q` 離開。

## 一個場地有哪些資料

| 檔案 | 內容 | 真的場地怎麼來 |
|---|---|---|
| `sites/名字/places.json` | 地點的名字（中文、英文、別名）和停車點 | 在地圖上量，或把車開過去記下位置 |
| `sites/名字/site.yaml` | 光達看不到但會撞到的東西，例如茶几的桌面、台階 | 人在地圖上標 |
| `sites/名字/maps/map.pgm` | 牆和家具 | 車子開一圈，用 SLAM 畫出來 |
| `sites/名字/maps/keepout.pgm` | 禁止區 | 由 `site.yaml` 產生 |
| `robots/名字/robot.yaml` | 車子的大小、光達位置，以及和大車不同的導航設定 | 量車子 |
| `sites/名字/building.yaml`、`world.sdf` | 模擬用的房子 | **真的場地沒有**。只給 Gazebo 和測試對答案用，開車的程式不會讀 |

## 換到新地方的步驟

1. 建資料夾 `sites/新名字/`，寫 `site.yaml`：選哪一台車，第一次開車怎麼走。
2. 建地圖：`scripts/build_map.sh 新名字`
3. 看圖標禁止區和停車點：`python3 scripts/draw_site.py 新名字 圖.png` 會畫出有公尺格線的地圖。
4. 重新產生禁止區並檢查：`python3 scripts/make_maps.py 新名字`。它會算每個停車點四周夠不夠寬、路上最窄的地方過不過得去。
5. 開車：`scripts/start.sh 新名字` 和 `scripts/talk.sh 新名字`。

## 程式

| 檔案 | 做什麼 |
|---|---|
| `launch/site.launch.py` | 一次啟動 Gazebo、橋接、導航或建圖，所有場地共用 |
| `scripts/site_data.py` | 讀場地和車子的資料，把導航設定合起來 |
| `scripts/build_map.sh` | 建地圖：`drive_for_map.py` 照 `site.yaml` 的路線開一圈，`make_maps.py` 整理 |
| `scripts/check_site.py` | 開車之前只用資料檢查：停得下嗎、過得去嗎 |
| `scripts/start.sh`、`talk.sh` | 打開場地、用中文指揮 |
| `scripts/test_places.sh` | 實測：每個地點去兩次，和 Gazebo 的真實位置比較 |
| `scripts/eval_commands.py` | 考中文指令，車子只存在記憶體裡，不用開 Gazebo |
| `scripts/test_commands.sh` | 考中文指令，車子在 Gazebo 裡真的開 |
| `scripts/draw_site.py` | 畫地圖 |
| `scripts/make_world.py` | 由 `building.yaml` 產生模擬場景 |
| `tests/` | 檢查資料互相一致，並拿模擬場景對答案：禁止區有沒有漏標、地圖準不準 |

導航設定以 `projects/factory_scene/config/nav2_factory.yaml` 為底，`robot.yaml` 只寫不一樣的地方。語言的部分完全是 `ai-agent/` 原本的程式。

測試：

```bash
cd ~/itri-robotics-study/projects/any_site && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q -p no:cacheprovider tests
```
