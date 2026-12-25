#!/usr/bin/env python3
"""
Step 1 通用数据提取工具（可复用）：
从 user/config.json 配置的 arknights_gamedata_dir（即直接包含 excel/ 与 levels/ 的 gamedata 根目录，支持任意数据来源）提取：
  0. --check-env     : 首次使用环境自检（检查 user/config.json、user/Arknights_OperBox_Export.json 与缓存；加 --verify-gamedata 可同时校验外部数据目录可读性）
  1. --box           : 从 user/Arknights_OperBox_Export.json 重建 user/owned_operators_full.json 与 user/owned_operators_summary.txt
                       （内置 sha256 缓存检查，无变更自动跳过，可用 --force 强制刷新）
  2. --stage <query> : 按关卡 code（如 6-6）、stageId（如 main_06-06）或中文名（如 灰石剧场）提取普通+突袭(#f#)关卡数据、
                       预置装置/特殊地块结构化元数据、MAA 坐标 ASCII 地图、完整敌方属性、已翻转 MAA 路线与波次，
                       以固定文件名落盘至 temp/homework/<关卡名称>/（level.json、enemies.json、meta.json、summary.md）
  3. --core-bb <名...> : 从 user/owned_operators_full.json 快速打印指定干员的 Lv7/Lv4 技能 blackboard 详情
  4. --upgrade <SPEC> : 计算假设升练度（如 "塞雷娅:E2Lv40,煌:E2Lv60"）后的精确属性、解锁天赋与技能，输出至 temp/misc/upgrade_targets.json
"""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

if not __package__:
    _src_dir = str(Path(__file__).resolve().parents[2])
    if _src_dir not in sys.path:
        sys.path.insert(0, _src_dir)

try:
    from artificial_nights.user import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
        DEFAULT_OPS_FULL_PATH,
        DEFAULT_OPS_SUMMARY_PATH,
        TEMP_DIR,
        TEMP_MISC_DIR,
        USER_DIR,
        WORKSPACE,
        is_placeholder_path,
        load_operator_box,
        load_ops_db,
        load_ops_full_data,
        load_owned_operator_box,
        load_user_config,
        normalize_gamedata_dir,
    )
    from artificial_nights.user import (
        resolve_gamedata_dir as _resolve_gamedata_dir,
    )
except ImportError:
    from user import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
        DEFAULT_OPS_FULL_PATH,
        DEFAULT_OPS_SUMMARY_PATH,
        TEMP_DIR,
        TEMP_MISC_DIR,
        USER_DIR,
        WORKSPACE,
        is_placeholder_path,
        load_operator_box,
        load_ops_db,
        load_ops_full_data,
        load_owned_operator_box,
        load_user_config,
        normalize_gamedata_dir,
    )
    from user import (
        resolve_gamedata_dir as _resolve_gamedata_dir,
    )

if __package__:
    from .stage import (
        STAGE_CM_LEVEL_FILENAME,
        STAGE_ENEMIES_FILENAME,
        STAGE_LEVEL_FILENAME,
        STAGE_META_FILENAME,
        STAGE_SUMMARY_FILENAME,
        ensure_stage_dir,
        format_rel_path,
        sanitize_stage_dir_name,
    )
    from .stage_resolver import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        resolve_stages,
    )
else:
    from artificial_nights.data.stage import (
        STAGE_CM_LEVEL_FILENAME,
        STAGE_ENEMIES_FILENAME,
        STAGE_LEVEL_FILENAME,
        STAGE_META_FILENAME,
        STAGE_SUMMARY_FILENAME,
        ensure_stage_dir,
        format_rel_path,
        sanitize_stage_dir_name,
    )
    from artificial_nights.data.stage_resolver import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        resolve_stages,
    )

DEFAULT_CONFIG = DEFAULT_CONFIG_PATH
DEFAULT_BOX = DEFAULT_BOX_PATH
BOX_CACHE_SCHEMA_VERSION = 3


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
        "  3. 运行 uv run python -B src/artificial_nights/data/extract.py --box 生成个人干员解析缓存。"
    )


