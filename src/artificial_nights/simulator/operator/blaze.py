#!/usr/bin/env python3
"""煌 (char_017_huang) 增量行为钩子。"""

from __future__ import annotations

from ..hook import OperatorHook


class BlazeHook(OperatorHook):
    """煌 (char_017_huang)：仅补充 T0 紧急除颤（<25% 血量回血并锁血 3 秒）。"""

    @property
    def name(self) -> str:
        return "煌"

    @property
    def char_id(self) -> str:
        return "char_017_huang"

    def on_damage_taken(self, op, dmg, dmg_type, attacker, ops_alive, reflect_ranged):
        if (
            op.hp > 0
            and op.hp < op.max_hp * op._talent_bb("hp_ratio", 0.25, 0)
            and not op.huang_revive_used
        ):
            op.huang_revive_used = True
            heal_r = op._talent_bb("huang_t_1[heal].hp_ratio", 0.5, 0)
            op.hp = min(op.max_hp, op.hp + op.max_hp * heal_r)
            op.huang_lock_t = op._talent_bb("huang_t_1[lock].duration", 3.0, 0)
        if op.huang_lock_t > 0:
            lock_min = op._talent_bb("huang_t_1[lock].min_hp_ratio", 0.5, 0)
            op.hp = max(op.hp, op.max_hp * lock_min)
