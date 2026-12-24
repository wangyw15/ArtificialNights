#!/usr/bin/env python3
"""灰烬 (char_456_ash) 增量行为钩子。"""

from __future__ import annotations

import math

from ..damage import physical_damage
from ..hook import OperatorHook


class AshHook(OperatorHook):
    """灰烬 (char_456_ash)：仅补充 T0/S2 闪光弹范围晕眩、S2 31发弹药与晕眩增伤。"""

    @property
    def name(self) -> str:
        return "灰烬"

    @property
    def char_id(self) -> str:
        return "char_456_ash"

    def on_activate_skill(self, op):
        if op.skill_idx == 2:
            op.ammo = 31
            op.sk_rem = 9999.0
            op.flash_pending = True
            return True
        return False

    def on_tick(self, op, sim, dt):
        if not op.flash_used or op.flash_pending:
            rng = op.current_range()
            in_r = [
                e
                for e in sim.visible_enemies
                if (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            if in_r:
                op.flash_used = True
                op.flash_pending = False
                stun_dur = op._talent_bb("stun", 4.0 if op.elite >= 2 else 3.0, 0)
                tgt = min(in_r, key=lambda x: x["rem_dist"])
                for e2 in sim.visible_enemies:
                    if math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.1:
                        e2["stun_t"] = max(e2["stun_t"], stun_dur)

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if not (op.skill_idx == 2 and op.sk_active):
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        tgt = min(
            in_r,
            key=lambda x: (0 if x["motion"] == "FLY" else 1, x["rem_dist"]),
        )
        sc = (
            float(
                op.bb.get(
                    "ash_s_2[atk_scale].atk_scale",
                    2.1 if op.skill_lv >= 7 else 1.8,
                )
            )
            if tgt["stun_t"] > 0
            else 1.0
        )
        d = physical_damage(atk_val * sc, tgt["def"])
        tgt["hp"] -= d
        op.dmg_dealt += d
        op.ammo -= 1
        if op.ammo <= 0:
            op.sk_active = False
        op.atk_cd = interval
        return True
