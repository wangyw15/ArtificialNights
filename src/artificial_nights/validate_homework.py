#!/usr/bin/env python3
"""
Step 4 通用 MAA 作业静态合规校验工具（可复用）：
支持单文件校验或批量校验 homework/*.json，自动检查：
  1. 严格标准 JSON 语法（无注释/无尾逗号）
  2. 必填元数据字段（stage_name、minimum_required、difficulty）
  3. 编队合法性（<= 12 人、无重复、全员已在最新 user/Arknights_OperBox_Export.json 中拥有、所选技能已解锁）
  4. requirements 练度要求校验（核对精英/等级/潜能是否超出个人干员箱，并提示干员箱无法核验的技能等级与模组门槛）
  5. skill_usage 与 SkillUsage / 显式 Skill 避坑规范（AUTO/PASSIVE 必为 0、禁止对 skill_usage=1 手动干员再写显式 Skill）
  6. 操作序列与地图校验（若提供 --level / --cm-level）：
     - 自动识别关卡 predefines.tokenCards 预置装置（如爆破装置不计入长期占格/部署上限，仍校验坐标与禁格）
     - 合法 type/direction、坐标在边界内、buildableType 与干员 position 匹配
     - 无重复部署/重叠占位、同屏人数不超过普通与突袭双上限
     - 撤退对象必在场、费用条件不建议三位数（>=100）、结尾为 SkillDaemon
"""

import argparse
import glob
import json
import os
import sys

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
USER_DIR = os.path.join(WORKSPACE, "user")
DEFAULT_BOX = os.path.join(USER_DIR, "Arknights_OperBox_Export.json")
DEFAULT_OPS_FULL = os.path.join(USER_DIR, "owned_operators_full.json")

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

# 常见关卡预置可部署装置（predefines.tokenCards）静态元数据：
# instant_consume=True 表示部署后立即生效自爆/消失，不长期占用地块与部署上限
STAGE_TOKEN_CARDS = {
    "trap_045_dublst": {
        "name": "爆破装置",
        "position": "MELEE",
        "instant_consume": True,
    },
    "trap_001_crate": {"name": "障碍物", "position": "MELEE", "instant_consume": False},
    "trap_002_emp": {"name": "干扰地雷", "position": "MELEE", "instant_consume": True},
    "trap_005_sensor": {
        "name": "侦测器",
        "position": "MELEE",
        "instant_consume": False,
    },
    "trap_006_antidr": {
        "name": "防空符文",
        "position": "RANGED",
        "instant_consume": False,
    },
    "trap_007_ballis": {"name": "弩炮", "position": "MELEE", "instant_consume": False},
    "trap_008_farm": {
        "name": "源石祭坛",
        "position": "MELEE",
        "instant_consume": False,
    },
    "trap_011_ore": {"name": "源石矿脉", "position": "MELEE", "instant_consume": False},
    "trap_012_mine": {"name": "地雷", "position": "MELEE", "instant_consume": True},
    "trap_013_trub": {
        "name": "干扰装置",
        "position": "MELEE",
        "instant_consume": False,
    },
    "trap_020_roadblock": {
        "name": "路障",
        "position": "MELEE",
        "instant_consume": False,
    },
    "trap_032_mound": {"name": "土石堆", "position": "MELEE", "instant_consume": False},
    "trap_080_garage": {
        "name": "便携补给站",
        "position": "MELEE",
        "instant_consume": False,
    },
    "trap_238_hlice": {
        "name": "冰淇淋机",
        "position": "MELEE",
        "instant_consume": False,
    },
}
STAGE_TOKEN_BY_NAME = {v["name"]: {"key": k, **v} for k, v in STAGE_TOKEN_CARDS.items()}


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


