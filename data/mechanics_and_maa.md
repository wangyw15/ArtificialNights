# 明日方舟数据解析、战斗机制与 MAA 作业实战知识库

本文件沉淀自多关实战（主线、突袭及剿灭作战）提取、建模、仿真与 MAA 作业校验的通用规律与避坑要点，属于可复用的不可变参考知识库。

---

## 一、游戏数据解析规范（`<arknights_gamedata_dir>`）

> `arknights_gamedata_dir` 在个人配置 `user/config.json` 中指定，直接指向包含 `excel/` 与 `levels/` 的 `gamedata` 根目录（模板见 `data/config.example.json`，完整首次配置见根目录 `README.md` 或运行 `python -B data/scripts/extract_data.py --check-env`）。支持任意来源的国服解包数据（如 `Kengxxiao/ArknightsGameData` 的 `zh_CN/gamedata`、`ArknightsAssets/ArknightsGamedata` 的 `cn/gamedata` 或其他解包源）。

### 1. 关卡与突袭定位
- `excel/stage_table.json`：`stages[stageId]` 含 `code`（如 `"6-5"`）、`name`（如 `"灰石剧场"`）、`difficulty`（`NORMAL` / `FOUR_STAR`）、`levelId`、`hardStagedId`、`stageType`（主线/活动/`CAMPAIGN`）。
- 突袭关通常为 `<stageId>#f#`，实际地图文件为 `levels/<levelId.lower()>.json`。
- 剿灭关卡可额外参考 `excel/campaign_table.json`；特殊地块说明在 `stage_table.json["tileInfo"][tileKey]`。
- **预置单位与装置**：务必检查关卡 JSON 的 `predefines`（`characterInsts`、`tokenInsts`、`characterCards`、`tokenCards`），其 `characterKey` 可在 `character_table.json` 与 `skill_table.json` 中查到真实属性与机制（例如灰石剧场的喷泉装置）。

### 2. 敌方属性合并（极易漏字段！）
- `levels/enemydata/enemy_database.json` 中每个 `enemyId` 对应按 `level` 升序排列的列表。
- 正确读取流程：
  1. 从 `level = 0` 依次累加覆盖到目标 `elv`（`lvl_entry["level"] <= elv`），**仅覆盖 `m_defined == true` 的字段**。
  2. 再合并关卡 `enemyDbRefs[].overwrittenData` 中 `m_defined == true` 的覆写项。
  3. **不可忽略的字段**：`hpRecoveryPerSec`（自回血）、`talentBlackboard`（如狂暴宿主持续掉血 `periodic_damage.damage`）、`skills`、`rangeRadius`、`massLevel`（重量，影响浮空/推拉）、`lifePointReduce`、`notCountInTotal`（召唤物不计入击杀总数）、各类 `*Immune` 免疫标记、`epResistance` / `epDamageResistance`。
  4. 结合 `excel/enemy_handbook_table.json` 读取 `damageType`（`PHYSIC` / `MAGIC` / `HEAL` / `NO_DAMAGE`）、`ability` 与 `abilityList`。
  5. 若关卡存在召唤/衍生物敌人（如剿灭），可正则扫描关卡 JSON 中的 `enemy_\d+_[a-zA-Z0-9_]+` 补全未出现在 `enemyDbRefs` 里的敌人。
  6. 检查关卡 `runes`（突袭词条）对敌方属性或天赋的覆盖（例如 6-5 突袭通过 rune 取消狂暴宿主的 `periodic_damage` 持续掉血）。
  7. **核查“无普攻仅靠技能输出”的精英敌人**：部分带 `skills` 的远程/无人机敌人（如 `enemy_1070_iced`「虚幻」）解包里虽有 `baseAttackTime` 和 `applyWay: RANGED`，但实际**不进行常规普攻**、仅靠技能（如 5s 冷却的「轰炸」）输出，且可能有特殊索敌限制（仅非飞行单位）。仿真前须核对 PRTS 或技能描述，防止双倍叠伤。

