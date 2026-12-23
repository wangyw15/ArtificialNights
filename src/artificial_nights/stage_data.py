#!/usr/bin/env python3
"""
通用关卡临时目录分类与动态游戏元数据加载辅助模块（纯标准库，供各步骤共用）：

1. 统一 temp/ 目录结构规范：
   - temp/homework/<关卡名称>/level.json     : 主关卡地图与波次 JSON（突袭若有独立地图文件则另存 level_cm.json）
   - temp/homework/<关卡名称>/enemies.json   : 敌方完整属性与机制 JSON
   - temp/homework/<关卡名称>/meta.json      : 关卡预置装置、特殊地块与元信息 JSON
   - temp/homework/<关卡名称>/summary.md     : Markdown 格式关卡摘要（便于阅读与复用）
   - temp/homework/<关卡名称>/scripts/       : 单关仿真、调优与验证脚本
   - temp/homework/<关卡名称>/prts_plus/     : 从 MAA 作业站下载的该关候选作业 JSON
   - temp/homework/<关卡名称>/misc/          : 该关难以归类的临时文件
   - temp/misc/                              : 跨关卡通用临时文件

2. 统一动态元数据解析（供 sim_core.py / validate_homework.py / analyze_stage.py 共用）：
   - 自动根据 level.json 或关卡目录定位同关 meta.json 与 enemies.json
   - 从 meta.json 动态解析 predefines.tokenCards / tokenInsts 的真实名称、属性、技能与范围
   - 仅对 Unity Prefab 资产中未导出至 JSON 的极少数属性（position/instant_consume）提供启发式 + 极简覆写
   - 统一 runes difficultyMask（同时兼容字符串枚举与整数位掩码）及 global_forbid_location 解析
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[2]
TEMP_DIR = WORKSPACE / "temp"
TEMP_HOMEWORK_DIR = TEMP_DIR / "homework"
TEMP_MISC_DIR = TEMP_DIR / "misc"

STAGE_LEVEL_FILENAME = "level.json"
STAGE_CM_LEVEL_FILENAME = "level_cm.json"
STAGE_ENEMIES_FILENAME = "enemies.json"
STAGE_META_FILENAME = "meta.json"
STAGE_SUMMARY_FILENAME = "summary.md"

STAGE_SUBDIRS: tuple[str, ...] = (
    "scripts",
    "prts_plus",
    "misc",
)

_DIFF_TAG_RE = re.compile(r"[（(](标准|磨难|剧情|突袭|险地|普通)[）)]\s*$")
_INVALID_PATH_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')

# Unity Prefab 盲区最小覆写表：
# character_table.json 中绝大多数 trap_* 的 position 字段均为 "NONE"，且不包含“是否瞬发自爆不占部署上限”的布尔标记。
# 此处仅补充极少数已知装置的部署位与瞬发属性；名称、费用、HP/ATK/DEF/阻挡、范围与技能均优先从 meta.json 动态读取。
TRAP_PREFAB_OVERRIDES: dict[str, dict[str, Any]] = {
    "trap_045_dublst": {"position": "MELEE", "instant_consume": True},
    "trap_001_crate": {"position": "MELEE", "instant_consume": False},
    "trap_002_emp": {"position": "MELEE", "instant_consume": False},
    "trap_005_sensor": {"position": "MELEE", "instant_consume": False},
    "trap_006_antidr": {"position": "RANGED", "instant_consume": False},
    "trap_007_ballis": {"position": "MELEE", "instant_consume": False},
    "trap_008_farm": {"position": "MELEE", "instant_consume": False},
    "trap_012_mine": {"position": "MELEE", "instant_consume": False},
    "trap_018_bomb": {"position": "MELEE", "instant_consume": True},
    "trap_020_roadblock": {"position": "MELEE", "instant_consume": False},
    "trap_032_mound": {"position": "MELEE", "instant_consume": False},
    "trap_046_oxygen": {"position": "ALL", "instant_consume": False},
    "trap_080_garage": {"position": "MELEE", "instant_consume": False},
}


def sanitize_stage_dir_name(name: str) -> str:
    """将关卡 code/名称规范化为安全的目录名（保留连字符与中文，如 '9-12'、'MT-9'、'灰石剧场'）。"""
    text = _DIFF_TAG_RE.sub("", str(name or "").strip()).strip()
    text = _INVALID_PATH_CHARS_RE.sub("_", text)
    text = re.sub(r"\s+", "_", text).strip("._ ")
    return text or "unknown"


def stage_homework_dir(stage_name: str, base_temp: str | Path = TEMP_DIR) -> Path:
    return Path(base_temp) / "homework" / sanitize_stage_dir_name(stage_name)


def stage_subdir(
    stage_name: str,
    category: str,
    base_temp: str | Path = TEMP_DIR,
) -> Path:
    if category not in STAGE_SUBDIRS:
        raise ValueError(
            f"Unsupported stage subdir {category!r}; expected one of {STAGE_SUBDIRS}"
        )
    return stage_homework_dir(stage_name, base_temp=base_temp) / category


def ensure_stage_dir(
    stage_name: str,
    subdirs: tuple[str, ...] = (),
    base_temp: str | Path = TEMP_DIR,
) -> dict[str, Path]:
    root = stage_homework_dir(stage_name, base_temp=base_temp)
    root.mkdir(parents=True, exist_ok=True)
    out = {"root": root}
    for cat in subdirs:
        sub = stage_subdir(stage_name, cat, base_temp=base_temp)
        sub.mkdir(parents=True, exist_ok=True)
        out[cat] = sub
    return out


def infer_stage_dir_from_level(level_path: str | Path | None) -> Path | None:
    if not level_path:
        return None
    p = Path(level_path).resolve()
    if p.parent.name == "levels":
        return p.parent.parent
    return p.parent


def discover_stage_meta(level_path: str | Path | None) -> Path | None:
    """根据 level.json 路径自动定位同关 meta.json（兼容旧版 meta/stage_meta.json）。"""
    if not level_path:
        return None
    p = Path(level_path).resolve()
    stage_root = infer_stage_dir_from_level(p)
    candidates: list[Path] = []
    if stage_root is not None:
        candidates.append(stage_root / STAGE_META_FILENAME)
        candidates.append(stage_root / "meta" / "stage_meta.json")
    candidates.append(p.parent / STAGE_META_FILENAME)
    candidates.append(p.parent / "stage_meta.json")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def discover_stage_enemies(level_path: str | Path | None) -> Path | None:
    """根据 level.json 路径自动定位同关 enemies.json（兼容旧版 enemies/enemies_*.json）。"""
    if not level_path:
        return None
    p = Path(level_path).resolve()
    stage_root = infer_stage_dir_from_level(p)
    if stage_root is None:
        return None
    direct = stage_root / STAGE_ENEMIES_FILENAME
    if direct.is_file():
        return direct
    for cand in sorted(stage_root.glob("enemies*.json")):
        if cand.is_file():
            return cand
    legacy_dir = stage_root / "enemies"
    if legacy_dir.is_dir():
        matches = sorted(legacy_dir.glob("enemies*.json"))
        if matches:
            return matches[0]
    return None


def discover_stage_dir_assets(stage_dir: str | Path) -> dict[str, Any]:
    """给定 temp/homework/<关卡名称> 目录，自动发现其中的 level.json / level_cm.json / enemies.json / meta.json / summary.md。"""
    root = Path(stage_dir).resolve()

    normal_level = root / STAGE_LEVEL_FILENAME
    if not normal_level.is_file():
        normal_level = None

    cm_level = root / STAGE_CM_LEVEL_FILENAME
    if not cm_level.is_file():
        cm_level = None

    level_files: list[Path] = []
    if normal_level is not None:
        level_files.append(normal_level)
    if cm_level is not None:
        level_files.append(cm_level)
    for extra in sorted(root.glob("level_*.json")):
        if extra not in level_files and extra.is_file():
            level_files.append(extra)

    # Backward-compatible fallback for legacy levels/ subdir
    if not level_files and (root / "levels").is_dir():
        level_files = sorted((root / "levels").glob("level_*.json"))
        for lf in level_files:
            low = lf.name.lower()
            if "#f#" in low or "_cm" in low or low.endswith("_f.json"):
                cm_level = cm_level or lf
            else:
                normal_level = normal_level or lf

    if normal_level is None and level_files:
        normal_level = level_files[0]

    enemies_file = root / STAGE_ENEMIES_FILENAME
    if not enemies_file.is_file():
        enemies_file = None
        for cand in sorted(root.glob("enemies*.json")):
            if cand.is_file():
                enemies_file = cand
                break
        if enemies_file is None and (root / "enemies").is_dir():
            cands = sorted((root / "enemies").glob("enemies*.json"))
            enemies_file = cands[0] if cands else None

    meta_file = root / STAGE_META_FILENAME
    if not meta_file.is_file():
        legacy_meta = root / "meta" / "stage_meta.json"
        meta_file = legacy_meta if legacy_meta.is_file() else None

    summary_file = root / STAGE_SUMMARY_FILENAME
    if not summary_file.is_file():
        summary_file = None

    return {
        "root": root,
        "levels": level_files,
        "normal_level": normal_level,
        "cm_level": cm_level,
        "enemies": enemies_file,
        "stage_meta": meta_file,
        "summary": summary_file,
    }


def load_stage_meta(meta_path: str | Path | None) -> dict[str, Any] | None:
    if not meta_path:
        return None
    p = Path(meta_path)
    if not p.is_file():
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def rune_matches_difficulty(
    mask: Any, *, cm: bool | None = None, diff: int | None = None
) -> bool:
    """
    统一判断关卡 rune 的 difficultyMask 是否适用于当前难度。
    兼容字符串枚举（ALL / NORMAL / FOUR_STAR / SIX_STAR）与整数位掩码（1=NORMAL, 2=FOUR_STAR, 3=ALL, 4=SIX_STAR）。
    - 传入 cm=True/False 时用于仿真（普通/突袭单次运行）
    - 传入 diff=1/2/3 时用于静态校验（1=仅普通, 2=仅突袭, 3=普通与突袭通用）
    """
    if mask is None:
        return True

    norm: set[str]
    if isinstance(mask, int) and not isinstance(mask, bool):
        norm = set()
        if mask & 1:
            norm.add("NORMAL")
        if mask & 2:
            norm.add("FOUR_STAR")
        if mask & 4:
            norm.add("SIX_STAR")
        if not norm:
            norm = {"NORMAL", "FOUR_STAR"}
    else:
        s = str(mask).strip().upper()
        if s in ("ALL", ""):
            norm = {"NORMAL", "FOUR_STAR", "SIX_STAR"}
        elif s == "NORMAL":
            norm = {"NORMAL"}
        elif s == "FOUR_STAR":
            norm = {"FOUR_STAR"}
        elif s == "SIX_STAR":
            norm = {"SIX_STAR"}
        else:
            norm = {s}

    if cm is not None:
        return ("FOUR_STAR" in norm) if cm else ("NORMAL" in norm)
    if diff is not None:
        if diff == 1:
            return "NORMAL" in norm
        if diff == 2:
            return "FOUR_STAR" in norm
        return ("NORMAL" in norm) or ("FOUR_STAR" in norm)
    return True


def parse_forbidden_tiles(
    levels: list[dict[str, Any]],
    rows: int,
    *,
    cm: bool | None = None,
    diff: int | None = None,
) -> set[tuple[int, int]]:
    """从关卡 runes 解析 global_forbid_location 禁格集合（已转换为 MAA (x, y) 坐标）。"""
    forbidden: set[tuple[int, int]] = set()
    for lv in levels:
        if not lv:
            continue
        for rune in lv.get("runes") or []:
            if (
                not isinstance(rune, dict)
                or rune.get("key") != "global_forbid_location"
            ):
                continue
            if not rune_matches_difficulty(
                rune.get("difficultyMask", "ALL"), cm=cm, diff=diff
            ):
                continue
            for bb in rune.get("blackboard") or []:
                if bb.get("key") == "location" and bb.get("valueStr"):
                    for rm in re.finditer(
                        r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", str(bb["valueStr"])
                    ):
                        r_u, c_u = int(rm.group(1)), int(rm.group(2))
                        forbidden.add((c_u, (rows - 1) - r_u))
    return forbidden


def infer_trap_deploy_meta(
    ckey: str, unit_meta: dict[str, Any] | None = None
) -> dict[str, Any]:
    """
    综合 character_table 动态元数据与极简 Prefab 覆写，推导预置装置的部署位与是否瞬发消耗。
    - deploy_position 为 None 时表示 JSON 未限定近战/远程（校验时允许任意可部署地块）。
    """
    unit = unit_meta or {}
    ov = TRAP_PREFAB_OVERRIDES.get(ckey, {})
    desc = str(unit.get("description") or "")
    raw_pos = unit.get("position")

    deploy_pos: str | None
    if raw_pos in ("MELEE", "RANGED", "ALL"):
        deploy_pos = raw_pos
    elif "position" in ov:
        deploy_pos = ov["position"]
    elif ("近战位" in desc and "远程位" in desc) or ("地面" in desc and "高台" in desc):
        deploy_pos = "ALL"
    elif "远程位" in desc or "部署在高台" in desc:
        deploy_pos = "RANGED"
    elif "近战位" in desc or "部署在地面" in desc:
        deploy_pos = "MELEE"
    else:
        deploy_pos = None

    if "instant_consume" in ov:
        instant_consume = bool(ov["instant_consume"])
    elif any(kw in desc for kw in ("部署后立即爆炸", "部署后立即", "不计入部署人数")):
        instant_consume = True
    else:
        instant_consume = False

    return {
        "position": deploy_pos,
        "instant_consume": instant_consume,
    }


def resolve_stage_token_cards(
    lv: dict[str, Any] | None,
    stage_meta: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """
    动态解析关卡 predefines.tokenCards，返回 display_name -> 完整装置信息字典。
    所有名称、费用、面板属性、范围与技能均直接来自 meta.json（即 character_table/skill_table/range_table）。
    """
    if not lv:
        return {}
    pre_units = (stage_meta or {}).get("predefine_units") or {}
    result: dict[str, dict[str, Any]] = {}

    for tc in (lv.get("predefines") or {}).get("tokenCards") or []:
        inst = tc.get("inst") or {}
        ckey = inst.get("characterKey")
        if not ckey:
            continue
        unit = pre_units.get(ckey)
        deploy_meta = infer_trap_deploy_meta(ckey, unit)
        name = (unit or {}).get("name") or tc.get("alias") or ckey
        cnt = int(tc.get("initialCnt", 0) or 0)
        is_hidden = bool(tc.get("hidden", False))
        stats = dict((unit or {}).get("stats") or {})
        entry_stats = {
            "maxHp": float(stats.get("maxHp", 100.0) or 100.0),
            "atk": float(stats.get("atk", 0.0) or 0.0),
            "def": float(stats.get("def", 0.0) or 0.0),
            "magicResistance": float(stats.get("magicResistance", 0.0) or 0.0),
            "cost": float(
                stats.get("cost", 5.0) if stats.get("cost") is not None else 5.0
            ),
            "blockCnt": int(stats.get("blockCnt", 0) or 0),
            "baseAttackTime": float(stats.get("baseAttackTime", 1.0) or 1.0),
            "attackSpeed": float(stats.get("attackSpeed", 100.0) or 100.0),
        }
        range_grids = (unit or {}).get("rangeGrids") or [[0, 0]]
        raw_skills = (unit or {}).get("skills") or []
        sim_skills = []
        for idx, sk in enumerate(raw_skills, start=1):
            sim_skills.append(
                {
                    "index": sk.get("index", idx),
                    "skillId": sk.get("skillId"),
                    "name": sk.get("name", ""),
                    "unlocked": True,
                    "skillType": sk.get("skillType", "PASSIVE"),
                    "spType": str(sk.get("spType", "8")),
                    "initSp_lv7": sk.get("initSp", 0) or 0,
                    "spCost_lv7": sk.get("spCost", 0) or 0,
                    "duration_lv7": sk.get("duration", 0.0) or 0.0,
                    "blackboard_lv7": sk.get("blackboard") or [],
                    "initSp_lv4": sk.get("initSp", 0) or 0,
                    "spCost_lv4": sk.get("spCost", 0) or 0,
                    "duration_lv4": sk.get("duration", 0.0) or 0.0,
                    "blackboard_lv4": sk.get("blackboard") or [],
                    "rangeGrids": sk.get("rangeGrids") or range_grids,
                }
            )
        if not sim_skills:
            sim_skills = [
                {
                    "index": 1,
                    "unlocked": True,
                    "skillType": "PASSIVE",
                    "spType": "8",
                    "initSp_lv7": 0,
                    "spCost_lv7": 0,
                    "duration_lv7": 0.0,
                    "blackboard_lv7": [],
                    "initSp_lv4": 0,
                    "spCost_lv4": 0,
                    "duration_lv4": 0.0,
                    "blackboard_lv4": [],
                    "rangeGrids": range_grids,
                }
            ]

        existing = result.get(name)
        if existing is not None:
            existing["initial_cnt"] += cnt
            continue

        result[name] = {
            "id": ckey,
            "key": ckey,
            "name": name,
            "profession": "TOKEN",
            "subProfessionId": (unit or {}).get("subProfessionId") or "token",
            "position": deploy_meta["position"],
            "elite": 0,
            "level": int(inst.get("level", 1) or 1),
            "potential": 1,
            "instant_consume": deploy_meta["instant_consume"],
            "initial_cnt": cnt,
            "hidden": is_hidden,
            "description": (unit or {}).get("description") or "",
            "from_stage_meta": unit is not None,
            "stats": entry_stats,
            "rangeGrids": [tuple(g) for g in range_grids],
            "talents": (unit or {}).get("talents") or [],
            "skills": sim_skills,
        }

    return result


def resolve_stage_token_insts(
    lv: dict[str, Any] | None,
    stage_meta: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    动态解析关卡 predefines.tokenInsts（地图预置装置），附带 MAA 坐标与 meta.json 中的技能/范围信息。
    """
    if not lv:
        return []
    grid = (lv.get("mapData") or {}).get("map") or []
    rows = len(grid)
    pre_units = (stage_meta or {}).get("predefine_units") or {}
    out: list[dict[str, Any]] = []

    for tk in (lv.get("predefines") or {}).get("tokenInsts") or []:
        inst = tk.get("inst") or {}
        ckey = inst.get("characterKey")
        pos = tk.get("position")
        if not ckey or pos is None:
            continue
        mx = int(pos["col"])
        my = (rows - 1) - int(pos["row"]) if rows else int(pos["row"])
        unit = pre_units.get(ckey) or {}
        sk_idx = int(tk.get("skillIndex", 0) or 0)
        skills = unit.get("skills") or []
        active_skill = (
            skills[sk_idx]
            if 0 <= sk_idx < len(skills)
            else (skills[0] if skills else None)
        )
        out.append(
            {
                "key": ckey,
                "alias": tk.get("alias") or ckey,
                "name": unit.get("name") or tk.get("alias") or ckey,
                "pos": (mx, my),
                "direction": str(tk.get("direction") or "NONE").upper(),
                "hidden": bool(tk.get("hidden", False)),
                "skill_index": sk_idx,
                "unit": unit,
                "active_skill": active_skill,
                "override_skill_bb": tk.get("overrideSkillBlackboard"),
            }
        )
    return out


