#!/usr/bin/env python3
"""干员数据驱动仿真通用基础工具（黑板查询与攻击范围延伸）。"""

from typing import Any


def bb_lookup(
    bb_list: list[dict[str, Any]] | None, key: str, default: float | None = None
) -> float | None:
    """在游戏解包 blackboard 列表中按键查找浮点数值。"""
    for item in bb_list or []:
        if item.get("key") == key and item.get("value") is not None:
            return float(item["value"])
    return default


def extend_range_grids(
    grids: list[tuple[int, int]] | list[list[int]], forward_extend: int
) -> list[tuple[int, int]]:
    """沿默认朝右 (+col) 方向为每一行向前延伸 forward_extend 格（对应 ability_range_forward_extend）。"""
    base = [(int(c), int(r)) for c, r in (grids or [])]
    ext = int(round(forward_extend or 0))
    if ext <= 0 or not base:
        return base
    row_max_col: dict[int, int] = {}
    for c, r in base:
        if r not in row_max_col or c > row_max_col[r]:
            row_max_col[r] = c
    out = list(base)
    seen = set(out)
    for r, max_c in row_max_col.items():
        for step in range(1, ext + 1):
            pt = (max_c + step, r)
            if pt not in seen:
                seen.add(pt)
                out.append(pt)
    return out
