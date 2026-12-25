#!/usr/bin/env python3
"""丰川祥子 (char_4182_oblvns) 增量行为钩子。"""

from __future__ import annotations

from ..damage import physical_damage
from ..hook import OperatorHook


class SakikoHook(OperatorHook):
    """丰川祥子 (char_4182_oblvns)：仅补充 S2 钢琴常驻攻击键、T0 音符叠层破甲与 Fever 爆发。"""

    @property
    def name(self) -> str:
        return "丰川祥子"

    @property
    def char_id(self) -> str:
        return "char_4182_oblvns"

    def modify_atk_mul(self, op, ops_alive):
        # S2「钢琴（初始）」是携带技能即生效的初始形态被动（PRTS/AGENTS 均按 skill_usage=0 保持初始钢琴），
        # 切勿误加 op.sk_active 判断，否则未开技能保持钢琴形态时会丢失 +ATK。
        if op.skill_idx == 2:
            return float(op.bb.get("attack@atk", 0.75))
        return 0.0

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.blocked:
            tgt, is_r = op.blocked[0], False
        else:
            in_r = [
                e
                for e in sim.visible_enemies
                if (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            tgt, is_r = (
                (min(in_r, key=lambda x: x["rem_dist"]), True)
                if in_r
                else (None, False)
            )
        if tgt:
            max_notes = int(round(op._talent_bb("max_cnt", 10.0, 0)))
            op.sakiko_notes = min(max_notes, op.sakiko_notes + 1)
            def_pen = op._talent_bb("def_penetrate_ratio", 0.03, 0) * op.sakiko_notes
            hits = 2 if op.sakiko_fever_t > 0 else 1
            for _ in range(hits):
                d = physical_damage(
                    atk_val * (0.8 if is_r else 1.0),
                    tgt["def"] * (1.0 - def_pen),
                )
                tgt["hp"] -= d
                op.dmg_dealt += d
            if op.sakiko_fever_t <= 0:
                fever_step = op._talent_bb("cnt", 3.0, 1)
                op.sakiko_fever += fever_step * hits
                if op.sakiko_fever >= 100.0:
                    op.sakiko_fever = 0.0
                    op.sakiko_fever_t = 15.0
            op.atk_cd = interval
        return True
