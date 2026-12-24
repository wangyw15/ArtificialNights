#!/usr/bin/env python3
"""艾雅法拉 (char_180_amgoat) 增量行为钩子。"""

from __future__ import annotations

import math

from ..damage import arts_damage, effective_enemy_resistance
from ..hook import OperatorHook


class EyjaHook(OperatorHook):
    """艾雅法拉 (char_180_amgoat)：仅补充 S2 点燃的充能主/溅射倍率与减法抗。"""

    @property
    def name(self) -> str:
        return "艾雅法拉"

    @property
    def char_id(self) -> str:
        return "char_180_amgoat"

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.skill_idx != 2 or op.charges <= 0:
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        tgt = min(in_r, key=lambda x: x["rem_dist"])
        op.charges -= 1
        s_main = op.bb.get("fk", 3.1)
        s_spl = op.bb.get("atk_scale_2", 1.55)
        r_deb = abs(op.bb.get("magic_resistance", -0.2))
        deb_dur = float(op.bb.get("duration", 6.0))
        for e2 in sim.visible_enemies:
            if e2 is tgt:
                e2["res_debuff_val"] = max(e2["res_debuff_val"], r_deb)
                e2["res_debuff_t"] = max(e2["res_debuff_t"], deb_dur)
                d = arts_damage(atk_val * s_main, effective_enemy_resistance(e2))
                e2["hp"] -= d
                op.dmg_dealt += d
            elif math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.25:
                e2["res_debuff_val"] = max(e2["res_debuff_val"], r_deb)
                e2["res_debuff_t"] = max(e2["res_debuff_t"], deb_dur)
                d = arts_damage(atk_val * s_spl, effective_enemy_resistance(e2))
                e2["hp"] -= d
                op.dmg_dealt += d
        op.atk_cd = interval
        return True
