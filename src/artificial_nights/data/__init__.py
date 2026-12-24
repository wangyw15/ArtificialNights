#!/usr/bin/env python3
"""Step 1 关卡数据、名称解析与提取工具子包对外公开入口。"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

try:
    from artificial_nights.paths import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
        DEFAULT_OPS_FULL_PATH,
        DEFAULT_OPS_SUMMARY_PATH,
        TEMP_DIR,
        TEMP_HOMEWORK_DIR,
        TEMP_MISC_DIR,
        USER_DIR,
        WORKSPACE,
    )
except ImportError:
    from paths import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
        DEFAULT_OPS_FULL_PATH,
        DEFAULT_OPS_SUMMARY_PATH,
        TEMP_DIR,
        TEMP_HOMEWORK_DIR,
        TEMP_MISC_DIR,
        USER_DIR,
        WORKSPACE,
    )

from .stage import (
    STAGE_CM_LEVEL_FILENAME,
    STAGE_ENEMIES_FILENAME,
    STAGE_LEVEL_FILENAME,
    STAGE_META_FILENAME,
    STAGE_SUBDIRS,
    STAGE_SUMMARY_FILENAME,
    TRAP_PREFAB_OVERRIDES,
    discover_stage_dir_assets,
    discover_stage_enemies,
    discover_stage_meta,
    ensure_stage_dir,
    format_rel_path,
    infer_stage_dir_from_level,
    infer_trap_deploy_meta,
    load_stage_meta,
    op_has_faction,
    parse_forbidden_tiles,
    resolve_stage_token_cards,
    resolve_stage_token_insts,
    rotate_range_grids,
    rune_matches_difficulty,
    sanitize_stage_dir_name,
    stage_homework_dir,
    stage_subdir,
)
from .stage_resolver import (
    DEFAULT_PRTS_PLUS_BASE_URL,
    DEFAULT_STAGE_SOURCE,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    VALID_STAGE_SOURCES,
    StageNotFoundError,
    StageRecord,
    StageSource,
    load_local_stages,
    load_prts_plus_stages,
    match_stages,
    resolve_stages,
    strip_difficulty_tag,
)

DEFAULT_BOX = DEFAULT_BOX_PATH
DEFAULT_CONFIG = DEFAULT_CONFIG_PATH

if TYPE_CHECKING:
    from .extract import (
        BOX_CACHE_SCHEMA_VERSION,
        check_environment,
        dump_core_bb,
        extract_owned_operators,
        extract_stage,
        extract_upgrade_targets,
        is_box_cache_fresh,
        resolve_gamedata_dir,
    )

_EXTRACT_EXPORTS = frozenset(
    {
        "BOX_CACHE_SCHEMA_VERSION",
        "check_environment",
        "dump_core_bb",
        "extract_owned_operators",
        "extract_stage",
        "extract_upgrade_targets",
        "is_box_cache_fresh",
        "resolve_gamedata_dir",
    }
)


def __getattr__(name: str) -> Any:
    if name in _EXTRACT_EXPORTS:
        mod = import_module(".extract", __name__)
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _EXTRACT_EXPORTS)


__all__ = [
    "BOX_CACHE_SCHEMA_VERSION",
    "DEFAULT_BOX",
    "DEFAULT_BOX_PATH",
    "DEFAULT_CONFIG",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_OPS_FULL_PATH",
    "DEFAULT_OPS_SUMMARY_PATH",
    "DEFAULT_PRTS_PLUS_BASE_URL",
    "DEFAULT_STAGE_SOURCE",
    "DEFAULT_TIMEOUT",
    "DEFAULT_USER_AGENT",
    "STAGE_CM_LEVEL_FILENAME",
    "STAGE_ENEMIES_FILENAME",
    "STAGE_LEVEL_FILENAME",
    "STAGE_META_FILENAME",
    "STAGE_SUBDIRS",
    "STAGE_SUMMARY_FILENAME",
    "TEMP_DIR",
    "TEMP_HOMEWORK_DIR",
    "TEMP_MISC_DIR",
    "TRAP_PREFAB_OVERRIDES",
    "USER_DIR",
    "VALID_STAGE_SOURCES",
    "WORKSPACE",
    "StageNotFoundError",
    "StageRecord",
    "StageSource",
    "check_environment",
    "discover_stage_dir_assets",
    "discover_stage_enemies",
    "discover_stage_meta",
    "dump_core_bb",
    "ensure_stage_dir",
    "extract_owned_operators",
    "extract_stage",
    "extract_upgrade_targets",
    "format_rel_path",
    "infer_stage_dir_from_level",
    "infer_trap_deploy_meta",
    "is_box_cache_fresh",
    "load_local_stages",
    "load_prts_plus_stages",
    "load_stage_meta",
    "match_stages",
    "op_has_faction",
    "parse_forbidden_tiles",
    "resolve_gamedata_dir",
    "resolve_stage_token_cards",
    "resolve_stage_token_insts",
    "resolve_stages",
    "rotate_range_grids",
    "rune_matches_difficulty",
    "sanitize_stage_dir_name",
    "stage_homework_dir",
    "stage_subdir",
    "strip_difficulty_tag",
]
