#!/usr/bin/env python3
"""
Step 1 通用数据提取工具（可复用）：
从 user/config.json 配置的 arknights_gamedata_dir（即直接包含 excel/ 与 levels/ 的 gamedata 根目录，支持任意数据来源）提取：
  0. --check-env     : 首次使用环境自检（检查 user/config.json、user/Arknights_OperBox_Export.json 与缓存；加 --verify-gamedata 可同时校验外部数据目录可读性）
  1. --box           : 从 user/Arknights_OperBox_Export.json 重建 user/owned_operators_full.json 与 user/owned_operators_summary.txt
                       （内置 sha256 缓存检查，无变更自动跳过，可用 --force 强制刷新）
  2. --stage <query> : 按关卡 code（如 6-6）、stageId（如 main_06-06）或中文名（如 灰石剧场）提取普通+突袭(#f#)关卡数据、
                       预置装置/特殊地块说明、MAA 坐标 ASCII 地图、完整敌方属性、已翻转 MAA 路线与波次，落盘至 temp/
  3. --core-bb <名...> : 从 user/owned_operators_full.json 快速打印指定干员的 Lv7/Lv4 技能 blackboard 详情
  4. --upgrade <SPEC> : 计算假设升练度（如 "塞雷娅:E2Lv40,煌:E2Lv60"）后的精确属性、解锁天赋与技能，输出至 temp/upgrade_targets.json
"""

import argparse
import hashlib
import json
import os
import re
import sys

try:
    from artificial_nights.stage_resolver import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        resolve_stages,
    )
except ImportError:
    from stage_resolver import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        resolve_stages,
    )

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
USER_DIR = os.path.join(WORKSPACE, "user")
TEMP_DIR = os.path.join(WORKSPACE, "temp")
DEFAULT_CONFIG = os.path.join(USER_DIR, "config.json")
DEFAULT_BOX = os.path.join(USER_DIR, "Arknights_OperBox_Export.json")


def is_placeholder_path(path_str):
    if not path_str or not str(path_str).strip():
        return True
    s = str(path_str).strip()
    return ("<" in s and ">" in s) or s in ("TODO", "YOUR_PATH_HERE")


def format_gamedata_guide(config_path=DEFAULT_CONFIG):
    rel_cfg = os.path.relpath(config_path, WORKSPACE)
    return (
        "【首次使用引导 - 配置明日方舟 gamedata 目录】\n"
        "  1. 准备包含 excel/ 与 levels/ 的国服 gamedata 目录，可使用任意来源，例如 clone 以下任一仓库（建议加 --depth 1）：\n"
        "     - https://github.com/Kengxxiao/ArknightsGameData        （路径：zh_CN/gamedata）\n"
        "     - https://github.com/ArknightsAssets/ArknightsGamedata  （路径：cn/gamedata）\n"
        "     - 或其他解包来源 / 仅检出 excel/ 与 levels/ 的自定义 gamedata 目录\n"
        f"  2. 复制 template/config.example.json 为 {rel_cfg}，将 arknights_gamedata_dir 指向本地 gamedata 根目录，例如：\n"
        '     {"arknights_gamedata_dir": "D:\\\\Project\\\\ArknightsGameData\\\\zh_CN\\\\gamedata"}\n'
        '     或 {"arknights_gamedata_dir": "D:\\\\Project\\\\ArknightsGamedata\\\\cn\\\\gamedata"}\n'
        "     （也可通过 --gamedata 或环境变量 ARKNIGHTS_GAMEDATA_DIR 覆盖）"
    )


def format_box_guide(box_path=DEFAULT_BOX):
    rel_box = os.path.relpath(box_path, WORKSPACE)
    return (
        "【首次使用引导 - 导出个人干员箱】\n"
        "  1. 打开 MAA -> 小工具 -> 干员识别 -> 导出到 JSON。\n"
        f"  2. 将导出的 Arknights_OperBox_Export.json 放到 {rel_box}。\n"
        "  3. 运行 uv run python -B src/artificial_nights/extract_data.py --box 生成个人干员解析缓存。"
    )


def normalize_gamedata_dir(path_str):
    p = os.path.normpath(os.path.expanduser(path_str.strip()))
    for cand in (
        p,
        os.path.join(p, "gamedata"),
        os.path.join(p, "zh_CN", "gamedata"),
        os.path.join(p, "cn", "gamedata"),
    ):
        try:
            if os.path.isdir(os.path.join(cand, "excel")):
                return cand
        except OSError:
            pass
    return p


