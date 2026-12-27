# 從零建工廠場景（使用者自己寫，Claude 解釋和檢查）

場景規格在 [plan_vehicle.md](plan_vehicle.md)。這份文件一次只寫一步，做完一步才加下一步。

| 步驟 | 內容 | 狀態 |
|---|---|---|
| 1 | 地板、燈光、一張桌子 | 完成（2026-12-27） |
| 2 | 四面牆和門口 | 完成（2026-12-27，使用者自己的設計） |
| 3 | 貨架、充電站 | |
| 4 | 放進自走車，確認光達看得到什麼 | |
| 5 | 建地圖、試導航，量四個停車點的座標 | |

## 第 1 步：地板、燈光、一張桌子

檔案由你建立：`projects/factory_scene/worlds/factory.sdf`

### 要先懂的四件事

1. **SDF 是一層包一層的文字檔**：世界（`world`）裡有模型（`model`），模型裡有零件（`link`），零件裡有形狀。
2. **每個形狀要寫兩次**：`visual` 是看得到的樣子，`collision` 是撞得到的範圍。只寫 `visual`，車子會直接穿過去；只寫 `collision`，會撞到看不見的東西。
3. **`pose` 是六個數字**：`x y z 滾轉 俯仰 偏航`，單位是公尺和弧度。x、y 是地面上的位置，z 是高度。
4. **方塊的 `pose` 是它的中心點，不是底部。** 高 0.70 m 的桌腳要站在地上，中心就在 z = 0.35。

`<static>true</static>` 表示固定不動，不會倒，也不會被撞開。地板和桌子都用它。

### 先打這一段

這裡有地板、燈光和桌面，**桌腳留給你寫**。建議自己打，不要複製，打的時候想一下每一行在做什麼。

```xml
<?xml version="1.0"?>
<sdf version="1.10">
  <world name="factory">

    <light name="sun" type="directional">
      <cast_shadows>true</cast_shadows>
      <pose>0 0 10 0 0 0</pose>
      <diffuse>0.9 0.9 0.9 1</diffuse>
      <direction>-0.5 0.2 -0.9</direction>
    </light>

    <model name="floor">
      <static>true</static>
      <link name="link">
        <collision name="collision">
          <geometry><plane><normal>0 0 1</normal><size>16 12</size></plane></geometry>
        </collision>
        <visual name="visual">
          <geometry><plane><normal>0 0 1</normal><size>16 12</size></plane></geometry>
          <material>
            <ambient>0.6 0.6 0.6 1</ambient>
            <diffuse>0.6 0.6 0.6 1</diffuse>
          </material>
        </visual>
      </link>
    </model>

    <model name="workbench">
      <static>true</static>
      <pose>5 4 0 0 0 0</pose>
      <link name="link">
        <collision name="top_collision">
          <pose>0 0 0.725 0 0 0</pose>
          <geometry><box><size>1.6 0.8 0.05</size></box></geometry>
        </collision>
        <visual name="top_visual">
          <pose>0 0 0.725 0 0 0</pose>
          <geometry><box><size>1.6 0.8 0.05</size></box></geometry>
          <material>
            <ambient>0.55 0.35 0.2 1</ambient>
            <diffuse>0.55 0.35 0.2 1</diffuse>
          </material>
        </visual>

        <!-- 桌腳寫在這裡 -->

      </link>
    </model>

  </world>
</sdf>
```

地板是 16 × 12 m，中心在 (0, 0)，所以 x 從 -8 到 8，y 從 -6 到 6。桌子放在 (5, 4)，靠近一個角落，中間留給車子轉彎。

### 你的練習：四根桌腳

- 每根 0.06 × 0.06 × 0.70 m，要有 `collision` 和 `visual`。
- 桌腳的位置是**相對於桌子**的，不用加上 (5, 4)。
- 桌面長 1.6、寬 0.8，桌腳要在桌面範圍內。先自己算 x、y、z。
- 同一個 `link` 裡，名字不能重複（例如 `leg1_visual`、`leg2_visual`）。

### 檢查

先檢查格式，正確會顯示 `Valid.`：

```bash
source /opt/ros/jazzy/setup.bash && gz sdf -k ~/itri-robotics-study/projects/factory_scene/worlds/factory.sdf
```

再打開場景：

```bash
source /opt/ros/jazzy/setup.bash && gz sim ~/itri-robotics-study/projects/factory_scene/worlds/factory.sdf
```

完成後大概是這個樣子（牆還沒有，背景是空的）：

![第 1 步完成的樣子](images/scene_step1.png)

### 完成的條件

