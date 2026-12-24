#!/usr/bin/env python3
"""
通用关卡名称解析模块：
将用户输入的关卡代号（如 6-5、GT-3、MT-9、15-17）、关卡中文名（如 灰石剧场、解决谁？、意外之旅）、
多词组合（如 日达诺夫园区 LT-2）或规范 stage_id（如 main_06-05、a001_03）统一解析为 StageRecord 列表。

支持两种数据源（通过 source 参数切换，默认使用本地解包数据 "local"）：
  - "local"     : 读取本地 gamedata 下的 excel/stage_table.json（纯标准库、离线可用）
  - "prts_plus" : 读取 MAA 作业站 https://prts.maa.plus/arknights/level（按需延迟导入 httpx2）
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

StageSource = Literal["local", "prts_plus"]

DEFAULT_STAGE_SOURCE: StageSource = "local"
VALID_STAGE_SOURCES: tuple[StageSource, ...] = ("local", "prts_plus")

DEFAULT_PRTS_PLUS_BASE_URL = "https://prts.maa.plus"
DEFAULT_TIMEOUT = 15.0
DEFAULT_USER_AGENT = "ArtificialNights/0.1 (https://github.com/MaaAssistantArknights)"

try:
    from artificial_nights.paths import DEFAULT_CONFIG_PATH
except ImportError:
    from paths import DEFAULT_CONFIG_PATH

_DIFFICULTY_TAG_RE = re.compile(r"[（(](标准|磨难|剧情|突袭|险地|普通)[）)]\s*$")
_PUNCT_RE = re.compile(r'[\s\-—–_·・,，。！？!?“”"\'‘’《》【】\[\]()（）:：;；]+')


class StageNotFoundError(ValueError):
    """未在指定关卡数据源中匹配到目标关卡。"""


@dataclass(slots=True)
class StageRecord:
    """统一的关卡元数据记录（兼容本地 stage_table.json 与 prts.maa.plus /arknights/level）。"""

    stage_id: str
    level_id: str
    code: str
    name: str
    cat_one: str = ""
    cat_two: str = ""
    difficulty: str = ""
    hard_stage_id: str | None = None
    width: int = 0
    height: int = 0
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_local_stage(cls, stage_id: str, data: dict[str, Any]) -> StageRecord:
        hard_id = data.get("hardStagedId")
        return cls(
            stage_id=str(stage_id).strip(),
            level_id=str(data.get("levelId") or "").strip(),
            code=str(data.get("code") or "").strip(),
            name=str(data.get("name") or "").strip(),
            cat_one=str(data.get("stageType") or "").strip(),
            cat_two=str(data.get("zoneId") or "").strip(),
            difficulty=str(data.get("difficulty") or "").strip(),
            hard_stage_id=str(hard_id).strip() if hard_id else None,
            raw=data,
        )

    @classmethod
    def from_prts_plus(cls, data: dict[str, Any]) -> StageRecord:
        stage_id = str(data.get("stage_id") or "").strip()
        cat_three = str(data.get("cat_three") or "").strip()
        diff = ""
        if stage_id.lower().endswith("#f#") or "突袭" in cat_three:
            diff = "FOUR_STAR"
        elif "磨难" in cat_three or "险地" in cat_three:
            diff = "SIX_STAR"
        elif "标准" in cat_three:
            diff = "NORMAL"
        elif stage_id.lower().endswith("#s"):
            diff = "SIX_STAR"
        return cls(
            stage_id=stage_id,
            level_id=str(data.get("level_id") or "").strip(),
            code=cat_three,
            name=str(data.get("name") or "").strip(),
            cat_one=str(data.get("cat_one") or "").strip(),
            cat_two=str(data.get("cat_two") or "").strip(),
            difficulty=diff,
            width=int(data.get("width") or 0),
            height=int(data.get("height") or 0),
            raw=data,
        )

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> StageRecord:
        """兼容原 LevelInfo.from_api 别名。"""
        return cls.from_prts_plus(data)

    @property
    def cat_three(self) -> str:
        """兼容 prts.maa.plus 的 cat_three 字段名。"""
        return self.code

    @property
    def base_stage_id(self) -> str:
        return self.stage_id.split("#", 1)[0]

    @property
    def clean_code(self) -> str:
        return strip_difficulty_tag(self.code)

    @property
    def display_name(self) -> str:
        parts = [p for p in (self.cat_two, self.code, self.name) if p]
        label = " - ".join(parts) if parts else self.stage_id
        return f"{label} ({self.stage_id})"


def strip_difficulty_tag(text: str) -> str:
    """移除关卡代号末尾的难度括号标签，例如 '15-17（标准）' -> '15-17'。"""
    return _DIFFICULTY_TAG_RE.sub("", (text or "").strip()).strip()


def _normalize_text(text: str) -> str:
    return _PUNCT_RE.sub("", (text or "").strip()).lower()


def _is_placeholder_path(path_str: Any) -> bool:
    if not path_str or not str(path_str).strip():
        return True
    s = str(path_str).strip()
    return ("<" in s and ">" in s) or s in ("TODO", "YOUR_PATH_HERE")


def _normalize_gamedata_dir(path_str: str) -> Path:
    p = Path(os.path.normpath(os.path.expanduser(path_str.strip())))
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


def _resolve_local_gamedata_dir(
    gamedata_dir: str | Path | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
) -> Path:
    if gamedata_dir is not None and not _is_placeholder_path(str(gamedata_dir)):
        return _normalize_gamedata_dir(str(gamedata_dir))

    cfg_path = Path(config_path)
    if cfg_path.exists():
        with cfg_path.open(encoding="utf-8-sig") as f:
            cfg = json.load(f)
        raw = cfg.get("arknights_gamedata_dir")
        if raw and not _is_placeholder_path(raw):
            return _normalize_gamedata_dir(str(raw))

    env_dir = os.environ.get("ARKNIGHTS_GAMEDATA_DIR")
    if env_dir and not _is_placeholder_path(env_dir):
        return _normalize_gamedata_dir(env_dir)

    raise FileNotFoundError(
        f"未配置有效的 arknights_gamedata_dir（检查 {cfg_path} 或环境变量 ARKNIGHTS_GAMEDATA_DIR）"
    )


def load_local_stages(
    *,
    stage_table: dict[str, Any] | None = None,
    gamedata_dir: str | Path | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
) -> list[StageRecord]:
    """从本地 gamedata 的 excel/stage_table.json 加载全部关卡元数据。"""
    if stage_table is None:
        gd_dir = _resolve_local_gamedata_dir(gamedata_dir, config_path)
        table_path = gd_dir / "excel" / "stage_table.json"
        if not table_path.exists():
            raise FileNotFoundError(f"未找到本地关卡表: {table_path}")
        with table_path.open(encoding="utf-8") as f:
            stage_table = json.load(f)

    stages = stage_table.get("stages")
    if not isinstance(stages, dict):
        raise ValueError("stage_table.json 格式异常：缺少 stages 字典")

    return [
        StageRecord.from_local_stage(sid, sdata)
        for sid, sdata in stages.items()
        if isinstance(sdata, dict)
    ]


def load_prts_plus_stages(
    *,
    base_url: str = DEFAULT_PRTS_PLUS_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    http_client: Any | None = None,
) -> list[StageRecord]:
    """从 MAA 作业站（/arknights/level）加载全部关卡元数据。"""
    import httpx2

    owns_client = http_client is None
    client = http_client or httpx2.Client(
        base_url=base_url.rstrip("/"),
        timeout=timeout,
        headers={"User-Agent": DEFAULT_USER_AGENT},
        follow_redirects=True,
    )
    try:
        resp = client.get("/arknights/level")
        resp.raise_for_status()
        payload = resp.json()
    except httpx2.HTTPError as ex:
        raise RuntimeError(
            f"请求 {base_url.rstrip('/')}/arknights/level 失败: {ex}"
        ) from ex
    except ValueError as ex:
        raise RuntimeError(f"解析 /arknights/level 响应 JSON 失败: {ex}") from ex
    finally:
        if owns_client:
            client.close()

    if not isinstance(payload, dict):
        raise RuntimeError("/arknights/level 返回格式异常: 预期 JSON 对象")
    status_code = payload.get("status_code")
    if status_code is not None and int(status_code) != 200:
        msg = payload.get("message") or payload.get("data") or "未知错误"
        raise RuntimeError(
            f"/arknights/level 返回错误 (status_code={status_code}): {msg}"
        )

    raw_levels = payload.get("data")
    if not isinstance(raw_levels, list):
        raise RuntimeError("/arknights/level 返回数据缺少关卡列表")

    return [
        StageRecord.from_prts_plus(item)
        for item in raw_levels
        if isinstance(item, dict)
    ]


def _detect_query_difficulty_pref(query: str) -> str | None:
    q = query.lower()
    if "#f#" in q or "#s" in q or "突袭" in query or "磨难" in query or "险地" in query:
        return "hard"
    if "剧情" in query:
        return "story"
    if "标准" in query:
        return "normal"
    return None


def _strip_query_difficulty_words(query: str) -> str:
    cleaned = _DIFFICULTY_TAG_RE.sub("", query.strip())
    cleaned = re.sub(r"\s*(突袭|磨难|险地|剧情|标准)\s*$", "", cleaned)
    return cleaned.strip()


def _stage_variant_rank(rec: StageRecord, pref: str | None) -> tuple[int, int, str]:
    """同一关卡存在普通/#f#/#s/标准/磨难/剧情等多个条目时的排序权重（越小越优先）。"""
    sid = rec.stage_id.lower()
    code = rec.code
    diff = rec.difficulty.upper()

    has_std_tag = "标准" in code
    is_hard = (not has_std_tag) and (
        sid.endswith("#f#")
        or sid.endswith("#s")
        or diff in ("FOUR_STAR", "SIX_STAR")
        or "磨难" in code
        or "突袭" in code
        or "险地" in code
    )
    is_story = "剧情" in code or sid.endswith("_story") or diff == "STORY"

    if pref == "hard":
        variant_prio = 0 if is_hard else (1 if not is_story else 2)
    elif pref == "story":
        variant_prio = 0 if is_story else (1 if not is_hard else 2)
    else:
        if not is_hard and not is_story:
            variant_prio = 0 if "#" not in sid else 1
        elif is_hard:
            variant_prio = 2
        else:
            variant_prio = 3

    cat_prio = (
        0
        if rec.cat_one
        in (
            "主题曲",
            "活动关卡",
            "剿灭作战",
            "资源收集",
            "MAIN",
            "SUB",
            "ACTIVITY",
            "CAMPAIGN",
            "DAILY",
        )
        else 1
    )
    return (variant_prio, cat_prio, rec.stage_id)


