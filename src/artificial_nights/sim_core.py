#!/usr/bin/env python3
"""
Step 3 通用离散时间战斗仿真引擎与严格 MAA SkillDaemon 执行器（可复用核心库）

设计目标：
- 从 user/owned_operators_full.json + temp/level_*.json + temp/enemies_*.json 直接加载真实数据。
- 内置 20+ 高频核心干员（含 2025/2026 新干员与异格干员）的精确数值与机制模型。
- 直接解析标准 MAA 作业 JSON，严格模拟 SkillDaemon 盲开（skill_usage=1 满费即开 + click_delay）
  以及操作延迟（action_lag）与寻路平局分歧（prefer_right）。
- 支持 enemy_modifier 回调与 stat_overrides，便于各关快速接入突袭词条（runes）或升练度消融实验。
"""

import copy
import json
import math
import os
from collections import deque

WORKSPACE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_OPS_DB = os.path.join(WORKSPACE, "user", "owned_operators_full.json")

RHODES_ISLAND_OPS = {
    "阿米娅",
    "凯尔希·思衡托",
    "煌",
    "迷迭香",
    "艾雅法拉",
    "白面鸮",
    "末药",
    "桃金娘",
    "极境",
    "卡缇",
    "米格鲁",
    "芬",
    "克洛丝",
    "炎熔",
    "芙蓉",
    "斑点",
    "史尔特尔",
}

# 已内置专属精细逻辑的预设干员；其他所有干员自动按 subProfessionId + blackboard 通用引擎仿真
SPECIALIZED_OPS = {
    "圣聆初雪",
    "艾雅法拉",
    "蕾缪安",
    "斩业星熊",
    "凯尔希·思衡托",
    "予愿安洁莉娜",
    "丰川祥子",
    "白面鸮",
    "塞雷娅",
    "煌",
    "桃金娘",
    "极境",
    "德克萨斯",
    "讯使",
    "灰烬",
    "能天使",
    "迷迭香",
    "末药",
    "闪灵",
    "卡缇",
    "史尔特尔",
    "米格鲁",
    "星熊",
    "角峰",
    "芬",
    "斑点",
}

# 常见关卡预置可部署装置（predefines.tokenCards）基础数值表，免除各关临时脚本重复手工注入
KNOWN_STAGE_TOKENS = {
    "trap_045_dublst": {
        "name": "爆破装置",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 100,
        "atk": 2000,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": True,
    },
    "trap_001_crate": {
        "name": "障碍物",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 5000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_002_emp": {
        "name": "干扰地雷",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 100,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": True,
    },
    "trap_005_sensor": {
        "name": "侦测器",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 1000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_006_antidr": {
        "name": "防空符文",
        "position": "RANGED",
        "cost": 5,
        "maxHp": 1000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_012_mine": {
        "name": "地雷",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 100,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": True,
    },
    "trap_020_roadblock": {
        "name": "路障",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 5000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_032_mound": {
        "name": "土石堆",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 5000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_080_garage": {
        "name": "便携补给站",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 2000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
    "trap_238_hlice": {
        "name": "冰淇淋机",
        "position": "MELEE",
        "cost": 5,
        "maxHp": 2000,
        "atk": 0,
        "def": 0,
        "blockCnt": 0,
        "instant_consume": False,
    },
}


def _make_stage_token_entry(ckey, meta):
    return {
        "id": ckey,
        "name": meta["name"],
        "profession": "TOKEN",
        "subProfessionId": "token",
        "position": meta["position"],
        "elite": 0,
        "level": 1,
        "potential": 1,
        "instant_consume": bool(meta.get("instant_consume", False)),
        "stats": {
            "maxHp": float(meta.get("maxHp", 100)),
            "atk": float(meta.get("atk", 0)),
            "def": float(meta.get("def", 0)),
            "magicResistance": 0.0,
            "cost": float(meta.get("cost", 5)),
            "blockCnt": int(meta.get("blockCnt", 0)),
            "baseAttackTime": 1.0,
            "attackSpeed": 100.0,
        },
        "rangeGrids": [(0, 0), (1, 0)],
        "skills": [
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
                "rangeGrids": [(0, 0), (1, 0)],
            }
        ],
    }


def load_ops_db(path=DEFAULT_OPS_DB):
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"未找到个人干员解析缓存 {path}。首次使用请先运行 "
            "`uv run python -B src/artificial_nights/extract_data.py --check-env` 按引导配置环境并执行 `--box`。"
        )
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {o["name"]: o for o in data["operators"]}


def phys_dmg(atk, edef):
    return max(atk * 0.05, atk - max(0.0, edef))


def arts_dmg(atk, eres):
    return max(atk * 0.05, atk * (1.0 - max(0.0, eres) / 100.0))


