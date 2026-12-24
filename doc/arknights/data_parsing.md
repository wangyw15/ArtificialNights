# 游戏数据解析规范（`<arknights_gamedata_dir>`）

> 返回目录：[明日方舟本体机制知识库](./README.md) | [知识库总目录](../README.md)

`arknights_gamedata_dir` 在个人配置 `user/config.json` 中指定，直接指向包含 `excel/` 与 `levels/` 的 `gamedata` 根目录（模板见 `template/config.example.json`，首次配置见根目录 `README.md` 或运行 `uv run python -B src/artificial_nights/data/extract.py --check-env`）。支持任意来源的国服解包数据（如 `Kengxxiao/ArknightsGameData` 的 `zh_CN/gamedata`、`ArknightsAssets/ArknightsGamedata` 的 `cn/gamedata` 等）。

## 1. 关卡与突袭定位
- `excel/stage_table.json`：`stages[stageId]` 含 `code`（如 `"6-5"`）、`name`（如 `"灰石剧场"`）、`difficulty`（`NORMAL` / `FOUR_STAR`）、`levelId`、`hardStagedId`、`stageType`（主线/活动/`CAMPAIGN`）。
- 突袭关通常为 `<stageId>#f#`，实际地图文件为 `levels/<levelId.lower()>.json`。
- **绝境作战（H 关）**：无突袭关（`hardStagedId = None`）。
- 剿灭关卡可额外参考 `excel/campaign_table.json`；特殊地块说明在 `stage_table.json["tileInfo"][tileKey]`。
- **预置单位与装置**：务必检查关卡 JSON 的 `predefines`（`characterInsts`、`tokenInsts`、`characterCards`、`tokenCards`），其 `characterKey` 可在 `character_table.json` 与 `skill_table.json` 中查到真实属性与机制（例如灰石剧场的喷泉装置）。

## 2. 敌方属性合并（极易漏字段！）
- `levels/enemydata/enemy_database.json` 中每个 `enemyId` 对应按 `level` 升序排列的列表。
- 正确读取流程：
  1. 从 `level = 0` 依次累加覆盖到目标 `elv`（`lvl_entry["level"] <= elv`），**仅覆盖 `m_defined == true` 的字段**。
  2. 再合并关卡 `enemyDbRefs[].overwrittenData` 中 `m_defined == true` 的覆写项。
  3. **不可忽略的字段**：`hpRecoveryPerSec`（自回血）、`talentBlackboard`（如狂暴宿主持续掉血 `periodic_damage.damage`）、`skills`、`rangeRadius`、`massLevel`（重量，影响浮空/推拉）、`lifePointReduce`、`notCountInTotal`（召唤物不计入击杀总数）、各类 `*Immune` 免疫标记、`epResistance` / `epDamageResistance`。
  4. 结合 `excel/enemy_handbook_table.json` 读取 `damageType`（`PHYSIC` / `MAGIC` / `HEAL` / `NO_DAMAGE`）、`ability` 与 `abilityList`。
  5. 若关卡存在召唤/衍生物敌人（如剿灭），可正则扫描关卡 JSON 中的 `enemy_\d+_[a-zA-Z0-9_]+` 补全未出现在 `enemyDbRefs` 里的敌人。
  6. 检查关卡 `runes`（突袭词条）对敌方属性或天赋的覆盖（例如 6-5 突袭通过 rune 取消狂暴宿主的 `periodic_damage` 持续掉血）。
  7. **核查“无普攻仅靠技能输出”的精英敌人**：部分带 `skills` 的远程/无人机敌人（如 `enemy_1070_iced`「虚幻」）解包里虽有 `baseAttackTime` 和 `applyWay: RANGED`，但实际**不进行常规普攻**、仅靠技能（如 5s 冷却的「轰炸」）输出，且可能有特殊索敌限制（仅非飞行单位）。仿真前须核对 PRTS 或技能描述，防止双倍叠伤。
  8. **多波次调度（`maxTimeWaitingForNextWave` 与 `dontBlockWave`）**：当关卡 `waves` 包含多个波次（如 MT-9 的 3 个波次）时，下一波次并非在 `t=0` 立刻开始，而是等待当前波次所有 `dontBlockWave=false` 的敌人被击倒/进蓝门（再经 `postDelay`），**或**等待时间达到 `maxTimeWaitingForNextWave`（`>= 0` 时生效，`-1` 表示无限等待至清场）后才启动；切勿把多波次敌人的 `preDelay` 简单拼在同一时刻。

## 3. 干员属性插值
- `excel/character_table.json` 中，干员各精英阶段属性由 `phases[elite].attributesKeyFrames` 按等级线性插值至 `level`，再累加 `potentialRanks[0 : pot - 1]` 中的 `attributeModifiers`（`MAX_HP`、`ATK`、`DEF`、`MAGIC_RESISTANCE`、`COST`、`ATTACK_SPEED`、`RESPAWN_TIME`）。
- 技能倍率、技力、持续时间、触发类型（`AUTO` / `MANUAL` / `PASSIVE`）与范围 `rangeId` 位于 `excel/skill_table.json`。
- 关于个人干员箱的 MAA 导出格式与本地缓存机制，参见 [MAA 坐标与干员箱规范](../maa/coordinates_and_box.md)。
