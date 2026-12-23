# MAA 坐标系与干员箱导出规范

> 返回目录：[MAA 作业与运行期机制知识库](./README.md) | [知识库总目录](../README.md)

## 1. MAA 坐标约定
- **MAA 坐标 `[x, y]`** = `(列, 行)`，0 起始，原点 `(0, 0)` 在**左上角**，`x` 向右递增，`y` 向下递增。
- 与游戏关卡 JSON 中 `mapData.map[y][x]` 直接对应，**无需翻转**。
- 若需将关卡 JSON 中的 Unity 坐标系（`routes`、`predefines`）或 `range_table.json` 攻击范围换算到 MAA 坐标，参见 [地图网格、坐标系与寻路规则](../arknights/map_and_pathing.md)。

## 2. MAA 干员箱导出与练度缓存
- 个人干员箱通过 **MAA → 小工具 → 干员识别 → 导出到 JSON** 生成，保存于 `user/Arknights_OperBox_Export.json`。
- 该文件包含 **UTF-8 BOM**，Python 读取时必须使用 `encoding="utf-8-sig"`。
- 导出文件仅含 `id`、`name`、`elite`、`level`、`own`、`potential`、`rarity`，**不含技能等级与模组信息**，因此 MAA 作业攻略必须同时兼容 **技能 7 级与保守 4 级**，不依赖专三或模组。
- 解析缓存位于 `user/owned_operators_full.json`（含 `source_meta` 记录导出文件的 `mtime` 与 `sha256`）及 `user/owned_operators_summary.txt`。每次新任务先比对 `user/Arknights_OperBox_Export.json`，一致则直接复用，变更则执行 `uv run python -B src/artificial_nights/extract_data.py --box` 重建。