### 3. 干员箱与练度缓存
- 个人干员箱位于 `user/Arknights_OperBox_Export.json`，含 **UTF-8 BOM**，Python 必须使用 `encoding="utf-8-sig"` 读取。
- 导出文件仅含 `id`、`name`、`elite`、`level`、`own`、`potential`、`rarity`，**不含技能等级与模组**，攻略必须同时兼容 **技能 7 级与保守 4 级**，不依赖专三/模组。
- 属性插值：`character_table.json` 中 `phases[elite].attributesKeyFrames` 线性插值至 `level`，再累加 `potentialRanks[0 : pot - 1]` 中的 `attributeModifiers`（`MAX_HP`、`ATK`、`DEF`、`MAGIC_RESISTANCE`、`COST`、`ATTACK_SPEED`、`RESPAWN_TIME`）。
- 缓存位置：`user/owned_operators_full.json`（含 `source_meta` 记录导出文件的 `mtime` 与 `sha256`）及 `user/owned_operators_summary.txt`。每次新任务先比对 `user/Arknights_OperBox_Export.json`，一致则直接复用，变更则执行 `python data/scripts/extract_data.py --box` 重建。

---

## 二、坐标系、路线展开与攻击范围映射（已实机验证）

### 1. MAA 坐标与地图网格
- **MAA 坐标 `[x, y]`** = `(列, 行)`，0 起始，原点 `(0, 0)` 在**左上角**，`x` 向右递增，`y` 向下递增。
- **`mapData.map[y][x]`**：直接对应 MAA `[x, y]`，**无需翻转**。
- **可部署校验**：`tiles[mapData.map[y][x]]["buildableType"]` 必须匹配干员 `position`（`MELEE` / `RANGED` / `ALL`）；`NONE`（如 `tile_floor`、`tile_forbidden`）不可部署。
  - **围栏地块（`tile_fence`）实战用法**：`passableMask = FLY_ONLY` 但 `buildableType = MELEE`，不会被地面敌人接触或阻挡拥堵，非常适合放置**开局爆费执旗手（桃金娘/极境）**、**巡空特种（予愿安洁莉娜）**或**领主近卫（丰川祥子）**以节省高台位。

### 2. 敌人路线与预置装置坐标翻转（高频坑！）
- 关卡 JSON 中 `routes[].startPosition`、`endPosition`、`checkpoints[].position` 以及 `predefines.*[].position` 的 `{"row": r, "col": c}` 使用 Unity 坐标系（`row = 0` 在最底行）。
- 必须垂直翻转：`MAA x = col`，`MAA y = (rows - 1) - row`。
- 自检：`startPosition` 必落于 `tile_start` / `tile_flystart`，`endPosition` 必落于 `tile_end`。

### 3. `range_table.json` 朝向旋转公式
原始网格 `(col, row)` 默认朝右（`row` 向上为正），换算为 MAA 偏移 `(dx, dy)`（`y` 向下为正）：
- `Right`: `(dx, dy) = (col, -row)`
- `Left`:  `(dx, dy) = (-col, row)`
- `Up`:    `(dx, dy) = (row, -col)`
- `Down`:  `(dx, dy) = (-row, col)`

### 4. 移动速度、等待与寻路分歧
- 敌人实际移速 = `moveSpeed × options.moveMultiplier`（通常为 `0.5` 格/秒）。
- 检查点类型：
  - `MOVE`：地面单位（`WALK`）在 `passableMask == "ALL"` 地块上按最短路径 BFS 展开；飞行单位（`FLY`）沿欧氏直线飞行。
  - `WAIT_FOR_SECONDS` / `WAIT_CURRENT_FRAGMENT_TIME`：在**上一个检查点**原地罚站 `time` 秒（其 `position` 占位为 `(0,0)`，不是坐标；其中 `WAIT_CURRENT_FRAGMENT_TIME` 常见于开局预置罚站敌人）。
  - `DISAPPEAR` / `APPEAR_AT_POS`：进入地道/传送隐藏状态，隐藏期间不可被攻击且部分持续掉血/环境效果不生效，需追踪 `hidden` 状态与可见时长 `visible_t`。
- **等长最短路平局分歧**：当地图存在多条等长 BFS 最短路（如 6-5 中路岔口）时，仿真应分别测试不同邻居展开顺序（如 `prefer_right=True` 与 `prefer_right=False`），确保两种走法都 100% 稳过。

---

## 三、核心战斗与仇恨机制（仿真建模清单）

### 1. 伤害保底与减伤
- 物理伤害：`max(ATK × 0.05, ATK - DEF)`
- 法术伤害：`max(ATK × 0.05, ATK × (1 - max(0, RES) / 100))`
- 真实伤害：`ATK`（无视防抗与闪避）
- 攻击间隔：`effective_BAT / (effective_ASPD / 100)`，其中 `BAT` 下限保护通常取 `>= 0.1s`。

