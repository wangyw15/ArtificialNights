#!/usr/bin/env python3
"""工作区根目录及跨模块共用的默认目录与文件路径常量（纯标准库）。"""

from __future__ import annotations

from pathlib import Path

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
]
