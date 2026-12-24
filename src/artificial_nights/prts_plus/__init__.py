#!/usr/bin/env python3
"""Step 0 MAA 作业站（prts.maa.plus）关卡解析、作业检索与下载子包对外公开入口。"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

try:
    from artificial_nights.user import (
        load_owned_operator_box,
        load_owned_operators,
    )
except ImportError:
    from user import (
        load_owned_operator_box,
        load_owned_operators,
    )

from .common import (
    DEFAULT_BASE_URL,
    DEFAULT_OUT_DIR,
    DEFAULT_STAGE_SOURCE,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    VALID_ORDER_BY,
    PrtsPlusError,
    create_http_client,
    request_json,
)

if TYPE_CHECKING:
    from .client import (
        CopilotDetail,
        CopilotSummary,
        LevelInfo,
        PrtsPlusClient,
        QueryResult,
        RequirementsCheck,
        build_arg_parser,
        check_opers_requirements,
        fetch_homeworks_by_stage,
        get_copilot,
        load_stages,
        match_levels,
        parse_prts_plus_stage,
        resolve_prts_plus_stages,
        save_homework,
        search_copilots,
    )

_CLIENT_EXPORTS = frozenset(
    {
        "CopilotDetail",
        "CopilotSummary",
        "LevelInfo",
        "PrtsPlusClient",
        "QueryResult",
        "RequirementsCheck",
        "build_arg_parser",
        "check_opers_requirements",
        "fetch_homeworks_by_stage",
        "get_copilot",
        "load_stages",
        "match_levels",
        "parse_prts_plus_stage",
        "resolve_prts_plus_stages",
        "save_homework",
        "search_copilots",
    }
)


def __getattr__(name: str) -> Any:
    if name in _CLIENT_EXPORTS:
        mod = import_module(".client", __name__)
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _CLIENT_EXPORTS)


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_OUT_DIR",
    "DEFAULT_STAGE_SOURCE",
    "DEFAULT_TIMEOUT",
    "DEFAULT_USER_AGENT",
    "VALID_ORDER_BY",
    "CopilotDetail",
    "CopilotSummary",
    "LevelInfo",
    "PrtsPlusClient",
    "PrtsPlusError",
    "QueryResult",
    "RequirementsCheck",
    "build_arg_parser",
    "check_opers_requirements",
    "create_http_client",
    "fetch_homeworks_by_stage",
    "get_copilot",
    "load_owned_operator_box",
    "load_owned_operators",
    "load_stages",
    "match_levels",
    "parse_prts_plus_stage",
    "request_json",
    "resolve_prts_plus_stages",
    "save_homework",
    "search_copilots",
]
