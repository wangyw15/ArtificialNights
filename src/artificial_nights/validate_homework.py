#!/usr/bin/env python3
"""
Step 4 通用 MAA 作业静态合规校验工具（可复用）：
支持单文件校验或批量校验 homework/*.json，自动检查：
  1. 严格标准 JSON 语法（无注释/无尾逗号）
  2. 必填元数据字段（stage_name、minimum_required、difficulty）
  3. 编队合法性（<= 12 人、无重复、全员已在最新 user/Arknights_OperBox_Export.json 中拥有、所选技能已解锁）
  4. requirements 练度要求校验（核对精英/等级/潜能是否超出个人干员箱，并提示干员箱无法核验的技能等级与模组门槛）
  5. skill_usage 与 SkillUsage / 显式 Skill 避坑规范（AUTO/PASSIVE 必为 0、切换形态技能提示、禁止对 skill_usage=1 手动干员再写显式 Skill）
  6. 操作序列与地图校验（提供 --stage-dir 或 --level / --cm-level，或启用 --auto-stage 自动定位 temp/homework/<关卡名称>）：
     - 自动从 meta.json 动态识别关卡全部 predefines.tokenCards / tokenInsts（无硬编码装置名单）
     - 合法 type/direction、坐标在边界内、buildableType 与干员/装置 position 匹配、避开突袭 global_forbid_location 禁格
     - 无重复部署/重叠占位、支持干员自带召唤物（summon_token_meta）Deploy，同屏人数校核初始部署上限及雕像等机制的理论加成上限
     - 撤退对象必在场、费用条件不建议三位数（>=100）、结尾为 SkillDaemon
"""

import argparse
import glob
import json
import os
import sys

try:
    from artificial_nights.data import (
        STAGE_META_FILENAME,
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        infer_trap_deploy_meta,
        load_stage_meta,
        parse_forbidden_tiles,
        resolve_stage_token_cards,
        resolve_stage_token_insts,
        stage_homework_dir,
    )
    from artificial_nights.user import (
        DEFAULT_BOX_PATH,
        DEFAULT_OPS_FULL_PATH,
        HOMEWORK_DIR,
        load_ops_db,
        load_owned_operator_box,
    )
except ImportError:
    from data import (
        STAGE_META_FILENAME,
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        infer_trap_deploy_meta,
        load_stage_meta,
        parse_forbidden_tiles,
        resolve_stage_token_cards,
        resolve_stage_token_insts,
        stage_homework_dir,
    )

    from user import (
        DEFAULT_BOX_PATH,
        DEFAULT_OPS_FULL_PATH,
        HOMEWORK_DIR,
        load_ops_db,
        load_owned_operator_box,
    )

DEFAULT_BOX = DEFAULT_BOX_PATH
DEFAULT_OPS_FULL = DEFAULT_OPS_FULL_PATH

VALID_ACTION_TYPES = {
    "Deploy",
    "Skill",
    "Retreat",
    "SpeedUp",
    "BulletTime",
    "SkillUsage",
    "Output",
    "SkillDaemon",
    "MoveCamera",
    "ResetStopwatch",
    "部署",
    "技能",
    "撤退",
    "二倍速",
    "子弹时间",
    "技能用法",
    "打印",
    "摆完挂机",
    "移动镜头",
    "重置全局计时器",
}
VALID_DIRS = {"Left", "Right", "Up", "Down", "None", "左", "右", "上", "下", "无"}


