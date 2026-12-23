# 通用特殊地块与环境装置

> 返回目录：[特殊机制目录](./README.md) | [知识库目录](../../README.md)

- **活性源石 `tile_infection`**：`sim_core.py` 已内置自动解析地图中的 `tile_infection` 及其 `blackboard`（默认 `atk +50%`、`attack_speed +50`、`damage 180/s` 流血），地面敌人经过后自动附加强化与持续掉血，无需再手写 `tick_hook`。
- **源石冰晶 `trap_010_frosts`**：`sim_core.py` 已内置周期性 `x-1`（曼哈顿距离 ≤2）寒冷脉冲；配队布阵时优先选择 `analyze_stage.py` 标出的 `ALWAYS SAFE DEPLOYABLES` 安全位，避免主奶或主盾被持续冻结导致断奶或吃破冰者 3 倍伤害。
