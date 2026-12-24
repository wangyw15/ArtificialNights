#!/usr/bin/env python3
"""圣聆初雪 (char_1046_sbell2) 增量行为钩子。"""

from __future__ import annotations

from ..damage import arts_damage, effective_enemy_resistance
from ..hook import OperatorHook


class Sbell2Hook(OperatorHook):
    """圣聆初雪 (char_1046_sbell2)：仅补充 T0 积雪状态机、T1 受击寒冷/自冻复活与 S2 倍率键。"""

    @property
    def name(self) -> str:
        return "圣聆初雪"

    @property
    def char_id(self) -> str:
        return "char_1046_sbell2"

    def on_damage_taken(self, op, dmg, dmg_type, attacker, ops_alive, reflect_ranged):
        if attacker is not None:
            c_dur = op._talent_bb("cold", 1.5, 1)
            if attacker["cold_t"] > 0:
                attacker["freeze_t"] = max(attacker["freeze_t"], c_dur)
            attacker["cold_t"] = max(attacker["cold_t"], c_dur)
        if op.hp <= 0 and not op.sbell_revive_used:
            op.sbell_revive_used = True
            op.hp = op.max_hp * op._talent_bb("hp_ratio", 1.0, 1)
            op.sbell_self_freeze_t = op._talent_bb("freeze", 4.0, 1)

    def on_tick(self, op, sim, dt):
        s_itv = max(0.5, op._talent_bb("interval", 5.5, 0))
        s_max = int(round(op._talent_bb("max_cast_cnt", 5.0, 0)))
        sim.snow_timer += dt
        if sim.snow_timer >= s_itv - 1e-9:
            sim.snow_timer -= s_itv
            for tile_pt in op.base_range:
                if tile_pt in sim.ctx.walkable:
                    sim.snow_layers[tile_pt] = min(
                        s_max, sim.snow_layers.get(tile_pt, 0) + 1
                    )

    def on_enemy_tick(self, op, enemy, sim, dt):
        if (
            enemy["hidden"]
            or enemy["motion"] != "WALK"
            or enemy["levitate_t"] > 0
            or enemy["invincible_t"] > 0
        ):
            return
        cur_tile = (int(round(enemy["x"])), int(round(enemy["y"])))
        layers = sim.snow_layers.get(cur_tile, 0)
        if cur_tile != enemy["last_snow_tile"]:
            if (
                enemy["last_snow_tile"] is not None
                and sim.snow_layers.get(enemy["last_snow_tile"], 0) > 0
            ):
                sim.snow_layers[enemy["last_snow_tile"]] = 0
                if op.sk_active and op.skill_idx == 2:
                    cold_d = float(op.bb.get("talent@cold", 5.0))
                    if enemy["cold_t"] > 0:
                        enemy["freeze_t"] = max(enemy["freeze_t"], 2.0)
                    enemy["cold_t"] = max(enemy["cold_t"], cold_d)
            enemy["last_snow_tile"] = cur_tile
            if layers > 0:
                sd = arts_damage(
                    op.eff_atk(sim.alive_ops)
                    * op._talent_bb("talent_magic_scale", 0.75, 0),
                    effective_enemy_resistance(enemy),
                )
                enemy["hp"] -= sd
                op.dmg_dealt += sd
        if layers > 0 and op.sk_active and op.skill_idx == 2:
            dot_scale = float(op.bb.get("talent@s2_magic_scale", 0.20))
            sd = arts_damage(
                op.eff_atk(sim.alive_ops) * dot_scale * dt,
                effective_enemy_resistance(enemy),
            )
            enemy["hp"] -= sd
            op.dmg_dealt += sd

    def modify_enemy_speed(self, op, enemy, sim):
        if not enemy["hidden"] and enemy["motion"] == "WALK":
            cur_tile = (int(round(enemy["x"])), int(round(enemy["y"])))
            layers = sim.snow_layers.get(cur_tile, 0)
            if layers > 0:
                per_layer = abs(op._talent_bb("move_speed", -0.12, 0))
                return max(0.2, 1.0 - per_layer * layers)
        return 1.0

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.skill_idx not in (2, 3) or not op.sk_active:
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        scale_key = (
            "attack@atk_scale_s2" if op.skill_idx == 2 else "attack@atk_scale_s3"
        )
        scale = float(op.bb.get(scale_key, 3.5 if op.skill_idx == 2 else 2.1))
        res_pen = op.skill_profile["res_pen_fixed"]
        for e in in_r:
            d = arts_damage(atk_val * scale, effective_enemy_resistance(e, res_pen))
            e["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True
