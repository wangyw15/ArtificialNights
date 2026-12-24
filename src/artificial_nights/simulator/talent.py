#!/usr/bin/env python3
"""干员天赋黑板查询与数据驱动天赋画像解析（光环、静态面板、坚忍、叠层等）。"""

import re
from typing import Any

from .profession import extract_professions
from .util import bb_lookup

_CLAUSE_SPLIT_RE = re.compile(r"[；;。\n]+")

# 判断某条天赋/分句是否为无条件静态自身增益时的排除关键词
_NON_STATIC_TALENT_KWS = (
    "随机",
    "在场时",
    "周围",
    "攻击范围内",
    "每",
    "阻挡两",
    "阻挡2",
    "阻挡数个",
    "阻挡的",
    "携带",
    "技能",
    "受到",
    "生命值低于",
    "生命低于",
    "生命高于",
    "生命少于",
    "生命降至",
    "流失",
    "损失",
    "敌人",
    "敌方",
    "目标",
    "友方",
    "友军",
    "成员",
    "编入",
    "击杀",
    "治疗",
    "召唤",
    "战术点",
    "停止",
    "概率",
    "几率",
    "秒后",
    "持续",
    "部署后",
    "装备者",
)


def op_talent_bb(
    op_data: dict[str, Any] | None,
    key: str,
    default: float | None = None,
    talent_idx: int | None = None,
) -> float | None:
    talents = (op_data or {}).get("talents") or []
    if talent_idx is not None:
        if 0 <= talent_idx < len(talents):
            val = bb_lookup(talents[talent_idx].get("blackboard"), key, None)
            if val is not None:
                return val
        return default
    for tl in talents:
        val = bb_lookup(tl.get("blackboard"), key, None)
        if val is not None:
            return val
    return default


def op_has_talent_key(op_data: dict[str, Any] | None, key: str) -> bool:
    for tl in (op_data or {}).get("talents") or []:
        if bb_lookup(tl.get("blackboard"), key, None) is not None:
            return True
    return False


def _is_unconditional_clause(clause: str) -> bool:
    return not any(kw in clause for kw in _NON_STATIC_TALENT_KWS)