def _validate_oper_requirements(nm, req, owned, errors, warnings, prefix=""):
    if req is None:
        return
    if not isinstance(req, dict):
        errors.append(
            f"{prefix}Oper {nm}: requirements must be an object, got {type(req).__name__}"
        )
        return
    if not req:
        return

    req_elite = req.get("elite", 0)
    req_level = req.get("level", 0)
    req_skill_lv = req.get("skill_level", 0)
    req_module = req.get("module", 0)
    req_module_lv = req.get("module_level", 0)
    req_pot = req.get("potential", 0)

    for k, v, lo, hi in (
        ("elite", req_elite, 0, 2),
        ("level", req_level, 0, 90),
        ("skill_level", req_skill_lv, 0, 10),
        ("module", req_module, 0, 10),
        ("module_level", req_module_lv, 0, 3),
        ("potential", req_pot, 0, 6),
    ):
        if not isinstance(v, int) or isinstance(v, bool) or not (lo <= v <= hi):
            errors.append(
                f"{prefix}Oper {nm}: invalid requirements.{k}={v!r} (expected int in [{lo},{hi}])"
            )

    if owned is not None:
        u_elite = int(owned.get("elite") or 0)
        u_level = int(owned.get("level") or 0)
        u_pot = int(owned.get("potential") or 1)
        if isinstance(req_elite, int) and req_elite > 0:
            if u_elite < req_elite:
                errors.append(
                    f"{prefix}Oper {nm}: requirements.elite={req_elite} exceeds owned E{u_elite}"
                )
            elif (
                u_elite == req_elite
                and isinstance(req_level, int)
                and req_level > 0
                and u_level < req_level
            ):
                errors.append(
                    f"{prefix}Oper {nm}: requirements.level={req_level} exceeds owned E{u_elite} Lv{u_level}"
                )
        elif isinstance(req_level, int) and req_level > 0:
            if req_level > 80 and u_elite < 2:
                errors.append(
                    f"{prefix}Oper {nm}: requirements.level={req_level} requires E2 (owned E{u_elite} Lv{u_level})"
                )
            elif u_level < req_level:
                errors.append(
                    f"{prefix}Oper {nm}: requirements.level={req_level} exceeds owned Lv{u_level}"
                )
        if isinstance(req_pot, int) and req_pot > 0 and u_pot < req_pot:
            errors.append(
                f"{prefix}Oper {nm}: requirements.potential={req_pot} exceeds owned P{u_pot}"
            )

    unv = []
    if isinstance(req_skill_lv, int) and req_skill_lv > 0:
        unv.append(
            f"skill_level={req_skill_lv}"
            + (f"(专{req_skill_lv - 7})" if req_skill_lv >= 8 else "")
        )
    if (isinstance(req_module, int) and req_module > 0) or (
        isinstance(req_module_lv, int) and req_module_lv > 0
    ):
        unv.append(
            f"module={req_module}" + (f"/Lv{req_module_lv}" if req_module_lv else "")
        )
    if unv:
        warnings.append(
            f"{prefix}Oper {nm}: requirements specifies {', '.join(unv)} "
            "(unverifiable from Arknights_OperBox_Export.json; MAA auto-squad will enforce unless ignored)"
        )


def _is_mode_switch_skill(sk):
    if not isinstance(sk, dict):
        return False
    if sk.get("skillType") != "MANUAL":
        return False
    dur = sk.get("duration_lv7")
    if dur is None or float(dur) >= 0.0:
        return False
    desc = str(sk.get("desc_lv7") or "")
    return "切换" in desc


