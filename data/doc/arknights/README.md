# 明日方舟本体机制知识库（`data/doc/arknights/`）

> 返回上级目录：[知识库总目录](../README.md)

**按需读取对应章节文件或子目录即可，无需一次性加载全部文档。**

| 文件 / 目录 | 主题 | 何时读取 |
| :--- | :--- | :--- |
| [data_parsing.md](./data_parsing.md) | 游戏数据解析规范 | 提取关卡、合并敌方 `overwrittenData` / `runes`、核查无普攻精英或插值干员属性时 |
| [map_and_pathing.md](./map_and_pathing.md) | 地图网格、坐标系与寻路 | 处理 Unity 坐标翻转、围栏地块、`range_table.json` 旋转、罚站/地道与等长路分歧时 |
| [combat_and_aggro/README.md](./combat_and_aggro/README.md) | 核心战斗、仇恨与异常状态（按主题分文件） | 设计站位、计算伤害/攻速、核查远程碰撞体射程补偿、处理寒冷/停顿/浮空或撤退返费时 |
| [special_mechanics/README.md](./special_mechanics/README.md) | 特殊地块、章节环境与特殊敌人（按章分文件） | 遇到活性源石、源石冰晶、霜星掀地板、`StopCost`、`CardBoom`、转译基底·α、寒灾回响、第 15 章 PRTS 机制或 MT 入梦砖/扮演者/特殊敌人时 |
| [core_operators/README.md](./core_operators/README.md) | 常见特殊机制干员参考表（按职业分文件） | 需要速查部分高复杂度干员的特殊机制、预设协同或避坑提醒时（仅作参考，不限制选人） |
