# 首次使用环境检查与引导（每次新对话最先执行）

### 第 0 步：准备 Python 虚拟环境与依赖（`pyproject.toml`）

项目要求 **Python >= 3.13**，全部依赖统一在根目录 `pyproject.toml` 的 `[project].dependencies` 中声明。首次运行或当前工作区尚无可用虚拟环境（`.venv/`）时，按以下优先级创建虚拟环境并安装依赖（若需联网下载依赖，仅将依赖安装命令在沙箱外执行）：

1. **首选 `uv`**：检测到 `uv` 可用时，运行 `uv sync`（自动依据 `.python-version`、`pyproject.toml` 与 `uv.lock` 创建 `.venv` 并安装项目与依赖）；后续通过 `uv run python -B ...` 运行脚本。
2. **回退至其他环境/包管理器**：若无 `uv`，依次回退至本地可用的其他管理器（如 `pdm`、`poetry`、`hatch`、`conda`/`mamba`/`pixi` 等）：
   - 支持 PEP 621 `pyproject.toml` 的管理器直接从 `pyproject.toml` 创建环境并安装依赖（如 `pdm install`、`poetry install`、`hatch env create`）。
   - **若所用包管理器不支持直接读取 `pyproject.toml`**（如 `conda`/`mamba`、旧版 `poetry` 等），先从 `pyproject.toml` 提取 `[project].dependencies` 生成该管理器支持的依赖列表到 `temp/`（不污染根目录，例如 `temp/requirements.txt` 或对应的 `temp/environment.yml`）：
     ```bash
     python -c "import tomllib, pathlib; deps = tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['dependencies']; pathlib.Path('temp').mkdir(exist_ok=True); pathlib.Path('temp/requirements.txt').write_text('\n'.join(deps) + '\n', encoding='utf-8')"
     ```
     再用对应包管理器按生成的依赖列表完成安装。
3. **最终兜底 Python 内置 `venv`**：上述管理器均不可用时，使用 `python -m venv .venv`（优先选用 Python 3.13+ 解释器）创建虚拟环境，再通过虚拟环境内的 `pip` 安装依赖：
   - 优先执行 `.venv/Scripts/pip install -e .`（Linux/macOS 为 `.venv/bin/pip install -e .`）；
   - 若当前 `pip` 不支持直接解析 `pyproject.toml` 或构建受限，先按上方方式生成 `temp/requirements.txt`，再执行 `.venv/Scripts/pip install -r temp/requirements.txt`（Linux/macOS 为 `.venv/bin/pip install -r temp/requirements.txt`）。
   - 后续使用该虚拟环境内的解释器（`.venv/Scripts/python -B ...` 或 `.venv/bin/python -B ...`）执行全部脚本。

### 第 1 步：检查个人配置与干员箱

虚拟环境就绪后，每次开始新对话或处理任何关卡请求前，**先在沙箱内运行** `uv run python -B src/artificial_nights/data/extract.py --check-env`（使用其他虚拟环境时替换为对应虚拟环境中的 `python -B src/artificial_nights/data/extract.py --check-env`）检查个人环境是否就绪：

- **若返回退出码 `1`（缺少个人配置或干员箱）**：**不要猜测干员练度或凭记忆硬打**，立即按以下清晰步骤引导用户完成首次配置（完整说明亦见 `README.md`），并暂停等待用户完成或提供路径：
  1. **确认 Python 虚拟环境与依赖就绪**：按上方“第 0 步”优先通过 `uv sync`（无 `uv` 则依次回退至其他环境管理器或 `python -m venv .venv`，按 `pyproject.toml` 安装依赖）完成环境创建。
  2. **配置明日方舟本地 `gamedata` 目录（`user/config.json`）**：
     - 提示用户准备包含 `excel/` 与 `levels/` 的国服 `gamedata` 目录（可使用任意数据来源，例如从以下任一开源仓库加 `--depth 1` clone 到本地，或仅检出 `excel/` 与 `levels/`）：
       - `https://github.com/Kengxxiao/ArknightsGameData`（目录：`zh_CN/gamedata`）
       - `https://github.com/ArknightsAssets/ArknightsGamedata`（目录：`cn/gamedata`）
     - 提示用户复制 `template/config.example.json` 为 `user/config.json`，将 `arknights_gamedata_dir` 指向本地 `gamedata` 根目录（例如 `D:\\Project\\ArknightsGameData\\zh_CN\\gamedata`、`D:\\Project\\ArknightsGamedata\\cn\\gamedata` 或其他来源的 `gamedata` 路径）；也可以请用户直接告知本地路径由你代为写入，或在用户同意后协助执行 `git clone`。
  3. **导出个人干员箱（`user/Arknights_OperBox_Export.json`）**：
     - 提示用户打开 **MAA → 小工具 → 干员识别 → 导出到 JSON**，并将导出的 `Arknights_OperBox_Export.json` 保存到 `user/Arknights_OperBox_Export.json`。
  4. **完成初始化与校验**：
     - 以上各项就绪后，运行 `uv run python -B src/artificial_nights/data/extract.py --box` 生成 `user/owned_operators_full.json` 与 `user/owned_operators_summary.txt`（若读取外部游戏数据目录需要跳过沙箱，仅该单次只读提取命令在沙箱外执行）。
