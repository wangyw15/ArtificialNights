#!/usr/bin/env python3
"""
Step 3 通用离散时间战斗仿真引擎与严格 MAA SkillDaemon 执行器（可复用核心库）

设计目标：
- 从 user/owned_operators_full.json + temp/homework/<关卡名称>/{level.json,enemies.json,meta.json} 直接加载真实数据。
- 所有干员统一经由数据驱动引擎（talent.parse_talent_profile / skill.parse_skill_profile）直接消费
  游戏解包数据（stats、subProfessionId、factions、talents[].blackboard、skills[].blackboard_*、
  rangeGrids、gamedata_const 等），不依赖全局互斥的硬编码干员名单，更换任意干员箱均不会丢失数据。
- 仅对极少数包含 Unity Prefab 专属状态机的干员通过 OperatorHook（以 canonical charId 注册）提供
  最小增量行为覆写；其余干员及未覆写技能自动走通用数据驱动引擎。
- 直接解析标准 MAA 作业 JSON，严格模拟 SkillDaemon 盲开（skill_usage=1 满费即开 + click_delay）
  以及操作延迟（action_lag）与寻路平局分歧（prefer_right）。
- 支持 Sniping/AddBullet 狙击装弹（含延迟锁定期与周期性装填尝试）、按 name/location 撤退、疗愈师技能期治疗、
  “冰淇淋机”回技力/夺取爆发、入梦砖与圣徒像扮演者唤醒（回费/部署上限成长）、干员自带召唤物 token 部署与自动刷新、
  隐匿/反隐与 hiddenGroup 难度过滤、ReduceCost 费用上限光环、敌方屏障（barrier_hp）等，均从原始技能与装置数据解析。
- 支持 enemy_modifier 回调、stat_overrides、tick_hook 与 OperatorHook.register 扩展。
"""

import copy
import json
import math
import os
from collections import deque
from pathlib import Path

try:
    from artificial_nights.data import (
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        load_stage_meta,
        parse_forbidden_tiles,
        resolve_stage_token_cards,
        resolve_stage_token_insts,
        rotate_range_grids,
        rune_matches_difficulty,
    )
    from artificial_nights.user import (
        DEFAULT_OPS_FULL_PATH,
        load_ops_db_with_const,
        load_ops_full_data,
    )
    from artificial_nights.user import (
        load_ops_db as load_ops_db,
    )
except ImportError:
    from data import (
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        load_stage_meta,
        parse_forbidden_tiles,
        resolve_stage_token_cards,
        resolve_stage_token_insts,
        rotate_range_grids,
        rune_matches_difficulty,
    )

    from user import (
        DEFAULT_OPS_FULL_PATH,
        load_ops_db_with_const,
        load_ops_full_data,
    )
    from user import (
        load_ops_db as load_ops_db,
    )

from .damage import (
    arts_damage,
    effective_enemy_resistance,
    physical_damage,
)
from .faction import (
    _LEGACY_RHODES_ISLAND_OPS,
    is_rhodes_island,
)
from .faction import (
    is_laterano as is_laterano,
)
from .hook import OperatorHook
from .profession import LEGACY_ARTS_SUBPROFS
from .skill import parse_skill_profile
from .talent import (
    op_has_talent_key,
    op_talent_bb,
    parse_talent_profile,
)
from .util import (
    bb_lookup,
    extend_range_grids,
)

DEFAULT_OPS_DB = DEFAULT_OPS_FULL_PATH

# 兼容旧版 v1 干员缓存的兜底导出符号
RHODES_ISLAND_OPS = _LEGACY_RHODES_ISLAND_OPS
_LEGACY_ARTS_SUBPROFS = LEGACY_ARTS_SUBPROFS

_is_rhodes_island = is_rhodes_island
_bb_lookup = bb_lookup
_op_talent_bb = op_talent_bb
_op_has_talent_key = op_has_talent_key


class _EnemyDict(dict):
    """敌方单位字典：hp 下降时优先用敌方屏障 barrier_hp 吸收（近似覆盖物理/法术伤害）。"""

    def __setitem__(self, key, value):
        if key == "hp" and isinstance(value, (int, float)):
            bar = dict.get(self, "barrier_hp", 0.0)
            if bar > 0.0:
                old = dict.get(self, "hp", value)
                lost = old - value
                if lost > 0.0:
                    absorbed = min(bar, lost)
                    dict.__setitem__(self, "barrier_hp", bar - absorbed)
                    value = value + absorbed
        super().__setitem__(key, value)


def _op_targetable(e):
    """干员主动索敌可选中判定（隐匿单位未被阻挡且未被反隐时不可被选中）。"""
    return not (
        e.get("invisible")
        and e.get("blocked_by") is None
        and not e.get("_revealed_now")
    )


def _target_sort_key(e):
    return (-float(e.get("taunt_level", 0.0) or 0.0), e["rem_dist"])


def _sk_bb_number(enemy_info, prefab, key, default):
    for sk in enemy_info.get("skills") or []:
        if sk.get("prefabKey") == prefab:
            for bb in sk.get("blackboard") or []:
                if bb.get("key") == key and bb.get("value") is not None:
                    return float(bb["value"])
    return default


def _interp_kf(kfs, level, field):
    if not kfs:
        return 0.0
    lo, hi = kfs[0], kfs[-1]
    for kf in kfs:
        if int(kf.get("level", 1)) <= level:
            lo = kf
        if int(kf.get("level", 1)) >= level:
            hi = kf
            break
    l0, l1 = int(lo.get("level", 1)), int(hi.get("level", 1))
    v0 = float((lo.get("data") or {}).get(field, 0.0) or 0.0)
    v1 = float((hi.get("data") or {}).get(field, v0) or v0)
    t = 0.0 if l1 <= l0 else max(0.0, min(1.0, (level - l0) / (l1 - l0)))
    return v0 + (v1 - v0) * t


_SUMMON_TOK_CACHE = {"mtime": None, "data": {}}


def _get_summon_tokens_cached():
    """从 user/owned_operators_full.json 的 tokens 解析战术家等干员自带召唤物（可部署于 Deploy）。"""
    path = Path(DEFAULT_OPS_FULL_PATH)
    mtime = path.stat().st_mtime if path.exists() else None
    if _SUMMON_TOK_CACHE["mtime"] == mtime:
        return _SUMMON_TOK_CACHE["data"]
    out = {}
    if path.exists():
        data = load_ops_full_data(path)
        ops_by_id = {
            op["id"]: op
            for op in (data.get("operators") or [])
            if isinstance(op, dict) and op.get("id")
        }
        for tk_id, tinfo in (data.get("tokens") or {}).items():
            if not isinstance(tinfo, dict):
                continue
            tname = tinfo.get("name")
            phases = tinfo.get("phases") or []
            if not tname or not phases:
                continue
            owner_id = tinfo.get("owner_id")
            if not owner_id:
                for oid, op in ops_by_id.items():
                    if tk_id in (op.get("displayTokenDict") or {}):
                        owner_id = oid
                        break
            owner = ops_by_id.get(owner_id) or {}
            elite = min(int(owner.get("elite", 0) or 0), len(phases) - 1)
            level = int(owner.get("level", 1) or 1)
            kfs = phases[elite].get("kfs") or []
            if not kfs:
                continue
            hp = _interp_kf(kfs, level, "maxHp")
            df = _interp_kf(kfs, level, "def")
            atk = _interp_kf(kfs, level, "atk")
            blk = int(round(_interp_kf(kfs, level, "blockCnt")))
            cost = _interp_kf(kfs, level, "cost")
            res = _interp_kf(kfs, level, "magicResistance")
            bat = _interp_kf(kfs, level, "baseAttackTime") or 1.0
            pos_req = tinfo.get("build_position")
            if pos_req not in ("MELEE", "RANGED"):
                pos_req = (
                    "MELEE" if (blk > 0 or tinfo.get("position") == "ALL") else "MELEE"
                )
            rg = phases[elite].get("rangeGrids") or [[0, 0]]
            auto_rev = float(tinfo.get("auto_revive_time") or 0.0)
            out[tname] = {
                "id": tk_id,
                "key": tk_id,
                "name": tname,
                "profession": "TOKEN",
                "subProfessionId": "notchar2",
                "position": pos_req,
                "elite": elite,
                "level": level,
                "potential": 1,
                "instant_consume": False,
                "is_summon_token": True,
                "owner_char_id": owner_id,
                "auto_revive_time": auto_rev,
                "stats": {
                    "maxHp": hp or 100.0,
                    "atk": atk,
                    "def": df,
                    "magicResistance": res,
                    "cost": max(0.0, cost),
                    "blockCnt": max(0, blk),
                    "baseAttackTime": bat,
                    "attackSpeed": 100.0,
                    "respawnTime": 70.0,
                },
                "rangeGrids": rg,
                "talents": [],
                "skills": [],
            }
    _SUMMON_TOK_CACHE["mtime"] = mtime
    _SUMMON_TOK_CACHE["data"] = out
    return out


