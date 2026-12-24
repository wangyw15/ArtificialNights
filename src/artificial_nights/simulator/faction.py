#!/usr/bin/env python3
"""干员阵营/势力判定工具（罗德岛/拉特兰动态阵营识别与旧版缓存兜底）。"""

from typing import Any

try:
    from artificial_nights.stage_data import op_has_faction
except ImportError:
    from stage_data import op_has_faction

# 仅在旧版 v1 干员缓存缺少 factions/nationId 字段时的兜底名单；新版缓存优先通过 op_has_faction 动态判定
_LEGACY_RHODES_ISLAND_OPS = {
    "阿米娅",
    "凯尔希·思衡托",
    "煌",
    "迷迭香",
    "白面鸮",
    "末药",
    "桃金娘",
    "极境",
    "卡缇",
    "米格鲁",
    "芬",
    "克洛丝",
    "炎熔",
    "芙蓉",
    "斑点",
    "史尔特尔",
    "予愿安洁莉娜",
}

_LEGACY_LATERANO_OPS = {
    "蕾缪安",
    "能天使",
    "送葬人",
    "安比尔",
    "莫斯提马",
    "菲亚梅塔",
    "空弦",
    "塑心",
    "阿尔图罗",
    "圣约送葬人",
    "隐现",
    "见行者",
    "空构",
}


def is_rhodes_island(op_data: dict[str, Any] | None) -> bool:
    """判定干员是否归属罗德岛阵营。"""
    if not isinstance(op_data, dict):
        return False
    if "factions" in op_data or "nationId" in op_data or "mainPower" in op_data:
        return op_has_faction(op_data, "rhodes")
    return op_data.get("name") in _LEGACY_RHODES_ISLAND_OPS


def is_laterano(op_data: dict[str, Any] | None) -> bool:
    """判定干员是否归属拉特兰阵营。"""
    if not isinstance(op_data, dict):
        return False
    if "factions" in op_data or "nationId" in op_data or "mainPower" in op_data:
        return op_has_faction(op_data, "laterano")
    return op_data.get("name") in _LEGACY_LATERANO_OPS
