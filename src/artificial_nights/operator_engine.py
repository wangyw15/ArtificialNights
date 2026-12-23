#!/usr/bin/env python3
"""
数据驱动干员仿真引擎与增量行为钩子注册表（供 sim_core.py 复用）

设计原则：
1. 所有干员（无论来自哪份干员箱）默认全部经由 parse_talent_profile / parse_skill_profile
   直接消费游戏解包数据（stats、subProfessionId、factions、talents[].blackboard、
   skills[].blackboard_*、skills[].rangeGrids、gamedata_const 等），不再维护全局互斥的
   SPECIALIZED_OPS 白名单/黑名单。
2. 仅对 Unity Prefab 中无法从 JSON 声明式推导的极少数复杂状态机/专属行为（如场地积雪、
   音符与 Fever、瞄准狙击、盾击法伤回血、咏唱浮空、护盾+HoT、闪光弹、紧急除颤锁血等），
   通过以 canonical charId 为键的 OPERATOR_HOOKS 增量注册表挂载最小覆写；未注册钩子
   或切换到其他技能时自动无缝回落到纯数据驱动引擎。
"""

from __future__ import annotations

import math
import re
from typing import Any

try:
    from artificial_nights.stage_data import op_has_faction
except ImportError:
    from stage_data import op_has_faction


# 仅在旧版 v1 干员缓存缺少 factions/nationId 字段时的兜底名单；新版缓存优先通过 op_has_faction 动态判定
_LEGACY_RHODES_ISLAND_OPS = {
    "阿米娅",
    "凯尔希·思衡托",
    "煌",
    "迷迭香",
    "白面鸮",
    "末药",
    "桃金娘",
    "极境",
    "卡缇",
    "米格鲁",
    "芬",
    "克洛丝",
    "炎熔",
    "芙蓉",
    "斑点",
    "史尔特尔",
    "予愿安洁莉娜",
}

_LEGACY_LATERANO_OPS = {
    "蕾缪安",
    "能天使",
    "送葬人",
    "安比尔",
    "莫斯提马",
    "菲亚梅塔",
    "空弦",
    "塑心",
    "阿尔图罗",
    "圣约送葬人",
    "隐现",
    "见行者",
    "空构",
}

# 仅在旧版 v1 干员缓存缺少 game_const.subProfessionDamageTypePairs 时的兜底集合
LEGACY_ARTS_SUBPROFS = {
    "slower",
    "artsfghter",
    "mystic",
    "chain",
    "phalanx",
    "splashcaster",
    "blastcaster",
    "corecaster",
    "funnel",
    "primcaster",
    "soulcaster",
    "underminer",
    "blessing",
    "summoner",
    "ritualist",
    "incantationmedic",
    "primguard",
}

_PROF_CN_MAP = {
    "先锋": "PIONEER",
    "近卫": "WARRIOR",
    "重装": "TANK",
    "狙击": "SNIPER",
    "术师": "CASTER",
    "医疗": "MEDIC",
    "辅助": "SUPPORT",
    "特种": "SPECIAL",
}

_CLAUSE_SPLIT_RE = re.compile(r"[；;。\n]+")
_RES_PCT_RE = re.compile(r"法术抗性\s*[+＋]\s*\d+(?:\.\d+)?%")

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


def is_rhodes_island(op_data: dict[str, Any] | None) -> bool:
    if not isinstance(op_data, dict):
        return False
    if "factions" in op_data or "nationId" in op_data or "mainPower" in op_data:
        return op_has_faction(op_data, "rhodes")
    return op_data.get("name") in _LEGACY_RHODES_ISLAND_OPS


def is_laterano(op_data: dict[str, Any] | None) -> bool:
    if not isinstance(op_data, dict):
        return False
    if "factions" in op_data or "nationId" in op_data or "mainPower" in op_data:
        return op_has_faction(op_data, "laterano")
    return op_data.get("name") in _LEGACY_LATERANO_OPS


def phys_dmg(atk: float, edef: float) -> float:
    return max(atk * 0.05, atk - max(0.0, edef))


def arts_dmg(atk: float, eres: float) -> float:
    return max(atk * 0.05, atk * (1.0 - max(0.0, eres) / 100.0))


def eff_enemy_res(e: dict[str, Any], res_pen_fixed: float = 0.0) -> float:
    base = max(0.0, float(e["res"]) - float(res_pen_fixed))
    debuff = float(e["res_debuff_val"]) if e["res_debuff_t"] > 0 else 0.0
    return base * (1.0 - debuff)


def bb_lookup(
    bb_list: list[dict[str, Any]] | None, key: str, default: float | None = None
) -> float | None:
    for item in bb_list or []:
        if item.get("key") == key and item.get("value") is not None:
            return float(item["value"])
    return default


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