def match_stages(
    records: Sequence[StageRecord],
    stage_query: str,
    *,
    expand_hard: bool = False,
) -> list[StageRecord]:
    """
    在关卡列表中按 7 层优先级匹配并去重排序：
      0: stage_id / level_id 精确匹配
      1: code（如 '6-5'、'GT-3'、'15-17（标准）'）精确匹配
      2: 去除难度括号标签后的 code（如 '15-17' -> '15-17（标准）'）精确匹配
      3: 关卡中文名 name 精确匹配（如 '灰石剧场'、'意外之旅'、'解决谁？'）
      4: 忽略标点/引号后的 code 或 name 精确匹配（如 '解决谁' -> '解决谁？'）
      5: 多词组合匹配（如 '日达诺夫园区 LT-2'、'骑兵与猎人 GT-3'）
      6: 子串模糊匹配

    当 expand_hard=True 时，若命中基础关卡会自动展开其对应的突袭/险地关（hard_stage_id / #f# / #s）。
    """
    raw_q = (stage_query or "").strip()
    if not raw_q:
        raise StageNotFoundError("关卡名称不能为空")

    pref = _detect_query_difficulty_pref(raw_q)
    q_lower = raw_q.lower()
    q_clean = _strip_query_difficulty_words(raw_q)
    q_clean_lower = q_clean.lower()
    q_norm = _normalize_text(q_clean)
    tokens = [t.lower() for t in re.split(r"\s+", q_clean) if t]

    by_id: dict[str, StageRecord] = {}
    scored: dict[str, tuple[int, tuple[int, int, str], StageRecord]] = {}

    def record(tier: int, rec: StageRecord) -> None:
        if not rec.stage_id:
            return
        vrank = _stage_variant_rank(rec, pref)
        prev = scored.get(rec.stage_id)
        if prev is None or (tier, vrank) < (prev[0], prev[1]):
            scored[rec.stage_id] = (tier, vrank, rec)

    for rec in records:
        if rec.stage_id and rec.stage_id not in by_id:
            by_id[rec.stage_id] = rec

        sid_l = rec.stage_id.lower()
        lid_l = rec.level_id.lower()
        code_l = rec.code.lower()
        clean_code_l = rec.clean_code.lower()
        name_l = rec.name.lower()

        if q_lower in (sid_l, lid_l):
            record(0, rec)
            continue
        if code_l and q_lower == code_l:
            record(1, rec)
            continue
        if clean_code_l and q_clean_lower == clean_code_l:
            record(2, rec)
            continue
        if name_l and q_clean_lower == name_l:
            record(3, rec)
            continue
        if q_norm and (
            (clean_code_l and q_norm == _normalize_text(rec.clean_code))
            or (name_l and q_norm == _normalize_text(rec.name))
        ):
            record(4, rec)
            continue

        haystack = f"{rec.cat_one} {rec.cat_two} {rec.code} {rec.name} {rec.stage_id} {rec.level_id}".lower()
        if len(tokens) > 1 and all(tok in haystack for tok in tokens):
            record(5, rec)
            continue
        if q_clean_lower and (
            q_clean_lower in code_l or q_clean_lower in name_l or q_clean_lower in sid_l
        ):
            record(6, rec)

    if not scored:
        raise StageNotFoundError(f"未找到匹配关卡: {stage_query!r}")

    ordered = sorted(scored.values(), key=lambda x: (x[0], x[1]))
    best_tier = ordered[0][0]
    if best_tier <= 4:
        result = [rec for tier, _, rec in ordered if tier == best_tier]
    else:
        result = [rec for _, _, rec in ordered]

    if expand_hard:
        seen_ids = {rec.stage_id for rec in result}
        for rec in list(result):
            candidates = []
            if rec.hard_stage_id:
                candidates.append(rec.hard_stage_id)
            if "#" not in rec.stage_id:
                candidates.extend((f"{rec.stage_id}#f#", f"{rec.stage_id}#s"))
            for cid in candidates:
                if cid in by_id and cid not in seen_ids:
                    result.append(by_id[cid])
                    seen_ids.add(cid)

    return result


