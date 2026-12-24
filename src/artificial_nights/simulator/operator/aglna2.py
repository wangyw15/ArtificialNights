#!/usr/bin/env python3
"""予愿安洁莉娜 (char_1015_aglna2) 增量行为钩子。"""

from __future__ import annotations

from ..damage import arts_damage, effective_enemy_resistance, physical_damage
from ..hook import OperatorHook


class Aglna2Hook(OperatorHook):
    """予愿安洁莉娜 (char_1015_aglna2)：仅补充 T0 重量附伤、S2 咏唱浮空、S3 额外8格/对空庇护与减速。"""

    @property
    def name(self) -> str:
        return "予愿安洁莉娜"

    @property
    def char_id(self) -> str:
        return "char_1015_aglna2"

    def on_init(self, op):
        if op.skill_idx == 3:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = int(op.x) + dx, int(op.y) + dy
                    if 0 <= nx < op.ctx.cols and 0 <= ny < op.ctx.rows:
                        op.skill_range.add((nx, ny))

    def on_activate_skill(self, op):
        if op.skill_idx == 2:
            op.chant = op.bb.get("chant_duration", 2.5)
            op.lev_applied = False
            op.sk_rem = op.dur
            for be in op.blocked:
                be["blocked_by"] = None
            op.blocked = []
            return True
        if op.skill_idx == 3:
            for be in op.blocked:
                be["blocked_by"] = None
            op.blocked = []
            return False  # 让通用引擎按 attack@trigger_time 初始化弹药
        return False

    def modify_incoming_damage(self, op, dmg, dmg_type, attacker, ops_alive):
        if (
            op.skill_idx == 3
            and op.sk_active
            and attacker is not None
            and attacker.get("motion") == "FLY"
            and dmg_type in ("PHYSIC", "MAGIC")
        ):
            dr = float(
                op.bb.get("damage_resistance", 0.60 if op.skill_lv >= 7 else 0.55)
            )
            return dmg * (1.0 - dr)
        return dmg

    def on_tick(self, op, sim, dt):
        if op.sk_active and op.skill_idx == 2 and op.chant > 0:
            op.chant = max(0.0, op.chant - dt)
            if op.chant <= 1e-9 and not op.lev_applied:
                op.lev_applied = True
                lev_d = op.bb.get(
                    "buff_duration_levitate", 12.0 if op.skill_lv >= 7 else 10.0
                )
                for e2 in sim.visible_enemies:
                    if (
                        e2["motion"] == "WALK"
                        and (int(round(e2["x"])), int(round(e2["y"]))) in op.skill_range
                    ):
                        eff_d = lev_d * 0.5 if e2["mass"] >= 4 else lev_d
                        e2["levitate_t"] = max(e2["levitate_t"], eff_d)
                        if e2["blocked_by"]:
                            if e2 in e2["blocked_by"].blocked:
                                e2["blocked_by"].blocked.remove(e2)
                            e2["blocked_by"] = None

    def modify_enemy_speed(self, op, enemy, sim):
        if (
            op.skill_idx == 3
            and op.sk_active
            and not op.dream_sleeping
            and not enemy["hidden"]
            and enemy["motion"] == "FLY"
        ):
            cur_tile = (int(round(enemy["x"])), int(round(enemy["y"])))
            if cur_tile in op.current_range():
                return max(0.1, 1.0 + float(op.bb.get("move_speed", -0.4)))
        return 1.0

    def custom_attack(self, op, sim, rng, atk_val, interval):
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        agl_hi = op._talent_bb("atk_scale_hi", 0.35, 0)
        agl_lo = op._talent_bb("atk_scale_lo", 0.25, 0)
        agl_mass = int(round(op._talent_bb("mass_level", 3.0, 0)))
        if op.skill_idx == 2 and op.sk_active:
            if in_r:
                in_r.sort(key=lambda x: x["rem_dist"])
                max_t_cnt = int(op.bb.get("attack@max_target", 5))
                for e in in_r[:max_t_cnt]:
                    eres = effective_enemy_resistance(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = arts_damage(atk_val, eres) + arts_damage(atk_val * ex, eres)
                    e["hp"] -= d
                    op.dmg_dealt += d
                op.atk_cd = interval
        elif op.skill_idx == 3 and op.sk_active:
            if in_r:
                in_r.sort(key=lambda x: x["rem_dist"])
                max_base = int(op.bb.get("attack@max_walk_target", 3))
                max_tot = int(op.bb.get("attack@max_target", 4))
                chosen = list(in_r[:max_base])
                if len(chosen) < max_tot:
                    extra_fly = [e for e in in_r[max_base:] if e["motion"] == "FLY"]
                    if extra_fly:
                        chosen.append(extra_fly[0])
                scale = float(
                    op.bb.get("attack@atk_scale", 3.05 if op.skill_lv >= 7 else 2.75)
                )
                for e in chosen:
                    eres = effective_enemy_resistance(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = physical_damage(atk_val * scale, e["def"]) + arts_damage(
                        atk_val * ex, eres
                    )
                    e["hp"] -= d
                    op.dmg_dealt += d
                op.atk_cd = interval
                op.ammo -= 1
                if op.ammo <= 0:
                    op.sk_active = False
        elif op.skill_idx == 1 and op.sk_active:
            if in_r:
                in_r.sort(key=lambda x: x["rem_dist"])
                max_t_cnt = int(op.bb.get("attack@max_target", 2))
                for e in in_r[:max_t_cnt]:
                    eres = effective_enemy_resistance(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = physical_damage(atk_val, e["def"]) + arts_damage(
                        atk_val * ex, eres
                    )
                    e["hp"] -= d
                    op.dmg_dealt += d
                op.atk_cd = interval
        else:
            cands = [e for e in in_r if e["motion"] == "WALK" and e["levitate_t"] <= 0]
            tgt = (
                op.blocked[0]
                if op.blocked
                else (min(cands, key=lambda x: x["rem_dist"]) if cands else None)
            )
            if tgt:
                eres = effective_enemy_resistance(tgt)
                ex = agl_hi if tgt["mass"] <= agl_mass else agl_lo
                d = physical_damage(atk_val, tgt["def"]) + arts_damage(
                    atk_val * ex, eres
                )
                tgt["hp"] -= d
                op.dmg_dealt += d
                op.atk_cd = interval
        return True
