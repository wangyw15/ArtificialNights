#!/usr/bin/env python3
"""遥 (char_4202_haruka) 增量行为钩子：浮光泡影浮泡（庇护、受伤延迟破碎治疗）与 S1/S2 联动。"""

from __future__ import annotations

import math

from ..damage import arts_damage, effective_enemy_resistance
from ..hook import OperatorHook


class HarukaHook(OperatorHook):
    """遥：浮泡生成/庇护/0.5s 延迟破碎治疗，S1 破碎传递，S2 浮泡数量提升与治疗溅射。"""

    @property
    def name(self) -> str:
        return "遥"

    @property
    def char_id(self) -> str:
        return "char_4202_haruka"

    def _bubble_max(self, op) -> int:
        if op.sk_active and op.skill_idx == 2:
            return max(
                1, 1 + int(round(op.bb.get("max_target_shield_add", 1.0) or 1.0))
            )
        return 1

    def _grant_bubble(self, op, ally, sim, atk_snapshot=None):
        ally.bubble_protect = float(op._talent_bb("damage_resistance", 0.30, 0))
        ally.bubble_src = op
        ally.bubble_atk_snapshot = (
            atk_snapshot if atk_snapshot is not None else op.eff_atk(sim.alive_ops)
        )
        ally.bubble_break_t = -1.0

    def modify_atk_mul(self, op, ops_alive):
        # S2「第二次及以后使用攻击力+atk」仅在第二次及以后开启时生效
        if op.skill_idx == 2 and op.sk_active and op.sk_activations < 2:
            return -float(op.skill_profile.get("atk_mul", 0.0))
        return 0.0

    def on_tick(self, op, sim, dt):
        rng = op.current_range()
        max_b = self._bubble_max(op)
        cur_bubbles = sum(
            1
            for a in sim.alive_ops
            if a.bubble_protect > 0 and a.bubble_src is op and a.pos in rng
        )
        bat = max(0.2, op.eff_bat() / max(1.0, op.eff_aspd(sim.alive_ops) / 100.0))
        t_acc = getattr(op, "_haruka_grant_t", 0.0) + dt
        if t_acc >= bat - 1e-9:
            op._haruka_grant_t = t_acc - bat
            if cur_bubbles < max_b:
                cands = [
                    a
                    for a in sim.alive_ops
                    if a is not op
                    and a.pos in rng
                    and a.bubble_protect <= 0
                    and a.profession != "TOKEN"
                    and not getattr(a, "is_temp_blocker", False)
                ]
                if cands:
                    cands.sort(key=lambda a: a.hp / max(1.0, a.max_hp))
                    self._grant_bubble(op, cands[0], sim)
        else:
            op._haruka_grant_t = t_acc

    def on_bubble_break(self, src, ally, sim):
        heal_amt = ally.bubble_atk_snapshot * float(
            src._talent_bb("heal_scale", 0.25, 1)
        )
        old_hp = ally.hp
        sim.heal_ally(src, ally, heal_amt)
        actual_heal = max(0.0, ally.hp - old_hp)

        # S2 治疗溅射（气泡破碎治疗同样属于遥的治疗效果；直接技能治疗的溅射由通用 blessing 分支处理）
        if src.sk_active and src.skill_idx == 2 and actual_heal > 0:
            rad = float(src.bb.get("ability_range_radius", 1.7) or 1.7)
            t_cnt = max(1, int(round(src.bb.get("max_target_extra", 3.0) or 3.0)))
            a_scale = float(src.bb.get("atk_scale_extra", 2.0) or 2.0)
            victims = [
                e
                for e in sim.visible_enemies
                if math.hypot(e["x"] - ally.x, e["y"] - ally.y) <= rad + 1e-6
            ]
            victims.sort(key=lambda x: x["rem_dist"])
            for e in victims[:t_cnt]:
                d = arts_damage(actual_heal * a_scale, effective_enemy_resistance(e))
                e["hp"] -= d
                src.dmg_dealt += d

        # S1 技能期间：浮泡破碎时立即赋予周围 8 格一名没有浮泡的友方单位浮泡
        if src.skill_idx == 1 and src.sk_active and not src.dream_sleeping:
            neighbors = [
                a
                for a in sim.alive_ops
                if a is not ally
                and a.bubble_protect <= 0
                and a.profession != "TOKEN"
                and not getattr(a, "is_temp_blocker", False)
                and max(abs(a.x - ally.x), abs(a.y - ally.y)) <= 1.05
            ]
            if neighbors:
                neighbors.sort(key=lambda a: a.hp / max(1.0, a.max_hp))
                self._grant_bubble(src, neighbors[0], sim)