def resolve_gamedata_dir(cli_gamedata=None, config_path=DEFAULT_CONFIG):
    try:
        return str(
            _resolve_gamedata_dir(gamedata_dir=cli_gamedata, config_path=config_path)
        )
    except FileNotFoundError:
        sys.exit(
            f"[config] 未配置有效的 arknights_gamedata_dir（检查 {config_path}）。\n\n{format_gamedata_guide(config_path)}"
        )
    except (ValueError, OSError) as ex:
        sys.exit(
            f"[config] 无法解析 {config_path}: {ex}\n\n{format_gamedata_guide(config_path)}"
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
        raw_gd, gd_source = str(cli_gamedata), "--gamedata"
    elif config_path and os.path.exists(config_path):
        try:
            cfg = load_user_config(config_path)
            val = cfg.get("arknights_gamedata_dir")
            if val and not is_placeholder_path(val):
                raw_gd, gd_source = str(val), os.path.relpath(config_path, WORKSPACE)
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
        stage_tbl = resolved_gd / "excel" / "stage_table.json"
        char_tbl = resolved_gd / "excel" / "character_table.json"
        try:
            gd_readable = stage_tbl.is_file() and char_tbl.is_file()
        except OSError:
            gd_readable = False

        if gd_readable:
            raw_norm = Path(os.path.normpath(os.path.expanduser(raw_gd.strip())))
            if raw_norm != resolved_gd:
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
            box_data = load_operator_box(box_path)
            owned_cnt = sum(1 for o in box_data if o.get("own"))
            print(
                f"[OK] 个人干员箱已就绪: {rel_box}（共 {len(box_data)} 条，已拥有 {owned_cnt} 名干员）"
            )
            box_ok = True
        except Exception as ex:
            print(f"[ERROR] 无法解析 {rel_box}: {ex}")
            setup_missing.append("box")

    # 3. Check derived box cache
    cache_path = DEFAULT_OPS_FULL_PATH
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
            "  uv run python -B src/artificial_nights/data/extract.py --check-env --verify-gamedata"
        )
        print("  uv run python -B src/artificial_nights/data/extract.py --box")
        return 1

    if need_sync:
        print("\n下一步：请运行以下命令生成/同步个人干员解析缓存：")
        print("  uv run python -B src/artificial_nights/data/extract.py --box")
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


def is_box_cache_fresh(box_path, cache_path=DEFAULT_OPS_FULL_PATH):
    if not os.path.exists(cache_path) or not os.path.exists(box_path):
        return False
    try:
        meta = load_ops_full_data(cache_path).get("source_meta") or {}
        return (
            meta.get("box_sha256") == file_sha256(box_path)
            and int(meta.get("schema_version") or 1) >= BOX_CACHE_SCHEMA_VERSION
        )
    except Exception:
        return False


def _collect_factions(cdata):
    factions = set()
    for k in ("nationId", "groupId", "teamId"):
        v = cdata.get(k)
        if v:
            factions.add(v)
    mp = cdata.get("mainPower")
    if isinstance(mp, dict):
        for k in ("nationId", "groupId", "teamId"):
            if mp.get(k):
                factions.add(mp[k])
    for sp in cdata.get("subPower") or []:
        if isinstance(sp, dict):
            for k in ("nationId", "groupId", "teamId"):
                if sp.get(k):
                    factions.add(sp[k])
    return sorted(factions)


