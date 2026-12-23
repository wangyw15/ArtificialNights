# 伤害保底、减伤与攻速公式

> 返回目录：[核心战斗机制目录](./README.md) | [知识库目录](../../README.md)

- **物理伤害**：`max(ATK × 0.05, ATK - DEF)`
- **法术伤害**：`max(ATK × 0.05, ATK × (1 - max(0, RES) / 100))`
- **真实伤害**：`ATK`（无视防抗与闪避）
- **攻击间隔**：`effective_BAT / (effective_ASPD / 100)`，其中 `BAT` 下限保护通常取 `>= 0.1s`。