### 2. 远程敌人射程与仇恨
- 远程敌人按**欧氏距离**判定射程（不是曼哈顿距离）；**实机关键坑**：游戏引擎判定射程时会叠加我方干员的碰撞体半径（实机约 `+0.25 ~ +0.35` 格），因此标称 `rangeRadius = 2.2` 的敌人实机实际可攻击到距离 `2.236`（$\sqrt{5}$）的斜角格。设计站位与仿真时，必须以 **`rangeRadius + 0.35`** 作为保守射程边界。
- 索敌优先级：被阻挡时优先打阻挡者；未被阻挡时在射程内优先攻击**最后部署（`deploy_order` 最大）**的干员（嘲讽等级修正除外）。
- **排阵原则**：
  1. 先用 `analyze_stage.py` 计算远程敌人整条路径（含原地 `WAIT` 站桩点）上对全图每个可部署格的最小欧氏距离与暴露时长，以及直线预置装置（如弩炮）的分阶段射界；
  2. 产费先锋与脆皮高台优先放**绝对安全位**（全程 `dist > rangeRadius + 0.35`）；若受突袭禁位等限制无可避位，则必须先落治疗（如群奶）覆盖全区再展开输出；
  3. 必须暴露在射程内的高台，通过**后部署肉盾/法坦（如斩业星熊/塞雷娅）吸仇恨** + 群奶覆盖化解；
  4. **大范围溅射远程（如炮击手/炮击组长，周围 8 格溅射）**：后部署承伤重装必须落在其射程内（否则会转火射程内次后部署的干员），且其周围 8 格（`max(|dx|,|dy|) <= 1`）尽量避开脆皮高台。

### 3. 异常状态与控制
- **寒冷 / 冻结**：寒冷期间敌方攻速 -30；寒冷期间再次获得寒冷会触发冻结（无法移动和攻击，法抗 -15）。
- **停顿（Sluggish）**：移动速度 × 0.2（减速 80%）。
- **浮空（Levitate）**：无法移动和攻击，**解除地面阻挡**；对**重量 >= 4** 的敌人持续时间**减半**（例如 12s -> 6s，压测时甚至可测 0s 抗浮空极限）。
- **干员撤退返费**：返还基础/实际部署费用的 `floor(cost × 0.5)`，并立刻释放其阻挡的所有敌人。
- **Boss 摧毁/永久禁用地块（如 6-16 霜星 `IceShield` 掀地板）**：`sim_core.py` 已内置自动识别敌人 `skills` 中的 `IceShield` / `IceShield[Reborn]` 并按保守最坏情况（优先掀掉周围切比雪夫距离 ≤ 2.5 内已部署干员并强制退场）压测；面对此类 Boss 应优先采用**高爆发速杀（如艾雅法拉 S3 火山 + 蕾缪安 S2）**在 Boss 进入核心阵地前将其击杀。

---

## 四、MAA 作业编写与严格压测规范

### 1. 文件格式与必填字段
- 作业成品保存在 `homework/<关卡>.json`，必须为**标准 JSON（无注释、无尾逗号）**。
- `minimum_required`：`v6.7.0`。
- `difficulty`：`1` 仅普通、`2` 仅突袭、`3` 普通与突袭通用（主线优先做到 `3`）。
- 开头可加 `{"type": "SpeedUp"}`，结尾统一以 `{"type": "SkillDaemon"}` 结束。

### 2. `skill_usage` 通用判定铁律（按解包字段判定，括号内仅作示例）
| 技能类型（解包 `skillType` / 描述） | `skill_usage` | 判定原因与典型例子 |
| :--- | :---: | :--- |
| `AUTO` 全自动触发技能 | **`0`** | 填 `1` 无意义且可能误触关闭；尤其**可手动关闭的永续自动技能**（如圣聆初雪 S2）填 `1` 会导致 MAA 反复关技能！同属此列：所有自动触发/自动充能/自动永续技能（如塞雷娅 S2、斩业星熊 S1/S2、艾雅法拉 S2、煌 S2 等） |
| 切换形态且全程保持初始态 | **`0`** | 避免 MAA 反复切换形态（如丰川祥子 S2 默认钢琴形态） |
| 好了就开的 `MANUAL` 手动技能 | **`1`** | 执旗手产费、常规爆发/群奶/控场等手动技能（如桃金娘 S1、极境 S1、白面鸮 S1/S2、蕾缪安 S2、凯尔希·思衡托 S2 等） |
| 纯编队被动/光环工具人（不上场） | **`0`** | 仅吃编队天赋（如德克萨斯初始费天赋），放入 `opers` 且不写入 `actions` |