class StageContext:
    """封装单关地图、地块、敌方数据与寻路几何，供仿真多次复用。"""

    def __init__(
        self, level_path, enemies_path=None, ops_db=None, stage_meta_path=None
    ):
        if os.path.isdir(level_path):
            assets = discover_stage_dir_assets(level_path)
            if not assets["normal_level"]:
                raise FileNotFoundError(f"未在目录 {level_path} 中找到 level.json")
            level_path = str(assets["normal_level"])
            if enemies_path is None and assets["enemies"]:
                enemies_path = str(assets["enemies"])
            if stage_meta_path is None and assets["stage_meta"]:
                stage_meta_path = str(assets["stage_meta"])

        if enemies_path is None:
            auto_e = discover_stage_enemies(level_path)
            if auto_e is None:
                raise FileNotFoundError(
                    f"未指定 enemies_path 且未能从 {level_path} 同目录自动发现 enemies.json"
                )
            enemies_path = str(auto_e)

        if stage_meta_path is None:
            auto_m = discover_stage_meta(level_path)
            if auto_m is not None:
                stage_meta_path = str(auto_m)

        self.level_path = str(level_path)
        self.enemies_path = str(enemies_path)
        self.stage_meta_path = str(stage_meta_path) if stage_meta_path else None
        self.stage_meta = load_stage_meta(stage_meta_path)

        with open(level_path, encoding="utf-8") as f:
            self.lv = json.load(f)
        with open(enemies_path, encoding="utf-8") as f:
            self.edb = json.load(f)
        if ops_db is not None:
            self.ops_db = ops_db
            self.game_const = {}
            if os.path.isfile(DEFAULT_OPS_DB):
                try:
                    _, self.game_const = load_ops_db_with_const(DEFAULT_OPS_DB)
                except Exception:
                    self.game_const = {}
        else:
            self.ops_db, self.game_const = load_ops_db_with_const(DEFAULT_OPS_DB)
        self.sub_prof_dmg_types = (
            self.game_const.get("subProfessionDamageTypePairs") or {}
        )

        self.grid = self.lv["mapData"]["map"]
        self.tiles = self.lv["mapData"]["tiles"]
        self.rows = len(self.grid)
        self.cols = len(self.grid[0])
        opts = self.lv.get("options", {})
        self.move_mul = float(opts.get("moveMultiplier", 0.5))
        self.char_limit = int(opts.get("characterLimit", 8))
        self.init_cost = float(opts.get("initialCost", 10))
        self.cost_inc_time = float(opts.get("costIncreaseTime", 1.0))
        self.max_life = int(opts.get("maxLifePoint", 3))
        self.kill_to_add_cost = 0.0
        for gb in self.lv.get("globalBuffs") or []:
            if gb.get("prefabKey") == "kill_to_add_cost":
                for bb in gb.get("blackboard") or []:
                    if bb.get("key") == "cost" and bb.get("value") is not None:
                        self.kill_to_add_cost += float(bb["value"])
        self.walkable = {
            (x, y)
            for y in range(self.rows)
            for x in range(self.cols)
            if self.tiles[self.grid[y][x]].get("passableMask") == "ALL"
            and self.tiles[self.grid[y][x]].get("tileKey") != "tile_hole"
        }
        self.healing_tiles = {}
        self.infection_tiles = {}
        self.sleep_tiles = set()
        for y in range(self.rows):
            for x in range(self.cols):
                tinfo = self.tiles[self.grid[y][x]]
                tkey = tinfo.get("tileKey")
                if tkey in ("tile_sleep_road", "tile_sleep_wall"):
                    self.sleep_tiles.add((x, y))
                if tkey == "tile_healing":
                    ratio = 0.03
                    for bb in tinfo.get("blackboard") or []:
                        if bb.get("key") == "HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO":
                            ratio = float(bb.get("value", 0.03))
                    self.healing_tiles[(x, y)] = ratio
                elif tkey == "tile_infection":
                    inf = {
                        "atk": 0.5,
                        "attack_speed": 50.0,
                        "damage": 180.0,
                        "duration": 300.0,
                    }
                    for bb in tinfo.get("blackboard") or []:
                        k = bb.get("key")
                        if k in inf and bb.get("value") is not None:
                            inf[k] = float(bb["value"])
                    self.infection_tiles[(x, y)] = inf
        self.stage_tokens = resolve_stage_token_cards(self.lv, self.stage_meta)
        self.token_insts = resolve_stage_token_insts(self.lv, self.stage_meta)

    def parse_stage_runes(self, cm=False):
        """解析当前难度下生效的标准关卡 runes（不修改 self.lv）。"""
        info = {
            "max_life": self.max_life,
            "init_cost": self.init_cost,
            "cost_inc_time": self.cost_inc_time,
            "max_cost": 99.0,
            "forbidden_tiles": parse_forbidden_tiles([self.lv], self.rows, cm=cm),
            "char_skill_cd_scales": {},
            "enemy_replacements": {},
            "enemy_stat_runes": [],
            "enemy_talent_bb_muls": [],
            "enabled_hidden_groups": set(),
            "invisible_enemies": set(),
        }
        for rn in self.lv.get("runes") or []:
            if not isinstance(rn, dict):
                continue
            if not rune_matches_difficulty(rn.get("difficultyMask", "ALL"), cm=cm):
                continue
            rk = rn.get("key")
            bbs = rn.get("blackboard") or []
            bb_val = {
                b.get("key"): float(b["value"])
                for b in bbs
                if b.get("key") and b.get("value") is not None
            }
            bb_str = {
                b.get("key"): str(b["valueStr"])
                for b in bbs
                if b.get("key") and b.get("valueStr")
            }

            if rk in ("global_lifepoint", "gbuff_lifepoint") and "value" in bb_val:
                info["max_life"] = int(round(bb_val["value"]))
            elif rk == "global_initial_cost_add" and "value" in bb_val:
                info["init_cost"] += bb_val["value"]
            elif rk == "global_cost_recovery" and bb_val.get("scale", 0.0) > 0:
                info["cost_inc_time"] /= bb_val["scale"]
            elif rk == "cbuff_max_cost" and "max_cost" in bb_val:
                info["max_cost"] = bb_val["max_cost"]
            elif rk == "level_hidden_group_enable":
                gkey = bb_str.get("key") or ""
                if gkey:
                    info["enabled_hidden_groups"].add(gkey)
            elif rk == "enemy_dynamic_ability_new":
                if bb_str.get("key") == "invisible" and bb_str.get("enemy"):
                    info["invisible_enemies"].add(bb_str["enemy"])
            elif rk == "char_skill_cd_mul" and "scale" in bb_val:
                sc = bb_val["scale"]
                targets = (
                    [s.strip() for s in bb_str["char"].split("|") if s.strip()]
                    if "char" in bb_str
                    else ["*"]
                )
                for tgt in targets:
                    info["char_skill_cd_scales"][tgt] = (
                        info["char_skill_cd_scales"].get(tgt, 1.0) * sc
                    )
            elif rk == "level_enemy_replace" and "key" in bb_str and "value" in bb_str:
                info["enemy_replacements"][bb_str["key"]] = bb_str["value"]
            elif rk in (
                "enemy_attribute_mul",
                "ebuff_attribute",
                "enemy_attribute_add",
            ):
                targets = (
                    set(s.strip() for s in bb_str["enemy"].split("|") if s.strip())
                    if "enemy" in bb_str
                    else None
                )
                attrs = {k: v for k, v in bb_val.items() if k != "enemy"}
                if attrs:
                    mode = "add" if rk == "enemy_attribute_add" else "mul"
                    info["enemy_stat_runes"].append((targets, mode, attrs))
            elif rk == "enemy_talent_blackb_mul":
                targets = (
                    set(s.strip() for s in bb_str["enemy"].split("|") if s.strip())
                    if "enemy" in bb_str
                    else None
                )
                muls = {k: v for k, v in bb_val.items() if k != "enemy"}
                if muls:
                    info["enemy_talent_bb_muls"].append((targets, muls))
        return info

    def to_maa(self, pos):
        return (pos["col"], (self.rows - 1) - pos["row"])

    def get_range(self, op_name, pos, direction, override_grids=None, ops_db=None):
        db = ops_db if ops_db is not None else self.ops_db
        grids = (
            override_grids if override_grids is not None else db[op_name]["rangeGrids"]
        )
        ox, oy = pos
        res = set()
        for c, r in grids:
            if direction == "Right":
                dx, dy = c, -r
            elif direction == "Left":
                dx, dy = -c, r
            elif direction == "Up":
                dx, dy = r, -c
            elif direction == "Down":
                dx, dy = -r, c
            else:
                dx, dy = c, -r
            nx, ny = ox + dx, oy + dy
            if 0 <= nx < self.cols and 0 <= ny < self.rows:
                res.add((nx, ny))
        return res

    def get_skill_grids(self, op_name, skill_idx, ops_db=None):
        db = ops_db if ops_db is not None else self.ops_db
        for sk in db[op_name]["skills"]:
            if sk["index"] == skill_idx:
                return sk["rangeGrids"]
        return db[op_name]["rangeGrids"]

    def parse_route_segs(self, route, prefer_right=True):
        sp = self.to_maa(route["startPosition"])
        ep = self.to_maa(route["endPosition"])
        motion = route.get("motionMode", "WALK")
        dirs = (
            [(1, 0), (0, -1), (-1, 0), (0, 1)]
            if prefer_right
            else [(0, -1), (1, 0), (0, 1), (-1, 0)]
        )
        segs = []
        cur = sp
        hidden = False

        def move_to(target):
            nonlocal cur
            if cur == target:
                return
            if motion == "FLY":
                d = math.hypot(target[0] - cur[0], target[1] - cur[1])
                segs.append(("MOVE", cur, target, d))
            else:
                q = deque([(cur, [cur])])
                vis = {cur}
                found = None
                while q:
                    u, path = q.popleft()
                    if u == target:
                        found = path
                        break
                    for dx, dy in dirs:
                        v = (u[0] + dx, u[1] + dy)
                        if v in self.walkable and v not in vis:
                            vis.add(v)
                            q.append((v, path + [v]))
                if found is None:
                    d = math.hypot(target[0] - cur[0], target[1] - cur[1])
                    segs.append(("MOVE", cur, target, d))
                else:
                    for i in range(len(found) - 1):
                        segs.append(("MOVE", found[i], found[i + 1], 1.0))
            cur = target

        for cp in route.get("checkpoints") or []:
            t = cp["type"]
            if t in (
                "WAIT_FOR_SECONDS",
                "WAIT_CURRENT_FRAGMENT_TIME",
                "WAIT_CURRENT_WAVE_TIME",
            ):
                segs.append(
                    (
                        "WAIT_HIDDEN" if hidden else "WAIT",
                        cur,
                        cur,
                        float(cp.get("time", 0.0)),
                    )
                )
            elif t == "DISAPPEAR":
                hidden = True
                segs.append(("DISAPPEAR", cur, cur, 0.0))
            elif t == "APPEAR_AT_POS":
                hidden = False
                pos = self.to_maa(cp["position"])
                segs.append(("APPEAR", cur, pos, 0.0))
                cur = pos
            elif t == "MOVE":
                move_to(self.to_maa(cp["position"]))

        if cur != ep:
            move_to(ep)
        return sp, ep, motion, segs

    def build_spawns(
        self,
        cm=False,
        cm_stat_mul=1.0,
        prefer_right=True,
        enemy_modifier=None,
        apply_runes="auto",
    ):
        """
        构建全关敌人出生列表。
        - cm_stat_mul: 当 cm=True 时对敌方 HP/ATK/DEF 应用的统一倍率（默认 1.0；可按关卡突袭词条覆盖）
        - enemy_modifier(enemy_dict, base_info, cm): 可选回调，用于关卡专属机制或特殊词条
        - apply_runes: 是否自动解析并应用关卡 JSON 中的标准敌方 runes（"auto"=未手动传 cm_stat_mul/enemy_modifier 时自动启用，True=强制启用，False=关闭）
        """
        mul = cm_stat_mul if cm else 1.0
        rune_info = self.parse_stage_runes(cm=cm)
        auto_enemy_runes = (apply_runes is True) or (
            apply_runes == "auto" and cm_stat_mul == 1.0 and enemy_modifier is None
        )
        spawns = []
        self.wave_meta = []
        t_frag = 0.0
        eid = 0
        for w_idx, w in enumerate(self.lv.get("waves", [])):
            w_pre = float(w.get("preDelay", 0.0))
            w_post = float(w.get("postDelay", 0.0))
            w_max_wait = float(w.get("maxTimeWaitingForNextWave", -1.0))
            t_frag += w_pre
            w_rel = w_pre
            w_spawn_end = w_pre
            for frag in w.get("fragments", []):
                f_pre = float(frag.get("preDelay", 0.0))
                t_frag += f_pre
                w_rel += f_pre
                frag_end = t_frag
                w_frag_end = w_rel
                for act in frag.get("actions", []):
                    hg = act.get("hiddenGroup")
                    if hg and auto_enemy_runes:
                        hgs = hg if isinstance(hg, list) else [hg]
                        if not all(
                            g in rune_info["enabled_hidden_groups"] for g in hgs
                        ):
                            continue
                    cnt = int(act.get("count", 1))
                    pre = float(act.get("preDelay", 0.0))
                    itv = float(act.get("interval", 0.0))
                    frag_end = max(frag_end, t_frag + pre + max(0, cnt - 1) * itv)
                    w_frag_end = max(w_frag_end, w_rel + pre + max(0, cnt - 1) * itv)
                    if act.get("actionType") != "SPAWN":
                        continue
                    k = act["key"]
                    if auto_enemy_runes and k in rune_info["enemy_replacements"]:
                        rep_k = rune_info["enemy_replacements"][k]
                        if rep_k in self.edb:
                            k = rep_k
                    b = self.edb[k]
                    at = b.get("attrs") or b.get("attributes") or {}
                    sp, ep, motion, segs = self.parse_route_segs(
                        self.lv["routes"][act["routeIndex"]], prefer_right=prefer_right
                    )
                    tb_map = {}
                    for tb in b.get("talentBlackboard") or []:
                        if tb.get("key") and tb.get("value") is not None:
                            tb_map[tb["key"]] = float(tb["value"])
                    if auto_enemy_runes:
                        for targets, muls in rune_info["enemy_talent_bb_muls"]:
                            if targets is None or k in targets:
                                for bk, bv in muls.items():
                                    if bk in tb_map:
                                        tb_map[bk] *= bv
                    drain = tb_map.get("periodic_damage.damage", 0.0)
                    invincible_dur = tb_map.get("invincible.duration", 0.0)
                    abil_txt = (
                        " ".join(b.get("abilityList") or [])
                        + " "
                        + (b.get("ability") or "")
                        + " "
                        + (b.get("desc") or b.get("description") or "")
                    )
                    dmg_type = (b.get("damageType") or ["PHYSIC"])[0]
                    unblockable = "无法被阻挡" in abil_txt
                    splash_r = 1.0 if ("周围八格" in abil_txt or "mortar" in k) else 0.0
                    multi_target = (
                        2
                        if (
                            "同时攻击两个目标" in abil_txt
                            or "同时攻击2个目标" in abil_txt
                            or "lunmag" in k
                        )
                        else 1
                    )
                    seal_tile_on_death = (
                        "封锁脚下的地块" in abil_txt
                        or "被击倒后封锁" in abil_txt
                        or k in ("enemy_10076_mpgrou", "enemy_10076_mpgrou_2")
                    )

                    # Dynamically parse death-boom (boom.atk_scale / Boom.atk_scale + optional boom.freeze)
                    boom_scale = tb_map.get("boom.atk_scale")
                    if boom_scale is None:
                        boom_scale = tb_map.get("Boom.atk_scale")
                    death_boom_cfg = None
                    if (
                        boom_scale
                        and boom_scale > 0.0
                        and "点燃状态下" not in abil_txt
                        and (
                            "死亡" in abil_txt
                            or "被击倒" in abil_txt
                            or "被摧毁" in abil_txt
                            or "boom.freeze" in tb_map
                            or "Boom.freeze" in tb_map
                            or not abil_txt.strip()
                        )
                    ):
                        raw_rr = float(b.get("rangeRadius") or 0.0)
                        boom_r = float(
                            tb_map.get("boom.projectile_range")
                            or tb_map.get("Boom.projectile_range")
                            or (raw_rr if 0.0 < raw_rr <= 2.5 else 1.6)
                        )
                        boom_cold = float(
                            tb_map.get("boom.freeze")
                            or tb_map.get("Boom.freeze")
                            or tb_map.get("boom.cold")
                            or 0.0
                        )
                        boom_dt = (
                            "TRUE"
                            if "真实伤害" in abil_txt
                            else (
                                "MAGIC"
                                if "法术伤害" in abil_txt
                                else (
                                    "PHYSIC"
                                    if "物理伤害" in abil_txt
                                    else (
                                        dmg_type
                                        if dmg_type != "NO_DAMAGE"
                                        else "PHYSIC"
                                    )
                                )
                            )
                        )
                        death_boom_cfg = {
                            "atk_scale": float(boom_scale),
                            "radius": boom_r,
                            "cold_dur": boom_cold,
                            "dmg_type": boom_dt,
                        }

                    # Dynamically parse frozen-target attack multiplier (atkup.atk_scale + 冻结)
                    frozen_atk_scale = (
                        float(tb_map["atkup.atk_scale"])
                        if ("atkup.atk_scale" in tb_map and "冻结" in abil_txt)
                        else 1.0
                    )

                    # Dynamically parse periodic cold-attack skill (prefabKey == "coldattack")
                    cold_attack_cfg = None
                    for sk in b.get("skills") or []:
                        if sk.get("prefabKey") == "coldattack":
                            sp_need = int(
                                sk.get("spCost")
                                or (b.get("spData") or {}).get("maxSp")
                                or 2
                            )
                            cold_attack_cfg = {
                                "every": sp_need + 1,
                                "cold_dur": float(
                                    _bb_lookup(sk.get("blackboard"), "freeze", 10.0)
                                ),
                            }
                            break

                    # Dynamically parse bomb-only ranged drone skill (prefabKey == "bomb", e.g. enemy_1070_iced)
                    bomb_cfg = None
                    for sk in b.get("skills") or []:
                        if sk.get("prefabKey") == "bomb":
                            sk_freeze = _bb_lookup(sk.get("blackboard"), "freeze", None)
                            if sk_freeze is not None or "炸弹" in abil_txt:
                                bomb_cfg = {
                                    "cd": float(sk.get("cooldown") or 5.0),
                                    "init_cd": float(
                                        sk.get("initCooldown", sk.get("cooldown", 5.0))
                                        or 5.0
                                    ),
                                    "cold_dur": float(sk_freeze or 0.0),
                                    "range_r": float(b.get("rangeRadius") or 2.5),
                                    "splash_r": 1.5,
                                    "dmg_type": (
                                        "MAGIC"
                                        if "法术伤害" in abil_txt
                                        else (
                                            dmg_type
                                            if dmg_type != "NO_DAMAGE"
                                            else "MAGIC"
                                        )
                                    ),
                                }
                                break

                    e_max_hp = float(at.get("maxHp", 1000)) * mul
                    e_atk = float(at.get("atk", 100)) * mul
                    e_def = float(at.get("def", 0)) * mul
                    e_res = float(at.get("magicResistance", 0.0))
                    e_spd = float(at.get("moveSpeed", 1.0)) * self.move_mul
                    e_bat = float(at.get("baseAttackTime", 2.0))
                    e_mass = int(at.get("massLevel", 2))
                    e_regen = float(at.get("hpRecoveryPerSec", 0.0))

                    if auto_enemy_runes:
                        for targets, mode, attrs in rune_info["enemy_stat_runes"]:
                            if targets is not None and k not in targets:
                                continue
                            if mode == "mul":
                                if "max_hp" in attrs:
                                    e_max_hp *= attrs["max_hp"]
                                if "atk" in attrs:
                                    e_atk *= attrs["atk"]
                                if "def" in attrs:
                                    e_def *= attrs["def"]
                                if "magic_resistance" in attrs:
                                    e_res *= attrs["magic_resistance"]
                                if "move_speed" in attrs:
                                    e_spd *= attrs["move_speed"]
                                if (
                                    "attack_speed" in attrs
                                    and attrs["attack_speed"] > 0
                                ):
                                    e_bat /= attrs["attack_speed"]
                                if (
                                    "base_attack_time" in attrs
                                    and attrs["base_attack_time"] > 0
                                ):
                                    e_bat *= attrs["base_attack_time"]
                                if "hp_recovery_per_sec" in attrs:
                                    e_regen *= attrs["hp_recovery_per_sec"]
                            else:
                                if "max_hp" in attrs:
                                    e_max_hp += attrs["max_hp"]
                                if "atk" in attrs:
                                    e_atk += attrs["atk"]
                                if "def" in attrs:
                                    e_def += attrs["def"]
                                if "magic_resistance" in attrs:
                                    e_res += attrs["magic_resistance"]
                                if "move_speed" in attrs:
                                    e_spd += attrs["move_speed"] * self.move_mul
                                if "base_attack_time" in attrs:
                                    e_bat = max(0.1, e_bat + attrs["base_attack_time"])
                                if "hp_recovery_per_sec" in attrs:
                                    e_regen += attrs["hp_recovery_per_sec"]
                                if "mass_level" in attrs:
                                    e_mass += int(round(attrs["mass_level"]))

                    total_dist = sum(s[3] for s in segs if s[0] == "MOVE")
                    dont_block = bool(act.get("dontBlockWave", False))
                    for c in range(cnt):
                        ts = t_frag + pre + c * itv
                        circle_shield_cfg = (
                            {
                                "radius": float(
                                    tb_map.get("CircleShield.range_radius", 2.5) or 2.5
                                ),
                                "interval": max(
                                    0.2,
                                    float(
                                        tb_map.get("CircleShield.interval", 1.0) or 1.0
                                    ),
                                ),
                                "add_rate": float(
                                    tb_map.get("CircleShield.shield_add_rate", 0.02)
                                    or 0.02
                                ),
                                "max_rate": float(
                                    tb_map.get("CircleShield.shield_max_rate", 0.5)
                                    or 0.5
                                ),
                            }
                            if "CircleShield.shield_add_rate" in tb_map
                            else None
                        )
                        e = _EnemyDict(
                            {
                                "id": eid,
                                "key": k,
                                "name": b["name"],
                                "t_spawn": ts,
                                "wave_idx": w_idx,
                                "wave_rel_t": w_rel + pre + c * itv,
                                "dont_block_wave": dont_block,
                                "levelType": b.get("levelType"),
                                "motion": b.get("motion") or motion,
                                "x": float(sp[0]),
                                "y": float(sp[1]),
                                "end": ep,
                                "segs": segs,
                                "seg_i": 0,
                                "seg_prog": 0.0,
                                "rem_dist": float(total_dist),
                                "hp": e_max_hp,
                                "max_hp": e_max_hp,
                                "atk": e_atk,
                                "def": e_def,
                                "res": e_res,
                                "spd": e_spd,
                                "bat": e_bat,
                                "mass": e_mass,
                                "regen": e_regen,
                                "drain": drain,
                                "lp": int(b.get("lifePointReduce", 1)),
                                "count_in_total": not bool(
                                    b.get("notCountInTotal", False)
                                ),
                                "ranged": (b.get("applyWay") == "RANGED")
                                and (bomb_cfg is None),
                                "range_r": float(b.get("rangeRadius") or 0.0),
                                "dmg_type": dmg_type,
                                "death_boom_cfg": death_boom_cfg,
                                "frozen_atk_scale": frozen_atk_scale,
                                "cold_attack_cfg": cold_attack_cfg,
                                "bomb_cfg": bomb_cfg,
                                "seal_tile_on_death": seal_tile_on_death,
                                "stop_cost_cfg": next(
                                    (
                                        (
                                            float(sk.get("initCooldown") or 5.0),
                                            float(
                                                next(
                                                    (
                                                        bb.get("value", 30.0)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key")
                                                        == "projectile_life_time"
                                                    ),
                                                    30.0,
                                                )
                                            ),
                                        )
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey") == "StopCost"
                                    ),
                                    None,
                                ),
                                "stop_cost_used": False,
                                "card_boom_cfg": next(
                                    (
                                        (
                                            float(sk.get("initCooldown") or 5.0),
                                            float(
                                                next(
                                                    (
                                                        bb.get("value", 20.0)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key") == "duration"
                                                    ),
                                                    20.0,
                                                )
                                            ),
                                        )
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey") == "CardBoom"
                                    ),
                                    None,
                                ),
                                "card_boom_used": False,
                                "alive": False,
                                "hidden": False,
                                "dead": False,
                                "leaked": False,
                                "blocked_by": None,
                                "sniping_cfg": next(
                                    (
                                        {
                                            "init_cd": float(
                                                sk.get("initCooldown", 5.0) or 5.0
                                            ),
                                            "trigger_interval": float(
                                                tb_map.get(
                                                    "AddBulletTrigger.interval", 8.0
                                                )
                                                or 8.0
                                            ),
                                            "reload": float(
                                                next(
                                                    (
                                                        bb.get("value", 10.0)
                                                        for bb in (
                                                            reload_sk.get("blackboard")
                                                            or []
                                                        )
                                                        if bb.get("key") == "duration"
                                                    ),
                                                    10.0,
                                                )
                                            ),
                                        }
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey") == "Sniping"
                                        for reload_sk in (b.get("skills") or [])
                                        if reload_sk.get("prefabKey") == "AddBullet"
                                    ),
                                    None,
                                ),
                                "sniping_reload_t": 0.0,
                                "snipe_state": None,
                                "taunt_level": float(at.get("tauntLevel", 0.0) or 0.0),
                                "barrier_hp": 0.0,
                                "invisible": False,
                                "reduce_cost_max": float(
                                    tb_map.get("ReduceCost.max_cost", 0.0) or 0.0
                                ),
                                "dp_steal": max(
                                    [0.0]
                                    + [
                                        abs(float(bb.get("value", 0.0) or 0.0))
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey")
                                        in ("CostMeleeAttack", "CostRangedAttack")
                                        for bb in (sk.get("blackboard") or [])
                                        if bb.get("key") == "cost"
                                        and float(bb.get("value") or 0.0) < 0
                                    ]
                                ),
                                "prioritize_statues": (
                                    "优先攻击圣" in abil_txt
                                    or str(k).startswith("enemy_1337_bhrknf")
                                ),
                                "no_air_attack": any(
                                    sk.get("prefabKey") == "Sniping"
                                    for sk in (b.get("skills") or [])
                                )
                                or ("不可对空" in abil_txt),
                                "circle_shield_cfg": circle_shield_cfg,
                                "shield_cd": float(
                                    (circle_shield_cfg or {}).get("interval", 1.0)
                                ),
                                "trap_damage": tb_map.get(
                                    "shottrap.attack@trapdamage", 0.0
                                ),
                                "atk_cd": 0.0,
                                "res_debuff_t": 0.0,
                                "res_debuff_val": 0.0,
                                "cold_t": 0.0,
                                "freeze_t": 0.0,
                                "sluggish_t": 0.0,
                                "stun_t": 0.0,
                                "levitate_t": 0.0,
                                "wanted_t": 0.0,
                                "wanted": False,
                                "last_snow_tile": None,
                                "invincible_t": invincible_dur,
                                "unblockable": unblockable,
                                "splash_r": splash_r,
                                "multi_target": multi_target,
                                "atk_mul_next": 1.0,
                                "beam_cfg": next(
                                    (
                                        {
                                            "cd": float(
                                                sk.get("cooldown", 10.0) or 10.0
                                            ),
                                            "init_cd": float(
                                                sk.get("initCooldown", 0.0) or 0.0
                                            ),
                                            "dur": float(
                                                next(
                                                    (
                                                        bb.get("value", 8.0)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key")
                                                        == "hit_duration"
                                                    ),
                                                    8.0,
                                                )
                                            ),
                                            "atk_scale": float(
                                                next(
                                                    (
                                                        bb.get("value", 0.5)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key") == "atk_scale"
                                                    ),
                                                    0.5,
                                                )
                                            ),
                                            "sp_delta": float(
                                                next(
                                                    (
                                                        bb.get("value", -3.0)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key") == "sp"
                                                    ),
                                                    -3.0,
                                                )
                                            ),
                                        }
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey") == "DamageOrSp"
                                    ),
                                    None,
                                ),
                                "beam_cd": 0.0,
                                "beam_t": 0.0,
                                "beam_tick": 0.0,
                                "beam_tgt": None,
                                "enhance_cfg": next(
                                    (
                                        {
                                            "interval": float(
                                                tb_map.get("SkillTrigger.interval", 6.0)
                                            ),
                                            "ammo": int(
                                                (b.get("spData") or {}).get("initSp", 5)
                                                or 5
                                            ),
                                            "atk_add": float(
                                                next(
                                                    (
                                                        bb.get("value", 0.2)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key") == "atk_add"
                                                    ),
                                                    0.2,
                                                )
                                            ),
                                            "spd_add": float(
                                                next(
                                                    (
                                                        bb.get("value", 0.2)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key")
                                                        == "move_speed_add"
                                                    ),
                                                    0.2,
                                                )
                                            ),
                                            "base_atk": e_atk,
                                            "base_spd": e_spd,
                                        }
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey") == "ForeverEnhance"
                                    ),
                                    None,
                                ),
                                "enhance_timer": 0.0,
                                "enhance_stacks": 0,
                                "ice_shield_cfg": next(
                                    (
                                        {
                                            "cd": float(
                                                sk.get("cooldown", 35.0) or 35.0
                                            ),
                                            "init_cd": float(
                                                sk.get(
                                                    "initCooldown",
                                                    sk.get("cooldown", 35.0),
                                                )
                                                or 35.0
                                            ),
                                            "max_cnt": int(
                                                next(
                                                    (
                                                        bb.get("value", 2)
                                                        for bb in (
                                                            sk.get("blackboard") or []
                                                        )
                                                        if bb.get("key") == "max_cnt"
                                                    ),
                                                    2,
                                                )
                                            ),
                                        }
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey")
                                        in ("IceShield", "IceShield[Reborn]")
                                    ),
                                    None,
                                ),
                                "ice_shield_cd": next(
                                    (
                                        float(
                                            sk.get(
                                                "initCooldown", sk.get("cooldown", 35.0)
                                            )
                                            or 35.0
                                        )
                                        for sk in (b.get("skills") or [])
                                        if sk.get("prefabKey")
                                        in ("IceShield", "IceShield[Reborn]")
                                    ),
                                    0.0,
                                ),
                            }
                        )
                        if e["sniping_cfg"] is not None:
                            e["atk_cd"] = e["sniping_cfg"]["init_cd"]
                            e["snipe_state"] = {
                                "ammo": int(
                                    (b.get("spData") or {}).get("initSp", 1) or 1
                                ),
                                "since_fire": 99.0,
                                "talent_t": float(
                                    tb_map.get("AddBulletTrigger.interval", 8.0) or 8.0
                                ),
                                "lockout": _sk_bb_number(
                                    b, "Sniping", "delay_add_bullet", 4.0
                                ),
                                "load_rem": 0.0,
                            }
                        if auto_enemy_runes and k in rune_info["invisible_enemies"]:
                            e["invisible"] = True
                        if e["circle_shield_cfg"] is not None:
                            e["unblockable"] = True
                            e["no_air_attack"] = True
                            e["taunt_level"] = min(e["taunt_level"], -1.0)
                        if bomb_cfg is not None:
                            e["_native_bomb"] = True
                            e["_bomb_cd"] = bomb_cfg["init_cd"]
                            e["skill_range_r"] = bomb_cfg["range_r"]
                        if enemy_modifier is not None:
                            enemy_modifier(e, b, cm)
                        spawns.append(e)
                        eid += 1
                t_frag = frag_end
                w_rel = w_frag_end
                w_spawn_end = max(w_spawn_end, w_frag_end)
            self.wave_meta.append(
                {
                    "pre_delay": w_pre,
                    "post_delay": w_post,
                    "max_wait": w_max_wait,
                    "spawn_end_rel_t": w_spawn_end,
                }
            )
        return spawns


