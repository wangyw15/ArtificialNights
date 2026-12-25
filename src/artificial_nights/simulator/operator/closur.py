#!/usr/bin/env python3
"""可露希尔 (char_4228_closur) 增量行为钩子：战术点回费、援军护盾/增益、返费与援军阻挡索敌。"""

from __future__ import annotations

import math

from ..hook import OperatorHook


class ClosurHook(OperatorHook):
    """可露希尔 S1/S2 回费（按 PRTS 固定间隔离散回费）、指挥中心增益与战术点 40% 返费。"""

    @property
    def name(self) -> str:
        return "可露希尔"

    @property
    def char_id(self) -> str:
        return "char_4228_closur"

    @staticmethod
    def _my_tokens(op, sim):
        return [
            t
            for t in sim.alive_ops
            if t.alive and t.data.get("owner_char_id") == op.char_id
        ]

    def on_tick(self, op, sim, dt):
        payments = getattr(op, "_closur_payments", None)
        if payments is None:
            payments = []
            op._closur_payments = payments

        cred = getattr(op, "_closur_credited", 0)
        while cred < op.sk_activations:
            cred += 1
            bb = op.bb
            if op.skill_idx == 2:
                # S2 模型扩展：立即回费 + 持续 2s 固定间隔回费
                inst_c = float(bb.get("cost", 7.0) or 7.0)
                per_c = float(bb.get("cost_period", 15.0) or 15.0)
                sim.add_dp(inst_c)
                step_c = float(bb.get("closur_s_2[add_cost_period].cost", 1.0) or 1.0)
                itv = float(bb.get("closur_s_2[add_cost_period].interval", 2.0) or 2.0)
                n = max(1, int(round(per_c / max(0.01, step_c))))
                payments.append({"amt": per_c / n, "n": n, "itv": itv, "t": itv})
            elif op.skill_idx == 1:
                # S1 递归策略：回费间隔 = 持续时间 / 回费量，首次回费间隔减半；援军护盾（不叠加，最多1层）
                base_c = float(bb.get("cost", 3.0) or 3.0)
                per_add = float(bb.get("cost_per_add", 1.0) or 1.0)
                max_c = float(bb.get("cost_add_max", 7.0) or 7.0)
                tot_c = min(max_c, base_c + per_add * max(0, cred - 1))
                n = max(1, int(round(tot_c)))
                itv = max(0.2, float(op.dur or 8.0) / n)
                payments.append({"amt": tot_c / n, "n": n, "itv": itv, "t": itv * 0.5})
                sh_n = int(round(float(bb.get("shield_cnt", 1.0) or 1.0)))
                for tok in self._my_tokens(op, sim):
                    tok.shields = max(tok.shields, min(1, sh_n))
        op._closur_credited = cred

        for p in list(payments):
            p["t"] -= dt
            guard = 0
            while p["t"] <= 1e-9 and p["n"] > 0 and guard < 16:
                sim.add_dp(p["amt"])
                p["n"] -= 1
                p["t"] += p["itv"]
                guard += 1
            if p["n"] <= 0:
                payments.remove(p)

        # 援军基础面板恢复与 S2 动态增益（防御力提升、阻挡数 +1）
        buff_on = op.sk_active and op.skill_idx == 2
        for tok in self._my_tokens(op, sim):
            if not hasattr(tok, "_base_def0"):
                continue
            if buff_on:
                dmul = float(op.bb.get("def", 0.45) or 0.45)
                b_add = int(round(float(op.bb.get("block_cnt", 1.0) or 1.0)))
                tok.base_def = tok._base_def0 * (1.0 + dmul)
                tok.base_block = tok._base_blk0 + b_add
            else:
                tok.base_def = tok._base_def0
                tok.base_block = tok._base_blk0

    def on_ally_deploy(self, op, new_op, sim):
        if op.skill_idx != 2 or not op.sk_active or op.dream_sleeping:
            return
        if getattr(new_op, "is_summon_token", False) or getattr(
            new_op, "is_temp_blocker", False
        ):
            return
        cost_return = float(op.bb.get("cost_return", 0.4) or 0.4)
        grids = sim.ctx.get_skill_grids(op.name, 2, ops_db=op.ops_db)
        for tok in self._my_tokens(op, sim):
            tdir = (
                tok.direction
                if tok.direction in ("Right", "Left", "Up", "Down")
                else "Right"
            )
            trng = sim.ctx.get_range(
                op.name,
                (int(round(tok.x)), int(round(tok.y))),
                tdir,
                override_grids=grids,
                ops_db=op.ops_db,
            )
            if new_op.pos in trng:
                sim.add_dp(math.ceil(new_op.cost * cost_return))
                break

    def extend_targets(self, op, sim, rng, in_r):
        if op.skill_idx != 2 or not op.sk_active:
            return in_r
        extra = list(in_r)
        for tok in self._my_tokens(op, sim):
            for e in tok.blocked:
                if (
                    e.get("alive")
                    and not e.get("dead")
                    and not e.get("leaked")
                    and not (e.get("invisible") and e.get("blocked_by") is None)
                    and e not in extra
                ):
                    extra.append(e)
        return extra