def parse_talent_profile(op_data: dict[str, Any] | None) -> dict[str, Any]:
    """
    直接从干员的真实游戏天赋数据（talents[].blackboard 与 desc）解析通用数据驱动能力画像。
    适用于任意干员箱中的所有干员，不依赖硬编码干员名单。
    """
    profile: dict[str, Any] = {
        "static_hp_mul": 0.0,
        "static_atk_mul": 0.0,
        "static_def_mul": 0.0,
        "static_res_add": 0.0,
        "static_aspd_add": 0.0,
        "static_block_add": 0,
        "static_cost_add": 0.0,
        "static_range_ext": 0,
        "always_flying": False,
        "squad_init_dp": 0.0,
        "deploy_init_sp": 0.0,
        "deploy_global_heal_scale": 0.0,
        "deploy_global_heal_flat": 0.0,
        "def_pen_fixed": 0.0,
        "res_pen_fixed": 0.0,
        "phys_dodge": 0.0,
        "arts_dodge": 0.0,
        "sp_on_heal": 0.0,
        "tenacity": [],
        "time_stacks": [],
        "delayed_buffs": [],
        "block_buffs": [],
        "sp_auras": [],
        "ally_auras": [],
    }
    if not isinstance(op_data, dict):
        return profile

    for tl in op_data.get("talents") or []:
        desc = str(tl.get("desc") or "").replace("\\n", "\n")
        bb = {
            item["key"]: float(item["value"])
            for item in (tl.get("blackboard") or [])
            if item.get("key") and item.get("value") is not None
        }
        if not desc and not bb:
            continue

        if "自身起飞" in desc:
            profile["always_flying"] = True

        # 1. 编队被动初始费用（如德克萨斯）
        if "编入队伍" in desc and bb.get("cost", 0.0) > 0:
            profile["squad_init_dp"] += bb["cost"]
            continue

        # 2. 部署后立即获得的技力（如艾雅法拉 T1 保守取 sp_min、炎熔 sp）
        if "部署后" in desc and "技力" in desc:
            if bb.get("sp_min", 0.0) > 0:
                profile["deploy_init_sp"] += bb["sp_min"]
            elif bb.get("sp", 0.0) > 0:
                profile["deploy_init_sp"] += bb["sp"]

        # 3. 部署后全体友方治疗（如末药、Lancet-2）
        if "部署后" in desc and ("全体友方" in desc or "全场友方" in desc):
            if bb.get("heal_scale", 0.0) > 0:
                profile["deploy_global_heal_scale"] += bb["heal_scale"]
            elif bb.get("value", 0.0) > 0:
                profile["deploy_global_heal_flat"] += bb["value"]

        # 4. 固定无视防御 / 无视法抗（如迷迭香、送葬人、史尔特尔）
        if (
            bb.get("def_penetrate_fixed", 0.0) > 0
            and "携带" not in desc
            and "装置" not in desc
        ):
            profile["def_pen_fixed"] += bb["def_penetrate_fixed"]
        if (
            bb.get("magic_resist_penetrate_fixed", 0.0) > 0
            and "携带" not in desc
            and "棋子" not in desc
        ):
            profile["res_pen_fixed"] += bb["magic_resist_penetrate_fixed"]

        # 5. 治疗友方时额外回复技力（如塞雷娅精二第二天赋）
        if (
            bb.get("sp", 0.0) > 0
            and ("回复友方" in desc or "治疗" in desc)
            and "技力" in desc
            and "部署后" not in desc
            and "击杀" not in desc
        ):
            profile["sp_on_heal"] += bb["sp"]

        # 6. 坚忍（损失生命值线性获得属性加成：斩业星熊、赫拉格、宴、赤冬等通用）
        if "min_hp_ratio" in bb and any(
            bb.get(k, 0.0) > 0
            for k in ("min_atk", "min_def", "min_magic_resistance", "min_attack_speed")
        ):
            profile["tenacity"].append(
                {
                    "min_hp_ratio": bb["min_hp_ratio"],
                    "min_atk": bb.get("min_atk", 0.0),
                    "min_def": bb.get("min_def", 0.0),
                    "min_res": bb.get("min_magic_resistance", 0.0),
                    "min_aspd": bb.get("min_attack_speed", 0.0),
                }
            )
            continue

        # 7. 在场随时间叠层增益（如塞雷娅 T0：每在场上停留 interval 秒叠一层，最多 max_stack_cnt 层）
        if (
            bb.get("interval", 0.0) > 0
            and bb.get("max_stack_cnt", 0.0) > 0
            and "每" in desc
            and ("停留" in desc or "在场" in desc)
            and (bb.get("atk", 0.0) != 0.0 or bb.get("def", 0.0) != 0.0)
        ):
            profile["time_stacks"].append(
                {
                    "interval": max(1.0, bb["interval"]),
                    "max_stacks": int(round(bb["max_stack_cnt"])),
                    "atk": bb.get("atk", 0.0),
                    "def": bb.get("def", 0.0),
                }
            )
            continue

        # 8. 在场满一定时间后触发的一次性常驻增益（如蕾缪安 T1：在场 20 秒后攻击力+10%，弹药上限+1）
        if (
            bb.get("interval", 0.0) > 0
            and "max_stack_cnt" not in bb
            and "在场" in desc
            and "秒后" in desc
            and (
                bb.get("atk", 0.0) != 0.0
                or bb.get("def", 0.0) != 0.0
                or bb.get("add_count", 0.0) > 0
            )
        ):
            profile["delayed_buffs"].append(
                {
                    "delay": bb["interval"],
                    "atk": bb.get("atk", 0.0),
                    "def": bb.get("def", 0.0),
                    "add_ammo": int(round(bb.get("add_count", 0.0))),
                }
            )
            continue

        # 9. 阻挡数条件增益（如讯使 T0：阻挡两个及以上的敌人时防御力+11%）
        if (
            bb.get("cnt", 0.0) >= 1.0
            and "阻挡" in desc
            and "敌人" in desc
            and (bb.get("def", 0.0) > 0 or bb.get("atk", 0.0) > 0)
        ):
            profile["block_buffs"].append(
                {
                    "min_cnt": int(round(bb["cnt"])),
                    "def": bb.get("def", 0.0),
                    "atk": bb.get("atk", 0.0),
                }
            )
            continue

        # 10. 全局/职业自然技力回复光环（如白面鸮全员、铃兰辅助、莫斯提马术师等）
        if bb.get("sp_recovery_per_sec", 0.0) > 0 and "在场时" in desc:
            profs = extract_professions(desc)
            profile["sp_auras"].append(
                {
                    "professions": profs if profs else None,
                    "rate": bb["sp_recovery_per_sec"],
                }
            )
            continue

        # 11. 友方光环（按分句解析，避免复合天赋互相干扰，如丰川祥子 T1、极境 T0）
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(desc) if c.strip()]
        handled_aura_keys: set[str] = set()
        for cl in clauses:
            is_ally_clause = (
                "友方" in cl
                or "友军" in cl
                or "所有【" in cl
                or "所有干员" in cl
                or "攻击范围内干员" in cl
                or "周围8格内所有干员" in cl
            )
            if not is_ally_clause:
                continue
            if any(
                bad in cl
                for bad in (
                    "护盾",
                    "生命少于",
                    "移动",
                    "进入自身",
                    "携带",
                    "装备者",
                    "敌方",
                    "敌人",
                )
            ):
                continue

            if "周围8格" in cl:
                scope = "around8"
            elif "攻击范围内" in cl:
                scope = "range"
            elif "在场时" in cl or "所有" in cl:
                scope = "global"
            else:
                continue

            profs = extract_professions(cl)
            pos_filter = (
                "MELEE" if "近战" in cl else ("RANGED" if "远程" in cl else None)
            )
            flying_only = "起飞" in cl

            # 部署费用光环（如极境 T0：在场时所有【狙击】干员部署费用-1）
            if "部署费用-" in cl and bb.get("value", 0.0) < 0:
                profile["ally_auras"].append(
                    {
                        "scope": scope,
                        "professions": profs if profs else None,
                        "position": pos_filter,
                        "flying_only": flying_only,
                        "require_skill": False,
                        "cost_add": bb["value"],
                    }
                )
                handled_aura_keys.add("value")

            # 攻速光环（如极境技能期【狙击】+10、丰川祥子范围内+12）
            if "攻击速度+" in cl and bb.get("attack_speed", 0.0) > 0:
                profile["ally_auras"].append(
                    {
                        "scope": scope,
                        "professions": profs if profs else None,
                        "position": pos_filter,
                        "flying_only": flying_only,
                        "require_skill": ("技能开启时" in cl),
                        "aspd_add": bb["attack_speed"],
                    }
                )
                handled_aura_keys.add("attack_speed")

            # 攻击力光环（如艾雅法拉术师+14%、予愿安洁莉娜起飞+13%、诗怀雅周围近战+3%、奥尔佳周围+2%）
            if "攻击力+" in cl:
                atk_v = bb.get("atk", 0.0)
                if atk_v <= 0:
                    for bk, bv in bb.items():
                        if bk.endswith(".atk") and "check" not in bk and bv > 0:
                            atk_v = bv
                            break
                if atk_v > 0:
                    profile["ally_auras"].append(
                        {
                            "scope": scope,
                            "professions": profs if profs else None,
                            "position": pos_filter,
                            "flying_only": flying_only,
                            "require_skill": ("技能开启时" in cl),
                            "atk_mul": atk_v,
                        }
                    )
                    handled_aura_keys.add("atk")

            # 防御力光环（如闪灵攻击范围内友方+40）
            if "防御力+" in cl and bb.get("def", 0.0) > 0:
                dv = bb["def"]
                aura_entry = {
                    "scope": scope,
                    "professions": profs if profs else None,
                    "position": pos_filter,
                    "flying_only": flying_only,
                    "require_skill": ("技能开启时" in cl),
                }
                if dv > 5.0:
                    aura_entry["def_flat"] = dv
                else:
                    aura_entry["def_mul"] = dv
                profile["ally_auras"].append(aura_entry)
                handled_aura_keys.add("def")

            # 法术抗性光环（如夜莺攻击范围内友方+15）
            if "法术抗性+" in cl and bb.get("magic_resistance", 0.0) > 0:
                profile["ally_auras"].append(
                    {
                        "scope": scope,
                        "professions": profs if profs else None,
                        "position": pos_filter,
                        "flying_only": flying_only,
                        "require_skill": ("技能开启时" in cl),
                        "res_flat": bb["magic_resistance"],
                    }
                )
                handled_aura_keys.add("magic_resistance")

        # 12. 无条件物理/法术闪避或抵挡（如星熊、12F、杜林）
        if bb.get("prob", 0.0) > 0 and not any(
            bad in desc
            for bad in (
                "攻击时",
                "治疗",
                "部署后",
                "技能",
                "伤害的敌人",
                "受到伤害时",
                "转化为",
            )
        ):
            if "抵挡" in desc and "物理" in desc and "法术" in desc:
                profile["phys_dodge"] = max(profile["phys_dodge"], bb["prob"])
                profile["arts_dodge"] = max(profile["arts_dodge"], bb["prob"])
            else:
                if "物理闪避" in desc:
                    profile["phys_dodge"] = max(profile["phys_dodge"], bb["prob"])
                if "法术闪避" in desc:
                    profile["arts_dodge"] = max(profile["arts_dodge"], bb["prob"])

        # 13. 自身部署费用降低（如芬、砾、空爆、断罪者）
        if (
            bb.get("cost", 0.0) < 0
            and "部署费用-" in desc
            and "所有" not in desc
            and "友方" not in desc
        ):
            profile["static_cost_add"] += bb["cost"]

        # 14. 无条件静态自身面板增益（排除随机/条件/光环/召唤/装备类天赋）
        if "随机" in desc or "携带" in desc or "装备者" in desc:
            continue

        # 逐句判定静态自身面板词条，避免条件句（如"存在隐匿敌人时，攻击力+7%"）被逗号拆开误判
        for cl in clauses:
            if any(cond_kw in cl for cond_kw in ("时，", "时,", "若", "当", "存在")):
                continue
            # 如凯尔希·思衡托 T0："生命上限和防御力+25%，阻挡数+1，阻挡范围扩大，部署后生命修复单元升空，自身起飞"
            # 仅取"部署后"之前且不含敌方/条件语义的无条件前缀段
            head = cl.split("部署后", 1)[0]
            sub_parts = [p.strip() for p in re.split(r"[，,]", head) if p.strip()]
            static_parts = [p for p in sub_parts if _is_unconditional_clause(p)]
            if not static_parts:
                continue
            static_text = "，".join(static_parts)

            if (
                "max_hp" in bb
                and "max_hp" not in handled_aura_keys
                and bb["max_hp"] > 0
                and "生命上限" in static_text
            ):
                profile["static_hp_mul"] += bb["max_hp"]
                handled_aura_keys.add("max_hp")

            if (
                "atk" in bb
                and "atk" not in handled_aura_keys
                and bb["atk"] > 0
                and "攻击力+" in static_text
            ):
                profile["static_atk_mul"] += bb["atk"]
                handled_aura_keys.add("atk")

            if (
                "def" in bb
                and "def" not in handled_aura_keys
                and bb["def"] > 0
                and "防御力" in static_text
                and "+" in static_text
            ):
                profile["static_def_mul"] += bb["def"]
                handled_aura_keys.add("def")

            if (
                "magic_resistance" in bb
                and "magic_resistance" not in handled_aura_keys
                and bb["magic_resistance"] > 0
                and "法术抗性+" in static_text
            ):
                profile["static_res_add"] += bb["magic_resistance"]
                handled_aura_keys.add("magic_resistance")

            if (
                "attack_speed" in bb
                and "attack_speed" not in handled_aura_keys
                and bb["attack_speed"] > 0
                and "攻击速度+" in static_text
            ):
                profile["static_aspd_add"] += bb["attack_speed"]
                handled_aura_keys.add("attack_speed")

            if (
                "block_cnt" in bb
                and "block_cnt" not in handled_aura_keys
                and bb["block_cnt"] != 0
                and "阻挡数+" in static_text
            ):
                profile["static_block_add"] += int(round(bb["block_cnt"]))
                handled_aura_keys.add("block_cnt")

            if (
                "ability_range_forward_extend" in bb
                and "ability_range_forward_extend" not in handled_aura_keys
                and bb["ability_range_forward_extend"] > 0
                and "攻击距离+" in static_text
            ):
                profile["static_range_ext"] += int(
                    round(bb["ability_range_forward_extend"])
                )
                handled_aura_keys.add("ability_range_forward_extend")

    return profile