def validate_one(
    json_path,
    box,
    ops_full,
    level_path=None,
    cm_level_path=None,
    stage_meta_path=None,
    stage_dir=None,
    auto_stage=False,
):
    errors = []
    warnings = []

    try:
        with open(json_path, encoding="utf-8") as f:
            hw = json.load(f)
    except Exception as ex:
        return [f"JSON parse failed: {ex}"], warnings, {}

    stage_name = hw.get("stage_name")
    if not stage_name:
        errors.append("Missing or empty stage_name")
    if hw.get("minimum_required") != "v6.7.0":
        warnings.append(
            f"minimum_required={hw.get('minimum_required')!r} (recommended 'v6.7.0')"
        )
    if hw.get("difficulty") not in (0, 1, 2, 3):
        errors.append(f"Invalid difficulty: {hw.get('difficulty')!r}")

    # Auto-discover stage assets from --stage-dir or temp/homework/<stage_name>
    eff_stage_dir = stage_dir
    if eff_stage_dir is None and auto_stage and stage_name and not level_path:
        cand_dir = stage_homework_dir(stage_name)
        if cand_dir.is_dir():
            eff_stage_dir = str(cand_dir)

    enemies_path = None
    if eff_stage_dir:
        assets = discover_stage_dir_assets(eff_stage_dir)
        if not level_path and assets["normal_level"]:
            level_path = str(assets["normal_level"])
        if not cm_level_path and assets["cm_level"]:
            cm_level_path = str(assets["cm_level"])
        if not stage_meta_path and assets["stage_meta"]:
            stage_meta_path = str(assets["stage_meta"])
        if assets["enemies"]:
            enemies_path = str(assets["enemies"])

    if not stage_meta_path and level_path:
        found_meta = discover_stage_meta(level_path)
        if found_meta:
            stage_meta_path = str(found_meta)
    if not stage_meta_path and stage_name:
        cand_meta = stage_homework_dir(stage_name) / STAGE_META_FILENAME
        if cand_meta.is_file():
            stage_meta_path = str(cand_meta)
    if not enemies_path and level_path:
        found_enemies = discover_stage_enemies(level_path)
        if found_enemies:
            enemies_path = str(found_enemies)

    stage_meta = load_stage_meta(stage_meta_path)
    enemies_data = None
    if enemies_path and os.path.isfile(enemies_path):
        try:
            with open(enemies_path, encoding="utf-8") as f:
                enemies_data = json.load(f)
        except Exception:
            enemies_data = None

    opers = hw.get("opers") or []
    if len(opers) > 12:
        errors.append(f"Squad size {len(opers)} > 12")

    oper_names = set()
    oper_skill_meta = {}
    cur_skill_usage = {}
    for op in opers:
        nm = op.get("name")
        sk_i = op.get("skill", 1)
        su = op.get("skill_usage", 0)
        if not nm:
            errors.append(f"Oper entry missing name: {op}")
            continue
        if nm in oper_names:
            errors.append(f"Duplicate oper: {nm}")
        oper_names.add(nm)
        cur_skill_usage[nm] = su
        if nm not in box:
            errors.append(f"Oper not owned in user/Arknights_OperBox_Export.json: {nm}")
            continue
        _validate_oper_requirements(
            nm, op.get("requirements"), box.get(nm), errors, warnings
        )
        odata = ops_full.get(nm)
        if not odata:
            errors.append(
                f"Oper missing from user/owned_operators_full.json (run data/extract.py --box): {nm}"
            )
            continue
        sk_list = [s for s in odata["skills"] if s["index"] == sk_i]
        if not sk_list:
            if not odata["skills"] and su == 0:
                continue
            errors.append(f"Oper {nm} has no skill S{sk_i}")
            continue
        sk = sk_list[0]
        oper_skill_meta[nm] = sk
        if not sk.get("unlocked"):
            errors.append(f"Oper {nm} S{sk_i} is LOCKED at E{odata['elite']}")
        if sk.get("skillType") in ("AUTO", "PASSIVE") and su != 0:
            errors.append(
                f"Oper {nm} S{sk_i} is {sk.get('skillType')} but skill_usage={su} (MUST be 0)"
            )
        if _is_mode_switch_skill(sk) and su != 0:
            warnings.append(
                f"Oper {nm} S{sk_i} [{sk.get('name', '')}] is a mode-switch skill with skill_usage={su}; "
                "if keeping the default initial mode, use skill_usage=0"
            )

    groups = hw.get("groups") or []
    group_names = set()
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        gname = grp.get("name")
        if gname:
            group_names.add(gname)
        g_ops = [
            o for o in (grp.get("opers") or []) if isinstance(o, dict) and o.get("name")
        ]
        owned_g_ops = [o for o in g_ops if o["name"] in box]
        if g_ops and not owned_g_ops:
            errors.append(f"Group {gname!r}: no owned operator available in box")
        for gop in owned_g_ops:
            _validate_oper_requirements(
                gop["name"],
                gop.get("requirements"),
                box.get(gop["name"]),
                errors,
                warnings,
                prefix=f"Group {gname!r} -> ",
            )

    lv = None
    lv_cm = None
    char_limits = []
    if level_path:
        with open(level_path, encoding="utf-8") as f:
            lv = json.load(f)
        char_limits.append(("Normal", lv["options"]["characterLimit"]))
    if cm_level_path:
        with open(cm_level_path, encoding="utf-8") as f:
            lv_cm = json.load(f)
        char_limits.append(("CM", lv_cm["options"]["characterLimit"]))

    grid = lv["mapData"]["map"] if lv else None
    tiles = lv["mapData"]["tiles"] if lv else None
    rows = len(grid) if grid else None
    cols = len(grid[0]) if grid else None
    strict_limit = min((lim for _, lim in char_limits), default=None)
    # 统计可通过装置/圣徒像等唤醒提升部署上限的机制，给出理论可达最大上限
    extra_limit_total = 0
    if lv:
        for inst in resolve_stage_token_insts(lv, stage_meta):
            unit = inst.get("unit") or {}
            for tal in unit.get("talents") or []:
                for bb in tal.get("blackboard") or []:
                    if (
                        bb.get("key") == "value"
                        and bb.get("value") is not None
                        and (
                            inst.get("key") == "trap_235_hlnpcm"
                            or (
                                "部署" in str(tal.get("desc") or "")
                                and (
                                    "上限" in str(tal.get("desc") or "")
                                    or "单位数" in str(tal.get("desc") or "")
                                )
                            )
                        )
                    ):
                        v = int(round(float(bb["value"])))
                        if v > 0:
                            extra_limit_total += v
    max_char_limit = (
        (strict_limit + extra_limit_total) if strict_limit is not None else None
    )
    has_dynamic_limit = extra_limit_total > 0
    limit_warned = False
    # 编队成员（含组内）可部署的干员自带召唤物名称 -> {position, ...}
    allowed_summon_tokens = {}
    cand_owner_names = set(oper_names)
    for grp in groups if isinstance(groups, list) else []:
        if isinstance(grp, dict):
            for go in grp.get("opers") or []:
                if isinstance(go, dict) and go.get("name"):
                    cand_owner_names.add(go["name"])
    for onm in cand_owner_names:
        for tname_s, tmeta_s in (
            (ops_full.get(onm) or {}).get("summon_token_meta", {}).items()
        ):
            allowed_summon_tokens.setdefault(tname_s, tmeta_s)

    # Dynamically parse global_forbid_location runes (both string and int difficultyMask)
    diff = hw.get("difficulty", 3)
    forbidden_tiles = (
        parse_forbidden_tiles([lv, lv_cm], rows, diff=diff)
        if rows is not None
        else set()
    )

    # Dynamically parse predefined tokenCards & sleeping manual tokenInsts from stage_meta
    sleeping_manual_devices = {}  # (x, y) -> {"key", "name", "wake_sp"}
    stage_token_cards = {}
    has_unresolved_token_cards = False

    if lv and rows is not None:
        sleep_tiles = {
            (x, y)
            for y in range(rows)
            for x in range(cols)
            if tiles[grid[y][x]].get("tileKey")
            in ("tile_sleep_road", "tile_sleep_wall")
        }
        slp3_sp = int(
            (
                (enemies_data or {}).get("enemy_10092_hlslp_3", {}).get("spData") or {}
            ).get("maxSp")
            or 40
        )
        for inst in resolve_stage_token_insts(lv, stage_meta):
            if inst["hidden"] or inst["pos"] not in sleep_tiles:
                continue
            ask = inst.get("active_skill") or {}
            is_manual = (ask.get("skillType") == "MANUAL") or (
                not ask and inst["key"] == "trap_237_hlnpcb"
            )
            if is_manual:
                sleeping_manual_devices[inst["pos"]] = {
                    "key": inst["key"],
                    "name": inst["name"],
                    "wake_sp": slp3_sp,
                }

        for src_lv in (lv, lv_cm):
            if not src_lv:
                continue
            resolved_cards = resolve_stage_token_cards(src_lv, stage_meta)
            for tname, tmeta in resolved_cards.items():
                if not tmeta.get("from_stage_meta"):
                    has_unresolved_token_cards = True
                if tname not in stage_token_cards:
                    stage_token_cards[tname] = dict(tmeta)
                else:
                    stage_token_cards[tname]["initial_cnt"] = max(
                        stage_token_cards[tname].get("initial_cnt", 0),
                        tmeta.get("initial_cnt", 0),
                    )
        # Also allow looking up unresolved token cards by characterKey
        token_cards_by_key = {
            m["key"]: m for m in stage_token_cards.values() if m.get("key")
        }
    else:
        token_cards_by_key = {}

    # When no level_path is provided, fall back to predefine_units in stage_meta (if given)
    stage_meta_by_name = {}
    if lv is None and stage_meta:
        for ck, u in (stage_meta.get("predefine_units") or {}).items():
            nm = u.get("name")
            if nm:
                dmeta = infer_trap_deploy_meta(ck, u)
                stage_meta_by_name[nm] = {"key": ck, "name": nm, **dmeta}

    actions = hw.get("actions") or []
    if not actions:
        errors.append("Empty actions list")

    on_field = {}
    occupied = {}
    max_on_field = 0
    token_card_used = {}

    for idx, act in enumerate(actions):
        t = act.get("type", "Deploy")
        if t not in VALID_ACTION_TYPES:
            errors.append(f"Action {idx}: unknown type {t!r}")
        if act.get("costs", 0) >= 100:
            warnings.append(
                f"Action {idx}: 3-digit costs ({act['costs']}) may suffer OCR errors in MAA"
            )
        if t in ("Deploy", "部署"):
            nm = act.get("name")
            is_stage_token = False
            is_summon_tok = False
            token_meta = None
            if nm in stage_token_cards:
                is_stage_token = True
                token_meta = stage_token_cards[nm]
            elif nm in token_cards_by_key:
                is_stage_token = True
                token_meta = token_cards_by_key[nm]
            elif lv is None and nm in stage_meta_by_name:
                is_stage_token = True
                token_meta = stage_meta_by_name[nm]

            if (
                nm in allowed_summon_tokens
                and nm not in oper_names
                and nm not in group_names
            ):
                is_summon_tok = True
                token_meta = allowed_summon_tokens[nm]
            if (
                not is_stage_token
                and not is_summon_tok
                and nm not in oper_names
                and nm not in group_names
            ):
                hint = (
                    " (stage has tokenCards without meta.json; re-run data/extract.py --stage)"
                    if has_unresolved_token_cards
                    else ""
                )
                errors.append(f"Action {idx}: Deploy {nm!r} not in opers{hint}")
            loc = act.get("location")
            d = act.get("direction")
            if d not in VALID_DIRS:
                errors.append(f"Action {idx}: invalid direction {d!r}")
            if not isinstance(loc, list) or len(loc) != 2:
                errors.append(f"Action {idx}: invalid location {loc!r}")
                continue
            x, y = loc
            if lv:
                pos_req = None
                if nm in ops_full:
                    pos_req = ops_full[nm]["position"]
                elif (is_stage_token or is_summon_tok) and token_meta:
                    pos_req = token_meta.get("position")
                if not (0 <= x < cols and 0 <= y < rows):
                    errors.append(
                        f"Action {idx}: out of bounds ({x},{y}) for {cols}x{rows}"
                    )
                else:
                    tile = tiles[grid[y][x]]
                    bt = tile["buildableType"]
                    if pos_req in ("MELEE", "RANGED"):
                        if bt != pos_req and bt != "ALL":
                            errors.append(
                                f"Action {idx}: {nm} ({pos_req}) cannot deploy on ({x},{y}) {tile['tileKey']} ({bt})"
                            )
                    elif is_stage_token and bt == "NONE":
                        errors.append(
                            f"Action {idx}: stage token {nm} cannot deploy on non-buildable ({x},{y}) {tile['tileKey']} ({bt})"
                        )
                    if (x, y) in forbidden_tiles:
                        errors.append(
                            f"Action {idx}: {nm} deployed on rune-forbidden tile ({x},{y})"
                        )
            if (x, y) in occupied:
                errors.append(
                    f"Action {idx}: ({x},{y}) already occupied by {occupied[(x, y)]}"
                )
            if is_stage_token or is_summon_tok:
                token_card_used[nm] = token_card_used.get(nm, 0) + 1
                init_cnt = (
                    int(token_meta.get("initial_cnt", 0) or 0) if is_stage_token else 0
                )
                if is_stage_token and init_cnt > 0 and token_card_used[nm] > init_cnt:
                    errors.append(
                        f"Action {idx}: stage tokenCard {nm!r} deployed {token_card_used[nm]} times "
                        f"(initialCnt={init_cnt})"
                    )
                if not token_meta.get("instant_consume", False):
                    on_field[f"{nm}#{token_card_used[nm]}"] = (x, y)
                    occupied[(x, y)] = nm
                    max_on_field = max(max_on_field, len(on_field))
                    if strict_limit is not None and len(on_field) > (
                        max_char_limit or strict_limit
                    ):
                        errors.append(
                            f"Action {idx}: on-field count {len(on_field)} exceeds max possible limit {max_char_limit} ({char_limits}, +{extra_limit_total} bonus)"
                        )
                    elif (
                        strict_limit is not None
                        and len(on_field) > strict_limit
                        and has_dynamic_limit
                        and not limit_warned
                    ):
                        limit_warned = True
                        warnings.append(
                            f"Stage has +{extra_limit_total} deploy-limit bonus (e.g. statues): field count exceeding initial limit {strict_limit} is allowed only if bonus units are woken in time (checked statically up to {max_char_limit})"
                        )
            else:
                if nm in on_field:
                    errors.append(
                        f"Action {idx}: {nm} already on field at {on_field[nm]}"
                    )
                on_field[nm] = (x, y)
                occupied[(x, y)] = nm
                max_on_field = max(max_on_field, len(on_field))
                if strict_limit is not None and len(on_field) > (
                    max_char_limit or strict_limit
                ):
                    errors.append(
                        f"Action {idx}: on-field count {len(on_field)} exceeds max possible limit {max_char_limit} ({char_limits}, +{extra_limit_total} bonus)"
                    )
                elif (
                    strict_limit is not None
                    and len(on_field) > strict_limit
                    and has_dynamic_limit
                    and not limit_warned
                ):
                    limit_warned = True
                    warnings.append(
                        f"Stage has +{extra_limit_total} deploy-limit bonus (e.g. statues): field count exceeding initial limit {strict_limit} is allowed only if bonus units are woken in time (checked statically up to {max_char_limit})"
                    )
        elif t in ("Skill", "技能"):
            nm = act.get("name")
            if nm and nm in oper_skill_meta:
                sk = oper_skill_meta[nm]
                if sk.get("skillType") == "MANUAL" and cur_skill_usage.get(nm, 0) == 1:
                    warnings.append(
                        f"Action {idx}: explicit Skill on {nm!r} while skill_usage=1 risks stalling MAA "
                        "if auto-cast fires first (use initial skill_usage=0 -> Skill -> SkillUsage=1)"
                    )
            loc = act.get("location")
            if loc is not None:
                if not isinstance(loc, list) or len(loc) != 2:
                    errors.append(f"Action {idx}: invalid Skill location {loc!r}")
                else:
                    sx, sy = loc
                    if lv and not (0 <= sx < cols and 0 <= sy < rows):
                        errors.append(
                            f"Action {idx}: Skill location ({sx},{sy}) out of bounds for {cols}x{rows}"
                        )
                    if (sx, sy) in sleeping_manual_devices:
                        dev = sleeping_manual_devices[(sx, sy)]
                        warnings.append(
                            f"Action {idx}: Skill at ({sx},{sy}) targets sleeping device {dev['name']} ({dev['key']}) "
                            f"(never wakes naturally; ensure awake allies hit/heal it {dev['wake_sp']} times before this action or MAA will stall)"
                        )
        elif t in ("SkillUsage", "技能用法"):
            nm = act.get("name")
            new_u = act.get("skill_usage")
            if not nm or (nm not in oper_names and nm not in group_names):
                errors.append(
                    f"Action {idx}: SkillUsage target {nm!r} not in opers/groups"
                )
            if new_u not in (0, 1, 2, 3):
                errors.append(f"Action {idx}: invalid SkillUsage value {new_u!r}")
            else:
                if nm in oper_skill_meta:
                    sk = oper_skill_meta[nm]
                    if sk.get("skillType") in ("AUTO", "PASSIVE") and new_u != 0:
                        errors.append(
                            f"Action {idx}: SkillUsage sets {nm!r} ({sk.get('skillType')}) to {new_u} (MUST be 0)"
                        )
                if nm:
                    cur_skill_usage[nm] = new_u
        elif t in ("Retreat", "撤退"):
            nm = act.get("name")
            if nm:
                if nm not in on_field:
                    errors.append(f"Action {idx}: Retreat {nm} who is not on field")
                else:
                    pos = on_field.pop(nm)
                    occupied.pop(pos, None)

    if actions and actions[-1].get("type") not in ("SkillDaemon", "摆完挂机"):
        warnings.append(f"Last action is {actions[-1].get('type')!r}, not SkillDaemon")

    stats = {
        "stage": stage_name,
        "difficulty": hw.get("difficulty"),
        "opers": len(opers),
        "actions": len(actions),
        "max_on_field": max_on_field,
        "final_on_field": len(on_field),
        "limit": strict_limit,
    }
    return errors, warnings, stats


