#!/usr/bin/env python3
"""蕾缪安 (char_4193_lemuen) 增量行为钩子。"""

from __future__ import annotations

from ..damage import physical_damage
from ..faction import is_laterano
from ..hook import OperatorHook


class LemuenHook(OperatorHook):
    """蕾缪安 (char_4193_lemuen)：仅补充 T0 拉特兰阵营动态通缉追踪、跨屏攻击与 S2 瞄准狙击。"""

    @property
    def name(self) -> str:
        return "蕾缪安"

    @property
    def char_id(self) -> str:
        return "char_4193_lemuen"

    def on_activate_skill(self, op):
        if op.skill_idx == 2:
            op.aim_t = 0.0
            op.aim_target = None
        return False

    def on_enemy_tick(self, op, enemy, sim, dt):
        if (
            enemy["hidden"]
            or enemy["wanted"]
            or enemy["levelType"] not in ("ELITE", "BOSS")
        ):
            return
        cur_tile = (int(round(enemy["x"])), int(round(enemy["y"])))
        want_itv = op._talent_bb("interval", 8.0, 0)
        for ally in sim.alive_ops:
            if (
                is_laterano(ally.data)
                and not ally.dream_sleeping
                and cur_tile in ally.current_range()
            ):
                enemy["wanted_t"] += dt
                if enemy["wanted_t"] >= want_itv:
                    enemy["wanted"] = True
                break

    def on_pre_attack_tick(self, op, sim, dt, rng, atk_val, interval):
        if not (op.skill_idx == 2 and op.sk_active and op.atk_cd <= 1e-9):
            return False
        wanted_list = [e for e in sim.visible_enemies if e["wanted"]]
        if not wanted_list:
            return False
        if op.aim_target not in wanted_list:
            op.aim_target = min(wanted_list, key=lambda x: x["rem_dist"])
            op.aim_t = 0.0
        op.aim_t += dt
        max_aim = op.bb.get("attack@aim_duration", 3.0)
        s0 = op.bb.get("attack@main_atk_scale", 1.8)
        s1 = op.bb.get("attack@fin_atk_scale", 3.9)
        cur_scale = s0 + (s1 - s0) * min(1.0, op.aim_t / max_aim)
        pred_atk = atk_val * cur_scale
        if op.aim_t >= max_aim - 1e-9 or pred_atk >= (
            op.aim_target["hp"] + op.aim_target["def"]
        ):
            d = physical_damage(pred_atk, op.aim_target["def"]) * op._talent_bb(
                "damage_scale", 1.15, 0
            )
            op.aim_target["hp"] -= d
            op.dmg_dealt += d
            op.ammo -= 1
            op.aim_t = 0.0
            op.aim_target = None
            op.atk_cd = interval
            if op.ammo <= 0:
                op.sk_active = False
        return True

    def custom_attack(self, op, sim, rng, atk_val, interval):
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng or e["wanted"]
        ]
        if not in_r:
            return True
        tgt = min(in_r, key=lambda x: (x["def"], x["rem_dist"]))
        want_mul = op._talent_bb("damage_scale", 1.15, 0)
        scale = (
            op.skill_profile["atk_scale"]
            if (op.sk_active and op.skill_idx == 1)
            else 1.0
        )
        d = physical_damage(atk_val * scale, tgt["def"]) * (
            want_mul if tgt["wanted"] else 1.0
        )
        tgt["hp"] -= d
        op.dmg_dealt += d
        op.atk_cd = interval
        if op.skill_idx in (1, 2) and op.sk_active:
            op.ammo -= 1
            if op.ammo <= 0:
                op.sk_active = False
        return True
