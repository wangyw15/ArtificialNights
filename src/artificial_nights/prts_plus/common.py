#!/usr/bin/env python3
"""MAA 作业站（prts.maa.plus）子包公用常量、异常与 HTTP JSON 请求辅助函数。"""

from __future__ import annotations

from typing import Any

try:
    from artificial_nights.data import StageSource
    from artificial_nights.paths import TEMP_MISC_DIR
except ImportError:
    from data import StageSource
    from paths import TEMP_MISC_DIR

DEFAULT_BASE_URL = "https://prts.maa.plus"
DEFAULT_TIMEOUT = 15.0
DEFAULT_USER_AGENT = "ArtificialNights/0.1 (https://github.com/MaaAssistantArknights)"
DEFAULT_STAGE_SOURCE: StageSource = "prts_plus"
DEFAULT_OUT_DIR = TEMP_MISC_DIR / "prts_plus"
VALID_ORDER_BY: tuple[str, ...] = ("hot", "views", "id")


class PrtsPlusError(RuntimeError):
    """prts.maa.plus 接口调用或解析错误。"""


def create_http_client(
    *,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
) -> Any:
    """创建配置好基础地址与 User-Agent 的 httpx2.Client（按需延迟导入 httpx2）。"""
    import httpx2

    return httpx2.Client(
        base_url=base_url.rstrip("/"),
        timeout=timeout,
        headers={"User-Agent": user_agent},
        follow_redirects=True,
    )


def request_json(
    http_client: Any,
    path: str,
    *,
    base_url: str = DEFAULT_BASE_URL,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """向 prts.maa.plus 发送 GET 请求并校验 JSON 响应结构与 status_code。"""
    try:
        import httpx2

        http_error_types: tuple[type[BaseException], ...] = (httpx2.HTTPError,)
    except ImportError:
        http_error_types = ()

    clean_base = base_url.rstrip("/")
    try:
        resp = (
            http_client.get(path, params=params)
            if params is not None
            else http_client.get(path)
        )
        resp.raise_for_status()
        payload = resp.json()
    except http_error_types as ex:
        raise PrtsPlusError(f"请求 {clean_base}{path} 失败: {ex}") from ex
    except ValueError as ex:
        raise PrtsPlusError(f"解析 {clean_base}{path} 响应 JSON 失败: {ex}") from ex

    if not isinstance(payload, dict):
        raise PrtsPlusError(f"接口 {path} 返回格式异常: 预期 JSON 对象")
    status_code = payload.get("status_code")
    if status_code is not None and int(status_code) != 200:
        msg = payload.get("message") or payload.get("data") or "未知错误"
        raise PrtsPlusError(f"接口 {path} 返回错误 (status_code={status_code}): {msg}")
    return payload


__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_OUT_DIR",
    "DEFAULT_STAGE_SOURCE",
    "DEFAULT_TIMEOUT",
    "DEFAULT_USER_AGENT",
    "VALID_ORDER_BY",
    "PrtsPlusError",
    "create_http_client",
    "request_json",
]
