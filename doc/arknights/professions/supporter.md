# 辅助职业与分支机制（`SUPPORT`）

> 返回目录：[职业总目录](./README.md) | [干员总表](../operators/README.md) | [知识库总目录](../../README.md)

## 职业定位与常见分支
辅助提供停顿控制、攻防/技力增益、敌方削弱与召唤物协防，在 `sim_core.py` 中对应 `profession == "SUPPORT"`（以 `RANGED` 高台为主）：

| 分支名称 | `subProfessionId` | 特性与 MAA 关键注意点 |
| :--- | :---: | :--- |
| **凝滞师** | `slower` | 攻击造成法术伤害并附带短暂**停顿**（移速 `-80%`），适合配合高台集火拖延高速精英 |
| **吟游者** | `bard` | 不攻击但持续为范围内友军回血并鼓舞加攻防（可奶绝食干员与召唤物） |
| **护佑者** | `blessing` | 普攻法伤，开技能转为治疗并赋予【庇护】减伤 |
| **削弱者** | `underminer` | 降低敌方攻击/防御/法抗或施加脆弱，放大全队爆发 |
| **召唤师 / 工匠** | `summoner` / `craftsman` | 部署召唤物或支援装置，注意 MAA 中需显式编排召唤物部署动作 |

## 通用 MAA / 仿真要点
- `sim_core.py` 通用分支引擎已对 `slower` 自动按法术伤害结算；如需在具体关卡中建模特殊鼓舞、脆弱或召唤物，可通过 `tick_hook` 或特化逻辑补充。

## 已收录干员参考
- 当前暂未单独收录辅助干员档案；选人时直接依据 `user/owned_operators_full.json` 真实数值并按需在 [operators/](../operators/README.md) 下新增 `<char_id>.md` 引用即可。