### 3. MAA 运行期已知坑点
- **三位数费用识别不稳定**：`actions[].costs` 在费用 >= 100 时 OCR 容易误识别，尽量控制在两位数（`< 100`）或优先依赖自然等待下干员 / `kills` 条件。
- **盲开 `SkillDaemon` 行为**：`skill_usage: 1` 的手动技能只要技力满了，**即使场上无怪或全员满血**也会在约 `0.2s ~ 2.6s` 点击延迟后直接释放。仿真必须模拟“盲开 + 随机/扫频点击延迟”，绝不能假设“等精英来了再开”。
- **单次 `kills` 精准控轴 + `SkillUsage` 交回挂机**：面对带无敌时间/阶段机制的 Boss（如浮士德 120s 无敌后罚站），可将核心爆发干员（如蕾缪安 S2、予愿安洁莉娜 S2、艾雅法拉 S3）初始设为 `skill_usage: 0` 捏住技能，在 `actions` 末尾用 `{"type": "Skill", "name": "...", "kills": N}` 精准对齐窗口同步开启，紧接着用 `{"type": "SkillUsage", "name": "...", "skill_usage": 1}` 交回 `SkillDaemon` 自动循环，兼顾爆发稳定性与极简操作。
- **操作执行延迟（`action_lag`）**：MAA 拖拽部署和识别撤退存在额外耗时，仿真须测试 `action_lag = 0.0s / 0.5s / 1.0s / 1.5s`（高容错甚至 `2.0s`），确保晚下 1.5 秒仍不崩盘。
  - **抗延迟开局模板**：若高费核心怕 `action_lag` 漏首波快狗（如 6-15 霜牙），优先在 `t=0s` 下低费挡 2 先锋（如讯使）稳挡 → 身后下奶盾（塞雷娅）无缝换防 → `Retreat` 配两位数 `costs`（如 `costs: 10 / 25 / 40`）稳定控制撤退与爆费回合数，可显著提升全延迟压测通过率。

### 4. 四档及极限压测通关标准
一个作业定稿前，必须**直接解析最终生成的 `homework/<关卡>.json`** 通过以下检验：
1. **静态合规**：JSON 语法、编队 <= 12、全员已拥有且技能已解锁、`AUTO` 技能 `skill_usage == 0`、坐标合法且 `buildableType` 匹配、避开突袭 `global_forbid_location` 禁用地块、无重叠/重复部署、同屏人数 `<= 普通与突袭双上限`。
2. **四档基础仿真**：**普通 Lv7、普通 Lv4、突袭 Lv7、突袭 Lv4** 全部达到 **100% 击杀、0 漏怪、0 阵亡**，且不依赖一次性免死/复活（圣聆初雪复生、斩业星熊我执、煌锁血）兜底。
3. **鲁棒性压测**：
   - `action_lag`（0.0s ~ 1.5s）与盲开 `click_delay`（0.2s ~ 2.6s）扫描全过；
   - 若存在远程敌人，同时通过原始 `rangeRadius`（`ranged_pad=0.0`）与碰撞体保守补偿（`ranged_pad=0.35`）双口径压测；
   - 若存在等长岔路，双寻路偏好全过；
   - 关键机制保守降级压测（例如：艾雅法拉随机初技力按最低 `7` 算、迷迭香忽略随机晕眩按 `0%` 算、斩业星熊 S1 按不反伤远程算、凯尔希·思衡托 S2 测零溅射极限）。