def resolve_gamedata_dir(cli_gamedata=None, config_path=DEFAULT_CONFIG):
    if cli_gamedata and not is_placeholder_path(cli_gamedata):
        return normalize_gamedata_dir(cli_gamedata)
    if config_path and os.path.exists(config_path):
        try:
            with open(config_path, encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except Exception as ex:
            sys.exit(
                f"[config] 无法解析 {config_path}: {ex}\n\n{format_gamedata_guide(config_path)}"
            )
        raw = cfg.get("arknights_gamedata_dir")
        if raw and not is_placeholder_path(raw):
            return normalize_gamedata_dir(raw)
    env_dir = os.environ.get("ARKNIGHTS_GAMEDATA_DIR")
    if env_dir and not is_placeholder_path(env_dir):
        return normalize_gamedata_dir(env_dir)
    sys.exit(
        f"[config] 未配置有效的 arknights_gamedata_dir（检查 {config_path}）。\n\n{format_gamedata_guide(config_path)}"
    )


def check_environment(
    config_path=DEFAULT_CONFIG,
    box_path=DEFAULT_BOX,
    cli_gamedata=None,
    verify_gamedata=False,
):
    """检查首次使用所需的个人配置、干员箱与解析缓存，输出引导信息并返回退出码（0=就绪, 1=缺少配置/干员箱, 2=仅需重建缓存）。"""
    print("=== ArtificialNights 环境自检 ===")
    setup_missing = []
    need_sync = False

    # 1. Check gamedata config
    raw_gd = None
    gd_source = None
    if cli_gamedata and not is_placeholder_path(cli_gamedata):
        raw_gd, gd_source = cli_gamedata, "--gamedata"
    elif config_path and os.path.exists(config_path):
        try:
            with open(config_path, encoding="utf-8-sig") as f:
                cfg = json.load(f)
            val = cfg.get("arknights_gamedata_dir")
            if val and not is_placeholder_path(val):
                raw_gd, gd_source = val, os.path.relpath(config_path, WORKSPACE)
            else:
                print(
                    f"[MISSING] {os.path.relpath(config_path, WORKSPACE)} 中的 arknights_gamedata_dir 未填写或仍为占位符"
                )
                setup_missing.append("gamedata")
        except Exception as ex:
            print(
                f"[ERROR] {os.path.relpath(config_path, WORKSPACE)} JSON 格式错误: {ex}"
            )
            setup_missing.append("gamedata")
    elif os.environ.get("ARKNIGHTS_GAMEDATA_DIR") and not is_placeholder_path(
        os.environ.get("ARKNIGHTS_GAMEDATA_DIR")
    ):
        raw_gd, gd_source = (
            os.environ["ARKNIGHTS_GAMEDATA_DIR"],
            "env:ARKNIGHTS_GAMEDATA_DIR",
        )
    else:
        print(
            f"[MISSING] 未找到个人配置文件: {os.path.relpath(config_path, WORKSPACE)}"
        )
        setup_missing.append("gamedata")

    if raw_gd:
        resolved_gd = normalize_gamedata_dir(raw_gd)
        stage_tbl = os.path.join(resolved_gd, "excel", "stage_table.json")
        char_tbl = os.path.join(resolved_gd, "excel", "character_table.json")
        try:
            gd_readable = os.path.isfile(stage_tbl) and os.path.isfile(char_tbl)
        except OSError:
            gd_readable = False

        if gd_readable:
            if os.path.normpath(raw_gd) != resolved_gd:
                print(
                    f"[OK] 游戏数据配置 ({gd_source}): {raw_gd} -> {resolved_gd}（核心表可读）"
                )
            else:
                print(f"[OK] 游戏数据配置 ({gd_source}): {resolved_gd}（核心表可读）")
        elif verify_gamedata:
            print(
                f"[MISSING] gamedata 目录不可用或缺少 excel/stage_table.json: {resolved_gd}"
            )
            setup_missing.append("gamedata")
        else:
            print(
                f"[OK] 游戏数据配置 ({gd_source}): {resolved_gd}（注：未校验外部磁盘，可加 --verify-gamedata 核验）"
            )

    # 2. Check operator box export
    box_ok = False
    rel_box = os.path.relpath(box_path, WORKSPACE)
    if not os.path.exists(box_path):
        print(f"[MISSING] 未找到 MAA 干员箱导出文件: {rel_box}")
        setup_missing.append("box")
    else:
        try:
            with open(box_path, encoding="utf-8-sig") as f:
                box_data = json.load(f)
            if not isinstance(box_data, list):
                raise ValueError("根节点应为 JSON 数组")
            owned_cnt = sum(1 for o in box_data if isinstance(o, dict) and o.get("own"))
            print(
                f"[OK] 个人干员箱已就绪: {rel_box}（共 {len(box_data)} 条，已拥有 {owned_cnt} 名干员）"
            )
            box_ok = True
        except Exception as ex:
            print(f"[ERROR] 无法解析 {rel_box}: {ex}")
            setup_missing.append("box")

    # 3. Check derived box cache
    cache_path = os.path.join(USER_DIR, "owned_operators_full.json")
    rel_cache = os.path.relpath(cache_path, WORKSPACE)
    if box_ok:
        if is_box_cache_fresh(box_path):
            print(f"[OK] 干员解析缓存已同步: {rel_cache}")
        else:
            state = (
                "已过期（与当前干员箱不一致）"
                if os.path.exists(cache_path)
                else "尚未生成"
            )
            print(f"[SYNC] 干员解析缓存{state}: {rel_cache}")
            need_sync = True
    else:
        print(f"[WAIT] 干员解析缓存 ({rel_cache}) 需先就绪 {rel_box}")

    if setup_missing:
        print("\n--- 需要完成的首次环境配置 ---")
        if "gamedata" in setup_missing:
            print(format_gamedata_guide(config_path))
        if "box" in setup_missing:
            print(format_box_guide(box_path))
        print("\n配置完成后请运行：")
        print(
            "  uv run python -B src/artificial_nights/extract_data.py --check-env --verify-gamedata"
        )
        print("  uv run python -B src/artificial_nights/extract_data.py --box")
        return 1

    if need_sync:
        print("\n下一步：请运行以下命令生成/同步个人干员解析缓存：")
        print("  uv run python -B src/artificial_nights/extract_data.py --box")
        return 2

    print("\n[READY] 环境全部就绪，可以直接开始关卡数据提取与攻略制作。")
    return 0


def strip_tags(text):
    if not text:
        return ""
    return re.sub(r"<[^>]+>", "", str(text))


def format_desc(desc, blackboard):
    if not desc:
        return ""
    bb = {}
    for item in blackboard or []:
        k = item.get("key")
        if k is not None:
            bb[k.lower()] = item.get("value", item.get("valueStr", ""))

    def repl(m):
        expr = m.group(1)
        neg = False
        if expr.startswith("-"):
            neg = True
            expr = expr[1:]
        if ":" in expr:
            key, fmt = expr.split(":", 1)
        else:
            key, fmt = expr, ""
        val = bb.get(key.lower())
        if val is None:
            return m.group(0)
        if isinstance(val, (int, float)):
            if neg:
                val = -val
            if "%" in fmt:
                pct = val * 100
                return (
                    f"{int(round(pct))}%"
                    if abs(pct - round(pct)) < 1e-6
                    else f"{pct:.1f}%"
                )
            if ".0" in fmt or "0.0" in fmt:
                return f"{val:.1f}"
            return (
                str(int(round(val))) if abs(val - round(val)) < 1e-6 else f"{val:.2f}"
            )
        return str(val)

    return strip_tags(re.sub(r"\{([^}]+)\}", repl, desc))


def load_game_json(gamedata_dir, rel_path):
    full_path = os.path.join(gamedata_dir, rel_path)
    if not os.path.isfile(full_path):
        sys.exit(
            f"[gamedata] 无法读取游戏数据文件: {full_path}\n"
            "请确认 user/config.json 中的 arknights_gamedata_dir 路径正确且当前进程有权访问外部目录。\n\n"
            f"{format_gamedata_guide()}"
        )
    with open(full_path, encoding="utf-8") as f:
        return json.load(f)


def parse_phase(phase_val):
    if isinstance(phase_val, int):
        return phase_val
    if isinstance(phase_val, str):
        m = re.search(r"(\d+)", phase_val)
        return int(m.group(1)) if m else 0
    return 0


def interpolate_stats(phase_data, level):
    kfs = phase_data["attributesKeyFrames"]
    if len(kfs) == 1 or level <= kfs[0]["level"]:
        return dict(kfs[0]["data"])
    if level >= kfs[-1]["level"]:
        return dict(kfs[-1]["data"])
    lo, hi = kfs[0], kfs[-1]
    for i in range(len(kfs) - 1):
        if kfs[i]["level"] <= level <= kfs[i + 1]["level"]:
            lo, hi = kfs[i], kfs[i + 1]
            break
    ratio = (level - lo["level"]) / (hi["level"] - lo["level"])
    out = {}
    int_keys = {
        "maxHp",
        "atk",
        "def",
        "cost",
        "blockCnt",
        "maxDeckStackCnt",
        "maxDeployCount",
        "tauntLevel",
    }
    for k, v0 in lo["data"].items():
        v1 = hi["data"].get(k, v0)
        if (
            isinstance(v0, (int, float))
            and isinstance(v1, (int, float))
            and not isinstance(v0, bool)
        ):
            val = v0 + (v1 - v0) * ratio
            out[k] = round(val) if k in int_keys else round(val, 3)
        else:
            out[k] = v0
    return out


def get_range_grids(range_table, range_id):
    if not range_id or range_id not in range_table:
        return []
    return [(g["col"], g["row"]) for g in range_table[range_id].get("grids", [])]


def file_sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def is_box_cache_fresh(box_path):
    cache_path = os.path.join(USER_DIR, "owned_operators_full.json")
    if not os.path.exists(cache_path) or not os.path.exists(box_path):
        return False
    try:
        with open(cache_path, encoding="utf-8") as f:
            meta = json.load(f).get("source_meta", {})
        return meta.get("box_sha256") == file_sha256(box_path)
    except Exception:
        return False


def apply_potentials(stats, cdata, pot):
    pot_descs = []
    amap = {
        "MAX_HP": "maxHp",
        "0": "maxHp",
        "ATK": "atk",
        "1": "atk",
        "DEF": "def",
        "2": "def",
        "MAGIC_RESISTANCE": "magicResistance",
        "3": "magicResistance",
        "COST": "cost",
        "4": "cost",
        "ATTACK_SPEED": "attackSpeed",
        "7": "attackSpeed",
        "RESPAWN_TIME": "respawnTime",
        "21": "respawnTime",
    }
    for pi in range(min(max(0, pot - 1), len(cdata.get("potentialRanks") or []))):
        pr = cdata["potentialRanks"][pi]
        pot_descs.append(f"P{pi + 2}:{pr.get('description', '')}")
        buff = pr.get("buff") or {}
        mods = (buff.get("attributes") or {}).get("attributeModifiers") or []
        for mod in mods:
            k = amap.get(str(mod.get("attributeType")))
            if k and k in stats:
                stats[k] = round(stats[k] + mod.get("value", 0), 3)
    return pot_descs


def extract_owned_operators(gamedata_dir_getter, box_path, force=False):
    if not os.path.exists(box_path):
        sys.exit(
            f"[box] 未找到干员箱导出文件: {box_path}\n\n{format_box_guide(box_path)}"
        )
    if not force and is_box_cache_fresh(box_path):
        print(
            f"[box] user/owned_operators_full.json is already up-to-date with {os.path.relpath(box_path, WORKSPACE)} (use --force to rebuild)."
        )
        return

    gamedata_dir = (
        gamedata_dir_getter() if callable(gamedata_dir_getter) else gamedata_dir_getter
    )
    os.makedirs(USER_DIR, exist_ok=True)
    with open(box_path, encoding="utf-8-sig") as f:
        box = json.load(f)

    char_table = load_game_json(
        gamedata_dir, os.path.join("excel", "character_table.json")
    )
    skill_table = load_game_json(
        gamedata_dir, os.path.join("excel", "skill_table.json")
    )
    range_table = load_game_json(
        gamedata_dir, os.path.join("excel", "range_table.json")
    )

    owned = [op for op in box if op.get("own")]
    owned.sort(key=lambda x: (x["elite"], x["level"], x["rarity"]), reverse=True)

    full_ops = []
    summary_lines = [f"=== Owned Operators Total: {len(owned)} ==="]
    token_keys = set()

    for op in owned:
        cid = op["id"]
        cdata = char_table.get(cid)
        if not cdata:
            summary_lines.append(f"MISSING IN CHAR_TABLE: {cid} {op['name']}")
            continue

        elite = op["elite"]
        level = op["level"]
        pot = op["potential"]
        phases = cdata.get("phases", [])
        phase = phases[min(elite, len(phases) - 1)]
        stats = interpolate_stats(phase, level)
        pot_descs = apply_potentials(stats, cdata, pot)
        range_id = phase.get("rangeId")
        range_grids = get_range_grids(range_table, range_id)

        talents_out = []
        for t in cdata.get("talents") or []:
            best = None
            for cand in t.get("candidates") or []:
                uc = cand.get("unlockCondition") or {}
                req_phase = parse_phase(uc.get("phase", 0))
                req_lv = uc.get("level", 1)
                req_pot = cand.get("requiredPotentialRank", 0)
                if (elite > req_phase or (elite == req_phase and level >= req_lv)) and (
                    pot - 1
                ) >= req_pot:
                    best = cand
            if best:
                talents_out.append(
                    {
                        "name": best.get("name"),
                        "desc": format_desc(
                            best.get("description"), best.get("blackboard")
                        ),
                        "blackboard": best.get("blackboard"),
                        "rangeId": best.get("rangeId"),
                    }
                )

        skills_out = []
        for si, sk in enumerate(cdata.get("skills") or [], start=1):
            req_phase = parse_phase((sk.get("unlockCond") or {}).get("phase", 0))
            unlocked = elite >= req_phase
            sk_id = sk.get("skillId")
            if sk.get("overrideTokenKey"):
                token_keys.add(sk["overrideTokenKey"])
            if cdata.get("tokenKey"):
                token_keys.add(cdata["tokenKey"])
            sdata = skill_table.get(sk_id) if sk_id else None
            if not sdata:
                continue
            levels = sdata.get("levels", [])
            lv7 = levels[min(6, len(levels) - 1)] if levels else {}
            lv4 = levels[min(3, len(levels) - 1)] if levels else {}
            lv10 = levels[-1] if levels else {}
            sp7 = lv7.get("spData") or {}
            sp4 = lv4.get("spData") or {}
            sk_range_id = lv7.get("rangeId") or range_id
            skills_out.append(
                {
                    "index": si,
                    "skillId": sk_id,
                    "unlocked": unlocked,
                    "name": lv7.get("name", ""),
                    "skillType": lv7.get("skillType"),
                    "spType": sp7.get("spType"),
                    "initSp_lv7": sp7.get("initSp"),
                    "spCost_lv7": sp7.get("spCost"),
                    "maxChargeTime_lv7": sp7.get("maxChargeTime"),
                    "duration_lv7": lv7.get("duration"),
                    "initSp_lv4": sp4.get("initSp"),
                    "spCost_lv4": sp4.get("spCost"),
                    "maxChargeTime_lv4": sp4.get("maxChargeTime"),
                    "duration_lv4": lv4.get("duration"),
                    "rangeId": sk_range_id,
                    "rangeGrids": get_range_grids(range_table, sk_range_id),
                    "desc_lv7": format_desc(
                        lv7.get("description"), lv7.get("blackboard")
                    ),
                    "desc_lv4": format_desc(
                        lv4.get("description"), lv4.get("blackboard")
                    ),
                    "desc_lv10": format_desc(
                        lv10.get("description"), lv10.get("blackboard")
                    ),
                    "blackboard_lv7": lv7.get("blackboard"),
                    "blackboard_lv4": lv4.get("blackboard"),
                }
            )

        trait = format_desc(cdata.get("description"), None)
        if cdata.get("trait") and cdata["trait"].get("candidates"):
            best_tr = None
            for cand in cdata["trait"]["candidates"]:
                if elite >= parse_phase(
                    (cand.get("unlockCondition") or {}).get("phase", 0)
                ):
                    best_tr = cand
            if best_tr and best_tr.get("overrideDescripton"):
                trait = format_desc(
                    best_tr["overrideDescripton"], best_tr.get("blackboard")
                )

        entry = {
            "id": cid,
            "name": cdata.get("name", op["name"]),
            "rarity": op["rarity"],
            "elite": elite,
            "level": level,
            "potential": pot,
            "profession": cdata.get("profession"),
            "subProfessionId": cdata.get("subProfessionId"),
            "position": cdata.get("position"),
            "tagList": cdata.get("tagList"),
            "trait": trait,
            "stats": {
                k: stats.get(k)
                for k in (
                    "maxHp",
                    "atk",
                    "def",
                    "magicResistance",
                    "cost",
                    "blockCnt",
                    "baseAttackTime",
                    "attackSpeed",
                    "respawnTime",
                )
            },
            "rangeId": range_id,
            "rangeGrids": range_grids,
            "potentials": pot_descs,
            "talents": talents_out,
            "skills": skills_out,
            "tokenKey": cdata.get("tokenKey"),
        }
        full_ops.append(entry)

        s = entry["stats"]
        summary_lines.append(
            f"\n[{op['rarity']}★ E{elite} Lv{level} P{pot}] {entry['name']} ({cid}) | "
            f"{entry['profession']}/{entry['subProfessionId']} ({entry['position']}) | "
            f"Cost={s['cost']} Blk={s['blockCnt']} HP={s['maxHp']} ATK={s['atk']} DEF={s['def']} "
            f"RES={s['magicResistance']} BAT={s['baseAttackTime']}s ASPD={s['attackSpeed']} Respawn={s['respawnTime']}s"
        )
        summary_lines.append(f"  Trait: {trait}")
        summary_lines.append(f"  Range({range_id}): {range_grids}")
        for t in talents_out:
            summary_lines.append(f"  Talent [{t['name']}]: {t['desc']}")
        for sk in skills_out:
            if sk["unlocked"]:
                summary_lines.append(
                    f"  S{sk['index']} [{sk['name']}] ({sk['skillType']}/{sk['spType']}, "
                    f"lv7: init={sk['initSp_lv7']}, sp={sk['spCost_lv7']}, dur={sk['duration_lv7']}s | "
                    f"lv4: init={sk['initSp_lv4']}, sp={sk['spCost_lv4']}, dur={sk['duration_lv4']}s): {sk['desc_lv7']}"
                )
            else:
                summary_lines.append(
                    f"  S{sk['index']} [{sk['name']}] (LOCKED at E{elite})"
                )

    tokens_out = {}
    for tk in sorted(token_keys):
        if tk in char_table:
            tdata = char_table[tk]
            tokens_out[tk] = {
                "name": tdata.get("name"),
                "position": tdata.get("position"),
                "description": strip_tags(tdata.get("description")),
                "phases": [
                    {
                        "phase": pi,
                        "rangeId": ph.get("rangeId"),
                        "rangeGrids": get_range_grids(range_table, ph.get("rangeId")),
                        "kfs": ph.get("attributesKeyFrames"),
                    }
                    for pi, ph in enumerate(tdata.get("phases", []))
                ],
                "talents": [
                    [
                        {
                            "name": c.get("name"),
                            "desc": format_desc(
                                c.get("description"), c.get("blackboard")
                            ),
                        }
                        for c in (t.get("candidates") or [])
                    ]
                    for t in (tdata.get("talents") or [])
                ],
            }

    out_obj = {
        "source_meta": {
            "box_file": os.path.basename(box_path),
            "box_mtime": os.path.getmtime(box_path),
            "box_sha256": file_sha256(box_path),
            "operator_count": len(full_ops),
            "token_count": len(tokens_out),
        },
        "operators": full_ops,
        "tokens": tokens_out,
    }
    full_path = os.path.join(USER_DIR, "owned_operators_full.json")
    sum_path = os.path.join(USER_DIR, "owned_operators_summary.txt")
    with open(full_path, "w", encoding="utf-8") as f:
        json.dump(out_obj, f, ensure_ascii=False, indent=2)
    with open(sum_path, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    print(
        f"[box] Wrote {full_path} ({len(full_ops)} ops, {len(tokens_out)} tokens) and {sum_path} ({len(summary_lines)} lines)"
    )


def resolve_enemy(enemy_db, handbook_data, eid, elv=0, ov=None):
    ov = ov or {}
    merged_attrs = {}
    merged_top = {}
    for lvl_entry in enemy_db.get(eid, []):
        if lvl_entry["level"] <= elv:
            ed = lvl_entry["enemyData"]
            for k, v in ed.items():
                if k == "attributes":
                    for ak, av in v.items():
                        if isinstance(av, dict) and av.get("m_defined"):
                            merged_attrs[ak] = av.get("m_value")
                elif isinstance(v, dict) and v.get("m_defined"):
                    merged_top[k] = v.get("m_value")
                elif k in ("talentBlackboard", "skills", "spData") and v:
                    merged_top[k] = v
    for k, v in ov.items():
        if k == "attributes" and isinstance(v, dict):
            for ak, av in v.items():
                if isinstance(av, dict) and av.get("m_defined"):
                    merged_attrs[ak] = av.get("m_value")
        elif isinstance(v, dict) and v.get("m_defined"):
            merged_top[k] = v.get("m_value")
        elif k in ("talentBlackboard", "skills", "spData") and v:
            merged_top[k] = v

    hb = handbook_data.get(eid, {})
    return {
        "id": eid,
        "level": elv,
        "name": merged_top.get("name") or hb.get("name") or eid,
        "levelType": merged_top.get("levelType") or hb.get("enemyLevel"),
        "motion": merged_top.get("motion"),
        "applyWay": merged_top.get("applyWay"),
        "rangeRadius": merged_top.get("rangeRadius"),
        "lifePointReduce": merged_top.get("lifePointReduce", 1),
        "notCountInTotal": merged_top.get("notCountInTotal", False),
        "damageType": hb.get("damageType"),
        "attrs": merged_attrs,
        "talentBlackboard": merged_top.get("talentBlackboard"),
        "skills": merged_top.get("skills"),
        "spData": merged_top.get("spData"),
        "ability": strip_tags(hb.get("ability") or ""),
        "abilityList": [
            strip_tags(a.get("text", "")) for a in (hb.get("abilityList") or [])
        ],
        "desc": strip_tags(
            merged_top.get("description") or hb.get("description") or ""
        ),
    }


def tile_sym(t):
    tk = t.get("tileKey", "")
    bt = t.get("buildableType", "")
    if "flystart" in tk:
        return "F "
    if "start" in tk:
        return "S "
    if "end" in tk:
        return "E "
    if "hole" in tk:
        return "H "
    if "telin" in tk:
        return "TI"
    if "telout" in tk:
        return "TO"
    if "wall" in tk and bt == "RANGED":
        return "R "
    if "road" in tk and bt == "MELEE":
        return ". "
    if "floor" in tk:
        return "_ "
    if "forbidden" in tk:
        return "##"
    if "fence" in tk:
        return "=="
    if "grass" in tk:
        return "G "
    if "iceturret" in tk:
        return "IT"
    if "ice" in tk:
        return "IC"
    return tk.replace("tile_", "")[:2].upper().ljust(2)


def extract_stage(gamedata_dir, query, slug=None, stage_source="local"):
    os.makedirs(TEMP_DIR, exist_ok=True)
    stage_table = load_game_json(
        gamedata_dir, os.path.join("excel", "stage_table.json")
    )
    enemy_db_raw = load_game_json(
        gamedata_dir, os.path.join("levels", "enemydata", "enemy_database.json")
    )
    enemy_handbook = load_game_json(
        gamedata_dir, os.path.join("excel", "enemy_handbook_table.json")
    )
    char_table = load_game_json(
        gamedata_dir, os.path.join("excel", "character_table.json")
    )
    skill_table = load_game_json(
        gamedata_dir, os.path.join("excel", "skill_table.json")
    )

    camp_path = os.path.join(gamedata_dir, "excel", "campaign_table.json")
    camp_table = (
        load_game_json(gamedata_dir, os.path.join("excel", "campaign_table.json"))
        if os.path.exists(camp_path)
        else {}
    )

    enemy_db = {e["Key"]: e["Value"] for e in enemy_db_raw["enemies"]}
    handbook_data = enemy_handbook.get("enemyData", {})
    tile_info = stage_table.get("tileInfo", {})

    try:
        resolved = resolve_stages(
            query,
            source=stage_source,
            expand_hard=True,
            stage_table=stage_table,
            gamedata_dir=gamedata_dir,
        )
    except (StageNotFoundError, ValueError, RuntimeError) as ex:
        sys.exit(f"[stage] {ex}")

    stages_map = stage_table["stages"]
    matches = []
    matched_ids = set()
    for rec in resolved:
        sid = rec.stage_id
        if sid not in stages_map and rec.base_stage_id in stages_map:
            sid = rec.base_stage_id
        if sid in stages_map and sid not in matched_ids:
            matches.append((sid, stages_map[sid]))
            matched_ids.add(sid)

    if not matches:
        sys.exit(
            f"[stage] Resolved stage IDs {[r.stage_id for r in resolved]} not found in local stage_table.json"
        )

    # Ensure hardStagedId / #f# / #s are expanded in local stage_table as well (e.g. when source='prts_plus')
    for sid, s in list(matches):
        hsid = s.get("hardStagedId")
        extra_ids = [hsid] if hsid else []
        if "#" not in sid:
            extra_ids.extend((f"{sid}#f#", f"{sid}#s"))
        for cid in extra_ids:
            if cid and cid in stages_map and cid not in matched_ids:
                matches.append((cid, stages_map[cid]))
                matched_ids.add(cid)

    safe_slug = slug or re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "_", query.strip()).strip(
        "_"
    )
    lines = [f"=== Stage Query: {query} (matched {len(matches)} entries) ==="]
    level_ids = []
    for sid, s in matches:
        lines.append(
            f"stageId={sid} | code={s.get('code')} | name={s.get('name')} | "
            f"difficulty={s.get('difficulty')} | stageType={s.get('stageType')} | levelId={s.get('levelId')} | "
            f"dangerLevel={s.get('dangerLevel')} | hardStagedId={s.get('hardStagedId')} | "
            f"description={strip_tags(s.get('description', ''))}"
        )
        if camp_table and sid in camp_table.get("campaigns", {}):
            lines.append(
                "  CampaignTable: "
                + json.dumps(camp_table["campaigns"][sid], ensure_ascii=False)
            )
        lid = s.get("levelId")
        if lid and lid not in level_ids:
            level_ids.append(lid)

    all_enemies_parsed = {}
    exported_levels = []
    for lid in level_ids:
        full = os.path.join(gamedata_dir, "levels", lid.lower() + ".json")
        if not os.path.exists(full):
            lines.append(f"MISSING LEVEL FILE: {full}")
            continue
        with open(full, encoding="utf-8") as f:
            lv = json.load(f)

        out_json_name = os.path.basename(lid.lower()) + ".json"
        out_json_path = os.path.join(TEMP_DIR, out_json_name)
        with open(out_json_path, "w", encoding="utf-8") as f:
            json.dump(lv, f, ensure_ascii=False, indent=2)
        exported_levels.append(out_json_path)

        lines.append(
            f"\n================ LEVEL {out_json_name} ({lid}) ================"
        )
        lines.append(
            "Options: " + json.dumps(lv.get("options", {}), ensure_ascii=False)
        )
        for field in ("runes", "globalBuffs", "extraRoutes", "branches"):
            if lv.get(field):
                lines.append(f"{field}: " + json.dumps(lv[field], ensure_ascii=False))

        md = lv["mapData"]
        grid = md["map"]
        tiles = md["tiles"]
        rows, cols = len(grid), len(grid[0])

        def to_maa(pos):
            return (pos["col"], (rows - 1) - pos["row"])

        if lv.get("predefines"):
            pre = lv["predefines"]
            lines.append("Predefines (raw): " + json.dumps(pre, ensure_ascii=False))
            seen_keys = set()
            for bucket in (
                "characterInsts",
                "tokenInsts",
                "characterCards",
                "tokenCards",
            ):
                for item in pre.get(bucket) or []:
                    pos = item.get("position")
                    inst = item.get("inst") or {}
                    ck = inst.get("characterKey")
                    if pos is not None:
                        lines.append(
                            f"  [{bucket}] alias={item.get('alias')} key={ck} MAA_pos={to_maa(pos)} dir={item.get('direction')}"
                        )
                    if ck and ck not in seen_keys and ck in char_table:
                        seen_keys.add(ck)
                        c = char_table[ck]
                        lines.append(
                            f"  [Predefine Unit {ck}] name={c.get('name')} desc={strip_tags(c.get('description', ''))}"
                        )
                        if c.get("phases"):
                            p = c["phases"][-1]
                            lines.append(
                                f"    attrs={p.get('attributesKeyFrames', [{}])[-1].get('data')} rangeId={p.get('rangeId')}"
                            )
                        for sk in c.get("skills") or []:
                            skid = sk.get("skillId")
                            if skid and skid in skill_table:
                                lv0 = skill_table[skid]["levels"][0]
                                lines.append(
                                    f"    skill [{lv0.get('name')}] ({skid}): {strip_tags(lv0.get('description', ''))} "
                                    f"sp={lv0.get('spData')} dur={lv0.get('duration')} bb={lv0.get('blackboard')}"
                                )

        lines.append(
            f"\nMap dimensions: {cols} cols (x: 0..{cols - 1}) x {rows} rows (y: 0..{rows - 1})"
        )
        tile_summary = {}
        used_tile_keys = set()
        for y in range(rows):
            for x in range(cols):
                t = tiles[grid[y][x]]
                tk = t.get("tileKey")
                used_tile_keys.add(tk)
                key = (
                    tk,
                    t.get("buildableType"),
                    t.get("passableMask"),
                    t.get("heightType"),
                    json.dumps(t.get("blackboard"), ensure_ascii=False),
                )
                tile_summary.setdefault(key, []).append((x, y))

        lines.append("\nTile types:")
        for k, coords in tile_summary.items():
            lines.append(f"  {k}: count={len(coords)} coords={coords}")

        tile_desc_lines = [
            f"  {tk}: name={tile_info[tk].get('name')} | desc={strip_tags(tile_info[tk].get('description', ''))}"
            for tk in sorted(used_tile_keys)
            if tk in tile_info and tile_info[tk].get("description")
        ]
        if tile_desc_lines:
            lines.append("\nSpecial TileInfo:")
            lines.extend(tile_desc_lines)

        lines.append(f"\nASCII Map (MAA coords x=0..{cols - 1}, y=0..{rows - 1}):")
        lines.append("    " + " ".join(f"{x:2d}" for x in range(cols)))
        for y in range(rows):
            lines.append(
                f"y={y:2d} "
                + " ".join(tile_sym(tiles[grid[y][x]]) for x in range(cols))
            )

        enemies_parsed = {}
        for ref in lv.get("enemyDbRefs", []):
            eid = ref["id"]
            elv = ref.get("level", 0)
            key = f"{eid}#lv{elv}" if eid in enemies_parsed else eid
            enemies_parsed[key] = resolve_enemy(
                enemy_db, handbook_data, eid, elv, ref.get("overwrittenData")
            )

        # Catch summoned/derivative enemy IDs referenced inside level json
        raw_str = json.dumps(lv, ensure_ascii=False)
        for extra_eid in sorted(set(re.findall(r"enemy_\d+_[a-zA-Z0-9_]+", raw_str))):
            if extra_eid not in enemies_parsed and extra_eid in enemy_db:
                enemies_parsed[extra_eid] = resolve_enemy(
                    enemy_db, handbook_data, extra_eid, 0, None
                )

        lines.append(f"\nEnemies in stage ({len(enemies_parsed)}):")
        for ek, ed in enemies_parsed.items():
            lines.append(
                f"  [{ek}] (lv={ed['level']}) {ed['name']} | levelType={ed['levelType']} | "
                f"motion={ed['motion']} | applyWay={ed['applyWay']} | dmgType={ed['damageType']} | "
                f"rangeRadius={ed['rangeRadius']} | lp={ed['lifePointReduce']} | notCount={ed['notCountInTotal']}"
            )
            lines.append(f"    Attrs: {json.dumps(ed['attrs'], ensure_ascii=False)}")
            if ed["ability"]:
                lines.append(f"    Ability: {ed['ability']}")
            if ed["abilityList"]:
                lines.append(f"    AbilityList: {' ; '.join(ed['abilityList'])}")
            if ed["desc"]:
                lines.append(f"    Desc: {ed['desc']}")
            if ed["talentBlackboard"]:
                lines.append(
                    f"    TalentBB: {json.dumps(ed['talentBlackboard'], ensure_ascii=False)}"
                )
            if ed["skills"]:
                lines.append(
                    f"    Skills: {json.dumps(ed['skills'], ensure_ascii=False)}"
                )

        all_enemies_parsed.update(enemies_parsed)

        lines.append("\nRoutes (ALREADY CONVERTED TO MAA (x, y)):")
        for idx, r in enumerate(lv.get("routes", [])):
            if not r or r.get("motionMode") == "E_NUM":
                continue
            sp = to_maa(r["startPosition"])
            ep = to_maa(r["endPosition"])
            cps = []
            for cp in r.get("checkpoints") or []:
                t = cp["type"]
                if t == "MOVE":
                    cps.append(f"MOVE{to_maa(cp['position'])}")
                elif t == "WAIT_FOR_SECONDS":
                    cps.append(f"WAIT({cp['time']}s)")
                elif t == "DISAPPEAR":
                    cps.append("DISAPPEAR")
                elif t == "APPEAR_AT_POS":
                    cps.append(f"APPEAR{to_maa(cp['position'])}")
                else:
                    cps.append(f"{t}{to_maa(cp['position'])}(t={cp.get('time', 0)})")
            lines.append(
                f"  R{idx:2d} [{r.get('motionMode')}]: START{sp} -> {' -> '.join(cps)} -> END{ep}"
            )

        lines.append("\nWaves:")
        for wi, w in enumerate(lv.get("waves", [])):
            lines.append(
                f"  Wave {wi}: preDelay={w.get('preDelay')} postDelay={w.get('postDelay')} "
                f"maxTimeWaitingForNextWave={w.get('maxTimeWaitingForNextWave')}"
            )
            for fi, frag in enumerate(w.get("fragments", [])):
                lines.append(f"    Fragment {fi}: preDelay={frag.get('preDelay')}")
                for ai, act in enumerate(frag.get("actions", [])):
                    lines.append(
                        f"      Action {ai}: type={act.get('actionType')} key={act.get('key')} "
                        f"count={act.get('count')} preDelay={act.get('preDelay')} interval={act.get('interval')} "
                        f"routeIndex={act.get('routeIndex')} blockFragment={act.get('blockFragment')} "
                        f"dontBlockWave={act.get('dontBlockWave')}"
                    )

    enemies_path = os.path.join(TEMP_DIR, f"enemies_{safe_slug}.json")
    summary_path = os.path.join(TEMP_DIR, f"stage_{safe_slug}_summary.txt")
    with open(enemies_path, "w", encoding="utf-8") as f:
        json.dump(all_enemies_parsed, f, ensure_ascii=False, indent=2)
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(
        f"[stage] Wrote {summary_path} ({len(lines)} lines), {enemies_path} ({len(all_enemies_parsed)} enemies), levels={exported_levels}"
    )


def dump_core_bb(names):
    cache_path = os.path.join(USER_DIR, "owned_operators_full.json")
    if not os.path.exists(cache_path):
        sys.exit(
            f"[core-bb] 未找到干员解析缓存: {cache_path}\n"
            "请先运行 uv run python -B src/artificial_nights/extract_data.py --check-env 检查环境并执行 --box 生成缓存。"
        )
    with open(cache_path, encoding="utf-8") as f:
        ops = {o["name"]: o for o in json.load(f)["operators"]}
    for n in names:
        o = ops.get(n)
        if not o:
            print(f"[core-bb] NOT FOUND: {n}")
            continue
        s = o["stats"]
        print(
            f"=== {n} E{o['elite']}Lv{o['level']} P{o['potential']} {o['position']} "
            f"Cost={s['cost']} HP={s['maxHp']} ATK={s['atk']} DEF={s['def']} RES={s['magicResistance']} "
            f"BAT={s['baseAttackTime']} Blk={s['blockCnt']} rng={o['rangeId']} ==="
        )
        for t in o["talents"]:
            if t.get("name"):
                print(f"  Talent [{t['name']}]: {t['desc']} | bb={t['blackboard']}")
        for sk in o["skills"]:
            if not sk.get("unlocked"):
                continue
            bb7 = [(b["key"], b["value"]) for b in (sk.get("blackboard_lv7") or [])]
            bb4 = [(b["key"], b["value"]) for b in (sk.get("blackboard_lv4") or [])]
            print(
                f"  S{sk['index']} [{sk['name']}] {sk['skillType']}/{sk['spType']} rng={sk.get('rangeId')} | "
                f"lv7(i={sk['initSp_lv7']},sp={sk['spCost_lv7']},d={sk['duration_lv7']}) "
                f"lv4(i={sk['initSp_lv4']},sp={sk['spCost_lv4']},d={sk['duration_lv4']})"
            )
            print(f"    Lv7: {sk['desc_lv7']}")
            if sk.get("desc_lv4") != sk.get("desc_lv7"):
                print(f"    Lv4: {sk['desc_lv4']}")
            print(f"    bb7={bb7}")
            if bb4 != bb7:
                print(f"    bb4={bb4}")


def extract_upgrade_targets(gamedata_dir, box_path, spec_str):
    if not os.path.exists(box_path):
        sys.exit(
            f"[upgrade] 未找到干员箱导出文件: {box_path}\n\n{format_box_guide(box_path)}"
        )
    os.makedirs(TEMP_DIR, exist_ok=True)
    char_table = load_game_json(
        gamedata_dir, os.path.join("excel", "character_table.json")
    )
    skill_table = load_game_json(
        gamedata_dir, os.path.join("excel", "skill_table.json")
    )
    with open(box_path, encoding="utf-8-sig") as f:
        box = {o["name"]: o for o in json.load(f) if o.get("own")}

    out = {}
    for item in spec_str.split(","):
        item = item.strip()
        if not item:
            continue
        name, tier = item.split(":", 1)
        m = re.match(r"E(\d+)Lv(\d+)", tier.strip(), re.I)
        if not m:
            sys.exit(f"Invalid upgrade tier format: {item} (expected Name:E2Lv40)")
        e, lv = int(m.group(1)), int(m.group(2))
        b = box[name.strip()]
        cid = b["id"]
        pot = b.get("potential", 1)
        cdata = char_table[cid]
        stats = interpolate_stats(cdata["phases"][e], lv)
        apply_potentials(stats, cdata, pot)
        talents = []
        for tl in cdata.get("talents") or []:
            best = None
            for cand in tl.get("candidates") or []:
                uc = cand.get("unlockCondition") or {}
                req_e = parse_phase(uc.get("phase", 0))
                req_l = uc.get("level", 1)
                if (e > req_e or (e == req_e and lv >= req_l)) and (
                    pot - 1
                ) >= cand.get("requiredPotentialRank", 0):
                    best = cand
            if best:
                talents.append(
                    {
                        "name": best.get("name"),
                        "desc": format_desc(
                            best.get("description"), best.get("blackboard")
                        ),
                        "bb": best.get("blackboard"),
                    }
                )
        s3 = None
        if e >= 2 and len(cdata.get("skills") or []) >= 3:
            skid = cdata["skills"][2].get("skillId")
            if skid and skid in skill_table:
                l7 = skill_table[skid]["levels"][
                    min(6, len(skill_table[skid]["levels"]) - 1)
                ]
                s3 = {
                    "name": l7.get("name"),
                    "skillType": l7.get("skillType"),
                    "spType": (l7.get("spData") or {}).get("spType"),
                    "initSp": (l7.get("spData") or {}).get("initSp"),
                    "spCost": (l7.get("spData") or {}).get("spCost"),
                    "dur": l7.get("duration"),
                    "desc": format_desc(l7.get("description"), l7.get("blackboard")),
                    "bb": l7.get("blackboard"),
                }
        out.setdefault(
            name.strip(),
            {
                "current": {"elite": b["elite"], "level": b["level"], "potential": pot},
                "upgrades": {},
            },
        )
        key = f"E{e}Lv{lv}"
        out[name.strip()]["upgrades"][key] = {
            "stats": {
                k: stats.get(k)
                for k in (
                    "maxHp",
                    "atk",
                    "def",
                    "magicResistance",
                    "cost",
                    "blockCnt",
                    "baseAttackTime",
                    "attackSpeed",
                    "respawnTime",
                )
            },
            "talents": talents,
            "s3": s3,
        }
        print(
            f"  {name.strip()} {key}: HP={stats['maxHp']} ATK={stats['atk']} DEF={stats['def']} RES={stats['magicResistance']} Cost={stats['cost']} Blk={stats['blockCnt']}"
        )

    out_path = os.path.join(TEMP_DIR, "upgrade_targets.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[upgrade] Wrote {out_path}")


def main():
    p = argparse.ArgumentParser(description="明日方舟关卡与干员箱通用提取工具")
    p.add_argument(
        "--config",
        default=DEFAULT_CONFIG,
        help="个人配置文件路径（默认 user/config.json）",
    )
    p.add_argument(
        "--gamedata",
        default=None,
        help="覆盖配置中的 gamedata 根目录（直接包含 excel/ 与 levels/）",
    )
    p.add_argument("--box-file", default=DEFAULT_BOX, help="MAA 导出的干员箱 JSON 路径")
    p.add_argument(
        "--check-env", action="store_true", help="首次使用环境自检并输出缺失项配置引导"
    )
    p.add_argument(
        "--verify-gamedata",
        action="store_true",
        help="配合 --check-env 使用，校验外部游戏数据目录核心文件可读性",
    )
    p.add_argument(
        "--box", action="store_true", help="提取/同步当前拥有干员全量数据至 user/"
    )
    p.add_argument(
        "--force", action="store_true", help="强制重建 user/owned_operators_full.json"
    )
    p.add_argument("--stage", help="按 code/stageId/中文名 提取关卡（含突袭）至 temp/")
    p.add_argument(
        "--stage-source",
        choices=VALID_STAGE_SOURCES,
        default="local",
        help="关卡名称解析数据源：local（默认，本地 stage_table.json）或 prts_plus（MAA 作业站）",
    )
    p.add_argument("--slug", help="自定义输出文件名后缀（默认由 --stage 自动生成）")
    p.add_argument(
        "--core-bb",
        nargs="+",
        help="从 user/owned_operators_full.json 打印指定干员的 blackboard",
    )
    p.add_argument("--upgrade", help='推演升练度属性，格式如 "塞雷娅:E2Lv40,煌:E2Lv60"')
    args = p.parse_args()

    if not any([args.check_env, args.box, args.stage, args.core_bb, args.upgrade]):
        p.print_help()
        return

    if args.check_env:
        code = check_environment(
            config_path=args.config,
            box_path=args.box_file,
            cli_gamedata=args.gamedata,
            verify_gamedata=args.verify_gamedata,
        )
        if code != 0 and not any([args.box, args.stage, args.core_bb, args.upgrade]):
            sys.exit(code)

    get_gd = lambda: resolve_gamedata_dir(args.gamedata, args.config)

    if args.box:
        extract_owned_operators(get_gd, args.box_file, force=args.force)
    if args.stage:
        extract_stage(
            get_gd(), args.stage, slug=args.slug, stage_source=args.stage_source
        )
    if args.core_bb:
        dump_core_bb(args.core_bb)
    if args.upgrade:
        extract_upgrade_targets(get_gd(), args.box_file, args.upgrade)


if __name__ == "__main__":
    main()
