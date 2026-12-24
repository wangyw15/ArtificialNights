#!/usr/bin/env python3
"""干员职业/子职业映射、兜底法伤分支判定与描述文本职业提取。"""

# 仅在旧版 v1 干员缓存缺少 game_const.subProfessionDamageTypePairs 时的兜底集合
LEGACY_ARTS_SUBPROFS: set[str] = {
    "slower",
    "artsfghter",
    "mystic",
    "chain",
    "phalanx",
    "splashcaster",
    "blastcaster",
    "corecaster",
    "funnel",
    "primcaster",
    "soulcaster",
    "underminer",
    "blessing",
    "summoner",
    "ritualist",
    "incantationmedic",
    "primguard",
}

PROFESSION_CN_MAP: dict[str, str] = {
    "先锋": "PIONEER",
    "近卫": "WARRIOR",
    "重装": "TANK",
    "狙击": "SNIPER",
    "术师": "CASTER",
    "医疗": "MEDIC",
    "辅助": "SUPPORT",
    "特种": "SPECIAL",
}


def extract_professions(text: str) -> list[str]:
    """从天赋/技能描述文本中提取目标职业代码列表。"""
    profs: list[str] = []
    for cn, code in PROFESSION_CN_MAP.items():
        if f"【{cn}】" in text or f"{cn}干员" in text or f"{cn}职业" in text:
            profs.append(code)
    return profs