def _aura_applies(src, dst, aura):
    """判定在场友方干员 src 的天赋光环 aura 是否对目标干员 dst 生效。"""
    if not src.alive or src.dream_sleeping:
        return False
    if aura.get("require_skill") and not src.sk_active:
        return False
    profs = aura.get("professions")
    if profs and dst.profession not in profs:
        return False
    pos_req = aura.get("position")
    if pos_req and dst.position != pos_req:
        return False
    if aura.get("flying_only") and not dst.is_flying():
        return False
    scope = aura.get("scope", "global")
    if scope == "range":
        return dst.pos in src.base_range
    if scope == "around8":
        return max(abs(dst.x - src.x), abs(dst.y - src.y)) <= 1
    return True


def _effective_deploy_cost(op_data, alive_ops, talent_cache):
    """结合干员自身降费天赋与在场友方降费光环（如极境）计算真实部署费用。"""
    nm = op_data["name"]
    tp = talent_cache.get(nm)
    if tp is None:
        tp = parse_talent_profile(op_data)
        talent_cache[nm] = tp
    cost = float(op_data["stats"]["cost"]) + tp["static_cost_add"]
    prof = op_data.get("profession")
    pos = op_data.get("position")
    for src in alive_ops:
        if not src.alive or src.dream_sleeping:
            continue
        for aura in src.talent_profile["ally_auras"]:
            cd = aura.get("cost_add", 0.0)
            if not cd:
                continue
            if aura.get("require_skill") and not src.sk_active:
                continue
            profs = aura.get("professions")
            if profs and prof not in profs:
                continue
            pos_req = aura.get("position")
            if pos_req and pos != pos_req:
                continue
            cost += cd
    return max(0.0, cost)


def _sp_aura_for(dst, alive_ops):
    """计算目标干员享受的最高在场自然技力回复光环（同类效果取最高）。"""
    best = 0.0
    for src in alive_ops:
        if not src.alive or src.dream_sleeping:
            continue
        for sa in src.talent_profile["sp_auras"]:
            profs = sa.get("professions")
            if profs is None or dst.profession in profs:
                if sa["rate"] > best:
                    best = sa["rate"]
    return best


class _SimRuntime:
    """传递给干员增量行为钩子的轻量化仿真运行时上下文。"""

    def __init__(self, ctx, strict_kalts2_no_splash, heal_ally_fn):
        self.ctx = ctx
        self.strict_kalts2_no_splash = strict_kalts2_no_splash
        self.heal_ally = heal_ally_fn
        self.alive_ops = []
        self.visible_enemies = []
        self.snow_layers = {}
        self.snow_timer = 0.0
        self.snow_origin_tiles = set()
        self.add_dp = None
        self.create_temp_blocker = None
        self.t = 0.0
        self.dt = 0.1


