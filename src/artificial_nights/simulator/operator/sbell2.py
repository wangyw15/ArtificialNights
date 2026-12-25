#!/usr/bin/env python3
"""圣聆初雪 (char_1046_sbell2) 增量行为钩子。"""

from __future__ import annotations

from ..damage import arts_damage, effective_enemy_resistance
from ..hook import OperatorHook

_DIRS_D_L_U_R = [(0, 1), (-1, 0), (0, -1), (1, 0)]  # MAA y 向下：下、左、上、右


class Sbell2Hook(OperatorHook):
    """圣聆初雪：积雪生成/扩散、5 层冻结为冰方块保护目标、S2 攻击与 5 层冻结地块排斥。"""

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
        max_extra_tiles = int(
            round(op.bb.get("talent@max_cast_tile_count", 20.0) or 20.0)
        )

        # 记录该干员召唤出的冻结冰块（保护目标 token），冰块存在期间对应格不积雪
        ices = getattr(op, "_sbell_ices", None)
        if ices is None:
            ices = {}
            op._sbell_ices = ices
        for pt in list(ices.keys()):
            if not ices[pt].alive:
                del ices[pt]
            else:
                sim.snow_layers[pt] = 0

        sim.snow_origin_tiles.update(
            pt for pt in op.base_range if pt in sim.ctx.walkable
        )
        base_ground = [
            pt for pt in op.base_range if pt in sim.ctx.walkable and pt not in ices
        ]

        t_acc = getattr(op, "_sbell_snow_t", 0.0) + dt
        # 天赋叠层按固定间隔推进（多枚初雪各自独立计时）
        ticks = 0
        while t_acc >= s_itv - 1e-9 and ticks < 4:
            t_acc -= s_itv
            ticks += 1
            for tile_pt in base_ground:
                sim.snow_layers[tile_pt] = min(
                    s_max, sim.snow_layers.get(tile_pt, 0) + 1
                )
            # S2：达到 5 层的积雪依次向周围 4 格扩散 1 层（临时积雪最多 max_extra_tiles 格）
            if op.sk_active and op.skill_idx == 2:
                full_tiles = [
                    pt
                    for pt in base_ground
                    if sim.snow_layers.get(pt, 0) >= s_max and pt not in ices
                ]
                # 临时积雪同样可叠至 5 层并继续向外扩散
                for pt in list(sim.snow_layers.keys()):
                    if (
                        sim.snow_layers.get(pt, 0) >= s_max
                        and pt not in ices
                        and pt not in full_tiles
                    ):
                        full_tiles.append(pt)
                for pt in full_tiles:
                    for dx, dy in _DIRS_D_L_U_R:
                        nb = (pt[0] + dx, pt[1] + dy)
                        if nb not in sim.ctx.walkable or nb in ices:
                            continue
                        cur_l = sim.snow_layers.get(nb, 0)
                        is_extra = nb not in sim.snow_origin_tiles
                        extra_cnt = sum(
                            1
                            for k, v in sim.snow_layers.items()
                            if v > 0 and k not in sim.snow_origin_tiles
                        )
                        if is_extra and cur_l == 0 and extra_cnt >= max_extra_tiles:
                            continue
                        sim.snow_layers[nb] = min(s_max, cur_l + 1)
                        break  # 每块满层积雪每次叠层只扩散 1 层

        op._sbell_snow_t = t_acc

        # 5 层积雪使目标点变为冻结状态：召唤「保护目标（冻结状态）」并清空该格积雪
        if op.sk_active and op.skill_idx == 2:
            full_now = [
                pt
                for pt, layers in list(sim.snow_layers.items())
                if layers >= s_max and pt not in ices and pt in sim.ctx.walkable
            ]
            for pt in full_now:
                sim.snow_layers[pt] = 0
                tok = sim.create_temp_blocker(pt, "sbell2_ice", op)
                if tok is not None:
                    ices[pt] = tok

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