def _build_predefine_unit_meta(ckey, cdata, skill_table, range_table):
    phases = cdata.get("phases") or []
    phase = phases[-1] if phases else {}
    kfs = phase.get("attributesKeyFrames") or []
    raw_stats = kfs[-1].get("data", {}) if kfs else {}
    range_id = phase.get("rangeId")
    range_grids = get_range_grids(range_table, range_id)

    talents_out = []
    for t in cdata.get("talents") or []:
        cands = t.get("candidates") or []
        if not cands:
            continue
        best = cands[-1]
        talents_out.append(
            {
                "name": best.get("name"),
                "prefabKey": best.get("prefabKey"),
                "desc": format_desc(best.get("description"), best.get("blackboard")),
                "blackboard": best.get("blackboard") or [],
                "rangeId": best.get("rangeId"),
            }
        )

    skills_out = []
    for si, sk in enumerate(cdata.get("skills") or [], start=1):
        skid = sk.get("skillId")
        sdata = skill_table.get(skid) if skid else None
        if not sdata:
            continue
        levels = sdata.get("levels") or []
        lv0 = levels[0] if levels else {}
        sp0 = lv0.get("spData") or {}
        sk_rng = lv0.get("rangeId") or range_id
        skills_out.append(
            {
                "index": si,
                "skillId": skid,
                "name": lv0.get("name", ""),
                "skillType": lv0.get("skillType"),
                "spType": sp0.get("spType"),
                "initSp": sp0.get("initSp"),
                "spCost": sp0.get("spCost"),
                "maxChargeTime": sp0.get("maxChargeTime"),
                "increment": sp0.get("increment"),
                "duration": lv0.get("duration"),
                "rangeId": sk_rng,
                "rangeGrids": get_range_grids(range_table, sk_rng),
                "desc": format_desc(lv0.get("description"), lv0.get("blackboard")),
                "blackboard": lv0.get("blackboard") or [],
            }
        )

    return {
        "id": ckey,
        "name": cdata.get("name") or ckey,
        "profession": cdata.get("profession"),
        "subProfessionId": cdata.get("subProfessionId"),
        "position": cdata.get("position"),
        "description": strip_tags(cdata.get("description") or ""),
        "rangeId": range_id,
        "rangeGrids": range_grids,
        "stats": {
            k: raw_stats.get(k)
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
                "maxDeployCount",
            )
        },
        "talents": talents_out,
        "skills": skills_out,
    }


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
    box = load_operator_box(box_path)

    char_table = load_game_json(
        gamedata_dir, os.path.join("excel", "character_table.json")
    )
    skill_table = load_game_json(
        gamedata_dir, os.path.join("excel", "skill_table.json")
    )
    range_table = load_game_json(
        gamedata_dir, os.path.join("excel", "range_table.json")
    )
    const_path = os.path.join(gamedata_dir, "excel", "gamedata_const.json")
    gamedata_const = (
        load_game_json(gamedata_dir, os.path.join("excel", "gamedata_const.json"))
        if os.path.isfile(const_path)
        else {}
    )

    owned = [op for op in box if op.get("own")]
    owned.sort(key=lambda x: (x["elite"], x["level"], x["rarity"]), reverse=True)

    full_ops = []
    summary_lines = [f"=== Owned Operators Total: {len(owned)} ==="]
    token_keys = set()
    token_owner_map = {}  # tokenKey -> 召唤它的干员 canonical charId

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

        display_tokens = list((cdata.get("displayTokenDict") or {}).keys())
        summon_token_meta = {}
        for dtk in display_tokens:
            token_keys.add(dtk)
            token_owner_map.setdefault(dtk, cid)
            td = char_table.get(dtk) or {}
            if not td.get("name"):
                continue
            rp = td.get("position")
            bp = rp if rp in ("MELEE", "RANGED") else "MELEE"
            summon_token_meta[td["name"]] = {"position": bp, "key": dtk}

        skills_out = []
        for si, sk in enumerate(cdata.get("skills") or [], start=1):
            req_phase = parse_phase((sk.get("unlockCond") or {}).get("phase", 0))
            unlocked = elite >= req_phase
            sk_id = sk.get("skillId")
            if sk.get("overrideTokenKey"):
                token_keys.add(sk["overrideTokenKey"])
            if cdata.get("tokenKey"):
                token_keys.add(cdata["tokenKey"])
                token_owner_map.setdefault(cdata["tokenKey"], cid)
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
            "nationId": cdata.get("nationId"),
            "groupId": cdata.get("groupId"),
            "teamId": cdata.get("teamId"),
            "mainPower": cdata.get("mainPower"),
            "subPower": cdata.get("subPower"),
            "factions": _collect_factions(cdata),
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
            "displayTokenDict": cdata.get("displayTokenDict") or {},
            "summon_token_names": [
                char_table[k].get("name")
                for k in display_tokens
                if k in char_table and char_table[k].get("name")
            ],
            "summon_token_meta": summon_token_meta,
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
            auto_revive_time = 0.0
            for t in tdata.get("talents") or []:
                for c in t.get("candidates") or []:
                    cdesc = c.get("description") or ""
                    if "自动刷新" in cdesc or "后自动" in cdesc and "秒" in cdesc:
                        for bb in c.get("blackboard") or []:
                            if bb.get("key") == "interval" and bb.get("value"):
                                auto_revive_time = float(bb["value"])
            first_phase = (tdata.get("phases") or [{}])[0]
            kfs0 = first_phase.get("attributesKeyFrames") or [{}]
            blk0 = (kfs0[0].get("data") or {}).get("blockCnt", 0) or 0
            raw_pos = tdata.get("position")
            build_pos = (
                raw_pos
                if raw_pos in ("MELEE", "RANGED")
                else ("MELEE" if (blk0 > 0 or raw_pos == "ALL") else "MELEE")
            )
            tokens_out[tk] = {
                "name": tdata.get("name"),
                "position": raw_pos,
                "build_position": build_pos,
                "owner_id": token_owner_map.get(tk),
                "auto_revive_time": auto_revive_time,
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
                            "blackboard": c.get("blackboard"),
                        }
                        for c in (t.get("candidates") or [])
                    ]
                    for t in (tdata.get("talents") or [])
                ],
            }

    out_obj = {
        "source_meta": {
            "schema_version": BOX_CACHE_SCHEMA_VERSION,
            "box_file": os.path.basename(box_path),
            "box_mtime": os.path.getmtime(box_path),
            "box_sha256": file_sha256(box_path),
            "operator_count": len(full_ops),
            "token_count": len(tokens_out),
        },
        "game_const": {
            "subProfessionDamageTypePairs": gamedata_const.get(
                "subProfessionDamageTypePairs", {}
            ),
            "feverGameData": gamedata_const.get("feverGameData", {}),
        },
        "operators": full_ops,
        "tokens": tokens_out,
    }
    full_path = DEFAULT_OPS_FULL_PATH
    sum_path = DEFAULT_OPS_SUMMARY_PATH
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
    if tk == "tile_sleep_wall" and bt == "RANGED":
        return "R*"
    if tk == "tile_sleep_road" and bt == "MELEE":
        return ".*"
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