class OperatorInstance:
    def __init__(
        self,
        ctx,
        ops_db,
        name,
        pos,
        direction,
        skill_idx,
        skill_usage,
        skill_lv,
        deploy_order,
        t_deploy,
        deploy_cost=None,
    ):
        self.ctx = ctx
        self.ops_db = ops_db
        self.name = name
        self.data = ops_db[name]
        self.char_id = str(self.data.get("id") or "")
        self.elite = int(self.data.get("elite", 0))
        self.pos = tuple(pos)
        self.x, self.y = float(pos[0]), float(pos[1])
        self.direction = direction
        self.skill_idx = skill_idx
        self.skill_usage = skill_usage
        self.skill_lv = skill_lv
        self.deploy_order = deploy_order
        self.t_deploy = t_deploy

        self.talent_profile = parse_talent_profile(self.data)
        self.skill_profile = parse_skill_profile(self.data, skill_idx, skill_lv)
        self.hook = OperatorHook.get(self.char_id)
        self.sim_mode = "data+hook" if self.hook is not None else "data"

        st = self.data["stats"]
        tp = self.talent_profile
        sp = self.skill_profile

        self.profession = self.data["profession"]
        self.sub_prof = self.data.get("subProfessionId")
        self.position = self.data["position"]
        self.base_max_hp = float(st["maxHp"]) * (1.0 + tp["static_hp_mul"])
        self.base_atk = float(st["atk"])
        self.base_def = float(st["def"])
        self.base_res = float(st["magicResistance"]) + tp["static_res_add"]
        self.base_bat = float(st["baseAttackTime"])
        self.base_aspd = float(st["attackSpeed"]) + tp["static_aspd_add"]
        self.base_block = int(st["blockCnt"]) + tp["static_block_add"]
        self.cost = (
            float(deploy_cost)
            if deploy_cost is not None
            else max(0.0, float(st["cost"]) + tp["static_cost_add"])
        )

        # 常驻被动技能直接生效的生命上限加成（如维荻 S1）
        if sp["passive_mode"] == "permanent" and (
            sp["max_hp_mul"] != 0.0 or sp["max_hp_add"] != 0.0
        ):
            self.base_max_hp = max(
                1.0,
                self.base_max_hp * (1.0 + sp["max_hp_mul"]) + sp["max_hp_add"],
            )

        self.max_hp = self.base_max_hp
        self.hp = self.max_hp
        self.min_hp = self.max_hp
        self.min_hp_pct = 1.0
        self.dead = False
        self.retreated = False
        self.alive = True
        self.atk_cd = 0.0
        self.blocked = []
        self.t_elapsed = 0.0

        # 状态/护盾/特殊机制运行期槽位
        self.shields = 0
        self.barrier_hp = 0.0
        self.barrier_def_mul = 0.0
        self.barrier_t = 0.0
        self.kalts2_hot_applied = False
        self.kalts2_hot_t = 0.0
        self.kalts2_hot_rate = 50.0
        self.sbell_revive_used = False
        self.sbell_self_freeze_t = 0.0
        self.cold_t = 0.0
        self.freeze_t = 0.0
        self.huang_revive_used = False
        self.huang_lock_t = 0.0
        self.hsgma_ego_triggered = False
        self.flash_used = False
        self.flash_pending = False
        self.instant_consume = bool(self.data.get("instant_consume", False))
        self.chant = 0.0
        self.lev_applied = False
        self.sakiko_notes = 0
        self.sakiko_fever = 0.0
        self.sakiko_fever_t = 0.0
        self.blind_delay = 0.0
        self.dream_sleeping = (self.x, self.y) in ctx.sleep_tiles
        self.dream_sp = 0.0
        self.is_summon_token = (
            bool(self.data.get("is_summon_token", False)) or self.profession == "TOKEN"
        )
        self.auto_revive_time = float(self.data.get("auto_revive_time", 0.0) or 0.0)
        self.is_temp_blocker = bool(self.data.get("is_temp_blocker", False))
        self._revive_at = None
        self._base_def0 = self.base_def
        self._base_blk0 = self.base_block
        self.bubble_protect = 0.0
        self.bubble_src = None
        self.bubble_atk_snapshot = 0.0
        self.bubble_break_t = -1.0
        self.bearer_heal_t = 0.0

        self.sk = sp["sk"]
        self.init_sp = sp["init_sp"]
        self.sp_cost = sp["sp_cost"]
        self.dur = sp["dur"]
        self.sp_type = sp["sp_type"]
        self.skill_type = sp["skill_type"]
        self.bb = sp["bb"]

        self.sp = self.init_sp
        self.charges = 0
        self.max_charges = sp["max_charges"]

        # 通用部署即得技力天赋（如艾雅法拉 T1 保守取 sp_min、炎熔 T0）
        if tp["deploy_init_sp"] > 0 and self.sp_cost > 0:
            total_sp = self.sp + tp["deploy_init_sp"]
            if self.max_charges > 1:
                while total_sp >= self.sp_cost and self.charges < self.max_charges:
                    self.charges += 1
                    total_sp -= self.sp_cost
                self.sp = (
                    min(self.sp_cost, total_sp)
                    if self.charges < self.max_charges
                    else 0.0
                )
            else:
                self.sp = min(self.sp_cost, total_sp)

        self.sk_active = False
        self.sk_rem = 0.0
        self.sk_total_dur = 0.0
        self.ammo = 0
        self.aim_t = 0.0
        self.aim_target = None
        self.hits_taken = 0
        self.dmg_dealt = 0.0
        self.heal_done = 0.0
        self.sk_activations = 0

        # 动态攻击范围与技能范围（统一支持天赋/技能的 ability_range_forward_extend）
        base_grids = extend_range_grids(
            self.data.get("rangeGrids") or [], tp["static_range_ext"]
        )
        raw_sk_grids = ctx.get_skill_grids(name, skill_idx, ops_db=ops_db)
        sk_grids = extend_range_grids(
            raw_sk_grids, tp["static_range_ext"] + sp["range_ext"]
        )
        self.base_range = ctx.get_range(name, pos, direction, base_grids, ops_db=ops_db)
        self.skill_range = ctx.get_range(name, pos, direction, sk_grids, ops_db=ops_db)

        # 部署触发型被动技能（如砾 S1/S2、予愿安洁莉娜 S1、斯卡蒂 S2、红 S1）
        if sp["passive_mode"] in ("deploy_timed", "deploy_decay"):
            p_dur = sp["passive_dur"]
            if sp["passive_barrier_ratio"] > 0:
                self.barrier_hp = self.max_hp * sp["passive_barrier_ratio"]
                self.barrier_def_mul = 0.0
                self.barrier_t = p_dur
            if p_dur > 0:
                self.sk_active = True
                self.sk_rem = p_dur
                self.sk_total_dur = p_dur

        if self.hook is not None:
            self.hook.on_init(self)

    def _talent_bb(self, key, default=None, talent_idx=None):
        return op_talent_bb(self.data, key, default=default, talent_idx=talent_idx)

    def _has_talent_key(self, key):
        return op_has_talent_key(self.data, key)

    def _skill_stat_factor(self):
        """当前技能面板词条的生效系数（常规/永续为 1.0，部署衰减型被动按剩余时间线性衰减）。"""
        sp = self.skill_profile
        if sp["passive_mode"] == "permanent":
            return 1.0
        if not self.sk_active:
            return 0.0
        if sp["passive_mode"] == "deploy_decay" and self.sk_total_dur > 0:
            return max(0.0, min(1.0, self.sk_rem / self.sk_total_dur))
        return 1.0

    def is_flying(self):
        if self.talent_profile["always_flying"]:
            return True
        if self.sub_prof == "skywalker" and self.sk_active:
            return True
        return False

    def current_range(self):
        if self.sk_active and self.skill_range:
            return self.skill_range
        return self.base_range

    def apply_cold(self, dur=10.0):
        if self.freeze_t > 0:
            self.freeze_t = max(self.freeze_t, dur)
        elif self.cold_t > 0:
            self.freeze_t = max(self.freeze_t, dur)
            self.cold_t = 0.0
        else:
            self.cold_t = max(self.cold_t, dur)

    def current_block(self):
        if not self.alive or self.freeze_t > 0:
            return 0
        if self.sub_prof in ("bearer", "skywalker") and self.sk_active:
            return 0
        blk = self.base_block
        if self.sk_active or self.skill_profile["passive_mode"] == "permanent":
            blk += self.skill_profile["block_add"]
        return max(0, blk)

    def eff_atk(self, ops_alive=None):
        tp = self.talent_profile
        sp = self.skill_profile
        mul = 1.0 + tp["static_atk_mul"]

        if ops_alive:
            for src in ops_alive:
                for aura in src.talent_profile["ally_auras"]:
                    am = aura.get("atk_mul", 0.0)
                    if am and _aura_applies(src, self, aura):
                        mul += am

        for ts in tp["time_stacks"]:
            if ts["atk"]:
                stacks = min(ts["max_stacks"], int(self.t_elapsed // ts["interval"]))
                mul += ts["atk"] * stacks

        for db in tp["delayed_buffs"]:
            if db["atk"] and self.t_elapsed >= db["delay"]:
                mul += db["atk"]

        for ten in tp["tenacity"]:
            if ten["min_atk"]:
                max_lost = max(0.01, 1.0 - ten["min_hp_ratio"])
                lost = max(0.0, min(max_lost, 1.0 - self.hp / self.max_hp))
                mul += ten["min_atk"] * (lost / max_lost)

        for bb_cond in tp["block_buffs"]:
            if bb_cond["atk"] and len(self.blocked) >= bb_cond["min_cnt"]:
                mul += bb_cond["atk"]

        sf = self._skill_stat_factor()
        if sf > 0 and sp["atk_mul"]:
            mul += sp["atk_mul"] * sf

        if self.hook is not None:
            mul += self.hook.modify_atk_mul(self, ops_alive)

        return self.base_atk * mul

    def eff_def(self, ops_alive=None):
        tp = self.talent_profile
        sp = self.skill_profile
        mul = 1.0 + tp["static_def_mul"]
        flat = 0.0

        if ops_alive:
            for src in ops_alive:
                for aura in src.talent_profile["ally_auras"]:
                    if not _aura_applies(src, self, aura):
                        continue
                    if aura.get("def_flat"):
                        flat += aura["def_flat"]
                    if aura.get("def_mul"):
                        mul += aura["def_mul"]
                if (
                    src.alive
                    and not src.dream_sleeping
                    and src.sk_active
                    and src.skill_profile["ally_def_aura_mul"] > 0
                    and self.pos in src.current_range()
                ):
                    mul += src.skill_profile["ally_def_aura_mul"]

        if self.barrier_t > 0:
            mul += self.barrier_def_mul

        for ts in tp["time_stacks"]:
            if ts["def"]:
                stacks = min(ts["max_stacks"], int(self.t_elapsed // ts["interval"]))
                mul += ts["def"] * stacks

        for db in tp["delayed_buffs"]:
            if db["def"] and self.t_elapsed >= db["delay"]:
                mul += db["def"]

        for ten in tp["tenacity"]:
            if ten["min_def"]:
                max_lost = max(0.01, 1.0 - ten["min_hp_ratio"])
                lost = max(0.0, min(max_lost, 1.0 - self.hp / self.max_hp))
                mul += ten["min_def"] * (lost / max_lost)

        for bb_cond in tp["block_buffs"]:
            if bb_cond["def"] and len(self.blocked) >= bb_cond["min_cnt"]:
                mul += bb_cond["def"]

        if self.sub_prof == "phalanx" and not self.sk_active:
            mul += 2.0

        sf = self._skill_stat_factor()
        if sf > 0 and sp["def_mul"]:
            mul += sp["def_mul"] * sf

        return max(0.0, self.base_def * mul + flat)

    def eff_res(self, ops_alive=None):
        tp = self.talent_profile
        sp = self.skill_profile
        res = self.base_res

        if ops_alive:
            for src in ops_alive:
                for aura in src.talent_profile["ally_auras"]:
                    rf = aura.get("res_flat", 0.0)
                    if rf and _aura_applies(src, self, aura):
                        res += rf

        if self.sub_prof == "phalanx" and not self.sk_active:
            res += 20.0

        for ten in tp["tenacity"]:
            if ten["min_res"]:
                max_lost = max(0.01, 1.0 - ten["min_hp_ratio"])
                lost = max(0.0, min(max_lost, 1.0 - self.hp / self.max_hp))
                res += ten["min_res"] * (lost / max_lost)

        sf = self._skill_stat_factor()
        if sf > 0:
            if sp["res_add"]:
                res += sp["res_add"] * sf
            if sp["res_mul"]:
                res *= 1.0 + sp["res_mul"] * sf

        if self.freeze_t > 0:
            res -= 15.0
        return res

    def eff_aspd(self, ops_alive):
        tp = self.talent_profile
        sp = self.skill_profile
        aspd = self.base_aspd

        for ten in tp["tenacity"]:
            if ten["min_aspd"]:
                max_lost = max(0.01, 1.0 - ten["min_hp_ratio"])
                lost = max(0.0, min(max_lost, 1.0 - self.hp / self.max_hp))
                aspd += ten["min_aspd"] * (lost / max_lost)

        sf = self._skill_stat_factor()
        if sf > 0 and sp["aspd_add"]:
            aspd += sp["aspd_add"] * sf

        if ops_alive:
            for src in ops_alive:
                for aura in src.talent_profile["ally_auras"]:
                    aa = aura.get("aspd_add", 0.0)
                    if aa and _aura_applies(src, self, aura):
                        aspd += aa

        if self.cold_t > 0:
            aspd -= 30.0
        return max(10.0, aspd)

    def eff_bat(self):
        sp = self.skill_profile
        bat = self.base_bat
        if self._skill_stat_factor() > 0:
            bat = bat * sp["bat_mul"] + sp["bat_add"]
        return max(0.1, bat)

    def _apply_skill_max_hp(self, active):
        sp = self.skill_profile
        if sp["passive_mode"] == "permanent":
            return
        if sp["max_hp_mul"] == 0.0 and sp["max_hp_add"] == 0.0:
            return
        if active:
            old_max = max(1.0, self.max_hp)
            self.max_hp = max(
                1.0,
                self.base_max_hp * (1.0 + sp["max_hp_mul"]) + sp["max_hp_add"],
            )
            if "立即恢复所有生命" in sp["desc"]:
                self.hp = self.max_hp
            else:
                self.hp = min(self.max_hp, self.hp * (self.max_hp / old_max))
        else:
            self.max_hp = self.base_max_hp
            self.hp = min(self.hp, self.max_hp)

    def deactivate_skill(self):
        self.sk_active = False
        self.sk_rem = 0.0
        self._apply_skill_max_hp(False)
        if self.skill_profile["retreat_on_end"]:
            self.alive = False
            self.retreated = True
            for be in self.blocked:
                be["blocked_by"] = None
            self.blocked = []

    def activate_skill(self):
        sp = self.skill_profile
        self.sk_active = True
        self.sk_activations += 1
        self.sp = 0.0

        # 瞬发自回血技能（如卡缇 S1）
        if sp["instant_self_heal_ratio"] > 0 and self.dur == 0.0:
            self.hp = min(
                self.max_hp, self.hp + self.max_hp * sp["instant_self_heal_ratio"]
            )
            self.sk_active = False
            self.sk_rem = 0.0
            return

        if self.hook is not None and self.hook.on_activate_skill(self):
            return

        self._apply_skill_max_hp(True)

        if sp["repeat_permanent"] and self.sk_activations >= 2:
            self.dur = -1.0
            self.sk_rem = 99999.0
        elif sp["ammo_count"] > 0:
            extra_ammo = sum(
                db["add_ammo"]
                for db in self.talent_profile["delayed_buffs"]
                if db["add_ammo"] and self.t_elapsed >= db["delay"]
            )
            self.ammo = sp["ammo_count"] + extra_ammo
            self.sk_rem = 9999.0
        elif self.dur < 0:
            self.sk_rem = 99999.0
        else:
            self.sk_rem = self.dur
            self.sk_total_dur = self.dur

        if self.current_block() == 0 and self.blocked:
            for be in self.blocked:
                be["blocked_by"] = None
            self.blocked = []

    def take_damage(
        self, raw_dmg, dmg_type, ops_alive, attacker=None, reflect_ranged=False
    ):
        if not self.alive:
            return 0.0
        if self.shields > 0:
            self.shields -= 1
            return 0.0
        edef = self.eff_def(ops_alive)
        eres = self.eff_res(ops_alive)
        if getattr(self, "weak_node_active", False):
            edef *= 0.5
            eres *= 0.5
        dmg = (
            physical_damage(raw_dmg, edef)
            if dmg_type == "PHYSIC"
            else (arts_damage(raw_dmg, eres) if dmg_type == "MAGIC" else raw_dmg)
        )

        # 通用无条件物理/法术闪避或抵挡天赋（如星熊、12F、杜林，按期望减伤计算）
        tp = self.talent_profile
        if dmg_type == "PHYSIC" and tp["phys_dodge"] > 0:
            dmg *= 1.0 - tp["phys_dodge"]
        elif dmg_type == "MAGIC" and tp["arts_dodge"] > 0:
            dmg *= 1.0 - tp["arts_dodge"]

        if self.hook is not None:
            dmg = self.hook.modify_incoming_damage(
                self, dmg, dmg_type, attacker, ops_alive
            )

        if self.barrier_t > 0 and self.barrier_hp > 0:
            abs_d = min(self.barrier_hp, dmg)
            self.barrier_hp -= abs_d
            dmg -= abs_d

        if self.bubble_protect > 0 and attacker is not None:
            dmg *= max(0.0, 1.0 - min(0.95, self.bubble_protect))
        hp_before_hit = self.hp
        self.hp -= dmg
        self.hits_taken += 1
        if (
            self.bubble_protect > 0
            and self.bubble_break_t < 0
            and attacker is not None
            and (hp_before_hit - self.hp) > 0.0
        ):
            self.bubble_break_t = 0.5

        if self.sp_type == "INCREASE_WHEN_TAKEN_DAMAGE" and not self.sk_active:
            self.sp = min(self.sp_cost, self.sp + 1.0)
            if self.skill_type == "AUTO" and self.sp >= self.sp_cost:
                self.activate_skill()

        # 通用常驻反伤被动（如星熊 S2 荆棘）
        sp = self.skill_profile
        if sp["passive_reflect_scale"] > 0 and attacker is not None:
            is_melee_hit = (not attacker["ranged"]) or (attacker["blocked_by"] == self)
            if is_melee_hit or reflect_ranged:
                ref_dmg = physical_damage(
                    self.eff_atk(ops_alive) * sp["passive_reflect_scale"],
                    attacker["def"],
                )
                attacker["hp"] -= ref_dmg
                self.dmg_dealt += ref_dmg

        if self.hook is not None:
            self.hook.on_damage_taken(
                self, dmg, dmg_type, attacker, ops_alive, reflect_ranged
            )

        if self.hp < self.min_hp:
            self.min_hp = self.hp
            self.min_hp_pct = self.hp / self.max_hp
        if self.hp <= 0:
            self.alive = False
            self.dead = True
        return dmg


def _normalize_plan(plan_or_maa):
    opers_raw = plan_or_maa["opers"]
    oper_cfg = {}
    for entry in opers_raw:
        if isinstance(entry, dict):
            oper_cfg[entry["name"]] = (
                entry.get("skill", 1),
                entry.get("skill_usage", 0),
            )
        else:
            oper_cfg[entry[0]] = (entry[1], entry[2])
    actions = [
        a
        for a in plan_or_maa["actions"]
        if a.get("type", "Deploy") in ("Deploy", "Retreat", "Skill", "SkillUsage")
    ]
    return oper_cfg, actions


def _apply_stat_overrides(base_ops_db, stat_overrides):
    if not stat_overrides:
        return base_ops_db
    patched = copy.deepcopy(base_ops_db)
    for oname, ov in stat_overrides.items():
        if oname in patched:
            for k, v in ov.items():
                if k in patched[oname]["stats"]:
                    patched[oname]["stats"][k] = v
                elif k in ("elite", "level"):
                    patched[oname][k] = v
                elif k == "unlock_all_skills" and v:
                    for sk in patched[oname]["skills"]:
                        sk["unlocked"] = True
    return patched


def run_sim(
    ctx,
    plan_or_maa,
    *,
    cm=False,
    skill_lv=7,
    cm_stat_mul=1.0,
    char_limit_override=None,
    enemy_modifier=None,
    apply_runes="auto",
    ranged_pad=0.0,
    reflect_ranged=False,
    action_lag=0.0,
    click_delay=0.0,
    prefer_right=True,
    stat_overrides=None,
    strict_kalts2_no_splash=False,
    strict_daemon_manual=False,
    tick_hook=None,
    dt=0.1,
    max_t=360.0,
    verbose=False,
):
    """
    运行一次离散时间战斗仿真，直接兼容标准 MAA 作业 JSON 或简化 plan dict。
    - action_lag: MAA 执行 Deploy/Retreat 动作的额外延迟（秒）
    - click_delay: MAA SkillDaemon 盲开手动技能（skill_usage=1）的点击延迟（秒）
    - apply_runes: 是否自动应用关卡 JSON 中的标准 runes（"auto"/True/False）
    """
    ops_db = _apply_stat_overrides(ctx.ops_db, stat_overrides)
    stage_tokens = getattr(ctx, "stage_tokens", None) or {}
    summon_tokens = _get_summon_tokens_cached()
    if stage_tokens or summon_tokens:
        ops_db = dict(ops_db)
        for tname, tentry in summon_tokens.items():
            ops_db[tname] = tentry
        for tname, tentry in stage_tokens.items():
            if tname not in ops_db:
                ops_db[tname] = tentry
    if ranged_pad:
        _orig_mod = enemy_modifier

        def _padded_mod(e, base_info, _cm):
            if _orig_mod is not None:
                _orig_mod(e, base_info, _cm)
            if e.get("ranged") and e.get("range_r", 0.0) > 0:
                e["range_r"] = float(e["range_r"]) + float(ranged_pad)
            elif e.get("bomb_cfg") and e.get("range_r", 0.0) > 0:
                e["range_r"] = float(e["range_r"]) + float(ranged_pad)
            if e.get("skill_range_r", 0.0) > 0:
                e["skill_range_r"] = float(e["skill_range_r"]) + float(ranged_pad)
            if e.get("_bomb_r", 0.0) > 0:
                e["_bomb_r"] = float(e["_bomb_r"]) + float(ranged_pad)

        eff_mod = _padded_mod
    else:
        eff_mod = enemy_modifier

    rune_info = ctx.parse_stage_runes(cm=cm)
    auto_global_runes = (apply_runes is True) or (
        apply_runes == "auto" and cm_stat_mul == 1.0 and enemy_modifier is None
    )
    spawns = ctx.build_spawns(
        cm=cm,
        cm_stat_mul=cm_stat_mul,
        prefer_right=prefer_right,
        enemy_modifier=eff_mod,
        apply_runes=apply_runes,
    )
    oper_cfg, actions = _normalize_plan(plan_or_maa)
    for tname in stage_tokens:
        if tname not in oper_cfg:
            oper_cfg[tname] = (1, 0)
    for tname in summon_tokens:
        if tname not in oper_cfg:
            oper_cfg[tname] = (1, 0)

    char_limit = (
        char_limit_override if char_limit_override is not None else ctx.char_limit
    )
    eff_init_cost = (
        rune_info["init_cost"] if auto_global_runes else float(ctx.init_cost)
    )
    eff_cost_inc = (
        rune_info["cost_inc_time"] if auto_global_runes else float(ctx.cost_inc_time)
    )
    eff_max_cost = rune_info["max_cost"] if auto_global_runes else 99.0
    cur_max_cost = eff_max_cost
    eff_max_life = rune_info["max_life"] if auto_global_runes else int(ctx.max_life)
    forbidden_tiles = rune_info["forbidden_tiles"]

    talent_cache = {}
    dp = float(eff_init_cost)
    for nm in oper_cfg:
        if nm in ops_db:
            tp = parse_talent_profile(ops_db[nm])
            talent_cache[nm] = tp
            if tp["squad_init_dp"] > 0:
                dp += tp["squad_init_dp"]

    ops = []
    deploy_counter = 0
    act_idx = 0
    act_wait_t = 0.0
    kills = 0
    leaks = 0
    life = eff_max_life
    leaked_list = []
    deaths = []
    action_log = []

    t = 0.0
    total_enemies = sum(1 for e in spawns if e.get("count_in_total", True))
    hook_state = {"extra": {}}

    # Dynamically configure predefined map devices (Originium Ice Crystals, Caretakers, etc.) from stage_meta + runes
    cd_scales = rune_info["char_skill_cd_scales"]
    frost_crystals = []
    dream_caretakers = []
    ice_cream_machines = []
    for inst in ctx.token_insts:
        if inst["hidden"]:
            continue
        ckey = inst["key"]
        px, py = inst["pos"]
        ask = inst.get("active_skill") or {}
        sk_id = ask.get("skillId") or ""
        sk_bb = ask.get("blackboard") or []
        unit = inst.get("unit") or {}
        rng_grids = ask.get("rangeGrids") or unit.get("rangeGrids") or []
        cd_scale = cd_scales.get(ckey, 1.0) * cd_scales.get("*", 1.0)

        if ckey == "trap_010_frosts" or sk_id == "sktok_frosts":
            base_cd = float(ask.get("spCost") or 15.0)
            cd = base_cd * cd_scale
            cold_dur = float(_bb_lookup(sk_bb, "freeze", 10.0))
            if rng_grids:
                affected = rotate_range_grids(
                    rng_grids, (px, py), inst["direction"], ctx.cols, ctx.rows
                )
            else:
                affected = {
                    (x, y)
                    for y in range(ctx.rows)
                    for x in range(ctx.cols)
                    if abs(x - px) + abs(y - py) <= 2
                }
            frost_crystals.append(
                {
                    "x": px,
                    "y": py,
                    "cd": cd,
                    "next_t": cd,
                    "cold_dur": cold_dur,
                    "tiles": affected,
                }
            )
        elif ckey == "trap_237_hlnpcb" or sk_id == "sktok_hlnpcb_1":
            sp_cost = float(ask.get("spCost") or 60.0) * cd_scale
            init_sp = (
                float(ask["initSp"]) * cd_scale
                if ask.get("initSp") is not None
                else sp_cost
            )
            dur = float(ask.get("duration") or 10.0)
            ally_sp_rate = float(_bb_lookup(sk_bb, "attack@sp", 1.0))
            sleeper_sp_per_tick = float(_bb_lookup(sk_bb, "attack@sleeper_sp", 2.0))
            if rng_grids:
                affected = rotate_range_grids(
                    rng_grids, (px, py), inst["direction"], ctx.cols, ctx.rows
                )
            else:
                affected = {
                    (x, y)
                    for y in range(ctx.rows)
                    for x in range(ctx.cols)
                    if max(abs(x - px), abs(y - py)) <= 2
                    and (abs(x - px) + abs(y - py)) <= 3
                }
            dream_caretakers.append(
                {
                    "x": px,
                    "y": py,
                    "sleeping": (px, py) in ctx.sleep_tiles,
                    "dream_sp": 0.0,
                    "sp": init_sp,
                    "sp_cost": sp_cost,
                    "dur": dur,
                    "active_t": 0.0,
                    "tiles": affected,
                    "ally_sp_rate": ally_sp_rate,
                    "sleeper_sp_rate": sleeper_sp_per_tick * 5.0,
                }
            )
        elif ckey == "trap_057_wpnsts":
            talent_bb = [
                bb
                for talent in unit.get("talents") or []
                for bb in talent.get("blackboard") or []
            ]
            if rng_grids:
                affected = rotate_range_grids(
                    rng_grids, (px, py), inst["direction"], ctx.cols, ctx.rows
                )
            else:
                affected = {
                    (x, y)
                    for y in range(ctx.rows)
                    for x in range(ctx.cols)
                    if abs(x - px) + abs(y - py) <= 2
                }
            max_hp = float((unit.get("stats") or {}).get("maxHp", 25000.0))
            ice_cream_machines.append(
                {
                    "alias": inst.get("alias") or ckey,
                    "x": px,
                    "y": py,
                    "hp": max_hp,
                    "max_hp": max_hp,
                    "regen": float(_bb_lookup(sk_bb, "hp_recovery_per_sec", 75.0)),
                    "friendly": True,
                    "tiles": affected,
                    "sp": float(_bb_lookup(talent_bb, "wpnsts_t_1[ally].sp", 1.0)),
                    "interval": float(
                        _bb_lookup(talent_bb, "wpnsts_t_1[ally].interval", 2.0)
                    ),
                    "next_sp_t": float(
                        _bb_lookup(talent_bb, "wpnsts_t_1[ally].interval", 2.0)
                    ),
                    "blast_damage": float(
                        _bb_lookup(talent_bb, "blast_damage", 1000.0)
                    ),
                    "stun": float(_bb_lookup(talent_bb, "stun", 5.0)),
                }
            )

    # Sleep tile SP rules dynamically read from enemy_10092_hlslp / enemy_10092_hlslp_3 if present
    slp_op_spdata = (ctx.edb.get("enemy_10092_hlslp") or {}).get("spData") or {}
    slp_ct_spdata = (ctx.edb.get("enemy_10092_hlslp_3") or {}).get("spData") or {}
    sleep_op_max_sp = float(slp_op_spdata.get("maxSp") or 40.0)
    sleep_op_inc = (
        float(slp_op_spdata["increment"])
        if slp_op_spdata.get("increment") is not None
        else 1.0
    )
    sleep_ct_max_sp = float(slp_ct_spdata.get("maxSp") or 40.0)
    sleep_ct_inc = (
        float(slp_ct_spdata["increment"])
        if slp_ct_spdata.get("increment") is not None
        else 0.0
    )

    def _on_enemy_killed(e_obj, cur_alive_ops, cur_t):
        bcfg = e_obj.get("death_boom_cfg")
        if bcfg:
            boom_dmg = e_obj["atk"] * bcfg["atk_scale"]
            boom_r = bcfg["radius"]
            boom_dt = bcfg["dmg_type"]
            boom_cold = bcfg["cold_dur"]
            for aop in cur_alive_ops:
                if (
                    aop.alive
                    and math.hypot(aop.x - e_obj["x"], aop.y - e_obj["y"]) <= boom_r
                ):
                    aop.take_damage(
                        boom_dmg,
                        boom_dt,
                        cur_alive_ops,
                        attacker=None,
                        reflect_ranged=False,
                    )
                    if aop.alive:
                        if boom_cold > 0:
                            aop.apply_cold(boom_cold)
                    else:
                        deaths.append(
                            (
                                round(cur_t, 1),
                                aop.name,
                                e_obj["name"] + "(boom)",
                                (round(e_obj["x"], 1), round(e_obj["y"], 1)),
                            )
                        )
                        for be in aop.blocked:
                            be["blocked_by"] = None
                        aop.blocked = []

    dream_statues = []
    for inst in ctx.token_insts:
        if inst.get("hidden") or inst.get("key") != "trap_235_hlnpcm":
            continue
        unit = inst.get("unit") or {}
        cost_b, lim_b = 5.0, 1.0
        for tal in unit.get("talents") or []:
            if tal.get("prefabKey") == "Bonus" or "苏醒" in str(tal.get("name") or ""):
                for bb in tal.get("blackboard") or []:
                    if bb.get("value") is None:
                        continue
                    if bb.get("key") == "cost":
                        cost_b = float(bb["value"])
                    elif bb.get("key") == "value":
                        lim_b = int(round(float(bb["value"])))
        sp_d = (ctx.edb.get("enemy_10092_hlslp_1") or {}).get("spData") or {}
        dream_statues.append(
            {
                "x": float(inst["pos"][0]),
                "y": float(inst["pos"][1]),
                "sp": 0.0,
                "max_sp": float(sp_d.get("maxSp") or 7.0),
                "inc_sp": float(
                    sp_d.get("increment") if sp_d.get("increment") is not None else 0.0
                ),
                "woken": False,
                "grant_t": None,
                "exit_t": None,
                "granted": False,
                "gone": False,
                "cost_bonus": cost_b,
                "limit_bonus": lim_b,
            }
        )
    cost_lock_until = -1.0
    card_boom_locks = {}
    weak_nodes = []  # (x, y, activate_t): PRTS 弱化节点 CD 加载完成后默认由 PRTS 激活，削弱周围 8 格我方双抗
    sealed_tiles = set()  # 被「寒灾回响 / 风雪中的影子」击倒后封锁的不可部署地块
    squad_names = [
        op["name"]
        for op in (
            plan_or_maa.get("opers", []) if isinstance(plan_or_maa, dict) else []
        )
        if op.get("name") in ops_db
    ]

    num_waves = len(getattr(ctx, "wave_meta", []))
    multi_wave = num_waves > 1
    wave_start_t = [None] * max(1, num_waves)
    wave_start_t[0] = 0.0
    cur_wave = 0
    wave_clear_t = None

    def _heal_ally(healer, ally, amt):
        if amt <= 0 or not ally.alive:
            return
        was_inj = ally.hp < ally.max_hp - 1e-6
        ally.hp = min(ally.max_hp, ally.hp + amt)
        healer.heal_done += amt
        if ally.dream_sleeping and was_inj:
            ally.dream_sp += 1.0
        sp_bonus = healer.talent_profile["sp_on_heal"]
        if sp_bonus > 0 and was_inj and not ally.sk_active and not ally.dream_sleeping:
            ally.sp = min(ally.sp_cost, ally.sp + sp_bonus)

    sim_rt = _SimRuntime(ctx, strict_kalts2_no_splash, _heal_ally)

    def _add_dp(amt):
        nonlocal dp
        dp = min(cur_max_cost, max(0.0, dp + amt))

    def _create_temp_blocker(pos, kind, owner_op):
        # 圣聆初雪 S2 的「保护目标（冻结状态）」token_10058_sbell2_icetgt（数据来自 character_table）
        tname = "保护目标（冻结状态）"
        tdata = {
            "id": "token_10058_sbell2_icetgt",
            "name": tname,
            "profession": "TOKEN",
            "subProfessionId": "notchar1",
            "position": "MELEE",
            "elite": 0,
            "level": 1,
            "potential": 1,
            "is_temp_blocker": True,
            "stats": {
                "maxHp": 1000.0,
                "atk": 0.0,
                "def": 500.0,
                "magicResistance": 15.0,
                "cost": 0.0,
                "blockCnt": 3,
                "baseAttackTime": 1.0,
                "attackSpeed": 100.0,
                "respawnTime": 70.0,
            },
            "rangeGrids": [[0, 0]],
            "talents": [],
            "skills": [],
        }
        ops_db[tname] = tdata
        obj = OperatorInstance(
            ctx,
            ops_db,
            tname,
            tuple(pos),
            "Right",
            1,
            0,
            skill_lv,
            0,
            t,
            deploy_cost=0.0,
        )
        obj.dream_sleeping = False
        obj.is_temp_blocker = True
        ops.append(obj)
        return obj

    sim_rt.add_dp = _add_dp
    sim_rt.create_temp_blocker = _create_temp_blocker

    while t <= max_t:
        cur_max_cost = max(
            1.0,
            eff_max_cost
            - sum(
                float(e.get("reduce_cost_max", 0.0) or 0.0)
                for e in spawns
                if e.get("alive") and not e.get("dead") and not e.get("leaked")
            ),
        )
        if dp > cur_max_cost:
            dp = cur_max_cost
        if multi_wave and cur_wave + 1 < num_waves:
            wm = ctx.wave_meta[cur_wave]
            spawn_done_t = wave_start_t[cur_wave] + wm["spawn_end_rel_t"]
            if t >= spawn_done_t - 1e-9:
                blocking_rem = any(
                    (not e["dead"] and not e["leaked"])
                    for e in spawns
                    if e["wave_idx"] == cur_wave
                    and not e.get("dont_block_wave", False)
                    and e["count_in_total"]
                )
                if not blocking_rem:
                    if wave_clear_t is None:
                        wave_clear_t = t
                    if t >= wave_clear_t + wm["post_delay"] - 1e-9:
                        cur_wave += 1
                        wave_start_t[cur_wave] = t
                        wave_clear_t = None
                elif (
                    wm["max_wait"] >= 0.0
                    and (t - spawn_done_t) >= wm["max_wait"] - 1e-9
                ):
                    cur_wave += 1
                    wave_start_t[cur_wave] = t
                    wave_clear_t = None

        for e in spawns:
            if not e["alive"] and not e["dead"] and not e["leaked"]:
                if multi_wave:
                    ws = wave_start_t[e["wave_idx"]]
                    ready_spawn = ws is not None and t >= ws + e["wave_rel_t"] - 1e-9
                else:
                    ready_spawn = t >= e["t_spawn"] - 1e-9
                if ready_spawn:
                    e["t_spawn"] = t
                    if e["key"] == "enemy_10082_mpweak":
                        # 弱化节点出场后经技能 CD 延迟（保守按 15s 计）若未被我方激活，则确定由 PRTS 激活
                        weak_nodes.append(
                            (round(e["x"]), round(e["y"]), e["t_spawn"] + 15.0)
                        )
                        e["dead"] = True
                        continue
                    if not e["count_in_total"] and e["dmg_type"] == "NO_DAMAGE":
                        e["dead"] = True
                        continue
                    e["alive"] = True
            if e["alive"] and e.get("stop_cost_cfg") and not e.get("stop_cost_used"):
                init_cd, lock_dur = e["stop_cost_cfg"]
                if t - e["t_spawn"] >= init_cd - 1e-9:
                    e["stop_cost_used"] = True
                    cost_lock_until = max(cost_lock_until, t + lock_dur)
            if e["alive"] and e.get("card_boom_cfg") and not e.get("card_boom_used"):
                init_cd, lock_dur = e["card_boom_cfg"]
                if t - e["t_spawn"] >= init_cd - 1e-9:
                    e["card_boom_used"] = True
                    alive_names = {o.name for o in ops if o.alive}
                    bench = [nm for nm in squad_names if nm not in alive_names]
                    if bench:
                        top_nm = max(
                            bench, key=lambda nm: float(ops_db[nm]["stats"]["cost"])
                        )
                        card_boom_locks[top_nm] = max(
                            card_boom_locks.get(top_nm, -1.0), t + lock_dur
                        )

        if eff_cost_inc > 0 and t >= cost_lock_until - 1e-9:
            dp = min(cur_max_cost, dp + dt / eff_cost_inc)

        # 更新死亡封锁脚下地块机制（如「寒灾回响 / 风雪中的影子」及同类词条敌人）
        for e in spawns:
            if (
                e["dead"]
                and not e.get("sealed_done")
                and e.get("seal_tile_on_death", False)
            ):
                e["sealed_done"] = True
                sealed_tiles.add((round(e["x"]), round(e["y"])))

        # 更新 PRTS 已激活弱化节点对我方干员的双抗削弱状态（最坏情况压测）
        for o in ops:
            if o.alive:
                o.weak_node_active = any(
                    t >= act_t - 1e-9 and max(abs(o.x - wx), abs(o.y - wy)) <= 1
                    for wx, wy, act_t in weak_nodes
                )

        # Execute queued MAA actions sequentially
        if act_idx < len(actions):
            a = actions[act_idx]
            atype = a.get("type", "Deploy")
            cond_ok = True
            if a.get("kills", 0) > kills:
                cond_ok = False
            if a.get("costs", 0) > dp:
                cond_ok = False
            if atype == "Deploy":
                nm = a["name"]
                cur_alive = [o for o in ops if o.alive and not o.is_temp_blocker]
                base_cost = _effective_deploy_cost(ops_db[nm], cur_alive, talent_cache)
                if t < card_boom_locks.get(nm, -1.0) - 1e-9:
                    cond_ok = False
                if (
                    tuple(a["location"]) in sealed_tiles
                    or tuple(a["location"]) in forbidden_tiles
                ):
                    cond_ok = False
                if dp < base_cost - 1e-9 or (
                    not ops_db[nm].get("instant_consume", False)
                    and len(cur_alive) >= char_limit
                ):
                    cond_ok = False
            elif atype == "Skill":
                nm = a.get("name")
                loc = tuple(a["location"]) if a.get("location") is not None else None
                tgt_o = (
                    next((o for o in ops if o.name == nm and o.alive), None)
                    if nm
                    else None
                )
                if tgt_o:
                    if (
                        tgt_o.dream_sleeping
                        or tgt_o.sk_active
                        or tgt_o.sp < tgt_o.sp_cost - 1e-9
                    ):
                        cond_ok = False
                elif loc is not None:
                    tgt_c = next(
                        (c for c in dream_caretakers if (c["x"], c["y"]) == loc), None
                    )
                    if (
                        not tgt_c
                        or tgt_c["sleeping"]
                        or tgt_c["active_t"] > 0
                        or tgt_c["sp"] < tgt_c["sp_cost"] - 1e-9
                    ):
                        cond_ok = False
                else:
                    cond_ok = False

            if cond_ok:
                need_wait = a.get("pre_delay", 0.0) / 1000.0 + action_lag
                if act_wait_t >= need_wait - 1e-9:
                    if atype == "Deploy":
                        nm = a["name"]
                        cur_alive = [
                            o for o in ops if o.alive and not o.is_temp_blocker
                        ]
                        base_cost = _effective_deploy_cost(
                            ops_db[nm], cur_alive, talent_cache
                        )
                        dp -= base_cost
                        deploy_counter += 1
                        sk_i, sk_u = oper_cfg[nm]
                        op = OperatorInstance(
                            ctx,
                            ops_db,
                            nm,
                            a["location"],
                            a["direction"],
                            sk_i,
                            sk_u,
                            skill_lv,
                            deploy_counter,
                            t,
                            deploy_cost=base_cost,
                        )
                        ops.append(op)
                        for aop in list(ops):
                            if (
                                aop.alive
                                and aop is not op
                                and aop.hook is not None
                                and not aop.dream_sleeping
                            ):
                                aop.hook.on_ally_deploy(aop, op, sim_rt)
                        # 通用部署全体友方治疗天赋（如末药、Lancet-2，仅清醒时触发）
                        if not op.dream_sleeping:
                            gh_scale = op.talent_profile["deploy_global_heal_scale"]
                            gh_flat = op.talent_profile["deploy_global_heal_flat"]
                            gh = (
                                op.base_atk * gh_scale
                                if gh_scale > 0
                                else (gh_flat if gh_flat > 0 else 0.0)
                            )
                            if gh > 0:
                                for ally in ops:
                                    if ally.alive:
                                        _heal_ally(op, ally, gh)
                        action_log.append(
                            (
                                round(t, 1),
                                f"Deploy {nm}@{tuple(a['location'])} {a['direction']} (dp->{dp:.1f})",
                            )
                        )
                    elif atype == "Retreat":
                        nm = a.get("name")
                        loc = (
                            tuple(a["location"])
                            if a.get("location") is not None
                            else None
                        )
                        tgt_o = next(
                            (
                                o
                                for o in ops
                                if o.alive
                                and (
                                    (nm is not None and o.name == nm)
                                    or (loc is not None and o.pos == loc)
                                )
                            ),
                            None,
                        )
                        if tgt_o is not None:
                            tgt_o.alive = False
                            tgt_o.retreated = True
                            for be in tgt_o.blocked:
                                be["blocked_by"] = None
                            tgt_o.blocked = []
                            refund = math.floor(tgt_o.cost * 0.5)
                            dp = min(cur_max_cost, dp + refund)
                            action_log.append(
                                (
                                    round(t, 1),
                                    f"Retreat {tgt_o.name} (+{refund} dp->{dp:.1f})",
                                )
                            )
                        else:
                            action_log.append(
                                (
                                    round(t, 1),
                                    f"Retreat skip {nm or loc} (not on field)",
                                )
                            )
                    elif atype == "Skill":
                        nm = a.get("name")
                        loc = (
                            tuple(a["location"])
                            if a.get("location") is not None
                            else None
                        )
                        tgt_o = (
                            next((o for o in ops if o.name == nm and o.alive), None)
                            if nm
                            else None
                        )
                        if tgt_o:
                            tgt_o.activate_skill()
                            action_log.append((round(t, 1), f"Skill {nm}"))
                        elif loc is not None:
                            tgt_c = next(
                                (
                                    c
                                    for c in dream_caretakers
                                    if (c["x"], c["y"]) == loc
                                ),
                                None,
                            )
                            if tgt_c:
                                tgt_c["sp"] = 0.0
                                tgt_c["active_t"] = tgt_c["dur"]
                                action_log.append(
                                    (round(t, 1), f"Skill trap_237_hlnpcb@{loc}")
                                )
                    elif atype == "SkillUsage":
                        nm = a.get("name")
                        new_u = a.get("skill_usage", 0)
                        for o in ops:
                            if o.name == nm and o.alive:
                                o.skill_usage = new_u
                        action_log.append((round(t, 1), f"SkillUsage {nm}->{new_u}"))
                    act_idx += 1
                    act_wait_t = 0.0
                else:
                    act_wait_t += dt

        for o in ops:
            if o.is_summon_token and o.auto_revive_time > 0 and not o.retreated:
                if not o.alive:
                    if o._revive_at is None:
                        o._revive_at = t + o.auto_revive_time
                    elif t >= o._revive_at - 1e-9:
                        o.alive = True
                        o.dead = False
                        o.hp = o.max_hp
                        o.sp = 0.0
                        o.atk_cd = 0.0
                        o._revive_at = None
                else:
                    o._revive_at = None
        alive_ops = [o for o in ops if o.alive]

        # Dream sleep tiles & Caretaker traps (dynamically parameterized from stage_meta & enemy_10092_hlslp*)
        for ct in dream_caretakers:
            if ct["sleeping"]:
                if sleep_ct_inc > 0:
                    ct["dream_sp"] = max(0.0, ct["dream_sp"] + sleep_ct_inc * dt)
                if ct["dream_sp"] >= sleep_ct_max_sp - 1e-9:
                    ct["sleeping"] = False
                    ct["dream_sp"] = sleep_ct_max_sp
                    ct["sp"] = ct["sp_cost"]
            elif ct["active_t"] > 0:
                ct["active_t"] = max(0.0, ct["active_t"] - dt)
                for aop in alive_ops:
                    if aop.pos in ct["tiles"]:
                        if aop.dream_sleeping:
                            aop.dream_sp += ct["sleeper_sp_rate"] * dt
                        elif aop.sp_type == "INCREASE_WITH_TIME" and not aop.sk_active:
                            aop.sp = min(aop.sp_cost, aop.sp + ct["ally_sp_rate"] * dt)
            else:
                ct["sp"] = min(ct["sp_cost"], ct["sp"] + 1.0 * dt)

        for aop in alive_ops:
            if aop.dream_sleeping:
                aop.dream_sp = max(0.0, aop.dream_sp + sleep_op_inc * dt)
                if aop.dream_sp >= sleep_op_max_sp - 1e-9:
                    aop.dream_sleeping = False
                    aop.dream_sp = sleep_op_max_sp
                    aop.hp = aop.max_hp
                    aop.sp = aop.sp_cost

        # “冰淇淋机”：友方状态下周期回复周围干员技力
        for machine in ice_cream_machines:
            if not machine["friendly"]:
                continue
            machine["hp"] = min(
                machine["max_hp"], machine["hp"] + machine["regen"] * dt
            )
            machine["next_sp_t"] -= dt
            if machine["next_sp_t"] <= 1e-9:
                machine["next_sp_t"] += machine["interval"]
                for aop in alive_ops:
                    if (
                        aop.pos in machine["tiles"]
                        and not aop.dream_sleeping
                        and not aop.sk_active
                        and aop.sp_type == "INCREASE_WITH_TIME"
                    ):
                        aop.sp = min(aop.sp_cost, aop.sp + machine["sp"])

        active_enemies = [
            e for e in spawns if e["alive"] and not e["dead"] and not e["leaked"]
        ]
        visible_enemies = [
            e for e in active_enemies if not e["hidden"] and _op_targetable(e)
        ]
        sim_rt.alive_ops = alive_ops
        sim_rt.visible_enemies = visible_enemies
        sim_rt.t = t
        sim_rt.dt = dt

        # Update operators & SP
        for o in alive_ops:
            o.t_elapsed = t - o.t_deploy
            if o.huang_lock_t > 0:
                o.huang_lock_t = max(0.0, o.huang_lock_t - dt)
            if o.sbell_self_freeze_t > 0:
                o.sbell_self_freeze_t = max(0.0, o.sbell_self_freeze_t - dt)
            if o.cold_t > 0:
                o.cold_t = max(0.0, o.cold_t - dt)
            if o.freeze_t > 0:
                o.freeze_t = max(0.0, o.freeze_t - dt)
            if o.barrier_t > 0:
                o.barrier_t = max(0.0, o.barrier_t - dt)
            if o.sakiko_fever_t > 0:
                o.sakiko_fever_t = max(0.0, o.sakiko_fever_t - dt)
            if o.kalts2_hot_t > 0:
                o.kalts2_hot_t = max(0.0, o.kalts2_hot_t - dt)
                o.hp = min(o.max_hp, o.hp + o.kalts2_hot_rate * dt)

            if o.bubble_break_t >= 0:
                o.bubble_break_t -= dt
                if o.bubble_break_t <= 0:
                    o.bubble_break_t = -1.0
                    bsrc = o.bubble_src
                    o.bubble_protect = 0.0
                    o.bubble_src = None
                    if bsrc is not None and bsrc.alive and bsrc.hook is not None:
                        bsrc.hook.on_bubble_break(bsrc, o, sim_rt)
            if o.dream_sleeping:
                continue

            if o.hook is not None:
                o.hook.on_tick(o, sim_rt, dt)

            sp = o.skill_profile
            if o.sk_active:
                # 执旗手持续回费与附带治疗（桃金娘、极境、琴柳等通用）
                if sp["bearer_dp_total"] > 0 and o.dur > 0:
                    dp = min(cur_max_cost, dp + (sp["bearer_dp_total"] / o.dur) * dt)
                if sp["bearer_heal_scale"] > 0:
                    o.bearer_heal_t += dt
                    h_itv = max(0.2, float(o.bb.get("interval", 1.0)))
                    if o.bearer_heal_t >= h_itv - 1e-9:
                        o.bearer_heal_t -= h_itv
                        inj = [
                            a
                            for a in alive_ops
                            if a.pos in o.current_range() and a.hp < a.max_hp - 1e-6
                        ]
                        if inj:
                            inj.sort(key=lambda a: a.hp / a.max_hp)
                            _heal_ally(
                                o,
                                inj[0],
                                o.eff_atk(alive_ops) * sp["bearer_heal_scale"],
                            )

                # 技能期自身持续回血（如角峰 S1、蛇屠箱 S2、宴 S1）
                if sp["hp_regen_flat"] > 0:
                    o.hp = min(o.max_hp, o.hp + sp["hp_regen_flat"] * dt)
                if sp["hp_regen_ratio"] > 0:
                    o.hp = min(o.max_hp, o.hp + o.max_hp * sp["hp_regen_ratio"] * dt)

                if o.dur > 0 or sp["passive_mode"] in ("deploy_timed", "deploy_decay"):
                    o.sk_rem -= dt
                    if o.sk_rem <= 1e-9:
                        o.deactivate_skill()
            else:
                sp_aura = _sp_aura_for(o, alive_ops)
                if o.sp_type == "INCREASE_WITH_TIME" and o.skill_type != "PASSIVE":
                    if o.max_charges > 1:
                        if o.charges < o.max_charges:
                            o.sp += (1.0 + sp_aura) * dt
                            if o.sp >= o.sp_cost - 1e-9:
                                o.charges += 1
                                o.sp = 0.0
                    else:
                        o.sp = min(o.sp_cost, o.sp + (1.0 + sp_aura) * dt)
                        if o.sp >= o.sp_cost - 1e-9:
                            can_trigger = o.skill_type == "AUTO" or (
                                o.skill_type == "MANUAL"
                                and o.skill_usage == 1
                                and (
                                    (not strict_daemon_manual)
                                    or (act_idx >= len(actions))
                                    or (
                                        o.profession == "PIONEER"
                                        and sp.get("bearer_dp_total", 0.0) > 0
                                    )
                                )
                            )
                            if sp["instant_dp"] > 0 and can_trigger:
                                if o.skill_type == "MANUAL":
                                    o.blind_delay += dt
                                    ready_now = o.blind_delay >= click_delay - 1e-9
                                else:
                                    ready_now = True
                                if ready_now:
                                    o.blind_delay = 0.0
                                    dp = min(cur_max_cost, dp + sp["instant_dp"])
                                    o.sp = 0.0
                                    o.sk_activations += 1
                                    if sp["instant_aoe_dmg"]:
                                        aoe_rng = o.skill_range or o.base_range
                                        aoe_atk = o.eff_atk(alive_ops) * sp["atk_scale"]
                                        aoe_hits = (
                                            2 if "两次" in sp["desc"] else sp["hits"]
                                        )
                                        for e2 in visible_enemies:
                                            if (
                                                int(round(e2["x"])),
                                                int(round(e2["y"])),
                                            ) in aoe_rng:
                                                for _ in range(aoe_hits):
                                                    d_aoe = arts_damage(
                                                        aoe_atk,
                                                        effective_enemy_resistance(e2),
                                                    )
                                                    e2["hp"] -= d_aoe
                                                    o.dmg_dealt += d_aoe
                                                if sp["instant_aoe_stun"] > 0:
                                                    e2["stun_t"] = max(
                                                        e2["stun_t"],
                                                        sp["instant_aoe_stun"],
                                                    )
                            elif sp["instant_self_heal_ratio"] > 0 and can_trigger:
                                if o.skill_type == "MANUAL":
                                    o.blind_delay += dt
                                    ready_now = o.blind_delay >= click_delay - 1e-9
                                else:
                                    ready_now = True
                                if ready_now:
                                    o.blind_delay = 0.0
                                    o.activate_skill()
                            elif (
                                o.skill_type == "AUTO"
                                and sp["guardian_auto_heal"] is None
                                and not sp["charge_next_heal"]
                                and not sp["charge_next_attack"]
                                and o.dur != 0.0
                            ):
                                o.activate_skill()
                            elif o.skill_type == "MANUAL" and o.skill_usage == 1:
                                in_daemon = act_idx >= len(actions)
                                if (
                                    (not strict_daemon_manual)
                                    or in_daemon
                                    or (
                                        o.profession == "PIONEER"
                                        and sp.get("bearer_dp_total", 0.0) > 0
                                    )
                                ):
                                    o.blind_delay += dt
                                    if o.blind_delay >= click_delay - 1e-9:
                                        o.blind_delay = 0.0
                                        o.activate_skill()
                        else:
                            o.blind_delay = 0.0

            # 通用守护者自动触发治疗技能（如塞雷娅 S1/S2、临光 S1、古米 S1、吽 S1）
            g_mode = sp["guardian_auto_heal"]
            if g_mode is not None:
                ready_heal = (
                    o.charges > 0 if o.max_charges > 1 else o.sp >= o.sp_cost - 1e-9
                )
                if ready_heal:
                    h_rng = o.skill_range or o.base_range
                    if g_mode == "single_half":
                        injured = [
                            a
                            for a in alive_ops
                            if a.pos in h_rng and a.hp < a.max_hp * 0.5 - 1e-6
                        ]
                    else:
                        injured = [
                            a
                            for a in alive_ops
                            if a.pos in h_rng and a.hp < a.max_hp - 1e-6
                        ]
                    if injured:
                        amt = o.eff_atk(alive_ops) * sp["heal_scale"]
                        if g_mode == "aoe":
                            for a in injured:
                                _heal_ally(o, a, amt)
                        else:
                            injured.sort(key=lambda a: a.hp / a.max_hp)
                            _heal_ally(o, injured[0], amt)
                        if o.max_charges > 1:
                            o.charges -= 1
                        else:
                            o.sp = 0.0
                        o.sk_activations += 1

        # Update enemies
        for e in active_enemies:
            if e.get("snipe_state") is not None:
                ss = e["snipe_state"]
                ss["since_fire"] += dt
                if ss["load_rem"] > 0:
                    ss["load_rem"] = max(0.0, ss["load_rem"] - dt)
                    if ss["load_rem"] <= 1e-9:
                        ss["ammo"] = 1
                ss["talent_t"] -= dt
                if ss["talent_t"] <= 1e-9:
                    ss["talent_t"] += max(
                        0.5, float(e["sniping_cfg"].get("trigger_interval", 8.0) or 8.0)
                    )
                    if (
                        ss["ammo"] <= 0
                        and ss["load_rem"] <= 0
                        and ss["since_fire"] >= ss["lockout"] - 1e-9
                    ):
                        ss["load_rem"] = float(
                            e["sniping_cfg"].get("reload", 10.0) or 10.0
                        )
                e["sniping_reload_t"] = ss["load_rem"]
            elif e.get("sniping_reload_t", 0.0) > 0:
                e["sniping_reload_t"] = max(0.0, e["sniping_reload_t"] - dt)
            if e["invincible_t"] > 0:
                e["invincible_t"] = max(0.0, e["invincible_t"] - dt)
            for k in (
                "res_debuff_t",
                "cold_t",
                "freeze_t",
                "sluggish_t",
                "stun_t",
                "levitate_t",
            ):
                if e[k] > 0:
                    e[k] = max(0.0, e[k] - dt)
            if not e["hidden"]:
                if e["drain"] > 0 and e["invincible_t"] <= 0:
                    e["hp"] -= e["drain"] * dt
                if e["regen"] > 0:
                    e["hp"] = min(e["max_hp"], e["hp"] + e["regen"] * dt)

                for o in alive_ops:
                    if o.hook is not None and not o.dream_sleeping:
                        o.hook.on_enemy_tick(o, e, sim_rt, dt)

                if e["hp"] <= 0:
                    e["dead"] = True
                    e["alive"] = False
                    if e["blocked_by"]:
                        if e in e["blocked_by"].blocked:
                            e["blocked_by"].blocked.remove(e)
                        e["blocked_by"] = None
                    kills += 1 if e.get("count_in_total", True) else 0
                    if ctx.kill_to_add_cost > 0:
                        dp = min(cur_max_cost, dp + ctx.kill_to_add_cost)
                    _on_enemy_killed(e, alive_ops, t)
                    continue

            if e["blocked_by"] is not None:
                bop = e["blocked_by"]
                if (
                    (not bop.alive)
                    or (bop.current_block() < len(bop.blocked))
                    or e["levitate_t"] > 0
                    or e["hidden"]
                ):
                    if e in bop.blocked:
                        bop.blocked.remove(e)
                    e["blocked_by"] = None

            if (
                not e["hidden"]
                and not e["unblockable"]
                and e["blocked_by"] is None
                and e["motion"] == "WALK"
                and e["levitate_t"] <= 0
            ):
                for o in alive_ops:
                    if (
                        not o.dream_sleeping
                        and o.position == "MELEE"
                        and len(o.blocked) < o.current_block()
                    ):
                        if math.hypot(e["x"] - o.x, e["y"] - o.y) <= 0.45:
                            e["blocked_by"] = o
                            o.blocked.append(e)
                            break

            if (
                e["blocked_by"] is None
                and e["stun_t"] <= 0
                and e["freeze_t"] <= 0
                and e["levitate_t"] <= 0
                and e.get("beam_t", 0.0) <= 0
                and e.get("spd", 1.0) > 0
                and e.get("sniping_reload_t", 0.0) <= 0
                and not (
                    e.get("snipe_state") is not None and e["snipe_state"]["ammo"] <= 0
                )
            ):
                spd_mul = 1.0
                for o in alive_ops:
                    if o.hook is not None and not o.dream_sleeping:
                        spd_mul *= o.hook.modify_enemy_speed(o, e, sim_rt)
                if e["sluggish_t"] > 0:
                    spd_mul *= 0.2
                eff_spd = max(0.01, e["spd"] * spd_mul)
                rem_dt = dt
                while rem_dt > 1e-9 and e["seg_i"] < len(e["segs"]):
                    kind, u, v, val = e["segs"][e["seg_i"]]
                    if kind in ("WAIT", "WAIT_HIDDEN"):
                        need = val - e["seg_prog"]
                        if rem_dt >= need:
                            rem_dt -= need
                            e["seg_i"] += 1
                            e["seg_prog"] = 0.0
                        else:
                            e["seg_prog"] += rem_dt
                            rem_dt = 0.0
                    elif kind == "DISAPPEAR":
                        e["hidden"] = True
                        e["seg_i"] += 1
                        e["seg_prog"] = 0.0
                    elif kind == "APPEAR":
                        e["hidden"] = False
                        e["x"], e["y"] = float(v[0]), float(v[1])
                        e["seg_i"] += 1
                        e["seg_prog"] = 0.0
                    elif kind == "MOVE":
                        dist_step = eff_spd * rem_dt
                        need_dist = val - e["seg_prog"]
                        if dist_step >= need_dist:
                            rem_dt -= need_dist / eff_spd
                            e["x"], e["y"] = float(v[0]), float(v[1])
                            e["rem_dist"] = max(0.0, e["rem_dist"] - need_dist)
                            e["seg_i"] += 1
                            e["seg_prog"] = 0.0
                        else:
                            e["seg_prog"] += dist_step
                            frac = e["seg_prog"] / val
                            e["x"] = u[0] + (v[0] - u[0]) * frac
                            e["y"] = u[1] + (v[1] - u[1]) * frac
                            e["rem_dist"] = max(0.0, e["rem_dist"] - dist_step)
                            rem_dt = 0.0
                if e["seg_i"] >= len(e["segs"]):
                    e["leaked"] = True
                    e["alive"] = False
                    if e.get("count_in_total", True):
                        leaks += 1
                        life -= e["lp"]
                    leaked_list.append(
                        (round(t, 1), e["name"], e["end"], round(e["hp"], 1))
                    )

        # Active Originium (tile_infection): buff ground enemies passing over it
        if ctx.infection_tiles:
            for e in spawns:
                if not e["alive"] or e["dead"] or e["leaked"] or e["hidden"]:
                    continue
                if e.get("motion") != "FLY" and not e.get("_tile_infected"):
                    ex, ey = round(e["x"]), round(e["y"])
                    inf = ctx.infection_tiles.get((ex, ey))
                    if (
                        inf is not None
                        and abs(e["x"] - ex) <= 0.5
                        and abs(e["y"] - ey) <= 0.5
                    ):
                        e["_tile_infected"] = True
                        e["atk"] = e["atk"] * (1.0 + inf["atk"])
                        e["bat"] = e["bat"] / (1.0 + inf["attack_speed"] / 100.0)
                        e["drain"] = e.get("drain", 0.0) + inf["damage"]

        for st in dream_statues:
            if st["gone"]:
                continue
            if not st["woken"]:
                if st["inc_sp"] > 0:
                    st["sp"] = min(st["max_sp"], st["sp"] + st["inc_sp"] * dt)
                if st["sp"] >= st["max_sp"] - 1e-9:
                    st["woken"] = True
                    st["grant_t"] = t + 0.53
                    st["exit_t"] = t + 1.03
            else:
                if (
                    not st["granted"]
                    and st["grant_t"] is not None
                    and t >= st["grant_t"] - 1e-9
                ):
                    dp = min(cur_max_cost, dp + st["cost_bonus"])
                    char_limit += st["limit_bonus"]
                    st["granted"] = True
                    action_log.append(
                        (
                            round(t, 1),
                            f"Statue({st['x']},{st['y']}) awake: dp+{st['cost_bonus']:.0f}->{dp:.1f}, limit+{st['limit_bonus']}->{char_limit}",
                        )
                    )
                if st["exit_t"] is not None and t >= st["exit_t"] - 1e-9:
                    st["gone"] = True

        for caster in active_enemies:
            csc = caster.get("circle_shield_cfg")
            if not csc or not caster.get("alive") or caster.get("dead"):
                continue
            caster["shield_cd"] -= dt
            guard_sh = 0
            while caster["shield_cd"] <= 1e-9 and guard_sh < 4:
                caster["shield_cd"] += csc["interval"]
                guard_sh += 1
                for e2 in active_enemies:
                    if (
                        not e2.get("alive")
                        or e2.get("dead")
                        or e2.get("leaked")
                        or e2 is caster
                        or e2.get("circle_shield_cfg") is not None
                        or str(e2.get("key", "")).startswith("enemy_10092_hlslp")
                    ):
                        continue
                    if (
                        math.hypot(e2["x"] - caster["x"], e2["y"] - caster["y"])
                        <= csc["radius"] + 1e-6
                    ):
                        cap = float(e2["max_hp"]) * csc["max_rate"]
                        cur_bar = float(e2.get("barrier_hp", 0.0) or 0.0)
                        add_b = min(
                            float(e2["max_hp"]) * csc["add_rate"],
                            max(0.0, cap - cur_bar),
                        )
                        if add_b > 0:
                            e2["barrier_hp"] = cur_bar + add_b

        reveal_ranges = []
        for ro in alive_ops:
            if ro.dream_sleeping or ro.profession == "TOKEN":
                continue
            if ro.sk_active and "失去隐匿效果" in str(
                ro.skill_profile.get("desc") or ""
            ):
                reveal_ranges.append(ro.current_range())
        for e in spawns:
            e["_revealed_now"] = (
                bool(
                    reveal_ranges
                    and (int(round(e["x"])), int(round(e["y"])))
                    in set().union(*reveal_ranges)
                )
                if reveal_ranges
                else False
            )

        if tick_hook is not None:
            pre_dead = sum(
                1 for e in spawns if e["dead"] and e.get("count_in_total", True)
            )
            hook_state.update(
                {
                    "t": t,
                    "dt": dt,
                    "ctx": ctx,
                    "spawns": spawns,
                    "ops": ops,
                    "alive_ops": [o for o in ops if o.alive],
                    "deaths": deaths,
                    "kills": kills,
                    "leaks": leaks,
                }
            )
            tick_hook(hook_state)
            post_dead = sum(
                1 for e in spawns if e["dead"] and e.get("count_in_total", True)
            )
            if post_dead > pre_dead:
                delta_kills = post_dead - pre_dead
                kills += delta_kills
                if ctx.kill_to_add_cost > 0:
                    dp = min(
                        cur_max_cost, dp + ctx.kill_to_add_cost * float(delta_kills)
                    )

        # 即时消耗型关卡预置装置（如爆破装置）若未被 tick_hook 显式消耗，本帧结束后自动离场不占部署位
        for o in ops:
            if o.alive and o.instant_consume:
                o.alive = False
                o.retreated = True

        visible_enemies = [
            e
            for e in spawns
            if e["alive"]
            and not e["hidden"]
            and not e["dead"]
            and not e["leaked"]
            and e["invincible_t"] <= 0
        ]
        alive_ops = [o for o in ops if o.alive]

        # Originium Ice Crystal periodic cold pulse (range & cold_dur from stage_meta)
        if frost_crystals:
            for fc in frost_crystals:
                if t >= fc["next_t"] - 1e-9:
                    fc["next_t"] += fc["cd"]
                    for aop in alive_ops:
                        if aop.alive and aop.pos in fc["tiles"]:
                            aop.apply_cold(fc["cold_dur"])

        # Dynamic tile-destruction skills (e.g. FrostNova IceShield):
        # Conservative worst-case: prioritize destroying tiles occupied by deployed operators within Chebyshev <= 2.5
        for e in visible_enemies:
            cfg = e.get("ice_shield_cfg")
            if not cfg:
                continue
            e["ice_shield_cd"] -= dt
            if e["ice_shield_cd"] <= 1e-9:
                e["ice_shield_cd"] = cfg["cd"]
                victims = [
                    aop
                    for aop in alive_ops
                    if aop.alive
                    and max(abs(aop.x - e["x"]), abs(aop.y - e["y"])) <= 2.5
                ]
                for aop in victims[: cfg["max_cnt"]]:
                    aop.hp = 0.0
                    aop.alive = False
                    for be in spawns:
                        if be["blocked_by"] is aop:
                            be["blocked_by"] = None
                    deaths.append(
                        (
                            round(t, 1),
                            aop.name,
                            f"{e['name']}(掀地板)",
                            (round(e["x"], 1), round(e["y"], 1)),
                        )
                    )
                if victims:
                    alive_ops = [o for o in ops if o.alive]

        # Healing Rune tiles (tile_healing): periodic % max HP recovery
        if ctx.healing_tiles:
            for aop in alive_ops:
                ratio = ctx.healing_tiles.get((aop.x, aop.y))
                if ratio and aop.alive and aop.hp > 0:
                    aop.hp = min(aop.max_hp, aop.hp + aop.max_hp * ratio * dt)

        # Operator attacks & heals (unified data-driven engine + incremental hooks)
        sim_rt.alive_ops = alive_ops
        sim_rt.visible_enemies = visible_enemies
        for o in alive_ops:
            if o.profession == "TOKEN":
                continue
            if (
                o.dream_sleeping
                or o.sbell_self_freeze_t > 0
                or o.freeze_t > 0
                or o.chant > 0
            ):
                continue
            sp = o.skill_profile
            if o.sub_prof == "bearer" and o.sk_active:
                continue
            if o.sub_prof == "phalanx" and not o.sk_active:
                continue
            if o.sk_active and sp["stop_attack"] and not sp["heal_mode"]:
                continue

            o.atk_cd = max(0.0, o.atk_cd - dt)
            rng = o.current_range()
            atk_val = o.eff_atk(alive_ops)
            interval = o.eff_bat() / (o.eff_aspd(alive_ops) / 100.0)

            if o.hook is not None and o.hook.on_pre_attack_tick(
                o, sim_rt, dt, rng, atk_val, interval
            ):
                continue

            if o.atk_cd > 1e-9:
                continue

            if o.hook is not None and o.hook.custom_attack(
                o, sim_rt, rng, atk_val, interval
            ):
                continue

            # 1. 咒愈师（incantationmedic）：法伤攻击敌人并将 50% 伤害转化为对范围内血量最低友方的治疗
            if o.sub_prof == "incantationmedic":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    in_r.sort(key=_target_sort_key)
                    max_t = max(1, sp["max_targets"]) if o.sk_active else 1
                    sc = sp["atk_scale"] if o.sk_active else 1.0
                    total_d = 0.0
                    for tgt in in_r[:max_t]:
                        d = arts_damage(
                            atk_val * sc,
                            effective_enemy_resistance(
                                tgt, o.talent_profile["res_pen_fixed"]
                            ),
                        )
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                        total_d += d
                    if total_d > 0:
                        inj = [
                            a
                            for a in alive_ops
                            if a.pos in rng and a.hp < a.max_hp - 1e-6
                        ]
                        if inj:
                            inj.sort(key=lambda a: a.hp / a.max_hp)
                            _heal_ally(o, inj[0], total_d * 0.5)
                    o.atk_cd = interval
                continue

            # 2. 疗愈师（如遥）技能期间改为治疗；部分技能会按实际治疗量造成范围法伤
            if o.sub_prof == "blessing" and o.sk_active:
                injured = [
                    a for a in alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6
                ]
                if injured:
                    injured.sort(key=lambda a: a.hp / a.max_hp)
                    heal_cnt = max(
                        1,
                        (sp["max_targets"] if sp["max_targets"] > 0 else 1)
                        + sp["extra_heal_targets"],
                    )
                    for a in injured[:heal_cnt]:
                        amount = atk_val * sp["heal_scale"]
                        actual = min(a.max_hp - a.hp, amount)
                        _heal_ally(o, a, amount)
                        if (
                            actual > 0
                            and sp["heal_damage_scale"] > 0
                            and sp["heal_damage_radius"] > 0
                            and sp["heal_damage_targets"] > 0
                        ):
                            victims = [
                                e2
                                for e2 in visible_enemies
                                if math.hypot(a.x - e2["x"], a.y - e2["y"])
                                <= sp["heal_damage_radius"] + 1e-6
                            ]
                            victims.sort(key=lambda e2: e2["rem_dist"])
                            for e2 in victims[: sp["heal_damage_targets"]]:
                                d = arts_damage(
                                    actual * sp["heal_damage_scale"],
                                    effective_enemy_resistance(e2),
                                )
                                e2["hp"] -= d
                                o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            # 3. 医疗职业与治疗模式守护者（如斑点 S1、临光 S2、吽 S2、古米 S2）
            if o.profession == "MEDIC" or (o.sk_active and sp["heal_mode"]):
                injured = [
                    a for a in alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6
                ]
                if injured:
                    injured.sort(key=lambda a: a.hp / a.max_hp)
                    base_cnt = 3 if o.sub_prof in ("ringhealer", "chainhealer") else 1
                    heal_cnt = base_cnt
                    h_mul = 1.0
                    if sp["charge_next_heal"]:
                        ready_chg = (
                            o.charges > 0
                            if o.max_charges > 1
                            else o.sp >= o.sp_cost - 1e-9
                        )
                        if ready_chg:
                            if o.max_charges > 1:
                                o.charges -= 1
                            else:
                                o.sp = 0.0
                            o.sk_activations += 1
                            h_mul = sp["heal_scale"]
                            heal_cnt = max(
                                base_cnt + sp["extra_heal_targets"],
                                sp["max_targets"] if sp["max_targets"] > 0 else 0,
                            )
                    elif o.sk_active:
                        h_mul = sp["heal_scale"]
                        heal_cnt = max(
                            base_cnt + sp["extra_heal_targets"],
                            sp["max_targets"] if sp["max_targets"] > 0 else 0,
                        )
                    for a in injured[: max(1, heal_cnt)]:
                        _heal_ally(o, a, atk_val * h_mul)
                    o.atk_cd = interval
                continue

            # 4. 通用战斗子职业数据驱动攻击引擎
            can_hit_air = (
                (o.position == "RANGED" and o.sub_prof != "bombarder")
                or o.sub_prof == "lord"
                or (o.sub_prof == "skywalker" and o.sk_active)
            )
            in_r = [
                e
                for e in visible_enemies
                if (can_hit_air or (e["motion"] == "WALK" and e["levitate_t"] <= 0))
                and (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            if o.hook is not None:
                in_r = o.hook.extend_targets(o, sim_rt, rng, in_r)
            if not in_r and not o.blocked:
                continue

            active_max_t = sp["max_targets"] if o.sk_active else 0
            active_extra_t = sp["extra_targets"] if o.sk_active else 0
            if (
                not o.sk_active
                and sp["charge_next_attack"]
                and (
                    (o.max_charges > 1 and o.charges > 0)
                    or (
                        o.max_charges <= 1
                        and o.sp >= o.sp_cost - 1e-9
                        and o.sp_cost > 0
                    )
                )
            ):
                active_max_t = max(active_max_t, sp["max_targets"])
                active_extra_t = max(active_extra_t, sp["extra_targets"])

            is_ranged_hit = False
            if (o.sub_prof == "phalanx" and o.sk_active) or o.sub_prof in (
                "reaper",
                "reaperrange",
                "blastcaster",
                "stalker",
            ):
                tgts = list(in_r)
            elif o.sub_prof == "centurion":
                if o.blocked:
                    tgts = list(o.blocked)
                else:
                    in_r.sort(key=_target_sort_key)
                    tgts = in_r[: max(1, o.current_block())]
            elif o.sub_prof == "fastshot":
                fly = [e for e in in_r if e["motion"] == "FLY"]
                pool = fly if fly else in_r
                pool.sort(key=_target_sort_key)
                t_cnt = max(1 + active_extra_t, active_max_t)
                tgts = pool[:t_cnt]
            elif o.sub_prof == "longrange":
                in_r.sort(
                    key=lambda x: (
                        -float(x.get("taunt_level", 0.0) or 0.0),
                        x["def"],
                        x["rem_dist"],
                    )
                )
                t_cnt = max(1 + active_extra_t, active_max_t)
                tgts = in_r[:t_cnt]
            elif o.sub_prof == "chain":
                in_r.sort(key=_target_sort_key)
                t_cnt = max(3, active_max_t)
                tgts = in_r[:t_cnt]
            else:
                if o.blocked and active_max_t <= 1 and active_extra_t == 0:
                    tgts = [o.blocked[0]]
                elif o.blocked and o.sub_prof != "lord":
                    rem = [e for e in in_r if e not in o.blocked]
                    rem.sort(key=_target_sort_key)
                    t_cnt = max(1 + active_extra_t, active_max_t)
                    tgts = (list(o.blocked) + rem)[:t_cnt]
                else:
                    in_r.sort(key=_target_sort_key)
                    t_cnt = max(1 + active_extra_t, active_max_t)
                    tgts = in_r[:t_cnt]
                    is_ranged_hit = (
                        o.sub_prof == "lord"
                        and not o.blocked
                        and not (o.sk_active and "视为近距离攻击" in sp["desc"])
                    )

            if tgts:
                strike_scale = 1.0
                strike_hits = 1
                strike_atk_bonus = 0.0
                if (
                    not o.sk_active
                    and o.sp_type == "INCREASE_WHEN_ATTACK"
                    and o.sp_cost > 0
                    and o.skill_type != "PASSIVE"
                ):
                    if o.max_charges > 1:
                        if o.charges < o.max_charges:
                            o.sp += 1.0
                            if o.sp >= o.sp_cost - 1e-9:
                                o.charges += 1
                                o.sp = 0.0
                    else:
                        o.sp = min(o.sp_cost, o.sp + 1.0)
                        if o.sp >= o.sp_cost - 1e-9:
                            if o.skill_type == "AUTO" and sp["charge_next_attack"]:
                                o.sp = 0.0
                                o.sk_activations += 1
                                strike_scale = sp["atk_scale"]
                                strike_hits = sp["hits"]
                                strike_atk_bonus = sp["next_attack_atk_mul"]
                                if sp["on_hit_dp"] > 0:
                                    dp = min(cur_max_cost, dp + sp["on_hit_dp"])
                            elif o.skill_type == "AUTO":
                                o.activate_skill()
                if (
                    not o.sk_active
                    and sp["charge_next_attack"]
                    and o.sp_type == "INCREASE_WITH_TIME"
                    and o.sp_cost > 0
                ):
                    if o.max_charges > 1 and o.charges > 0:
                        o.charges -= 1
                        o.sk_activations += 1
                        strike_scale = sp["atk_scale"]
                        strike_hits = sp["hits"]
                        strike_atk_bonus = sp["next_attack_atk_mul"]
                    elif o.max_charges <= 1 and o.sp >= o.sp_cost - 1e-9:
                        o.sp = 0.0
                        o.sk_activations += 1
                        strike_scale = sp["atk_scale"]
                        strike_hits = sp["hits"]
                        strike_atk_bonus = sp["next_attack_atk_mul"]
                elif o.sk_active:
                    strike_scale = sp["atk_scale"]
                    strike_hits = sp["hits"]

                sub_dmg = ctx.sub_prof_dmg_types.get(o.sub_prof)
                dmg_override = sp["dmg_type_override"] if o.sk_active else None
                is_true = dmg_override == "TRUE"
                is_arts = (not is_true) and (
                    dmg_override == "MAGIC"
                    or sub_dmg == "MAGICAL"
                    or o.profession == "CASTER"
                    or (sub_dmg is None and o.sub_prof in LEGACY_ARTS_SUBPROFS)
                    or (o.sub_prof == "phalanx" and o.sk_active)
                    or (o.sub_prof == "artsprotector" and o.sk_active)
                )
                def_pen = o.talent_profile["def_pen_fixed"] + (
                    sp["def_pen_fixed"] if o.sk_active else 0.0
                )
                res_pen = o.talent_profile["res_pen_fixed"] + (
                    sp["res_pen_fixed"] if o.sk_active else 0.0
                )
                ranged_mul = 0.8 if is_ranged_hit else 1.0
                hit_base_atk = (
                    atk_val
                    if strike_atk_bonus == 0.0
                    else (atk_val + o.base_atk * strike_atk_bonus)
                )
                eff_hit_atk = hit_base_atk * ranged_mul * strike_scale

                if o.sub_prof == "bombarder":
                    rad = 1.5 if (o.sk_active and sp["splash_expand"]) else 1.0
                    aftershocks = 1 + (sp["aftershock_add"] if o.sk_active else 0)
                    for tgt in tgts:
                        for e2 in visible_enemies:
                            if (
                                e2["motion"] == "WALK"
                                and math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"])
                                <= rad
                            ):
                                eff_d = max(0.0, e2["def"] - def_pen)
                                d = physical_damage(
                                    eff_hit_atk, eff_d
                                ) + aftershocks * physical_damage(
                                    eff_hit_atk * 0.5, eff_d
                                )
                                e2["hp"] -= d
                                o.dmg_dealt += d
                else:
                    is_splash = o.sub_prof in (
                        "splashcaster",
                        "aoesniper",
                        "siegesniper",
                        "fortress",
                    )
                    splash_rad = 1.5 if (o.sk_active and sp["splash_expand"]) else 1.1
                    for tgt in tgts:
                        for _ in range(strike_hits):
                            if is_splash:
                                for e2 in visible_enemies:
                                    if (
                                        math.hypot(
                                            e2["x"] - tgt["x"], e2["y"] - tgt["y"]
                                        )
                                        <= splash_rad
                                    ):
                                        if is_true:
                                            d = eff_hit_atk
                                        elif is_arts:
                                            d = arts_damage(
                                                eff_hit_atk,
                                                effective_enemy_resistance(e2, res_pen),
                                            )
                                        else:
                                            d = physical_damage(
                                                eff_hit_atk,
                                                max(0.0, e2["def"] - def_pen),
                                            )
                                        e2["hp"] -= d
                                        o.dmg_dealt += d
                            else:
                                if is_true:
                                    d = eff_hit_atk
                                elif is_arts:
                                    d = arts_damage(
                                        eff_hit_atk,
                                        effective_enemy_resistance(tgt, res_pen),
                                    )
                                else:
                                    d = physical_damage(
                                        eff_hit_atk, max(0.0, tgt["def"] - def_pen)
                                    )
                                tgt["hp"] -= d
                                o.dmg_dealt += d
                                if o.sub_prof == "slower":
                                    tgt["sluggish_t"] = max(tgt["sluggish_t"], 0.8)
                                if o.sub_prof in ("reaper", "musha"):
                                    self_h = 50.0 if o.sub_prof == "reaper" else 70.0
                                    o.hp = min(o.max_hp, o.hp + self_h)
                                    o.heal_done += self_h

                if o.sk_active and o.ammo > 0:
                    o.ammo -= 1
                    if o.ammo <= 0:
                        o.deactivate_skill()
                o.atk_cd = interval

        # Awake non-medic operators attack sleeping allies/traps in range to wake them up (act42side)
        if ctx.sleep_tiles:
            for o in alive_ops:
                if (
                    o.dream_sleeping
                    or o.profession in ("MEDIC", "TOKEN")
                    or o.is_temp_blocker
                    or o.atk_cd > 1e-9
                ):
                    continue
                if o.sbell_self_freeze_t > 0 or o.freeze_t > 0 or o.chant > 0:
                    continue
                if o.sub_prof == "phalanx" and not o.sk_active:
                    continue
                rng = o.current_range()
                woke = False
                for ct in dream_caretakers:
                    if ct["sleeping"] and (ct["x"], ct["y"]) in rng:
                        ct["dream_sp"] += 1.0
                        woke = True
                        break
                if not woke:
                    for ally in alive_ops:
                        if (
                            ally is not o
                            and ally.dream_sleeping
                            and (ally.x, ally.y) in rng
                        ):
                            ally.dream_sp += 1.0
                            woke = True
                            break
                if not woke:
                    for st in dream_statues:
                        if (not st["woken"]) and (st["x"], st["y"]) in rng:
                            st["sp"] += 1.0
                            woke = True
                            if st["sp"] >= st["max_sp"] - 1e-9:
                                st["woken"] = True
                                st["grant_t"] = t + 0.53
                                st["exit_t"] = t + 1.03
                            break
                if woke:
                    o.atk_cd = o.eff_bat() / (o.eff_aspd(alive_ops) / 100.0)

        # Clean dead enemies
        for e in spawns:
            if e["alive"] and not e["dead"] and e["hp"] <= 0:
                e["dead"] = True
                e["alive"] = False
                if e["blocked_by"]:
                    if e in e["blocked_by"].blocked:
                        e["blocked_by"].blocked.remove(e)
                    e["blocked_by"] = None
                kills += 1 if e.get("count_in_total", True) else 0
                if ctx.kill_to_add_cost > 0:
                    dp = min(cur_max_cost, dp + ctx.kill_to_add_cost)
                _on_enemy_killed(e, alive_ops, t)

        # Enemy attacks
        visible_enemies = [
            e
            for e in spawns
            if e["alive"]
            and not e["hidden"]
            and not e["dead"]
            and not e["leaked"]
            and _op_targetable(e)
        ]
        alive_ops = [o for o in ops if o.alive]
        for e in visible_enemies:
            if e.get("sniping_reload_t", 0.0) > 0:
                continue
            if e.get("snipe_state") is not None and (
                e["snipe_state"]["ammo"] <= 0 or e["snipe_state"]["load_rem"] > 0
            ):
                continue
            # ForeverEnhance (圣堂剑士: 按技能间隔消耗弹药永久叠加 ATK/SPD，倍率读取黑板 atk_add/move_speed_add)
            if e.get("enhance_cfg") and e["enhance_stacks"] < e["enhance_cfg"]["ammo"]:
                e["enhance_timer"] += dt
                if e["enhance_timer"] >= e["enhance_cfg"]["interval"] - 1e-9:
                    e["enhance_timer"] -= e["enhance_cfg"]["interval"]
                    e["enhance_stacks"] += 1
                    cfg = e["enhance_cfg"]
                    e["atk"] = cfg["base_atk"] * (
                        1.0 + cfg["atk_add"] * e["enhance_stacks"]
                    )
                    e["spd"] = cfg["base_spd"] * (
                        1.0 + cfg["spd_add"] * e["enhance_stacks"]
                    )
            if e["stun_t"] > 0 or e["freeze_t"] > 0 or e["levitate_t"] > 0:
                if e.get("beam_t", 0.0) > 0:
                    e["beam_t"] = 0.0
                    e["beam_tgt"] = None
                    e["beam_cd"] = e["beam_cfg"]["cd"]
                continue
            # DamageOrSp (圣堂布道员: lock target in range for 8s, 2 ticks/s of 0.5*ATK arts dmg + -3 SP/s on dream_sleeping)
            if e.get("beam_cfg"):
                bcfg = e["beam_cfg"]
                if e["beam_t"] > 0:
                    btgt = e["beam_tgt"]
                    in_beam_r = (
                        btgt is not None
                        and btgt.alive
                        and not (btgt.is_flying() and not btgt.dream_sleeping)
                        and (
                            e["blocked_by"] is btgt
                            or math.hypot(e["x"] - btgt.x, e["y"] - btgt.y)
                            <= e["range_r"] + 1e-6
                        )
                    )
                    if not in_beam_r:
                        e["beam_t"] = 0.0
                        e["beam_tgt"] = None
                        e["beam_cd"] = bcfg["cd"]
                    else:
                        e["beam_t"] = max(0.0, e["beam_t"] - dt)
                        if btgt.dream_sleeping:
                            btgt.dream_sp = max(
                                0.0, btgt.dream_sp + bcfg["sp_delta"] * dt
                            )
                        e["beam_tick"] += dt
                        while e["beam_tick"] >= 1.0 - 1e-9 and btgt.alive:
                            e["beam_tick"] -= 1.0
                            att = None if e["invincible_t"] > 0 else e
                            btgt.take_damage(
                                e["atk"] * bcfg["atk_scale"],
                                "MAGIC",
                                alive_ops,
                                attacker=att,
                                reflect_ranged=reflect_ranged,
                            )
                            if not btgt.alive:
                                deaths.append(
                                    (
                                        round(t, 1),
                                        btgt.name,
                                        e["name"] + "(beam)",
                                        (round(e["x"], 1), round(e["y"], 1)),
                                    )
                                )
                                for be in btgt.blocked:
                                    be["blocked_by"] = None
                                btgt.blocked = []
                                e["beam_t"] = 0.0
                                e["beam_tgt"] = None
                                e["beam_cd"] = bcfg["cd"]
                                break
                        if e["beam_t"] <= 1e-9 and e["beam_tgt"] is not None:
                            e["beam_tgt"] = None
                            e["beam_cd"] = bcfg["cd"]
                        continue
                else:
                    e["beam_cd"] = max(0.0, e["beam_cd"] - dt)
                    if e["beam_cd"] <= 1e-9:
                        btgt = None
                        if e["blocked_by"] is not None and e["blocked_by"].alive:
                            btgt = e["blocked_by"]
                        else:
                            cands = [
                                o
                                for o in alive_ops
                                if o.alive
                                and not (o.is_flying() and not o.dream_sleeping)
                                and math.hypot(e["x"] - o.x, e["y"] - o.y)
                                <= e["range_r"] + 1e-6
                            ]
                            if cands:
                                cands.sort(key=lambda x: x.deploy_order, reverse=True)
                                btgt = cands[0]
                        if btgt is not None:
                            e["beam_tgt"] = btgt
                            e["beam_t"] = bcfg["dur"]
                            e["beam_tick"] = 1.0  # first tick immediately on lock
                            continue
            # Dynamic bomb-only ranged drone skill (prefabKey == "bomb", e.g. enemy_1070_iced)
            if e.get("_native_bomb"):
                bcfg = e.get("bomb_cfg") or {
                    "cd": 5.0,
                    "cold_dur": 10.0,
                    "range_r": float(e.get("range_r", 2.5)),
                    "splash_r": 1.5,
                    "dmg_type": "MAGIC",
                }
                e["_bomb_cd"] = max(0.0, e.get("_bomb_cd", bcfg["cd"]) - dt)
                if e["_bomb_cd"] <= 1e-9:
                    bomb_r = float(e.get("skill_range_r", bcfg["range_r"]))
                    cands = [
                        o
                        for o in alive_ops
                        if o.alive
                        and not o.is_flying()
                        and math.hypot(e["x"] - o.x, e["y"] - o.y) <= bomb_r + 1e-6
                    ]
                    if cands:
                        cands.sort(key=lambda x: x.deploy_order, reverse=True)
                        tgt = cands[0]
                        for sop in alive_ops:
                            if (
                                sop.alive
                                and math.hypot(sop.x - tgt.x, sop.y - tgt.y)
                                <= bcfg["splash_r"] + 1e-6
                            ):
                                att = (
                                    e
                                    if (sop is tgt and e["invincible_t"] <= 0)
                                    else None
                                )
                                sop.take_damage(
                                    e["atk"],
                                    bcfg["dmg_type"],
                                    alive_ops,
                                    attacker=att,
                                    reflect_ranged=False,
                                )
                                if sop.alive:
                                    if bcfg["cold_dur"] > 0:
                                        sop.apply_cold(bcfg["cold_dur"])
                                else:
                                    deaths.append(
                                        (
                                            round(t, 1),
                                            sop.name,
                                            e["name"] + "(bomb)",
                                            (round(e["x"], 1), round(e["y"], 1)),
                                        )
                                    )
                                    for be in sop.blocked:
                                        be["blocked_by"] = None
                                    sop.blocked = []
                        e["_bomb_cd"] = bcfg["cd"]
                continue
            e_aspd = 70.0 if e["cold_t"] > 0 else 100.0
            e["atk_cd"] = max(0.0, e["atk_cd"] - dt)
            if e["atk_cd"] > 1e-9:
                continue
            if e.get("prioritize_statues"):
                st_cands = [
                    st
                    for st in dream_statues
                    if (not st["woken"])
                    and (not st["gone"])
                    and math.hypot(e["x"] - st["x"], e["y"] - st["y"])
                    <= max(1.5, e.get("range_r", 1.5)) + 1e-6
                ]
                if st_cands:
                    st0 = min(
                        st_cands,
                        key=lambda s: math.hypot(e["x"] - s["x"], e["y"] - s["y"]),
                    )
                    st0["sp"] += 1.0
                    if st0["sp"] >= st0["max_sp"] - 1e-9:
                        st0["woken"] = True
                        st0["grant_t"] = t + 0.53
                        st0["exit_t"] = t + 1.03
                    e["atk_cd"] = e["bat"] / (e_aspd / 100.0)
                    continue
            targets = []
            if e["blocked_by"] is not None and e["blocked_by"].alive:
                targets = [e["blocked_by"]]
            elif e["ranged"]:
                cands = [
                    o
                    for o in alive_ops
                    if math.hypot(e["x"] - o.x, e["y"] - o.y) <= e["range_r"] + 1e-6
                    and not (
                        e.get("no_air_attack")
                        and o.is_flying()
                        and not o.dream_sleeping
                    )
                    and not getattr(o, "is_temp_blocker", False)
                ]
                cands.sort(key=lambda x: x.deploy_order, reverse=True)
                targets = cands[: max(1, int(e.get("multi_target", 1)))]
            trap_target = None
            if e["blocked_by"] is None and e.get("trap_damage", 0.0) > 0:
                trap_candidates = [
                    machine
                    for machine in ice_cream_machines
                    if machine["friendly"]
                    and math.hypot(e["x"] - machine["x"], e["y"] - machine["y"])
                    <= e["range_r"] + 1e-6
                ]
                if trap_candidates:
                    trap_target = min(
                        trap_candidates,
                        key=lambda machine: math.hypot(
                            e["x"] - machine["x"], e["y"] - machine["y"]
                        ),
                    )
            if trap_target is not None:
                trap_target["hp"] -= e["atk"] + e["trap_damage"]
                e["atk_cd"] = e["bat"] / (e_aspd / 100.0)
                if trap_target["hp"] <= 0:
                    trap_target["friendly"] = False
                    for aop in alive_ops:
                        if aop.pos not in trap_target["tiles"]:
                            continue
                        aop.take_damage(
                            trap_target["blast_damage"],
                            "MAGIC",
                            alive_ops,
                            attacker=None,
                            reflect_ranged=False,
                        )
                        aop.freeze_t = max(aop.freeze_t, trap_target["stun"])
                        if not aop.alive:
                            deaths.append(
                                (
                                    round(t, 1),
                                    aop.name,
                                    e["name"] + "(capture)",
                                    (trap_target["x"], trap_target["y"]),
                                )
                            )
                            for be in aop.blocked:
                                be["blocked_by"] = None
                            aop.blocked = []
                continue
            if targets:
                dmg_atk = e["atk"] * float(e.get("atk_mul_next", 1.0))
                e["atk_mul_next"] = 1.0
                for tgt_op in targets:
                    if not tgt_op.alive:
                        continue
                    if e.get("splash_r", 0.0) > 0:
                        sr = e["splash_r"]
                        splash_ops = [
                            a
                            for a in alive_ops
                            if a.alive
                            and abs(a.x - tgt_op.x) <= sr + 1e-6
                            and abs(a.y - tgt_op.y) <= sr + 1e-6
                        ]
                        for sop in splash_ops:
                            att = (
                                e
                                if (sop is tgt_op and e["invincible_t"] <= 0)
                                else None
                            )
                            sop.take_damage(
                                dmg_atk,
                                e["dmg_type"],
                                alive_ops,
                                attacker=att,
                                reflect_ranged=reflect_ranged,
                            )
                            if not sop.alive:
                                deaths.append(
                                    (
                                        round(t, 1),
                                        sop.name,
                                        e["name"]
                                        + ("(splash)" if sop is not tgt_op else ""),
                                        (round(e["x"], 1), round(e["y"], 1)),
                                    )
                                )
                                for be in sop.blocked:
                                    be["blocked_by"] = None
                                sop.blocked = []
                    else:
                        att = None if e["invincible_t"] > 0 else e
                        _ice_mul = (
                            float(e.get("frozen_atk_scale", 1.0))
                            if tgt_op.freeze_t > 0
                            else 1.0
                        )
                        eff_dmg_atk = dmg_atk * _ice_mul
                        dealt_dmg = tgt_op.take_damage(
                            eff_dmg_atk,
                            e["dmg_type"],
                            alive_ops,
                            attacker=att,
                            reflect_ranged=reflect_ranged,
                        )
                        if (
                            dealt_dmg > 0
                            and e.get("dp_steal", 0.0) > 0
                            and tgt_op.profession not in ("TOKEN", "TRAP")
                            and not getattr(tgt_op, "is_temp_blocker", False)
                        ):
                            dp = max(0.0, dp - e["dp_steal"])
                        cold_cfg = e.get("cold_attack_cfg")
                        if tgt_op.alive and cold_cfg:
                            e["_atk_cnt"] = e.get("_atk_cnt", 0) + 1
                            if e["_atk_cnt"] % cold_cfg["every"] == 0:
                                tgt_op.apply_cold(cold_cfg["cold_dur"])
                        if not tgt_op.alive:
                            deaths.append(
                                (
                                    round(t, 1),
                                    tgt_op.name,
                                    e["name"],
                                    (round(e["x"], 1), round(e["y"], 1)),
                                )
                            )
                            for be in tgt_op.blocked:
                                be["blocked_by"] = None
                            tgt_op.blocked = []
                e["atk_cd"] = e["bat"] / (e_aspd / 100.0)
                if e.get("snipe_state") is not None:
                    e["snipe_state"]["ammo"] = max(0, e["snipe_state"]["ammo"] - 1)
                    e["snipe_state"]["since_fire"] = 0.0
                    e["atk_cd"] = 0.5
                if e["hp"] <= 0 and not e["dead"]:
                    e["dead"] = True
                    e["alive"] = False
                    if e["blocked_by"]:
                        if e in e["blocked_by"].blocked:
                            e["blocked_by"].blocked.remove(e)
                        e["blocked_by"] = None
                    kills += 1 if e.get("count_in_total", True) else 0
                    if ctx.kill_to_add_cost > 0:
                        dp = min(cur_max_cost, dp + ctx.kill_to_add_cost)
                    _on_enemy_killed(e, alive_ops, t)

        if kills + leaks == total_enemies:
            break
        t += dt

    res = {
        "cm": cm,
        "skill_lv": skill_lv,
        "t_end": round(t, 1),
        "total": total_enemies,
        "kills": kills,
        "leaks": leaks,
        "life": life,
        "leaked_list": leaked_list,
        "deaths": [
            d
            for d in deaths
            if not any(
                o.name == d[1] and (o.is_summon_token or o.is_temp_blocker) for o in ops
            )
        ],
        "all_actions_done": (act_idx == len(actions)),
        "action_log": action_log,
        "extra": hook_state["extra"],
        "op_stats": [
            {
                "name": o.name,
                "pos": o.pos,
                "min_hp": round(o.min_hp, 1),
                "max_hp": round(o.max_hp, 1),
                "min_pct": round(o.min_hp_pct * 100, 1),
                "hits": o.hits_taken,
                "dmg": round(o.dmg_dealt, 0),
                "heal": round(o.heal_done, 0),
                "sk_act": o.sk_activations,
                "dead": o.dead,
                "ego": o.hsgma_ego_triggered,
                "sbell_rev": o.sbell_revive_used,
                "sim_mode": o.sim_mode,
                "is_summon_token": o.is_summon_token,
                "is_temp_blocker": o.is_temp_blocker,
            }
            for o in ops
        ],
        "sim_modes": {
            "data": sorted({o.name for o in ops if o.sim_mode == "data"}),
            "data+hook": sorted({o.name for o in ops if o.sim_mode == "data+hook"}),
        },
    }
    if verbose:
        mode = f"{'CM' if cm else 'Normal'} Lv{skill_lv} (lag={action_lag}s, click={click_delay}s)"
        print(
            f"=== {mode}: kills={kills}/{total_enemies} leaks={leaks} deaths={len(deaths)} t={t:.1f}s done={res['all_actions_done']} ==="
        )
        if leaked_list:
            print("  LEAKED:", leaked_list)
        if deaths:
            print("  DEATHS:", deaths)
        for st in res["op_stats"]:
            print(
                f"  {st['name']:<8}@{str(st['pos']):<6} [{st['sim_mode']:<9}]: minHP={st['min_hp']:6.1f}/{st['max_hp']:6.1f} "
                f"({st['min_pct']:5.1f}%) hits={st['hits']:3d} dmg={st['dmg']:7.0f} heal={st['heal']:6.0f} sk={st['sk_act']:2d}"
            )
    return res


def run_stress_matrix(
    ctx,
    maa_json,
    *,
    lags=(0.0, 1.0, 1.5),
    prefer_rights=(True, False),
    click_delay=0.0,
    cm_stat_mul=1.0,
    cms=(False, True),
    enemy_modifier=None,
    apply_runes="auto",
    ranged_pad=0.0,
    tick_hook=None,
    max_t=360.0,
    forbid_revive=True,
):
    """标准四档 × 延迟 × 寻路偏好压力测试矩阵，返回 (all_pass, results)。"""
    all_pass = True
    results = []
    for pr in prefer_rights:
        for lag in lags:
            for cm in cms:
                for slv in (7, 4):
                    r = run_sim(
                        ctx,
                        maa_json,
                        cm=cm,
                        skill_lv=slv,
                        cm_stat_mul=cm_stat_mul,
                        enemy_modifier=enemy_modifier,
                        apply_runes=apply_runes,
                        ranged_pad=ranged_pad,
                        tick_hook=tick_hook,
                        action_lag=lag,
                        click_delay=click_delay,
                        prefer_right=pr,
                        max_t=max_t,
                    )
                    real_stats = [
                        st
                        for st in r["op_stats"]
                        if not st.get("is_summon_token")
                        and not st.get("is_temp_blocker")
                    ]
                    min_st = (
                        min(real_stats, key=lambda x: x["min_pct"])
                        if real_stats
                        else {"min_pct": 100.0, "name": "-"}
                    )
                    rev = any(st["sbell_rev"] or st["ego"] for st in real_stats)
                    ok = (
                        r["kills"] == r["total"]
                        and r["leaks"] == 0
                        and len(r["deaths"]) == 0
                        and r["all_actions_done"]
                        and (not forbid_revive or not rev)
                    )
                    if not ok:
                        all_pass = False
                    tag = f"{'R' if pr else 'L'} {'CM' if cm else 'N '} Lv{slv} lag={lag:.1f}s"
                    print(
                        f"  [{'PASS' if ok else 'FAIL'}] {tag:<19}: "
                        f"kills={r['kills']}/{r['total']} leaks={r['leaks']} deaths={len(r['deaths'])} "
                        f"rev={rev} minHP={min_st['min_pct']:5.1f}%({min_st['name']}) t={r['t_end']}s"
                    )
                    results.append((tag, ok, r))
    return all_pass, results
