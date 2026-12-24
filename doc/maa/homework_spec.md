# MAA 作业文件格式与 `skill_usage` 铁律

> 返回目录：[MAA 作业与运行期机制知识库](./README.md) | [知识库总目录](../README.md)

## 1. 文件格式与必填字段
- 完整字段注释参考 [homework.jsonc](../../template/homework.jsonc)，标准 JSON 最小骨架参考 [homework_minimal.json](../../template/homework_minimal.json)。
- 作业成品保存在 `homework/<关卡>.json`，必须为**标准 JSON（严禁注释或尾逗号）**，MAA 不支持 `jsonc`。
- `minimum_required`：`"v6.7.0"`。
- `difficulty`：`1` 仅普通、`2` 仅突袭、`3` 普通与突袭通用（主线优先做到 `3`；无突袭关的绝境作战 H 关填 `1`）。
- 开头优先加入 `{"type": "SpeedUp", "doc": "开启二倍速"}`，每条 `action` 均附带简洁的 `"doc"` 说明，结尾统一以 `{"type": "SkillDaemon"}` 结束。

## 2. `skill_usage` 通用判定铁律
按游戏解包 `skillType` 与技能描述判定（括号内仅作示例，不限制选人）：

| 技能类型（解包 `skillType` / 描述） | `skill_usage` | 判定原因与典型例子 |
| :--- | :---: | :--- |
| `AUTO` 全自动触发技能 | **`0`** | 填 `1` 无意义且可能误触关闭；尤其**可手动关闭的永续自动技能**（如圣聆初雪 S2）填 `1` 会导致 MAA 反复关技能！同属此列：所有自动触发/自动充能/自动永续技能（如塞雷娅 S2、斩业星熊 S1/S2、艾雅法拉 S2、煌 S2 等） |
| 切换形态且全程保持初始态 | **`0`** | 避免 MAA 反复切换形态（如丰川祥子 S2 默认钢琴形态） |
| 好了就开的 `MANUAL` 手动技能 | **`1`** | 执旗手产费、常规爆发/群奶/控场等手动技能（如桃金娘 S1、极境 S1、白面鸮 S1/S2、蕾缪安 S2、凯尔希·思衡托 S2 等） |
| 纯编队被动/光环工具人（不上场） | **`0`** | 仅吃编队天赋（如德克萨斯初始费天赋），放入 `opers` 且不写入 `actions` |
| 需显式 `Skill` 精准开一次再挂机的手动技能 | 初始 **`0`** → `SkillUsage` **`1`** | 严禁在 `skill_usage: 1` 状态下再写显式 `Skill`（易在 `click_delay < action_lag` 时卡死队列，详见 [runtime_pitfalls.md](./runtime_pitfalls.md)） |

## 3. `opers[].requirements` 保留与填写规范
- **作业站下载的作业**：落盘时**完整保留**原始 `requirements` 字段，不得删改；通过 `prts_plus/client.py` 与 `validate_homework.py` 自动核验精英/等级/潜能并提示无法从干员箱核验的技能等级与模组要求。
- **本地自生成作业**：每个 `opers` 条目同样**保留 `requirements` 字段**，规范如下：
  - 按当前个人干员箱（`user/Arknights_OperBox_Export.json`）与实测仿真准确填写 `elite` 和 `level`（严格 `<=` 个人干员箱实际练度）；
  - 若轴对减费潜能存在依赖（如开局 6 费砾、8 费桃金娘），一并标注 `potential`（严格 `<=` 实际潜能）；
  - 因个人干员箱导出不含技能等级与模组信息，在未获用户确认具体技能等级/模组前，**不要填写 `skill_level`（尤其是专精）与 `module`/`module_level`**（默认 `0` 不拦截），确保 MAA 自动编队零误拦且与四档保守压测一致。
