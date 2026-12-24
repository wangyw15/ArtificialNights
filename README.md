# ArtificialNights

基于**明日方舟数据**、**个人 MAA 干员列表**，由 AI 生成**MAA 作业**。

---

## 环境要求

- **Python 3.13+**（推荐使用 **[uv](https://docs.astral.sh/uv/)** 依据 [pyproject.toml](pyproject.toml) / [uv.lock](uv.lock) 管理虚拟环境与依赖；核心四步离线工具链仅依赖标准库，亦可直接用 Python 运行）
- **[MAA (MaaAssistantArknights)](https://github.com/MaaAssistantArknights/MaaAssistantArknights)**（用于导出干员箱并导入运行生成的作业 JSON）
- **支持 `AGENTS.md` 的 AI Coding Agent**（如 Antigravity、Claude Code、Codex、Cursor 等）

---

## 首次使用：环境配置引导

克隆本仓库后，请按以下 **3 步**完成本地个人环境准备（若直接向 AI Agent 发起提问，Agent 也会按 [AGENTS.md](AGENTS.md) 自动执行环境自检并逐步引导配置）：

### 第 1 步：准备明日方舟 `gamedata` 数据并配置 `user/config.json`

本工具仅依赖国服 `gamedata` 目录下的 `excel/` 与 `levels/`，**支持任意数据来源**。常见获取方式（任选其一，建议加 `--depth 1` 减少下载体积）：

- **来源 A（`Kengxxiao/ArknightsGameData`，`gamedata` 位于 `zh_CN/gamedata`）**：
  ```bash
  git clone --depth 1 https://github.com/Kengxxiao/ArknightsGameData.git
  ```
- **来源 B（`ArknightsAssets/ArknightsGamedata`，`gamedata` 位于 `cn/gamedata`）**：
  ```bash
  git clone --depth 1 https://github.com/ArknightsAssets/ArknightsGamedata.git
  ```
- **其他来源**：任意自行解包、镜像下载，或使用 `git sparse-checkout` 仅检出 `excel/` 与 `levels/` 的目录均可。

新建 `user/` 目录并将模板 [template/config.example.json](template/config.example.json) 复制为 `user/config.json`，把 `arknights_gamedata_dir` 指向本地 `gamedata` 根目录（Windows 路径在 JSON 中请使用 `\\` 或 `/`）：

```json
{
  "arknights_gamedata_dir": "D:\\Project\\ArknightsGameData\\zh_CN\\gamedata"
}
```

> 提示：使用 `ArknightsAssets/ArknightsGamedata` 时指向 `.../ArknightsGamedata/cn/gamedata`；使用其他来源时填写直接包含 `excel/` 与 `levels/` 的目录路径即可。

### 第 2 步：通过 MAA 导出个人干员列表

1. 打开 **MAA**，进入 **小工具 → 干员识别**，识别完成后点击 **导出到 JSON**。
2. 将导出的 `Arknights_OperBox_Export.json` 保存到：
   ```text
   user/Arknights_OperBox_Export.json
   ```
3. 日后练度更新或抽到新干员时，重新导出覆盖该文件即可，工具会自动通过 `sha256` 检测变更并重建缓存。

### 第 3 步：运行环境自检并初始化缓存

```bash
# 0.（推荐）同步 uv 虚拟环境与依赖
uv sync

# 1. 检查个人配置、干员箱及本地 gamedata 核心表可读性
uv run python -B src/artificial_nights/data/extract.py --check-env --verify-gamedata

# 2. 解析个人干员箱，生成 user/owned_operators_full.json 与 user/owned_operators_summary.txt
uv run python -B src/artificial_nights/data/extract.py --box
```

看到 `[READY]` 即表示配置完成。

> 提示：核心四步离线工具链仅依赖 Python 标准库；如未使用 `uv`，可将上述命令前的 `uv run ` 省略，直接运行 `python -B src/artificial_nights/...`。

---

## 使用方式

### 1. 配合 AI Agent 自动制作攻略与作业

环境就绪后，直接向 AI Agent 提问即可，例如：
- `帮我打一下 6-6，生成普通和突袭通用的 MAA 作业`
- `怎么用我的 box 挂机打过灰石剧场？`

Agent 会严格按照 [AGENTS.md](AGENTS.md) 中的工作流执行：**优先在 MAA 作业站检索**与个人干员箱匹配的现成作业，并用本地工具进行静态校验与战斗仿真（若下载作业未通过本地模拟，会明确提示可能受限于模拟工具覆盖范围并建议先实机尝试）；若网络不可用、无直接可用作业或你指定本地生成，则自动提取真实关卡数据、分析波次与远程仇恨、运行四档及延迟压测，在 `homework/<关卡>.json` 生成可直接导入 MAA 的标准 JSON 作业。

### 2. 独立使用命令行工具链

```bash
# 优先从 MAA 作业站（prts.maa.plus）按个人干员箱检索并下载指定关卡作业
uv run python -B src/artificial_nights/prts_plus/client.py 6-5 --owned-only --download 1

# 环境自检（仅检查工作区内配置、干员箱与缓存状态）
uv run python -B src/artificial_nights/data/extract.py --check-env

# 同步个人干员箱缓存 + 提取指定关卡（含普通与突袭 #f#）至 temp/homework/<关卡名称>/
uv run python -B src/artificial_nights/data/extract.py --box --stage 6-5

# 查看指定干员在当前练度下的详细技能数值与黑板参数
uv run python -B src/artificial_nights/data/extract.py --core-bb 圣聆初雪 斩业星熊

# 分析关卡波次时间轴、高流量咽喉与远程敌人安全位
uv run python -B src/artificial_nights/analyze_stage.py temp/homework/6-5

# 批量校验 homework/ 下所有 MAA 作业的静态合规性（加 --auto-stage 自动关联 temp/homework/<关卡名称> 校验地图与预置装置）
uv run python -B src/artificial_nights/validate_homework.py --auto-stage
```

---

## 目录结构

```text
ArtificialNights/
├── AGENTS.md                       # AI Agent 规则、首次配置检查与四步工作流
├── README.md                       # 项目说明与首次使用引导
├── pyproject.toml                  # 项目元数据与依赖配置（uv / Python >=3.13）
├── .python-version                 # Python 版本声明（3.13）
├── uv.lock                         # uv 依赖锁文件
├── src/artificial_nights/          # 核心 Python 包、作业站检索与四步工具链
├── doc/                            # 明日方舟本体机制与 MAA 知识库
├── template/                       # 通用配置与 MAA 作业模板
├── user/                           # [已忽略] 个人配置、MAA 干员箱导出与解析缓存
├── homework/                       # [已忽略] 本地生成的 MAA 作业成品
└── temp/                           # [已忽略] 按关卡分类的临时提取数据与仿真脚本
    ├── homework/<关卡名称>/        # 单关目录（level.json / enemies.json / meta.json / summary.md / scripts / prts_plus / misc）
    └── misc/                       # 跨关卡通用临时文件
```

---

## 实际依赖的 `gamedata` 文件清单

如希望精简拉取本地数据，只需保证 `arknights_gamedata_dir` 下包含以下文件即可（无需 `story/` 或外服目录）：

- `excel/character_table.json`
- `excel/skill_table.json`
- `excel/range_table.json`
- `excel/stage_table.json`
- `excel/enemy_handbook_table.json`
- `excel/gamedata_const.json`（可选，用于动态解析子职业伤害类型等全局常量）
- `excel/campaign_table.json`（可选，仅剿灭关卡）
- `levels/enemydata/enemy_database.json`
- `levels/<levelId>.json`（对应主线、支线、剿灭或活动关卡）

---

## 核心特性

- **作业站优先 + 本地生成兜底**：优先通过 `prts_plus/client.py` 在 MAA 作业站（`prts.maa.plus`）按个人干员箱检索可用作业，并与本地生成作业执行同一套静态合规校验与本地仿真测试（未通过本地仿真时如实提示可能因模拟器未覆盖并建议先尝试）；网络不可用、无匹配作业或用户指定生成时无缝回退本地四步闭环生成。
- **真实游戏数据驱动**：直接读取解包 `gamedata`（`excel/` 与 `levels/`）及个人干员箱导出，精确计算属性插值、潜能加成、天赋、攻击范围与技能黑板数值，不凭记忆臆测新/异格干员机制。
- **任意数据源兼容**：根目录直接面向 `gamedata`（包含 `excel/` 与 `levels/`），兼容 `Kengxxiao/ArknightsGameData`、`ArknightsAssets/ArknightsGamedata` 及其他解包或精简检出源；关卡名解析由 `data/stage_resolver.py`（本地 `stage_table.json`，默认）与 `prts_plus/client.py`（作业站 `/arknights/level`）协同支持。
- **完整自动化工具链（位于 `src/artificial_nights/`，核心离线四步零第三方依赖）**：
  0. `prts_plus/`（`__init__.py`、`common.py`、`client.py`）：MAA 作业站公用 HTTP/异常封装、关卡名解析、按干员箱检索与完整作业下载。
  1. `data/`（`__init__.py`、`stage.py`、`stage_resolver.py`、`extract.py`）：关卡临时目录与动态元数据规范、本地关卡名解析、环境自检、干员箱增量解析（`sha256` 校验）、普通/突袭关卡与预置装置提取。
  2. `analyze_stage.py`：波次精确时间轴、高流量地面咽喉统计、远程敌人欧氏射程安全位分析。
  3. `simulator/`（`__init__.py`、`core.py`、`talent.py`、`skill.py`、`profession.py`、`damage.py`、`faction.py`、`util.py`、`hook.py`、`operator/`）：全干员数据驱动离散时间战斗仿真引擎（直接解析游戏解包天赋/技能黑板与子职业特性，配合按干员拆分的增量行为钩子）与严格 MAA `SkillDaemon` 盲开执行器。
  4. `validate_homework.py`：MAA 作业静态合规校验（JSON 语法、拥有状态、技能解锁、`AUTO` 技能 `skill_usage` 避坑、普通/突袭双部署上限与地块匹配）。
- **高容错摆完挂机压测**：默认覆盖 **普通/突袭 × 技能 Lv7/Lv4 × 操作延迟（`action_lag`）× 盲开点击延迟（`click_delay`）× 等长路径分歧**，不依赖专三或模组。
- **个人数据与通用资产彻底隔离**：所有个人配置与账号干员箱在 `user/`、本地生成的作业在 `homework/`、临时分析文件在 `temp/`，均已通过 `.gitignore` 忽略；`src/`、`doc/` 与 `template/` 仅包含可复用的源码、知识库与模板。

---

## License

本项目采用 [MIT License](LICENSE) 开源。

> 声明：明日方舟相关游戏数据、干员与关卡设定版权归上海鹰角网络科技有限公司所有；本仓库不包含任何游戏解包资产，作业格式适配 [MaaAssistantArknights (MAA)](https://github.com/MaaAssistantArknights/MaaAssistantArknights)。