- [x] `gz sdf -k` 顯示 `Valid.`
- [x] 四根桌腳站在地上，頂端碰到桌面，沒有浮空或穿出去
- [x] 你能說出：如果刪掉桌面的 `collision`，會發生什麼事（答案在第 2 步開頭）

想多試一點：把桌子的 `pose` 第六個數字改成 `1.57`，看它怎麼轉；把 `static` 拿掉，看會怎麼樣。

## 第 2 步：四面牆和門口

**上一步的答案：** 刪掉桌面的 `collision` 後，桌面看起來還在，但方塊會直接穿過去，掉到地板上（實測：有 `collision` 時停在桌面上，刪掉後停在地板上）。牆也一樣，`collision` 和 `visual` 都要寫，尺寸要一致。

### 尺寸和原因

| 項目 | 數字 | 為什麼 |
|---|---|---|
| 牆高 | 1.5 m | 光達離地 0.9 m，牆要比它高才看得到；又不會太高，從上面還看得到裡面 |
| 牆厚 | 0.2 m | 太薄的話，車子撞上時可能會穿過去 |
| 位置 | 牆的中心線在地板邊緣 | 地板是 16 × 12，所以是 x = ±8、y = ±6 |
| 門口寬 | 2.4 m | 導航把車子當成 1.1 m 寬，兩邊各留 0.65 m |
| 門口位置 | 南牆（y = -6），中心在 x = 5 | 和桌子（y = 4）隔很遠，兩邊都有空地可以轉彎 |

方向：`x` 正的是東，`y` 正的是北。

### 先打這一段：北牆

放在 `workbench` 的 `</model>` 之後、`</world>` 之前。四面牆放在同一個 `model`、同一個 `link` 裡，就像桌面和桌腳一樣。

```xml
    <model name="walls">
      <static>true</static>
      <link name="link">

        <collision name="north_collision">
          <pose>0 6 0.75 0 0 0</pose>
          <geometry><box><size>16 0.2 1.5</size></box></geometry>
        </collision>
        <visual name="north_visual">
          <pose>0 6 0.75 0 0 0</pose>
          <geometry><box><size>16 0.2 1.5</size></box></geometry>
          <material>
            <ambient>0.75 0.75 0.7 1</ambient>
            <diffuse>0.75 0.75 0.7 1</diffuse>
          </material>
        </visual>

        <!-- 東牆、西牆、南牆寫在這裡 -->

      </link>
    </model>
```

這個 `model` 沒有寫自己的 `pose`，就是放在 (0, 0, 0)，所以裡面的座標就是場景的座標。

### 你的練習

1. **東牆和西牆**：它們沿著 y 方向，長 12 m。想一下 `size` 的三個數字要怎麼換，不需要旋轉。
2. **南牆和門口**：SDF 不能直接在牆上挖洞，所以門口是用**兩段牆中間留空**做出來的。
   - 先算門口的左右邊緣：中心 x = 5、寬 2.4 m，邊緣各在哪裡？
   - 左段從 x = -8 到門口左邊緣，右段從門口右邊緣到 x = 8。
   - 每一段的長度 = 右端 − 左端，中心 = (左端 + 右端) ÷ 2。

名字一樣不能重複，例如 `south_left_collision`、`south_right_visual`。牆角會重疊一點點，沒有關係。

### 檢查

```bash
source /opt/ros/jazzy/setup.bash && gz sdf -k ~/itri-robotics-study/projects/factory_scene/worlds/factory.sdf
```

```bash
source /opt/ros/jazzy/setup.bash && gz sim ~/itri-robotics-study/projects/factory_scene/worlds/factory.sdf
```

完成後從西南方上空看，大概是這個樣子：

![第 2 步完成的樣子](images/scene_step2.png)

### 完成的條件

- [x] `gz sdf -k` 顯示 `Valid.`
- [x] 四面牆圍起來，除了門口以外沒有縫隙
- [x] 門口寬 2.4 m
- [ ] 你能說出：為什麼牆只要比 0.9 m 高，而桌子（0.75 m）光達看不到

### 實際完成的版本（和上面的建議不同，以這個為準）

- 牆高 2.5 m，整面牆都在地板範圍內，房間內部是 15.6 × 11.6 m，牆角剛好接上，沒有重疊。
- **門口在西牆正中間**（x = -8、y = 0），寬 2.4 m、高 2.1 m，上面有門楣。

實測（2026-12-27）：光達在 0.9 m 高看到四面牆的距離都正確（5.8 m、7.8 m），門口方向是空的；一個 2.0 × 1.1 × 1.1 m 的方塊可以通過門口，往旁邊的牆推則會被擋住。把一段牆的 `visual` 拿掉後，光達就看不到那段牆，但 `collision` 還在，車子仍然會撞上。

![使用者完成的場景](images/scene_step2_user.png)
