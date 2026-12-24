# MAA 运行期行为与已知坑点

> 返回目录：[MAA 作业与运行期机制知识库](./README.md) | [知识库总目录](../README.md)

## 1. 三位数费用 OCR 识别不稳定
- `actions[].costs` 在费用 `>= 100` 时 OCR 容易误识别，尽量控制在两位数（`< 100`）或优先依赖自然等待下干员 / `kills` 条件。

## 2. 盲开 `SkillDaemon` 行为
- `skill_usage: 1` 的手动技能只要技力满了，**即使场上无怪或全员满血**也会在约 `0.2s ~ 2.6s` 点击延迟后直接释放。仿真必须模拟“盲开 + 随机/扫频点击延迟”，绝不能假设“等精英来了再开”。

## 3. 前置部署期不依赖 `skill_usage: 1` 手动输出救场
- MAA 在执行前置 `Deploy` 队列、尚未进入 `SkillDaemon` 前，可能不会及时点击非回费干员的手动技能（`skill_usage: 1`）。
- 开局防漏怪必须依赖普攻或 `AUTO` 全自动技能（如艾雅法拉 S2、芬/讯使 S1、丰川祥子 S2、斩业星熊 S1/S2）；可在 `run_sim(..., strict_daemon_manual=True)` 下复测验证。

## 4. 单次 `kills` 精准控轴 + `SkillUsage` 交回挂机
- 面对带无敌时间/阶段机制的 Boss（如浮士德 120s 无敌后罚站），可将核心爆发干员（如蕾缪安 S2、予愿安洁莉娜 S2、艾雅法拉 S3）初始设为 `skill_usage: 0` 捏住技能，在 `actions` 末尾用 `{"type": "Skill", "name": "...", "kills": N}` 精准对齐窗口同步开启，紧接着用 `{"type": "SkillUsage", "name": "...", "skill_usage": 1}` 交回 `SkillDaemon` 自动循环，兼顾爆发稳定性与极简操作。

## 5. 操作执行延迟（`action_lag`）与抗延迟开局模板
- MAA 拖拽部署和识别撤退存在额外耗时，仿真须测试 `action_lag = 0.0s / 0.5s / 1.0s / 1.5s`（高容错甚至 `2.0s`），确保晚下 1.5 秒仍不崩盘。
- **抗延迟开局模板**：若高费核心怕 `action_lag` 漏首波快狗（如 6-15 霜牙），优先在 `t=0s` 下低费挡 2 先锋（如讯使）稳挡 → 身后下奶盾（塞雷娅）无缝换防 → `Retreat` 配两位数 `costs`（如 `costs: 10 / 25 / 40`）稳定控制撤退与爆费回合数，可显著提升全延迟压测通过率。

## 6. 咽喉位 `Retreat` 换人防空窗规范
- 在关键阻挡位撤退先锋换高费干员时，若未给 `Retreat` 加 `"costs"` 门槛且撤退后费用不足以立刻部署替代干员，会产生十几秒空门漏怪；优先利用空余部署位在相邻格直接部署，或给 `Retreat` 加上足够的 `"costs"` 门控。

## 7. 应对 `CardBoom` 封锁队列的“高费避雷针”
- 当敌方具备封锁待部署区最高费干员的技能（如第 15 章「静滞虚幻·α」的 `CardBoom`，详见 [第 15 章特殊机制](../arknights/special_mechanics/ms_15_dissociative_recombination.md)）时，若该干员排在 MAA `Deploy` 队列中会直接卡死后续部署 20 秒。
- **通用解法**：在 `opers` 中额外携带 1 名**全队最高费但不上场（或放最后部署）**的干员（如 26 费斩业星熊）专门吸收封锁，让其余干员 0 封锁顺畅展开。

## 8. `opers[].requirements` 与 MAA 自动编队拦截机制
- 现代版本 MAA（如 v6.23+）在勾选「自动编队」且未勾选「忽略干员属性要求」时，会**严格校验**作业 `opers[].requirements` 中的 `elite`、`level`、`skill_level`、`module`、`module_level`、`potential`，任一项不满足都会直接判定干员不可用并中止战斗。
- 由于 MAA 干员识别导出文件 `user/Arknights_OperBox_Export.json` 仅包含 `elite`、`level`、`potential`，**不包含技能等级与模组信息**：
  - 从作业站（`prts.maa.plus`）下载的作业须**完整保留原 `requirements` 字段**，交付前应通过 `prts_plus/client.py` / `validate_homework.py` 核验可比对的精英/等级/潜能并明确提示无法核验的技能等级与模组门槛（若超出账号练度，优先换候选或转本地生成）；
  - 本地自生成作业亦应**保留 `requirements` 字段**，按当前个人干员箱实测练度准确填写 `elite`/`level`（及依赖减费潜能时的 `potential`），切勿臆测写入高于账号练度的值或未经确认的 `skill_level`（尤其是专精）/ `module`，避免反过来拦截用户自身的自动编队。

## 9. 禁止对 `skill_usage: 1` 的手动干员再写显式 `Skill` 动作
- 若某手动技能干员在 `opers` 中已设为 `skill_usage: 1`，同时又在 `actions` 中对其写了显式 `{"type": "Skill", "name": "..."}`：当实际运行出现 `click_delay < action_lag` 时，MAA 会先由 `skill_usage: 1` 自动点击释放技能，导致随后的显式 `Skill` 动作进入死等下一轮 CD（卡死后续整个部署队列数十秒，常见于桃金娘、凯尔希·思衡托等）。
- **正确写法**：需要精确触发一次手动技能时，在 `opers` 中将初始 `skill_usage` 设为 **`0`** → 在目标时机执行显式 `{"type": "Skill", "name": "..."}` → 紧跟 `{"type": "SkillUsage", "name": "...", "skill_usage": 1}` 交回 `SkillDaemon` 自动循环。该写法同时保证 `strict_daemon_manual=True` 与 `False` 下行为完全一致。
