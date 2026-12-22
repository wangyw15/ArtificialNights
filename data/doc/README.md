# 知识库目录（`data/doc/`）

本目录按主题拆分为 **明日方舟本体机制（`arknights/`）** 与 **MAA 作业与运行期机制（`maa/`）** 两个独立子目录。**按需读取对应章节文件即可，无需一次性加载全部文档。**

---

## 一、明日方舟本体机制（`arknights/`）

| 文件 | 主题 | 何时读取 |
| :--- | :--- | :--- |
| [arknights/data_parsing.md](./arknights/data_parsing.md) | 游戏数据解析规范 | 提取关卡、合并敌方 `overwrittenData` / `runes`、核查无普攻精英或插值干员属性时 |
| [arknights/map_and_pathing.md](./arknights/map_and_pathing.md) | 地图网格、坐标系与寻路 | 处理 Unity 坐标翻转、围栏地块、`range_table.json` 旋转、罚站/地道与等长路分歧时 |
| [arknights/combat_and_aggro.md](./arknights/combat_and_aggro.md) | 核心战斗、仇恨与异常状态 | 设计站位、计算伤害/攻速、核查远程碰撞体射程补偿、处理寒冷/停顿/浮空或撤退返费时 |
| [arknights/special_mechanics.md](./arknights/special_mechanics.md) | 特殊地块、章节环境与特殊敌人 | 遇到活性源石、源石冰晶、霜星掀地板、`StopCost`、`CardBoom`、转译基底·α、寒灾回响、第 15 章 PRTS 机制或 MT 入梦砖/扮演者时 |
| [arknights/core_operators.md](./arknights/core_operators.md) | 常见特殊机制干员参考表 | 需要速查部分高复杂度干员的特殊机制、预设协同或避坑提醒时（仅作参考，不限制选人） |

---

## 二、MAA 作业与运行期机制（`maa/`）

| 文件 | 主题 | 何时读取 |
| :--- | :--- | :--- |
| [maa/coordinates_and_box.md](./maa/coordinates_and_box.md) | MAA 坐标与干员箱规范 | 确认 MAA `[x, y]` 坐标原点、读取 `Arknights_OperBox_Export.json` 或同步缓存时 |
| [maa/homework_spec.md](./maa/homework_spec.md) | 作业格式与 `skill_usage` 铁律 | 编写 `homework/<关卡>.json`、核查 `difficulty` 或判定各干员 `skill_usage` 时 |
| [maa/runtime_pitfalls.md](./maa/runtime_pitfalls.md) | MAA 运行期行为与已知坑点 | 处理三位数费用 OCR、盲开 `SkillDaemon`、前置期手动技能、`kills` 控轴、`action_lag`、`Retreat` 防空窗或 `CardBoom` 避雷针时 |
| [maa/stress_testing.md](./maa/stress_testing.md) | 四档及极限压测通关标准 | 定稿前运行静态校验、四档仿真与鲁棒性压测时 |

---

## 关联模板
- [homework.jsonc](../template/homework.jsonc) / [homework_minimal.json](../template/homework_minimal.json)：MAA 作业完整字段注释与标准 JSON 最小骨架
