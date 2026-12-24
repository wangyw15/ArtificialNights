#!/usr/bin/env python3
"""史尔特尔 (char_350_surtr) 增量行为钩子。"""

from __future__ import annotations

from ..damage import arts_damage, effective_enemy_resistance
from ..hook import OperatorHook


class SurtrHook(OperatorHook):
    """史尔特尔 (char_350_surtr)：仅补充 S2 仅命中单个目标时的暴击倍率。"""

    @property
    def name(self) -> str:
        return "史尔特尔"

    @property
    def char_id(self) -> str:
        return "char_350_surtr"

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if not (op.skill_idx == 2 and op.sk_active):
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if e["motion"] == "WALK"
            and e["levitate_t"] <= 0
            and (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        in_r.sort(key=lambda x: x["rem_dist"])
        max_t = max(2, op.skill_profile["max_targets"])
        tgts = in_r[:max_t]
        crit = float(op.bb.get("attack@surtr_s_2[critical].atk_scale", 1.5))
        bonus = crit if len(tgts) == 1 else 1.0
        res_pen = op.talent_profile["res_pen_fixed"]
        for tgt in tgts:
            d = arts_damage(atk_val * bonus, effective_enemy_resistance(tgt, res_pen))
            tgt["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True
