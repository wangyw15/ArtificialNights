#!/usr/bin/env python3
"""闪灵 (char_147_shining) 增量行为钩子。"""

from __future__ import annotations

from ..hook import OperatorHook


class ShiningHook(OperatorHook):
    """闪灵 (char_147_shining)：仅补充 S2 充能治疗附带的屏障吸收与防御增益。"""

    @property
    def name(self) -> str:
        return "闪灵"

    @property
    def char_id(self) -> str:
        return "char_147_shining"

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.skill_idx != 2 or op.charges <= 0:
            return False
        inj = [a for a in sim.alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6]
        if not inj:
            return True
        inj.sort(key=lambda x: x.hp / x.max_hp)
        op.charges -= 1
        a = inj[0]
        sim.heal_ally(op, a, atk_val)
        a.barrier_hp = atk_val * op.bb.get("atk_scale", 0.35)
        a.barrier_def_mul = op.bb.get("def", 0.35)
        a.barrier_t = op.bb.get("duration", 3.0)
        op.atk_cd = interval
        return True
