#!/usr/bin/env python3
"""干员数据驱动技能画像解析（技能黑板、被动、充能、弹药、持续/瞬发与治疗模式）。"""

import re
from typing import Any

_RES_PCT_RE = re.compile(r"法术抗性\s*[+＋]\s*\d+(?:\.\d+)?%")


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
            "heal_damage_scale": 0.0,
            "heal_damage_radius": 0.0,
            "heal_damage_targets": 0,
            "repeat_permanent": False,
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
    if sub_prof == "blessing":
        trait_desc = str((op_data or {}).get("trait") or "")
        trait_heal = re.search(r"治疗量相当于(\d+(?:\.\d+)?)%攻击力", trait_desc)
        if trait_heal:
            heal_scale = float(trait_heal.group(1)) / 100.0
    extra_heal_targets = (
        1
        if any(
            k in desc
            for k in ("额外治疗一名", "额外治疗一个", "额外治疗1个", "额外治疗1名")
        )
        else 0
    )
    extra_heal_targets = max(
        extra_heal_targets,
        int(round(bb.get("attack@max_target_heal_add", 0.0))),
    )
    heal_damage_scale = float(bb.get("atk_scale_extra", 0.0))
    heal_damage_radius = float(bb.get("ability_range_radius", 0.0))
    heal_damage_targets = int(round(bb.get("max_target_extra", 0.0)))
    repeat_permanent = "第二次及以后使用" in desc and "持续时间无限" in desc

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
        "heal_damage_scale": heal_damage_scale,
        "heal_damage_radius": heal_damage_radius,
        "heal_damage_targets": heal_damage_targets,
        "repeat_permanent": repeat_permanent,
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