def resolve_stages(
    stage_query: str,
    *,
    source: StageSource = DEFAULT_STAGE_SOURCE,
    expand_hard: bool = False,
    stage_table: dict[str, Any] | None = None,
    gamedata_dir: str | Path | None = None,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    prts_records: Sequence[StageRecord] | None = None,
    base_url: str = DEFAULT_PRTS_PLUS_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    http_client: Any | None = None,
) -> list[StageRecord]:
    """
    统一关卡名称解析入口。

    参数：
      - stage_query: 关卡代号、中文名、多词组合或 stage_id。
      - source: 数据源，可选 "local"（默认，本地 stage_table.json）或 "prts_plus"（MAA 作业站 /arknights/level）。
      - expand_hard: 是否自动展开对应突袭/险地关（#f# / #s / hardStagedId）。
    """
    if source not in VALID_STAGE_SOURCES:
        raise ValueError(
            f"不支持的数据源 source={source!r}，可选: {VALID_STAGE_SOURCES}"
        )

    if source == "local":
        records: Sequence[StageRecord] = load_local_stages(
            stage_table=stage_table,
            gamedata_dir=gamedata_dir,
            config_path=config_path,
        )
    else:
        records = (
            prts_records
            if prts_records is not None
            else load_prts_plus_stages(
                base_url=base_url,
                timeout=timeout,
                http_client=http_client,
            )
        )

    return match_stages(records, stage_query, expand_hard=expand_hard)