def extend_range_grids(
    grids: list[tuple[int, int]] | list[list[int]], forward_extend: int
) -> list[tuple[int, int]]:
    """沿默认朝右 (+col) 方向为每一行向前延伸 forward_extend 格（对应 ability_range_forward_extend）。"""
    base = [(int(c), int(r)) for c, r in (grids or [])]
    ext = int(round(forward_extend or 0))
    if ext <= 0 or not base:
        return base
    row_max_col: dict[int, int] = {}
    for c, r in base:
        if r not in row_max_col or c > row_max_col[r]:
            row_max_col[r] = c
    out = list(base)
    seen = set(out)
    for r, max_c in row_max_col.items():
        for step in range(1, ext + 1):
            pt = (max_c + step, r)
            if pt not in seen:
                seen.add(pt)
                out.append(pt)
    return out


def _extract_professions(text: str) -> list[str]:
    profs = []
    for cn, code in _PROF_CN_MAP.items():
        if f"【{cn}】" in text or f"{cn}干员" in text or f"{cn}职业" in text:
            profs.append(code)
    return profs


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
            profs = _extract_professions(desc)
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

            profs = _extract_professions(cl)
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


def parse_skill_profile(
    op_data: dict[str, Any] | None, skill_idx: int, skill_lv: int = 7
) -> dict[str, Any]:
    """
    直接从干员的真实技能数据（skills[].blackboard_lv7/lv4、skillType、spType、duration、
    maxChargeTime 与 desc）解析通用数据驱动技能画像。
    """
    prof = (op_data or {}).get("profession") or ""
    sub_prof = (op_data or {}).get("subProfessionId") or ""
    sk = next(
        (
            s
            for s in ((op_data or {}).get("skills") or [])
            if s.get("index") == skill_idx
        ),
        None,
    )
    suf = "lv7" if skill_lv >= 7 else "lv4"

    if sk is None:
        return {
            "sk": None,
            "skill_id": "",
            "skill_type": "PASSIVE",
            "sp_type": "INCREASE_WITH_TIME",
            "init_sp": 0.0,
            "sp_cost": 9999.0,
            "dur": 0.0,
            "max_charges": 1,
            "bb": {},
            "desc": "",
            "atk_mul": 0.0,
            "def_mul": 0.0,
            "ally_def_aura_mul": 0.0,
            "res_add": 0.0,
            "res_mul": 0.0,
            "aspd_add": 0.0,
            "bat_add": 0.0,
            "bat_mul": 1.0,
            "block_add": 0,
            "max_hp_add": 0.0,
            "max_hp_mul": 0.0,
            "range_ext": 0,
            "ammo_count": 0,
            "atk_scale": 1.0,
            "hits": 1,
            "max_targets": 0,
            "extra_targets": 0,
            "heal_scale": 1.0,
            "extra_heal_targets": 0,
            "hp_regen_flat": 0.0,
            "hp_regen_ratio": 0.0,
            "res_pen_fixed": 0.0,
            "def_pen_fixed": 0.0,
            "aftershock_add": 0,
            "splash_expand": False,
            "dmg_type_override": None,
            "stop_attack": False,
            "heal_mode": False,
            "retreat_on_end": False,
            "bearer_dp_total": 0.0,
            "bearer_heal_scale": 0.0,
            "instant_dp": 0.0,
            "on_hit_dp": 0.0,
            "instant_aoe_dmg": False,
            "instant_aoe_stun": 0.0,
            "instant_self_heal_ratio": 0.0,
            "guardian_auto_heal": None,
            "charge_next_heal": False,
            "charge_next_attack": False,
            "next_attack_atk_mul": 0.0,
            "passive_mode": "none",
            "passive_dur": 0.0,
            "passive_barrier_ratio": 0.0,
            "passive_reflect_scale": 0.0,
        }

    skill_id = str(sk.get("skillId") or "")
    skill_type = str(sk.get("skillType") or "PASSIVE")
    sp_type = str(sk.get("spType") or "INCREASE_WITH_TIME")
    init_sp = float(sk.get(f"initSp_{suf}") or 0.0)
    sp_cost = float(sk.get(f"spCost_{suf}") or 0.0)
    dur = float(sk.get(f"duration_{suf}") or 0.0)
    desc = str(sk.get(f"desc_{suf}") or "").replace("\\n", "\n")
    bb = {
        item["key"]: float(item["value"])
        for item in (sk.get(f"blackboard_{suf}") or [])
        if item.get("key") and item.get("value") is not None
    }

    if skill_type == "PASSIVE":
        max_charges = 1
    else:
        raw_chg = int(sk.get(f"maxChargeTime_{suf}") or 1)
        ct_chg = int(round(bb.get("ct", 1.0)))
        max_charges = max(1, raw_chg, ct_chg)

    is_next_attack_desc = "下次攻击" in desc or "下一次攻击" in desc
    is_next_heal_desc = "下次治疗" in desc or "下一次治疗" in desc
    is_summon_only = "所有触手" in desc or "机械水獭" in desc or "诅咒娃娃" in desc

    # 攻击力加成（排除纯敌人减攻、召唤物独占、以及仅单次下次攻击生效的增益）
    atk_mul = 0.0
    next_attack_atk_mul = 0.0
    if "atk" in bb and not is_summon_only:
        av = bb["atk"]
        is_enemy_atk_debuff = av < 0 and ("敌人" in desc or "目标" in desc)
        if not is_enemy_atk_debuff:
            if is_next_attack_desc and dur <= 0:
                next_attack_atk_mul = av
            else:
                atk_mul = av

    # 防御力加成与范围防御光环
    def_mul = 0.0
    ally_def_aura_mul = 0.0
    if "def" in bb and not is_summon_only:
        dv = bb["def"]
        is_enemy_def_debuff = dv < 0 and any(
            k in desc
            for k in (
                "敌人防御力-",
                "敌人的攻击力和防御力-",
                "目标的防御力-",
                "目标防御力-",
                "被锁定的单位",
                "命中目标",
                "使其防御力-",
                "诅咒娃娃",
            )
        )
        if dv > 0 and ("友方单位防御力+" in desc or "友军防御力+" in desc):
            ally_def_aura_mul = dv
        elif is_enemy_def_debuff:
            pass
        elif any(k in desc for k in ("援军防御力", "战术装备")):
            pass
        elif max_charges > 1 and "屏障" in desc and dur <= 0:
            pass
        else:
            def_mul = dv

    # 法术抗性加成（排除负数敌方减抗）
    res_add = 0.0
    res_mul = 0.0
    if bb.get("magic_resistance", 0.0) > 0:
        rv = bb["magic_resistance"]
        if rv <= 2.0 and _RES_PCT_RE.search(desc):
            res_mul = rv
        else:
            res_add = rv

    # 攻击速度加成
    aspd_add = 0.0
    if "attack_speed" in bb and not is_summon_only and "支援装置的干员" not in desc:
        aspd_add = bb["attack_speed"]

    # 攻击间隔变化（区分极少数乘算缩短如黑键 S1 与常规加减变化）
    bat_add = 0.0
    bat_mul = 1.0
    if "base_attack_time" in bb:
        bv = bb["base_attack_time"]
        if 0.0 < bv < 1.0 and "缩短" in desc:
            bat_mul = bv
        else:
            bat_add = bv

    # 阻挡数变化
    block_add = 0
    if "block_cnt" in bb and "援军" not in desc:
        block_add = int(round(bb["block_cnt"]))

    # 生命上限变化（>5 视作固定加算如史尔特尔 S3 +5000，否则视作百分比乘算）
    max_hp_add = 0.0
    max_hp_mul = 0.0
    if "max_hp" in bb and bb["max_hp"] != 0.0:
        hv = bb["max_hp"]
        if abs(hv) > 5.0:
            max_hp_add = hv
        else:
            max_hp_mul = hv

    range_ext = int(round(bb.get("ability_range_forward_extend", 0.0)))
    ammo_count = int(round(bb.get("attack@trigger_time", 0.0))) if dur < 0 else 0

    # 攻击倍率与连击数（排除反伤专用与附带/灼烧类非主攻击倍率）
    raw_hits = bb.get("attack@times")
    if raw_hits is None:
        raw_hits = bb.get("times")
    if raw_hits is not None and raw_hits >= 1.0:
        hits = int(round(raw_hits))
    elif any(
        k in desc for k in ("连续攻击两次", "变为二连击", "变为2连击", "以二连击攻击")
    ):
        hits = 2
    else:
        hits = 1

    is_reflect_desc = "受到攻击时对目标造成" in desc
    if "attack@atk_scale" in bb:
        raw_scale = bb["attack@atk_scale"]
    elif "atk_scale" in bb and not is_reflect_desc and "屏障" not in desc:
        raw_scale = bb["atk_scale"]
    else:
        raw_scale = 1.0
    # 防止将"额外造成攻击力70%元素伤害"或"灼烧地段每秒35%"误当成主攻击降倍率
    if (
        raw_scale < 1.0
        and hits == 1
        and any(k in desc for k in ("额外造成", "每秒受到", "灼烧地段", "附带"))
    ):
        atk_scale = 1.0
    else:
        atk_scale = raw_scale

    max_targets = int(round(bb.get("attack@max_target") or bb.get("max_target") or 0.0))
    extra_targets = (
        1
        if max_targets == 0
        and any(k in desc for k in ("额外攻击1名", "额外攻击1个", "额外攻击一名"))
        else 0
    )

    heal_scale = float(bb.get("attack@heal_scale") or bb.get("heal_scale") or 1.0)
    extra_heal_targets = (
        1
        if any(
            k in desc
            for k in ("额外治疗一名", "额外治疗一个", "额外治疗1个", "额外治疗1名")
        )
        else 0
    )

    hp_regen_flat = (
        float(bb.get("hp_recovery_per_sec", 0.0)) if not is_summon_only else 0.0
    )
    hp_regen_ratio = (
        float(bb.get("hp_recovery_per_sec_by_max_hp_ratio", 0.0))
        if "眠兽" not in desc
        else 0.0
    )

    res_pen_fixed = float(bb.get("magic_resist_penetrate_fixed", 0.0))
    def_pen_fixed = float(bb.get("def_penetrate_fixed", 0.0))
    aftershock_add = int(round(bb.get("add_times", 0.0)))
    splash_expand = "溅射范围扩大" in desc or "爆炸范围扩大" in desc

    dmg_type_override = None
    if any(k in desc for k in ("伤害类型变为真实", "变为真实伤害")):
        dmg_type_override = "TRUE"
    elif any(k in desc for k in ("伤害类型变为法术", "攻击变为法术伤害")):
        dmg_type_override = "MAGIC"

    stop_attack = "停止攻击" in desc
    heal_mode = ("专心对周围" in desc or "专注于治疗" in desc) and "治疗" in desc
    retreat_on_end = "技能结束后" in desc and "强制退出战场" in desc

    # 执旗手持续回费与附带治疗
    bearer_dp_total = (
        float(bb.get("value", 0.0)) if (sub_prof == "bearer" and dur > 0) else 0.0
    )
    bearer_heal_scale = (
        float(bb.get("attack@heal_scale", 0.0))
        if (sub_prof == "bearer" and dur > 0 and "治疗" in desc)
        else 0.0
    )

    # 瞬发回费 / 攻击附带回费 / 剑雨类瞬发范围伤害
    instant_dp = 0.0
    on_hit_dp = 0.0
    if dur == 0.0 and prof == "PIONEER" and bb.get("cost", 0.0) > 0:
        if is_next_attack_desc:
            on_hit_dp = bb["cost"]
        else:
            instant_dp = bb["cost"]

    instant_aoe_dmg = (
        dur == 0.0
        and instant_dp > 0
        and bb.get("atk_scale", 0.0) > 0
        and ("周围所有敌人" in desc or "范围内所有敌人" in desc)
    )
    instant_aoe_stun = (
        float(bb.get("stun", 0.0)) if (instant_aoe_dmg and "晕眩" in desc) else 0.0
    )

    # 瞬发自身回血（如卡缇 S1：黑板键为 heal_scale 或 hp_ratio）
    instant_self_heal_ratio = 0.0
    if (
        dur == 0.0
        and "立即恢复" in desc
        and "生命" in desc
        and "友方" not in desc
        and "友军" not in desc
    ):
        instant_self_heal_ratio = float(
            bb.get("hp_ratio") or bb.get("heal_scale") or 0.0
        )

    # 守护者自动触发治疗（如塞雷娅 S1/S2、临光 S1、古米 S1、吽 S1）
    guardian_auto_heal = None
    if (
        sub_prof == "guardian"
        and skill_type == "AUTO"
        and dur <= 0.0
        and bb.get("heal_scale", 0.0) > 0
        and ("友军" in desc or "友方" in desc)
    ):
        if "所有友军" in desc or "所有友方" in desc:
            guardian_auto_heal = "aoe"
        elif "不足一半" in desc or "低于一半" in desc:
            guardian_auto_heal = "single_half"
        else:
            guardian_auto_heal = "single"

    # 医疗充能/下次治疗技能（如末药 S1、录武官 S1、絮雨 S1、闪灵 S2）
    charge_next_heal = (
        prof == "MEDIC"
        and skill_type == "AUTO"
        and dur <= 0.0
        and (max_charges > 1 or is_next_heal_desc)
    )

    # 攻击强力击/充能下次攻击技能（排除永续、弹药、瞬发回费与守护者治疗）
    charge_next_attack = (
        prof != "MEDIC"
        and skill_type == "AUTO"
        and dur <= 0.0
        and guardian_auto_heal is None
        and instant_dp <= 0.0
        and ammo_count == 0
        and "持续时间无限" not in desc
        and (
            sp_type == "INCREASE_WHEN_ATTACK"
            or is_next_attack_desc
            or (
                dur == 0.0
                and (bb.get("atk_scale", 0.0) > 0 or bb.get("extra_atk_scale", 0.0) > 0)
            )
        )
    )

    # 被动技能模式（如星熊 S2 常驻反伤、维荻 S1 常驻属性、砾 S1/S2 部署衰减、予愿安洁莉娜 S1 部署计时）
    passive_mode = "none"
    passive_dur = 0.0
    passive_barrier_ratio = 0.0
    passive_reflect_scale = 0.0
    if skill_type == "PASSIVE":
        if "部署后" in desc:
            passive_dur = dur if dur > 0 else float(bb.get("duration", 0.0))
            if "屏障" in desc and bb.get("hp_ratio", 0.0) > 0:
                passive_barrier_ratio = bb["hp_ratio"]
            if "衰减" in desc and passive_dur > 0:
                passive_mode = "deploy_decay"
            elif passive_dur > 0:
                passive_mode = "deploy_timed"
        elif dur <= 0.0:
            passive_mode = "permanent"
            if is_reflect_desc and bb.get("atk_scale", 0.0) > 0:
                passive_reflect_scale = bb["atk_scale"]

    return {
        "sk": sk,
        "skill_id": skill_id,
        "skill_type": skill_type,
        "sp_type": sp_type,
        "init_sp": init_sp,
        "sp_cost": sp_cost,
        "dur": dur,
        "max_charges": max_charges,
        "bb": bb,
        "desc": desc,
        "atk_mul": atk_mul,
        "def_mul": def_mul,
        "ally_def_aura_mul": ally_def_aura_mul,
        "res_add": res_add,
        "res_mul": res_mul,
        "aspd_add": aspd_add,
        "bat_add": bat_add,
        "bat_mul": bat_mul,
        "block_add": block_add,
        "max_hp_add": max_hp_add,
        "max_hp_mul": max_hp_mul,
        "range_ext": range_ext,
        "ammo_count": ammo_count,
        "atk_scale": atk_scale,
        "hits": hits,
        "max_targets": max_targets,
        "extra_targets": extra_targets,
        "heal_scale": heal_scale,
        "extra_heal_targets": extra_heal_targets,
        "hp_regen_flat": hp_regen_flat,
        "hp_regen_ratio": hp_regen_ratio,
        "res_pen_fixed": res_pen_fixed,
        "def_pen_fixed": def_pen_fixed,
        "aftershock_add": aftershock_add,
        "splash_expand": splash_expand,
        "dmg_type_override": dmg_type_override,
        "stop_attack": stop_attack,
        "heal_mode": heal_mode,
        "retreat_on_end": retreat_on_end,
        "bearer_dp_total": bearer_dp_total,
        "bearer_heal_scale": bearer_heal_scale,
        "instant_dp": instant_dp,
        "on_hit_dp": on_hit_dp,
        "instant_aoe_dmg": instant_aoe_dmg,
        "instant_aoe_stun": instant_aoe_stun,
        "instant_self_heal_ratio": instant_self_heal_ratio,
        "guardian_auto_heal": guardian_auto_heal,
        "charge_next_heal": charge_next_heal,
        "charge_next_attack": charge_next_attack,
        "next_attack_atk_mul": next_attack_atk_mul,
        "passive_mode": passive_mode,
        "passive_dur": passive_dur,
        "passive_barrier_ratio": passive_barrier_ratio,
        "passive_reflect_scale": passive_reflect_scale,
    }


