#!/usr/bin/env python3
"""
Step 4 通用 MAA 作业静态合规校验工具（可复用）：
支持单文件校验或批量校验 homework/*.json，自动检查：
  1. 严格标准 JSON 语法（无注释/无尾逗号）
  2. 必填元数据字段（stage_name、minimum_required、difficulty）
  3. 编队合法性（<= 12 人、无重复、全员已在最新 user/Arknights_OperBox_Export.json 中拥有、所选技能已解锁）
  4. skill_usage 避坑规范（AUTO 技能必为 0、丰川祥子 S2 默认钢琴提醒等）
  5. 操作序列与地图校验（若提供 --level / --cm-level）：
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
    "Deploy", "Skill", "Retreat", "SpeedUp", "BulletTime",
    "SkillUsage", "Output", "SkillDaemon", "MoveCamera", "ResetStopwatch",
    "部署", "技能", "撤退", "二倍速", "子弹时间",
    "技能用法", "打印", "摆完挂机", "移动镜头", "重置全局计时器",
}
VALID_DIRS = {"Left", "Right", "Up", "Down", "None", "左", "右", "上", "下", "无"}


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
        warnings.append(f"minimum_required={hw.get('minimum_required')!r} (recommended 'v6.7.0')")
    if hw.get("difficulty") not in (0, 1, 2, 3):
        errors.append(f"Invalid difficulty: {hw.get('difficulty')!r}")

    opers = hw.get("opers") or []
    if len(opers) > 12:
        errors.append(f"Squad size {len(opers)} > 12")

    oper_names = set()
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
        if nm not in box:
            errors.append(f"Oper not owned in user/Arknights_OperBox_Export.json: {nm}")
            continue
        odata = ops_full.get(nm)
        if not odata:
            errors.append(f"Oper missing from user/owned_operators_full.json (run extract_data.py --box): {nm}")
            continue
        sk_list = [s for s in odata["skills"] if s["index"] == sk_i]
        if not sk_list:
            if not odata["skills"] and su == 0:
                continue
            errors.append(f"Oper {nm} has no skill S{sk_i}")
            continue
        sk = sk_list[0]
        if not sk.get("unlocked"):
            errors.append(f"Oper {nm} S{sk_i} is LOCKED at E{odata['elite']}")
        if sk.get("skillType") in ("AUTO", "PASSIVE") and su != 0:
            errors.append(f"Oper {nm} S{sk_i} is {sk.get('skillType')} but skill_usage={su} (MUST be 0)")
        if nm == "丰川祥子" and sk_i == 2 and su != 0:
            warnings.append(f"丰川祥子 S2 skill_usage={su}; if keeping default Piano mode, use 0")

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
            for rune in (src_lv.get("runes") or []):
                if rune.get("key") != "global_forbid_location":
                    continue
                mask = rune.get("difficultyMask", "ALL")
                if mask == "FOUR_STAR" and diff not in (2, 3):
                    continue
                if mask == "NORMAL" and diff not in (1, 3):
                    continue
                for bb in (rune.get("blackboard") or []):
                    if bb.get("key") == "location" and bb.get("valueStr"):
                        for rm in re.finditer(r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", bb["valueStr"]):
                            r_u, c_u = int(rm.group(1)), int(rm.group(2))
                            forbidden_tiles.add((c_u, (rows - 1) - r_u))

    # Parse sleep tiles and predefined sleeping Caretakers (act42side)
    sleeping_caretakers = set()
    if lv and rows is not None:
        sleep_tiles = {
            (x, y)
            for y in range(rows)
            for x in range(cols)
            if tiles[grid[y][x]].get("tileKey") in ("tile_sleep_road", "tile_sleep_wall")
        }
        for tk in ((lv.get("predefines") or {}).get("tokenInsts") or []):
            if (tk.get("inst") or {}).get("characterKey") == "trap_237_hlnpcb" and not tk.get("hidden", False):
                p = tk["position"]
                pt = (int(p["col"]), (rows - 1) - int(p["row"]))
                if pt in sleep_tiles:
                    sleeping_caretakers.add(pt)

    actions = hw.get("actions") or []
    if not actions:
        errors.append("Empty actions list")

    on_field = {}
    occupied = {}
    max_on_field = 0

    for idx, act in enumerate(actions):
        t = act.get("type", "Deploy")
        if t not in VALID_ACTION_TYPES:
            errors.append(f"Action {idx}: unknown type {t!r}")
        if act.get("costs", 0) >= 100:
            warnings.append(f"Action {idx}: 3-digit costs ({act['costs']}) may suffer OCR errors in MAA")
        if t in ("Deploy", "部署"):
            nm = act.get("name")
            if nm not in oper_names:
                errors.append(f"Action {idx}: Deploy {nm!r} not in opers")
            loc = act.get("location")
            d = act.get("direction")
            if d not in VALID_DIRS:
                errors.append(f"Action {idx}: invalid direction {d!r}")
            if not isinstance(loc, list) or len(loc) != 2:
                errors.append(f"Action {idx}: invalid location {loc!r}")
                continue
            x, y = loc
            if lv and nm in ops_full:
                if not (0 <= x < cols and 0 <= y < rows):
                    errors.append(f"Action {idx}: out of bounds ({x},{y}) for {cols}x{rows}")
                else:
                    tile = tiles[grid[y][x]]
                    bt = tile["buildableType"]
                    pos_req = ops_full[nm]["position"]
                    if bt != pos_req and bt != "ALL":
                        errors.append(
                            f"Action {idx}: {nm} ({pos_req}) cannot deploy on ({x},{y}) {tile['tileKey']} ({bt})"
                        )
                    if (x, y) in forbidden_tiles:
                        errors.append(
                            f"Action {idx}: {nm} deployed on rune-forbidden tile ({x},{y})"
                        )
            if nm in on_field:
                errors.append(f"Action {idx}: {nm} already on field at {on_field[nm]}")
            if (x, y) in occupied:
                errors.append(f"Action {idx}: ({x},{y}) already occupied by {occupied[(x, y)]}")
            on_field[nm] = (x, y)
            occupied[(x, y)] = nm
            max_on_field = max(max_on_field, len(on_field))
            if strict_limit is not None and len(on_field) > strict_limit:
                errors.append(f"Action {idx}: on-field count {len(on_field)} exceeds limit {strict_limit} ({char_limits})")
        elif t in ("Skill", "技能"):
            loc = act.get("location")
            if loc is not None:
                if not isinstance(loc, list) or len(loc) != 2:
                    errors.append(f"Action {idx}: invalid Skill location {loc!r}")
                else:
                    sx, sy = loc
                    if lv and not (0 <= sx < cols and 0 <= sy < rows):
                        errors.append(f"Action {idx}: Skill location ({sx},{sy}) out of bounds for {cols}x{rows}")
                    if (sx, sy) in sleeping_caretakers:
                        warnings.append(
                            f"Action {idx}: Skill at ({sx},{sy}) targets a sleeping trap_237_hlnpcb "
                            "(never wakes naturally; ensure awake allies hit/heal it 40 times before this action or MAA will stall)"
                        )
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
    p.add_argument("target", nargs="?", help="作业 JSON 路径或目录（默认校验 homework/*.json）")
    p.add_argument("--level", help="普通关 level_*.json 路径（启用坐标/地块/部署上限校验）")
    p.add_argument("--cm-level", help="突袭关 level_*.json 路径（同时校核突袭部署上限）")
    p.add_argument("--box", default=DEFAULT_BOX, help="user/Arknights_OperBox_Export.json 路径")
    p.add_argument("--ops-full", default=DEFAULT_OPS_FULL, help="user/owned_operators_full.json 路径")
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
        errs, warns, st = validate_one(fp, box, ops_full, level_path=args.level, cm_level_path=args.cm_level)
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
