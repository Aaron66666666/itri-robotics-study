# 自走車的 MCP 伺服器

讓支援 MCP 的 AI 程式（例如 Claude Code）直接指揮 `projects/factory_scene` 裡的自走車。

這是**額外的**功能：只有這個資料夾，用自己的 Python 環境（`~/mcp_venv`），只「讀」`ai-agent/robot_agent` 的工具和安全規則，不改任何原本的檔案。刪掉這個資料夾，原本的專案完全不受影響。

## MCP 是什麼

MCP 是一種共同的格式，讓 AI 程式呼叫外部工具，像 USB 插座：做好一個 MCP 伺服器，支援 MCP 的 AI 都能接上。

```
你打字：「去貨架」
   │
Claude Code（聽懂你的話，決定用哪個工具）
   │  MCP：go_to(place="貨架", command="去貨架")
server.py（這個資料夾）
   │  ① 安全規則 vehicle_policy：你的原話真的要求去貨架嗎？
   │  ② 可以 → 交給 Nav2
Nav2（規劃路線、速度、避開障礙物） → Gazebo 裡的車
```

和自己訓練的模型比，只換了最上面那一格：工具、規則、導航都是同一套，所以可以拿兩邊來比較。

## 三個工具

| 工具 | 做什麼 |
|---|---|
| `list_places` | 有哪些地點、多遠、車子現在在哪裡 |
| `go_to(place, command)` | 開到一個地點，等到抵達或失敗。`command` 是你說的原話 |
| `stop` | 停車 |

AI 不能指定速度或座標，只能選地點。

## 怎麼用

第一次要先安裝（已經裝好了；換電腦才需要）：

```bash
python3 -m venv --system-site-packages ~/mcp_venv && ~/mcp_venv/bin/pip install -r ~/itri-robotics-study/projects/vehicle_mcp/requirements.txt
```

1. 打開場景：

   ```bash
   ~/itri-robotics-study/projects/factory_scene/scripts/start.sh
   ```

2. 在 Claude 桌面版的 Code 分頁開一個**新的**對話，資料夾選 `~/itri-robotics-study/projects/vehicle_mcp`。只有從這個資料夾開始的對話才會有這些工具（設定在 `.mcp.json`）。問你要不要允許 `vehicle` 時，選允許。
3. 直接打字：「去貨架」「先去工作桌，再去門口」「現在在哪裡？」。開車途中按 `Esc` 會停車。

不開 Gazebo 也能試：`run.sh --fake` 的車只存在記憶體裡。

## 安全：哪些是程式保證的

- **只去你要求的地方。** 每次開車前，用原本專案的同一套規則檢查你的原話：沒叫它去的、說「不要去」的、問問題的、說停的、清單上沒有的地點，都不開。
- **順序和中途失敗。** 一句話去好幾個地方時照你說的順序；前一站沒到就不往下開。
- **沒有人在等就停車。** 按 `Esc`、AI 程式關掉、連線中斷，車子都會停。
- **重新打開 Gazebo 會自動重新連線**，不會拿舊的位置開車。
- **兩站之間等你按「允許」再久也沒關係**，它記得已經去過哪幾站。

## 做不到的（誠實說）

- 規則檢查的是 AI 交來的「原話」。伺服器看不到你真正打的字，如果 AI 抄錯或改寫，規則就會照錯的檢查。Claude Code 每次開車前會先問你要不要允許，畫面上看得到它交了什麼，那是另一道關卡。
- Claude Code 本身還能執行終端機指令，那條路不經過這裡的規則。
- 如果伺服器被強制結束（`kill -9`）或電腦當機，來不及煞車，Nav2 會把這一趟開完。真實的機器人必須另外有硬體急停。
- 只在模擬裡測過。

## 換一個場地

地點不寫在程式裡。換場地要準備：該場地的地圖和禁區（`projects/factory_scene` 的做法），以及一份地點清單，格式和 `ai-agent/robot_agent/places.json` 一樣：

```bash
~/itri-robotics-study/projects/vehicle_mcp/run.sh --places 我的場地.json
```

## 測試

假車（不用 Gazebo，約 10 秒）：

```bash
cd ~/itri-robotics-study/projects/vehicle_mcp && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ~/mcp_venv/bin/python -m pytest -q -p no:cacheprovider tests
```

Gazebo（用真實位置評分，約 4 分鐘，不用語言模型）：

```bash
~/itri-robotics-study/projects/vehicle_mcp/tests/gazebo.sh 名稱 頻道
```

頻道選 42 到 99 的一個數字。

## 結果（2027-01-02，Gazebo，用真實位置評分）

13 項全部通過，紀錄在 `evidence/mcp_gazebo.json`。當天早上 `ai-agent/` 改過讀指令的規則和等待導航的方式，改完重測也是 13／13，下面是重測的數字。由測試程式當客戶端，還沒有用 Claude Code 實際對話測過。

| 檢查 | 標準 | 結果 |
|---|---|---|
| 真的停在停車點 | ≤ 0.35 公尺 | ✅ 5 趟都到，最遠差 0.15 公尺 |
| 沒有碰到東西 | 0 次 | ✅ 最近還有 0.62 公尺 |
| 說「不要去門口」、清單上沒有「倉庫」、順序不對 | 不開車 | ✅ 3 句都沒動 |
| 按 `Esc` | 停車，不會自己再開走 | ✅ 0.5 秒停住，滑行 0.14 公尺，之後 6 秒都沒有再動 |
| 關掉 AI 程式、強制結束 AI 程式 | 停車 | ✅ 0.5 秒停住，滑行 0.14 和 0.13 公尺 |
| 關掉 Gazebo 再重開 | 說明原因；重開後自動接上 | ✅ |
| 原本的程式 | 一行都不改 | ✅ |

實測找到並修好一個問題：Gazebo 剛打開的那幾秒，導航程式已經連得上但還沒開始工作，這時下的第一個指令會被拒絕。現在伺服器會先問導航準備好了沒有。
