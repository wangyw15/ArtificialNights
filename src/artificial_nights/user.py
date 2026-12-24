#!/usr/bin/env python3
"""工作区默认路径常量，以及个人配置（user/config.json）、干员箱与解析缓存的共用读取模块（纯标准库）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

WORKSPACE: Path = Path(__file__).resolve().parents[2]

USER_DIR: Path = WORKSPACE / "user"
HOMEWORK_DIR: Path = WORKSPACE / "homework"
TEMP_DIR: Path = WORKSPACE / "temp"
TEMP_HOMEWORK_DIR: Path = TEMP_DIR / "homework"
TEMP_MISC_DIR: Path = TEMP_DIR / "misc"

DEFAULT_CONFIG_PATH: Path = USER_DIR / "config.json"
DEFAULT_BOX_PATH: Path = USER_DIR / "Arknights_OperBox_Export.json"
DEFAULT_OPS_FULL_PATH: Path = USER_DIR / "owned_operators_full.json"
DEFAULT_OPS_SUMMARY_PATH: Path = USER_DIR / "owned_operators_summary.txt"


def is_placeholder_path(path_str: Any) -> bool:
    """判断配置路径是否为空或仍为示例占位符（如 '<PATH_TO_GAMEDATA>' / 'TODO'）。"""
    if not path_str or not str(path_str).strip():
        return True
    s = str(path_str).strip()
    return ("<" in s and ">" in s) or s in ("TODO", "YOUR_PATH_HERE")


def normalize_gamedata_dir(path_str: str | Path) -> Path:
    """规范化 gamedata 目录路径，自动兼容指向仓库根目录（gamedata / zh_CN/gamedata / cn/gamedata）的写法。"""
    p = Path(os.path.normpath(os.path.expanduser(str(path_str).strip())))
    for cand in (
        p,
        p / "gamedata",
        p / "zh_CN" / "gamedata",
        p / "cn" / "gamedata",
    ):
        try:
            if (cand / "excel").is_dir():
                return cand
        except OSError:
            pass
    return p


def load_user_config(
    config_path: str | Path = DEFAULT_CONFIG_PATH,
) -> dict[str, Any]:
    """读取个人配置文件（user/config.json，兼容 UTF-8 BOM）。"""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"未找到个人配置文件: {path}")
    with path.open(encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"个人配置文件根节点应为 JSON 对象: {path}")
    return data


def resolve_gamedata_dir(
    gamedata_dir: str | Path | None = None,
    config_path: str | Path | None = DEFAULT_CONFIG_PATH,
) -> Path:
    """按优先级解析本地 gamedata 根目录：显式参数 > user/config.json > 环境变量 ARKNIGHTS_GAMEDATA_DIR。"""
    if gamedata_dir is not None and not is_placeholder_path(gamedata_dir):
        return normalize_gamedata_dir(gamedata_dir)

    if config_path is not None:
        cfg_path = Path(config_path)
        if cfg_path.exists():
            cfg = load_user_config(cfg_path)
            raw = cfg.get("arknights_gamedata_dir")
            if raw and not is_placeholder_path(raw):
                return normalize_gamedata_dir(str(raw))

    env_dir = os.environ.get("ARKNIGHTS_GAMEDATA_DIR")
    if env_dir and not is_placeholder_path(env_dir):
        return normalize_gamedata_dir(env_dir)

    raise FileNotFoundError(
        f"未配置有效的 arknights_gamedata_dir（检查 {config_path} 或环境变量 ARKNIGHTS_GAMEDATA_DIR）"
    )


def load_operator_box(
    box_path: str | Path = DEFAULT_BOX_PATH,
) -> list[dict[str, Any]]:
    """读取 MAA 导出的原始个人干员箱列表（兼容 UTF-8 BOM）。"""
    path = Path(box_path)
    if not path.exists():
        raise FileNotFoundError(
            f"未找到个人干员箱导出文件: {path}（请从 MAA 导出至 user/Arknights_OperBox_Export.json）"
        )
    with path.open(encoding="utf-8-sig") as f:
        rows = json.load(f)
    if not isinstance(rows, list):
        raise ValueError(f"个人干员箱根节点应为 JSON 数组: {path}")
    return [item for item in rows if isinstance(item, dict)]


def load_owned_operator_box(
    box_path: str | Path = DEFAULT_BOX_PATH,
) -> dict[str, dict[str, Any]]:
    """读取 MAA 导出的个人干员箱（含 UTF-8 BOM），返回已拥有干员的完整条目映射（含 elite/level/potential）。"""
    return {
        str(item["name"]).strip(): item
        for item in load_operator_box(box_path)
        if item.get("own") and item.get("name")
    }


def load_owned_operators(box_path: str | Path = DEFAULT_BOX_PATH) -> set[str]:
    """读取 MAA 导出的个人干员箱（含 UTF-8 BOM），返回已拥有干员名称集合。"""
    return set(load_owned_operator_box(box_path).keys())


def load_ops_full_data(
    path: str | Path = DEFAULT_OPS_FULL_PATH,
) -> dict[str, Any]:
    """读取个人干员全量解析缓存原始 JSON（user/owned_operators_full.json）。"""
    ops_path = Path(path)
    if not ops_path.exists():
        raise FileNotFoundError(
            f"未找到个人干员解析缓存 {ops_path}。首次使用请先运行 "
            "`uv run python -B src/artificial_nights/data/extract.py --check-env` 按引导配置环境并执行 `--box`。"
        )
    with ops_path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"干员解析缓存根节点应为 JSON 对象: {ops_path}")
    return data


def load_ops_db_with_const(
    path: str | Path = DEFAULT_OPS_FULL_PATH,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """读取个人干员解析缓存，返回 (name -> 干员数据字典, game_const)。"""
    data = load_ops_full_data(path)
    operators = data.get("operators")
    if not isinstance(operators, list):
        raise ValueError(f"干员解析缓存缺少 operators 列表: {path}")
    ops_map = {
        str(op["name"]): op
        for op in operators
        if isinstance(op, dict) and op.get("name")
    }
    game_const = data.get("game_const")
    return ops_map, game_const if isinstance(game_const, dict) else {}


def load_ops_db(
    path: str | Path = DEFAULT_OPS_FULL_PATH,
) -> dict[str, dict[str, Any]]:
    """读取个人干员解析缓存，返回 name -> 干员数据字典。"""
    ops_map, _ = load_ops_db_with_const(path)
    return ops_map


__all__ = [
    "DEFAULT_BOX_PATH",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_OPS_FULL_PATH",
    "DEFAULT_OPS_SUMMARY_PATH",
    "HOMEWORK_DIR",
    "TEMP_DIR",
    "TEMP_HOMEWORK_DIR",
    "TEMP_MISC_DIR",
    "USER_DIR",
    "WORKSPACE",
    "is_placeholder_path",
    "load_operator_box",
    "load_ops_db",
    "load_ops_db_with_const",
    "load_ops_full_data",
    "load_owned_operator_box",
    "load_owned_operators",
    "load_user_config",
    "normalize_gamedata_dir",
    "resolve_gamedata_dir",
]
