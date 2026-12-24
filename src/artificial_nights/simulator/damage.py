#!/usr/bin/env python3
"""战斗伤害与敌方有效抗性计算工具（物理伤害、法术伤害与法抗削弱/穿透）。"""

from typing import Any


def physical_damage(attack: float, defense: float) -> float:
    """计算物理伤害（受 5% 抛光保底约束）。"""
    return max(attack * 0.05, attack - max(0.0, defense))


def arts_damage(attack: float, resistance: float) -> float:
    """计算法术伤害（受 5% 抛光保底约束）。"""
    return max(attack * 0.05, attack * (1.0 - max(0.0, resistance) / 100.0))


def effective_enemy_resistance(
    enemy: dict[str, Any], resistance_penetration_fixed: float = 0.0
) -> float:
    """计算敌方在固定无视法抗与法抗削弱后的有效法术抗性。"""
    base = max(0.0, float(enemy["res"]) - float(resistance_penetration_fixed))
    debuff = float(enemy["res_debuff_val"]) if enemy["res_debuff_t"] > 0 else 0.0
    return base * (1.0 - debuff)
