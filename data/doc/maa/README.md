# MAA 作业与运行期机制知识库（`data/doc/maa/`）

> 返回上级目录：[知识库总目录](../README.md)

**按需读取对应章节文件即可，无需一次性加载全部文档。**

| 文件 | 主题 | 何时读取 |
| :--- | :--- | :--- |
| [coordinates_and_box.md](./coordinates_and_box.md) | MAA 坐标与干员箱规范 | 确认 MAA `[x, y]` 坐标原点、读取 `Arknights_OperBox_Export.json` 或同步缓存时 |
| [homework_spec.md](./homework_spec.md) | 作业格式与 `skill_usage` 铁律 | 编写 `homework/<关卡>.json`、核查 `difficulty` 或判定各干员 `skill_usage` 时 |
| [runtime_pitfalls.md](./runtime_pitfalls.md) | MAA 运行期行为与已知坑点 | 处理三位数费用 OCR、盲开 `SkillDaemon`、前置期手动技能、`kills` 控轴、`action_lag`、`Retreat` 防空窗或 `CardBoom` 避雷针时 |
| [stress_testing.md](./stress_testing.md) | 四档及极限压测通关标准 | 定稿前运行静态校验、四档仿真与鲁棒性压测时 |

---

## 关联模板
- [homework.jsonc](../../template/homework.jsonc) / [homework_minimal.json](../../template/homework_minimal.json)：MAA 作业完整字段注释与标准 JSON 最小骨架