def main():
    p = argparse.ArgumentParser(description="MAA 作业通用静态校验工具")
    p.add_argument(
        "target", nargs="?", help="作业 JSON 路径或目录（默认校验 homework/*.json）"
    )
    p.add_argument(
        "--stage-dir",
        help="关卡目录（如 temp/homework/9-12），自动发现 level.json、meta.json 与 enemies.json",
    )
    p.add_argument(
        "--auto-stage",
        action="store_true",
        help="根据每个作业的 stage_name 自动尝试从 temp/homework/<stage_name> 加载地图与元数据校验",
    )
    p.add_argument(
        "--level", help="普通关 level.json 路径（启用坐标/地块/部署上限校验）"
    )
    p.add_argument(
        "--cm-level", help="突袭关 level_cm.json 路径（同时校核突袭部署上限）"
    )
    p.add_argument(
        "--stage-meta",
        help="关卡 meta.json 路径（省略时自动从 --level / --stage-dir 同目录发现）",
    )
    p.add_argument(
        "--box", default=DEFAULT_BOX, help="user/Arknights_OperBox_Export.json 路径"
    )
    p.add_argument(
        "--ops-full",
        default=DEFAULT_OPS_FULL,
        help="user/owned_operators_full.json 路径",
    )
    args = p.parse_args()

    try:
        box = load_owned_operator_box(args.box)
    except FileNotFoundError:
        sys.exit(
            f"[setup] 未找到个人干员箱: {args.box}\n"
            "请打开 MAA -> 小工具 -> 干员识别 -> 导出到 JSON，保存到 user/Arknights_OperBox_Export.json，"
            "然后运行 uv run python -B src/artificial_nights/data/extract.py --check-env 检查环境。"
        )
    try:
        ops_full = load_ops_db(args.ops_full)
    except FileNotFoundError:
        sys.exit(
            f"[setup] 未找到干员解析缓存: {args.ops_full}\n"
            "请先运行 uv run python -B src/artificial_nights/data/extract.py --box 生成缓存（首次使用可先运行 --check-env）。"
        )

    if not args.target:
        files = sorted(glob.glob(os.path.join(HOMEWORK_DIR, "*.json")))
    elif os.path.isdir(args.target):
        files = sorted(glob.glob(os.path.join(args.target, "*.json")))
    else:
        files = [args.target]

    if not files:
        sys.exit("No homework JSON files found.")

    any_err = False
    for fp in files:
        errs, warns, st = validate_one(
            fp,
            box,
            ops_full,
            level_path=args.level,
            cm_level_path=args.cm_level,
            stage_meta_path=args.stage_meta,
            stage_dir=args.stage_dir,
            auto_stage=args.auto_stage,
        )
        lim_s = f"/{st['limit']}" if st.get("limit") is not None else ""
        status = "PASS" if not errs else "FAIL"
        print(
            f"[{status}] {os.path.basename(fp):<16} | stage={st.get('stage')} diff={st.get('difficulty')} "
            f"opers={st.get('opers')}/12 maxField={st.get('max_on_field')}{lim_s} final={st.get('final_on_field')} "
            f"errs={len(errs)} warns={len(warns)}"
        )
        for e in errs:
            print(f"    ERROR: {e}")
            any_err = True
        for w in warns:
            print(f"    WARN : {w}")

    if any_err:
        sys.exit(1)


if __name__ == "__main__":
    main()
