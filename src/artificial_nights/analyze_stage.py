#!/usr/bin/env python3
"""
Step 2 通用关卡波次时间轴、咽喉统计与远程敌人射程安全位分析工具（可复用）：
读取 temp/ 下的关卡 JSON 与 enemies_*.json，纯沙箱内运行，输出：
  1. 总敌人数、按终/起点与敌种汇总统计
  2. 全图高流量咽喉地块排名（最省部署位的交汇点候选）
  3. 逐怪出生与到达各咽喉/蓝门的精确时间轴（自动支持 WAIT / DISAPPEAR / APPEAR / WALK BFS / FLY 直线）
  4. 特殊机制敌方摘要（自回血 regen、狂暴掉血 drain、远程 rangeRadius、精英/领袖）
  5. 所有远程敌人路线对全图每个可部署 MELEE/RANGED 地块的欧氏距离与暴露时长安全检查
"""

import argparse
import json
import math
import os
from collections import Counter, deque

try:
    from artificial_nights.data import (
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        load_stage_meta,
        resolve_stage_token_insts,
        rotate_range_grids,
    )
except ImportError:
    from data import (
        discover_stage_dir_assets,
        discover_stage_enemies,
        discover_stage_meta,
        load_stage_meta,
        resolve_stage_token_insts,
        rotate_range_grids,
    )


def to_maa(pos, rows):
    return (pos["col"], (rows - 1) - pos["row"])


def bfs_path(start, goal, walkable, dirs=((1, 0), (-1, 0), (0, 1), (0, -1))):
    if start == goal:
        return [start]
    q = deque([(start, [start])])
    vis = {start}
    while q:
        u, path = q.popleft()
        if u == goal:
            return path
        for dx, dy in dirs:
            v = (u[0] + dx, u[1] + dy)
            if v in walkable and v not in vis:
                vis.add(v)
                q.append((v, path + [v]))
    return None


def parse_route(route, rows, walkable, dirs=((1, 0), (-1, 0), (0, 1), (0, -1))):
    sp = to_maa(route["startPosition"], rows)
    ep = to_maa(route["endPosition"], rows)
    motion = route.get("motionMode", "WALK")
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
            path = bfs_path(cur, target, walkable, dirs=dirs)
            if path is None:
                d = math.hypot(target[0] - cur[0], target[1] - cur[1])
                segs.append(("MOVE", cur, target, d))
            else:
                for i in range(len(path) - 1):
                    segs.append(("MOVE", path[i], path[i + 1], 1.0))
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
            pos = to_maa(cp["position"], rows)
            segs.append(("APPEAR", cur, pos, 0.0))
            cur = pos
        elif t == "MOVE":
            move_to(to_maa(cp["position"], rows))

    if cur != ep:
        move_to(ep)
    return sp, ep, motion, segs


