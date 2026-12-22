# 干员机制与 `skill_usage` 档案目录（`data/doc/arknights/operators/`）

> 返回上级目录：[明日方舟本体机制目录](../README.md) | [按职业浏览](../professions/README.md) | [知识库总目录](../../README.md)

> **选人原则（重要）**：配队应始终以当前账号 `user/owned_operators_summary.txt` / `user/owned_operators_full.json` 中的**实际高练度干员**为第一依据，`sim_core.py` 已支持按职业分支与技能 `blackboard` 自动仿真全图鉴任意干员。
> **技能选择纪律**：决定干员携带哪个技能前，必须先确认该干员**全部已解锁技能（S1/S2/S3）**的真实数值、回复方式、覆盖率与特殊机制，**最好对比各技能的 DPS（兼顾爆发与真空期）及关卡需求**后再定案，切勿凭惯性默认只带某一个技能。
> 本目录仅沉淀部分高复杂度机制干员（如永续可关技能、起飞 0 阻挡、形态切换、持续攻击空 A 等）的解包规律与避坑要点，**不构成干员选择倾向或限制**；按职业总览请查阅 [职业目录](../professions/README.md)。

## 协同组合与通用避坑
- [预设协同组合与高风险机制避坑提醒](./synergies_and_pitfalls.md)：爆费铁三角、双法核、起飞双核、反伤法坦防线、攻速光环增益与常见踩坑。

## 已收录干员单文件索引（22 名）

| 职业 | 干员（单文件链接） | 干员 ID | 职业分支 | 常用技能与 `skill_usage` |
| :---: | :--- | :--- | :--- | :--- |
| [先锋](../professions/vanguard.md) | [桃金娘](./char_151_myrtle.md) | `char_151_myrtle` | 执旗手 (`bearer`) | S1 `1` |
| [先锋](../professions/vanguard.md) | [极境](./char_401_elysm.md) | `char_401_elysm` | 执旗手 (`bearer`) | S1 `1` / S2 `1` |
| [先锋](../professions/vanguard.md) | [德克萨斯](./char_102_texas.md) | `char_102_texas` | 尖兵 (`pioneer`) | S2 `1`（常仅编队 `0`） |
| [先锋](../professions/vanguard.md) | [讯使](./char_198_blackd.md) | `char_198_blackd` | 尖兵 (`pioneer`) | S1 `0` |
| [先锋](../professions/vanguard.md) | [可露希尔](./char_4228_closur.md) | `char_4228_closur` | 战术家 (`tactician`) | S1 `0` / S2 `1` / S3 `1` |
| [近卫](../professions/guard.md) | [丰川祥子](./char_4182_oblvns.md) | `char_4182_oblvns` | 领主 (`lord`) | S2 `0` / S3 `1` / S1 `0`或`1` |
| [近卫](../professions/guard.md) | [煌](./char_017_huang.md) | `char_017_huang` | 强攻手 (`centurion`) | S2 `0` |
| [重装](../professions/defender.md) | [斩业星熊](./char_1044_hsgma2.md) | `char_1044_hsgma2` | 驭法铁卫 (`artsprotector`) | S1 `0` / S2 `0` |
| [重装](../professions/defender.md) | [塞雷娅](./char_202_demkni.md) | `char_202_demkni` | 守护者 (`guardian`) | S2 `0` / S1 `0` / S3 `1` |
| [重装](../professions/defender.md) | [卡缇](./char_209_ardign.md) | `char_209_ardign` | 铁卫 (`protector`) | S1 `1` |
| [狙击](../professions/sniper.md) | [蕾缪安](./char_4193_lemuen.md) | `char_4193_lemuen` | 神射手 (`longrange`) | S2 `1` / S3 `1` |
| [狙击](../professions/sniper.md) | [灰烬](./char_456_ash.md) | `char_456_ash` | 速射手 (`fastshot`) | S1 `0` / S2 `1` |
| [狙击](../professions/sniper.md) | [能天使](./char_103_angel.md) | `char_103_angel` | 速射手 (`fastshot`) | S2 `1` / S3 `0` |
| [狙击](../professions/sniper.md) | [迷迭香](./char_391_rosmon.md) | `char_391_rosmon` | 投掷手 (`bombarder`) | S2 `1` / S3 `1` |
| [术师](../professions/caster.md) | [圣聆初雪](./char_1046_sbell2.md) | `char_1046_sbell2` | 阵法术师 (`phalanx`) | S2 `0`（严禁填 `1`） / S3 `1` |
| [术师](../professions/caster.md) | [艾雅法拉](./char_180_amgoat.md) | `char_180_amgoat` | 中坚术师 (`corecaster`) | S2 `0` / S3 `1` |
| [医疗](../professions/medic.md) | [凯尔希·思衡托](./char_1052_kalts2.md) | `char_1052_kalts2` | 守望医疗 (`watchman`) | S1 `1` / S2 `1` / S3 `1` |
| [医疗](../professions/medic.md) | [白面鸮](./char_128_plosis.md) | `char_128_plosis` | 群愈师 (`ringhealer`) | S2 `1` / S1 `1` |
| [医疗](../professions/medic.md) | [末药](./char_117_myrrh.md) | `char_117_myrrh` | 医师 (`physician`) | S1 `0` / S2 `1` |
| [医疗](../professions/medic.md) | [闪灵](./char_147_shining.md) | `char_147_shining` | 医师 (`physician`) | S2 `0` / S3 `1` |
| [特种](../professions/specialist.md) | [予愿安洁莉娜](./char_1015_aglna2.md) | `char_1015_aglna2` | 巡空特种 (`skywalker`) | S2 `1` / S1 `0` / S3 `1` |
| [特种](../professions/specialist.md) | [望](./char_2027_wang.md) | `char_2027_wang` | 陷阱师 (`traper`) | 视手操编排而定 |