def validate_one(json_path, box, ops_full, level_path=None, cm_level_path=None):
    errors = []
    warnings = []

    try:
        with open(json_path, encoding="utf-8") as f:
            hw = json.load(f)
    except Exception as ex:
        return [f"JSON parse failed: {ex}"], warnings, {}

    if not hw.get("stage_name"):
        errors.append("Missing or empty stage_name")
    if hw.get("minimum_required") != "v6.7.0":
        warnings.append(
            f"minimum_required={hw.get('minimum_required')!r} (recommended 'v6.7.0')"
        )
    if hw.get("difficulty") not in (0, 1, 2, 3):
        errors.append(f"Invalid difficulty: {hw.get('difficulty')!r}")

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
                f"Oper missing from user/owned_operators_full.json (run extract_data.py --box): {nm}"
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
        if nm == "丰川祥子" and sk_i == 2 and su != 0:
            warnings.append(
                f"丰川祥子 S2 skill_usage={su}; if keeping default Piano mode, use 0"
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

    # Parse global_forbid_location runes (Unity (row,col) -> MAA (col, rows-1-row))
    forbidden_tiles = set()
    diff = hw.get("difficulty", 3)
    if rows is not None:
        import re

        for src_lv in (lv, lv_cm):
            if not src_lv:
                continue
            for rune in src_lv.get("runes") or []:
                if rune.get("key") != "global_forbid_location":
                    continue
                mask = rune.get("difficultyMask", "ALL")
                if mask == "FOUR_STAR" and diff not in (2, 3):
                    continue
                if mask == "NORMAL" and diff not in (1, 3):
                    continue
                for bb in rune.get("blackboard") or []:
                    if bb.get("key") == "location" and bb.get("valueStr"):
                        for rm in re.finditer(
                            r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", bb["valueStr"]
                        ):
                            r_u, c_u = int(rm.group(1)), int(rm.group(2))
                            forbidden_tiles.add((c_u, (rows - 1) - r_u))

    # Parse sleep tiles, predefined sleeping Caretakers (act42side), and predefined tokenCards
    sleeping_caretakers = set()
    stage_token_cards = {}  # display_name -> {"key", "name", "position", "instant_consume", "initial_cnt"}
    if lv and rows is not None:
        sleep_tiles = {
            (x, y)
            for y in range(rows)
            for x in range(cols)
            if tiles[grid[y][x]].get("tileKey")
            in ("tile_sleep_road", "tile_sleep_wall")
        }
        pre = lv.get("predefines") or {}
        for tk in pre.get("tokenInsts") or []:
            if (tk.get("inst") or {}).get(
                "characterKey"
            ) == "trap_237_hlnpcb" and not tk.get("hidden", False):
                p = tk["position"]
                pt = (int(p["col"]), (rows - 1) - int(p["row"]))
                if pt in sleep_tiles:
                    sleeping_caretakers.add(pt)
        for tc in pre.get("tokenCards") or []:
            ck = (tc.get("inst") or {}).get("characterKey")
            if ck in STAGE_TOKEN_CARDS:
                meta = STAGE_TOKEN_CARDS[ck]
                cnt = int(tc.get("initialCnt", 1) or 1)
                cur = stage_token_cards.get(meta["name"])
                if cur is None:
                    stage_token_cards[meta["name"]] = {
                        "key": ck,
                        **meta,
                        "initial_cnt": cnt,
                    }
                else:
                    cur["initial_cnt"] += cnt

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
            token_meta = None
            if nm in stage_token_cards:
                is_stage_token = True
                token_meta = stage_token_cards[nm]
            elif lv is None and nm in STAGE_TOKEN_BY_NAME:
                is_stage_token = True
                token_meta = STAGE_TOKEN_BY_NAME[nm]

            if not is_stage_token and nm not in oper_names and nm not in group_names:
                errors.append(f"Action {idx}: Deploy {nm!r} not in opers")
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
                elif is_stage_token and token_meta:
                    pos_req = token_meta.get("position")
                if not (0 <= x < cols and 0 <= y < rows):
                    errors.append(
                        f"Action {idx}: out of bounds ({x},{y}) for {cols}x{rows}"
                    )
                else:
                    tile = tiles[grid[y][x]]
                    bt = tile["buildableType"]
                    if pos_req and bt != pos_req and bt != "ALL":
                        errors.append(
                            f"Action {idx}: {nm} ({pos_req}) cannot deploy on ({x},{y}) {tile['tileKey']} ({bt})"
                        )
                    if (x, y) in forbidden_tiles:
                        errors.append(
                            f"Action {idx}: {nm} deployed on rune-forbidden tile ({x},{y})"
                        )
            if (x, y) in occupied:
                errors.append(
                    f"Action {idx}: ({x},{y}) already occupied by {occupied[(x, y)]}"
                )
            if is_stage_token and token_meta:
                token_card_used[nm] = token_card_used.get(nm, 0) + 1
                if (
                    "initial_cnt" in token_meta
                    and token_card_used[nm] > token_meta["initial_cnt"]
                ):
                    errors.append(
                        f"Action {idx}: stage tokenCard {nm!r} deployed {token_card_used[nm]} times "
                        f"(initialCnt={token_meta['initial_cnt']})"
                    )
                if not token_meta.get("instant_consume", False):
                    on_field[f"{nm}#{token_card_used[nm]}"] = (x, y)
                    occupied[(x, y)] = nm
                    max_on_field = max(max_on_field, len(on_field))
                    if strict_limit is not None and len(on_field) > strict_limit:
                        errors.append(
                            f"Action {idx}: on-field count {len(on_field)} exceeds limit {strict_limit} ({char_limits})"
                        )
            else:
                if nm in on_field:
                    errors.append(
                        f"Action {idx}: {nm} already on field at {on_field[nm]}"
                    )
                on_field[nm] = (x, y)
                occupied[(x, y)] = nm
                max_on_field = max(max_on_field, len(on_field))
                if strict_limit is not None and len(on_field) > strict_limit:
                    errors.append(
                        f"Action {idx}: on-field count {len(on_field)} exceeds limit {strict_limit} ({char_limits})"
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
                    if (sx, sy) in sleeping_caretakers:
                        warnings.append(
                            f"Action {idx}: Skill at ({sx},{sy}) targets a sleeping trap_237_hlnpcb "
                            "(never wakes naturally; ensure awake allies hit/heal it 40 times before this action or MAA will stall)"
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
        "stage": hw.get("stage_name"),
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
        "--level", help="普通关 level_*.json 路径（启用坐标/地块/部署上限校验）"
    )
    p.add_argument(
        "--cm-level", help="突袭关 level_*.json 路径（同时校核突袭部署上限）"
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

    if not os.path.exists(args.box):
        sys.exit(
            f"[setup] 未找到个人干员箱: {args.box}\n"
            "请打开 MAA -> 小工具 -> 干员识别 -> 导出到 JSON，保存到 user/Arknights_OperBox_Export.json，"
            "然后运行 uv run python -B src/artificial_nights/extract_data.py --check-env 检查环境。"
        )
    if not os.path.exists(args.ops_full):
        sys.exit(
            f"[setup] 未找到干员解析缓存: {args.ops_full}\n"
            "请先运行 uv run python -B src/artificial_nights/extract_data.py --box 生成缓存（首次使用可先运行 --check-env）。"
        )

    with open(args.box, encoding="utf-8-sig") as f:
        box = {o["name"]: o for o in json.load(f) if o.get("own")}
    with open(args.ops_full, encoding="utf-8") as f:
        ops_full = {o["name"]: o for o in json.load(f)["operators"]}

    if not args.target:
        files = sorted(glob.glob(os.path.join(WORKSPACE, "homework", "*.json")))
    elif os.path.isdir(args.target):
        files = sorted(glob.glob(os.path.join(args.target, "*.json")))
    else:
        files = [args.target]

    if not files:
        sys.exit("No homework JSON files found.")

    any_err = False
    for fp in files:
        errs, warns, st = validate_one(
            fp, box, ops_full, level_path=args.level, cm_level_path=args.cm_level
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
