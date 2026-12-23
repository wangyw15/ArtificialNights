# 地图网格、坐标系与寻路规则

> 返回目录：[明日方舟本体机制知识库](./README.md) | [知识库总目录](../README.md)

## 1. 地图网格与可部署地块
- 本工作区统一采用左上角原点的网格坐标 `[x, y]` = `(列, 行)`（0 起始，`x` 向右递增，`y` 向下递增，与 [MAA 坐标](../maa/coordinates_and_box.md) 一致）。
- **`mapData.map[y][x]`**：直接对应 `[x, y]`，**无需翻转**。
- **可部署校验**：`tiles[mapData.map[y][x]]["buildableType"]` 必须匹配干员 `position`（`MELEE` / `RANGED` / `ALL`）；`NONE`（如 `tile_floor`、`tile_forbidden`）不可部署。
  - **围栏地块（`tile_fence`）实战用法**：`passableMask = FLY_ONLY` 但 `buildableType = MELEE`，不会被地面敌人接触或阻挡拥堵，非常适合放置**开局爆费执旗手（桃金娘/极境）**、**巡空特种（予愿安洁莉娜）**或**领主近卫（丰川祥子）**以节省高台位。

## 2. 敌人路线与预置装置坐标翻转（高频坑！）
- 关卡 JSON 中 `routes[].startPosition`、`endPosition`、`checkpoints[].position` 以及 `predefines.*[].position` 的 `{"row": r, "col": c}` 使用 Unity 坐标系（**`row = 0` 在最底行，`row = rows - 1` 在最顶行**）。
- 换算为左上角原点网格坐标必须垂直翻转：
  - `x = col`
  - `y = (rows - 1) - row`
- 自检：`startPosition` 必落于 `tile_start` / `tile_flystart`，`endPosition` 必落于 `tile_end`。

## 3. `range_table.json` 朝向旋转公式
原始网格 `(col, row)` 默认朝右（`row` 向上为正），换算为 `y` 向下为正的网格偏移 `(dx, dy)`：
- `Right`: `(dx, dy) = (col, -row)`
- `Left`:  `(dx, dy) = (-col, row)`
- `Up`:    `(dx, dy) = (row, -col)`
- `Down`:  `(dx, dy) = (-row, col)`

## 4. 移动速度、等待与寻路分歧
- 敌人实际移速 = `moveSpeed × options.moveMultiplier`（通常为 `0.5` 格/秒）。
- 检查点类型：
  - `MOVE`：地面单位（`WALK`）在 `passableMask == "ALL"` 地块上按最短路径 BFS 展开；飞行单位（`FLY`）沿欧氏直线飞行。
  - `WAIT_FOR_SECONDS` / `WAIT_CURRENT_FRAGMENT_TIME`：在**上一个检查点**原地罚站 `time` 秒（其 `position` 占位为 `(0,0)`，不是坐标；其中 `WAIT_CURRENT_FRAGMENT_TIME` 常见于开局预置罚站敌人）。
  - `DISAPPEAR` / `APPEAR_AT_POS`：进入地道/传送隐藏状态，隐藏期间不可被攻击且部分持续掉血/环境效果不生效，需追踪 `hidden` 状态与可见时长 `visible_t`。
- **等长最短路平局分歧**：当地图存在多条等长 BFS 最短路（如 6-5 中路岔口）时，仿真应分别测试不同邻居展开顺序（如 `prefer_right=True` 与 `prefer_right=False`），确保两种走法都 100% 稳过。