# =============================================================================
# 增量干员行为钩子系统（OPERATOR_HOOKS）
# 仅针对 Unity Prefab 中 JSON 无法表达的复杂状态机/专属机制做最小增量覆写
# =============================================================================


class OperatorHook:
    """干员增量行为钩子基类；所有方法默认空操作，未覆写部分由通用数据驱动引擎处理。"""

    def on_init(self, op: Any) -> None:
        pass

    def on_activate_skill(self, op: Any) -> bool:
        """返回 True 表示钩子已完全接管技能开启后的特殊状态初始化。"""
        return False

    def modify_atk_mul(self, op: Any, ops_alive: list[Any] | None) -> float:
        return 0.0

    def modify_incoming_damage(
        self,
        op: Any,
        dmg: float,
        dmg_type: str,
        attacker: dict[str, Any] | None,
        ops_alive: list[Any],
    ) -> float:
        return dmg

    def on_damage_taken(
        self,
        op: Any,
        dmg: float,
        dmg_type: str,
        attacker: dict[str, Any] | None,
        ops_alive: list[Any],
        reflect_ranged: bool,
    ) -> None:
        pass

    def on_tick(self, op: Any, sim: Any, dt: float) -> None:
        pass

    def on_enemy_tick(
        self, op: Any, enemy: dict[str, Any], sim: Any, dt: float
    ) -> None:
        pass

    def modify_enemy_speed(self, op: Any, enemy: dict[str, Any], sim: Any) -> float:
        return 1.0

    def on_pre_attack_tick(
        self,
        op: Any,
        sim: Any,
        dt: float,
        rng: set[tuple[int, int]],
        atk_val: float,
        interval: float,
    ) -> bool:
        """在攻击 CD 判定之前执行（如蕾缪安 S2 瞄准读条）；返回 True 表示本帧跳过常规攻击。"""
        return False

    def custom_attack(
        self,
        op: Any,
        sim: Any,
        rng: set[tuple[int, int]],
        atk_val: float,
        interval: float,
    ) -> bool:
        """返回 True 表示钩子接管本次攻击/治疗结算；返回 False 自动回落通用数据驱动引擎。"""
        return False