6. **绝境作战（H 关）与特殊地块规范**：
   - **H 关无突袭关**（`hardStagedId=None`），MAA 作业 `difficulty` 填 `1`，`run_stress_matrix` 传 `cms=(False,)`。
   - **活性源石 `tile_infection`**：`sim_core.py` 已内置自动解析地图中的 `tile_infection` 及其 `blackboard`（默认 `atk +50%`、`attack_speed +50`、`damage 180/s` 流血），地面敌人经过后自动附加强化与持续掉血，无需再手写 `tick_hook`。
   - **源石冰晶 `trap_010_frosts`**：`sim_core.py` 已内置周期性 `x-1`（曼哈顿距离 ≤2）寒冷脉冲；配队布阵时优先选择 `analyze_stage.py` 标出的 `ALWAYS SAFE DEPLOYABLES` 安全位，避免主奶或主盾被持续冻结导致断奶/吃破冰者 3 倍伤害。
   - **前置部署期不依赖 `skill_usage: 1` 手动输出救场**：MAA 在执行前置 `Deploy` 队列、尚未进入 `SkillDaemon` 前，可能不会及时点击非回费干员的手动技能（`skill_usage: 1`）。开局防漏怪必须依赖普攻或 `AUTO` 全自动技能（如艾雅法拉 S2、芬/讯使 S1、丰川祥子 S2、斩业星熊 S1/S2）；可在 `run_sim(..., strict_daemon_manual=True)` 下复测验证。
   - **敌方自然回费封锁（`StopCost`）**：核查敌方 `skills` 中是否含 `StopCost`（如第 15 章「稳定态萨卡兹术师结晶」出场 5s 后封锁自然回费 30s）。遇到此类关卡时，开局**严禁**按常规 `1 DP/s` 估算高费干员落地时间，必须优先部署低费先锋/剑雨（如桃金娘 + 德克萨斯）过渡并拦截第一波快怪。
   - **第 15 章 PRTS 环境机制（`env_v060_mainline15_prtsCtrl`）**：
     - `notCountInTotal=True` 且 `damageType=['NO_DAMAGE']` 的单位（如 `<侵入式调用>` 指针、`弱化节点`）在数据中为机制载体，不计入击杀也不造成直接伤害。
     - **抢先占格反制 PRTS 部署敌人**：PRTS 部署在可部署地块上的敌人（如在 `routes` 中以 `motionMode=FLY` 且无 `checkpoints` 出生在高台上的术师结晶），**我方可以抢先在该地块部署干员占格，直接阻止该敌人被 PRTS 部署**（非常适合摆完挂机卡位反制）。
     - **抢先激活`<弱化节点>`**：PRTS 会在场上部署并尝试激活 `<弱化节点>`（激活后使范围内的对方单位防御力和法术抗性降低）；我方可以抢先花费 **10 费** 激活为己所用，削弱范围内敌方双抗并防止被 PRTS 激活削弱我方。`sim_core.py` 已内置最坏情况压测：弱化节点出场经技能 CD 延迟（15s）后若未被我方激活，默认按 PRTS 激活处理，对其周围 8 格内我方干员施加双抗 -50% 削弱。
   - **敌方封锁待部署区最高费干员（`CardBoom`）与“高费避雷针”**：如第 15 章「静滞虚幻·α」出场 5s 后会封锁待部署区部署费用最高的干员 20s。若该干员排在 MAA `Deploy` 队列中会直接卡死后续部署 20 秒；通用解法是在 `opers` 中额外携带 1 名**全队最高费但不上场（或放最后部署）**的干员（如 26 费斩业星熊）专门吸收封锁，让其余干员 0 封锁顺畅展开。
   - **咽喉位 `Retreat` 换人防空窗规范**：在关键阻挡位撤退先锋换高费干员时，若未给 `Retreat` 加 `"costs"` 门槛且撤退后费用不足以立刻部署替代干员，会产生十几秒空门漏怪；优先利用空余部署位在相邻格直接部署，或给 `Retreat` 加上足够的 `"costs"` 门控。
   - **「转译基底·α」（`enemy_10081_mpplai`）形态变化机制**：
     - 初始不进行攻击（HP 2500 / DEF 450 / RES 40 / 移速 1.0），满足以下条件之一时会永久变化为对应形态：
       1. **累计受到 4 次物理攻击** → 复仇者形态（`Mode_Fuchou`，生命 +4000、攻击 +500、防御 +250、法抗 +20、移速 -0.55，低血量高攻近战）；
       2. **累计受到 4 次法术攻击** → 术师形态（`Mode_Shushi`，生命 +2000、攻击 +300、防御 +200、法抗 +30、移速 -0.4，远程法术攻击）；
       3. **被我方干员阻挡** → 幽灵形态（`Mode_Youling`，**变为不可阻挡**，直接穿人进蓝门）。
     - **应对策略**：切忌让未转化的转译基底·α直接撞上近战阻挡；优先用高台高伤/真伤提前直接击杀，或用高台法术/物理攻击先凑满 4 次将其转化为可阻挡形态。
   - **「寒灾回响 / 风雪中的影子」（`enemy_10076_mpgrou*`）死亡封格机制**：被击倒后会永久封锁脚下的地块使其变为不可部署。若 PRTS 将其部署在高台上，我方必须在 PRTS 部署时间窗**之前**抢先占格；若来不及抢占，切忌将后续待部署干员排在会被封锁的高台格上，应改用安全高台或地面位（`sim_core.py` 已内置该死亡封格拦截校验）。
