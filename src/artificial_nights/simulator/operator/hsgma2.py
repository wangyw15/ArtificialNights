#!/usr/bin/env python3
"""斩业星熊 (char_1044_hsgma2) 增量行为钩子。"""

from __future__ import annotations

import math

from ..damage import arts_damage, effective_enemy_resistance, physical_damage
from ..hook import OperatorHook


class Hsgma2Hook(OperatorHook):
    """斩业星熊 (char_1044_hsgma2)：仅补充 S1 受击法伤反击、S2 盾击回血与我执触发标记。"""

    @property
    def name(self) -> str:
        return "斩业星熊"

    @property
    def char_id(self) -> str:
        return "char_1044_hsgma2"

    def on_damage_taken(self, op, dmg, dmg_type, attacker, ops_alive, reflect_ranged):
        if op.skill_idx == 1 and op.sk_active and attacker is not None:
            is_melee_hit = (not attacker["ranged"]) or (attacker["blocked_by"] == op)
            if is_melee_hit or reflect_ranged:
                scale = op.bb.get("atk_scale", 1.3)
                ref_dmg = arts_damage(
                    op.eff_atk(ops_alive) * scale,
                    effective_enemy_resistance(attacker),
                )
                attacker["hp"] -= ref_dmg
                op.dmg_dealt += ref_dmg
        if op.hp <= 0:
            op.hsgma_ego_triggered = True

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if not (op.skill_idx == 2 and op.sp_type == "INCREASE_WHEN_ATTACK"):
            return False
        tgt = op.blocked[0] if op.blocked else None
        if tgt is None:
            cands = [
                e
                for e in sim.visible_enemies
                if e["motion"] == "WALK"
                and e["levitate_t"] <= 0
                and (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            tgt = min(cands, key=lambda x: x["rem_dist"]) if cands else None
        if tgt is None:
            return True
        op.sp = min(op.sp_cost, op.sp + 1.0)
        if op.sp >= op.sp_cost - 1e-9:
            op.sp = 0.0
            op.sk_activations += 1
            s_atk = op.bb.get("attack@atk_scale", 0.7 if op.skill_lv >= 7 else 0.55)
            s_sh = op.bb.get("shield_atk_scale", 1.1 if op.skill_lv >= 7 else 0.95)
            h_rat = op.bb.get("heal_ratio", 0.15)
            hit_tgts = list(op.blocked) if op.blocked else [tgt]
            for bt in hit_tgts:
                d3 = 3 * physical_damage(atk_val * s_atk, bt["def"])
                bt["hp"] -= d3
                op.dmg_dealt += d3
            shield_dmg_total = 0.0
            for e2 in sim.visible_enemies:
                if math.hypot(e2["x"] - op.x, e2["y"] - op.y) <= 1.55:
                    ds = 2 * arts_damage(atk_val * s_sh, effective_enemy_resistance(e2))
                    e2["hp"] -= ds
                    e2["sluggish_t"] = max(e2["sluggish_t"], 1.0)
                    op.dmg_dealt += ds
                    shield_dmg_total += ds
            if shield_dmg_total > 0:
                op.hp = min(op.max_hp, op.hp + shield_dmg_total * h_rat)
                op.heal_done += shield_dmg_total * h_rat
        else:
            d = physical_damage(atk_val, tgt["def"])
            tgt["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True
