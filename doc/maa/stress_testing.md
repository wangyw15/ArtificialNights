# 四档及极限压测通关标准

> 返回目录：[MAA 作业与运行期机制知识库](./README.md) | [知识库总目录](../README.md)

一个作业定稿前，必须**直接解析最终生成的 `homework/<关卡>.json`** 通过以下检验：

## 1. 静态合规（`src/artificial_nights/validate_homework.py`）
- JSON 语法合法、编队 `<= 12`、全员已拥有且技能已解锁；
- `AUTO` 技能 `skill_usage == 0`；
- 坐标合法且 `buildableType` 匹配、避开突袭 `global_forbid_location` 禁用地块；
- 无重叠/重复部署、同屏人数 `<= 普通与突袭双上限`。

## 2. 四档基础仿真（`sim_core.run_stress_matrix`）
- **普通 Lv7、普通 Lv4、突袭 Lv7、突袭 Lv4**（绝境作战 H 关无突袭时传 `cms=(False,)`）全部达到 **100% 击杀、0 漏怪、0 阵亡**；
- 不依赖一次性免死/复活（圣聆初雪复生、斩业星熊我执、煌锁血）兜底。

## 3. 鲁棒性压测
- `action_lag`（`0.0s ~ 1.5s`）与盲开 `click_delay`（`0.2s ~ 2.6s`）扫描全过，并建议加测 `strict_daemon_manual=True`（验证前置部署期不依赖非先锋手动技能救急）；
- 若存在远程敌人，同时通过原始 `rangeRadius`（`ranged_pad=0.0`）与碰撞体保守补偿（`ranged_pad=0.35`）双口径压测；
- 若存在等长岔路，双寻路偏好全过；
- 若关卡含多波次长等待（`maxTimeWaitingForNextWave >= 60s`，如 MT-9 或剿灭），仿真需相应调大 `max_t`（如 `650s+`），避免提前截断漏测后期波次；
- 关键机制保守降级压测（例如：艾雅法拉随机初技力按最低 `7` 算、迷迭香忽略随机晕眩按 `0%` 算、斩业星熊 S1 按不反伤远程算、凯尔希·思衡托 S2 测零溅射极限、拉特兰通缉测严格连续 8s 离开即清零）。