- **若返回退出码 `2`（配置与干员箱均已存在，仅解析缓存缺失或过期）**：直接运行 `uv run python -B src/artificial_nights/data/extract.py --box` 同步缓存后继续任务。
- **若返回退出码 `0`（全部就绪）**：直接进入标准工作流。

# 明日方舟数据

根目录（`gamedata`）：由 `user/config.json` 中的 `arknights_gamedata_dir` 配置（模板见 `template/config.example.json`），直接指向包含 `excel/` 与 `levels/` 的 `gamedata` 目录；可使用来自不同来源的国服解包数据（如 `Kengxxiao/ArknightsGameData` 的 `zh_CN/gamedata`、`ArknightsAssets/ArknightsGamedata` 的 `cn/gamedata` 或其他解包源）。

核心数据文件（均相对于 `arknights_gamedata_dir`）：
- **关卡表**：`excel/stage_table.json`（用于将关卡 code 如 `6-1`/`6-2` 与 `stageId`、突袭关 `#f#` 及 `levelId` 关联）
- **地图与波次数据**：`levels/<levelId.lower()>.json`
  - 主线：`levels/obt/main/`（如 `level_main_06-01.json`）
  - 支线/资源/危机合约等：`levels/obt/` 下的 `campaign`、`crisis`、`hard`、`memory`、`weekly` 等目录
  - 活动关卡：`levels/activities/`，包含 `act*` 开头的各活动目录
  - 包含 `mapData`（地图格子）、`options`（部署上限、费用、生命点、`moveMultiplier`）、`runes`（突袭/词条加成）、`predefines`（预置装置/干员）、`routes`（路线）及 `waves`（波次）。
- **敌方数据**：
  - 详细属性数据库：`levels/enemydata/enemy_database.json`（需读取全部 `m_defined` 属性，含 `hpRecoveryPerSec`、`talentBlackboard` 如狂暴宿主持续掉血 `periodic_damage.damage`、`skills` 等，并合并关卡 `enemyDbRefs[].overwrittenData` 的覆写项）
  - 敌人图鉴/手册：`excel/enemy_handbook_table.json`（伤害类型 `damageType`、特殊能力描述）
- **干员与技能数据**：
  - 干员表：`excel/character_table.json`（各精英阶段 `phases[].attributesKeyFrames`、潜能 `potentialRanks`、天赋 `talents`、特性 `trait`、召唤物 `token_*`）
  - 技能表：`excel/skill_table.json`（各等级倍率/技力/持续时间/范围 `rangeId`、触发类型 `skillType`: `AUTO`/`MANUAL`/`PASSIVE`、回复类型 `spType`）
  - 攻击范围表：`excel/range_table.json`

# 明日方舟百科