class StageContext:
    """封装单关地图、地块、敌方数据与寻路几何，供仿真多次复用。"""

    def __init__(self, level_path, enemies_path, ops_db=None):
        with open(level_path, encoding="utf-8") as f:
            self.lv = json.load(f)
        with open(enemies_path, encoding="utf-8") as f:
            self.edb = json.load(f)
        self.ops_db = ops_db if ops_db is not None else load_ops_db()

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
        self.stage_tokens = {}
        for tc in (self.lv.get("predefines") or {}).get("tokenCards") or []:
            ck = (tc.get("inst") or {}).get("characterKey")
            if ck in KNOWN_STAGE_TOKENS:
                meta = KNOWN_STAGE_TOKENS[ck]
                self.stage_tokens[meta["name"]] = _make_stage_token_entry(ck, meta)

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
        self, cm=False, cm_stat_mul=1.0, prefer_right=True, enemy_modifier=None
    ):
        """
        构建全关敌人出生列表。
        - cm_stat_mul: 当 cm=True 时对敌方 HP/ATK/DEF 应用的统一倍率（默认 1.0；可按关卡突袭词条覆盖）
        - enemy_modifier(enemy_dict, base_info, cm): 可选回调，用于关卡专属突袭词条（如取消自掉血、特化属性）
        """
        mul = cm_stat_mul if cm else 1.0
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
                    cnt = int(act.get("count", 1))
                    pre = float(act.get("preDelay", 0.0))
                    itv = float(act.get("interval", 0.0))
                    frag_end = max(frag_end, t_frag + pre + max(0, cnt - 1) * itv)
                    w_frag_end = max(w_frag_end, w_rel + pre + max(0, cnt - 1) * itv)
                    if act.get("actionType") != "SPAWN":
                        continue
                    k = act["key"]
                    b = self.edb[k]
                    at = b.get("attrs") or b.get("attributes") or {}
                    sp, ep, motion, segs = self.parse_route_segs(
                        self.lv["routes"][act["routeIndex"]], prefer_right=prefer_right
                    )
                    drain = 0.0
                    invincible_dur = 0.0
                    for tb in b.get("talentBlackboard") or []:
                        if tb.get("key") == "periodic_damage.damage":
                            drain = float(tb.get("value", 0.0))
                        elif tb.get("key") == "invincible.duration":
                            invincible_dur = float(tb.get("value", 0.0))
                    abil_txt = (
                        " ".join(b.get("abilityList") or [])
                        + " "
                        + (b.get("description") or "")
                    )
                    unblockable = "无法被阻挡" in abil_txt
                    splash_r = 1.0 if ("周围八格" in abil_txt or "mortar" in k) else 0.0
                    multi_target = (
                        2 if ("同时攻击两个目标" in abil_txt or "lunmag" in k) else 1
                    )
                    total_dist = sum(s[3] for s in segs if s[0] == "MOVE")
                    dont_block = bool(act.get("dontBlockWave", False))
                    for c in range(cnt):
                        ts = t_frag + pre + c * itv
                        e = {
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
                            "hp": float(at.get("maxHp", 1000)) * mul,
                            "max_hp": float(at.get("maxHp", 1000)) * mul,
                            "atk": float(at.get("atk", 100)) * mul,
                            "def": float(at.get("def", 0)) * mul,
                            "res": float(at.get("magicResistance", 0.0)),
                            "spd": float(at.get("moveSpeed", 1.0)) * self.move_mul,
                            "bat": float(at.get("baseAttackTime", 2.0)),
                            "mass": int(at.get("massLevel", 2)),
                            "regen": float(at.get("hpRecoveryPerSec", 0.0)),
                            "drain": drain,
                            "lp": int(b.get("lifePointReduce", 1)),
                            "count_in_total": not bool(b.get("notCountInTotal", False)),
                            "ranged": b.get("applyWay") == "RANGED",
                            "range_r": float(b.get("rangeRadius") or 0.0),
                            "dmg_type": (b.get("damageType") or ["PHYSIC"])[0],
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
                                        "cd": float(sk.get("cooldown", 10.0) or 10.0),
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
                                                    if bb.get("key") == "hit_duration"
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
                                            next(
                                                (
                                                    bb.get("value", 6.0)
                                                    for bb in (
                                                        b.get("talentBlackboard") or []
                                                    )
                                                    if bb.get("key")
                                                    == "SkillTrigger.interval"
                                                ),
                                                6.0,
                                            )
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
                                                    if bb.get("key") == "move_speed_add"
                                                ),
                                                0.2,
                                            )
                                        ),
                                        "base_atk": float(at.get("atk", 0.0)) * mul,
                                        "base_spd": float(at.get("moveSpeed", 1.0))
                                        * self.move_mul,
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
                                        "cd": float(sk.get("cooldown", 35.0) or 35.0),
                                        "init_cd": float(
                                            sk.get(
                                                "initCooldown", sk.get("cooldown", 35.0)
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
                                        sk.get("initCooldown", sk.get("cooldown", 35.0))
                                        or 35.0
                                    )
                                    for sk in (b.get("skills") or [])
                                    if sk.get("prefabKey")
                                    in ("IceShield", "IceShield[Reborn]")
                                ),
                                0.0,
                            ),
                        }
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
    ):
        self.ctx = ctx
        self.ops_db = ops_db
        self.name = name
        self.data = ops_db[name]
        self.elite = int(self.data.get("elite", 0))
        self.pos = tuple(pos)
        self.x, self.y = float(pos[0]), float(pos[1])
        self.direction = direction
        self.skill_idx = skill_idx
        self.skill_usage = skill_usage
        self.skill_lv = skill_lv
        self.deploy_order = deploy_order
        self.t_deploy = t_deploy

        st = self.data["stats"]
        self.profession = self.data["profession"]
        self.sub_prof = self.data.get("subProfessionId")
        self.position = self.data["position"]
        self.base_max_hp = float(st["maxHp"])
        self.base_atk = float(st["atk"])
        self.base_def = float(st["def"])
        self.base_res = float(st["magicResistance"])
        self.base_bat = float(st["baseAttackTime"])
        self.base_aspd = float(st["attackSpeed"])
        self.base_block = int(st["blockCnt"])
        self.cost = float(st["cost"])

        # Static talent boosts
        if name == "凯尔希·思衡托":
            self.base_max_hp *= 1.25
            self.base_def *= 1.25
            self.base_block += 1
        elif name == "卡缇":
            self.base_max_hp *= 1.06
        elif name == "能天使":
            self.base_aspd += 6.0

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

        # Buffs / Shields / Revive flags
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

        sk = next(
            (s for s in (self.data.get("skills") or []) if s["index"] == skill_idx),
            None,
        )
        self.sk = sk
        suf = "lv7" if skill_lv >= 7 else "lv4"
        if sk is not None:
            self.init_sp = float(sk[f"initSp_{suf}"] or 0.0)
            self.sp_cost = float(sk[f"spCost_{suf}"] or 0.0)
            self.dur = float(sk[f"duration_{suf}"] or 0.0)
            self.sp_type = sk["spType"]
            self.skill_type = sk["skillType"]
            self.bb = {
                item["key"]: item["value"]
                for item in (sk[f"blackboard_{suf}"] or [])
                if item.get("value") is not None
            }
        else:
            self.init_sp = 0.0
            self.sp_cost = 9999.0
            self.dur = 0.0
            self.sp_type = "INCREASE_WITH_TIME"
            self.skill_type = "PASSIVE"
            self.bb = {}

        self.sp = self.init_sp
        self.charges = 0
        self.max_charges = int(self.bb.get("ct", 1))
        if name == "艾雅法拉" and skill_idx == 2:
            # Talent 2: random 7..15 SP on deploy (conservative min = 7)
            init_add = 7.0
            while init_add >= self.sp_cost and self.charges < self.max_charges:
                self.charges += 1
                init_add -= self.sp_cost
            self.sp = (
                min(self.sp_cost, init_add) if self.charges < self.max_charges else 0.0
            )

        self.sk_active = False
        self.sk_rem = 0.0
        self.ammo = 0
        self.aim_t = 0.0
        self.aim_target = None
        self.hits_taken = 0
        self.dmg_dealt = 0.0
        self.heal_done = 0.0
        self.sk_activations = 0
        self.base_range = ctx.get_range(name, pos, direction, ops_db=ops_db)
        self.skill_range = ctx.get_range(
            name,
            pos,
            direction,
            ctx.get_skill_grids(name, skill_idx, ops_db=ops_db),
            ops_db=ops_db,
        )
        if name == "予愿安洁莉娜" and skill_idx == 3:
            # S3「酸橙的心事」额外将周围 8 格视作攻击范围
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = self.x + dx, self.y + dy
                    if 0 <= nx < ctx.cols and 0 <= ny < ctx.rows:
                        self.skill_range.add((nx, ny))

    def is_flying(self):
        if self.name == "凯尔希·思衡托":
            return True
        if self.name == "予愿安洁莉娜" and self.sk_active:
            return True
        return False

    def current_range(self):
        if self.sk_active:
            if self.name in (
                "煌",
                "白面鸮",
                "凯尔希·思衡托",
                "予愿安洁莉娜",
                "艾雅法拉",
                "圣聆初雪",
            ):
                return self.skill_range
            if self.name not in SPECIALIZED_OPS and self.skill_range:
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
        if (
            self.name in ("桃金娘", "极境") or self.sub_prof == "bearer"
        ) and self.sk_active:
            return 0
        if self.name == "予愿安洁莉娜" and self.sk_active:
            return 0
        blk = self.base_block
        if self.name not in SPECIALIZED_OPS and self.sk_active:
            blk += int(self.bb.get("block_cnt", 0))
        return max(0, blk)

    def eff_atk(self, ops_alive=None):
        mul = 1.0
        if ops_alive and self.profession == "CASTER":
            if any(
                o.name == "艾雅法拉" and o.alive and not o.dream_sleeping
                for o in ops_alive
            ):
                mul += 0.14
        if ops_alive and self.is_flying():
            if any(
                o.name == "予愿安洁莉娜"
                and o.alive
                and not o.dream_sleeping
                and o.elite >= 2
                for o in ops_alive
            ):
                mul += 0.13
        if self.name == "塞雷娅":
            step = 0.05 if self.elite >= 2 else 0.02
            mul += step * min(5, int(self.t_elapsed // 20.0))
        if self.name == "蕾缪安":
            if self.t_elapsed >= 20.0:
                mul += 0.10
            if self.skill_idx == 2 and self.sk_active:
                mul += self.bb.get("atk", 0.5)
        if self.name == "斩业星熊":
            lost = max(0.0, min(0.7, 1.0 - self.hp / self.max_hp))
            mul += 0.35 * (lost / 0.7)
            if self.skill_idx == 1 and self.sk_active:
                mul += self.bb.get("atk", 0.55)
        if self.name == "煌" and self.skill_idx == 2 and self.sk_active:
            mul += self.bb.get("atk", 0.7)
        if self.name == "丰川祥子" and self.skill_idx == 2:
            mul += self.bb.get("attack@atk", 0.75)
        if self.name == "凯尔希·思衡托" and self.skill_idx in (1, 2) and self.sk_active:
            mul += self.bb.get("atk", 0.75 if self.skill_idx == 1 else 1.25)
        if self.name == "灰烬" and self.skill_idx == 1 and self.sk_active:
            mul += self.bb.get("atk", 0.11)
        if self.name == "予愿安洁莉娜" and self.skill_idx == 2 and self.sk_active:
            mul += self.bb.get("atk", 1.35)
        if self.name == "予愿安洁莉娜" and self.skill_idx == 3 and self.sk_active:
            mul += self.bb.get("atk", 0.30 if self.skill_lv >= 7 else 0.20)
        if self.name == "艾雅法拉" and self.skill_idx == 3 and self.sk_active:
            mul += self.bb.get("atk", 0.85)
        if self.name == "迷迭香" and self.skill_idx == 2 and self.sk_active:
            mul += self.bb.get("atk", 0.30)
        if self.name == "白面鸮" and self.skill_idx == 1 and self.sk_active:
            mul += self.bb.get("atk", 0.70)
        if self.name == "史尔特尔" and self.skill_idx == 2 and self.sk_active:
            mul += self.bb.get("atk", 0.80)
        if self.name == "斑点" and self.skill_idx == 1 and self.sk_active:
            mul += self.bb.get("atk", 0.45)
        if self.name not in SPECIALIZED_OPS and self.sk_active:
            mul += float(self.bb.get("atk", 0.0))
        return self.base_atk * mul

    def eff_def(self, ops_alive=None):
        mul = 1.0
        flat = 0.0
        if ops_alive:
            for o in ops_alive:
                if (
                    o.name == "闪灵"
                    and o.alive
                    and not o.dream_sleeping
                    and self.pos in o.base_range
                ):
                    flat += 40.0
                    break
        if self.barrier_t > 0:
            mul += self.barrier_def_mul
        if self.name == "塞雷娅":
            step = 0.04 if self.elite >= 2 else 0.02
            mul += step * min(5, int(self.t_elapsed // 20.0))
        if self.name == "斩业星熊" and self.skill_idx == 1 and self.sk_active:
            mul += self.bb.get("def", 0.55)
        if self.name == "煌" and self.skill_idx == 2 and self.sk_active:
            mul += self.bb.get("def", 0.20)
        if self.name == "圣聆初雪" and not self.sk_active:
            mul += 2.0
        if self.name == "讯使" and len(self.blocked) >= 2:
            mul += 0.11
        if self.name == "米格鲁":
            mul += 0.10
            if self.skill_idx == 1 and self.sk_active:
                mul += self.bb.get("def", 0.50)
        if self.name == "星熊":
            if self.skill_idx == 1 and self.sk_active:
                mul += self.bb.get("def", 0.65)
            elif self.skill_idx == 2:
                mul += self.bb.get("def", 0.21)
        if self.name not in SPECIALIZED_OPS:
            if self.sub_prof == "phalanx" and not self.sk_active:
                mul += 2.0
            if self.sk_active:
                mul += float(self.bb.get("def", 0.0))
        return self.base_def * mul + flat

    def eff_res(self):
        res = self.base_res
        if self.name == "圣聆初雪" and not self.sk_active:
            res += 20.0
        if self.name == "斩业星熊":
            lost = max(0.0, min(0.7, 1.0 - self.hp / self.max_hp))
            res += 50.0 * (lost / 0.7)
        if self.name == "角峰":
            res += 15.0
            if self.skill_idx == 2 and self.sk_active:
                res += self.bb.get("magic_resistance", 80.0)
        if self.name not in SPECIALIZED_OPS:
            if self.sub_prof == "phalanx" and not self.sk_active:
                res += 20.0
            if self.sk_active:
                res += float(self.bb.get("magic_resistance", 0.0))
        if self.freeze_t > 0:
            res -= 15.0
        return res

    def eff_aspd(self, ops_alive):
        aspd = self.base_aspd
        if self.name == "蕾缪安" and self.skill_idx == 2 and self.sk_active:
            aspd += self.bb.get("attack_speed", 65.0)
        if self.name == "凯尔希·思衡托" and self.skill_idx == 1 and self.sk_active:
            aspd += self.bb.get("attack_speed", 35.0)
        if self.name not in SPECIALIZED_OPS and self.sk_active:
            aspd += float(self.bb.get("attack_speed", 0.0))
        if self.profession == "SNIPER":
            if any(
                o.name == "极境" and o.alive and not o.dream_sleeping and o.sk_active
                for o in ops_alive
            ):
                aspd += 10.0
        for o in ops_alive:
            if (
                o.name == "丰川祥子"
                and o.alive
                and not o.dream_sleeping
                and self.pos in o.base_range
            ):
                aspd += 12.0
                break
        if self.cold_t > 0:
            aspd -= 30.0
        return max(10.0, aspd)

    def eff_bat(self):
        bat = self.base_bat
        if self.name == "白面鸮" and self.skill_idx == 2 and self.sk_active:
            bat += self.bb.get("base_attack_time", -1.9)
        if self.name == "予愿安洁莉娜" and self.skill_idx == 2 and self.sk_active:
            bat += self.bb.get("base_attack_time", -0.8)
        if self.name == "灰烬" and self.skill_idx == 2 and self.sk_active:
            bat += self.bb.get("base_attack_time", -0.8)
        if self.name == "艾雅法拉" and self.skill_idx == 3 and self.sk_active:
            bat += self.bb.get("base_attack_time", -1.1)
        if self.name == "迷迭香" and self.skill_idx == 2 and self.sk_active:
            bat += self.bb.get("base_attack_time", 0.5)
        if self.name not in SPECIALIZED_OPS and self.sk_active:
            bat += float(self.bb.get("base_attack_time", 0.0))
        return max(0.1, bat)

    def activate_skill(self):
        self.sk_active = True
        self.sk_activations += 1
        self.sp = 0.0
        if self.name == "卡缇" and self.skill_idx == 1:
            scale = self.bb.get("hp_ratio", 0.4 if self.skill_lv >= 7 else 0.3)
            self.hp = min(self.max_hp, self.hp + self.max_hp * scale)
            self.sk_active = False
            self.sk_rem = 0.0
            return
        if self.name == "蕾缪安" and self.skill_idx == 2:
            self.ammo = int(self.bb.get("attack@trigger_time", 6)) + (
                1 if self.t_elapsed >= 20.0 else 0
            )
            self.aim_t = 0.0
            self.aim_target = None
            self.sk_rem = 9999.0
        elif self.name == "凯尔希·思衡托" and self.skill_idx == 2:
            self.ammo = int(self.bb.get("attack@trigger_time", 10))
            self.sk_rem = 9999.0
        elif self.name == "予愿安洁莉娜" and self.skill_idx == 2:
            self.chant = self.bb.get("chant_duration", 2.5)
            self.lev_applied = False
            self.sk_rem = self.dur
            for be in self.blocked:
                be["blocked_by"] = None
            self.blocked = []
        elif self.name == "予愿安洁莉娜" and self.skill_idx == 3:
            self.ammo = int(
                self.bb.get("attack@trigger_time", 31 if self.skill_lv >= 7 else 30)
            )
            self.sk_rem = 9999.0
            for be in self.blocked:
                be["blocked_by"] = None
            self.blocked = []
        elif self.name == "灰烬" and self.skill_idx == 2:
            self.ammo = 31
            self.sk_rem = 9999.0
            self.flash_pending = True
        elif self.dur < 0:
            self.sk_rem = 99999.0
        else:
            self.sk_rem = self.dur

    def take_damage(
        self, raw_dmg, dmg_type, ops_alive, attacker=None, reflect_ranged=False
    ):
        if not self.alive:
            return 0.0
        if self.shields > 0:
            self.shields -= 1
            return 0.0
        edef = self.eff_def(ops_alive)
        eres = self.eff_res()
        if getattr(self, "weak_node_active", False):
            edef *= 0.5
            eres *= 0.5
        dmg = (
            phys_dmg(raw_dmg, edef)
            if dmg_type == "PHYSIC"
            else (arts_dmg(raw_dmg, eres) if dmg_type == "MAGIC" else raw_dmg)
        )
        if self.name == "星熊" and self.elite >= 1 and dmg_type in ("PHYSIC", "MAGIC"):
            dmg *= 0.85
        if (
            self.name == "予愿安洁莉娜"
            and self.skill_idx == 3
            and self.sk_active
            and attacker is not None
            and attacker.get("motion") == "FLY"
            and dmg_type in ("PHYSIC", "MAGIC")
        ):
            dmg *= 1.0 - float(
                self.bb.get("damage_resistance", 0.60 if self.skill_lv >= 7 else 0.55)
            )
        if self.barrier_t > 0 and self.barrier_hp > 0:
            abs_d = min(self.barrier_hp, dmg)
            self.barrier_hp -= abs_d
            dmg -= abs_d

        self.hp -= dmg
        self.hits_taken += 1

        if self.sp_type == "INCREASE_WHEN_TAKEN_DAMAGE" and not self.sk_active:
            self.sp = min(self.sp_cost, self.sp + 1.0)
            if self.skill_type == "AUTO" and self.sp >= self.sp_cost:
                self.activate_skill()

        if (
            self.name == "斩业星熊"
            and self.skill_idx == 1
            and self.sk_active
            and attacker is not None
        ):
            is_melee_hit = (not attacker["ranged"]) or (attacker["blocked_by"] == self)
            if is_melee_hit or reflect_ranged:
                scale = self.bb.get("atk_scale", 1.3)
                eres_a = attacker["res"] * (
                    1.0
                    - (
                        attacker["res_debuff_val"]
                        if attacker["res_debuff_t"] > 0
                        else 0.0
                    )
                )
                ref_dmg = arts_dmg(self.eff_atk(ops_alive) * scale, eres_a)
                attacker["hp"] -= ref_dmg
                self.dmg_dealt += ref_dmg

        if self.name == "圣聆初雪" and attacker is not None:
            if attacker["cold_t"] > 0:
                attacker["freeze_t"] = max(attacker["freeze_t"], 1.5)
            attacker["cold_t"] = max(attacker["cold_t"], 1.5)
        if self.name == "圣聆初雪" and self.hp <= 0 and not self.sbell_revive_used:
            self.sbell_revive_used = True
            self.hp = self.max_hp
            self.sbell_self_freeze_t = 4.0

        if (
            self.name == "煌"
            and self.hp > 0
            and self.hp < self.max_hp * 0.25
            and not self.huang_revive_used
        ):
            self.huang_revive_used = True
            self.hp = min(self.max_hp, self.hp + self.max_hp * 0.5)
            self.huang_lock_t = 3.0
        if self.name == "煌" and self.huang_lock_t > 0:
            self.hp = max(self.hp, self.max_hp * 0.5)

        if self.hp < self.min_hp:
            self.min_hp = self.hp
            self.min_hp_pct = self.hp / self.max_hp
        if self.hp <= 0:
            if self.name == "斩业星熊":
                self.hsgma_ego_triggered = True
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
    """
    ops_db = _apply_stat_overrides(ctx.ops_db, stat_overrides)
    stage_tokens = getattr(ctx, "stage_tokens", None) or {}
    if stage_tokens:
        ops_db = dict(ops_db)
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
            elif e.get("key") == "enemy_1070_iced" and e.get("range_r", 0.0) > 0:
                e["range_r"] = float(e["range_r"]) + float(ranged_pad)
            if e.get("skill_range_r", 0.0) > 0:
                e["skill_range_r"] = float(e["skill_range_r"]) + float(ranged_pad)
            if e.get("_bomb_r", 0.0) > 0:
                e["_bomb_r"] = float(e["_bomb_r"]) + float(ranged_pad)

        eff_mod = _padded_mod
    else:
        eff_mod = enemy_modifier
    spawns = ctx.build_spawns(
        cm=cm,
        cm_stat_mul=cm_stat_mul,
        prefer_right=prefer_right,
        enemy_modifier=eff_mod,
    )
    for _e in spawns:
        if _e.get("key") == "enemy_1070_iced" and "_bomb_cd" not in _e:
            _e["_native_bomb"] = True
            _e["_bomb_cd"] = 5.0
            _e["skill_range_r"] = float(_e.get("range_r", 2.5))
            _e["ranged"] = False
    oper_cfg, actions = _normalize_plan(plan_or_maa)
    for tname in stage_tokens:
        if tname not in oper_cfg:
            oper_cfg[tname] = (1, 0)

    char_limit = (
        char_limit_override if char_limit_override is not None else ctx.char_limit
    )
    dp = float(ctx.init_cost)
    if "德克萨斯" in oper_cfg and "德克萨斯" in ops_db:
        tx_e = int(ops_db["德克萨斯"].get("elite", 0))
        dp += 2.0 if tx_e >= 2 else (1.0 if tx_e >= 1 else 0.0)

    ops = []
    deploy_counter = 0
    act_idx = 0
    act_wait_t = 0.0
    kills = 0
    leaks = 0
    life = ctx.max_life
    leaked_list = []
    deaths = []
    action_log = []

    snow_layers = {}
    snow_timer = 0.0
    t = 0.0
    total_enemies = len(spawns)
    hook_state = {"extra": {}}

    # Predefined Originium Ice Crystals (trap_010_frosts, range x-1 Manhattan <= 2)
    frost_cd_scale = 1.0
    if cm:
        for rn in ctx.lv.get("runes") or []:
            if rn.get("key") == "char_skill_cd_mul":
                bb_map = {
                    b.get("key"): (b.get("value"), b.get("valueStr"))
                    for b in (rn.get("blackboard") or [])
                }
                if bb_map.get("char", (None, None))[1] == "trap_010_frosts":
                    frost_cd_scale = float(bb_map.get("scale", (1.0, None))[0] or 1.0)
    frost_crystals = []
    dream_caretakers = []
    for tk in (ctx.lv.get("predefines") or {}).get("tokenInsts") or []:
        ckey = (tk.get("inst") or {}).get("characterKey")
        if ckey == "trap_010_frosts" and not tk.get("hidden", False):
            pos = tk["position"]
            fx = int(pos["col"])
            fy = (ctx.rows - 1) - int(pos["row"])
            cd = 15.0 * frost_cd_scale
            frost_crystals.append({"x": fx, "y": fy, "cd": cd, "next_t": cd})
        elif ckey == "trap_237_hlnpcb" and not tk.get("hidden", False):
            pos = tk["position"]
            cx = int(pos["col"])
            cy = (ctx.rows - 1) - int(pos["row"])
            dream_caretakers.append(
                {
                    "x": cx,
                    "y": cy,
                    "sleeping": (cx, cy) in ctx.sleep_tiles,
                    "dream_sp": 0.0,
                    "sp": 60.0,
                    "sp_cost": 60.0,
                    "dur": 10.0,
                    "active_t": 0.0,
                }
            )

    def _on_enemy_killed(e_obj, cur_alive_ops, cur_t):
        if e_obj.get("key") == "enemy_1067_snslime":
            boom_dmg = e_obj["atk"] * 2.0
            for aop in cur_alive_ops:
                if (
                    aop.alive
                    and math.hypot(aop.x - e_obj["x"], aop.y - e_obj["y"]) <= 1.6
                ):
                    aop.take_damage(
                        boom_dmg,
                        "PHYSIC",
                        cur_alive_ops,
                        attacker=None,
                        reflect_ranged=False,
                    )
                    if aop.alive:
                        aop.apply_cold(10.0)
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

    while t <= max_t:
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

        if ctx.cost_inc_time > 0 and t >= cost_lock_until - 1e-9:
            dp = min(99.0, dp + dt / ctx.cost_inc_time)

        # 更新「寒灾回响 / 风雪中的影子」死亡封锁脚下地块
        for e in spawns:
            if (
                e["dead"]
                and not e.get("sealed_done")
                and e["key"] in ("enemy_10076_mpgrou", "enemy_10076_mpgrou_2")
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
                base_cost = float(ops_db[nm]["stats"]["cost"])
                if ops_db[nm]["profession"] == "SNIPER" and any(
                    o.name == "极境" and o.alive for o in ops
                ):
                    base_cost -= 1.0
                if t < card_boom_locks.get(nm, -1.0) - 1e-9:
                    cond_ok = False
                if tuple(a["location"]) in sealed_tiles:
                    cond_ok = False
                if dp < base_cost - 1e-9 or (
                    not ops_db[nm].get("instant_consume", False)
                    and sum(1 for o in ops if o.alive) >= char_limit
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
                        base_cost = float(ops_db[nm]["stats"]["cost"])
                        if ops_db[nm]["profession"] == "SNIPER" and any(
                            o.name == "极境" and o.alive for o in ops
                        ):
                            base_cost -= 1.0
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
                        )
                        ops.append(op)
                        # Myrrh deploy talent: global heal 110% ATK (only if awake)
                        if nm == "末药" and not op.dream_sleeping:
                            gh = op.base_atk * 1.1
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
                        nm = a["name"]
                        for o in ops:
                            if o.name == nm and o.alive:
                                o.alive = False
                                o.retreated = True
                                for be in o.blocked:
                                    be["blocked_by"] = None
                                o.blocked = []
                                refund = math.floor(o.cost * 0.5)
                                dp = min(99.0, dp + refund)
                                action_log.append(
                                    (
                                        round(t, 1),
                                        f"Retreat {nm} (+{refund} dp->{dp:.1f})",
                                    )
                                )
                                break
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

        alive_ops = [o for o in ops if o.alive]

        # Dream sleep tiles & Caretaker traps (act42side)
        # Note: Caretaker (trap_237_hlnpcb) uses enemy_10092_hlslp_3 (40 SP, increment=0.0 -> never wakes naturally).
        # Normal ops use enemy_10092_hlslp (40 SP, increment=1.0/s -> 40s natural wake unless drained by Preacher).
        for ct in dream_caretakers:
            if ct["sleeping"]:
                if ct["dream_sp"] >= 40.0 - 1e-9:
                    ct["sleeping"] = False
                    ct["dream_sp"] = 40.0
                    ct["sp"] = ct["sp_cost"]
            elif ct["active_t"] > 0:
                ct["active_t"] = max(0.0, ct["active_t"] - dt)
                for aop in alive_ops:
                    dx_c, dy_c = abs(aop.x - ct["x"]), abs(aop.y - ct["y"])
                    if max(dx_c, dy_c) <= 2 and (dx_c + dy_c) <= 3:
                        if aop.dream_sleeping:
                            # PRTS: +2 SP every 0.2s = +10 SP/s in x-2 range
                            aop.dream_sp += 10.0 * dt
                        elif aop.sp_type == "INCREASE_WITH_TIME" and not aop.sk_active:
                            aop.sp = min(aop.sp_cost, aop.sp + 1.0 * dt)
            else:
                ct["sp"] = min(ct["sp_cost"], ct["sp"] + 1.0 * dt)

        for aop in alive_ops:
            if aop.dream_sleeping:
                aop.dream_sp = max(0.0, aop.dream_sp + 1.0 * dt)
                if aop.dream_sp >= 40.0 - 1e-9:
                    aop.dream_sleeping = False
                    aop.dream_sp = 40.0
                    aop.hp = aop.max_hp
                    aop.sp = aop.sp_cost

        # Kal'tsit-alter T2: 1-hit shield + 30s HoT (50/s, 2x for Rhodes Island)
        for kal in alive_ops:
            if kal.name == "凯尔希·思衡托" and not kal.dream_sleeping:
                kr = kal.current_range()
                for ally in alive_ops:
                    if (
                        ally is not kal
                        and ally.pos in kr
                        and not ally.kalts2_hot_applied
                    ):
                        ally.kalts2_hot_applied = True
                        ally.shields += 1
                        ally.kalts2_hot_t = 30.0
                        ally.kalts2_hot_rate = (
                            100.0 if ally.name in RHODES_ISLAND_OPS else 50.0
                        )

        sp_aura = (
            0.3
            if any(
                o.name == "白面鸮" and o.alive and not o.dream_sleeping
                for o in alive_ops
            )
            else 0.0
        )
        active_enemies = [
            e for e in spawns if e["alive"] and not e["dead"] and not e["leaked"]
        ]
        visible_enemies = [e for e in active_enemies if not e["hidden"]]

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

            if o.dream_sleeping:
                continue

            # Ash deploy / S2 flashbang (AoE stun: 4s at E2, 3s at E1)
            if o.name == "灰烬" and (not o.flash_used or o.flash_pending):
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in o.current_range()
                ]
                if in_r:
                    o.flash_used = True
                    o.flash_pending = False
                    stun_dur = 4.0 if o.elite >= 2 else 3.0
                    tgt = min(in_r, key=lambda x: x["rem_dist"])
                    for e2 in visible_enemies:
                        if math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"]) <= 1.1:
                            e2["stun_t"] = max(e2["stun_t"], stun_dur)

            # Pram-alter snow generation every 5.5s
            if o.name == "圣聆初雪":
                snow_timer += dt
                if snow_timer >= 5.5 - 1e-9:
                    snow_timer -= 5.5
                    for tile_pt in o.base_range:
                        if tile_pt in ctx.walkable:
                            snow_layers[tile_pt] = min(
                                5, snow_layers.get(tile_pt, 0) + 1
                            )

            if o.sk_active:
                if o.chant > 0:
                    o.chant = max(0.0, o.chant - dt)
                    if (
                        o.name == "予愿安洁莉娜"
                        and o.skill_idx == 2
                        and o.chant <= 1e-9
                        and not o.lev_applied
                    ):
                        o.lev_applied = True
                        lev_d = o.bb.get(
                            "buff_duration_levitate", 12.0 if o.skill_lv >= 7 else 10.0
                        )
                        for e2 in visible_enemies:
                            if (
                                e2["motion"] == "WALK"
                                and (int(round(e2["x"])), int(round(e2["y"])))
                                in o.skill_range
                            ):
                                eff_d = lev_d * 0.5 if e2["mass"] >= 4 else lev_d
                                e2["levitate_t"] = max(e2["levitate_t"], eff_d)
                                if e2["blocked_by"]:
                                    if e2 in e2["blocked_by"].blocked:
                                        e2["blocked_by"].blocked.remove(e2)
                                    e2["blocked_by"] = None
                if (o.name in ("桃金娘", "极境") and o.skill_idx == 1) or (
                    o.name not in SPECIALIZED_OPS
                    and o.sub_prof == "bearer"
                    and o.dur > 0
                ):
                    dp = min(99.0, dp + (o.bb.get("value", 14.0) / o.dur) * dt)
                if o.dur > 0:
                    o.sk_rem -= dt
                    if o.sk_rem <= 1e-9:
                        o.sk_active = False
                        o.sk_rem = 0.0
            else:
                if o.sp_type == "INCREASE_WITH_TIME":
                    if o.max_charges > 1:
                        if o.charges < o.max_charges:
                            o.sp += (1.0 + sp_aura) * dt
                            if o.sp >= o.sp_cost - 1e-9:
                                o.charges += 1
                                o.sp = 0.0
                    else:
                        o.sp = min(o.sp_cost, o.sp + (1.0 + sp_aura) * dt)
                        if o.sp >= o.sp_cost - 1e-9:
                            if o.name in ("讯使", "芬") and o.skill_idx == 1:
                                dp = min(99.0, dp + o.bb.get("cost", 9.0))
                                o.sp = 0.0
                                o.sk_activations += 1
                            elif (
                                o.name not in SPECIALIZED_OPS
                                and o.profession == "PIONEER"
                                and o.dur == 0
                                and o.bb.get("cost", 0) > 0
                                and (o.skill_type == "AUTO" or o.skill_usage == 1)
                            ):
                                dp = min(99.0, dp + float(o.bb.get("cost", 0.0)))
                                o.sp = 0.0
                                o.sk_activations += 1
                            elif (
                                o.name not in SPECIALIZED_OPS
                                and o.dur == 0
                                and o.bb.get("hp_ratio", 0) > 0
                                and (o.skill_type == "AUTO" or o.skill_usage == 1)
                            ):
                                o.hp = min(
                                    o.max_hp, o.hp + o.max_hp * float(o.bb["hp_ratio"])
                                )
                                o.sp = 0.0
                                o.sk_activations += 1
                            elif (
                                o.skill_type == "AUTO"
                                and o.name not in ("塞雷娅", "艾雅法拉", "末药", "闪灵")
                                and not (o.name not in SPECIALIZED_OPS and o.dur == 0)
                            ):
                                o.activate_skill()
                            elif o.skill_type == "MANUAL" and o.skill_usage == 1:
                                in_daemon = act_idx >= len(actions)
                                if (
                                    (not strict_daemon_manual)
                                    or in_daemon
                                    or o.profession == "PIONEER"
                                ):
                                    o.blind_delay += dt
                                    if o.blind_delay >= click_delay - 1e-9:
                                        o.blind_delay = 0.0
                                        o.activate_skill()
                        else:
                            o.blind_delay = 0.0

            # Saria S2 auto AoE heal
            if o.name == "塞雷娅" and o.skill_idx == 2 and o.sp >= o.sp_cost - 1e-9:
                injured = [
                    a
                    for a in alive_ops
                    if a.pos in o.skill_range and a.hp < a.max_hp - 1e-6
                ]
                if injured:
                    amt = o.eff_atk(alive_ops) * o.bb.get("heal_scale", 1.1)
                    for a in injured:
                        _heal_ally(o, a, amt)
                        if o.elite >= 2 and not a.sk_active and not a.dream_sleeping:
                            a.sp = min(a.sp_cost, a.sp + 1.0)
                    o.sp = 0.0
                    o.sk_activations += 1

        # Update enemies
        for e in active_enemies:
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

                cur_tile = (int(round(e["x"])), int(round(e["y"])))
                if (
                    e["motion"] == "WALK"
                    and e["levitate_t"] <= 0
                    and e["invincible_t"] <= 0
                ):
                    layers = snow_layers.get(cur_tile, 0)
                    if cur_tile != e["last_snow_tile"]:
                        if (
                            e["last_snow_tile"] is not None
                            and snow_layers.get(e["last_snow_tile"], 0) > 0
                        ):
                            snow_layers[e["last_snow_tile"]] = 0
                            sbell_on = next(
                                (
                                    o
                                    for o in alive_ops
                                    if o.name == "圣聆初雪" and o.sk_active
                                ),
                                None,
                            )
                            if sbell_on:
                                if e["cold_t"] > 0:
                                    e["freeze_t"] = max(e["freeze_t"], 2.0)
                                e["cold_t"] = max(e["cold_t"], 5.0)
                        e["last_snow_tile"] = cur_tile
                        if layers > 0:
                            sbell = next(
                                (o for o in alive_ops if o.name == "圣聆初雪"), None
                            )
                            if sbell:
                                eres = e["res"] * (
                                    1.0
                                    - (
                                        e["res_debuff_val"]
                                        if e["res_debuff_t"] > 0
                                        else 0.0
                                    )
                                )
                                sd = arts_dmg(sbell.eff_atk(alive_ops) * 0.75, eres)
                                e["hp"] -= sd
                                sbell.dmg_dealt += sd
                    if layers > 0:
                        sbell = next(
                            (
                                o
                                for o in alive_ops
                                if o.name == "圣聆初雪" and o.sk_active
                            ),
                            None,
                        )
                        if sbell:
                            eres = e["res"] * (
                                1.0
                                - (
                                    e["res_debuff_val"]
                                    if e["res_debuff_t"] > 0
                                    else 0.0
                                )
                            )
                            sd = arts_dmg(sbell.eff_atk(alive_ops) * 0.20 * dt, eres)
                            e["hp"] -= sd
                            sbell.dmg_dealt += sd

                if e["levelType"] in ("ELITE", "BOSS") and not e["wanted"]:
                    for o in alive_ops:
                        if (
                            o.name in ("蕾缪安", "能天使")
                            and not o.dream_sleeping
                            and cur_tile in o.current_range()
                        ):
                            e["wanted_t"] += dt
                            if e["wanted_t"] >= 8.0:
                                e["wanted"] = True
                            break

                if e["hp"] <= 0:
                    e["dead"] = True
                    e["alive"] = False
                    if e["blocked_by"]:
                        if e in e["blocked_by"].blocked:
                            e["blocked_by"].blocked.remove(e)
                        e["blocked_by"] = None
                    kills += 1
                    if ctx.kill_to_add_cost > 0:
                        dp = min(99.0, dp + ctx.kill_to_add_cost)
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
            ):
                spd_mul = 1.0
                if not e["hidden"] and e["motion"] == "WALK":
                    cur_tile = (int(round(e["x"])), int(round(e["y"])))
                    layers = snow_layers.get(cur_tile, 0)
                    if layers > 0:
                        spd_mul *= max(0.2, 1.0 - 0.12 * layers)
                elif not e["hidden"] and e["motion"] == "FLY":
                    cur_tile = (int(round(e["x"])), int(round(e["y"])))
                    for aop in alive_ops:
                        if (
                            aop.name == "予愿安洁莉娜"
                            and aop.skill_idx == 3
                            and aop.sk_active
                            and not aop.dream_sleeping
                            and cur_tile in aop.current_range()
                        ):
                            spd_mul *= max(
                                0.1, 1.0 + float(aop.bb.get("move_speed", -0.4))
                            )
                            break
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

        if tick_hook is not None:
            pre_dead = sum(1 for e in spawns if e["dead"])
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
            post_dead = sum(1 for e in spawns if e["dead"])
            if post_dead > pre_dead:
                delta_kills = post_dead - pre_dead
                kills += delta_kills
                if ctx.kill_to_add_cost > 0:
                    dp = min(99.0, dp + ctx.kill_to_add_cost * float(delta_kills))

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

        # Originium Ice Crystal periodic cold pulse
        if frost_crystals:
            for fc in frost_crystals:
                if t >= fc["next_t"] - 1e-9:
                    fc["next_t"] += fc["cd"]
                    for aop in alive_ops:
                        if (
                            aop.alive
                            and abs(aop.x - fc["x"]) + abs(aop.y - fc["y"]) <= 2
                        ):
                            aop.apply_cold(10.0)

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

        # Operator attacks & heals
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
            if o.name in ("桃金娘", "极境") and o.sk_active:
                continue
            if o.name == "圣聆初雪" and not o.sk_active:
                continue

            o.atk_cd = max(0.0, o.atk_cd - dt)
            rng = o.current_range()
            atk_val = o.eff_atk(alive_ops)
            interval = o.eff_bat() / (o.eff_aspd(alive_ops) / 100.0)

            # Lemuen S2 aiming tick (runs even while atk_cd <= 0)
            if (
                o.name == "蕾缪安"
                and o.skill_idx == 2
                and o.sk_active
                and o.atk_cd <= 1e-9
            ):
                wanted_list = [e for e in visible_enemies if e["wanted"]]
                if wanted_list:
                    if o.aim_target not in wanted_list:
                        o.aim_target = min(wanted_list, key=lambda x: x["rem_dist"])
                        o.aim_t = 0.0
                    o.aim_t += dt
                    max_aim = o.bb.get("attack@aim_duration", 3.0)
                    s0 = o.bb.get("attack@main_atk_scale", 1.8)
                    s1 = o.bb.get("attack@fin_atk_scale", 3.9)
                    cur_scale = s0 + (s1 - s0) * min(1.0, o.aim_t / max_aim)
                    pred_atk = atk_val * cur_scale
                    if o.aim_t >= max_aim - 1e-9 or pred_atk >= (
                        o.aim_target["hp"] + o.aim_target["def"]
                    ):
                        d = phys_dmg(pred_atk, o.aim_target["def"]) * 1.15
                        o.aim_target["hp"] -= d
                        o.dmg_dealt += d
                        o.ammo -= 1
                        o.aim_t = 0.0
                        o.aim_target = None
                        o.atk_cd = interval
                        if o.ammo <= 0:
                            o.sk_active = False
                    continue

            if o.atk_cd > 1e-9:
                continue

            if o.profession == "MEDIC":
                if o.name == "凯尔希·思衡托" and o.skill_idx == 2 and o.sk_active:
                    in_r = [
                        e
                        for e in visible_enemies
                        if (int(round(e["x"])), int(round(e["y"]))) in rng
                    ]
                    if in_r:
                        tgt = min(in_r, key=lambda x: x["rem_dist"])
                        tdmg = atk_val * o.bb.get("attack@atk_scale", 3.5)
                        theal = atk_val * o.bb.get("attack@heal_scale", 1.7)
                        for e2 in visible_enemies:
                            if (e2 is tgt) or (
                                not strict_kalts2_no_splash
                                and math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"])
                                <= 1.25
                            ):
                                e2["hp"] -= tdmg
                                e2["sluggish_t"] = max(e2["sluggish_t"], 5.0)
                                o.dmg_dealt += tdmg
                        if not strict_kalts2_no_splash:
                            for a2 in alive_ops:
                                if math.hypot(a2.x - tgt["x"], a2.y - tgt["y"]) <= 1.55:
                                    _heal_ally(o, a2, theal)
                        o.ammo -= 1
                        o.atk_cd = interval
                        if o.ammo <= 0:
                            o.sk_active = False
                    continue

                inj = [a for a in alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6]
                if inj:
                    inj.sort(key=lambda x: x.hp / x.max_hp)
                    if o.name == "白面鸮":
                        for a in inj[:3]:
                            _heal_ally(o, a, atk_val)
                    elif o.name == "末药" and o.skill_idx == 1 and o.charges > 0:
                        o.charges -= 1
                        sc = o.bb.get("heal_scale", 1.12)
                        for a in inj[:2]:
                            _heal_ally(o, a, atk_val * sc)
                    elif o.name == "闪灵" and o.skill_idx == 2 and o.charges > 0:
                        o.charges -= 1
                        a = inj[0]
                        _heal_ally(o, a, atk_val)
                        a.barrier_hp = atk_val * o.bb.get("atk_scale", 0.35)
                        a.barrier_def_mul = o.bb.get("def", 0.35)
                        a.barrier_t = o.bb.get("duration", 3.0)
                    else:
                        a = inj[0]
                        _heal_ally(o, a, atk_val)
                    o.atk_cd = interval
                continue

            if o.name == "圣聆初雪":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    scale = o.bb.get("attack@atk_scale_s2", 3.5)
                    for e in in_r:
                        eres = e["res"] * (
                            1.0
                            - (e["res_debuff_val"] if e["res_debuff_t"] > 0 else 0.0)
                        )
                        d = arts_dmg(atk_val * scale, eres)
                        e["hp"] -= d
                        o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "予愿安洁莉娜":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if o.skill_idx == 2 and o.sk_active:
                    if in_r:
                        in_r.sort(key=lambda x: x["rem_dist"])
                        max_t_cnt = int(o.bb.get("attack@max_target", 5))
                        for e in in_r[:max_t_cnt]:
                            eres = e["res"] * (
                                1.0
                                - (
                                    e["res_debuff_val"]
                                    if e["res_debuff_t"] > 0
                                    else 0.0
                                )
                            )
                            ex = 0.35 if e["mass"] <= 3 else 0.25
                            d = arts_dmg(atk_val, eres) + arts_dmg(atk_val * ex, eres)
                            e["hp"] -= d
                            o.dmg_dealt += d
                        o.atk_cd = interval
                elif o.skill_idx == 3 and o.sk_active:
                    if in_r:
                        in_r.sort(key=lambda x: x["rem_dist"])
                        max_base = int(o.bb.get("attack@max_walk_target", 3))
                        max_tot = int(o.bb.get("attack@max_target", 4))
                        chosen = list(in_r[:max_base])
                        if len(chosen) < max_tot:
                            extra_fly = [
                                e for e in in_r[max_base:] if e["motion"] == "FLY"
                            ]
                            if extra_fly:
                                chosen.append(extra_fly[0])
                        scale = float(
                            o.bb.get(
                                "attack@atk_scale", 3.05 if o.skill_lv >= 7 else 2.75
                            )
                        )
                        for e in chosen:
                            eres = e["res"] * (
                                1.0
                                - (
                                    e["res_debuff_val"]
                                    if e["res_debuff_t"] > 0
                                    else 0.0
                                )
                            )
                            ex = 0.35 if e["mass"] <= 3 else 0.25
                            d = phys_dmg(atk_val * scale, e["def"]) + arts_dmg(
                                atk_val * ex, eres
                            )
                            e["hp"] -= d
                            o.dmg_dealt += d
                        o.atk_cd = interval
                        o.ammo -= 1
                        if o.ammo <= 0:
                            o.sk_active = False
                else:
                    cands = [
                        e
                        for e in in_r
                        if e["motion"] == "WALK" and e["levitate_t"] <= 0
                    ]
                    tgt = (
                        o.blocked[0]
                        if o.blocked
                        else (
                            min(cands, key=lambda x: x["rem_dist"]) if cands else None
                        )
                    )
                    if tgt:
                        eres = tgt["res"] * (
                            1.0
                            - (
                                tgt["res_debuff_val"]
                                if tgt["res_debuff_t"] > 0
                                else 0.0
                            )
                        )
                        ex = 0.35 if tgt["mass"] <= 3 else 0.25
                        d = phys_dmg(atk_val, tgt["def"]) + arts_dmg(atk_val * ex, eres)
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                        o.atk_cd = interval
                continue

            if o.name == "蕾缪安":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng or e["wanted"]
                ]
                if in_r:
                    tgt = min(in_r, key=lambda x: (x["def"], x["rem_dist"]))
                    d = phys_dmg(atk_val, tgt["def"]) * (1.15 if tgt["wanted"] else 1.0)
                    tgt["hp"] -= d
                    o.dmg_dealt += d
                    o.atk_cd = interval
                    if o.skill_idx == 2 and o.sk_active:
                        o.ammo -= 1
                        if o.ammo <= 0:
                            o.sk_active = False
                continue

            if o.name == "艾雅法拉":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    if o.skill_idx == 3 and o.sk_active:
                        in_r.sort(key=lambda x: x["rem_dist"])
                        for e2 in in_r[: int(o.bb.get("attack@max_target", 5))]:
                            eres = e2["res"] * (
                                1.0
                                - (
                                    e2["res_debuff_val"]
                                    if e2["res_debuff_t"] > 0
                                    else 0.0
                                )
                            )
                            d = arts_dmg(atk_val, eres)
                            e2["hp"] -= d
                            o.dmg_dealt += d
                    else:
                        tgt = min(in_r, key=lambda x: x["rem_dist"])
                        if o.skill_idx == 2 and o.charges > 0:
                            o.charges -= 1
                            s_main = o.bb.get("fk", 3.1)
                            s_spl = o.bb.get("atk_scale_2", 1.55)
                            r_deb = abs(o.bb.get("magic_resistance", -0.2))
                            for e2 in visible_enemies:
                                if e2 is tgt:
                                    e2["res_debuff_val"] = max(
                                        e2["res_debuff_val"], r_deb
                                    )
                                    e2["res_debuff_t"] = 6.0
                                    d = arts_dmg(
                                        atk_val * s_main,
                                        e2["res"] * (1.0 - e2["res_debuff_val"]),
                                    )
                                    e2["hp"] -= d
                                    o.dmg_dealt += d
                                elif (
                                    math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"])
                                    <= 1.25
                                ):
                                    e2["res_debuff_val"] = max(
                                        e2["res_debuff_val"], r_deb
                                    )
                                    e2["res_debuff_t"] = 6.0
                                    d = arts_dmg(
                                        atk_val * s_spl,
                                        e2["res"] * (1.0 - e2["res_debuff_val"]),
                                    )
                                    e2["hp"] -= d
                                    o.dmg_dealt += d
                        else:
                            eres = tgt["res"] * (
                                1.0
                                - (
                                    tgt["res_debuff_val"]
                                    if tgt["res_debuff_t"] > 0
                                    else 0.0
                                )
                            )
                            d = arts_dmg(atk_val, eres)
                            tgt["hp"] -= d
                            o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "灰烬":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    tgt = min(
                        in_r,
                        key=lambda x: (0 if x["motion"] == "FLY" else 1, x["rem_dist"]),
                    )
                    if o.skill_idx == 2 and o.sk_active:
                        sc = (
                            float(
                                o.bb.get(
                                    "ash_s_2[atk_scale].atk_scale",
                                    2.1 if o.skill_lv >= 7 else 1.8,
                                )
                            )
                            if tgt["stun_t"] > 0
                            else 1.0
                        )
                        d = phys_dmg(atk_val * sc, tgt["def"])
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                        o.ammo -= 1
                        if o.ammo <= 0:
                            o.sk_active = False
                    else:
                        hits = 2 if (o.skill_idx == 1 and o.sk_active) else 1
                        for _ in range(hits):
                            d = phys_dmg(atk_val, tgt["def"])
                            tgt["hp"] -= d
                            o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "能天使":
                in_r = [
                    e
                    for e in visible_enemies
                    if (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    tgt = min(
                        in_r,
                        key=lambda x: (0 if x["motion"] == "FLY" else 1, x["rem_dist"]),
                    )
                    if o.skill_idx == 2 and o.sk_active:
                        sc = o.bb.get("attack@atk_scale", 1.1)
                        d = 4 * phys_dmg(atk_val * sc, tgt["def"])
                    else:
                        d = phys_dmg(atk_val, tgt["def"])
                    tgt["hp"] -= d
                    o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "迷迭香":
                in_r = [
                    e
                    for e in visible_enemies
                    if e["motion"] == "WALK"
                    and e["levitate_t"] <= 0
                    and (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    tgt = min(in_r, key=lambda x: x["rem_dist"])
                    rad = 1.5 if (o.skill_idx == 2 and o.sk_active) else 1.0
                    aftershocks = 3 if (o.skill_idx == 2 and o.sk_active) else 1
                    for e2 in visible_enemies:
                        if (
                            e2["motion"] == "WALK"
                            and math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"])
                            <= rad
                        ):
                            eff_d = max(0.0, e2["def"] - 90.0)
                            d = phys_dmg(atk_val, eff_d) + aftershocks * phys_dmg(
                                atk_val * 0.5, eff_d
                            )
                            e2["hp"] -= d
                            o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "斩业星熊":
                tgt = o.blocked[0] if o.blocked else None
                if tgt is None:
                    cands = [
                        e
                        for e in visible_enemies
                        if e["motion"] == "WALK"
                        and e["levitate_t"] <= 0
                        and (int(round(e["x"])), int(round(e["y"]))) in rng
                    ]
                    tgt = min(cands, key=lambda x: x["rem_dist"]) if cands else None
                if tgt:
                    if o.skill_idx == 2 and o.sp_type == "INCREASE_WHEN_ATTACK":
                        o.sp = min(o.sp_cost, o.sp + 1.0)
                        if o.sp >= o.sp_cost - 1e-9:
                            o.sp = 0.0
                            o.sk_activations += 1
                            s_atk = o.bb.get(
                                "attack@atk_scale", 0.7 if o.skill_lv >= 7 else 0.55
                            )
                            s_sh = o.bb.get(
                                "shield_atk_scale", 1.1 if o.skill_lv >= 7 else 0.95
                            )
                            h_rat = o.bb.get("heal_ratio", 0.15)
                            hit_tgts = list(o.blocked) if o.blocked else [tgt]
                            for bt in hit_tgts:
                                d3 = 3 * phys_dmg(atk_val * s_atk, bt["def"])
                                bt["hp"] -= d3
                                o.dmg_dealt += d3
                            shield_dmg_total = 0.0
                            for e2 in visible_enemies:
                                if math.hypot(e2["x"] - o.x, e2["y"] - o.y) <= 1.55:
                                    eres2 = e2["res"] * (
                                        1.0
                                        - (
                                            e2["res_debuff_val"]
                                            if e2["res_debuff_t"] > 0
                                            else 0.0
                                        )
                                    )
                                    ds = 2 * arts_dmg(atk_val * s_sh, eres2)
                                    e2["hp"] -= ds
                                    e2["sluggish_t"] = max(e2["sluggish_t"], 1.0)
                                    o.dmg_dealt += ds
                                    shield_dmg_total += ds
                            if shield_dmg_total > 0:
                                o.hp = min(o.max_hp, o.hp + shield_dmg_total * h_rat)
                                o.heal_done += shield_dmg_total * h_rat
                        else:
                            d = phys_dmg(atk_val, tgt["def"])
                            tgt["hp"] -= d
                            o.dmg_dealt += d
                    elif o.sk_active:
                        eres = tgt["res"] * (
                            1.0
                            - (
                                tgt["res_debuff_val"]
                                if tgt["res_debuff_t"] > 0
                                else 0.0
                            )
                        )
                        d = arts_dmg(atk_val, eres)
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                    else:
                        d = phys_dmg(atk_val, tgt["def"])
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "丰川祥子":
                if o.blocked:
                    tgt, is_r = o.blocked[0], False
                else:
                    in_r = [
                        e
                        for e in visible_enemies
                        if (int(round(e["x"])), int(round(e["y"]))) in rng
                    ]
                    tgt, is_r = (
                        (min(in_r, key=lambda x: x["rem_dist"]), True)
                        if in_r
                        else (None, False)
                    )
                if tgt:
                    o.sakiko_notes = min(10, o.sakiko_notes + 1)
                    def_pen = 0.03 * o.sakiko_notes
                    hits = 2 if o.sakiko_fever_t > 0 else 1
                    for _ in range(hits):
                        d = phys_dmg(
                            atk_val * (0.8 if is_r else 1.0),
                            tgt["def"] * (1.0 - def_pen),
                        )
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                    if o.sakiko_fever_t <= 0:
                        o.sakiko_fever += 3.0 * hits
                        if o.sakiko_fever >= 100.0:
                            o.sakiko_fever = 0.0
                            o.sakiko_fever_t = 15.0
                    o.atk_cd = interval
                continue

            if o.name == "煌":
                if o.blocked:
                    tgts = list(o.blocked)
                else:
                    in_r = [
                        e
                        for e in visible_enemies
                        if e["motion"] == "WALK"
                        and e["levitate_t"] <= 0
                        and (int(round(e["x"])), int(round(e["y"]))) in rng
                    ]
                    in_r.sort(key=lambda x: x["rem_dist"])
                    tgts = in_r[: o.current_block()]
                if tgts:
                    for tgt in tgts:
                        d = phys_dmg(atk_val, tgt["def"])
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "塞雷娅":
                if o.blocked:
                    tgt = o.blocked[0]
                    d = phys_dmg(atk_val, tgt["def"])
                    tgt["hp"] -= d
                    o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            if o.name == "史尔特尔":
                in_r = [
                    e
                    for e in visible_enemies
                    if e["motion"] == "WALK"
                    and e["levitate_t"] <= 0
                    and (int(round(e["x"])), int(round(e["y"]))) in rng
                ]
                if in_r:
                    in_r.sort(key=lambda x: x["rem_dist"])
                    tgts = in_r[:2] if (o.skill_idx == 2 and o.sk_active) else in_r[:1]
                    bonus = (
                        1.5
                        if (o.skill_idx == 2 and o.sk_active and len(tgts) == 1)
                        else 1.0
                    )
                    for tgt in tgts:
                        eres = max(0.0, tgt["res"] - 12.0) * (
                            1.0
                            - (
                                tgt["res_debuff_val"]
                                if tgt["res_debuff_t"] > 0
                                else 0.0
                            )
                        )
                        d = arts_dmg(atk_val * bonus, eres)
                        tgt["hp"] -= d
                        o.dmg_dealt += d
                    o.atk_cd = interval
                continue

            # Generic branch-aware fallback (supports any non-specialized operator via subProfessionId + blackboard)
            if o.sub_prof == "bearer" and o.sk_active:
                continue
            if o.sub_prof == "phalanx" and not o.sk_active:
                continue

            if o.profession == "MEDIC":
                injured = [
                    a for a in alive_ops if a.pos in rng and a.hp < a.max_hp - 1e-6
                ]
                if injured:
                    injured.sort(key=lambda a: a.hp / a.max_hp)
                    base_cnt = 3 if o.sub_prof in ("ringhealer", "chainhealer") else 1
                    extra_cnt = (
                        int(o.bb.get("attack@max_target", o.bb.get("max_target", 0)))
                        if o.sk_active
                        else 0
                    )
                    heal_cnt = max(base_cnt, extra_cnt) if extra_cnt > 0 else base_cnt
                    h_mul = (
                        float(o.bb.get("heal_scale", o.bb.get("atk_scale", 1.0)))
                        if o.sk_active
                        else 1.0
                    )
                    for a in injured[:heal_cnt]:
                        _heal_ally(o, a, atk_val * h_mul)
                    o.atk_cd = interval
                continue

            can_hit_air = o.position == "RANGED" or o.sub_prof == "lord"
            in_r = [
                e
                for e in visible_enemies
                if (can_hit_air or (e["motion"] == "WALK" and e["levitate_t"] <= 0))
                and (int(round(e["x"])), int(round(e["y"]))) in rng
            ]
            if not in_r and not o.blocked:
                continue

            # Determine targets by sub-profession
            if o.sub_prof == "phalanx" and o.sk_active:
                tgts = list(in_r)
                is_ranged_hit = False
            elif o.sub_prof == "centurion":
                if o.blocked:
                    tgts = list(o.blocked)
                else:
                    in_r.sort(key=lambda x: x["rem_dist"])
                    tgts = in_r[: max(1, o.current_block())]
                is_ranged_hit = False
            elif o.sub_prof == "fastshot":
                fly = [e for e in in_r if e["motion"] == "FLY"]
                pool = fly if fly else in_r
                pool.sort(key=lambda x: x["rem_dist"])
                max_t_cnt = (
                    int(o.bb.get("attack@max_target", o.bb.get("max_target", 1)))
                    if o.sk_active
                    else 1
                )
                tgts = pool[: max(1, max_t_cnt)]
                is_ranged_hit = False
            else:
                if o.blocked:
                    tgts = [o.blocked[0]]
                    is_ranged_hit = False
                else:
                    in_r.sort(key=lambda x: x["rem_dist"])
                    max_t_cnt = (
                        int(o.bb.get("attack@max_target", o.bb.get("max_target", 1)))
                        if o.sk_active
                        else 1
                    )
                    tgts = in_r[: max(1, max_t_cnt)]
                    is_ranged_hit = o.sub_prof == "lord"

            if tgts:
                # Attack-recovery SP & auto power-strike
                strike_scale = 1.0
                strike_hits = 1
                is_instant_strike = o.dur == 0 or (o.dur < 0 and o.sp_cost <= 10)
                if (
                    not o.sk_active
                    and o.sp_type == "INCREASE_WHEN_ATTACK"
                    and o.sp_cost > 0
                ):
                    o.sp = min(o.sp_cost, o.sp + 1.0)
                    if o.sp >= o.sp_cost - 1e-9:
                        if o.skill_type == "AUTO" and is_instant_strike:
                            o.sp = 0.0
                            o.sk_activations += 1
                            strike_scale = float(o.bb.get("atk_scale", 1.0))
                            strike_hits = max(1, int(o.bb.get("times", 1)))
                        elif o.skill_type == "AUTO":
                            o.activate_skill()
                elif (
                    not o.sk_active
                    and o.skill_type == "AUTO"
                    and o.dur == 0
                    and o.sp >= o.sp_cost - 1e-9
                    and o.sp_cost > 0
                ):
                    o.sp = 0.0
                    o.sk_activations += 1
                    strike_scale = float(o.bb.get("atk_scale", 1.0))
                    strike_hits = max(1, int(o.bb.get("times", 1)))
                elif o.sk_active:
                    strike_scale = float(o.bb.get("atk_scale", 1.0))
                    strike_hits = max(1, int(o.bb.get("times", 1)))

                is_arts = (
                    o.profession == "CASTER"
                    or o.sub_prof
                    in (
                        "slower",
                        "artsfghter",
                        "mystic",
                        "chain",
                        "phalanx",
                        "splashcaster",
                        "blastcaster",
                    )
                    or (o.sub_prof == "artsprotector" and o.sk_active)
                )
                is_splash = o.sub_prof in ("splashcaster", "aoesniper", "siegesniper")
                ranged_mul = 0.8 if is_ranged_hit else 1.0
                eff_hit_atk = atk_val * ranged_mul * strike_scale

                for tgt in tgts:
                    for _ in range(strike_hits):
                        if is_splash:
                            for e2 in visible_enemies:
                                if (
                                    math.hypot(e2["x"] - tgt["x"], e2["y"] - tgt["y"])
                                    <= 1.1
                                ):
                                    if is_arts:
                                        eres = e2["res"] * (
                                            1.0
                                            - (
                                                e2["res_debuff_val"]
                                                if e2["res_debuff_t"] > 0
                                                else 0.0
                                            )
                                        )
                                        d = arts_dmg(eff_hit_atk, eres)
                                    else:
                                        d = phys_dmg(eff_hit_atk, e2["def"])
                                    e2["hp"] -= d
                                    o.dmg_dealt += d
                        else:
                            if is_arts:
                                eres = tgt["res"] * (
                                    1.0
                                    - (
                                        tgt["res_debuff_val"]
                                        if tgt["res_debuff_t"] > 0
                                        else 0.0
                                    )
                                )
                                d = arts_dmg(eff_hit_atk, eres)
                            else:
                                d = phys_dmg(eff_hit_atk, tgt["def"])
                            tgt["hp"] -= d
                            o.dmg_dealt += d
                o.atk_cd = interval

        # Awake non-medic operators attack sleeping allies/traps in range to wake them up (act42side)
        if ctx.sleep_tiles:
            for o in alive_ops:
                if o.dream_sleeping or o.profession == "MEDIC" or o.atk_cd > 1e-9:
                    continue
                if o.sbell_self_freeze_t > 0 or o.freeze_t > 0 or o.chant > 0:
                    continue
                if o.name == "圣聆初雪" and not o.sk_active:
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
                kills += 1
                if ctx.kill_to_add_cost > 0:
                    dp = min(99.0, dp + ctx.kill_to_add_cost)
                _on_enemy_killed(e, alive_ops, t)

        # Enemy attacks
        visible_enemies = [
            e
            for e in spawns
            if e["alive"] and not e["hidden"] and not e["dead"] and not e["leaked"]
        ]
        alive_ops = [o for o in ops if o.alive]
        for e in visible_enemies:
            # ForeverEnhance (圣堂剑士: consume 1 ammo every 6s for permanent +20% ATK & +20% SPD)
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
            # Native enemy_1070_iced (虚幻) bomb skill: no regular auto-attack, 5s CD/initCD,
            # targets last-deployed non-flying op in range, deals 100% ARTS AoE (8-neighbor) + 10s cold.
            if e.get("_native_bomb"):
                e["_bomb_cd"] = max(0.0, e.get("_bomb_cd", 5.0) - dt)
                if e["_bomb_cd"] <= 1e-9:
                    bomb_r = float(e.get("skill_range_r", e.get("range_r", 2.5)))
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
                                <= 1.5 + 1e-6
                            ):
                                att = (
                                    e
                                    if (sop is tgt and e["invincible_t"] <= 0)
                                    else None
                                )
                                sop.take_damage(
                                    e["atk"],
                                    "MAGIC",
                                    alive_ops,
                                    attacker=att,
                                    reflect_ranged=False,
                                )
                                if sop.alive:
                                    sop.apply_cold(10.0)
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
                        e["_bomb_cd"] = 5.0
                continue
            e_aspd = 70.0 if e["cold_t"] > 0 else 100.0
            e["atk_cd"] = max(0.0, e["atk_cd"] - dt)
            if e["atk_cd"] > 1e-9:
                continue
            targets = []
            if e["blocked_by"] is not None and e["blocked_by"].alive:
                targets = [e["blocked_by"]]
            elif e["ranged"]:
                cands = [
                    o
                    for o in alive_ops
                    if math.hypot(e["x"] - o.x, e["y"] - o.y) <= e["range_r"] + 1e-6
                ]
                cands.sort(key=lambda x: x.deploy_order, reverse=True)
                targets = cands[: max(1, int(e.get("multi_target", 1)))]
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
                        _ek = e.get("key")
                        _ice_mul = 1.0
                        if tgt_op.freeze_t > 0:
                            if _ek == "enemy_1069_icebrk":
                                _ice_mul = 2.5
                            elif _ek in ("enemy_1065_snwolf", "enemy_1064_snsbr"):
                                _ice_mul = 1.5
                        eff_dmg_atk = dmg_atk * _ice_mul
                        tgt_op.take_damage(
                            eff_dmg_atk,
                            e["dmg_type"],
                            alive_ops,
                            attacker=att,
                            reflect_ranged=reflect_ranged,
                        )
                        if tgt_op.alive and e.get("key") == "enemy_1068_snmage":
                            e["_atk_cnt"] = e.get("_atk_cnt", 0) + 1
                            if e["_atk_cnt"] % 3 == 0:
                                tgt_op.apply_cold(10.0)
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
                if e["hp"] <= 0 and not e["dead"]:
                    e["dead"] = True
                    e["alive"] = False
                    if e["blocked_by"]:
                        if e in e["blocked_by"].blocked:
                            e["blocked_by"].blocked.remove(e)
                        e["blocked_by"] = None
                    kills += 1
                    if ctx.kill_to_add_cost > 0:
                        dp = min(99.0, dp + ctx.kill_to_add_cost)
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
        "deaths": deaths,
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
            }
            for o in ops
        ],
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
                f"  {st['name']:<8}@{str(st['pos']):<6}: minHP={st['min_hp']:6.1f}/{st['max_hp']:6.1f} "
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
                        ranged_pad=ranged_pad,
                        tick_hook=tick_hook,
                        action_lag=lag,
                        click_delay=click_delay,
                        prefer_right=pr,
                        max_t=max_t,
                    )
                    min_st = (
                        min(r["op_stats"], key=lambda x: x["min_pct"])
                        if r["op_stats"]
                        else {"min_pct": 100.0, "name": "-"}
                    )
                    rev = any(st["sbell_rev"] or st["ego"] for st in r["op_stats"])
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