def rotate_range_grids(
    grids: list[tuple[int, int]] | list[list[int]],
    pos: tuple[int, int],
    direction: str,
    cols: int,
    rows: int,
) -> set[tuple[int, int]]:
    """按 MAA 坐标系（y 轴向下）旋转 range_table.json 网格。"""
    ox, oy = pos
    d = str(direction or "RIGHT").strip().lower()
    res: set[tuple[int, int]] = set()
    for c, r in grids:
        if d in ("right", "右"):
            dx, dy = c, -r
        elif d in ("left", "左"):
            dx, dy = -c, r
        elif d in ("up", "上"):
            dx, dy = r, -c
        elif d in ("down", "下"):
            dx, dy = -r, c
        else:
            dx, dy = c, -r
        nx, ny = ox + dx, oy + dy
        if 0 <= nx < cols and 0 <= ny < rows:
            res.add((nx, ny))
    return res


def op_has_faction(op_data: dict[str, Any] | None, faction_id: str) -> bool:
    """动态判断干员是否归属指定阵营（检查 factions / nationId / groupId / teamId / mainPower / subPower）。"""
    if not op_data or not faction_id:
        return False
    factions = op_data.get("factions")
    if isinstance(factions, list):
        return faction_id in factions
    for k in ("nationId", "groupId", "teamId"):
        if op_data.get(k) == faction_id:
            return True
    mp = op_data.get("mainPower")
    if isinstance(mp, dict) and any(
        mp.get(k) == faction_id for k in ("nationId", "groupId", "teamId")
    ):
        return True
    for sp in op_data.get("subPower") or []:
        if isinstance(sp, dict) and any(
            sp.get(k) == faction_id for k in ("nationId", "groupId", "teamId")
        ):
            return True
    return False


def format_rel_path(path: str | Path) -> str:
    try:
        return os.path.relpath(str(path), str(WORKSPACE)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")