class _BlazeHook(OperatorHook):
    """煌 (char_017_huang)：仅补充 T0 紧急除颤（<25% 血量回血并锁血 3 秒）。"""

    def on_damage_taken(self, op, dmg, dmg_type, attacker, ops_alive, reflect_ranged):
        if (
            op.hp > 0
            and op.hp < op.max_hp * op._talent_bb("hp_ratio", 0.25, 0)
            and not op.huang_revive_used
        ):
            op.huang_revive_used = True
            heal_r = op._talent_bb("huang_t_1[heal].hp_ratio", 0.5, 0)
            op.hp = min(op.max_hp, op.hp + op.max_hp * heal_r)
            op.huang_lock_t = op._talent_bb("huang_t_1[lock].duration", 3.0, 0)
        if op.huang_lock_t > 0:
            lock_min = op._talent_bb("huang_t_1[lock].min_hp_ratio", 0.5, 0)
            op.hp = max(op.hp, op.max_hp * lock_min)


class _ShiningHook(OperatorHook):
    """闪灵 (char_147_shining)：仅补充 S2 充能治疗附带的屏障吸收与防御增益。"""

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.skill_idx != 2 or op.charges <= 0:
            return False
        inj = [a for a in sim.alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6]
        if not inj:
            return True
        inj.sort(key=lambda x: x.hp / x.max_hp)
        op.charges -= 1
        a = inj[0]
        sim.heal_ally(op, a, atk_val)
        a.barrier_hp = atk_val * op.bb.get("atk_scale", 0.35)
        a.barrier_def_mul = op.bb.get("def", 0.35)
        a.barrier_t = op.bb.get("duration", 3.0)
        op.atk_cd = interval
        return True


