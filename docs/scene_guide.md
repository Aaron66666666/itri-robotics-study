# 從零建工廠場景（使用者自己寫，Claude 解釋和檢查）

場景規格在 [plan_vehicle.md](plan_vehicle.md)。這份文件一次只寫一步，做完一步才加下一步。

| 步驟 | 內容 | 狀態 |
|---|---|---|
| 1 | 地板、燈光、一張桌子 | 進行中 |
| 2 | 四面牆和門口 | |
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

- [ ] `gz sdf -k` 顯示 `Valid.`
- [ ] 四根桌腳站在地上，頂端碰到桌面，沒有浮空或穿出去
- [ ] 你能說出：如果刪掉桌面的 `collision`，會發生什麼事

想多試一點：把桌子的 `pose` 第六個數字改成 `1.57`，看它怎麼轉；把 `static` 拿掉，看會怎麼樣。
