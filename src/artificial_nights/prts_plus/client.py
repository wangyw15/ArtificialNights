#!/usr/bin/env python3
"""
MAA 作业站（prts.maa.plus）自动检索与作业获取模块：
  1. 从 MAA 作业站 /arknights/level 拉取关卡列表并复用 data.stage_resolver.match_stages
     将关卡代号（如 6-5、GT-3、MT-9、15-17）、关卡中文名（如 灰石剧场、解决谁？、意外之旅）或标准 stage_id（如 main_06-05、a001_03）
     解析为规范关卡信息（默认使用 prts_plus 线上数据源，亦可通过 stage_source="local" / --stage-source local 切换为本地 stage_table.json）；
  2. 调用 /copilot/query 按热度/浏览量/最新排序检索对应关卡的 MAA 作业列表，支持干员包含/排除、
     关键词过滤、难度筛选、个人干员箱（user/Arknights_OperBox_Export.json）匹配及防误匹配校验；
  3. 调用 /copilot/get/{id} 拉取包含完整 actions 动作轴的标准 MAA 作业 JSON，并支持直接落盘。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx2

if not __package__:
    _src_dir = str(Path(__file__).resolve().parents[2])
    if _src_dir not in sys.path:
        sys.path.insert(0, _src_dir)

try:
    from artificial_nights.data import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        StageRecord,
        StageSource,
        match_stages,
        resolve_stages,
        stage_subdir,
    )
    from artificial_nights.paths import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
    )
except ImportError:
    from data import (
        VALID_STAGE_SOURCES,
        StageNotFoundError,
        StageRecord,
        StageSource,
        match_stages,
        resolve_stages,
        stage_subdir,
    )
    from paths import (
        DEFAULT_BOX_PATH,
        DEFAULT_CONFIG_PATH,
    )

if __package__:
    from .common import (
        DEFAULT_BASE_URL,
        DEFAULT_OUT_DIR,
        DEFAULT_STAGE_SOURCE,
        DEFAULT_TIMEOUT,
        VALID_ORDER_BY,
        PrtsPlusError,
        create_http_client,
        request_json,
    )
else:
    from artificial_nights.prts_plus.common import (
        DEFAULT_BASE_URL,
        DEFAULT_OUT_DIR,
        DEFAULT_STAGE_SOURCE,
        DEFAULT_TIMEOUT,
        VALID_ORDER_BY,
        PrtsPlusError,
        create_http_client,
        request_json,
    )

# 兼容导出别名
LevelInfo = StageRecord
match_levels = match_stages


@dataclass(slots=True)
class RequirementsCheck:
    """作业 opers/groups 中 requirements 字段相对个人干员箱的核验结果。"""

    unmet: list[str]
    unverified: list[str]
    has_mastery_or_module: bool

    @property
    def ok_verifiable(self) -> bool:
        return not self.unmet


def _check_single_oper_requirements(
    op: dict[str, Any],
    owned_box: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str], bool]:
    req = op.get("requirements")
    if not isinstance(req, dict) or not req:
        return [], [], False

    name = str(op.get("name") or "").strip()
    unmet: list[str] = []
    unverified: list[str] = []
    has_mm = False

    req_elite = int(req.get("elite") or 0)
    req_level = int(req.get("level") or 0)
    req_pot = int(req.get("potential") or 0)
    req_skill_lv = int(req.get("skill_level") or 0)
    req_module = int(req.get("module") or 0)
    req_module_lv = int(req.get("module_level") or 0)

    owned = owned_box.get(name)
    if owned is not None:
        u_elite = int(owned.get("elite") or 0)
        u_level = int(owned.get("level") or 0)
        u_pot = int(owned.get("potential") or 1)
        if req_elite > 0:
            if u_elite < req_elite:
                unmet.append(f"精{u_elite}<精{req_elite}")
            elif u_elite == req_elite and req_level > 0 and u_level < req_level:
                unmet.append(f"Lv{u_level}<Lv{req_level}")
        elif req_level > 0:
            if req_level > 80 and u_elite < 2:
                unmet.append(f"精{u_elite}<精2(需Lv{req_level})")
            elif u_level < req_level:
                unmet.append(f"Lv{u_level}<Lv{req_level}")
        if req_pot > 0 and u_pot < req_pot:
            unmet.append(f"潜{u_pot}<潜{req_pot}")

    if req_skill_lv > 0:
        if req_skill_lv >= 8:
            unverified.append(f"专{req_skill_lv - 7}(技能Lv{req_skill_lv})")
            has_mm = True
        else:
            unverified.append(f"技能Lv{req_skill_lv}")
    if req_module > 0 or req_module_lv > 0:
        mod_s = f"模组{req_module}" if req_module > 0 else "模组"
        if req_module_lv > 0:
            mod_s += f"Lv{req_module_lv}"
        unverified.append(mod_s)
        has_mm = True

    return unmet, unverified, has_mm


def check_opers_requirements(
    opers: Sequence[dict[str, Any]],
    groups: Sequence[dict[str, Any]],
    owned_box: dict[str, dict[str, Any]],
) -> RequirementsCheck:
    """核验作业 opers/groups 的 requirements（精英/等级/潜能直接比对干员箱，技能等级与模组标注待确认）。"""
    unmet_all: list[str] = []
    unverified_all: list[str] = []
    has_mm = False

    for op in opers:
        if not isinstance(op, dict):
            continue
        name = str(op.get("name") or "").strip()
        if not name:
            continue
        u_list, v_list, mm = _check_single_oper_requirements(op, owned_box)
        if u_list:
            unmet_all.append(f"{name}({'/'.join(u_list)})")
        if v_list:
            unverified_all.append(f"{name}({'/'.join(v_list)})")
        has_mm = has_mm or mm

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        grp_ops = [
            o for o in (grp.get("opers") or []) if isinstance(o, dict) and o.get("name")
        ]
        owned_candidates = [
            o for o in grp_ops if str(o.get("name") or "").strip() in owned_box
        ]
        if not owned_candidates:
            continue
        grp_name = str(
            grp.get("name") or "/".join(str(o.get("name")) for o in grp_ops[:3])
        ).strip()
        cand_results = [
            _check_single_oper_requirements(o, owned_box) for o in owned_candidates
        ]
        passing = [
            (o, v, mm) for o, (u, v, mm) in zip(owned_candidates, cand_results) if not u
        ]
        if not passing:
            details = [
                f"{o.get('name')}({'/'.join(u)})"
                for o, (u, _, _) in zip(owned_candidates, cand_results)
                if u
            ]
            unmet_all.append(f"[组:{grp_name}]({'; '.join(details[:3])})")
        else:
            if all(v for _, v, _ in passing):
                o0, v0, _ = passing[0]
                unverified_all.append(
                    f"[组:{grp_name}:{o0.get('name')}]({'/'.join(v0)})"
                )
            if all(mm for _, _, mm in passing):
                has_mm = True

    return RequirementsCheck(
        unmet=unmet_all,
        unverified=unverified_all,
        has_mastery_or_module=has_mm,
    )


@dataclass(slots=True)
class CopilotSummary:
    """MAA 作业站 /copilot/query 返回的单条作业概要（不含 actions）。"""

    id: int
    upload_time: str
    uploader: str
    views: int
    hot_score: float
    like: int
    dislike: int
    rating_level: int
    rating_ratio: float
    not_enough_rating: bool
    available: bool
    status: str
    stage_name: str
    title: str
    details: str
    difficulty: int | None
    minimum_required: str
    opers: list[dict[str, Any]]
    groups: list[dict[str, Any]]
    content: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CopilotSummary:
        content = _parse_content_json(data.get("content"))
        doc = content.get("doc") if isinstance(content.get("doc"), dict) else {}
        diff_raw = content.get("difficulty")
        difficulty = int(diff_raw) if isinstance(diff_raw, int) else None
        opers = content.get("opers") if isinstance(content.get("opers"), list) else []
        groups = (
            content.get("groups") if isinstance(content.get("groups"), list) else []
        )
        return cls(
            id=int(data["id"]),
            upload_time=str(data.get("upload_time") or ""),
            uploader=str(data.get("uploader") or ""),
            views=int(data.get("views") or 0),
            hot_score=float(data.get("hot_score") or 0.0),
            like=int(data.get("like") or 0),
            dislike=int(data.get("dislike") or 0),
            rating_level=int(data.get("rating_level") or 0),
            rating_ratio=float(data.get("rating_ratio") or 0.0),
            not_enough_rating=bool(data.get("not_enough_rating", False)),
            available=bool(data.get("available", True)),
            status=str(data.get("status") or ""),
            stage_name=str(content.get("stage_name") or "").strip(),
            title=str(doc.get("title") or "").strip(),
            details=str(doc.get("details") or "").strip(),
            difficulty=difficulty,
            minimum_required=str(content.get("minimum_required") or ""),
            opers=opers,
            groups=groups,
            content=content,
            raw=data,
        )

    @property
    def maa_code(self) -> str:
        return f"maa://{self.id}"

    @property
    def operator_names(self) -> list[str]:
        return [
            str(o.get("name"))
            for o in self.opers
            if isinstance(o, dict) and o.get("name")
        ]

    def missing_from_box(self, owned_names: set[str]) -> list[str]:
        """返回相对指定干员箱缺失的必需干员或无可用人选的编队组。"""
        missing: list[str] = []
        seen: set[str] = set()
        for op in self.opers:
            if not isinstance(op, dict):
                continue
            name = str(op.get("name") or "").strip()
            if name and name not in owned_names and name not in seen:
                missing.append(name)
                seen.add(name)
        for grp in self.groups:
            if not isinstance(grp, dict):
                continue
            grp_ops = [
                str(o.get("name") or "").strip()
                for o in (grp.get("opers") or [])
                if isinstance(o, dict) and o.get("name")
            ]
            if grp_ops and not any(name in owned_names for name in grp_ops):
                grp_name = str(grp.get("name") or "/".join(grp_ops[:3])).strip()
                label = f"[组:{grp_name}]"
                if label not in seen:
                    missing.append(label)
                    seen.add(label)
        return missing

    def check_requirements(
        self, owned_box: dict[str, dict[str, Any]]
    ) -> RequirementsCheck:
        """核验本作业 opers/groups 中的 requirements 与个人干员箱的匹配情况。"""
        return check_opers_requirements(self.opers, self.groups, owned_box)


@dataclass(slots=True)
class CopilotDetail:
    """MAA 作业站 /copilot/get/{id} 返回的完整作业（含完整 actions）。"""

    id: int
    upload_time: str
    uploader: str
    views: int
    hot_score: float
    like: int
    dislike: int
    rating_level: int
    rating_ratio: float
    available: bool
    status: str
    copilot: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CopilotDetail:
        copilot = _parse_content_json(data.get("content"))
        return cls(
            id=int(data["id"]),
            upload_time=str(data.get("upload_time") or ""),
            uploader=str(data.get("uploader") or ""),
            views=int(data.get("views") or 0),
            hot_score=float(data.get("hot_score") or 0.0),
            like=int(data.get("like") or 0),
            dislike=int(data.get("dislike") or 0),
            rating_level=int(data.get("rating_level") or 0),
            rating_ratio=float(data.get("rating_ratio") or 0.0),
            available=bool(data.get("available", True)),
            status=str(data.get("status") or ""),
            copilot=copilot,
            raw=data,
        )

    @property
    def maa_code(self) -> str:
        return f"maa://{self.id}"

    @property
    def stage_name(self) -> str:
        return str(self.copilot.get("stage_name") or "")

    @property
    def title(self) -> str:
        doc = self.copilot.get("doc")
        return str(doc.get("title") or "") if isinstance(doc, dict) else ""

    @property
    def details(self) -> str:
        doc = self.copilot.get("doc")
        return str(doc.get("details") or "") if isinstance(doc, dict) else ""

    @property
    def actions(self) -> list[dict[str, Any]]:
        acts = self.copilot.get("actions")
        return acts if isinstance(acts, list) else []

    @property
    def operator_names(self) -> list[str]:
        opers = self.copilot.get("opers")
        if not isinstance(opers, list):
            return []
        return [
            str(o.get("name")) for o in opers if isinstance(o, dict) and o.get("name")
        ]

    def check_requirements(
        self, owned_box: dict[str, dict[str, Any]]
    ) -> RequirementsCheck:
        """核验完整作业 opers/groups 中的 requirements 与个人干员箱的匹配情况。"""
        opers = (
            self.copilot.get("opers")
            if isinstance(self.copilot.get("opers"), list)
            else []
        )
        groups = (
            self.copilot.get("groups")
            if isinstance(self.copilot.get("groups"), list)
            else []
        )
        return check_opers_requirements(opers, groups, owned_box)


@dataclass(slots=True)
class QueryResult:
    """单次关卡作业查询结果。"""

    stage: StageRecord
    matched_stages: list[StageRecord]
    total: int
    page: int
    has_next: bool
    items: list[CopilotSummary]


def parse_prts_plus_stage(data: dict[str, Any]) -> StageRecord:
    """将 prts.maa.plus /arknights/level 返回的单条关卡 JSON 转换为统一的 StageRecord。"""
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
    return StageRecord(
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


def _parse_content_json(raw_content: Any) -> dict[str, Any]:
    if isinstance(raw_content, dict):
        return raw_content
    if isinstance(raw_content, str) and raw_content.strip():
        try:
            parsed = json.loads(raw_content)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError as ex:
            raise PrtsPlusError(f"作业 content JSON 解析失败: {ex}") from ex
    return {}


def load_owned_operator_box(
    box_path: str | Path = DEFAULT_BOX_PATH,
) -> dict[str, dict[str, Any]]:
    """读取 MAA 导出的个人干员箱（含 UTF-8 BOM），返回已拥有干员的完整条目映射（含 elite/level/potential）。"""
    path = Path(box_path)
    if not path.exists():
        raise FileNotFoundError(
            f"未找到个人干员箱导出文件: {path}（请从 MAA 导出至 user/Arknights_OperBox_Export.json）"
        )
    with path.open(encoding="utf-8-sig") as f:
        rows = json.load(f)
    return {
        str(item["name"]).strip(): item
        for item in rows
        if isinstance(item, dict) and item.get("own") and item.get("name")
    }


def load_owned_operators(box_path: str | Path = DEFAULT_BOX_PATH) -> set[str]:
    """读取 MAA 导出的个人干员箱（含 UTF-8 BOM），返回已拥有干员名称集合。"""
    return set(load_owned_operator_box(box_path).keys())


def _copilot_matches_level(summary: CopilotSummary, level: StageRecord) -> bool:
    """校验作业的 stage_name 是否属于目标关卡，防止 prts.maa.plus 静默回退返回全站作业。"""
    sn = summary.stage_name.strip().lower()
    if not sn:
        return False
    target_sid = level.stage_id.lower()
    target_base = level.base_stage_id.lower()
    item_base = sn.split("#", 1)[0]
    if sn == target_sid or item_base == target_base:
        return True
    clean_code = level.clean_code.lower()
    if clean_code and sn == clean_code:
        return True
    return False


def _difficulty_matches(item_diff: int | None, target_diff: int | None) -> bool:
    if target_diff is None:
        return True
    if item_diff is None:
        return True
    if target_diff == 3:
        return item_diff == 3
    if target_diff == 1:
        return item_diff in (1, 3)
    if target_diff == 2:
        return item_diff in (2, 3)
    return item_diff == target_diff


def _build_operator_param(
    include_operators: Sequence[str] | None,
    exclude_operators: Sequence[str] | None,
) -> str | None:
    parts: list[str] = []
    for op in include_operators or ():
        name = op.strip()
        if name:
            parts.append(name.lstrip("~"))
    for op in exclude_operators or ():
        name = op.strip().lstrip("~")
        if name:
            parts.append(f"~{name}")
    return ",".join(parts) if parts else None


class PrtsPlusClient:
    """MAA 作业站（https://prts.maa.plus）客户端。"""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        client: httpx2.Client | None = None,
        stage_source: StageSource = DEFAULT_STAGE_SOURCE,
        gamedata_dir: str | Path | None = None,
        config_path: str | Path = DEFAULT_CONFIG_PATH,
    ) -> None:
        if stage_source not in VALID_STAGE_SOURCES:
            raise ValueError(
                f"不支持的数据源 stage_source={stage_source!r}，可选: {VALID_STAGE_SOURCES}"
            )
        self.base_url = base_url.rstrip("/")
        self.stage_source: StageSource = stage_source
        self._gamedata_dir = gamedata_dir
        self._config_path = config_path
        self._owns_client = client is None
        self._client = client or create_http_client(
            base_url=self.base_url,
            timeout=timeout,
        )
        self._levels_cache: list[StageRecord] | None = None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> PrtsPlusClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _get_json(
        self, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return request_json(
            self._client,
            path,
            base_url=self.base_url,
            params=params,
        )

    def load_stages(self, *, force_refresh: bool = False) -> list[StageRecord]:
        """从 MAA 作业站（/arknights/level）加载并缓存全量关卡元数据。"""
        if self._levels_cache is not None and not force_refresh:
            return self._levels_cache
        payload = self._get_json("/arknights/level")
        raw_levels = payload.get("data")
        if not isinstance(raw_levels, list):
            raise PrtsPlusError("/arknights/level 返回数据缺少关卡列表")
        self._levels_cache = [
            parse_prts_plus_stage(item) for item in raw_levels if isinstance(item, dict)
        ]
        return self._levels_cache

    def resolve_stage(
        self,
        stage_query: str,
        *,
        source: StageSource | None = None,
        expand_hard: bool = False,
    ) -> list[StageRecord]:
        """将关卡代号、中文名或 stage_id 解析为按相关度排序的 StageRecord 列表（默认使用 prts_plus 数据源）。"""
        effective_source = source or self.stage_source
        if effective_source == "prts_plus":
            return match_stages(
                self.load_stages(),
                stage_query,
                expand_hard=expand_hard,
            )
        return resolve_stages(
            stage_query,
            source="local",
            expand_hard=expand_hard,
            gamedata_dir=self._gamedata_dir,
            config_path=self._config_path,
        )

    def _query_raw(
        self,
        *,
        level_keyword: str,
        page: int = 1,
        limit: int = 10,
        order_by: str = "hot",
        desc: bool = True,
        operator_param: str | None = None,
        document: str | None = None,
    ) -> dict[str, Any]:
        if order_by not in VALID_ORDER_BY:
            raise ValueError(f"不支持的 order_by={order_by!r}，可选: {VALID_ORDER_BY}")
        params: dict[str, Any] = {
            "page": max(1, int(page)),
            "limit": max(1, int(limit)),
            "levelKeyword": level_keyword,
            "desc": "true" if desc else "false",
            "orderBy": order_by,
        }
        if operator_param:
            params["operator"] = operator_param
        if document and document.strip():
            params["document"] = document.strip()
        payload = self._get_json("/copilot/query", params=params)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PrtsPlusError("/copilot/query 返回格式异常: 缺少 data 对象")
        return data

    def query_copilots(
        self,
        stage_query: str,
        *,
        page: int = 1,
        limit: int = 10,
        order_by: str = "hot",
        desc: bool = True,
        include_operators: Sequence[str] | None = None,
        exclude_operators: Sequence[str] | None = None,
        document: str | None = None,
        difficulty: int | None = None,
        stage_id: str | None = None,
        stage_source: StageSource | None = None,
    ) -> QueryResult:
        """按关卡名称/代号查询 MAA 作业站作业列表（概要信息）。"""
        if stage_id:
            try:
                matches = self.resolve_stage(stage_id, source=stage_source)
                matches = [
                    lv
                    for lv in matches
                    if lv.stage_id.lower() == stage_id.strip().lower()
                ]
            except StageNotFoundError, FileNotFoundError:
                matches = []
            level = (
                matches[0]
                if matches
                else StageRecord(
                    stage_id=stage_id.strip(),
                    level_id="",
                    code=stage_query.strip(),
                    name="",
                )
            )
            matched_stages = matches or [level]
        else:
            matched_stages = self.resolve_stage(stage_query, source=stage_source)
            level = matched_stages[0]

        op_param = _build_operator_param(include_operators, exclude_operators)

        # 构造待尝试的 levelKeyword：优先规范 stage_id；若含 # 后缀且无结果/被忽略，回退至基础 stage_id
        candidate_keywords = [level.stage_id]
        if level.base_stage_id != level.stage_id:
            candidate_keywords.append(level.base_stage_id)

        selected_data: dict[str, Any] | None = None
        verified_items: list[CopilotSummary] = []
        for kw in candidate_keywords:
            data = self._query_raw(
                level_keyword=kw,
                page=page,
                limit=limit,
                order_by=order_by,
                desc=desc,
                operator_param=op_param,
                document=document,
            )
            raw_items = data.get("data") or []
            parsed = [
                CopilotSummary.from_api(it)
                for it in raw_items
                if isinstance(it, dict) and it.get("id") is not None
            ]
            # 过滤校验：防止服务端未识别 levelKeyword 时静默返回全站 4w+ 作业
            matched = [it for it in parsed if _copilot_matches_level(it, level)]
            if parsed and not matched:
                # 服务端返回了结果但全部不属于目标关卡，视为该 keyword 未被服务端索引
                continue
            selected_data = data
            verified_items = [
                it for it in matched if _difficulty_matches(it.difficulty, difficulty)
            ]
            if verified_items or kw == candidate_keywords[-1]:
                break

        if selected_data is None:
            return QueryResult(
                stage=level,
                matched_stages=matched_stages,
                total=0,
                page=page,
                has_next=False,
                items=[],
            )

        return QueryResult(
            stage=level,
            matched_stages=matched_stages,
            total=int(selected_data.get("total") or 0),
            page=int(selected_data.get("page") or page),
            has_next=bool(selected_data.get("has_next", False)),
            items=verified_items,
        )

    def get_copilot(self, copilot_id: int) -> CopilotDetail:
        """根据作业 ID 从 /copilot/get/{id} 获取完整 MAA 作业 JSON（含 actions）。"""
        payload = self._get_json(f"/copilot/get/{int(copilot_id)}")
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("content"):
            raise PrtsPlusError(f"未找到作业 ID={copilot_id} 或作业内容为空")
        return CopilotDetail.from_api(data)

    def find_copilots(
        self,
        stage_query: str,
        *,
        limit: int = 10,
        order_by: str = "hot",
        desc: bool = True,
        include_operators: Sequence[str] | None = None,
        exclude_operators: Sequence[str] | None = None,
        document: str | None = None,
        difficulty: int | None = None,
        stage_id: str | None = None,
        stage_source: StageSource | None = None,
        owned_only: bool = False,
        max_missing: int = 0,
        strict_requirements: bool = False,
        no_mastery: bool = False,
        box_path: str | Path = DEFAULT_BOX_PATH,
        max_pages: int = 5,
    ) -> QueryResult:
        """多页自动翻页筛选作业概要列表（适用于 --owned-only / --difficulty / --strict-req / --no-mastery 过滤场景）。"""
        owned_box = (
            load_owned_operator_box(box_path)
            if (owned_only or strict_requirements)
            else None
        )
        owned_names = set(owned_box.keys()) if owned_box is not None else None
        need_wide = (
            owned_only or strict_requirements or no_mastery or (difficulty is not None)
        )
        page_size = max(10, limit * 2) if need_wide else max(1, limit)

        chosen: list[CopilotSummary] = []
        seen_ids: set[int] = set()
        first_res: QueryResult | None = None
        last_has_next = False

        for page in range(1, max(1, max_pages) + 1):
            res = self.query_copilots(
                stage_query,
                page=page,
                limit=page_size,
                order_by=order_by,
                desc=desc,
                include_operators=include_operators,
                exclude_operators=exclude_operators,
                document=document,
                difficulty=difficulty,
                stage_id=stage_id,
                stage_source=stage_source,
            )
            if first_res is None:
                first_res = res
            last_has_next = res.has_next
            for item in res.items:
                if item.id in seen_ids or not item.available:
                    continue
                if (
                    owned_names is not None
                    and len(item.missing_from_box(owned_names)) > max_missing
                ):
                    continue
                if strict_requirements or no_mastery:
                    req_chk = item.check_requirements(owned_box or {})
                    if strict_requirements and req_chk.unmet:
                        continue
                    if no_mastery and req_chk.has_mastery_or_module:
                        continue
                seen_ids.add(item.id)
                chosen.append(item)
                if len(chosen) >= limit:
                    break
            if len(chosen) >= limit or not res.has_next:
                break

        assert first_res is not None
        return QueryResult(
            stage=first_res.stage,
            matched_stages=first_res.matched_stages,
            total=first_res.total,
            page=1,
            has_next=last_has_next,
            items=chosen[:limit],
        )

    def fetch_homeworks(
        self,
        stage_query: str,
        *,
        limit: int = 1,
        order_by: str = "hot",
        desc: bool = True,
        include_operators: Sequence[str] | None = None,
        exclude_operators: Sequence[str] | None = None,
        document: str | None = None,
        difficulty: int | None = None,
        stage_id: str | None = None,
        stage_source: StageSource | None = None,
        owned_only: bool = False,
        max_missing: int = 0,
        strict_requirements: bool = False,
        no_mastery: bool = False,
        box_path: str | Path = DEFAULT_BOX_PATH,
        max_pages: int = 5,
    ) -> tuple[StageRecord, list[CopilotDetail]]:
        """
        根据关卡名称自动检索并下载完整 MAA 作业列表（含 actions，并完整保留原始 requirements 字段）。
        开启 owned_only=True 时自动读取个人干员箱过滤出可抄作业（可通过 max_missing=1 允许借 1 名助战）。
        """
        res = self.find_copilots(
            stage_query,
            limit=limit,
            order_by=order_by,
            desc=desc,
            include_operators=include_operators,
            exclude_operators=exclude_operators,
            document=document,
            difficulty=difficulty,
            stage_id=stage_id,
            stage_source=stage_source,
            owned_only=owned_only,
            max_missing=max_missing,
            strict_requirements=strict_requirements,
            no_mastery=no_mastery,
            box_path=box_path,
            max_pages=max_pages,
        )
        details = [self.get_copilot(item.id) for item in res.items]
        return res.stage, details


def save_homework(detail: CopilotDetail, output_path: str | Path) -> Path:
    """将完整 MAA 作业 JSON 保存为标准无注释 UTF-8 JSON 文件。"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(detail.copilot, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def _safe_filename_part(text: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\s]+', "_", (text or "").strip()).strip("_")
    return cleaned or "stage"


def load_stages(
    *,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    http_client: Any | None = None,
) -> list[StageRecord]:
    """便捷函数：从 MAA 作业站（/arknights/level）加载全部关卡元数据。"""
    with PrtsPlusClient(
        base_url=base_url,
        timeout=timeout,
        client=http_client,
    ) as client:
        return client.load_stages()


def resolve_prts_plus_stages(
    stage_query: str,
    *,
    expand_hard: bool = False,
    prts_records: Sequence[StageRecord] | None = None,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = DEFAULT_TIMEOUT,
    http_client: Any | None = None,
) -> list[StageRecord]:
    """便捷函数：使用 MAA 作业站（prts.maa.plus /arknights/level）关卡数据源解析关卡名称/代号。"""
    records = (
        prts_records
        if prts_records is not None
        else load_stages(
            base_url=base_url,
            timeout=timeout,
            http_client=http_client,
        )
    )
    return match_stages(records, stage_query, expand_hard=expand_hard)


def search_copilots(
    stage_query: str,
    *,
    stage_source: StageSource = DEFAULT_STAGE_SOURCE,
    **kwargs: Any,
) -> QueryResult:
    """便捷函数：按关卡名称查询作业列表（默认使用 prts_plus 关卡数据源）。"""
    with PrtsPlusClient(stage_source=stage_source) as client:
        return client.query_copilots(stage_query, **kwargs)


def get_copilot(copilot_id: int) -> CopilotDetail:
    """便捷函数：按作业 ID 获取完整作业 JSON。"""
    with PrtsPlusClient() as client:
        return client.get_copilot(copilot_id)


def fetch_homeworks_by_stage(
    stage_query: str,
    *,
    stage_source: StageSource = DEFAULT_STAGE_SOURCE,
    **kwargs: Any,
) -> tuple[StageRecord, list[CopilotDetail]]:
    """便捷函数：按关卡名称自动检索并下载完整作业（默认使用 prts_plus 关卡数据源）。"""
    with PrtsPlusClient(stage_source=stage_source) as client:
        return client.fetch_homeworks(stage_query, **kwargs)


def _format_difficulty(diff: int | None) -> str:
    return {1: "普通", 2: "突袭", 3: "普通+突袭"}.get(diff or 0, "未标注")


def _print_summary_list(
    res: QueryResult,
    owned_box: dict[str, dict[str, Any]] | None = None,
) -> None:
    owned_names = set(owned_box.keys()) if owned_box is not None else None
    print(f"=== MAA 作业站检索结果: {res.stage.display_name} ===")
    if len(res.matched_stages) > 1:
        others = ", ".join(lv.display_name for lv in res.matched_stages[1:6])
        more = (
            f" ...（共 {len(res.matched_stages)} 个候选）"
            if len(res.matched_stages) > 6
            else ""
        )
        print(
            f"[提示] 同时匹配到其他候选关卡（可用 --stage-id 精确指定）: {others}{more}"
        )
    print(
        f"总计: {res.total} | 当前第 {res.page} 页，展示 {len(res.items)} 条 | has_next={res.has_next}"
    )
    if not res.items:
        print("（无符合条件的作业）")
        return

    for idx, it in enumerate(res.items, 1):
        ops_str = (
            "、".join(it.operator_names) if it.operator_names else "（无固定干员）"
        )
        grp_str = ""
        if it.groups:
            gnames = [
                str(g.get("name") or "未命名组")
                for g in it.groups
                if isinstance(g, dict)
            ]
            grp_str = f" | 干员组: {'、'.join(gnames)}"
        print(
            f"\n[{idx}] {it.maa_code} | {it.title or '(无标题)'}\n"
            f"    作者: {it.uploader} | 上传: {it.upload_time} | 难度: {_format_difficulty(it.difficulty)} | "
            f"热度: {it.hot_score:.2f} | 浏览: {it.views} | 赞/踩: {it.like}/{it.dislike} | 评分: {it.rating_level}/10\n"
            f"    干员: {ops_str}{grp_str}"
        )
        if owned_names is not None and owned_box is not None:
            missing = it.missing_from_box(owned_names)
            status = (
                "全员已拥有"
                if not missing
                else f"缺少 {len(missing)} 项: {'、'.join(missing)}"
            )
            print(f"    干员箱匹配: {status}")
            req_chk = it.check_requirements(owned_box)
            if req_chk.unmet or req_chk.unverified:
                parts: list[str] = []
                if req_chk.unmet:
                    parts.append(f"练度不达标: {'、'.join(req_chk.unmet)}")
                if req_chk.unverified:
                    parts.append(
                        f"含技能/模组要求(干员箱无法核验): {'、'.join(req_chk.unverified)}"
                    )
                print(f"    练度要求(requirements): {' | '.join(parts)}")
            else:
                print("    练度要求(requirements): 无额外门槛或已全部达标")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="根据关卡名称/代号自动在 MAA 作业站（prts.maa.plus）检索并下载 MAA 作业"
    )
    p.add_argument(
        "stage",
        nargs="?",
        help="关卡代号、中文名或 stage_id（如 6-5、GT-3、MT-9、15-17、灰石剧场、main_06-05）",
    )
    p.add_argument(
        "--id",
        type=int,
        dest="copilot_id",
        help="直接按作业 ID 拉取单个完整作业（跳过关卡检索）",
    )
    p.add_argument("--stage-id", help="直接指定规范 stage_id（跳过名称匹配）")
    p.add_argument(
        "--stage-source",
        choices=VALID_STAGE_SOURCES,
        default=DEFAULT_STAGE_SOURCE,
        help="关卡名称解析数据源：prts_plus（默认，MAA 作业站）或 local（本地 stage_table.json）",
    )
    p.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="个人配置文件路径（--stage-source local 时生效）",
    )
    p.add_argument(
        "--gamedata",
        default=None,
        help="覆盖本地 gamedata 根目录（--stage-source local 时生效）",
    )
    p.add_argument(
        "--list-stages", action="store_true", help="仅列出匹配到的关卡候选信息"
    )
    p.add_argument("--page", type=int, default=1, help="页码（默认 1）")
    p.add_argument(
        "--limit", type=int, default=10, help="返回/展示的作业数量上限（默认 10）"
    )
    p.add_argument(
        "--order-by",
        choices=VALID_ORDER_BY,
        default="hot",
        help="排序方式：hot（热度，默认）/ views（浏览量）/ id（最新）",
    )
    p.add_argument("--asc", action="store_true", help="升序排列（默认降序）")
    p.add_argument(
        "--include-op",
        action="append",
        default=[],
        help="必须包含的干员名（可重复指定）",
    )
    p.add_argument(
        "--exclude-op", action="append", default=[], help="排除的干员名（可重复指定）"
    )
    p.add_argument("--doc", help="按标题/描述关键词过滤（如 单核、挂机）")
    p.add_argument(
        "--difficulty",
        type=int,
        choices=(1, 2, 3),
        help="按难度过滤：1=普通, 2=突袭, 3=普通+突袭",
    )
    p.add_argument(
        "--owned-only",
        action="store_true",
        help="仅保留个人干员箱（user/Arknights_OperBox_Export.json）已拥有的作业",
    )
    p.add_argument(
        "--max-missing",
        type=int,
        default=0,
        help="配合 --owned-only 使用，允许缺失的干员数量（如设为 1 表示允许借 1 个助战，默认 0）",
    )
    p.add_argument(
        "--strict-req",
        action="store_true",
        help="过滤掉 requirements 中精英/等级/潜能明确高于个人干员箱的作业",
    )
    p.add_argument(
        "--no-mastery",
        action="store_true",
        help="过滤掉 requirements 中包含专精（skill_level>=8）或模组要求的作业",
    )
    p.add_argument(
        "--box-file",
        default=str(DEFAULT_BOX_PATH),
        help="个人干员箱 JSON 路径（默认 user/Arknights_OperBox_Export.json）",
    )
    p.add_argument(
        "--download",
        type=int,
        nargs="?",
        const=1,
        default=0,
        metavar="N",
        help="拉取前 N 条完整作业 JSON 并落盘（不填数量默认下载第 1 条）",
    )
    p.add_argument("--out", help="单作业输出文件路径（下载 1 条或使用 --id 时生效）")
    p.add_argument(
        "--out-dir",
        default=None,
        help="批量下载输出目录（默认自动归类至 temp/homework/<关卡名称>/prts_plus）",
    )
    p.add_argument(
        "--json", action="store_true", dest="as_json", help="以 JSON 格式输出结果"
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.copilot_id is None and not args.stage and not args.stage_id:
        parser.print_help()
        return 1

    try:
        with PrtsPlusClient(
            stage_source=args.stage_source,
            gamedata_dir=args.gamedata,
            config_path=args.config,
        ) as client:
            if args.copilot_id is not None:
                detail = client.get_copilot(args.copilot_id)
                if args.out:
                    saved = save_homework(detail, args.out)
                    print(
                        f"[saved] {detail.maa_code} ({detail.stage_name}) -> {saved} ({len(detail.actions)} actions)"
                    )
                elif args.as_json:
                    print(json.dumps(detail.copilot, ensure_ascii=False, indent=2))
                else:
                    out_dir = (
                        Path(args.out_dir)
                        if args.out_dir
                        else (
                            stage_subdir(detail.stage_name, "prts_plus")
                            if detail.stage_name
                            else DEFAULT_OUT_DIR
                        )
                    )
                    out_name = (
                        f"{_safe_filename_part(detail.stage_name)}_{detail.id}.json"
                    )
                    saved = save_homework(detail, out_dir / out_name)
                    print(
                        f"[saved] {detail.maa_code} | {detail.title or detail.stage_name} | "
                        f"作者: {detail.uploader} | 干员: {'、'.join(detail.operator_names)} | "
                        f"actions={len(detail.actions)} -> {saved}"
                    )
                return 0

            stage_query = args.stage or args.stage_id or ""

            if args.list_stages:
                levels = client.resolve_stage(stage_query)
                if args.as_json:
                    print(
                        json.dumps(
                            [
                                {
                                    "stage_id": lv.stage_id,
                                    "level_id": lv.level_id,
                                    "cat_one": lv.cat_one,
                                    "cat_two": lv.cat_two,
                                    "cat_three": lv.cat_three,
                                    "name": lv.name,
                                }
                                for lv in levels
                            ],
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                else:
                    print(
                        f"=== 匹配到 {len(levels)} 个关卡: {stage_query} (source={args.stage_source}) ==="
                    )
                    for lv in levels:
                        print(
                            f"  {lv.stage_id:24s} | {lv.cat_one} / {lv.cat_two} / {lv.cat_three} / {lv.name}"
                        )
                return 0

            owned_box: dict[str, dict[str, Any]] | None = None
            if args.owned_only or args.strict_req:
                owned_box = load_owned_operator_box(args.box_file)
            elif Path(args.box_file).exists():
                owned_box = load_owned_operator_box(args.box_file)
            owned_names = set(owned_box.keys()) if owned_box is not None else None

            if args.download > 0:
                level, details = client.fetch_homeworks(
                    stage_query,
                    limit=args.download,
                    order_by=args.order_by,
                    desc=not args.asc,
                    include_operators=args.include_op,
                    exclude_operators=args.exclude_op,
                    document=args.doc,
                    difficulty=args.difficulty,
                    stage_id=args.stage_id,
                    owned_only=args.owned_only,
                    max_missing=args.max_missing,
                    strict_requirements=args.strict_req,
                    no_mastery=args.no_mastery,
                    box_path=args.box_file,
                )
                if not details:
                    print(
                        f"[prts_plus] 未找到符合条件的作业: {level.display_name}",
                        file=sys.stderr,
                    )
                    return 2

                saved_paths: list[str] = []
                default_stage_out = stage_subdir(
                    level.clean_code or level.name or level.stage_id, "prts_plus"
                )
                for idx, detail in enumerate(details):
                    if args.out and len(details) == 1:
                        target = Path(args.out)
                    else:
                        code_part = _safe_filename_part(
                            level.clean_code or level.stage_id
                        )
                        out_dir = (
                            Path(args.out_dir) if args.out_dir else default_stage_out
                        )
                        target = out_dir / f"{code_part}_{detail.id}.json"
                    saved = save_homework(detail, target)
                    saved_paths.append(str(saved))
                    if not args.as_json:
                        print(
                            f"[{idx + 1}] {detail.maa_code} | {detail.title or level.display_name}\n"
                            f"    作者: {detail.uploader} | 干员: {'、'.join(detail.operator_names) or '（见分组）'} | "
                            f"actions={len(detail.actions)}\n"
                            f"    已保存: {saved}（已完整保留原始 requirements 字段）"
                        )
                        if owned_box is not None:
                            req_chk = detail.check_requirements(owned_box)
                            if req_chk.unmet or req_chk.unverified:
                                parts: list[str] = []
                                if req_chk.unmet:
                                    parts.append(
                                        f"练度不达标: {'、'.join(req_chk.unmet)}"
                                    )
                                if req_chk.unverified:
                                    parts.append(
                                        f"含技能/模组要求(干员箱无法核验): {'、'.join(req_chk.unverified)}"
                                    )
                                print(
                                    f"    [提示] requirements 核验: {' | '.join(parts)}"
                                )
                if args.as_json:
                    print(
                        json.dumps(
                            {
                                "stage": {
                                    "stage_id": level.stage_id,
                                    "code": level.cat_three,
                                    "name": level.name,
                                },
                                "downloaded": [
                                    {
                                        "id": d.id,
                                        "maa_code": d.maa_code,
                                        "title": d.title,
                                        "uploader": d.uploader,
                                        "actions_count": len(d.actions),
                                        "path": p,
                                        "requirements_unmet": d.check_requirements(
                                            owned_box
                                        ).unmet
                                        if owned_box is not None
                                        else None,
                                        "requirements_unverified": d.check_requirements(
                                            owned_box
                                        ).unverified
                                        if owned_box is not None
                                        else None,
                                    }
                                    for d, p in zip(details, saved_paths)
                                ],
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                return 0

            if (
                args.owned_only
                or args.difficulty is not None
                or args.strict_req
                or args.no_mastery
            ):
                res = client.find_copilots(
                    stage_query,
                    limit=args.limit,
                    order_by=args.order_by,
                    desc=not args.asc,
                    include_operators=args.include_op,
                    exclude_operators=args.exclude_op,
                    document=args.doc,
                    difficulty=args.difficulty,
                    stage_id=args.stage_id,
                    owned_only=args.owned_only,
                    max_missing=args.max_missing,
                    strict_requirements=args.strict_req,
                    no_mastery=args.no_mastery,
                    box_path=args.box_file,
                )
            else:
                res = client.query_copilots(
                    stage_query,
                    page=args.page,
                    limit=args.limit,
                    order_by=args.order_by,
                    desc=not args.asc,
                    include_operators=args.include_op,
                    exclude_operators=args.exclude_op,
                    document=args.doc,
                    difficulty=args.difficulty,
                    stage_id=args.stage_id,
                )

            if args.as_json:
                print(
                    json.dumps(
                        {
                            "stage": {
                                "stage_id": res.stage.stage_id,
                                "code": res.stage.cat_three,
                                "name": res.stage.name,
                                "cat_two": res.stage.cat_two,
                            },
                            "total": res.total,
                            "page": res.page,
                            "has_next": res.has_next,
                            "items": [
                                {
                                    "id": it.id,
                                    "maa_code": it.maa_code,
                                    "title": it.title,
                                    "uploader": it.uploader,
                                    "upload_time": it.upload_time,
                                    "stage_name": it.stage_name,
                                    "difficulty": it.difficulty,
                                    "hot_score": it.hot_score,
                                    "views": it.views,
                                    "like": it.like,
                                    "dislike": it.dislike,
                                    "rating_level": it.rating_level,
                                    "opers": it.operator_names,
                                    "missing": it.missing_from_box(owned_names)
                                    if owned_names is not None
                                    else None,
                                    "requirements_unmet": it.check_requirements(
                                        owned_box
                                    ).unmet
                                    if owned_box is not None
                                    else None,
                                    "requirements_unverified": it.check_requirements(
                                        owned_box
                                    ).unverified
                                    if owned_box is not None
                                    else None,
                                }
                                for it in res.items
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                _print_summary_list(res, owned_box=owned_box)
            return 0
    except (PrtsPlusError, StageNotFoundError, FileNotFoundError, ValueError) as ex:
        print(f"[prts_plus] 错误: {ex}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
