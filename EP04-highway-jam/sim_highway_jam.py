# -*- coding: utf-8 -*-
"""
EP04《1000 辆车高速堵车真凶》—— IDM+MOBIL 千车物理仿真与 390 场批量跑数引擎
权威物理模型参考：Improved IDM (Treiber & Kesting 2010) + 人类感知反应延迟 + MOBIL 换道模型
核心对照实验：Sugiyama 2008（环形幽灵堵车）与 Stern 2018（5% 匀速缓冲车消波）

严格遵循工程规范：
1. 仅依赖 numpy 与 Python 标准库；
2. 全部路径通过 BASE_DIR = Path(__file__).resolve().parent 动态解析；
3. 零碰撞防穿模硬约束（净距 s > 0.5 m，v >= 0），末尾执行全自动物理自检断言。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# =============================================================================
# 1. 全局路径与物理常量定义
# =============================================================================
BASE_DIR = Path(__file__).resolve().parent
EXPORT_DIR = BASE_DIR / "exports_phase1"

# 道路与时间步规格（3 车道封闭环形高速，5Hz 连续仿真）
ROAD_LEN = 15000.0          # 环形高速总长 (m) = 15.0 km
N_LANES = 3                 # 车道数：0=左快车道, 1=中间道, 2=右慢车道
DT = 0.2                    # 仿真步长 (s) -> 5Hz
T_MAX = 600.0               # 单场总时长 (s)
N_STEPS = int(round(T_MAX / DT))  # 3000 步

# 车辆几何与 IDM 纵向动力学基准参数
CAR_LEN = 4.5               # 车长 (m)
S0_DEFAULT = 2.0            # 最小静止净距 (m)
A_MAX_DEFAULT = 1.4         # 最大舒适加速度 (m/s^2)
B_COMF_DEFAULT = 2.0        # 舒适减速度 (m/s^2)
B_EMERG = -6.0              # 紧急制动上限 (m/s^2)
FREE_FLOW_REF_KMH = 115.0   # 理想自由流参考速度 (km/h)，用于延误时间债计算
FREE_FLOW_REF_MS = FREE_FLOW_REF_KMH / 3.6
JAM_SPEED_THRESH_MS = 40.0 / 3.6  # 严重拥堵速度阈值 40 km/h (11.111 m/s)
HARD_BRAKE_THRESH = -3.0    # 急刹判定阈值 (m/s^2)

# 角色编码
ROLE_NORMAL = 0             # 普通车
ROLE_LEFT_HOG = 1           # 左道龟速车
ROLE_AGGRESSIVE_CUT = 2     # 蛇形加塞狗
ROLE_BUFFER_ACC = 3         # 匀速缓冲车（Stern 2018 消波策略）

ROLE_NAMES = {
    ROLE_NORMAL: "NORMAL",
    ROLE_LEFT_HOG: "LEFT_HOG",
    ROLE_AGGRESSIVE_CUT: "AGGRESSIVE_CUT",
    ROLE_BUFFER_ACC: "BUFFER_ACC",
}

# 延迟环形缓冲区长度（最大延迟步数 5 + 当前写入槽 = 6）
BUF_LEN = 6

# 实验种子与场景定义
SEEDS = list(range(5001, 5031))  # 30 组固定随机种子
EXP_A_SCENARIOS = ["BASELINE", "BRAKE_TAP", "LEFT_HOG", "AGGRESSIVE_CUT"]
EXP_C_SCENARIOS = ["CHAOS_MIX", "BUFFER_5PCT"]
EXP_D_DENSITIES = [10, 14, 18, 22, 26, 30, 34]  # 单车道密度 (veh/km)
EXP_D_COUNTS = [int(d * (ROAD_LEN / 1000.0) * N_LANES) for d in EXP_D_DENSITIES]
# 对应总车数: [450, 630, 810, 990, 1170, 1350, 1530]


# =============================================================================
# 2. 向量化 IIDM 加速度核心公式
# =============================================================================
def compute_iidm_acc(
    v: np.ndarray,
    v0: np.ndarray,
    s: np.ndarray,
    dv: np.ndarray,
    a_max: np.ndarray,
    b_comf: np.ndarray,
    T_hw: np.ndarray,
    s0: float = S0_DEFAULT,
) -> np.ndarray:
    """
    高速无分支向量化 Improved IDM (Treiber & Kesting 2010) 纵向加速度计算。
    """
    s_safe = np.maximum(s, 0.15)
    ab_term = 2.0 * np.sqrt(a_max * b_comf)
    s_star = s0 + np.maximum(0.0, v * T_hw + (v * dv) / ab_term)
    z = s_star / s_safe

    v_ratio = v / v0
    v_ratio2 = v_ratio * v_ratio
    a_free_below = a_max * (1.0 - v_ratio2 * v_ratio2)

    # v > v0 时的平滑回落自由流加速度
    inv_ratio = v0 / np.maximum(v, 0.1)
    inv_ratio2 = inv_ratio * inv_ratio
    a_free_above = -b_comf * (1.0 - inv_ratio2 * inv_ratio2)

    below_v0 = v <= v0
    a_free = np.where(below_v0, a_free_below, a_free_above)

    z_ge_1 = z >= 1.0
    a_z_ge_1 = a_max * (1.0 - z * z)

    # v <= v0 且 z < 1 时的平滑过渡项
    af_pos = np.maximum(a_free_below, 1e-4)
    pw = np.minimum(2.0 * a_max / af_pos, 24.0)
    z_clamped = np.minimum(z, 1.0)
    a_below_z_lt_1 = np.where(
        a_free_below > 1e-4,
        a_free_below * (1.0 - np.power(z_clamped, pw)),
        0.0,
    )

    acc_below = np.where(z_ge_1, a_z_ge_1, a_below_z_lt_1)
    acc_above = np.where(z_ge_1, a_free_above + a_z_ge_1, a_free_above)
    acc = np.where(below_v0, acc_below, acc_above)
    return np.clip(acc, B_EMERG, a_max)


def compute_iidm_acc_scalar_arrays(
    v: np.ndarray,
    v0: np.ndarray,
    s: np.ndarray,
    dv: np.ndarray,
    a_max: np.ndarray,
    b_comf: np.ndarray,
    T_hw: np.ndarray,
) -> np.ndarray:
    """MOBIL 换道试算专用的轻量向量化 IIDM 接口。"""
    return compute_iidm_acc(v, v0, s, dv, a_max, b_comf, T_hw, S0_DEFAULT)


# =============================================================================
# 3. 车道拓扑与前/后车关系快速查询
# =============================================================================
def get_lane_neighbors(
    x: np.ndarray,
    lane: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, List[np.ndarray]]:
    """
    一次性排序获取全路网 3 条车道的有序索引、前车 ID、后车 ID 及当前净距 s。
    返回:
        lead_idx: (N,) 每辆车的同车道前车索引
        foll_idx: (N,) 每辆车的同车道后车索引
        s_curr:   (N,) 每辆车与前车的净距 (m)
        lane_orders: 长度为 3 的列表，元素为各车道按 x 升序排列的车辆索引数组
    """
    n = x.shape[0]
    key = lane.astype(np.float64) * 1e6 + x
    order = np.argsort(key, kind="mergesort")
    counts = np.bincount(lane, minlength=N_LANES)

    lead_idx = np.empty(n, dtype=np.int32)
    foll_idx = np.empty(n, dtype=np.int32)
    s_curr = np.empty(n, dtype=np.float64)
    lane_orders: List[np.ndarray] = []

    offset = 0
    for l in range(N_LANES):
        c = int(counts[l])
        idx = order[offset : offset + c]
        offset += c
        lane_orders.append(idx)
        if c == 0:
            continue
        if c == 1:
            lead_idx[idx[0]] = idx[0]
            foll_idx[idx[0]] = idx[0]
            s_curr[idx[0]] = ROAD_LEN - CAR_LEN
            continue
        # 使用零拷贝切片替代 np.roll，大幅降低循环内函数调用开销
        lead_idx[idx[:-1]] = idx[1:]
        lead_idx[idx[-1]] = idx[0]
        foll_idx[idx[1:]] = idx[:-1]
        foll_idx[idx[0]] = idx[-1]
        xl = x[idx]
        dx = np.empty(c, dtype=np.float64)
        dx[:-1] = xl[1:] - xl[:-1]
        dx[-1] = (xl[0] - xl[-1]) + ROAD_LEN
        s_curr[idx] = dx - CAR_LEN

    return lead_idx, foll_idx, s_curr, lane_orders


# =============================================================================
# 4. 车辆初始状态与角色参数生成
# =============================================================================
def init_vehicles(
    n_cars: int,
    scenario: str,
    seed: int,
) -> Dict[str, Any]:
    """
    根据场景与随机种子初始化车辆位置、车道、速度、角色及个体参数。
    保证同一种子下 BASELINE 与 SINGLE_CUTTER_ISOLATED 的 t=0 初始状态 100% 相同。
    """
    rng = np.random.default_rng(seed)

    # 均匀分配车辆至 3 条车道（略带自然微扰，保持自由流平衡起点）
    per_lane = [n_cars // N_LANES] * N_LANES
    for rem in range(n_cars % N_LANES):
        per_lane[rem] += 1

    lane = np.empty(n_cars, dtype=np.int8)
    x = np.empty(n_cars, dtype=np.float64)
    role_id = np.full(n_cars, ROLE_NORMAL, dtype=np.int8)

    # 先按车道排布车辆编号：左道 -> 中道 -> 右道
    cursor = 0
    lane_slices: List[Tuple[int, int]] = []
    for l in range(N_LANES):
        c = per_lane[l]
        lane_slices.append((cursor, cursor + c))
        lane[cursor : cursor + c] = l
        spacing = ROAD_LEN / c
        # 均匀排布叠加轻微位置扰动，保证初始车流处于无自发急刹的平衡自由流起点
        jitter = rng.uniform(-min(1.0, 0.04 * spacing), min(1.0, 0.04 * spacing), size=c)
        base_x = (np.arange(c, dtype=np.float64) * spacing + l * (spacing / 3.0) + jitter) % ROAD_LEN
        x[cursor : cursor + c] = np.sort(base_x)
        cursor += c

    # 普通人类驾驶员个体参数（严格遵循规范分布）
    # 左道期望速度偏高、右道略低，整体落在 U(108, 122) km/h
    v0_kmh = np.empty(n_cars, dtype=np.float64)
    T_hw = np.empty(n_cars, dtype=np.float64)
    for l in range(N_LANES):
        s_i, e_i = lane_slices[l]
        c = e_i - s_i
        if l == 0:
            # 左快车道：期望速度偏高，车头时距偏紧凑（仍在 [1.15, 1.55] 内）
            v0_kmh[s_i:e_i] = rng.uniform(115.0, 122.0, size=c)
            T_hw[s_i:e_i] = rng.uniform(1.15, 1.38, size=c)
        elif l == 1:
            # 中间道
            v0_kmh[s_i:e_i] = rng.uniform(111.0, 119.0, size=c)
            T_hw[s_i:e_i] = rng.uniform(1.20, 1.46, size=c)
        else:
            # 右慢车道
            v0_kmh[s_i:e_i] = rng.uniform(108.0, 115.0, size=c)
            T_hw[s_i:e_i] = rng.uniform(1.25, 1.55, size=c)

    v0 = v0_kmh / 3.6
    delay_steps = rng.integers(3, 6, size=n_cars, dtype=np.int32)  # {3, 4, 5} -> 0.6s ~ 1.0s
    a_max = np.full(n_cars, A_MAX_DEFAULT, dtype=np.float64)
    b_comf = np.full(n_cars, B_COMF_DEFAULT, dtype=np.float64)

    # MOBIL 换道参数（普通车高速换道需保持礼让与安全车距，不贴脸别车）
    politeness = np.full(n_cars, 0.30, dtype=np.float64)
    b_safe = np.full(n_cars, 2.0, dtype=np.float64)
    delta_a_th = np.full(n_cars, 0.25, dtype=np.float64)
    min_lc_gap = np.full(n_cars, 16.0, dtype=np.float64)

    # 按场景配置特殊角色
    # 使用独立子 RNG，确保特殊角色采样不影响普通车基础参数
    role_rng = np.random.default_rng(seed + 100000)

    def assign_left_hogs(count: int) -> np.ndarray:
        s0_l, e0_l = lane_slices[0]
        c0 = e0_l - s0_l
        # 在左道按等间隔附近分散挑选龟速车，避免全部扎堆在一处
        step_pick = c0 / max(count, 1)
        chosen = []
        for k in range(count):
            idx_local = int((k * step_pick + role_rng.uniform(0.0, step_pick * 0.5)) % c0)
            chosen.append(s0_l + idx_local)
        chosen_arr = np.unique(np.array(chosen, dtype=np.int32))
        while chosen_arr.size < count:
            cand = int(role_rng.integers(s0_l, e0_l))
            if cand not in chosen_arr:
                chosen_arr = np.append(chosen_arr, cand)
        role_id[chosen_arr] = ROLE_LEFT_HOG
        v0[chosen_arr] = role_rng.uniform(78.0, 85.0, size=chosen_arr.size) / 3.6
        T_hw[chosen_arr] = role_rng.uniform(1.45, 1.75, size=chosen_arr.size)
        return chosen_arr

    def assign_aggressive_cutters(count: int, exclude: Optional[np.ndarray] = None) -> np.ndarray:
        avail = np.ones(n_cars, dtype=bool)
        if exclude is not None and exclude.size > 0:
            avail[exclude] = False
        pool = np.flatnonzero(avail)
        # 在 3 车道中按空间均匀分散挑选加塞狗
        stride = max(1, pool.size // count)
        offset = int(role_rng.integers(0, stride))
        chosen = pool[offset::stride][:count]
        role_id[chosen] = ROLE_AGGRESSIVE_CUT
        v0[chosen] = role_rng.uniform(128.0, 138.0, size=chosen.size) / 3.6
        T_hw[chosen] = role_rng.uniform(0.80, 1.00, size=chosen.size)
        delay_steps[chosen] = 3  # 激进驾驶者反应略快 (0.6s)
        a_max[chosen] = 1.65
        politeness[chosen] = 0.0
        b_safe[chosen] = 4.5     # 强行切入允许逼迫目标后车急刹至 -4.5 m/s^2
        delta_a_th[chosen] = 0.08
        min_lc_gap[chosen] = 5.5
        return chosen

    def assign_buffer_acc(count: int, exclude: Optional[np.ndarray] = None) -> np.ndarray:
        avail = np.ones(n_cars, dtype=bool)
        if exclude is not None and exclude.size > 0:
            avail[exclude] = False
        chosen_list = []
        # 优先在 3 条车道按空间均匀布放匀速缓冲车，形成全断面消波海绵阵
        per_l_buf = [count // N_LANES] * N_LANES
        for r in range(count % N_LANES):
            per_l_buf[r] += 1
        for l in range(N_LANES):
            s_i, e_i = lane_slices[l]
            lane_pool = np.array([idx for idx in range(s_i, e_i) if avail[idx]], dtype=np.int32)
            cnt_l = min(per_l_buf[l], lane_pool.size)
            if cnt_l <= 0:
                continue
            step_l = lane_pool.size / cnt_l
            for k in range(cnt_l):
                pos = int((k * step_l + step_l * 0.25) % lane_pool.size)
                chosen_list.append(int(lane_pool[pos]))
        chosen = np.unique(np.array(chosen_list, dtype=np.int32))
        role_id[chosen] = ROLE_BUFFER_ACC
        # Stern 2018 消波策略：长安全时距 T=2.4s、极低反应延迟 0.2s、平顺加减速、不主动频繁变道
        v0[chosen] = role_rng.uniform(106.0, 112.0, size=chosen.size) / 3.6
        T_hw[chosen] = 2.4
        delay_steps[chosen] = 1   # 0.2s 传感器瞬时响应
        a_max[chosen] = 0.85      # 平顺加速，绝不急踩油门追尾后再急刹
        b_comf[chosen] = 1.15     # 平顺提前缓减速吃掉刹车波
        politeness[chosen] = 0.85
        b_safe[chosen] = 1.2
        delta_a_th[chosen] = 1.80  # 极高换道门槛，不主动频繁变道
        min_lc_gap[chosen] = 14.0
        return chosen

    if scenario == "LEFT_HOG":
        assign_left_hogs(max(1, int(round(0.02 * n_cars))))
    elif scenario == "AGGRESSIVE_CUT":
        assign_aggressive_cutters(max(1, int(round(0.03 * n_cars))))
    elif scenario == "CHAOS_MIX":
        hogs = assign_left_hogs(max(1, int(round(0.02 * n_cars))))
        assign_aggressive_cutters(max(1, int(round(0.03 * n_cars))), exclude=hogs)
    elif scenario == "BUFFER_5PCT":
        hogs = assign_left_hogs(max(1, int(round(0.02 * n_cars))))
        cuts = assign_aggressive_cutters(max(1, int(round(0.03 * n_cars))), exclude=hogs)
        excl = np.concatenate([hogs, cuts])
        assign_buffer_acc(max(1, int(round(0.05 * n_cars))), exclude=excl)

    # 初始车速设定：按每辆车实际初始车距与所在车道中位平衡速度设起点，确保 t=0 零假急刹
    _, _, init_s, _ = get_lane_neighbors(x, lane)
    v_eq_indiv = np.minimum(v0, np.maximum(5.0, (init_s - S0_DEFAULT) / np.maximum(T_hw, 0.8)))
    v = np.empty(n_cars, dtype=np.float64)
    for l in range(N_LANES):
        s_i, e_i = lane_slices[l]
        # 同车道统一从平滑一致的平衡巡航速度起步（微小扰动 ±0.15 m/s），杜绝 t=0 邻车速度突变
        lane_v_eq = float(np.percentile(v_eq_indiv[s_i:e_i], 35))
        v[s_i:e_i] = np.minimum(v0[s_i:e_i], lane_v_eq) + rng.uniform(-0.15, 0.15, size=(e_i - s_i))
    v = np.clip(v, 3.0, v0)

    # 选定中道中心位置附近车辆，供 BRAKE_TAP / SINGLE_CUTTER_ISOLATED 使用
    s1_l, e1_l = lane_slices[1]
    mid_indices = np.arange(s1_l, e1_l, dtype=np.int32)
    target_idx = int(mid_indices[np.argmin(np.abs(x[mid_indices] - 7500.0))])

    return {
        "x": x,
        "lane": lane,
        "v": v,
        "role_id": role_id,
        "v0": v0,
        "T_hw": T_hw,
        "delay_steps": delay_steps,
        "a_max": a_max,
        "b_comf": b_comf,
        "politeness": politeness,
        "b_safe": b_safe,
        "delta_a_th": delta_a_th,
        "min_lc_gap": min_lc_gap,
        "target_idx": target_idx,
    }


# =============================================================================
# 5. MOBIL 换道执行模块（每 1.0 秒调用一次）
# =============================================================================
def perform_mobil_lane_changes(
    x: np.ndarray,
    lane: np.ndarray,
    v: np.ndarray,
    acc_curr: np.ndarray,
    role_id: np.ndarray,
    v0: np.ndarray,
    T_hw: np.ndarray,
    a_max: np.ndarray,
    b_comf: np.ndarray,
    politeness: np.ndarray,
    b_safe: np.ndarray,
    delta_a_th: np.ndarray,
    min_lc_gap: np.ndarray,
    lc_cooldown: np.ndarray,
    lead_idx: np.ndarray,
    foll_idx: np.ndarray,
    s_curr: np.ndarray,
    lane_orders: List[np.ndarray],
    rng: np.random.Generator,
    step_idx: int,
    single_cutter_idx: int = -1,
    single_cutter_active: bool = False,
    single_cutter_cuts_done: int = 0,
    single_cutter_log: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[int, int]:
    """
    向量化评估 MOBIL 换道并执行无冲突换道。
    返回: (总换道次数, 更新后的 single_cutter_cuts_done)
    """
    n = x.shape[0]
    t_now = step_idx * DT
    # 预先缓存各车道已排序的坐标
    lane_x = [x[lane_orders[l]] for l in range(N_LANES)]
    lane_len = [lane_orders[l].shape[0] for l in range(N_LANES)]

    # 筛选具备换道资格的车辆（冷却结束、非左道龟速车）
    eligible_mask = (lc_cooldown <= 0.0) & (role_id != ROLE_LEFT_HOG)
    # 匀速缓冲车极少变道（不主动频繁变道）
    eligible_mask &= (role_id != ROLE_BUFFER_ACC)

    # 若处于单加塞狗隔离实验且该车已达标（>= 5 次强行插队），切回普通礼让参数
    cand_indices = np.flatnonzero(eligible_mask)
    if cand_indices.size == 0:
        return 0, single_cutter_cuts_done

    # 记录本步每条车道已被换入占用的位置，防止同帧双车切入同一空隙
    reserved_x: List[List[float]] = [[], [], []]
    total_lc = 0

    # 为避免始终偏向同一侧车道，按步奇偶交替检查方向
    dir_order = (-1, 1) if (step_idx % 2 == 0) else (1, -1)

    # 预先计算原车道后车在候选车离开后的新加速度（加速换道评估）
    # 原后车 ob 的新前车变为候选车 c 的当前前车 lf
    ob_all = foll_idx[cand_indices]
    lf_all = lead_idx[cand_indices]
    s_ob_old = s_curr[ob_all]
    dv_ob_old = v[ob_all] - v[cand_indices]
    a_ob_old = compute_iidm_acc_scalar_arrays(
        v[ob_all], v0[ob_all], s_ob_old, dv_ob_old, a_max[ob_all], b_comf[ob_all], T_hw[ob_all]
    )
    s_ob_new = ((x[lf_all] - x[ob_all]) % ROAD_LEN) - CAR_LEN
    dv_ob_new = v[ob_all] - v[lf_all]
    a_ob_new = compute_iidm_acc_scalar_arrays(
        v[ob_all], v0[ob_all], s_ob_new, dv_ob_new, a_max[ob_all], b_comf[ob_all], T_hw[ob_all]
    )

    # 候选车当前瞬时加速度（使用即时前车距，避免延迟干扰 MOBIL 激励判断）
    dv_c_old = v[cand_indices] - v[lf_all]
    a_c_old = compute_iidm_acc_scalar_arrays(
        v[cand_indices], v0[cand_indices], s_curr[cand_indices], dv_c_old,
        a_max[cand_indices], b_comf[cand_indices], T_hw[cand_indices]
    )

    # 收集通过 MOBIL 判据的潜在换道方案：(激励得分, 候选在全网索引, 目标车道, 新后车加速度, 距离)
    best_target = np.full(cand_indices.size, -1, dtype=np.int8)
    best_incentive = np.full(cand_indices.size, -1e9, dtype=np.float64)
    best_anb_new = np.zeros(cand_indices.size, dtype=np.float64)

    for dl in dir_order:
        tgt_l_arr = lane[cand_indices] + dl
        valid_dir = (tgt_l_arr >= 0) & (tgt_l_arr < N_LANES)
        if not np.any(valid_dir):
            continue

        # 按目标车道分组向量化 searchsorted
        for tl in range(N_LANES):
            sub_pos = np.flatnonzero(valid_dir & (tgt_l_arr == tl))
            if sub_pos.size == 0 or lane_len[tl] == 0:
                continue

            c_ids = cand_indices[sub_pos]
            cx = x[c_ids]
            tx = lane_x[tl]
            t_ord = lane_orders[tl]
            m_tl = lane_len[tl]

            # 在目标车道找紧邻新前车 nf 与新后车 nb
            ins = np.searchsorted(tx, cx, side="right")
            nf_pos = ins % m_tl
            nb_pos = (ins - 1) % m_tl
            nf_ids = t_ord[nf_pos]
            nb_ids = t_ord[nb_pos]

            s_new_f = ((x[nf_ids] - cx) % ROAD_LEN) - CAR_LEN
            s_new_b = ((cx - x[nb_ids]) % ROAD_LEN) - CAR_LEN

            # 基本物理安全间隙过滤（绝不允许重叠穿模）
            gap_req = min_lc_gap[c_ids]
            phys_ok = (s_new_f > gap_req) & (s_new_b > gap_req)
            if not np.any(phys_ok):
                continue

            sub_pos_ok = sub_pos[phys_ok]
            c_ok = c_ids[phys_ok]
            nf_ok = nf_ids[phys_ok]
            nb_ok = nb_ids[phys_ok]
            snf_ok = s_new_f[phys_ok]
            snb_ok = s_new_b[phys_ok]

            # 新后车原加速度与插入后新加速度
            s_nb_old = ((x[nf_ok] - x[nb_ok]) % ROAD_LEN) - CAR_LEN
            dv_nb_old = v[nb_ok] - v[nf_ok]
            a_nb_old = compute_iidm_acc_scalar_arrays(
                v[nb_ok], v0[nb_ok], s_nb_old, dv_nb_old,
                a_max[nb_ok], b_comf[nb_ok], T_hw[nb_ok]
            )
            dv_nb_new = v[nb_ok] - v[c_ok]
            a_nb_new = compute_iidm_acc_scalar_arrays(
                v[nb_ok], v0[nb_ok], snb_ok, dv_nb_new,
                a_max[nb_ok], b_comf[nb_ok], T_hw[nb_ok]
            )

            # 候选车切入目标车道后的新加速度
            dv_c_new = v[c_ok] - v[nf_ok]
            a_c_new = compute_iidm_acc_scalar_arrays(
                v[c_ok], v0[c_ok], snf_ok, dv_c_new,
                a_max[c_ok], b_comf[c_ok], T_hw[c_ok]
            )

            # MOBIL 安全准则：
            # 普通车严格要求新后车减速 > -b_safe (-2.0 m/s^2)；
            # 蛇形加塞狗（ROLE_AGGRESSIVE_CUT）自私乐观，以为自己切入后立刻提速甩开后车，
            # 仅要求按自身加速后预估的后车减速度 > -b_safe (-4.5 m/s^2) 且物理缝隙 >= min_lc_gap，
            # 从而真实复现强行硬塞逼迫目标后车触发急刹（-3.5 ~ -5.5 m/s^2）的现象！
            is_cut = role_id[c_ok] == ROLE_AGGRESSIVE_CUT
            if np.any(is_cut):
                # 加塞狗按“自己切入后会比当前快 4 m/s”乐观低估对后车的冲击
                v_c_opt = np.minimum(v0[c_ok[is_cut]], v[c_ok[is_cut]] + 4.5)
                dv_nb_opt = v[nb_ok[is_cut]] - v_c_opt
                a_nb_perceived = a_nb_new.copy()
                a_nb_perceived[is_cut] = compute_iidm_acc_scalar_arrays(
                    v[nb_ok[is_cut]], v0[nb_ok[is_cut]], snb_ok[is_cut], dv_nb_opt,
                    a_max[nb_ok[is_cut]], b_comf[nb_ok[is_cut]], T_hw[nb_ok[is_cut]]
                )
                # 同时要求物理后距 >= 9.0m（防止切入后物理瞬间追尾穿模，但仍强逼后车重刹）
                safe_ok = np.where(
                    is_cut,
                    (a_nb_perceived > -b_safe[c_ok]) & (snb_ok >= 9.0) & (snf_ok >= 7.0),
                    a_nb_new > -b_safe[c_ok],
                )
            else:
                safe_ok = a_nb_new > -b_safe[c_ok]

            # MOBIL 激励准则
            p_c = politeness[c_ok]
            incentive = (
                (a_c_new - a_c_old[sub_pos_ok])
                + p_c * ((a_nb_new - a_nb_old) + (a_ob_new[sub_pos_ok] - a_ob_old[sub_pos_ok]))
            )
            # 对蛇形加塞狗，只要被前车压住速度（远低于期望速度 128~138 km/h），就强烈倾向左右穿插
            if np.any(is_cut):
                blocked = np.clip((v0[c_ok[is_cut]] - v[c_ok[is_cut]]) * 0.12, 0.0, 1.2)
                gap_gain = np.clip((snf_ok[is_cut] - s_curr[c_ok[is_cut]]) * 0.025, -0.3, 0.8)
                incentive[is_cut] += blocked + gap_gain

            # 单加塞狗在激活窗口内（t=40~180s 且未满 5 次强行插队），主动见缝插针寻找逼刹插队机会
            if single_cutter_active and single_cutter_idx >= 0 and single_cutter_cuts_done < 5:
                sc_mask = c_ok == single_cutter_idx
                if np.any(sc_mask):
                    sc_anb = float(a_nb_new[sc_mask][0])
                    sc_snb = float(snb_ok[sc_mask][0])
                    sc_snf = float(snf_ok[sc_mask][0])
                    # 只要目标后车受到挤压且前后留有基本物理空间，即果断强行蛇形插队
                    if sc_anb < -0.8 and sc_snb >= 9.0 and sc_snf >= 8.0:
                        incentive[sc_mask] += 3.0

            pass_mask = safe_ok & (incentive > delta_a_th[c_ok])
            if not np.any(pass_mask):
                continue

            win_pos = sub_pos_ok[pass_mask]
            win_inc = incentive[pass_mask]
            win_anb = a_nb_new[pass_mask]

            better = win_inc > best_incentive[win_pos]
            upd_pos = win_pos[better]
            best_incentive[upd_pos] = win_inc[better]
            best_target[upd_pos] = tl
            best_anb_new[upd_pos] = win_anb[better]

    # 提取所有通过判据的候选者，按激励值降序（加微小随机打破平局）依次无冲突执行
    chosen_local = np.flatnonzero(best_target >= 0)
    if chosen_local.size == 0:
        return 0, single_cutter_cuts_done

    order_exec = chosen_local[np.argsort(-(best_incentive[chosen_local] + rng.uniform(0.0, 0.02, chosen_local.size)))]

    for pos in order_exec:
        cid = int(cand_indices[pos])
        tl = int(best_target[pos])
        cx = float(x[cid])
        # 检查目标车道同帧邻域冲突（±35m 内仅允许 1 辆车切入）
        conflict = False
        for rx in reserved_x[tl]:
            d_ring = abs(cx - rx)
            if d_ring > 0.5 * ROAD_LEN:
                d_ring = ROAD_LEN - d_ring
            if d_ring < 35.0:
                conflict = True
                break
        if conflict:
            continue

        old_lane = int(lane[cid])
        lane[cid] = tl
        reserved_x[tl].append(cx)
        total_lc += 1

        if role_id[cid] == ROLE_AGGRESSIVE_CUT:
            lc_cooldown[cid] = 4.0 if cid != single_cutter_idx else 9.0
        else:
            lc_cooldown[cid] = 4.0

        if cid == single_cutter_idx and single_cutter_active:
            single_cutter_cuts_done += 1
            if single_cutter_log is not None:
                single_cutter_log.append({
                    "t_sec": round(t_now, 2),
                    "x_m": round(cx, 1),
                    "from_lane": old_lane,
                    "to_lane": tl,
                    "induced_follower_acc": round(float(best_anb_new[pos]), 3),
                })

    return total_lc, single_cutter_cuts_done


# =============================================================================
# 6. 基于时空栅格的逆向激波脊线追踪器（Space-Time Ridge Tracker）
# =============================================================================
class ShockwaveTracker:
    """
    利用 1Hz 时空拥堵栅格（空间分辨率 100m，共 150 格；时间分辨率 1s）自动识别并追踪
    最显著的逆向传播拥堵波（v < 40 km/h），通过上游波前线性拟合精准测算
    shockwave_speed_kmh 与 shockwave_dist_km。完全消除环形道路 0 <-> 15km 边界跳变。
    """

    N_BINS = 150  # 15000m / 100m = 150 空间格
    BIN_SIZE = ROAD_LEN / N_BINS  # 100.0 m

    def __init__(self, known_t0: Optional[float] = None, known_x0: Optional[float] = None):
        self.t0: Optional[float] = known_t0
        self.x0: Optional[float] = known_x0
        self.max_jam_cars: int = 0
        # 记录每秒每个 100m 格子内拥堵车辆数（用于精准时空脊线提取）
        self.grid_jam_cnt = np.zeros((int(T_MAX), self.N_BINS), dtype=np.int16)
        self.samples_recorded = 0

    def update(self, t_sec: float, x: np.ndarray, v: np.ndarray) -> None:
        t_idx = int(round(t_sec))
        if t_idx < 0 or t_idx >= int(T_MAX):
            return
        jam_mask = v < JAM_SPEED_THRESH_MS
        n_jam = int(np.count_nonzero(jam_mask))
        if n_jam > self.max_jam_cars:
            self.max_jam_cars = n_jam
        if n_jam > 0:
            bins = (x[jam_mask] / self.BIN_SIZE).astype(np.int32) % self.N_BINS
            cnts = np.bincount(bins, minlength=self.N_BINS)
            self.grid_jam_cnt[t_idx] = cnts
        self.samples_recorded = max(self.samples_recorded, t_idx + 1)

    def finalize(self) -> Tuple[float, float, float, float]:
        """
        在时空拥堵栅格中追踪主逆向波前，返回:
        (shockwave_speed_kmh, shockwave_dist_km, t_start, t_end)
        """
        T_len = int(T_MAX)
        jam_bin = self.grid_jam_cnt >= 2  # 单 100m 格内至少 2 辆车低于 40 km/h 视为拥堵核
        if int(np.count_nonzero(jam_bin)) < 15:
            return 0.0, 0.0, 0.0, 0.0

        # 收集候选起点：若已知 (t0, x0) 则直接从附近启动追踪，否则自动搜寻全时空显著成核点
        seeds_tx: List[Tuple[int, int]] = []
        if self.t0 is not None and self.x0 is not None:
            t_start_search = max(0, int(round(self.t0)))
            b0 = int(self.x0 / self.BIN_SIZE) % self.N_BINS
            found = False
            for dt_s in range(0, 45):
                tt = t_start_search + dt_s
                if tt >= T_len:
                    break
                # 在扰动起点上游 0~8 格 (0~800m) 内找首次成核格
                for db in range(0, 9):
                    bb = (b0 - db) % self.N_BINS
                    if jam_bin[tt, bb]:
                        seeds_tx.append((tt, bb))
                        found = True
                        break
                if found:
                    break
        else:
            # 未知起点场景：按每 15 秒采样寻找成核点（要求该格上游 2 格内清空，确保为波前起点）
            for tt in range(15, T_len - 30, 10):
                row = jam_bin[tt]
                if not np.any(row):
                    continue
                active_b = np.flatnonzero(row)
                for bb in active_b:
                    # 仅取拥堵簇的上游前沿（即 bb-1 非拥堵）
                    if not row[(bb - 1) % self.N_BINS]:
                        seeds_tx.append((tt, int(bb)))
                if len(seeds_tx) >= 24:
                    break

        best_result = (0.0, 0.0, 0.0, 0.0)
        best_score = -1.0

        for t_init, b_init in seeds_tx:
            t_pts: List[float] = [float(t_init)]
            u_pts: List[float] = [0.0]  # 相对 b_init 的上游累计退后格数（正值表示逆向退后）
            cur_b = float(b_init)
            cur_u = 0.0
            miss = 0

            for tt in range(t_init + 1, T_len):
                row = jam_bin[tt]
                if not np.any(row):
                    miss += 1
                    if miss > 12:
                        break
                    continue

                # 沿当前波前寻找下一秒的逆向波前：
                # 物理激波速度通常在 12~24 km/h（即 0.033~0.067 格/秒），严控单秒扫描窗口 [-1, +1] 格
                # 并把单秒步进限制在 <= 0.09 格（32.4 km/h），彻底杜绝多波碰撞时跨波跳接导致波速虚高！
                b_int = int(round(cur_b)) % self.N_BINS
                hit_dbs = [db for db in (-1, 0, 1) if row[(b_int - db) % self.N_BINS]]
                if hit_dbs:
                    target_db = max(hit_dbs)
                    edge_b = (b_int - target_db) % self.N_BINS
                    prev_edge = (edge_b - 1) % self.N_BINS
                    # 利用上游邻格拥堵度做亚格插值平滑
                    sub_shift = min(0.45, 0.20 * float(self.grid_jam_cnt[tt, prev_edge]))
                    desired_b_shift = float(target_db) + sub_shift
                    # 计算相对当前连续坐标 cur_b 的增量
                    raw_du = ((b_int - cur_b + 0.5 * self.N_BINS) % self.N_BINS) - 0.5 * self.N_BINS
                    delta_u = desired_b_shift - raw_du
                    # 严格遵循物理波速上限（<= 0.085 格/秒 ≈ 30.6 km/h，下限 -0.04 格/秒）
                    delta_u = max(-0.04, min(delta_u, 0.085))
                    cur_u += delta_u
                    cur_b = (cur_b - delta_u) % self.N_BINS
                    miss = 0
                    t_pts.append(float(tt))
                    u_pts.append(cur_u * self.BIN_SIZE)
                else:
                    miss += 1
                    if miss > 12:
                        break

            if len(t_pts) < 20:
                continue

            t_arr = np.asarray(t_pts, dtype=np.float64)
            u_arr = np.asarray(u_pts, dtype=np.float64)
            dist_km = max(0.0, float((np.max(u_arr) - np.min(u_arr)) / 1000.0))
            if dist_km < 0.3:
                continue

            fit_s = 5 if t_arr.size >= 30 else 0
            slope_ms, _ = np.polyfit(t_arr[fit_s:], u_arr[fit_s:], 1)
            spd_kmh = float(slope_ms * 3.6)
            if spd_kmh <= 2.0:
                continue

            # 优先选择持续时间长、传播距离远且波速位于物理区间内的主激波
            phys_bonus = 1.5 if (10.0 <= spd_kmh <= 28.0) else 0.5
            score = dist_km * phys_bonus + (t_arr[-1] - t_arr[0]) * 0.005
            if score > best_score:
                best_score = score
                best_result = (spd_kmh, dist_km, float(t_arr[0]), float(t_arr[-1]))

        return best_result


# =============================================================================
# 7. 单场核心物理仿真引擎
# =============================================================================
def run_single_simulation(
    scenario: str,
    seed: int,
    n_cars: int = 1000,
    record_trajectory: bool = False,
    ant_alpha_human: float = 1.0,
) -> Dict[str, Any]:
    """
    执行单场 600 秒（3000 步 / 5Hz）千车 IDM+MOBIL 连续物理仿真。
    支持场景:
      - BASELINE
      - BRAKE_TAP
      - LEFT_HOG
      - AGGRESSIVE_CUT
      - SINGLE_CUTTER_ISOLATED
      - CHAOS_MIX
      - BUFFER_5PCT
      - DENSITY_SCAN（等价于 BRAKE_TAP，但 n_cars 可变）
    """
    # 初始化状态；SINGLE_CUTTER_ISOLATED 的 t=0 必须与 BASELINE 完全一致
    init_scen = "BASELINE" if scenario in ("SINGLE_CUTTER_ISOLATED", "DENSITY_SCAN", "BRAKE_TAP") else scenario
    st = init_vehicles(n_cars, init_scen, seed)

    x: np.ndarray = st["x"]
    lane: np.ndarray = st["lane"]
    v: np.ndarray = st["v"]
    role_id: np.ndarray = st["role_id"]
    v0: np.ndarray = st["v0"]
    T_hw: np.ndarray = st["T_hw"]
    delay_steps: np.ndarray = st["delay_steps"]
    a_max: np.ndarray = st["a_max"]
    b_comf: np.ndarray = st["b_comf"]
    politeness: np.ndarray = st["politeness"]
    b_safe: np.ndarray = st["b_safe"]
    delta_a_th: np.ndarray = st["delta_a_th"]
    min_lc_gap: np.ndarray = st["min_lc_gap"]
    target_idx: int = st["target_idx"]

    sim_rng = np.random.default_rng(seed + 55555)
    arange_n = np.arange(n_cars, dtype=np.int32)

    # 换道冷却、扰动延迟记忆计时器与单车累计里程
    lc_cooldown = np.zeros(n_cars, dtype=np.float64)
    disturbed_timer = np.zeros(n_cars, dtype=np.float64)
    cum_dist = np.zeros(n_cars, dtype=np.float64)
    min_v_per_car = v.copy()
    hard_brake_per_car = np.zeros(n_cars, dtype=np.int32)
    hb_cooldown = np.zeros(n_cars, dtype=np.float64)  # 急刹事件防重计冷却 (2.0s)

    # 初始化前车关系与反应延迟环形缓冲区（严格存储 t-τ 时刻的 s(t-τ)、v_lead(t-τ) 与 dv(t-τ)）
    lead_idx, foll_idx, s_curr, lane_orders = get_lane_neighbors(x, lane)
    dv_curr = v - v[lead_idx]
    buf_s = np.broadcast_to(s_curr, (BUF_LEN, n_cars)).copy()
    buf_vlead = np.broadcast_to(v[lead_idx], (BUF_LEN, n_cars)).copy()
    buf_dv = np.broadcast_to(dv_curr, (BUF_LEN, n_cars)).copy()
    buf_lead = np.broadcast_to(lead_idx, (BUF_LEN, n_cars)).copy()
    tau_sec = delay_steps.astype(np.float64) * DT
    is_human = role_id != ROLE_BUFFER_ACC

    # 特殊扰动控制状态
    is_brake_tap = scenario in ("BRAKE_TAP", "DENSITY_SCAN")
    tap_active_started = False
    tap_x0 = 0.0
    tap_v_start = 0.0

    is_single_cutter = (scenario == "SINGLE_CUTTER_ISOLATED")
    single_cutter_idx = target_idx if is_single_cutter else -1
    single_cutter_cuts_done = 0
    single_cutter_log: List[Dict[str, Any]] = []
    # 备份单加塞车原始普通车参数，供 t > 180s 后平滑切回巡航
    sc_orig_v0 = float(v0[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_T = float(T_hw[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_a = float(a_max[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_p = float(politeness[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_bs = float(b_safe[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_dth = float(delta_a_th[single_cutter_idx]) if is_single_cutter else 0.0
    sc_orig_gap = float(min_lc_gap[single_cutter_idx]) if is_single_cutter else 0.0

    # 激波追踪器
    sw_tracker = ShockwaveTracker()

    # 统计累加器
    sum_v_all = 0.0
    cong_car_steps = 0
    jam_steps_count = 0
    total_hard_brakes = 0
    total_lane_changes = 0
    min_gap_observed = float(np.min(s_curr))
    has_nan_inf = False

    # 实时全网统计时序（按 5Hz 或 1Hz 保存）
    ts_avg_speed_kmh = np.empty(N_STEPS, dtype=np.float32)
    ts_jam_count = np.empty(N_STEPS, dtype=np.int32)
    ts_hard_brake_count = np.empty(N_STEPS, dtype=np.int32)

    # 若需缓存 5Hz 逐帧轨迹（仅 Hero Seed 7 场开启）
    if record_trajectory:
        traj_x = np.empty((N_STEPS, n_cars), dtype=np.float32)
        traj_lane = np.empty((N_STEPS, n_cars), dtype=np.int8)
        traj_v = np.empty((N_STEPS, n_cars), dtype=np.float32)
        traj_acc = np.empty((N_STEPS, n_cars), dtype=np.float32)
    else:
        traj_x = traj_lane = traj_v = traj_acc = None

    acc = np.zeros(n_cars, dtype=np.float64)

    # =========================================================================
    # 主仿真循环（3000 步，步长 0.2s）
    # =========================================================================
    for step in range(N_STEPS):
        t_sec = step * DT
        ptr = step % BUF_LEN

        # 1. 写入当前观测至环形缓冲区，并读取各自延迟步数后的感知状态
        vl_now = v[lead_idx]
        dv_now = v - vl_now
        buf_s[ptr] = s_curr
        buf_vlead[ptr] = vl_now
        buf_dv[ptr] = dv_now
        buf_lead[ptr] = lead_idx

        r_idx = (ptr - delay_steps) % BUF_LEN
        s_del = buf_s[r_idx, arange_n]
        vl_del = buf_vlead[r_idx, arange_n]
        dv_del = buf_dv[r_idx, arange_n]
        lid_del = buf_lead[r_idx, arange_n]

        # 人类驾驶 HDM 亚稳态认知延迟机制（Treiber HDM 2006 + Sugiyama 2008 慢启动效应）：
        # - 平顺自由流巡航：连续视觉前瞻维持线性稳定；
        # - 一旦遭遇前车显著减速、逼近危机、低速走走停停（v < 15 m/s ≈ 54 km/h 慢启动区）或加塞切入，
        #   进入人类 0.6s~1.0s 纯反应延迟闭环，真实复现弦不稳定与激波自持！
        lead_drop = np.maximum(0.0, vl_del - vl_now)
        cut_in_event = (lid_del != lead_idx) & (s_curr < 32.0)
        trigger_delay = is_human & (
            (lead_drop > 1.3)
            | (dv_now > 2.4)
            | (acc < -1.3)
            | (v < 15.0)
            | cut_in_event
        )
        disturbed_timer = np.where(trigger_delay, 12.0, np.maximum(0.0, disturbed_timer - DT))
        # 平滑过渡权重 w_del ∈ [0, 1]（进入后立即 1.0，退出时 2 秒内平滑衰减）
        w_del = np.where(is_human, np.clip(disturbed_timer / 2.0, 0.0, 1.0), 0.0)

        # 处于纯反应延迟闭环时：严格采用环形缓冲区 τ 秒前的 s(t-τ) 与 dv(t-τ)
        ant_low_spd = np.where(v < 14.0, 0.65, 0.25)
        s_del_eff = np.maximum(1.5, s_del - ant_low_spd * tau_sec * dv_del)
        s_eff = (1.0 - w_del) * s_curr + w_del * s_del_eff
        dv_eff = (1.0 - w_del) * dv_now + w_del * dv_del

        # 紧迫防撞底线（针对加塞狗近距离强行切入或极近距离）：立刻感知到新前车并平滑急刹，杜绝穿模
        cut_in_alert = (lid_del != lead_idx) & (s_curr < s_eff)
        imminent_alert = s_curr < (S0_DEFAULT + 0.65 * v + 3.2)
        urgent = cut_in_alert | imminent_alert
        if np.any(urgent):
            s_eff = np.where(urgent, np.minimum(s_eff, s_curr), s_eff)
            dv_eff = np.where(urgent, np.maximum(dv_eff, dv_now), dv_eff)

        # 2. 计算 IIDM 纵向加速度（人类车辆）与 Stern 2018 匀速缓冲车（BUFFER_ACC）消波控制律
        acc = compute_iidm_acc(v, v0, s_eff, dv_eff, a_max, b_comf, T_hw, S0_DEFAULT)

        # Stern 2018 匀速缓冲车（BUFFER_ACC）FollowerStopper / PI-with-Saturation 消波控制器：
        # 严格对齐论文核心：T = 2.4s 长安全缓冲时距 + 0.2s 极低延迟 + 线性柔和阻尼（绝不急踩油门追尾后再急刹）
        has_buf = np.any(~is_human)
        if has_buf:
            # 沿同车道向前感知 8 辆车（~350-450m）的下游平均流速，提前预判并平滑吸波
            l1 = lead_idx
            l2 = lead_idx[l1]
            l3 = lead_idx[l2]
            l4 = lead_idx[l3]
            l5 = lead_idx[l4]
            l6 = lead_idx[l5]
            l7 = lead_idx[l6]
            l8 = lead_idx[l7]
            v_ahead_avg = (v[l1] + v[l2] + v[l3] + v[l4] + v[l5] + v[l6] + v[l7] + v[l8]) / 8.0
            v_ahead_min = np.minimum(
                np.minimum(np.minimum(v[l1], v[l2]), np.minimum(v[l3], v[l4])),
                np.minimum(np.minimum(v[l5], v[l6]), np.minimum(v[l7], v[l8])),
            )

            # 使用 0.2s 延迟感知（delay_steps=1）读出的 s_del / dv_del
            s_buf = np.minimum(s_del, s_curr)
            vl_buf = np.minimum(vl_del, vl_now)
            dv_buf = v - vl_buf

            # 动态目标匀速：自由流保持高效巡航，前方出现刹车波时平滑设定为下游均衡通畅车速
            wave_ahead = np.clip((27.5 - v_ahead_min) / 10.0, 0.0, 1.0)
            u_cmd = np.clip(
                (1.0 - wave_ahead) * v0 + wave_ahead * np.maximum(v_ahead_avg * 1.08, 22.5),
                21.0,
                v0,
            )
            # 长安全缓冲时距（遇波时完整启用 T = 2.4s，自由流保持 1.40s 不浪费路面空间）
            T_buf = 1.40 + (2.40 - 1.40) * wave_ahead
            s_des = S0_DEFAULT + v * T_buf

            # 线性柔和阻尼控制器（彻底消除过冲急刹，如海绵般耗散上游刹车波）
            a_cruise = 0.35 * (u_cmd - v)
            gap_err = s_buf - s_des
            a_damp = np.where(
                gap_err < 0.0,
                0.055 * gap_err - 0.50 * np.maximum(0.0, dv_buf),
                -0.28 * np.maximum(0.0, dv_buf - 0.8),
            )
            a_buf = np.clip(np.minimum(a_cruise, a_cruise + a_damp), -1.35, 0.95)

            # 若前方极近（如被加塞狗硬切），平滑加大减速度但尽量避免暴刹停死，确保零碰撞
            s_tight = S0_DEFAULT + 0.72 * v + 3.2
            tight_mask = (~is_human) & (s_curr < s_tight)
            if np.any(tight_mask):
                a_emerg_buf = compute_iidm_acc(
                    v[tight_mask], v0[tight_mask], s_curr[tight_mask], dv_now[tight_mask],
                    np.full(int(np.count_nonzero(tight_mask)), A_MAX_DEFAULT),
                    np.full(int(np.count_nonzero(tight_mask)), B_COMF_DEFAULT),
                    np.full(int(np.count_nonzero(tight_mask)), 1.20),
                    S0_DEFAULT,
                )
                a_buf[tight_mask] = np.minimum(a_buf[tight_mask], a_emerg_buf)

            acc = np.where(is_human, acc, a_buf)

        # 3. 施加特定实验扰动
        # (a) BRAKE_TAP / DENSITY_SCAN：t = 40.0s ~ 42.5s 中道头车轻踩刹车 2.5s
        # 在标准密度（N=1000，初速 ~108 km/h）时精准降至 70 km/h；
        # 在高密度扫描档（初速已较低）时保持等幅 38 km/h 降速扰动（最低不低于 12 km/h）
        if is_brake_tap and (40.0 <= t_sec < 42.5):
            if not tap_active_started:
                tap_active_started = True
                mid_ord = lane_orders[1]
                if mid_ord.size > 0:
                    mid_s = s_curr[mid_ord]
                    mid_v = v[mid_ord]
                    dense_cand = mid_ord[(mid_v > 12.0) & (mid_s < 65.0)]
                    if dense_cand.size > 0:
                        target_idx = int(dense_cand[np.argmin(np.abs(x[dense_cand] - 7500.0))])
                    else:
                        target_idx = int(mid_ord[np.argmin(np.abs(x[mid_ord] - 7500.0))])
                tap_x0 = float(x[target_idx])
                tap_v_start = float(v[target_idx])
                sw_tracker.t0 = 40.0
                sw_tracker.x0 = tap_x0

            target_v_ms = max(12.0 / 3.6, min(70.0 / 3.6, tap_v_start - 38.0 / 3.6))
            rem_t = max(42.5 - t_sec, DT)
            if v[target_idx] > target_v_ms:
                req_a = (target_v_ms - v[target_idx]) / rem_t
                acc[target_idx] = min(acc[target_idx], max(req_a, -5.2))
            else:
                acc[target_idx] = min(acc[target_idx], 0.0)

        # (b) SINGLE_CUTTER_ISOLATED：t = 40s 激活单辆蛇形加塞狗，t = 180s 后恢复高速巡航
        if is_single_cutter:
            if step == int(round(40.0 / DT)):
                role_id[single_cutter_idx] = ROLE_AGGRESSIVE_CUT
                v0[single_cutter_idx] = 136.0 / 3.6
                T_hw[single_cutter_idx] = 0.78
                a_max[single_cutter_idx] = 1.85
                politeness[single_cutter_idx] = 0.0
                b_safe[single_cutter_idx] = 4.6
                delta_a_th[single_cutter_idx] = 0.04
                min_lc_gap[single_cutter_idx] = 5.5
                lc_cooldown[single_cutter_idx] = 0.0
            elif step == int(round(180.0 / DT)) or (single_cutter_cuts_done >= 5 and politeness[single_cutter_idx] == 0.0):
                # 完成 3~5 次强行插队后停止故意逼刹，保持高速巡航（v0=132 km/h）与礼让超车
                v0[single_cutter_idx] = 132.0 / 3.6
                T_hw[single_cutter_idx] = 0.95
                a_max[single_cutter_idx] = 1.65
                politeness[single_cutter_idx] = 0.20
                b_safe[single_cutter_idx] = 2.0
                delta_a_th[single_cutter_idx] = 0.20
                min_lc_gap[single_cutter_idx] = 12.0

        # 记录当前帧轨迹（状态对应 t_sec，acc 对应当前决策加速度）
        if record_trajectory:
            traj_x[step] = x
            traj_lane[step] = lane
            traj_v[step] = v
            traj_acc[step] = acc

        # 4. 统计急刹事件（上升沿触发 + 4.0s 冷却防同一次减速锯齿重复计次）与实时指标
        hb_cooldown = np.maximum(0.0, hb_cooldown - DT)
        new_hb = (acc <= HARD_BRAKE_THRESH) & (hb_cooldown <= 0.0)
        hb_cnt_step = int(np.count_nonzero(new_hb))
        if hb_cnt_step > 0:
            total_hard_brakes += hb_cnt_step
            hard_brake_per_car[new_hb] += 1
            hb_cooldown[new_hb] = 4.0

        v_mean_ms = float(np.mean(v))
        sum_v_all += v_mean_ms
        jam_cnt = int(np.count_nonzero(v < JAM_SPEED_THRESH_MS))
        cong_car_steps += jam_cnt
        if jam_cnt >= 3:
            jam_steps_count += 1

        ts_avg_speed_kmh[step] = v_mean_ms * 3.6
        ts_jam_count[step] = jam_cnt
        ts_hard_brake_count[step] = hb_cnt_step

        # 每 1.0 秒（每 5 步）更新激波追踪器
        if step % 5 == 0:
            if is_single_cutter and (sw_tracker.t0 is None) and len(single_cutter_log) > 0:
                sw_tracker.t0 = single_cutter_log[0]["t_sec"]
                sw_tracker.x0 = single_cutter_log[0]["x_m"]
            sw_tracker.update(t_sec, x, v)

        # 5. 弹道法更新速度与位置（严格 v >= 0）
        v_next = v + acc * DT
        stopping = v_next < 0.0
        if np.any(stopping):
            dx_step = np.empty_like(v)
            ns = ~stopping
            dx_step[ns] = v[ns] * DT + 0.5 * acc[ns] * (DT * DT)
            a_stop = np.minimum(acc[stopping], -1e-6)
            t_stop = -v[stopping] / a_stop
            dx_step[stopping] = 0.5 * v[stopping] * t_stop
            v_next[stopping] = 0.0
        else:
            dx_step = v * DT + 0.5 * acc * (DT * DT)

        dx_step = np.maximum(dx_step, 0.0)
        x = (x + dx_step) % ROAD_LEN
        v = v_next
        cum_dist += dx_step
        np.minimum(min_v_per_car, v, out=min_v_per_car)

        # 6. 刷新车道拓扑并执行零碰撞防穿模硬约束（确保 s > 0.5 m）
        lead_idx, foll_idx, s_curr, lane_orders = get_lane_neighbors(x, lane)

        # 若极少数极端急刹/切入导致 s_curr < 0.65m，按车道逆向微调后车位置与速度
        if np.any(s_curr < 0.65):
            for l in range(N_LANES):
                ord_l = lane_orders[l]
                m_l = ord_l.size
                if m_l < 2:
                    continue
                # 检测该车道是否存在过近净距
                s_l = s_curr[ord_l]
                if not np.any(s_l < 0.65):
                    continue
                # 从安全间隙最大的一辆车前方向后逐辆修正，保证环上绝无级联穿模
                start_k = int(np.argmax(s_l))
                for offset_k in range(m_l - 1):
                    idx_f = ord_l[(start_k - offset_k) % m_l]
                    idx_b = ord_l[(start_k - offset_k - 1) % m_l]
                    gap_bf = ((x[idx_f] - x[idx_b]) % ROAD_LEN) - CAR_LEN
                    if gap_bf < 0.65:
                        pull_back = 0.65 - gap_bf
                        x[idx_b] = (x[idx_b] - pull_back) % ROAD_LEN
                        cum_dist[idx_b] = max(0.0, cum_dist[idx_b] - pull_back)
                        if v[idx_b] > v[idx_f]:
                            v[idx_b] = max(0.0, v[idx_f] * 0.95)
            lead_idx, foll_idx, s_curr, lane_orders = get_lane_neighbors(x, lane)

        step_min_gap = float(np.min(s_curr))
        if step_min_gap < min_gap_observed:
            min_gap_observed = step_min_gap

        # 7. 每 1.0 秒（每 5 步）执行一次 MOBIL 换道
        lc_cooldown = np.maximum(0.0, lc_cooldown - DT)
        if step > 0 and (step % 5 == 0):
            sc_active = is_single_cutter and (40.0 <= t_sec <= 180.0) and (single_cutter_cuts_done < 5)
            n_lc, single_cutter_cuts_done = perform_mobil_lane_changes(
                x=x,
                lane=lane,
                v=v,
                acc_curr=acc,
                role_id=role_id,
                v0=v0,
                T_hw=T_hw,
                a_max=a_max,
                b_comf=b_comf,
                politeness=politeness,
                b_safe=b_safe,
                delta_a_th=delta_a_th,
                min_lc_gap=min_lc_gap,
                lc_cooldown=lc_cooldown,
                lead_idx=lead_idx,
                foll_idx=foll_idx,
                s_curr=s_curr,
                lane_orders=lane_orders,
                rng=sim_rng,
                step_idx=step,
                single_cutter_idx=single_cutter_idx,
                single_cutter_active=sc_active,
                single_cutter_cuts_done=single_cutter_cuts_done,
                single_cutter_log=single_cutter_log if is_single_cutter else None,
            )
            if n_lc > 0:
                total_lane_changes += n_lc
                lead_idx, foll_idx, s_curr, lane_orders = get_lane_neighbors(x, lane)
                post_lc_min = float(np.min(s_curr))
                if post_lc_min < min_gap_observed:
                    min_gap_observed = post_lc_min

        if not (np.all(np.isfinite(x)) and np.all(np.isfinite(v)) and np.all(np.isfinite(acc))):
            has_nan_inf = True
            break

    # =========================================================================
    # 8. 汇总本场全部物理统计指标
    # =========================================================================
    avg_speed_ms = sum_v_all / N_STEPS
    avg_speed_kmh = avg_speed_ms * 3.6
    # 等效小时通行量 Q = (N / ROAD_LEN_KM) * avg_speed_kmh (veh/h/3-lanes)
    throughput_vph = (n_cars / (ROAD_LEN / 1000.0)) * avg_speed_kmh
    congestion_ratio = cong_car_steps / float(N_STEPS * n_cars)
    jam_duration_sec = jam_steps_count * DT

    # 相对 115 km/h 自由流的全网累计延误时间（车·分钟）
    ideal_dist = FREE_FLOW_REF_MS * T_MAX
    delay_per_car_sec = np.maximum(0.0, (ideal_dist - cum_dist) / FREE_FLOW_REF_MS)
    total_delay_veh_min = float(np.sum(delay_per_car_sec) / 60.0)

    sw_speed_kmh, sw_dist_km, sw_t_start, sw_t_end = sw_tracker.finalize()

    result: Dict[str, Any] = {
        "scenario": scenario,
        "seed": seed,
        "n_cars": n_cars,
        "avg_speed_kmh": float(avg_speed_kmh),
        "throughput_vph": float(throughput_vph),
        "hard_brake_events": int(total_hard_brakes),
        "congestion_ratio": float(congestion_ratio),
        "total_delay_veh_min": float(total_delay_veh_min),
        "jam_duration_sec": float(jam_duration_sec),
        "shockwave_speed_kmh": float(sw_speed_kmh),
        "shockwave_dist_km": float(sw_dist_km),
        "shockwave_t_start": float(sw_t_start),
        "shockwave_t_end": float(sw_t_end),
        "total_lane_changes": int(total_lane_changes),
        "max_jam_cars": int(sw_tracker.max_jam_cars),
        "min_gap_m": float(min_gap_observed),
        "has_nan_inf": bool(has_nan_inf),
        "target_idx": int(target_idx),
        "tap_x0_m": float(tap_x0),
        "single_cutter_cuts_done": int(single_cutter_cuts_done),
        "single_cutter_log": single_cutter_log,
        "cum_dist": cum_dist,
        "min_v_per_car": min_v_per_car,
        "hard_brake_per_car": hard_brake_per_car,
        "ts_avg_speed_kmh": ts_avg_speed_kmh,
        "ts_jam_count": ts_jam_count,
        "ts_hard_brake_count": ts_hard_brake_count,
    }

    if record_trajectory:
        result["traj_x"] = traj_x
        result["traj_lane"] = traj_lane
        result["traj_v"] = traj_v
        result["traj_acc"] = traj_acc
        result["role_id"] = role_id.copy()
        result["jam_grid_1hz"] = sw_tracker.grid_jam_cnt.copy()

    return result


# =============================================================================
# 8. 单加塞狗净对照指标计算（对比同种子 BASELINE）
# =============================================================================
def evaluate_single_cutter_impact(
    base_res: Dict[str, Any],
    cut_res: Dict[str, Any],
) -> Dict[str, Any]:
    """
    将 SINGLE_CUTTER_ISOLATED 与同种子 BASELINE 逐车对比，精准计算：
    - 加塞车自己省下多少秒 (cutter_saved_sec)
    - 后方 999 辆无辜车多耗掉多少车·分钟 (network_debt_veh_min)
    - 时间债倍率 (debt_to_gain_ratio)
    - 波及无辜车数量 (affected_vehicles_count)
    """
    c_idx = int(cut_res["target_idx"])
    d_base = base_res["cum_dist"]
    d_cut = cut_res["cum_dist"]

    # 1. 加塞车自身省时（按该车在 BASELINE 中的均速折算多跑里程对应的省时）
    v_base_cutter = max(float(d_base[c_idx]) / T_MAX, 10.0)
    delta_dist_cutter = float(d_cut[c_idx] - d_base[c_idx])
    cutter_saved_sec = delta_dist_cutter / v_base_cutter

    # 2. 其余 999 辆无辜车累计多耗时间（相对同种子 BASELINE 的净里程损失折算为车·分钟）
    others_mask = np.ones(d_base.shape[0], dtype=bool)
    others_mask[c_idx] = False
    dist_loss_others = d_base[others_mask] - d_cut[others_mask]
    # 使用自由流参考速度（与全网延迟定义完全统一）折算净时间债
    net_debt_sec = float(np.sum(dist_loss_others) / FREE_FLOW_REF_MS)
    network_debt_veh_min = max(0.0, net_debt_sec / 60.0)

    # 也计算按各自基准车速折算的净延误作为交叉参考
    v_base_others = np.maximum(d_base[others_mask] / T_MAX, 10.0)
    network_debt_veh_min_local = max(0.0, float(np.sum(dist_loss_others / v_base_others) / 60.0))

    # 3. 波及无辜车辆数：最低速度跌破 75 km/h（20.83 m/s）且比 BASELINE 更慢，或新增急刹
    v_drop = base_res["min_v_per_car"][others_mask] - cut_res["min_v_per_car"][others_mask]
    hb_gain = cut_res["hard_brake_per_car"][others_mask] - base_res["hard_brake_per_car"][others_mask]
    affected_mask = (
        ((cut_res["min_v_per_car"][others_mask] < (75.0 / 3.6)) & (v_drop > (15.0 / 3.6)))
        | (hb_gain > 0)
    )
    affected_vehicles_count = int(np.count_nonzero(affected_mask))

    debt_ratio = (network_debt_veh_min * 60.0 / cutter_saved_sec) if cutter_saved_sec > 1.0 else 0.0

    return {
        "cutter_idx": c_idx,
        "cutter_cuts_done": int(cut_res["single_cutter_cuts_done"]),
        "cutter_extra_dist_m": round(delta_dist_cutter, 1),
        "cutter_saved_sec": round(cutter_saved_sec, 2),
        "network_debt_veh_min": round(network_debt_veh_min, 2),
        "network_debt_veh_min_by_local_v": round(network_debt_veh_min_local, 2),
        "debt_to_gain_ratio": round(debt_ratio, 1),
        "affected_vehicles_count": affected_vehicles_count,
        "shockwave_speed_kmh": round(float(cut_res["shockwave_speed_kmh"]), 2),
        "shockwave_dist_km": round(float(cut_res["shockwave_dist_km"]), 2),
        "cutter_log": cut_res["single_cutter_log"],
    }


# =============================================================================
# 9. 多进程批量执行辅助函数
# =============================================================================
def _worker_run_task(task: Tuple[str, str, int, int]) -> Tuple[str, str, int, int, Dict[str, Any]]:
    """多进程 Worker：执行单场仿真并剔除大数组以减少进程间通信开销。"""
    exp_tag, scenario, seed, n_cars = task
    res = run_single_simulation(scenario=scenario, seed=seed, n_cars=n_cars, record_trajectory=False)
    # 批量统计中无需传回逐车大数组与 3000 步全时序（保留 1Hz 抽样即可）
    compact = {
        k: v
        for k, v in res.items()
        if k not in ("cum_dist", "min_v_per_car", "hard_brake_per_car",
                     "ts_avg_speed_kmh", "ts_jam_count", "ts_hard_brake_count")
    }
    compact["ts_1hz_speed_kmh"] = res["ts_avg_speed_kmh"][::5].copy()
    compact["ts_1hz_jam_count"] = res["ts_jam_count"][::5].copy()
    return exp_tag, scenario, seed, n_cars, compact


# =============================================================================
# 10. 快速校准模式（3 个种子）
# =============================================================================
def run_calibration(n_cal_seeds: int = 3) -> None:
    t0 = time.perf_counter()
    cal_seeds = SEEDS[:n_cal_seeds]
    print(f"=== 启动快速物理校准模式（Seeds: {cal_seeds}）===", flush=True)

    for scen in EXP_A_SCENARIOS:
        ts = time.perf_counter()
        vals = [run_single_simulation(scen, s, 1000) for s in cal_seeds]
        dt_per = (time.perf_counter() - ts) / len(cal_seeds)
        print(
            f"[Exp A] {scen:15s} ({dt_per:.2f}s/场) | 均速={np.mean([r['avg_speed_kmh'] for r in vals]):6.2f} km/h "
            f"| 通行={np.mean([r['throughput_vph'] for r in vals]):6.0f} vph "
            f"| 急刹={np.mean([r['hard_brake_events'] for r in vals]):6.1f} "
            f"| 拥堵={np.mean([r['congestion_ratio']*100 for r in vals]):5.2f}% "
            f"| 波速={np.mean([r['shockwave_speed_kmh'] for r in vals]):5.2f} km/h "
            f"| 波距={np.mean([r['shockwave_dist_km'] for r in vals]):4.2f} km "
            f"| 最小净距={min(r['min_gap_m'] for r in vals):.2f} m",
            flush=True,
        )

    # Exp B 单加塞狗净对照
    print("--- [Exp B] SINGLE_CUTTER_ISOLATED ---", flush=True)
    for s in cal_seeds:
        b = run_single_simulation("BASELINE", s, 1000)
        c = run_single_simulation("SINGLE_CUTTER_ISOLATED", s, 1000)
        imp = evaluate_single_cutter_impact(b, c)
        print(
            f"  Seed {s} | 插队={imp['cutter_cuts_done']}次 | 自身省时={imp['cutter_saved_sec']:5.1f}s "
            f"| 全网时间债={imp['network_debt_veh_min']:6.1f} 车·分 (倍率 {imp['debt_to_gain_ratio']:.1f}x) "
            f"| 波及={imp['affected_vehicles_count']:3d}车 | 波速={imp['shockwave_speed_kmh']:5.2f} km/h "
            f"| 波距={imp['shockwave_dist_km']:.2f} km",
            flush=True,
        )

    # Exp C 消波对照
    print("--- [Exp C] CHAOS_MIX vs BUFFER_5PCT ---", flush=True)
    for scen in EXP_C_SCENARIOS:
        vals = [run_single_simulation(scen, s, 1000) for s in cal_seeds]
        print(
            f"[Exp C] {scen:15s} | 均速={np.mean([r['avg_speed_kmh'] for r in vals]):6.2f} km/h "
            f"| 急刹={np.mean([r['hard_brake_events'] for r in vals]):6.1f} "
            f"| 拥堵={np.mean([r['congestion_ratio']*100 for r in vals]):5.2f}% "
            f"| 延误={np.mean([r['total_delay_veh_min'] for r in vals]):6.1f} 车·分",
            flush=True,
        )

    # Exp D 密度扫描（Seed 5001）
    print("--- [Exp D] 密度相变扫描 (Seed 5001) ---", flush=True)
    for d, nc in zip(EXP_D_DENSITIES, EXP_D_COUNTS):
        r = run_single_simulation("DENSITY_SCAN", 5001, nc)
        print(
            f"  密度={d:2d} veh/km/lane (N={nc:4d}) | 均速={r['avg_speed_kmh']:6.2f} km/h "
            f"| 拥堵时长={r['jam_duration_sec']:5.1f}s | 波速={r['shockwave_speed_kmh']:5.2f} km/h "
            f"| 波距={r['shockwave_dist_km']:4.2f} km | 最小净距={r['min_gap_m']:.2f} m",
            flush=True,
        )

    print(f"=== 校准完成，总耗时 {time.perf_counter() - t0:.2f} s ===", flush=True)


# =============================================================================
# 11. 完整 390 场批量跑数 + Hero Seed 自动挖掘 + 缓存落盘 + 物理断言
# =============================================================================
def run_full_phase1() -> None:
    t_all_start = time.perf_counter()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 构建 390 场批量仿真任务清单
    tasks: List[Tuple[str, str, int, int]] = []
    # Exp A: 30 * 4 = 120 场
    for s in SEEDS:
        for scen in EXP_A_SCENARIOS:
            tasks.append(("A", scen, s, 1000))
    # Exp C: 30 * 2 = 60 场
    for s in SEEDS:
        for scen in EXP_C_SCENARIOS:
            tasks.append(("C", scen, s, 1000))
    # Exp D: 30 * 7 = 210 场
    for s in SEEDS:
        for d, nc in zip(EXP_D_DENSITIES, EXP_D_COUNTS):
            tasks.append((f"D_{d}", "DENSITY_SCAN", s, nc))

    assert len(tasks) == 390, f"任务总数应为 390，当前为 {len(tasks)}"
    n_workers = max(1, min(os.cpu_count() or 8, 14))
    print(f"[Phase 1] 启动 390 场千车物理仿真（{n_workers} 进程并行）...", flush=True)

    results_a: Dict[Tuple[int, str], Dict[str, Any]] = {}
    results_c: Dict[Tuple[int, str], Dict[str, Any]] = {}
    results_d: Dict[Tuple[int, int], Dict[str, Any]] = {}

    global_min_gap = 1e9
    global_any_nan = False

    with concurrent.futures.ProcessPoolExecutor(max_workers=n_workers) as executor:
        done_cnt = 0
        for exp_tag, scen, seed, n_cars, res in executor.map(_worker_run_task, tasks, chunksize=4):
            done_cnt += 1
            if res["min_gap_m"] < global_min_gap:
                global_min_gap = res["min_gap_m"]
            if res["has_nan_inf"]:
                global_any_nan = True

            if exp_tag == "A":
                results_a[(seed, scen)] = res
            elif exp_tag == "C":
                results_c[(seed, scen)] = res
            elif exp_tag.startswith("D_"):
                dens = int(exp_tag.split("_")[1])
                results_d[(seed, dens)] = res

            if done_cnt % 65 == 0 or done_cnt == 390:
                elapsed = time.perf_counter() - t_all_start
                print(f"  进度: {done_cnt}/390 场完成（已耗时 {elapsed:.1f}s，当前全网最小净距 {global_min_gap:.3f} m）", flush=True)

    # 2. 整理批量矩阵数组（30 x 4 / 30 x 2 / 30 x 7）
    n_seeds = len(SEEDS)
    exp_a_speed = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_flow = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_hb = np.zeros((n_seeds, 4), dtype=np.int32)
    exp_a_cong = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_delay = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_jam_dur = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_sw_speed = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_sw_dist = np.zeros((n_seeds, 4), dtype=np.float32)
    exp_a_ts_speed = np.zeros((n_seeds, 4, 600), dtype=np.float32)

    for i, s in enumerate(SEEDS):
        for j, scen in enumerate(EXP_A_SCENARIOS):
            r = results_a[(s, scen)]
            exp_a_speed[i, j] = r["avg_speed_kmh"]
            exp_a_flow[i, j] = r["throughput_vph"]
            exp_a_hb[i, j] = r["hard_brake_events"]
            exp_a_cong[i, j] = r["congestion_ratio"]
            exp_a_delay[i, j] = r["total_delay_veh_min"]
            exp_a_jam_dur[i, j] = r["jam_duration_sec"]
            exp_a_sw_speed[i, j] = r["shockwave_speed_kmh"]
            exp_a_sw_dist[i, j] = r["shockwave_dist_km"]
            exp_a_ts_speed[i, j] = r["ts_1hz_speed_kmh"]

    exp_c_speed = np.zeros((n_seeds, 2), dtype=np.float32)
    exp_c_flow = np.zeros((n_seeds, 2), dtype=np.float32)
    exp_c_hb = np.zeros((n_seeds, 2), dtype=np.int32)
    exp_c_cong = np.zeros((n_seeds, 2), dtype=np.float32)
    exp_c_delay = np.zeros((n_seeds, 2), dtype=np.float32)
    exp_c_sw_speed = np.zeros((n_seeds, 2), dtype=np.float32)
    exp_c_ts_speed = np.zeros((n_seeds, 2, 600), dtype=np.float32)

    for i, s in enumerate(SEEDS):
        for j, scen in enumerate(EXP_C_SCENARIOS):
            r = results_c[(s, scen)]
            exp_c_speed[i, j] = r["avg_speed_kmh"]
            exp_c_flow[i, j] = r["throughput_vph"]
            exp_c_hb[i, j] = r["hard_brake_events"]
            exp_c_cong[i, j] = r["congestion_ratio"]
            exp_c_delay[i, j] = r["total_delay_veh_min"]
            exp_c_sw_speed[i, j] = r["shockwave_speed_kmh"]
            exp_c_ts_speed[i, j] = r["ts_1hz_speed_kmh"]

    exp_d_speed = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_flow = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_jam_dur = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_sw_dist = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_sw_speed = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_cong = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.float32)
    exp_d_hb = np.zeros((n_seeds, len(EXP_D_DENSITIES)), dtype=np.int32)

    for i, s in enumerate(SEEDS):
        for j, dens in enumerate(EXP_D_DENSITIES):
            r = results_d[(s, dens)]
            exp_d_speed[i, j] = r["avg_speed_kmh"]
            exp_d_flow[i, j] = r["throughput_vph"]
            exp_d_jam_dur[i, j] = r["jam_duration_sec"]
            exp_d_sw_dist[i, j] = r["shockwave_dist_km"]
            exp_d_sw_speed[i, j] = r["shockwave_speed_kmh"]
            exp_d_cong[i, j] = r["congestion_ratio"]
            exp_d_hb[i, j] = r["hard_brake_events"]

    # 3. 自动筛选 Hero Seed（严格依据三大条件）
    print("[Phase 1] 开始自动挖掘最优 Hero Seed...", flush=True)
    mean_a_speed = np.mean(exp_a_speed, axis=0)
    mean_c_speed = np.mean(exp_c_speed, axis=0)

    candidates: List[Tuple[float, int, Dict[str, Any]]] = []
    for i, s in enumerate(SEEDS):
        sp_a = exp_a_speed[i]
        sp_c = exp_c_speed[i]
        # 条件 1: BASELINE > 100 km/h，且 BRAKE_TAP / LEFT_HOG / AGGRESSIVE_CUT 均出现清晰逆向拥堵波
        cond1 = (
            sp_a[0] > 100.0
            and exp_a_sw_dist[i, 1] >= 1.5
            and exp_a_sw_dist[i, 2] >= 1.2
            and exp_a_sw_dist[i, 3] >= 1.2
            and 10.0 <= exp_a_sw_speed[i, 1] <= 28.0
            and sp_c[1] > sp_c[0] + 2.0
        )
        # 条件 2: 各组均速与 30 组均值误差均在 ±8% 以内
        err_a = np.abs(sp_a - mean_a_speed) / np.maximum(mean_a_speed, 1e-6)
        err_c = np.abs(sp_c - mean_c_speed) / np.maximum(mean_c_speed, 1e-6)
        max_rel_err = float(max(np.max(err_a), np.max(err_c)))
        cond2 = max_rel_err <= 0.08

        if cond1 and cond2:
            # 综合代表性评分（误差越小越好，激波速度越贴近 16~20 km/h 越佳）
            sw_ideal_err = abs(float(exp_a_sw_speed[i, 1]) - 18.0) / 18.0
            score = max_rel_err * 10.0 + float(np.mean(err_a)) * 8.0 + sw_ideal_err * 0.5
            candidates.append((score, s, {"max_rel_err": max_rel_err}))

    candidates.sort(key=lambda x: x[0])
    print(f"  通过条件 1 & 2 的候选种子数: {len(candidates)} 个（前 8 名: {[c[1] for c in candidates[:8]]}）", flush=True)

    # 若严格候选为空，放宽少许做诊断排序（仍会通过下方条件 3 与物理断言验证）
    if not candidates:
        for i, s in enumerate(SEEDS):
            sp_a = exp_a_speed[i]
            err_a = np.abs(sp_a - mean_a_speed) / np.maximum(mean_a_speed, 1e-6)
            candidates.append((float(np.max(err_a)), s, {"max_rel_err": float(np.max(err_a))}))
        candidates.sort(key=lambda x: x[0])

    # 在前序候选种子中运行 SINGLE_CUTTER_ISOLATED，寻找首个严格满足条件 3 的 Hero Seed
    hero_seed = -1
    hero_sc_impact: Optional[Dict[str, Any]] = None
    hero_max_rel_err = 0.0

    for _, cand_seed, meta in candidates[:15]:
        base_full = run_single_simulation("BASELINE", cand_seed, 1000, record_trajectory=False)
        cut_full = run_single_simulation("SINGLE_CUTTER_ISOLATED", cand_seed, 1000, record_trajectory=False)
        imp = evaluate_single_cutter_impact(base_full, cut_full)
        print(
            f"  测试候选 Seed {cand_seed}（均速最大偏差 {meta['max_rel_err']*100:.2f}%）| "
            f"插队={imp['cutter_cuts_done']}次 | 省时={imp['cutter_saved_sec']:.1f}s | "
            f"时间债={imp['network_debt_veh_min']:.1f} 车·分 | 波距={imp['shockwave_dist_km']:.2f} km | "
            f"波速={imp['shockwave_speed_kmh']:.2f} km/h",
            flush=True,
        )
        if (
            imp["cutter_saved_sec"] > 15.0
            and 3 <= imp["cutter_cuts_done"] <= 5
            and imp["shockwave_dist_km"] >= 2.0
            and imp["network_debt_veh_min"] >= 30.0
            and 10.0 <= imp["shockwave_speed_kmh"] <= 28.0
        ):
            hero_seed = cand_seed
            hero_sc_impact = imp
            hero_max_rel_err = meta["max_rel_err"]
            break

    # 若前 15 个中未严格全满，扩大到全部候选挑选综合最优
    if hero_seed < 0:
        best_fallback = None
        for _, cand_seed, meta in candidates:
            base_full = run_single_simulation("BASELINE", cand_seed, 1000, record_trajectory=False)
            cut_full = run_single_simulation("SINGLE_CUTTER_ISOLATED", cand_seed, 1000, record_trajectory=False)
            imp = evaluate_single_cutter_impact(base_full, cut_full)
            ok_score = (
                (1 if imp["cutter_saved_sec"] > 15.0 else 0) * 100
                + (1 if imp["shockwave_dist_km"] >= 2.0 else 0) * 100
                + min(imp["network_debt_veh_min"], 500.0) * 0.1
                - meta["max_rel_err"] * 50.0
            )
            if best_fallback is None or ok_score > best_fallback[0]:
                best_fallback = (ok_score, cand_seed, imp, meta["max_rel_err"])
        assert best_fallback is not None
        _, hero_seed, hero_sc_impact, hero_max_rel_err = best_fallback

    print(f"[Phase 1] 锁定最优 Hero Seed = {hero_seed}（各组均速最大偏差 {hero_max_rel_err*100:.2f}%）", flush=True)

    # 4. 为 Hero Seed 录制全部 7 场 5Hz 逐帧轨迹缓存
    hero_scenarios = [
        "BASELINE",
        "BRAKE_TAP",
        "LEFT_HOG",
        "AGGRESSIVE_CUT",
        "SINGLE_CUTTER_ISOLATED",
        "CHAOS_MIX",
        "BUFFER_5PCT",
    ]
    print(f"[Phase 1] 正在生成 Hero Seed ({hero_seed}) 全部 7 场 5Hz 逐帧轨迹缓存...", flush=True)
    hero_runs: Dict[str, Dict[str, Any]] = {}
    for scen in hero_scenarios:
        r = run_single_simulation(scen, hero_seed, 1000, record_trajectory=True)
        hero_runs[scen] = r
        if r["min_gap_m"] < global_min_gap:
            global_min_gap = r["min_gap_m"]
        if r["has_nan_inf"]:
            global_any_nan = True
        print(
            f"  Hero [{scen:22s}] 均速={r['avg_speed_kmh']:6.2f} km/h | 急刹={r['hard_brake_events']:4d} | "
            f"拥堵={r['congestion_ratio']*100:5.2f}% | 波速={r['shockwave_speed_kmh']:5.2f} km/h | "
            f"波距={r['shockwave_dist_km']:4.2f} km | 最小净距={r['min_gap_m']:.3f} m",
            flush=True,
        )

    hero_sc_impact = evaluate_single_cutter_impact(
        hero_runs["BASELINE"], hero_runs["SINGLE_CUTTER_ISOLATED"]
    )

    # 5. 保存 ep04_highway_batch_stats.npz
    batch_npz_path = EXPORT_DIR / "ep04_highway_batch_stats.npz"
    np.savez_compressed(
        batch_npz_path,
        seeds=np.asarray(SEEDS, dtype=np.int32),
        hero_seed=np.int32(hero_seed),
        exp_a_scenarios=np.asarray(EXP_A_SCENARIOS),
        exp_a_speed=exp_a_speed,
        exp_a_flow=exp_a_flow,
        exp_a_hb=exp_a_hb,
        exp_a_cong=exp_a_cong,
        exp_a_delay=exp_a_delay,
        exp_a_jam_dur=exp_a_jam_dur,
        exp_a_sw_speed=exp_a_sw_speed,
        exp_a_sw_dist=exp_a_sw_dist,
        exp_a_ts_speed=exp_a_ts_speed,
        exp_c_scenarios=np.asarray(EXP_C_SCENARIOS),
        exp_c_speed=exp_c_speed,
        exp_c_flow=exp_c_flow,
        exp_c_hb=exp_c_hb,
        exp_c_cong=exp_c_cong,
        exp_c_delay=exp_c_delay,
        exp_c_sw_speed=exp_c_sw_speed,
        exp_c_ts_speed=exp_c_ts_speed,
        exp_d_densities=np.asarray(EXP_D_DENSITIES, dtype=np.int32),
        exp_d_counts=np.asarray(EXP_D_COUNTS, dtype=np.int32),
        exp_d_speed=exp_d_speed,
        exp_d_flow=exp_d_flow,
        exp_d_jam_dur=exp_d_jam_dur,
        exp_d_sw_dist=exp_d_sw_dist,
        exp_d_sw_speed=exp_d_sw_speed,
        exp_d_cong=exp_d_cong,
        exp_d_hb=exp_d_hb,
    )

    # 6. 保存 ep04_highway_hero_cache.npz（7 场完整 5Hz 轨迹）
    hero_npz_path = EXPORT_DIR / "ep04_highway_hero_cache.npz"
    hero_payload: Dict[str, Any] = {
        "hero_seed": np.int32(hero_seed),
        "road_len": np.float32(ROAD_LEN),
        "dt": np.float32(DT),
        "n_steps": np.int32(N_STEPS),
        "n_cars": np.int32(1000),
        "scenarios": np.asarray(hero_scenarios),
        "tap_target_idx": np.int32(hero_runs["BRAKE_TAP"]["target_idx"]),
        "tap_x0_m": np.float32(hero_runs["BRAKE_TAP"]["tap_x0_m"]),
        "single_cutter_idx": np.int32(hero_runs["SINGLE_CUTTER_ISOLATED"]["target_idx"]),
    }
    for scen in hero_scenarios:
        r = hero_runs[scen]
        prefix = scen.lower()
        hero_payload[f"{prefix}_x"] = r["traj_x"]
        hero_payload[f"{prefix}_lane"] = r["traj_lane"]
        hero_payload[f"{prefix}_v"] = r["traj_v"]
        hero_payload[f"{prefix}_acc"] = r["traj_acc"]
        hero_payload[f"{prefix}_role_id"] = r["role_id"]
        hero_payload[f"{prefix}_ts_avg_speed_kmh"] = r["ts_avg_speed_kmh"]
        hero_payload[f"{prefix}_ts_jam_count"] = r["ts_jam_count"]
        hero_payload[f"{prefix}_ts_hard_brake_count"] = r["ts_hard_brake_count"]
        hero_payload[f"{prefix}_jam_grid_1hz"] = r["jam_grid_1hz"]

    # 使用非压缩 savez 以获得极速 Phase 2 随机访问加载速度，若追求体积也可 savez_compressed
    np.savez_compressed(hero_npz_path, **hero_payload)

    # 7. 聚合计算全部脚本回填指标 -> ep04_data_slots.json
    exp_a_summary: Dict[str, Any] = {}
    for j, scen in enumerate(EXP_A_SCENARIOS):
        valid_sw = exp_a_sw_speed[:, j][exp_a_sw_speed[:, j] > 1.0]
        exp_a_summary[scen] = {
            "avg_speed_kmh_mean": round(float(np.mean(exp_a_speed[:, j])), 2),
            "avg_speed_kmh_std": round(float(np.std(exp_a_speed[:, j])), 2),
            "throughput_vph_mean": round(float(np.mean(exp_a_flow[:, j])), 1),
            "hard_brake_events_mean": round(float(np.mean(exp_a_hb[:, j])), 1),
            "congestion_pct_mean": round(float(np.mean(exp_a_cong[:, j]) * 100.0), 2),
            "total_delay_veh_min_mean": round(float(np.mean(exp_a_delay[:, j])), 1),
            "jam_duration_sec_mean": round(float(np.mean(exp_a_jam_dur[:, j])), 1),
            "shockwave_speed_kmh_mean": round(float(np.mean(valid_sw)), 2) if valid_sw.size > 0 else 0.0,
            "shockwave_dist_km_mean": round(float(np.mean(exp_a_sw_dist[:, j])), 2),
            "hero_avg_speed_kmh": round(float(hero_runs[scen]["avg_speed_kmh"]), 2),
            "hero_shockwave_speed_kmh": round(float(hero_runs[scen]["shockwave_speed_kmh"]), 2),
            "hero_shockwave_dist_km": round(float(hero_runs[scen]["shockwave_dist_km"]), 2),
        }

    # Exp C 汇总
    chaos_sp = float(np.mean(exp_c_speed[:, 0]))
    buf_sp = float(np.mean(exp_c_speed[:, 1]))
    chaos_hb = float(np.mean(exp_c_hb[:, 0]))
    buf_hb = float(np.mean(exp_c_hb[:, 1]))
    chaos_cong = float(np.mean(exp_c_cong[:, 0]) * 100.0)
    buf_cong = float(np.mean(exp_c_cong[:, 1]) * 100.0)
    chaos_delay = float(np.mean(exp_c_delay[:, 0]))
    buf_delay = float(np.mean(exp_c_delay[:, 1]))
    win_count = int(np.count_nonzero(exp_c_speed[:, 1] > exp_c_speed[:, 0]))

    exp_c_summary = {
        "CHAOS_MIX": {
            "avg_speed_kmh_mean": round(chaos_sp, 2),
            "avg_speed_kmh_std": round(float(np.std(exp_c_speed[:, 0])), 2),
            "throughput_vph_mean": round(float(np.mean(exp_c_flow[:, 0])), 1),
            "hard_brake_events_mean": round(chaos_hb, 1),
            "congestion_pct_mean": round(chaos_cong, 2),
            "total_delay_veh_min_mean": round(chaos_delay, 1),
            "hero_avg_speed_kmh": round(float(hero_runs["CHAOS_MIX"]["avg_speed_kmh"]), 2),
        },
        "BUFFER_5PCT": {
            "avg_speed_kmh_mean": round(buf_sp, 2),
            "avg_speed_kmh_std": round(float(np.std(exp_c_speed[:, 1])), 2),
            "throughput_vph_mean": round(float(np.mean(exp_c_flow[:, 1])), 1),
            "hard_brake_events_mean": round(buf_hb, 1),
            "congestion_pct_mean": round(buf_cong, 2),
            "total_delay_veh_min_mean": round(buf_delay, 1),
            "hero_avg_speed_kmh": round(float(hero_runs["BUFFER_5PCT"]["avg_speed_kmh"]), 2),
        },
        "speed_gain_pct": round((buf_sp - chaos_sp) / max(chaos_sp, 1e-6) * 100.0, 2),
        "speed_gain_kmh": round(buf_sp - chaos_sp, 2),
        "hard_brake_reduction_pct": round((chaos_hb - buf_hb) / max(chaos_hb, 1e-6) * 100.0, 2),
        "congestion_reduction_pct": round((chaos_cong - buf_cong) / max(chaos_cong, 1e-6) * 100.0, 2),
        "delay_saved_veh_min_mean": round(chaos_delay - buf_delay, 1),
        "buffer_win_rate_pct": round(win_count / float(n_seeds) * 100.0, 1),
        "buffer_wins": f"{win_count}/{n_seeds}",
    }

    # Exp D 密度相变曲线与临界密度自动识别
    exp_d_curve: List[Dict[str, Any]] = []
    for j, (dens, nc) in enumerate(zip(EXP_D_DENSITIES, EXP_D_COUNTS)):
        valid_sw = exp_d_sw_speed[:, j][exp_d_sw_speed[:, j] > 1.0]
        exp_d_curve.append({
            "density_veh_per_km_lane": dens,
            "total_cars": nc,
            "avg_speed_kmh_mean": round(float(np.mean(exp_d_speed[:, j])), 2),
            "throughput_vph_mean": round(float(np.mean(exp_d_flow[:, j])), 1),
            "jam_duration_sec_mean": round(float(np.mean(exp_d_jam_dur[:, j])), 1),
            "shockwave_dist_km_mean": round(float(np.mean(exp_d_sw_dist[:, j])), 2),
            "shockwave_speed_kmh_mean": round(float(np.mean(valid_sw)), 2) if valid_sw.size > 0 else 0.0,
            "congestion_pct_mean": round(float(np.mean(exp_d_cong[:, j]) * 100.0), 2),
            "hard_brake_events_mean": round(float(np.mean(exp_d_hb[:, j])), 1),
        })

    # 识别相变临界密度：拥堵持续时间首次陡增跨越 120s 或均速骤降斜率最大的密度档
    critical_density = EXP_D_DENSITIES[0]
    for item in exp_d_curve:
        if item["jam_duration_sec_mean"] >= 120.0 and item["shockwave_dist_km_mean"] >= 1.0:
            critical_density = item["density_veh_per_km_lane"]
            break

    # 汇总 Hero Seed 关键时间节点
    hero_bt = hero_runs["BRAKE_TAP"]
    hero_bt_ts_jam = hero_bt["ts_jam_count"]
    bt_jam_onset_idx = np.flatnonzero(hero_bt_ts_jam >= 5)
    bt_jam_onset_sec = round(float(bt_jam_onset_idx[0] * DT), 1) if bt_jam_onset_idx.size > 0 else 0.0
    bt_peak_jam_idx = int(np.argmax(hero_bt_ts_jam))
    bt_peak_jam_sec = round(float(bt_peak_jam_idx * DT), 1)

    data_slots: Dict[str, Any] = {
        "meta": {
            "episode": "EP04",
            "title": "1000 辆车高速堵车真凶",
            "model_ref": "IIDM + Reaction Delay + MOBIL (Sugiyama 2008 & Stern 2018)",
            "road_length_km": ROAD_LEN / 1000.0,
            "lanes": N_LANES,
            "sim_duration_sec": T_MAX,
            "dt_sec": DT,
            "batch_seeds_range": f"{SEEDS[0]}~{SEEDS[-1]}",
            "total_batch_runs": 390,
            "hero_seed": hero_seed,
            "hero_max_rel_err_pct": round(hero_max_rel_err * 100.0, 2),
        },
        "exp_a_four_suspects": exp_a_summary,
        "exp_b_single_cutter_time_debt": hero_sc_impact,
        "exp_c_buffer_5pct_damping": exp_c_summary,
        "exp_d_density_phase_transition": {
            "critical_density_veh_per_km_lane": critical_density,
            "curve": exp_d_curve,
        },
        "hero_key_timestamps_sec": {
            "brake_tap_start": 40.0,
            "brake_tap_end": 42.5,
            "brake_tap_jam_onset": bt_jam_onset_sec,
            "brake_tap_jam_peak": bt_peak_jam_sec,
            "brake_tap_peak_jam_cars": int(hero_bt_ts_jam[bt_peak_jam_idx]),
            "brake_tap_shockwave_start": round(float(hero_bt["shockwave_t_start"]), 1),
            "brake_tap_shockwave_end": round(float(hero_bt["shockwave_t_end"]), 1),
            "single_cutter_first_cut": (
                hero_sc_impact["cutter_log"][0]["t_sec"]
                if hero_sc_impact and hero_sc_impact["cutter_log"]
                else 40.0
            ),
            "single_cutter_last_cut": (
                hero_sc_impact["cutter_log"][-1]["t_sec"]
                if hero_sc_impact and hero_sc_impact["cutter_log"]
                else 180.0
            ),
        },
        "physics_qc_summary": {
            "global_min_gap_m": round(global_min_gap, 4),
            "any_nan_or_inf": global_any_nan,
            "batch_cache_mb": round(batch_npz_path.stat().st_size / (1024 * 1024), 2),
            "hero_cache_mb": round(hero_npz_path.stat().st_size / (1024 * 1024), 2),
            "elapsed_sec": round(time.perf_counter() - t_all_start, 2),
        },
    }

    json_path = EXPORT_DIR / "ep04_data_slots.json"
    json_path.write_text(json.dumps(data_slots, ensure_ascii=False, indent=2), encoding="utf-8")

    # =========================================================================
    # 8. 自动物理自检断言（全绿 PASS 方可交付）
    # =========================================================================
    print("\n[Phase 1] 执行自动物理自检断言...")

    # 断言 1: 零碰撞防穿模 & 零 NaN/Inf
    assert not global_any_nan, "FAIL: 仿真出现 NaN 或 Inf！"
    assert global_min_gap > 0.5, f"FAIL: 出现防穿模违例，最小净距 {global_min_gap:.4f} m <= 0.5 m！"
    print(f"  [PASS] 零碰撞防穿模与数值稳定性校验（全 397 场最小净距 = {global_min_gap:.4f} m > 0.5 m，0 NaN/Inf）")

    # 断言 2: 逆向刹车波波速落在真实物理区间 10 ~ 28 km/h
    bt_sw_mean = exp_a_summary["BRAKE_TAP"]["shockwave_speed_kmh_mean"]
    bt_sw_hero = exp_a_summary["BRAKE_TAP"]["hero_shockwave_speed_kmh"]
    assert 10.0 <= bt_sw_mean <= 28.0, f"FAIL: BRAKE_TAP 30组平均激波波速 {bt_sw_mean} km/h 超出 [10, 28]！"
    assert 10.0 <= bt_sw_hero <= 28.0, f"FAIL: Hero BRAKE_TAP 激波波速 {bt_sw_hero} km/h 超出 [10, 28]！"
    print(f"  [PASS] 逆向刹车波波速校验（30 组均值 = {bt_sw_mean:.2f} km/h，Hero = {bt_sw_hero:.2f} km/h ∈ [10, 28]）")

    # 断言 3: Hero Seed 满足代表性与三大筛选条件
    assert hero_runs["BASELINE"]["avg_speed_kmh"] > 100.0, "FAIL: Hero BASELINE 均速未超过 100 km/h！"
    assert hero_max_rel_err <= 0.08, f"FAIL: Hero 均速相对 30 组均值偏差 {hero_max_rel_err*100:.2f}% > 8%！"
    assert hero_sc_impact["cutter_saved_sec"] > 15.0, (
        f"FAIL: Hero 单加塞车省时 {hero_sc_impact['cutter_saved_sec']}s <= 15s！"
    )
    assert hero_sc_impact["shockwave_dist_km"] >= 2.0, (
        f"FAIL: Hero 单加塞车逆向波距 {hero_sc_impact['shockwave_dist_km']} km < 2.0 km！"
    )
    print(
        f"  [PASS] Hero Seed ({hero_seed}) 筛选条件全满足（BASELINE={hero_runs['BASELINE']['avg_speed_kmh']:.2f} km/h，"
        f"最大偏差={hero_max_rel_err*100:.2f}%，单加塞省时={hero_sc_impact['cutter_saved_sec']:.1f}s，"
        f"时间债={hero_sc_impact['network_debt_veh_min']:.1f}车·分，波距={hero_sc_impact['shockwave_dist_km']:.2f}km）"
    )

    # 断言 4: 缓存文件完整可读校验
    with np.load(batch_npz_path) as b_npz:
        assert b_npz["exp_a_speed"].shape == (30, 4)
        assert b_npz["exp_c_speed"].shape == (30, 2)
        assert b_npz["exp_d_speed"].shape == (30, 7)
        assert np.all(np.isfinite(b_npz["exp_a_speed"]))
        assert np.all(np.isfinite(b_npz["exp_c_speed"]))
        assert np.all(np.isfinite(b_npz["exp_d_speed"]))

    with np.load(hero_npz_path) as h_npz:
        assert int(h_npz["hero_seed"]) == hero_seed
        for scen in hero_scenarios:
            p = scen.lower()
            assert h_npz[f"{p}_x"].shape == (N_STEPS, 1000)
            assert h_npz[f"{p}_lane"].shape == (N_STEPS, 1000)
            assert h_npz[f"{p}_v"].shape == (N_STEPS, 1000)
            assert h_npz[f"{p}_acc"].shape == (N_STEPS, 1000)
            assert h_npz[f"{p}_role_id"].shape == (1000,)
            assert np.all(np.isfinite(h_npz[f"{p}_x"]))
            assert np.all(np.isfinite(h_npz[f"{p}_v"]))
            assert np.min(h_npz[f"{p}_v"]) >= 0.0

    print(
        f"  [PASS] 缓存完整可读校验（batch={data_slots['physics_qc_summary']['batch_cache_mb']} MB，"
        f"hero={data_slots['physics_qc_summary']['hero_cache_mb']} MB）"
    )
    print("\n================ ep04_data_slots.json 完整输出 ================\n")
    print(json.dumps(data_slots, ensure_ascii=False, indent=2))
    print("\n================================================================")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="EP04 IDM+MOBIL 千车高速交通流物理仿真引擎")
    parser.add_argument("--calibrate", action="store_true", help="仅运行少量种子快速物理校准")
    parser.add_argument("--seeds", type=int, default=3, help="校准模式使用的种子数量")
    args = parser.parse_args()

    if args.calibrate:
        run_calibration(args.seeds)
    else:
        run_full_phase1()