def analyze_stage(
    level_path,
    enemies_path=None,
    top_chokes=8,
    max_timeline_rows=120,
    stage_meta_path=None,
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
                f"未指定 enemies_json 且未能从 {level_path} 同目录自动发现 enemies.json"
            )
        enemies_path = str(auto_e)
    if stage_meta_path is None:
        auto_m = discover_stage_meta(level_path)
        if auto_m is not None:
            stage_meta_path = str(auto_m)
    stage_meta = load_stage_meta(stage_meta_path)

    with open(level_path, encoding="utf-8") as f:
        lv = json.load(f)
    with open(enemies_path, encoding="utf-8") as f:
        edb = json.load(f)

    grid = lv["mapData"]["map"]
    tiles = lv["mapData"]["tiles"]
    rows, cols = len(grid), len(grid[0])
    opts = lv.get("options", {})
    move_mul = float(opts.get("moveMultiplier", 0.5))
    walkable = {
        (x, y)
        for y in range(rows)
        for x in range(cols)
        if tiles[grid[y][x]].get("passableMask") == "ALL"
    }
    deployables = []
    for y in range(rows):
        for x in range(cols):
            t = tiles[grid[y][x]]
            bt = t.get("buildableType")
            if bt in ("MELEE", "RANGED", "ALL"):
                deployables.append((x, y, bt, t.get("tileKey", "")))

    print(f"=== Stage Analysis: {level_path} ===")
    print(
        f"Map: {cols}x{rows} | initCost={opts.get('initialCost')} costInc={opts.get('costIncreaseTime')}s "
        f"| charLimit={opts.get('characterLimit')} | life={opts.get('maxLifePoint')} | moveMul={move_mul}"
    )

    spawns = []
    tile_traffic = Counter()
    ranged_routes = {}  # (enemy_key, route_idx) -> (enemy_info, segs)
    waves = lv.get("waves", [])
    multi_wave = len(waves) > 1
    wave_summaries = []
    t_frag = 0.0

    for wi, w in enumerate(waves):
        w_pre = float(w.get("preDelay", 0.0))
        w_post = float(w.get("postDelay", 0.0))
        w_max_wait = float(w.get("maxTimeWaitingForNextWave", -1.0))
        t_frag += w_pre
        w_rel = w_pre
        w_spawn_end = w_pre
        w_block_cnt = 0
        w_total_cnt = 0
        for fi, frag in enumerate(w.get("fragments", [])):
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
                b = edb.get(k)
                if not b:
                    continue
                attrs = b.get("attrs") or b.get("attributes") or {}
                ridx = act["routeIndex"]
                sp, ep, motion, segs = parse_route(lv["routes"][ridx], rows, walkable)
                spd = max(0.01, float(attrs.get("moveSpeed", 1.0)) * move_mul)

                total_t = 0.0
                visible_t = 0.0
                total_dist = 0.0
                key_times = {sp: 0.0}
                visited_cells = {sp}
                for kind, u, v, val in segs:
                    if kind == "WAIT":
                        total_t += val
                        visible_t += val
                    elif kind == "WAIT_HIDDEN":
                        total_t += val
                    elif kind == "APPEAR":
                        visited_cells.add(v)
                        key_times.setdefault(v, total_t)
                    elif kind == "MOVE":
                        dt_seg = val / spd
                        total_t += dt_seg
                        visible_t += dt_seg
                        total_dist += val
                        visited_cells.add(v)
                        key_times.setdefault(v, total_t)

                for cell in visited_cells:
                    tile_traffic[cell] += cnt

                has_boom = any(
                    (sk.get("prefabKey") == "Boom") for sk in (b.get("skills") or [])
                )
                if (b.get("applyWay") == "RANGED" or has_boom) and (
                    b.get("rangeRadius") or 0
                ) > 0:
                    ranged_routes[(k, ridx)] = (b, segs, spd)

                dont_block = bool(act.get("dontBlockWave", False))
                w_total_cnt += cnt
                if not dont_block and not b.get("notCountInTotal", False):
                    w_block_cnt += cnt

                for c in range(cnt):
                    ts = (
                        (w_rel + pre + c * itv)
                        if multi_wave
                        else (t_frag + pre + c * itv)
                    )
                    spawns.append(
                        {
                            "wave": wi,
                            "frag": fi,
                            "key": k,
                            "name": b["name"],
                            "route": ridx,
                            "motion": motion,
                            "start": sp,
                            "end": ep,
                            "t_spawn": ts,
                            "travel_t": total_t,
                            "visible_t": visible_t,
                            "t_end": ts + total_t,
                            "dist": total_dist,
                            "key_times": key_times,
                        }
                    )
            t_frag = frag_end
            w_rel = w_frag_end
            w_spawn_end = max(w_spawn_end, w_frag_end)
        wave_summaries.append(
            (wi, w_pre, w_post, w_max_wait, w_spawn_end, w_total_cnt, w_block_cnt)
        )

    if multi_wave:
        spawns.sort(key=lambda x: (x["wave"], x["t_spawn"]))
    else:
        spawns.sort(key=lambda x: x["t_spawn"])
    print(f"\nTotal Spawned Enemies: {len(spawns)}")

    if multi_wave:
        print(
            "\n--- Multi-Wave Schedule (Next wave starts after blocking enemies die OR maxWait elapses) ---"
        )
        cum_max = 0.0
        for wi, w_pre, w_post, w_max_wait, w_sp_end, w_tot, w_blk in wave_summaries:
            wait_s = f"{w_max_wait:.1f}s" if w_max_wait >= 0 else "INF(clear)"
            start_s = "0.0s" if wi == 0 else f"<= {cum_max:.1f}s (or earlier on clear)"
            print(
                f"  Wave {wi}: start={start_s:<30} | enemies={w_tot:2d} (blocking={w_blk:2d}) | spawnEnd=+{w_sp_end:.1f}s | maxWait={wait_s} | postDelay={w_post:.1f}s"
            )
            if w_max_wait >= 0:
                cum_max += w_sp_end + w_max_wait
            else:
                cum_max += w_sp_end

    sleep_deployables = [
        (x, y, bt, tk)
        for x, y, bt, tk in deployables
        if tk in ("tile_sleep_road", "tile_sleep_wall")
    ]
    if sleep_deployables:
        normal_melee = [
            (x, y)
            for x, y, bt, tk in deployables
            if bt in ("MELEE", "ALL")
            and tk not in ("tile_sleep_road", "tile_sleep_wall")
        ]
        normal_ranged = [
            (x, y)
            for x, y, bt, tk in deployables
            if bt == "RANGED" and tk not in ("tile_sleep_road", "tile_sleep_wall")
        ]
        sleep_melee = [
            (x, y) for x, y, bt, tk in sleep_deployables if bt in ("MELEE", "ALL")
        ]
        sleep_ranged = [(x, y) for x, y, bt, tk in sleep_deployables if bt == "RANGED"]
        print("\n--- Sleep Tiles (act42side) Deployable Breakdown ---")
        print(f"  NORMAL MELEE  ({len(normal_melee)}): {normal_melee}")
        print(f"  NORMAL RANGED ({len(normal_ranged)}): {normal_ranged}")
        print(f"  SLEEP  MELEE  ({len(sleep_melee)}): {sleep_melee}")
        print(f"  SLEEP  RANGED ({len(sleep_ranged)}): {sleep_ranged}")

    by_lane = Counter((s["start"], s["end"], s["motion"], s["name"]) for s in spawns)
    print("\n--- Breakdown by (Start -> End, Motion, Enemy) ---")
    for (sp, ep, mot, nm), cnt in sorted(
        by_lane.items(), key=lambda x: (x[0][1], x[0][0], -x[1])
    ):
        print(f"  {str(sp):<7} -> {str(ep):<7} [{mot:<4}] {nm:<14}: {cnt:3d}")

    # Special enemy highlights
    print("\n--- Special Enemies Summary ---")
    for ek, b in edb.items():
        attrs = b.get("attrs") or b.get("attributes") or {}
        drain = 0.0
        for tb in b.get("talentBlackboard") or []:
            if tb.get("key") == "periodic_damage.damage":
                drain = float(tb.get("value", 0.0))
        regen = float(attrs.get("hpRecoveryPerSec", 0.0))
        flags = []
        if b.get("levelType") in ("ELITE", "BOSS"):
            flags.append(b["levelType"])
        if b.get("motion") == "FLY":
            flags.append("FLY")
        if b.get("applyWay") == "RANGED":
            flags.append(f"RANGED(r={b.get('rangeRadius')})")
        if regen > 0:
            flags.append(f"REGEN={regen}/s")
        if drain > 0:
            flags.append(f"DRAIN={drain}/s")
        print(
            f"  {b['name']:<14} ({ek}): HP={attrs.get('maxHp')} ATK={attrs.get('atk')} "
            f"DEF={attrs.get('def')} RES={attrs.get('magicResistance')} SPD={attrs.get('moveSpeed')} "
            f"BAT={attrs.get('baseAttackTime')} W={attrs.get('massLevel')} Dmg={b.get('damageType')} | {', '.join(flags) or 'MELEE'}"
        )

    # Top traffic melee/road choke points (excluding start/end tiles)
    melee_set = {(x, y) for x, y, bt, _ in deployables if bt in ("MELEE", "ALL")}
    chokes = [(pt, cnt) for pt, cnt in tile_traffic.most_common() if pt in melee_set][
        :top_chokes
    ]
    print(f"\n--- Top {len(chokes)} High-Traffic Deployable MELEE Choke Tiles ---")
    for pt, cnt in chokes:
        print(
            f"  {str(pt):<8}: traversed by {cnt:3d}/{len(spawns)} enemies ({cnt * 100.0 / max(1, len(spawns)):5.1f}%)"
        )

    # Timeline table (capped for huge campaign stages)
    watch_pts = [pt for pt, _ in chokes[:4]]
    t_note = " (wave-relative t_spn!)" if multi_wave else ""
    print(
        f"\n--- Spawn & Arrival Timeline{t_note} (showing {min(len(spawns), max_timeline_rows)}/{len(spawns)}) ---"
    )
    hdr = f"{'#':>3} {'W/F':>4} {'t_spn':>6} {'R':>3} {'Start->End':<15} {'Name':<12} {'TravT':>6} "
    hdr += " ".join(f"t@{str(p):<6}" for p in watch_pts) + "  t_end"
    print(hdr)
    for idx, s in enumerate(spawns[:max_timeline_rows], 1):
        kt = s["key_times"]
        pts_str = " ".join(
            f"{s['t_spawn'] + kt[p]:8.1f}" if p in kt else "       -" for p in watch_pts
        )
        se = f"{s['start']}->{s['end']}"
        print(
            f"{idx:3d} {s['wave']}/{s['frag']:<2} {s['t_spawn']:6.1f} R{s['route']:<2d} "
            f"{se:<15} {s['name']:<12} {s['travel_t']:6.1f} {pts_str} {s['t_end']:6.1f}"
        )

    # Ranged enemy Euclidean threat matrix against ALL deployable tiles
    if ranged_routes:
        print("\n--- Ranged Enemy Euclidean Threat vs Deployable Tiles ---")
        by_enemy = {}
        for (ek, ridx), (b, segs, spd) in ranged_routes.items():
            pts = []
            hidden = False
            for kind, u, v, val in segs:
                if kind == "DISAPPEAR":
                    hidden = True
                elif kind == "APPEAR":
                    hidden = False
                elif kind == "WAIT" and not hidden:
                    pts.append((float(u[0]), float(u[1])))
                elif kind == "MOVE" and not hidden:
                    steps = max(1, int(round(val * 10)))
                    for i in range(steps + 1):
                        f = i / steps
                        pts.append((u[0] + (v[0] - u[0]) * f, u[1] + (v[1] - u[1]) * f))
            by_enemy.setdefault(ek, {"info": b, "spd": spd, "pts": []})["pts"].extend(
                pts
            )

        ranged_pad = 0.35
        for ek, rec in by_enemy.items():
            b = rec["info"]
            r = float(b.get("rangeRadius") or 0.0)
            pts = rec["pts"]
            if not pts:
                continue
            print(
                f"\n  Enemy [{b['name']}] ({ek}) rangeRadius={r} (hitbox_pad={r + ranged_pad:.2f}), dmgType={b.get('damageType')}:"
            )
            safe_ranged = []
            safe_melee = []
            marginal_tiles = []
            hit_tiles = []
            for x, y, bt, tk in deployables:
                dists = [math.hypot(px - x, py - y) for px, py in pts]
                min_d = min(dists)
                is_slp = tk in ("tile_sleep_road", "tile_sleep_wall")
                if min_d <= r + 1e-6:
                    hits = sum(1 for d in dists if d <= r + 1e-6)
                    hit_tiles.append((x, y, bt, is_slp, min_d, hits * 0.1))
                elif min_d <= r + ranged_pad + 1e-6:
                    marginal_tiles.append(
                        (x, y, bt + ("/SLEEP" if is_slp else ""), round(min_d, 2))
                    )
                else:
                    if bt == "RANGED":
                        safe_ranged.append(
                            (x, y, round(min_d, 2), "SLEEP")
                            if is_slp
                            else (x, y, round(min_d, 2))
                        )
                    else:
                        safe_melee.append(
                            (x, y, round(min_d, 2), "SLEEP")
                            if is_slp
                            else (x, y, round(min_d, 2))
                        )
            print(
                f"    SAFE RANGED (>{r + ranged_pad:.2f}) ({len(safe_ranged)}): {safe_ranged}"
            )
            print(
                f"    SAFE MELEE  (>{r + ranged_pad:.2f}) ({len(safe_melee)}): {safe_melee}"
            )
            if marginal_tiles:
                print(
                    f"    MARGINAL HITBOX ({r:.2f} < d <= {r + ranged_pad:.2f}, WILL BE HIT IN-GAME) ({len(marginal_tiles)}): {marginal_tiles}"
                )
            print(f"    EXPOSED (<={r:.2f}) ({len(hit_tiles)}):")
            for x, y, bt, is_slp, md, exp in sorted(
                hit_tiles, key=lambda z: (z[2], z[4])
            ):
                slp_tag = " [SLEEP]" if is_slp else ""
                print(
                    f"      ({x:2d},{y:2d}) [{bt:<6}]{slp_tag:<8} min_d={md:.2f} | exposed_path~={exp:.1f} tiles"
                )

    # Predefined directional traps / devices coverage (dynamically read rangeGrids from stage_meta)
    resolved_insts = resolve_stage_token_insts(lv, stage_meta)
    dir_map = {"LEFT": (-1, 0), "RIGHT": (1, 0), "UP": (0, -1), "DOWN": (0, 1)}
    dir_tokens = [
        tk
        for tk in resolved_insts
        if tk["direction"] in dir_map
        or (tk.get("active_skill") or {}).get("rangeGrids")
        or (tk.get("unit") or {}).get("rangeGrids")
    ]
    if dir_tokens:
        # Map alias -> (branch_name, phase_idx) if activated via branches
        alias_phase = {}
        for br_name, br in (lv.get("branches") or {}).items():
            for pi, ph in enumerate(br.get("phases") or []):
                for act in ph.get("actions") or []:
                    if act.get("actionType") == "ACTIVATE_PREDEFINED" and act.get(
                        "key"
                    ):
                        alias_phase[act["key"]] = (br_name, pi)

        dep_map = {(x, y): bt for x, y, bt, _ in deployables}
        tile_threats = {pt: [] for pt in dep_map}
        print("\n--- Predefined Devices / Traps Coverage ---")
        for tk in dir_tokens:
            alias = tk["alias"]
            ckey = tk["key"]
            bx, by = tk["pos"]
            dstr = tk["direction"]
            hidden = tk["hidden"]
            ask = tk.get("active_skill") or {}
            unit = tk.get("unit") or {}
            rng_grids = ask.get("rangeGrids") or unit.get("rangeGrids") or []
            rng_id = ask.get("rangeId") or unit.get("rangeId") or ""
            ph_info = alias_phase.get(alias)
            ph_tag = (
                f"{ph_info[0]}#P{ph_info[1]}"
                if ph_info
                else ("HIDDEN_UNUSED" if hidden else "INIT_ACTIVE")
            )
            hit_deps = []
            desc_txt = unit.get("description") or ""
            if ckey == "trap_235_hlnpcm":
                print(
                    f"  {alias:<20} ({ckey}) @({bx:2d},{by:2d}) SLEEPING_STATUE [入梦雕像(7SP，攻击唤醒+5费用+部署上限1)]"
                )
                continue
            is_friendly = ckey == "trap_237_hlnpcb" or (
                ask.get("skillType") == "MANUAL" and "伤害" not in desc_txt
            )
            if rng_grids and ckey != "trap_007_ballis":
                covered = rotate_range_grids(rng_grids, (bx, by), dstr, cols, rows)
                for cx, cy in sorted(covered):
                    if (cx, cy) in dep_map:
                        hit_deps.append((cx, cy))
                        if not is_friendly and ph_tag != "HIDDEN_UNUSED":
                            tile_threats[(cx, cy)].append(
                                (
                                    ph_info[1] if ph_info else -1,
                                    alias,
                                    rng_id or "RANGE",
                                )
                            )
                shape_tag = f"{rng_id or 'rng'}({'ally' if is_friendly else dstr})"
                if is_friendly:
                    ph_tag = "FRIENDLY_SUPPORT"
            elif ckey == "trap_010_frosts":
                for cx in range(max(0, bx - 2), min(cols, bx + 3)):
                    for cy in range(max(0, by - 2), min(rows, by + 3)):
                        if abs(cx - bx) + abs(cy - by) <= 2 and (cx, cy) in dep_map:
                            hit_deps.append((cx, cy))
                            if ph_tag != "HIDDEN_UNUSED":
                                tile_threats[(cx, cy)].append(
                                    (
                                        ph_info[1] if ph_info else -1,
                                        alias,
                                        "DIAMOND(r<=2)",
                                    )
                                )
                shape_tag = "x-1(r<=2)"
            elif ckey == "trap_237_hlnpcb":
                for cx in range(max(0, bx - 2), min(cols, bx + 3)):
                    for cy in range(max(0, by - 2), min(rows, by + 3)):
                        if (
                            max(abs(cx - bx), abs(cy - by)) <= 2
                            and (abs(cx - bx) + abs(cy - by)) <= 3
                            and (cx, cy) in dep_map
                        ):
                            hit_deps.append((cx, cy))
                shape_tag = "x-2(ally)"
                ph_tag = "FRIENDLY_SUPPORT"
            elif dstr in dir_map:
                dx, dy = dir_map[dstr]
                cx, cy = bx + dx, by + dy
                while 0 <= cx < cols and 0 <= cy < rows:
                    if (cx, cy) in dep_map:
                        hit_deps.append((cx, cy))
                        if ph_tag != "HIDDEN_UNUSED":
                            tile_threats[(cx, cy)].append(
                                (ph_info[1] if ph_info else -1, alias, dstr)
                            )
                    cx += dx
                    cy += dy
                shape_tag = dstr
            else:
                shape_tag = dstr
            print(
                f"  {alias:<20} ({ckey}) @({bx:2d},{by:2d}) {shape_tag:<12} [{ph_tag:<16}] -> hits deployables: {hit_deps}"
            )

        safe_all = sorted(pt for pt, th in tile_threats.items() if not th)
        print(f"  ALWAYS SAFE DEPLOYABLES ({len(safe_all)}): {safe_all}")
        if alias_phase:
            max_ph = max(v[1] for v in alias_phase.values())
            for cutoff in range(max_ph + 1):
                safe_before = sorted(
                    (pt[0], pt[1], dep_map[pt])
                    for pt, th in tile_threats.items()
                    if all(p >= cutoff for p, _, _ in th)
                )
                r_safe = [(x, y) for x, y, bt in safe_before if bt == "RANGED"]
                m_safe = [(x, y) for x, y, bt in safe_before if bt != "RANGED"]
                print(
                    f"  SAFE BEFORE Phase {cutoff}: RANGED({len(r_safe)})={r_safe} | MELEE({len(m_safe)})={m_safe}"
                )


def main():
    p = argparse.ArgumentParser(
        description="明日方舟关卡波次、咽喉与远程射程通用分析器"
    )
    p.add_argument(
        "level_json",
        help="关卡 level.json 路径，或关卡目录（如 temp/homework/9-12）",
    )
    p.add_argument(
        "enemies_json",
        nargs="?",
        default=None,
        help="enemies.json 路径（传入 temp/homework/<关卡> 或其 level.json 时可省略自动发现）",
    )
    p.add_argument(
        "--stage-meta",
        default=None,
        help="meta.json 路径（省略时自动从同目录发现）",
    )
    p.add_argument(
        "--top-chokes", type=int, default=8, help="显示前 N 个高流量地面咽喉"
    )
    p.add_argument("--max-rows", type=int, default=120, help="时间轴最大打印行数")
    args = p.parse_args()
    analyze_stage(
        args.level_json,
        args.enemies_json,
        top_chokes=args.top_chokes,
        max_timeline_rows=args.max_rows,
        stage_meta_path=args.stage_meta,
    )


if __name__ == "__main__":
    main()