class _SurtrHook(OperatorHook):
    """史尔特尔 (char_350_surtr)：仅补充 S2 仅命中单个目标时的暴击倍率。"""

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if not (op.skill_idx == 2 and op.sk_active):
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if e["motion"] == "WALK"
            and e["levitate_t"] <= 0
            and (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        in_r.sort(key=lambda x: x["rem_dist"])
        max_t = max(2, op.skill_profile["max_targets"])
        tgts = in_r[:max_t]
        crit = float(op.bb.get("attack@surtr_s_2[critical].atk_scale", 1.5))
        bonus = crit if len(tgts) == 1 else 1.0
        res_pen = op.talent_profile["res_pen_fixed"]
        for tgt in tgts:
            d = arts_dmg(atk_val * bonus, eff_enemy_res(tgt, res_pen))
            tgt["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True


class _EyjaHook(OperatorHook):
    """艾雅法拉 (char_180_amgoat)：仅补充 S2 点燃的充能主/溅射倍率与减法抗。"""

    def custom_attack(self, op, sim, rng, atk_val, interval):
        if op.skill_idx != 2 or op.charges <= 0:
            return False
        in_r = [
            e
            for e in sim.visible_enemies
            if (int(round(e["x"])), int(round(e["y"]))) in rng
        ]
        if not in_r:
            return True
        tgt = min(in_r, key=lambda x: x["rem_dist"])
        op.charges -= 1
        s_main = op.bb.get("fk", 3.1)
        s_spl = op.bb.get("atk_scale_2", 1.55)
        r_deb = abs(op.bb.get("magic_resistance", -0.2))
        deb_dur = float(op.bb.get("duration", 6.0))
        for e2 in sim.visible_enemies:
            if e2 is tgt:
                e2["res_debuff_val"] = max(e2["res_debuff_val"], r_deb)
                e2["res_debuff_t"] = max(e2["res_debuff_t"], deb_dur)
                d = arts_dmg(atk_val * s_main, eff_enemy_res(e2))
                e2["hp"] -= d
                op.dmg_dealt += d
            elif math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.25:
                e2["res_debuff_val"] = max(e2["res_debuff_val"], r_deb)
                e2["res_debuff_t"] = max(e2["res_debuff_t"], deb_dur)
                d = arts_dmg(atk_val * s_spl, eff_enemy_res(e2))
                e2["hp"] -= d
                op.dmg_dealt += d
        op.atk_cd = interval
        return True


class _AshHook(OperatorHook):
    """灰烬 (char_456_ash)：仅补充 T0/S2 闪光弹范围晕眩、S2 31发弹药与晕眩增伤。"""

    def on_activate_skill(self, op):
        if op.skill_idx == 2:
            op.ammo = 31
            op.sk_rem = 9999.0
            op.flash_pending = True
            return True
        return False

    def on_tick(self, op, sim, dt):
        if not op.flash_used or op.flash_pending:
            rng = op.current_range()
            in_r = [
                e
                for e in sim.visible_enemies
                if (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            if in_r:
                op.flash_used = True
                op.flash_pending = False
                stun_dur = op._talent_bb("stun", 4.0 if op.elite >= 2 else 3.0, 0)
                tgt = min(in_r, key=lambda x: x["rem_dist"])
                for e2 in sim.visible_enemies:
                    if math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.1:
                        e2["stun_t"] = max(e2["stun_t"], stun_dur)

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
        tgt = min(
            in_r,
            key=lambda x: (0 if x["motion"] == "FLY" else 1, x["rem_dist"]),
        )
        sc = (
            float(
                op.bb.get(
                    "ash_s_2[atk_scale].atk_scale",
                    2.1 if op.skill_lv >= 7 else 1.8,
                )
            )
            if tgt["stun_t"] > 0
            else 1.0
        )
        d = phys_dmg(atk_val * sc, tgt["def"])
        tgt["hp"] -= d
        op.dmg_dealt += d
        op.ammo -= 1
        if op.ammo <= 0:
            op.sk_active = False
        op.atk_cd = interval
        return True


class _Sbell2Hook(OperatorHook):
    """圣聆初雪 (char_1046_sbell2)：仅补充 T0 积雪状态机、T1 受击寒冷/自冻复活与 S2 倍率键。"""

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
                sd = arts_dmg(
                    op.eff_atk(sim.alive_ops)
                    * op._talent_bb("talent_magic_scale", 0.75, 0),
                    eff_enemy_res(enemy),
                )
                enemy["hp"] -= sd
                op.dmg_dealt += sd
        if layers > 0 and op.sk_active and op.skill_idx == 2:
            dot_scale = float(op.bb.get("talent@s2_magic_scale", 0.20))
            sd = arts_dmg(
                op.eff_atk(sim.alive_ops) * dot_scale * dt,
                eff_enemy_res(enemy),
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
            d = arts_dmg(atk_val * scale, eff_enemy_res(e, res_pen))
            e["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True


class _LemuenHook(OperatorHook):
    """蕾缪安 (char_4193_lemuen)：仅补充 T0 拉特兰阵营动态通缉追踪、跨屏攻击与 S2 瞄准狙击。"""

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
            d = phys_dmg(pred_atk, op.aim_target["def"]) * op._talent_bb(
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
        d = phys_dmg(atk_val * scale, tgt["def"]) * (want_mul if tgt["wanted"] else 1.0)
        tgt["hp"] -= d
        op.dmg_dealt += d
        op.atk_cd = interval
        if op.skill_idx in (1, 2) and op.sk_active:
            op.ammo -= 1
            if op.ammo <= 0:
                op.sk_active = False
        return True


class _Hsgma2Hook(OperatorHook):
    """斩业星熊 (char_1044_hsgma2)：仅补充 S1 受击法伤反击、S2 盾击回血与我执触发标记。"""

    def on_damage_taken(self, op, dmg, dmg_type, attacker, ops_alive, reflect_ranged):
        if op.skill_idx == 1 and op.sk_active and attacker is not None:
            is_melee_hit = (not attacker["ranged"]) or (attacker["blocked_by"] == op)
            if is_melee_hit or reflect_ranged:
                scale = op.bb.get("atk_scale", 1.3)
                ref_dmg = arts_dmg(
                    op.eff_atk(ops_alive) * scale, eff_enemy_res(attacker)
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
                d3 = 3 * phys_dmg(atk_val * s_atk, bt["def"])
                bt["hp"] -= d3
                op.dmg_dealt += d3
            shield_dmg_total = 0.0
            for e2 in sim.visible_enemies:
                if math.hypot(e2["x"] - op.x, e2["y"] - op.y) <= 1.55:
                    ds = 2 * arts_dmg(atk_val * s_sh, eff_enemy_res(e2))
                    e2["hp"] -= ds
                    e2["sluggish_t"] = max(e2["sluggish_t"], 1.0)
                    op.dmg_dealt += ds
                    shield_dmg_total += ds
            if shield_dmg_total > 0:
                op.hp = min(op.max_hp, op.hp + shield_dmg_total * h_rat)
                op.heal_done += shield_dmg_total * h_rat
        else:
            d = phys_dmg(atk_val, tgt["def"])
            tgt["hp"] -= d
            op.dmg_dealt += d
        op.atk_cd = interval
        return True


class _Kalts2Hook(OperatorHook):
    """凯尔希·思衡托 (char_1052_kalts2)：仅补充 T1 范围护盾+HoT（动态判定罗德岛阵营）与 S2 医疗单元真伤。"""

    def on_tick(self, op, sim, dt):
        if op.elite >= 2 or op._has_talent_key("hp_recovery_per_sec"):
            kr = op.current_range()
            hot_dur = op._talent_bb("buff_duration", 30.0)
            base_hot = op._talent_bb("hp_recovery_per_sec", 50.0)
            rhodes_mul = op._talent_bb("rhodes_bonus", 2.0)
            for ally in sim.alive_ops:
                if ally is not op and ally.pos in kr and not ally.kalts2_hot_applied:
                    ally.kalts2_hot_applied = True
                    ally.shields += 1
                    ally.kalts2_hot_t = hot_dur
                    ally.kalts2_hot_rate = (
                        base_hot * rhodes_mul
                        if is_rhodes_island(ally.data)
                        else base_hot
                    )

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


class _Aglna2Hook(OperatorHook):
    """予愿安洁莉娜 (char_1015_aglna2)：仅补充 T0 重量附伤、S2 咏唱浮空、S3 额外8格/对空庇护与减速。"""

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
                    eres = eff_enemy_res(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = arts_dmg(atk_val, eres) + arts_dmg(atk_val * ex, eres)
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
                    eres = eff_enemy_res(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = phys_dmg(atk_val * scale, e["def"]) + arts_dmg(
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
                    eres = eff_enemy_res(e)
                    ex = agl_hi if e["mass"] <= agl_mass else agl_lo
                    d = phys_dmg(atk_val, e["def"]) + arts_dmg(atk_val * ex, eres)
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
                eres = eff_enemy_res(tgt)
                ex = agl_hi if tgt["mass"] <= agl_mass else agl_lo
                d = phys_dmg(atk_val, tgt["def"]) + arts_dmg(atk_val * ex, eres)
                tgt["hp"] -= d
                op.dmg_dealt += d
                op.atk_cd = interval
        return True


class _SakikoHook(OperatorHook):
    """丰川祥子 (char_4182_oblvns)：仅补充 S2 钢琴常驻攻击键、T0 音符叠层破甲与 Fever 爆发。"""

    def modify_atk_mul(self, op, ops_alive):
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
                d = phys_dmg(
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


# Canonical charId -> OperatorHook 注册表
OPERATOR_HOOKS: dict[str, OperatorHook] = {
    "char_017_huang": _BlazeHook(),
    "char_147_shining": _ShiningHook(),
    "char_350_surtr": _SurtrHook(),
    "char_180_amgoat": _EyjaHook(),
    "char_456_ash": _AshHook(),
    "char_1046_sbell2": _Sbell2Hook(),
    "char_4193_lemuen": _LemuenHook(),
    "char_1044_hsgma2": _Hsgma2Hook(),
    "char_1052_kalts2": _Kalts2Hook(),
    "char_1015_aglna2": _Aglna2Hook(),
    "char_4182_oblvns": _SakikoHook(),
}

# 兼容极少数缺少 id 字段的合成测试字典
_LEGACY_NAME_TO_HOOK_ID: dict[str, str] = {
    "煌": "char_017_huang",
    "闪灵": "char_147_shining",
    "史尔特尔": "char_350_surtr",
    "艾雅法拉": "char_180_amgoat",
    "灰烬": "char_456_ash",
    "圣聆初雪": "char_1046_sbell2",
    "蕾缪安": "char_4193_lemuen",
    "斩业星熊": "char_1044_hsgma2",
    "凯尔希·思衡托": "char_1052_kalts2",
    "予愿安洁莉娜": "char_1015_aglna2",
    "丰川祥子": "char_4182_oblvns",
}


def register_operator_hook(char_id: str, hook: OperatorHook) -> None:
    """动态注册或覆盖指定干员（charId）的增量行为钩子。"""
    OPERATOR_HOOKS[char_id] = hook


def get_operator_hook(op_data: dict[str, Any] | None) -> OperatorHook | None:
    """根据干员数据的 canonical charId 获取增量行为钩子；未注册则返回 None（纯数据驱动）。"""
    if not isinstance(op_data, dict):
        return None
    cid = op_data.get("id")
    if cid and cid in OPERATOR_HOOKS:
        return OPERATOR_HOOKS[cid]
    name = op_data.get("name")
    if name and name in _LEGACY_NAME_TO_HOOK_ID:
        return OPERATOR_HOOKS.get(_LEGACY_NAME_TO_HOOK_ID[name])
    return None
