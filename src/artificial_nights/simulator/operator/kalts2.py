#!/usr/bin/env python3
"""凯尔希·思衡托 (char_1052_kalts2) 增量行为钩子。"""

from __future__ import annotations

import math

from ..faction import is_rhodes_island
from ..hook import OperatorHook


class Kalts2Hook(OperatorHook):
    """凯尔希·思衡托 (char_1052_kalts2)：仅补充 T1 范围护盾+HoT（动态判定罗德岛阵营）与 S2 医疗单元真伤。"""

    @property
    def name(self) -> str:
        return "凯尔希·思衡托"

    @property
    def char_id(self) -> str:
        return "char_1052_kalts2"

    def on_tick(self, op, sim, dt):
        if op.elite >= 2 or op._has_talent_key("hp_recovery_per_sec"):
            kr = op.current_range()
            hot_dur = op._talent_bb("buff_duration", 30.0)
            base_hot = op._talent_bb("hp_recovery_per_sec", 50.0)
            rhodes_mul = op._talent_bb("rhodes_bonus", 2.0)
            # 每次新的「进入范围」判定都重新赋予一次护盾（最高1层）与 HoT（刷新持续时间，不叠加）
            inside_ids = getattr(op, "_kalts2_inside_ids", None)
            if inside_ids is None:
                inside_ids = set()
                op._kalts2_inside_ids = inside_ids
            now_ids = set()
            for ally in sim.alive_ops:
                if (
                    ally is not op
                    and ally.pos in kr
                    and not ally.dream_sleeping
                    and ally.profession != "TOKEN"
                    and not getattr(ally, "is_temp_blocker", False)
                ):
                    now_ids.add(id(ally))
                    if id(ally) not in inside_ids:
                        ally.shields = max(ally.shields, 1)
                        ally.kalts2_hot_t = hot_dur
                        ally.kalts2_hot_rate = (
                            base_hot * rhodes_mul
                            if is_rhodes_island(ally.data)
                            else base_hot
                        )
            inside_ids.clear()
            inside_ids.update(now_ids)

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
        tgt = min(in_r, key=lambda x: x["rem_dist"])
        tdmg = atk_val * op.bb.get("attack@atk_scale", 3.5)
        theal = atk_val * op.bb.get("attack@heal_scale", 1.7)
        slug_d = float(op.bb.get("attack@sluggish", 5.0))
        for e2 in sim.visible_enemies:
            if (e2 is tgt) or (
                not sim.strict_kalts2_no_splash
                and math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.25
            ):
                e2["hp"] -= tdmg
                e2["sluggish_t"] = max(e2["sluggish_t"], slug_d)
                op.dmg_dealt += tdmg
        if not sim.strict_kalts2_no_splash:
            for a2 in sim.alive_ops:
                if math.hypot(a2.x - tgt["x"], a2.y - tgt["y"]) <= 1.55:
                    sim.heal_ally(op, a2, theal)
        op.ammo -= 1
        op.atk_cd = interval
        if op.ammo <= 0:
            op.sk_active = False
        return True