[PRTS](https://prts.wiki) 使用 MediaWiki 构建，API 端点为 [PRTS API](https://prts.wiki/api.php)。

# 队伍编排与当前干员练度

- 最多可以携带 **12** 个干员。
- 个人干员箱与解析缓存统一存放于顶层 `user/` 目录：
  - 原始导出：`user/Arknights_OperBox_Export.json`（及可选 `.md` / `.csv`）。
  - 全量解析缓存：`user/owned_operators_full.json`、`user/owned_operators_summary.txt`。
- **读取注意**：
  - `user/Arknights_OperBox_Export.json` 包含 **UTF-8 BOM**，Python 读取必须使用 `encoding="utf-8-sig"`。
  - 导出文件包含 `id`、`name`、`elite`、`level`、`own`、`potential`、`rarity`，**不含技能等级与模组信息**；设计攻略时须同时按技能 7 级和保守 4 级校核，不依赖专三或模组。
  - 每次新对话先检查 `user/Arknights_OperBox_Export.json` 修改时间/校验值（`user/owned_operators_full.json` 含 `source_meta` 记录 sha256），若已更新须运行 `uv run python -B src/artificial_nights/data/extract.py --box` 重建 `user/` 下缓存。

# MAA 作业示例与格式规范

- 参考模板：`template/homework.jsonc`（完整字段说明）、`template/homework_minimal.json`（标准 JSON 最小骨架）；本地已生成的成品存放在 `homework/`（不纳入 Git 跟踪）。
- 最终生成的文件必须保存为标准 `json` 格式至 `homework/<关卡>.json`，**严禁注释或尾逗号**，MAA 不支持 `jsonc`。
- 字段规范：
  - `stage_name`：使用唯一关卡 code（如 `"6-1"`、`"6-2"`）。
  - `minimum_required`：`"v6.7.0"`。
  - `difficulty`：`1` 仅普通、`2` 仅突袭、`3` 普通与突袭通用。
  - **`doc` 与 `SpeedUp` 规范**：
    - 顶层 `doc` 填写 `title` 与 `details` 简述核心思路；**每条 `action`（含 `SpeedUp`、`Deploy`、`Retreat`、`SkillDaemon` 等）均应模仿早期作业附带简洁的 `"doc"` 说明**（关键步骤可按需加 `"doc_color"`）。
    - 在不影响稳定性的前提下，**优先在 `actions` 开头加入 `{"type": "SpeedUp", "doc": "开启二倍速"}`**，尽量全程二倍速通关。
  - **`skill_usage` 避坑规范**：
    - `AUTO` 全自动触发技能（如圣聆初雪 2 技能、塞雷娅 2 技能、斩业星熊 1/2 技能、艾雅法拉 2 技能、末药 1 技能、煌 2 技能）**必须填 `0`**；特别是**可手动关闭的永续自动技能（如圣聆初雪 S2）**，若填 `1` 会导致 MAA 误触关闭技能。
    - 切换形态型技能若全程保持初始形态（如丰川祥子 2 技能默认钢琴）填 **`0`**。
    - 好了就开的手动技能（如桃金娘 1 技能、极境 1 技能、白面鸮 2 技能、蕾缪安 2 技能）填 **`1`**；但**禁止对 `skill_usage: 1` 的手动干员再写显式 `Skill` 动作**（需精准开一次时，须初始设为 `0` → 显式 `Skill` → `SkillUsage: 1` 交回挂机）。
    - 仅用于触发编队被动天赋不上场的干员（如德克萨斯初始费用天赋）可放入 `opers`（`skill_usage: 0`）且不写入 `actions`。
  - **`requirements` 保留与填写规范**：
    - 从作业站下载的作业**完整保留**原始 `opers[].requirements` 字段，不得删改；
    - 本地自生成作业同样在每个 `opers` 条目中**保留 `requirements` 字段**，按当前个人干员箱（`user/Arknights_OperBox_Export.json`）与仿真结果准确填写 `elite`、`level`（及依赖减费潜能时的 `potential`），严格不超过个人干员箱实际练度；因干员箱导出不含技能等级与模组信息，未获用户确认时**不要填写 `skill_level`（尤其是专精）或 `module`/`module_level`**，避免误拦截 MAA 自动编队。

# MAA 坐标映射（已通过实机截图与 6-1/6-2 通关验证）

- **MAA 坐标 `[x, y]`**：`(x, y) = (列, 行)`，从 `0` 开始，原点 `(0, 0)` 在**左上角**，`x` 向右递增，`y` 向下递增。
- **地图网格 `mapData.map[y][x]`**：**直接对应 MAA `[x, y]`，不要翻转**。
  - 地块校验：`tiles[mapData.map[y][x]]` 的 `buildableType` 必须与干员 `position` 一致——`MELEE`（近战位，如 `tile_road`）或 `RANGED`（高台位，如 `tile_wall`）；`tile_floor`、`tile_forbidden` 不可部署。
- **敌人路线 `routes`（关键易错点！）**：
  - 关卡 JSON 中 `routes[].startPosition`、`endPosition`、`checkpoints[].position` 的 `{"row": r, "col": c}` 使用 Unity 坐标系（**`row = 0` 在最底行，`row = rows - 1` 在最顶行**）。
  - 换算为 MAA 坐标必须做垂直翻转：**`MAA x = col`，`MAA y = (rows - 1) - row`**。
  - 自检方法：换算后的 `startPosition` 必落在 `tile_start`/`tile_flystart`，`endPosition` 必落在 `tile_end`。
- **攻击/治疗范围 `range_table.json` 旋转换算**（原始 `(col, row)` 默认朝右，MAA `y` 轴向下）：
  - `Right`: `(dx, dy) = (col, -row)`
  - `Left`: `(dx, dy) = (-col, row)`
  - `Up`: `(dx, dy) = (row, -col)`
  - `Down`: `(dx, dy) = (-row, col)`
- **移动与等待时间**：
  - 检查点类型为 `WAIT_FOR_SECONDS` 时，敌人在上一个检查点原地等待 `time` 秒（其 `position` 占位为 `(0,0)`，不是坐标），时间轴必须计入。
  - 敌人实际移速 = `moveSpeed × options.moveMultiplier`（通常为 `0.5`）；多段路径按 `passableMask == "ALL"` 地块 BFS 展开。
- 可在 https://map.ark-nights.com/areas 辅助查看地图（设置中“坐标展示”选“MAA”）。

# 工作区目录分层规范

```text
ArtificialNights/
├── AGENTS.md                       # AI Agent 规则、首次配置检查与四步工作流
├── README.md                       # 项目说明与首次使用引导
├── LICENSE                         # MIT 开源协议
├── .gitignore                      # 忽略 user/、homework/、temp/ 与 Python 缓存/虚拟环境
├── .python-version                 # Python 版本声明（3.13）
├── pyproject.toml                  # 项目元数据与依赖配置（uv / Python >=3.13）
├── uv.lock                         # uv 依赖锁文件
├── doc/                            # [只读/不可变] 按主题拆分的知识库（先读 README.md 目录，按需读取章节）
│   ├── README.md                   # 知识库总目录索引
│   ├── arknights/                  # 明日方舟本体机制章节
│   └── maa/                        # MAA 作业与运行期机制章节
├── template/                       # [只读/不可变] 通用配置与 MAA 作业模板
│   ├── config.example.json         # user/config.json 配置模板
│   ├── homework.jsonc              # MAA 作业完整字段注释参考
│   └── homework_minimal.json       # MAA 作业标准 JSON 最小合法骨架
├── src/
│   └── artificial_nights/          # [只读/不可变] 核心 Python 包、作业站检索与四步工具链
│       ├── __init__.py             # 根包入口（导出默认路径常量与个人配置/干员箱读取接口）
│       ├── user.py                 # 跨模块共用的默认路径常量与个人配置/干员箱/解析缓存读取工具（WORKSPACE、load_user_config 等）
│       ├── data/                   # Step 1：关卡数据规范、名称解析与提取工具子包（__init__.py 统一导出对外入口）
│       │   ├── __init__.py         # 对外公开入口（stage / stage_resolver 与按需延迟导出的 extract 接口）
│       │   ├── extract.py          # Step 1：环境自检、干员箱与关卡数据提取
│       │   ├── stage.py            # 通用 temp/homework/<关卡> 目录规范、动态预置装置/元数据与 runes 解析
│       │   └── stage_resolver.py   # 通用关卡名称解析（本地 stage_table.json 与多层匹配，默认 local）
│       ├── prts_plus/              # Step 0：MAA 作业站（prts.maa.plus）关卡解析与作业检索下载子包
│       │   ├── __init__.py         # 对外公开入口（common 与按需延迟导出的 client 接口）
│       │   ├── common.py           # 子包公用常量、PrtsPlusError 异常与 HTTP JSON 请求辅助函数
│       │   └── client.py           # Step 0：MAA 作业站客户端、关卡解析、干员箱/requirements 核验与 CLI 入口
│       ├── analyze_stage.py        # Step 2：波次时间轴、咽喉与远程安全位分析
│       ├── simulator/              # Step 3：战斗仿真引擎子包（__init__.py 统一导出对外入口）
│       │   ├── __init__.py         # 对外公开入口（StageContext、run_sim、run_stress_matrix、OperatorHook 等）
│       │   ├── core.py             # Step 3：离散时间战斗仿真与 SkillDaemon 压测引擎核心
│       │   ├── damage.py           # 物理/法术伤害与敌方有效法抗计算工具
│       │   ├── faction.py          # 干员阵营/势力判定工具（罗德岛/拉特兰等）
│       │   ├── hook.py             # 干员增量行为钩子基类与静态注册/查询方法（OperatorHook.get / register）
│       │   ├── operator/           # 按干员拆分的增量行为钩子实现（__init__.py 统一导入）
│       │   ├── profession.py       # 干员职业/子职业映射与文本提取
│       │   ├── skill.py            # 全干员数据驱动技能画像解析
│       │   ├── talent.py           # 全干员数据驱动天赋画像与黑板解析
│       │   └── util.py             # 干员数据驱动通用基础工具（黑板查询与攻击范围延伸）
│       └── validate_homework.py    # Step 4：MAA 作业静态合规校验
├── homework/                       # [本地生成 / 已 gitignore] 已验证通过的 MAA 作业成品
├── user/                           # [本地个人 / 已 gitignore] 个人配置、MAA 干员箱导出与解析缓存
└── temp/                           # [本地临时 / 已 gitignore] 分类临时工作区
    ├── homework/<关卡名称>/        # 单关目录（如 temp/homework/9-12），单文件固定命名便于跨关复用
    │   ├── level.json              # 主关卡地图与波次 JSON（若突袭有独立地图则另存 level_cm.json）
    │   ├── enemies.json            # 敌方属性与机制 JSON
    │   ├── meta.json               # 预置装置、特殊地块与关卡元信息 JSON
    │   ├── summary.md              # Markdown 格式关卡摘要（高可读性）
    │   ├── scripts/                # 单关仿真、调优与验证脚本
    │   ├── prts_plus/              # 从 MAA 作业站下载的该关候选作业 JSON
    │   └── misc/                   # 该关难以归类的临时文件（如 temp/homework/9-12/misc）
    └── misc/                       # 跨关卡通用临时文件（如 upgrade_targets.json）
```

- **`template/`、`doc/` 与 `src/artificial_nights/`（可复用的通用资产与工具链，运行期只读、严禁写入个人数据或缓存）**：
  - `template/config.example.json`：个人配置示例模板（复制为 `user/config.json` 后填入本地路径）
  - `template/homework.jsonc`：MAA 作业完整字段参考模板
  - `template/homework_minimal.json`：标准 JSON 最小合法骨架（无注释）
  - `doc/README.md`：知识库总目录索引（按需定位下方章节文件）
  - `doc/arknights/`：明日方舟本体机制章节（`data_parsing.md`、`map_and_pathing.md`、`combat_and_aggro/README.md`、`special_mechanics/README.md`、`professions/README.md`、`operators/README.md` 及各自子文件）
  - `doc/maa/`：MAA 作业与运行期机制章节（`coordinates_and_box.md`、`homework_spec.md`、`runtime_pitfalls.md`、`stress_testing.md`）
  - `src/artificial_nights/user.py`（并由 `src/artificial_nights/__init__.py` 统一导出）：跨模块共用的工作区根目录（`WORKSPACE`）及默认目录/文件路径常量（`USER_DIR`、`HOMEWORK_DIR`、`TEMP_DIR`、`TEMP_HOMEWORK_DIR`、`TEMP_MISC_DIR`、`DEFAULT_CONFIG_PATH`、`DEFAULT_BOX_PATH`、`DEFAULT_OPS_FULL_PATH`、`DEFAULT_OPS_SUMMARY_PATH`），以及个人配置（`load_user_config`、`resolve_gamedata_dir`、`normalize_gamedata_dir`、`is_placeholder_path`）、MAA 干员箱（`load_operator_box`、`load_owned_operator_box`、`load_owned_operators`）与干员解析缓存（`load_ops_full_data`、`load_ops_db_with_const`、`load_ops_db`）的共用读取接口
  - `src/artificial_nights/data/`（Step 1 关卡数据、名称解析与提取工具子包）：
    - `__init__.py`：统一导出 `stage` 与 `stage_resolver` 公开符号，并按需延迟导出 `extract` 接口，外部文件统一从 `artificial_nights.data` 导入
    - `stage.py`：统一 `temp/homework/<关卡名称>/` 固定文件名路径规范、`meta.json` 预置装置/特殊地块动态加载、`runes` 难度掩码与禁格解析、干员阵营判定的共用底层模块
    - `stage_resolver.py`：通用关卡名称解析模块（默认 `source="local"` 读取本地 `stage_table.json` 与统一多层匹配，`source="prts_plus"` 时按需委托 `prts_plus.client`）
    - `extract.py`：Step 1 通用提取器（`--check-env`、`--box`、`--stage <code|id|name>`、`--core-bb`、`--upgrade`；`--stage` 以固定文件名落盘至 `temp/homework/<关卡名称>/{level.json,enemies.json,meta.json,summary.md}`）
  - `src/artificial_nights/prts_plus/`（Step 0 MAA 作业站 `prts.maa.plus` 关卡解析、检索与下载子包）：
    - `__init__.py`：统一导出 `common` 公开符号，并按需延迟导出 `client` 接口，外部文件统一从 `artificial_nights.prts_plus` 导入
    - `common.py`：子包公用常量（`DEFAULT_BASE_URL`、`DEFAULT_TIMEOUT`、`DEFAULT_USER_AGENT`、`DEFAULT_OUT_DIR`、`VALID_ORDER_BY` 等）、`PrtsPlusError` 异常与 HTTP 客户端/JSON 请求校验辅助函数（`create_http_client`、`request_json`）
    - `client.py`：Step 0 MAA 作业站关卡拉取/解析、检索与下载器（默认使用 `stage_source="prts_plus"`，支持 `--owned-only` 按个人干员箱筛选与 `--download` 拉取含 `actions` 的完整作业，默认归类落盘至 `temp/homework/<关卡名称>/prts_plus/`）
  - `src/artificial_nights/analyze_stage.py`：Step 2 通用波次时间轴、咽喉统计与远程敌人射程安全位分析器（支持直接传入 `temp/homework/<关卡名称>` 或 `level.json` 自动发现 `enemies.json` 与 `meta.json`）
  - `src/artificial_nights/simulator/`（Step 3 战斗仿真引擎子包，不再维护全局互斥的 `SPECIALIZED_OPS`，所有干员均直接消费游戏解包数据）：
    - `util.py`：干员数据驱动通用基础工具（黑板查询 `bb_lookup` 与攻击范围延伸 `extend_range_grids`）
    - `profession.py`：职业/子职业映射、兜底法伤分支判定与描述文本职业提取
    - `talent.py`：天赋黑板查询与数据驱动天赋画像解析（光环、静态面板、坚忍、叠层等）
    - `skill.py`：数据驱动技能画像解析（技能黑板、被动、充能、弹药、持续/瞬发与治疗模式）
    - `damage.py`：物理/法术伤害与敌方有效抗性计算工具
    - `faction.py`：干员阵营/势力判定工具（罗德岛/拉特兰动态识别与旧版缓存兜底）
    - `hook.py` 与 `operator/`：干员增量行为钩子基类（`OperatorHook.get` / `OperatorHook.register`）与按干员拆分的专属钩子实现（`operator/__init__.py` 统一导入）
    - `__init__.py`：统一导出外部脚本与工具常用的公开接口（`StageContext`、`OperatorInstance`、`run_sim`、`run_stress_matrix`、`load_ops_db`、`OperatorHook`、伤害/势力/画像解析函数等），外部文件统一从 `artificial_nights.simulator` 导入
    - `core.py`：通用离散时间战斗仿真引擎与严格 MAA `SkillDaemon` 压测库（动态读取 `meta.json` 预置装置、干员阵营、子职业伤害类型与标准突袭 `runes`，支持 `OperatorHook.register` / `tick_hook` 扩展）
  - `src/artificial_nights/validate_homework.py`：Step 4 通用 MAA 作业静态合规校验器（支持 `--stage-dir temp/homework/<关卡名称>`、`--auto-stage` 与单文件/批量校验 `homework/`，动态读取 `meta.json` 识别全部预置装置）
  - 环境配置位于根目录 `pyproject.toml`、`.python-version` 与 `uv.lock`；推荐使用 `uv run python -B src/artificial_nights/...` 运行（加 `-B` 避免在 `src/artificial_nights/` 生成 `__pycache__`；四步离线工具链仅依赖标准库，未安装 `uv` 时亦可直接 `python -B ...` 运行）。
- **`user/`（个人可变数据：本地路径配置、账号干员箱与派生缓存）**：
  - `user/config.json`：个人本地路径配置（`arknights_gamedata_dir`）
  - `user/Arknights_OperBox_Export.json` / `user/Arknights_OperBox_Export.md`：个人 MAA 干员箱导出
  - `user/owned_operators_full.json` / `user/owned_operators_summary.txt`：由个人干员箱与游戏数据解析生成的全量练度缓存（含 `source_meta` sha256 校验）
- **`homework/`（本地生成的 MAA 作业成品，已 `.gitignore`）**：保存各关最终标准 JSON（如 `homework/<关卡>.json`）。
- **`README.md`**：首次使用环境配置引导（游戏数据仓库 clone、MAA 干员箱导出、自检初始化命令）与日常使用速查。
- **`temp/`（按关卡与类别分层的临时工作区）**：
  - 单关临时数据统一归类至 `temp/homework/<关卡名称>/`（例如 `temp/homework/9-12/`）：单文件固定命名直接置于关卡目录下便于跨关复用——`level.json`（若突袭有独立地图则另存 `level_cm.json`）、`enemies.json`、`meta.json`、`summary.md`（Markdown 格式）；多文件目录保留子文件夹：`scripts/`（仿真/调优/验证脚本）、`prts_plus/`（作业站候选作业）、`misc/`（该关难以归类的临时文件，如 `temp/homework/9-12/misc/`）。
  - 跨关卡/全局临时文件统一放在 `temp/misc/`（如 `temp/misc/upgrade_targets.json`）。通关归档后可随时按关清理。

# 标准攻略与 MAA 作业生成工作流

处理任何新关卡请求（如“怎么打 X-Y”或“给个 X-Y 的作业”）时，优先复用 `src/artificial_nights/` 工具链，遵循 **“先检索 MAA 作业站 → 统一本地校验与模拟 → 无可用现成作业再本地生成”** 的闭环流程：

### Step 0：优先在 MAA 作业站（`prts.maa.plus`）搜索可用作业
1. **默认优先检索作业站**：除非用户明确指定本地生成（例如要求自行排轴、定制配队或禁用在线作业），否则先运行 `uv run python -B src/artificial_nights/prts_plus/client.py <关卡code或名称> --owned-only`（按需加 `--difficulty 2/3`、`--max-missing 0`、`--strict-req`、`--no-mastery`、`--limit 10`；联网请求仅将该单次只读检索/下载命令在沙箱外执行），检索与当前个人干员箱及 `requirements` 练度要求匹配的现成作业。
2. **下载与统一规范校验**：若存在与干员箱、目标难度（普通/突袭）及 `requirements` 练度要求匹配的直接可用作业，使用 `--download 1` 拉取完整作业 JSON（含 `actions`，**完整保留原始 `requirements` 字段**），按与本地生成作业**相同的格式规范**落盘至 `homework/<关卡>.json`，并执行本地数据提取（Step 1）+ 静态合规校验（`validate_homework.py`）+ 本地战斗仿真测试（`simulator.run_stress_matrix`）：
   - **若存在 `requirements` 练度/技能等级/模组门槛**：若精英/等级/潜能明确高于个人干员箱，应优先尝试其他符合练度的候选作业或转本地生成；若仅含干员箱无法核验的技能等级/模组要求，交付时须明确提醒用户核对（或在 MAA 勾选「忽略干员属性要求」）。
   - **若本地模拟测试通过**：直接交付该作业（注明作业站来源 `maa://<id>`、原作者、编队与 `homework/<关卡>.json` 路径），无需重复从零编写。
   - **若本地模拟测试不通过**：保留并交付该下载作业，**明确向用户提示本地模拟测试未通过**，说明未通过的具体表现，并提示**可能是本地模拟工具尚不完善、未覆盖该作业涉及的部分干员机制/专精模组/关卡特殊逻辑，建议用户先在游戏或 MAA 中直接尝试**；同时告知若实机仍无法通过，可继续尝试其他候选作业或转为本地生成。
3. **回退本地生成的条件**：遇到以下任一情况、不存在直接可用的作业站作业时，转入下方 **Step 1 ~ Step 4 本地生成流程**：
   - 网络不可用或作业站接口访问失败；
   - 用户明确指定由本地生成作业；
   - 作业站未找到与当前干员箱、目标难度、`requirements` 练度门槛或附加要求匹配的可用作业。

### Step 1：提取关卡与全量干员真实数据
1. 运行 `uv run python -B src/artificial_nights/data/extract.py --box --stage <关卡code或名称>`（自动读取 `user/config.json` 中的 `arknights_gamedata_dir`），一次性导出：
   - 目标关卡（普通 + 突袭 `#f#`）完整 JSON（`level.json` / 可选 `level_cm.json`）、所有敌人完整属性（`enemies.json`，含 `hpRecoveryPerSec`、`talentBlackboard`、`overwrittenData`、`damageType`、`rangeRadius`）、预置装置与特殊地块结构化元数据（`meta.json`）以及 Markdown 格式关卡摘要（`summary.md`，含 MAA 坐标 ASCII 地图、地块、已翻转路线与波次），以固定文件名落盘至 `temp/homework/<关卡名称>/`。
   - 若 `user/Arknights_OperBox_Export.json` 有更新或缓存版本升级，自动重建 `user/owned_operators_full.json`（含干员阵营 `factions` 与 `game_const.subProfessionDamageTypePairs`）与 `user/owned_operators_summary.txt`（无变更则自动跳过并复用缓存）。
2. 若读取外部游戏数据目录需要跳过沙箱，只将**单次只读提取命令**在沙箱外运行；后续全部时间轴分析、战斗模拟、作业校验均读取 `user/`、`doc/`、`template/`、`src/` 与 `temp/` 文件在沙箱内完成。
3. **强制纪律**：配队前必须以 `user/owned_operators_full.json` / `user/owned_operators_summary.txt` 中当前账号的真实高练度干员为第一依据，绝不凭内置记忆臆测，也不局限或偏向于 `doc/arknights/operators/README.md` 中的预设干员名单（该文档仅作特殊机制与预设协同参考）。

### Step 2：关卡波次、咽喉与仇恨分析
1. 运行 `uv run python -B src/artificial_nights/analyze_stage.py temp/homework/<关卡名称>`（或显式传入 `level.json` 与 `enemies.json`），统计总敌人数、分路构成、高流量咽喉以及各波敌人到达关键咽喉与蓝门的时刻。
2. 按需查阅 `doc/arknights/` 核查特殊敌人机制（自回血、狂暴宿主持续掉血、高甲低抗、高抗低甲、飞行单位、精英罚站、突袭词条 `runes` 等）；编写与压测作业时按需查阅 `doc/maa/`。
3. **远程敌人射程与仇恨核查**：查看分析器输出的远程敌人欧氏距离覆盖矩阵，通过**绝对安全位**、**后部署承伤位吸仇恨**与**奶量覆盖**，确保产费先锋与脆皮高台绝不暴毙。

### Step 3：配队设计与离散时间战斗模拟
1. 配队策略：
   - **以当前账号干员箱实际高练度干员为优先**，结合关卡敌人抗性/护甲/空中/机制需求自由选人，优先构建**摆完挂机（`SkillDaemon`）**阵型，避免依赖极限卡轴或脆弱手操。
   - 尽量让一套阵型**同时通关普通与突袭（`difficulty: 3`）**（兼顾突袭的部署上限变化或敌方强化）。
   - `doc/arknights/operators/README.md`（及 `doc/arknights/professions/README.md`）中保留的职业特性、预设协同组合与避坑提示可按需参考（若账号中存在更优或更高练度的非预设干员，应直接选用并依靠 `simulator` 通用分支引擎或轻量补充逻辑进行仿真验证）。
2. 在 `temp/homework/<关卡名称>/scripts/` 中编写单关仿真脚本，从 `artificial_nights.simulator` 导入公开方法（如 `from artificial_nights.simulator import StageContext, run_sim, run_stress_matrix`，可直接 `StageContext("temp/homework/<关卡名称>")` 自动加载 `level.json`、`enemies.json` 与 `meta.json`，标准突袭词条 `runes` 默认自动生效，仅按需为全新特殊机制补充 `enemy_modifier` 或 `tick_hook`），运行离散时间战斗仿真与严格 MAA `SkillDaemon` 压测；难以归类的单关临时文件放入 `temp/homework/<关卡名称>/misc/`。
3. **四档及延迟压测标准（本地自生成作业强制全过）**：同时仿真 **普通 Lv7、普通 Lv4、突袭 Lv7、突袭 Lv4**（并叠加 `action_lag`、`click_delay` 与等长路径平局分歧），全部达到 **100% 击杀、0 漏怪、0 阵亡** 且不依赖一次性复活/锁血兜底；本地自生成作业若有任何一档失败，必须调整站位、顺序或配队复测直到全过（作业站下载的作业若本地模拟未通过，则按 Step 0 提示可能因模拟工具未覆盖所致并建议用户先尝试）。

### Step 4：生成与自动化校验 MAA 作业
1. 参照 `template/homework_minimal.json` 生成 `homework/<关卡>.json`（标准 JSON，无注释）；作业站下载的作业亦保存至 `homework/<关卡>.json` 并复用同一校验流程。
2. 运行 `uv run python -B src/artificial_nights/validate_homework.py homework/<关卡>.json --stage-dir temp/homework/<关卡名称>`（或显式传入 `--level` / `--cm-level`）执行静态合规校验，并在 `temp/homework/<关卡名称>/scripts/` 中直接解析 `homework/<关卡>.json` 经 `simulator.run_stress_matrix` 复跑四档压测，确认 0 漏怪 0 阵亡（下载作业未通过本地仿真时按 Step 0 规则如实提示）。
3. 向用户交付清晰攻略（关卡要点、MAA 坐标 ASCII 站位图、编队与技能表、部署顺序；若来自作业站则注明 `maa://<id>` 与原作者及本地仿真状态）及 `homework/<关卡>.json` 文件路径。

# 注意事项

- 对于**所有**干员，一定要在游戏数据中找到干员的详细信息与对应技能等信息，读取所有干员的信息之后再下定论。
- **技能选择纪律**：决定干员携带哪个技能前，必须核查该干员**全部已解锁技能（S1/S2/S3）**的真实数值、回复类型、覆盖率与机制，**最好对比各技能的实战 DPS（含爆发期与真空期）及关卡机制契合度**后再做决定，不要凭习惯默认只用单一技能。
- 模型内置的知识是不可靠的、过时的，游戏数据中才是真实数据（尤其是 2025/2026 年实装的新干员与异格干员）。