def _clean_md_text(text):
    return str(text or "").replace("\\n", "\n").replace("\r\n", "\n").strip()


def _md_escape(text):
    return _clean_md_text(text).replace("|", "\\|").replace("\n", "<br>")


def render_stage_summary_markdown(
    stage_dir_label,
    query,
    stages_meta_list,
    level_entries,
    all_enemies_parsed,
    predefine_units,
    tile_info_map,
    camp_entries=None,
):
    """生成高可读性的 Markdown 关卡摘要（写入 temp/homework/<关卡名称>/summary.md）。"""
    camp_entries = camp_entries or {}
    md = [
        f"# 关卡摘要：{stage_dir_label}",
        "",
        f"- **查询输入**：`{query}`",
        f"- **匹配条目**：{len(stages_meta_list)} 个",
        "",
    ]

    if stages_meta_list:
        md.append("## 关卡条目")
        md.append("")
        md.append(
            "| stageId | code | 名称 | 难度 | 类型 | 推荐等级 | levelId | hardStagedId |"
        )
        md.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        desc_notes = []
        for s in stages_meta_list:
            sid = s.get("stageId") or "-"
            code = s.get("code") or "-"
            name = _md_escape(s.get("name") or "-")
            diff = s.get("difficulty") or "-"
            stype = s.get("stageType") or "-"
            dlv = _md_escape(s.get("dangerLevel") or "-")
            lid = s.get("levelId") or "-"
            hsid = s.get("hardStagedId") or "-"
            md.append(
                f"| `{sid}` | `{code}` | {name} | `{diff}` | `{stype}` | {dlv} | `{lid}` | "
                f"{f'`{hsid}`' if hsid != '-' else '-'} |"
            )
            if s.get("description"):
                desc_notes.append((sid, s.get("difficulty"), s["description"]))
        if desc_notes:
            md.append("")
            for sid, diff, desc in desc_notes:
                label = "突袭/附加说明" if diff == "FOUR_STAR" else "关卡说明"
                clean_d = " / ".join(
                    line.strip()
                    for line in _clean_md_text(desc).splitlines()
                    if line.strip()
                )
                md.append(f"> **{label}（`{sid}`）**：{clean_d}")
        if camp_entries:
            md.append("")
            md.append("### 剿灭配置（CampaignTable）")
            md.append("")
            for sid, cdata in camp_entries.items():
                md.append(f"- **`{sid}`**：`{json.dumps(cdata, ensure_ascii=False)}`")
        md.append("")

    for entry in level_entries:
        fname = entry["file"]
        lid = entry.get("level_id") or fname
        lv = entry["lv"]
        enemies_parsed = entry.get("enemies") or all_enemies_parsed

        md.append("---")
        md.append("")
        md.append(f"## 地图与波次：`{fname}`（`{lid}`）")
        md.append("")

        opts = lv.get("options") or {}
        md.append("### 基础参数（Options）")
        md.append("")
        md.append("| 初始费用 | 费用回复间隔 | 最大部署数 | 生命点 | 移速倍率 |")
        md.append("| :---: | :---: | :---: | :---: | :---: |")
        md.append(
            f"| {opts.get('initialCost')} | {opts.get('costIncreaseTime')}s | "
            f"{opts.get('characterLimit')} | {opts.get('maxLifePoint')} | {opts.get('moveMultiplier')} |"
        )
        extra_opts = {
            k: v
            for k, v in opts.items()
            if k
            not in (
                "initialCost",
                "costIncreaseTime",
                "characterLimit",
                "maxLifePoint",
                "moveMultiplier",
            )
            and v not in (None, False, 0, "")
        }
        if extra_opts:
            md.append("")
            md.append(f"- 其他选项：`{json.dumps(extra_opts, ensure_ascii=False)}`")
        md.append("")

        has_ext = any(
            lv.get(f) for f in ("runes", "globalBuffs", "extraRoutes", "branches")
        )
        if has_ext:
            md.append("### 词条与扩展配置（Runes / GlobalBuffs / Branches）")
            md.append("")
            for field in ("runes", "globalBuffs", "extraRoutes", "branches"):
                if lv.get(field):
                    md.append(f"#### `{field}`")
                    md.append("")
                    md.append("```json")
                    md.append(json.dumps(lv[field], ensure_ascii=False, indent=2))
                    md.append("```")
                    md.append("")

        map_data = lv["mapData"]
        grid = map_data["map"]
        tiles = map_data["tiles"]
        rows, cols = len(grid), len(grid[0])

        def to_maa(pos):
            return (pos["col"], (rows - 1) - pos["row"])

        pre = lv.get("predefines") or {}
        pre_rows = []
        used_pre_keys = []
        for bucket in ("characterCards", "tokenCards", "characterInsts", "tokenInsts"):
            for item in pre.get(bucket) or []:
                pos = item.get("position")
                inst = item.get("inst") or {}
                ck = inst.get("characterKey") or "-"
                if ck != "-" and ck not in used_pre_keys:
                    used_pre_keys.append(ck)
                pos_s = str(to_maa(pos)) if pos is not None else "-"
                dir_s = item.get("direction") or "-"
                extra_s = []
                if "initialCnt" in item:
                    extra_s.append(f"initialCnt={item.get('initialCnt')}")
                if item.get("hidden"):
                    extra_s.append("hidden=True")
                pre_rows.append(
                    (
                        bucket,
                        item.get("alias") or "-",
                        ck,
                        (predefine_units.get(ck) or {}).get("name") or "-",
                        pos_s,
                        dir_s,
                        ", ".join(extra_s) or "-",
                    )
                )

        if pre_rows or used_pre_keys:
            md.append("### 预置单位与装置（Predefines）")
            md.append("")
            if pre_rows:
                md.append(
                    "| 类别 | alias | characterKey | 名称 | MAA 坐标 | 朝向 | 附加标记 |"
                )
                md.append("| :--- | :--- | :--- | :--- | :---: | :---: | :--- |")
                for row in pre_rows:
                    md.append(
                        f"| `{row[0]}` | `{row[1]}` | `{row[2]}` | {_md_escape(row[3])} | "
                        f"`{row[4]}` | `{row[5]}` | {_md_escape(row[6])} |"
                    )
                md.append("")
            if used_pre_keys:
                md.append("#### 预置单位数值与技能")
                md.append("")
                for ck in used_pre_keys:
                    u = predefine_units.get(ck)
                    if not u:
                        continue
                    st = u.get("stats") or {}
                    desc_part = f"：{u['description']}" if u.get("description") else ""
                    md.append(f"- **`{u.get('name')}`（`{ck}`）**{desc_part}")
                    md.append(
                        f"  - 面板：`HP={st.get('maxHp')}, ATK={st.get('atk')}, DEF={st.get('def')}, "
                        f"RES={st.get('magicResistance')}, Cost={st.get('cost')}, Blk={st.get('blockCnt')}, "
                        f"rangeId={u.get('rangeId')}`"
                    )
                    for sk in u.get("skills") or []:
                        md.append(
                            f"  - 技能 `[{sk.get('name')}]`（`{sk.get('skillId')}` / `{sk.get('skillType')}`）："
                            f"{sk.get('desc') or '-'} "
                            f"(`initSp={sk.get('initSp')}, spCost={sk.get('spCost')}, dur={sk.get('duration')}s, "
                            f"rangeId={sk.get('rangeId')}, bb={json.dumps(sk.get('blackboard'), ensure_ascii=False)}`)"
                        )
                md.append("")

        md.append(
            f"### 地图布局（{cols} × {rows}，MAA 坐标 `x=0..{cols - 1}`, `y=0..{rows - 1}`）"
        )
        md.append("")
        md.append("```text")
        md.append("    " + " ".join(f"{x:2d}" for x in range(cols)))
        for y in range(rows):
            md.append(
                f"y={y:2d} "
                + " ".join(tile_sym(tiles[grid[y][x]]) for x in range(cols))
            )
        md.append("```")
        md.append("")
        md.append(
            "图例：`S` 敌方侵入点、`E` 蓝门、`H` 地穴、`R` 普通高台（可部署远程）、`.` 普通地面（可部署近战）、"
            "`R*` 入梦高台（部署远程会入梦）、`.*` 入梦地面（部署近战会入梦）、`==` 围墙（可放近战不可通行）、"
            "`IN` 活性源石、`TI/TO` 传送门、`##` 禁入区、`G` 草丛、`_` 不可部署地面。"
        )
        md.append("")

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

        md.append("#### 地块统计")
        md.append("")
        md.append(
            "| tileKey | buildableType | passableMask | heightType | 数量 | 坐标列表 |"
        )
        md.append("| :--- | :---: | :---: | :---: | :---: | :--- |")
        for (tk, bt, pm, ht, bb_s), coords in tile_summary.items():
            bb_note = f" *(bb: `{bb_s}`)*" if bb_s not in ("null", "[]") else ""
            coords_s = ", ".join(f"({x},{y})" for x, y in coords)
            md.append(
                f"| `{tk}`{bb_note} | `{bt}` | `{pm}` | `{ht}` | {len(coords)} | `{coords_s}` |"
            )
        md.append("")

        special_tiles = [
            (tk, tile_info_map[tk])
            for tk in sorted(used_tile_keys)
            if tk in tile_info_map and tile_info_map[tk].get("description")
        ]
        if special_tiles:
            md.append("#### 特殊地块说明（TileInfo）")
            md.append("")
            for tk, tinfo in special_tiles:
                md.append(
                    f"- **`{tk}`（{tinfo.get('name') or '-'}）**：{tinfo.get('description')}"
                )
            md.append("")

        md.append(f"### 敌方单位（共 {len(enemies_parsed)} 种）")
        md.append("")
        md.append(
            "| ID | 名称 | Lv | 级别 | 移动 | 攻击 | 伤害 | 射程 | HP | ATK | DEF | RES | 移速 | 攻速 | 重量 | 扣血 |"
        )
        md.append(
            "| :--- | :--- | :-: | :--- | :---: | :---: | :---: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |"
        )
        enemy_notes = []
        for ek, ed in enemies_parsed.items():
            at = ed.get("attrs") or {}
            dmg_s = "/".join(ed.get("damageType") or []) or "-"
            md.append(
                f"| `{ek}` | {_md_escape(ed.get('name'))} | {ed.get('level', 0)} | "
                f"`{ed.get('levelType')}` | `{ed.get('motion')}` | `{ed.get('applyWay')}` | "
                f"`{dmg_s}` | {ed.get('rangeRadius')} | {at.get('maxHp')} | {at.get('atk')} | "
                f"{at.get('def')} | {at.get('magicResistance')} | {at.get('moveSpeed')} | "
                f"{at.get('baseAttackTime')} | {at.get('massLevel')} | {ed.get('lifePointReduce', 1)} |"
            )
            notes = []
            if at.get("hpRecoveryPerSec"):
                notes.append(f"自回血：`{at['hpRecoveryPerSec']}/s`")
            if ed.get("notCountInTotal"):
                notes.append("不计入击杀总数")
            if ed.get("ability"):
                notes.append(f"能力：{ed['ability']}")
            if ed.get("abilityList"):
                notes.append(f"特性：{'；'.join(ed['abilityList'])}")
            if ed.get("desc"):
                notes.append(f"描述：{ed['desc']}")
            if ed.get("talentBlackboard"):
                notes.append(
                    f"`talentBlackboard`：`{json.dumps(ed['talentBlackboard'], ensure_ascii=False)}`"
                )
            if ed.get("skills"):
                notes.append(
                    f"`skills`：`{json.dumps(ed['skills'], ensure_ascii=False)}`"
                )
            if ed.get("spData"):
                notes.append(
                    f"`spData`：`{json.dumps(ed['spData'], ensure_ascii=False)}`"
                )
            if notes:
                enemy_notes.append((ek, ed.get("name"), notes))
        md.append("")
        if enemy_notes:
            md.append("#### 敌方机制详情")
            md.append("")
            for ek, ename, notes in enemy_notes:
                md.append(f"- **`{ename}`（`{ek}`）**")
                for nt in notes:
                    md.append(f"  - {nt}")
            md.append("")

        md.append("### 敌人路线（已转换为 MAA `(x, y)` 坐标）")
        md.append("")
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
            chain = " -> ".join([f"START{sp}", *cps, f"END{ep}"])
            md.append(f"- **R{idx}** `[{r.get('motionMode')}]`：`{chain}`")
        md.append("")

        md.append("### 波次明细（Waves）")
        md.append("")
        for wi, w in enumerate(lv.get("waves", [])):
            md.append(
                f"#### Wave {wi}（`preDelay={w.get('preDelay')}`, `postDelay={w.get('postDelay')}`, "
                f"`maxTimeWaitingForNextWave={w.get('maxTimeWaitingForNextWave')}`）"
            )
            md.append("")
            for fi, frag in enumerate(w.get("fragments", [])):
                md.append(f"- **Fragment {fi}**（`preDelay={frag.get('preDelay')}`）")
                for ai, act in enumerate(frag.get("actions", [])):
                    atype = act.get("actionType")
                    key = act.get("key")
                    ename = (enemies_parsed.get(key) or {}).get("name")
                    key_lbl = f"`{key}`（{ename}）" if ename else f"`{key}`"
                    md.append(
                        f"  - `#{ai}` `{atype}` {key_lbl} × **{act.get('count')}** | "
                        f"`pre={act.get('preDelay')}s`, `itv={act.get('interval')}s`, "
                        f"`R{act.get('routeIndex')}`, `blockFrag={act.get('blockFragment')}`, "
                        f"`dontBlockWave={act.get('dontBlockWave')}`"
                    )
            md.append("")

    return "\n".join(md).rstrip() + "\n"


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
    range_table = load_game_json(
        gamedata_dir, os.path.join("excel", "range_table.json")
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

    primary_sid, primary_s = matches[0]
    stage_dir_label = (
        sanitize_stage_dir_name(slug)
        if slug
        else sanitize_stage_dir_name(
            primary_s.get("code") or primary_s.get("name") or primary_sid or query
        )
    )
    stage_root = ensure_stage_dir(stage_dir_label, base_temp=TEMP_DIR)["root"]

    level_ids = []
    stages_meta_list = []
    camp_entries = {}
    for sid, s in matches:
        stages_meta_list.append(
            {
                "stageId": sid,
                "code": s.get("code"),
                "name": s.get("name"),
                "difficulty": s.get("difficulty"),
                "stageType": s.get("stageType"),
                "levelId": s.get("levelId"),
                "hardStagedId": s.get("hardStagedId"),
                "dangerLevel": s.get("dangerLevel"),
                "description": strip_tags(s.get("description", "")),
            }
        )
        if camp_table and sid in camp_table.get("campaigns", {}):
            camp_entries[sid] = camp_table["campaigns"][sid]
        lid = s.get("levelId")
        if lid and lid not in level_ids:
            level_ids.append(lid)

    all_enemies_parsed = {}
    exported_levels = []
    level_entries = []
    predefine_units = {}
    all_used_tile_info = {}

    for lid in level_ids:
        full = os.path.join(gamedata_dir, "levels", lid.lower() + ".json")
        if not os.path.exists(full):
            print(f"[stage] WARN: missing level file: {full}", file=sys.stderr)
            continue
        with open(full, encoding="utf-8") as f:
            lv = json.load(f)

        exp_idx = len(exported_levels)
        if exp_idx == 0:
            out_json_name = STAGE_LEVEL_FILENAME
        elif exp_idx == 1:
            out_json_name = STAGE_CM_LEVEL_FILENAME
        else:
            out_json_name = f"level_{exp_idx + 1}.json"
        out_json_path = str(stage_root / out_json_name)
        with open(out_json_path, "w", encoding="utf-8") as f:
            json.dump(lv, f, ensure_ascii=False, indent=2)
        exported_levels.append((out_json_name, lid, out_json_path))

        md_map = lv["mapData"]
        grid = md_map["map"]
        tiles = md_map["tiles"]
        rows, cols = len(grid), len(grid[0])

        pre = lv.get("predefines") or {}
        for bucket in ("characterInsts", "tokenInsts", "characterCards", "tokenCards"):
            for item in pre.get(bucket) or []:
                ck = (item.get("inst") or {}).get("characterKey")
                if ck and ck not in predefine_units and ck in char_table:
                    predefine_units[ck] = _build_predefine_unit_meta(
                        ck, char_table[ck], skill_table, range_table
                    )

        used_tile_keys = set()
        for y in range(rows):
            for x in range(cols):
                tk = tiles[grid[y][x]].get("tileKey")
                if tk:
                    used_tile_keys.add(tk)
                    if tk in tile_info:
                        all_used_tile_info[tk] = {
                            "tileKey": tk,
                            "name": tile_info[tk].get("name"),
                            "description": strip_tags(
                                tile_info[tk].get("description", "")
                            ),
                            "isFunctional": bool(
                                tile_info[tk].get("isFunctional", False)
                            ),
                        }

        enemies_parsed = {}
        for ref in lv.get("enemyDbRefs", []):
            eid = ref["id"]
            elv = ref.get("level", 0)
            key = f"{eid}#lv{elv}" if eid in enemies_parsed else eid
            enemies_parsed[key] = resolve_enemy(
                enemy_db, handbook_data, eid, elv, ref.get("overwrittenData")
            )

        raw_str = json.dumps(lv, ensure_ascii=False)
        for extra_eid in sorted(set(re.findall(r"enemy_\d+_[a-zA-Z0-9_]+", raw_str))):
            if extra_eid not in enemies_parsed and extra_eid in enemy_db:
                enemies_parsed[extra_eid] = resolve_enemy(
                    enemy_db, handbook_data, extra_eid, 0, None
                )
        if used_tile_keys & {"tile_sleep_road", "tile_sleep_wall"}:
            for slp_eid in (
                "enemy_10092_hlslp",
                "enemy_10092_hlslp_1",
                "enemy_10092_hlslp_2",
                "enemy_10092_hlslp_3",
            ):
                if slp_eid not in enemies_parsed and slp_eid in enemy_db:
                    enemies_parsed[slp_eid] = resolve_enemy(
                        enemy_db, handbook_data, slp_eid, 0, None
                    )
        for extra_ck in sorted(
            set(re.findall(r"(?:trap|token)_\d+_[a-zA-Z0-9_]+", raw_str))
        ):
            if extra_ck not in predefine_units and extra_ck in char_table:
                predefine_units[extra_ck] = _build_predefine_unit_meta(
                    extra_ck, char_table[extra_ck], skill_table, range_table
                )

        all_enemies_parsed.update(enemies_parsed)
        level_entries.append(
            {
                "file": out_json_name,
                "level_id": lid,
                "lv": lv,
                "enemies": enemies_parsed,
            }
        )

    if len(exported_levels) <= 1:
        stale_cm = stage_root / STAGE_CM_LEVEL_FILENAME
        if stale_cm.is_file():
            stale_cm.unlink()

    enemies_path = str(stage_root / STAGE_ENEMIES_FILENAME)
    meta_path = str(stage_root / STAGE_META_FILENAME)
    summary_path = str(stage_root / STAGE_SUMMARY_FILENAME)

    stage_meta = {
        "schema_version": 2,
        "stage_dir": stage_dir_label,
        "query": query,
        "stages": stages_meta_list,
        "level_file": exported_levels[0][0] if exported_levels else None,
        "cm_level_file": exported_levels[1][0] if len(exported_levels) > 1 else None,
        "levels": [{"file": fn, "levelId": lid} for fn, lid, _ in exported_levels],
        "enemies_file": STAGE_ENEMIES_FILENAME,
        "summary_file": STAGE_SUMMARY_FILENAME,
        "tile_info": all_used_tile_info,
        "predefine_units": predefine_units,
    }
    summary_md = render_stage_summary_markdown(
        stage_dir_label=stage_dir_label,
        query=query,
        stages_meta_list=stages_meta_list,
        level_entries=level_entries,
        all_enemies_parsed=all_enemies_parsed,
        predefine_units=predefine_units,
        tile_info_map=all_used_tile_info,
        camp_entries=camp_entries,
    )

    with open(enemies_path, "w", encoding="utf-8") as f:
        json.dump(all_enemies_parsed, f, ensure_ascii=False, indent=2)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(stage_meta, f, ensure_ascii=False, indent=2)
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary_md)

    print(
        f"[stage] Stage dir: {format_rel_path(stage_root)}\n"
        f"  levels ({len(exported_levels)}): {[format_rel_path(p) for _, _, p in exported_levels]}\n"
        f"  enemies ({len(all_enemies_parsed)}): {format_rel_path(enemies_path)}\n"
        f"  meta ({len(predefine_units)} units, {len(all_used_tile_info)} tiles): {format_rel_path(meta_path)}\n"
        f"  summary ({len(summary_md.splitlines())} lines): {format_rel_path(summary_path)}"
    )


def dump_core_bb(names):
    cache_path = DEFAULT_OPS_FULL_PATH
    try:
        ops = load_ops_db(cache_path)
    except FileNotFoundError:
        sys.exit(
            f"[core-bb] 未找到干员解析缓存: {cache_path}\n"
            "请先运行 uv run python -B src/artificial_nights/data/extract.py --check-env 检查环境并执行 --box 生成缓存。"
        )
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
    try:
        box = load_owned_operator_box(box_path)
    except FileNotFoundError:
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

    os.makedirs(TEMP_MISC_DIR, exist_ok=True)
    out_path = str(TEMP_MISC_DIR / "upgrade_targets.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[upgrade] Wrote {format_rel_path(out_path)}")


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
    p.add_argument(
        "--stage",
        help="按 code/stageId/中文名 提取关卡（含突袭）至 temp/homework/<关卡名称>/",
    )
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
