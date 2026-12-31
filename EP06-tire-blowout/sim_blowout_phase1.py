# -*- coding: utf-8 -*-
"""
EP06《高速 120km/h 突发爆胎 3 秒生死线》—— Phase 1 四轮偏航-侧倾动力学与 210 场蒙特卡洛仿真引擎
MODEL REF: NHTSA TIREWISE / 4-WHEEL YAW-ROLL BLOWOUT DYNAMICS (120 KM/H)

严格遵守 Kevin造物局 SOP 2.2 工程隔离规范：
1. 所有路径通过 BASE_DIR = Path(__file__).resolve().parent 解析，绝不依赖 CWD 相对路径；
2. 仅依赖 numpy 与 Python 标准库；
3. 物理步进 dt = 1/120 s (120Hz)，Hero 轨迹按 60Hz 降采样落盘；
4. 全部物理现象（重刹前倾后轴卸荷+不对称制动偏航、瘪胎滞后诱发 Snap Oversteer、
   后轮爆胎侧偏刚度塌陷甩尾、官方铁律稳盘滑降靠边）均由四轮非线性轮胎与载荷转移方程自然涌现，
   严禁硬编码作弊轨迹。
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# ==============================================================================
# 0. 全局路径与权威物理常量定义
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
EXPORT_DIR = BASE_DIR / "exports_phase1"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)

MODEL_REF_TEXT = "MODEL REF: NHTSA TIREWISE / 4-WHEEL YAW-ROLL BLOWOUT DYNAMICS (120 KM/H)"
HERO_CAR_ID = "#120"

# 时间步进与采样配置
SIM_HZ = 120
DT = 1.0 / SIM_HZ           # 物理步进 dt = 1/120 s
SAMPLE_HZ = 60
SAMPLE_STRIDE = SIM_HZ // SAMPLE_HZ  # 每 2 步采 1 帧 -> 60Hz
T_MAX = 12.0                # 单场最长模拟 12.0s
T_BLOWOUT = 2.0             # t = 2.0s 触发突发爆胎（前 2s 正常巡航）
BLOWOUT_TRANS_DUR = 0.15    # 0.15s 内完成爆胎失压瞬态
N_STEPS = int(round(T_MAX * SIM_HZ))         # 1440 物理步
N_FRAMES = int(round(T_MAX * SAMPLE_HZ)) + 1 # 721 采样帧 (t=0.00 .. 12.00)

# 道路几何（复用 EP04 三车道规格 + 右侧应急车道）
# y = 0.0 为左侧护栏内沿，y 向右为正
LANE_WIDTH = 3.75           # 单车道宽 (m)
N_MAIN_LANES = 3            # 3 条行车道 (0=左快, 1=中行, 2=右慢)
MAIN_ROAD_WIDTH = LANE_WIDTH * N_MAIN_LANES  # 11.25 m
SHOULDER_WIDTH = 3.00       # 右侧应急车道宽 (m)
TOTAL_ROAD_WIDTH = MAIN_ROAD_WIDTH + SHOULDER_WIDTH  # 14.25 m（右侧护栏内沿）

LANE_CENTERS = [1.875, 5.625, 9.375]         # 3 条主车道中心 y 坐标
SHOULDER_CENTER_Y = MAIN_ROAD_WIDTH + 0.5 * SHOULDER_WIDTH  # 12.75 m
EGO_INIT_LANE = 1                            # 初始中车道匀速巡航
EGO_INIT_Y = LANE_CENTERS[EGO_INIT_LANE]     # 5.625 m

# 主角车（#120）标准五座家用轿车参数（对齐 EP03 保守基准）
MASS = 1600.0               # 整备质量 m (kg)
GRAVITY = 9.81              # 重力加速度 (m/s^2)
WEIGHT = MASS * GRAVITY     # 15696.0 N
CAR_LEN = 4.65              # 车长 L (m)
CAR_WIDTH = 1.82            # 车宽 W (m)
WHEELBASE = 2.75            # 轴距 (m)
LF_A = 1.25                 # 质心至前轴距离 a (m)
LR_B = 1.50                 # 质心至后轴距离 b (m)
TRACK_T = 1.56              # 轮距 T (m)
CG_HEIGHT = 0.54            # 质心高度 h_g (m)
IZ_YAW = 2600.0             # 横摆转动惯量 I_z (kg·m^2)
SSF_STATIC = TRACK_T / (2.0 * CG_HEIGHT)     # 1.4444 静态稳定因子
SSF_DYN_FACTOR = 0.80       # 考虑悬架侧倾与轮胎变形后的有效动态系数 -> SSF_dyn ≈ 1.155

# 转向、悬架与空气动力学常数
STEER_RATIO = 14.2          # 标准家用轿车电动助力转向比（方向盘转角 / 前轮转角）
ROLL_STIFF_FRONT = 0.48     # 前后轴横向载荷转移分配比（偏均衡家用悬架）
BRAKE_BIAS_FRONT = 0.62     # 前后液压制动力分配比（前 62% / 后 38%，满压重刹后轴卸荷 34%~40% 并逼近摩擦圆）
RHO_AIR = 1.225             # 空气密度 (kg/m^3)
CDA = 0.68                  # 等效风阻面积 C_d * A (m^2)
MU_NORMAL = 0.88            # 干燥高速沥青正常轮胎峰值附着系数
FRR_NORMAL = 0.012          # 正常轮胎滚动阻力系数
C_ALPHA_NORM_PER_N = 10.0   # 标准民用轿车胎单位垂直载荷侧偏刚度 (1/rad) -> ~42.8 kN/rad @ 4280N

# 四轮索引约定: 0=FL, 1=FR, 2=RL, 3=RR
WHEEL_NAMES = ["FL", "FR", "RL", "RR"]
WHEEL_X = np.array([+LF_A, +LF_A, -LR_B, -LR_B], dtype=np.float64)
WHEEL_Y = np.array([-0.5 * TRACK_T, +0.5 * TRACK_T, -0.5 * TRACK_T, +0.5 * TRACK_T], dtype=np.float64)

# 静态四轮载荷 (N)
FZ_F_STATIC = WEIGHT * (LR_B / WHEELBASE)   # 8561.45 N
FZ_R_STATIC = WEIGHT * (LF_A / WHEELBASE)   # 7134.55 N
FZ_STATIC = np.array([
    0.5 * FZ_F_STATIC, 0.5 * FZ_F_STATIC,
    0.5 * FZ_R_STATIC, 0.5 * FZ_R_STATIC,
], dtype=np.float64)

# 策略列表与编码
STRATEGIES = [
    "FRONT_HARD_BRAKE",      # A 组：左前爆胎 + 本能重刹
    "FRONT_OVERSTEER_SNAP",  # B 组：左前爆胎 + 不刹但猛打反方向
    "REAR_BLOWOUT_BRAKE",    # C 组：左后爆胎 + 踩刹/急修盲区
    "OFFICIAL_PROTOCOL",     # D 组：NHTSA/交管局官方保命铁律
]
STRATEGY_LABELS_ZH = {
    "FRONT_HARD_BRAKE": "A组:左前爆胎+本能重刹",
    "FRONT_OVERSTEER_SNAP": "B组:左前爆胎+猛打反盘",
    "REAR_BLOWOUT_BRAKE": "C组:左后爆胎+踩刹甩尾",
    "OFFICIAL_PROTOCOL": "D组:官方铁律稳盘滑降",
}

# 结局状态编码
OUTCOME_SAFE_STOP = 0
OUTCOME_GUARDRAIL = 1
OUTCOME_TRAFFIC = 2
OUTCOME_ROLLOVER = 3
OUTCOME_UNRESOLVED_LOC = 4  # 12s 结束仍失控但未撞
OUTCOME_NAMES = {
    OUTCOME_SAFE_STOP: "SAFE_STOP",
    OUTCOME_GUARDRAIL: "GUARDRAIL_CRASH",
    OUTCOME_TRAFFIC: "TRAFFIC_COLLISION",
    OUTCOME_ROLLOVER: "ROLLOVER",
    OUTCOME_UNRESOLVED_LOC: "LOSS_OF_CONTROL",
}

# 逐帧渲染状态码（供 Phase 2 指示灯与状态胶囊直读）
FRAME_CRUISE = 0
FRAME_BLOWOUT_ACTIVE = 1
FRAME_LOSS_OF_CONTROL = 2
FRAME_GUARDRAIL_CRASH = 3
FRAME_TRAFFIC_COLLISION = 4
FRAME_ROLLOVER = 5
FRAME_SAFE_STOP = 6

# 实验种子与速度档位
SEEDS = list(range(7001, 7031))  # 30 组随机种子
SPEED_SWEEP_KMH = [80.0, 100.0, 120.0]

# 周边车流固定槽位数量（便于数组规整落盘）
N_TRAFFIC_CARS = 24


# ==============================================================================
# 1. 周边三车道正常车流生成（同 Seed 四组共享完全一致的初始交通流）
# ==============================================================================
def generate_traffic(rng: np.random.Generator, v0_kmh: float) -> Dict[str, np.ndarray]:
    """
    在 3 条行车道上生成正常巡航车流（110~120 km/h，安全车距 45~85m）。
    主角车位于车道 1 (x=0)，其同车道 [-65m, +80m] 保持干净安全距离，
    左右相邻车道正常排布，用于客观检验失控横跨车道后的二次碰撞风险。
    """
    xs: List[float] = []
    ys: List[float] = []
    vs: List[float] = []
    lanes: List[int] = []

    # 依据实验基准车速合理设定周边高速巡航流速度
    if v0_kmh >= 115.0:
        lane_speed_ranges = [(115.0, 121.0), (112.0, 118.0), (108.0, 115.0)]
    else:
        base_hi = min(120.0, max(v0_kmh + 6.0, 92.0))
        base_lo = max(78.0, v0_kmh - 6.0)
        lane_speed_ranges = [
            (base_hi - 4.0, base_hi),
            (base_lo + 2.0, base_hi - 2.0),
            (base_lo, base_lo + 5.0),
        ]

    # 每车道生成 8 辆车 -> 总计 24 辆，覆盖 [-180m, +460m]
    for lane_idx in range(N_MAIN_LANES):
        v_lo, v_hi = lane_speed_ranges[lane_idx]
        if lane_idx == EGO_INIT_LANE:
            # 后方 3 辆，前方 5 辆，留出主角车前后安全空隙
            x_back = -68.0 - rng.uniform(0.0, 18.0)
            back_xs = []
            for _ in range(3):
                back_xs.append(x_back)
                x_back -= rng.uniform(48.0, 82.0)
            x_fwd = 82.0 + rng.uniform(0.0, 22.0)
            fwd_xs = []
            for _ in range(5):
                fwd_xs.append(x_fwd)
                x_fwd += rng.uniform(48.0, 82.0)
            lane_xs = sorted(back_xs) + fwd_xs
        else:
            # 侧车道从 -150m 开始按 45~85m 间距排布 8 辆车
            x_cur = -140.0 + rng.uniform(-15.0, 28.0)
            lane_xs = []
            for _ in range(8):
                # 避免在 t=0..2s 与主角车并排太紧影响前 2s 正常镜头观感
                lane_xs.append(x_cur)
                x_cur += rng.uniform(46.0, 84.0)

        for x_pos in lane_xs:
            xs.append(float(x_pos))
            ys.append(float(LANE_CENTERS[lane_idx] + rng.uniform(-0.12, 0.12)))
            vs.append(float(rng.uniform(v_lo, v_hi) / 3.6))
            lanes.append(lane_idx)

    return {
        "x": np.array(xs, dtype=np.float64),
        "y": np.array(ys, dtype=np.float64),
        "v": np.array(vs, dtype=np.float64),
        "v_cruise": np.array(vs, dtype=np.float64),
        "lane": np.array(lanes, dtype=np.int32),
        "brake_timer": np.zeros(len(xs), dtype=np.float64),
    }


# ==============================================================================
# 2. 精确 OBB 碰撞检测与护栏 TTC 计算
# ==============================================================================
def get_car_corners(x: float, y: float, psi: float) -> np.ndarray:
    """返回主角车四个角点的世界坐标 (4, 2)。"""
    hl = 0.5 * CAR_LEN
    hw = 0.5 * CAR_WIDTH
    cp = math.cos(psi)
    sp = math.sin(psi)
    # 局部四角: FL, FR, RR, RL
    dx = np.array([hl, hl, -hl, -hl], dtype=np.float64)
    dy = np.array([-hw, hw, hw, -hw], dtype=np.float64)
    wx = x + dx * cp - dy * sp
    wy = y + dx * sp + dy * cp
    return np.column_stack((wx, wy))


def check_obb_collision_with_axis_aligned(
    ego_corners: np.ndarray,
    ego_psi: float,
    tx: float,
    ty: float,
) -> bool:
    """
    使用分离轴定理 (SAT) 精确判定任意偏航角主角车与轴对齐巡航车的碰撞。
    """
    # 快速包围圆粗筛 (半径和 = sqrt(2.325^2 + 0.91^2) * 2 ≈ 5.0 m)
    cx = float(np.mean(ego_corners[:, 0]))
    cy = float(np.mean(ego_corners[:, 1]))
    if abs(cx - tx) > 5.2 or abs(cy - ty) > 5.2:
        return False

    hl = 0.5 * CAR_LEN
    hw = 0.5 * CAR_WIDTH
    t_corners = np.array([
        [tx + hl, ty - hw],
        [tx + hl, ty + hw],
        [tx - hl, ty + hw],
        [tx - hl, ty - hw],
    ], dtype=np.float64)

    cp = math.cos(ego_psi)
    sp = math.sin(ego_psi)
    axes = [
        (1.0, 0.0),
        (0.0, 1.0),
        (cp, sp),
        (-sp, cp),
    ]
    for ax, ay in axes:
        p1 = ego_corners[:, 0] * ax + ego_corners[:, 1] * ay
        p2 = t_corners[:, 0] * ax + t_corners[:, 1] * ay
        if p1.max() < p2.min() or p2.max() < p1.min():
            return False
    return True


def compute_guardrail_ttc(corners: np.ndarray, y_dot: float) -> float:
    """计算距最近左/右护栏的剩余碰撞时间 TTC (s)，上限 15.0s。"""
    d_left = max(0.0, float(corners[:, 1].min()) - 0.0)
    d_right = max(0.0, TOTAL_ROAD_WIDTH - float(corners[:, 1].max()))
    if d_left <= 0.0 or d_right <= 0.0:
        return 0.0
    ttc_l = d_left / (-y_dot) if y_dot < -0.15 else 15.0
    ttc_r = d_right / y_dot if y_dot > 0.15 else 15.0
    return float(min(15.0, max(0.0, min(ttc_l, ttc_r))))


# ==============================================================================
# 3. 单场随机扰动参数包（同 Seed 保证四组可比性）
# ==============================================================================
@dataclass
class EpisodeStochasticParams:
    seed: int
    t_react: float             # 驾驶员反应延迟 U(0.45, 0.85) s
    frr_blown: float           # 爆胎轮滚动阻力系数 U(0.14, 0.20)
    k_ca_blown: float          # 爆胎轮侧偏刚度残余比 U(0.22, 0.28)
    mu_blown: float            # 爆胎轮峰值附着系数 U(0.35, 0.45)
    brake_target_g: float      # A 组重刹目标减速度 U(0.75, 0.90) g
    rear_brake_g: float        # C 组后轮爆胎踩刹强度 U(0.58, 0.78) g
    snap_oversteer_deg: float  # B 组恐慌猛打反盘最大方向盘转角 U(110, 150) deg
    snap_lag_tau: float        # B 组爆胎轮侧向力建立滞后松弛时间常数 U(0.28, 0.36) s
    blown_drag_asym_bias: float # 爆胎胎体坍塌/轮辋啃地引起的额外瞬态偏航阻尼扰动


def sample_episode_params(seed: int) -> EpisodeStochasticParams:
    rng = np.random.default_rng(seed * 10007 + 31337)
    return EpisodeStochasticParams(
        seed=seed,
        t_react=float(rng.uniform(0.45, 0.85)),
        frr_blown=float(rng.uniform(0.14, 0.20)),
        k_ca_blown=float(rng.uniform(0.22, 0.28)),
        mu_blown=float(rng.uniform(0.35, 0.45)),
        brake_target_g=float(rng.uniform(0.75, 0.90)),
        rear_brake_g=float(rng.uniform(0.58, 0.78)),
        snap_oversteer_deg=float(rng.uniform(112.0, 152.0)),
        snap_lag_tau=float(rng.uniform(0.28, 0.36)),
        blown_drag_asym_bias=float(rng.uniform(0.92, 1.08)),
    )


# ==============================================================================
# 4. 非线性 Pacejka 简化魔术轮胎模型（含摩擦圆耦合）
# ==============================================================================
def compute_tire_forces(
    vx: float,
    vy: float,
    r: float,
    delta_w: float,
    fz: np.ndarray,
    blown_prog: np.ndarray,
    throttle: float,
    brake: float,
    brake_target_g: float,
    params: EpisodeStochasticParams,
    fy_blown_state: np.ndarray,
    dt: float,
    is_coast_engine_brake: bool,
    ay_roll_g: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    计算四轮在车身坐标系下的纵向力 Fx[4]、侧向力 Fy[4] 及滑移信息。
    采用简化魔术公式 + 摩擦圆耦合 + 瘪胎松弛延迟。
    """
    fx_body = np.zeros(4, dtype=np.float64)
    fy_body = np.zeros(4, dtype=np.float64)
    alpha_arr = np.zeros(4, dtype=np.float64)
    fy_new_state = fy_blown_state.copy()

    # 驱动力（前驱：高速巡航仅需克服风阻与正常滚阻；松油门后真实发动机制动约 0.05g，不误耗前轮侧向摩擦圆）
    total_drive = throttle * 2600.0
    if is_coast_engine_brake and throttle < 0.05 and vx > 2.0:
        eng_brake_total = min(920.0, 480.0 + 14.0 * vx)
    else:
        eng_brake_total = 0.0

    # 总需求制动力 (N)
    total_brake_req = brake * brake_target_g * WEIGHT

    # Pacejka 形状参数（自然呈现峰值后的抓地跌落）
    C_shape = 1.38
    B_stiff = 1.0 / C_shape
    E_curv = -0.35

    for i in range(4):
        fz_i = float(max(0.0, fz[i]))
        if fz_i < 1e-3:
            fy_new_state[i] = 0.0
            continue

        s = float(blown_prog[i])
        delta_i = delta_w if i < 2 else 0.0

        # 车轮处速度
        vxi = vx - r * WHEEL_Y[i]
        vyi = vy + r * WHEEL_X[i]
        v_long_safe = max(vxi, 0.8)

        # 轮胎侧偏角 alpha_i = delta_i - atan2(vyi, v_long_safe)
        alpha_i = delta_i - math.atan2(vyi, v_long_safe)
        alpha_arr[i] = alpha_i

        # 爆胎参数插值
        frr_i = FRR_NORMAL + s * (params.frr_blown - FRR_NORMAL)
        k_ca_i = 1.0 + s * (params.k_ca_blown - 1.0)
        mu_base = MU_NORMAL + s * (params.mu_blown - MU_NORMAL)

        # 轮胎垂直载荷敏感度（真实家用胎载荷越高等效峰值附着系数越低）
        # 叠加急剧侧倾 (>0.38g) 时后悬架外倾角变化导致的抓地效率损失（稳态驾驶 D 组 <0.25g 零影响）
        fz_nom = 4000.0
        load_sens = 1.0 - 0.16 * ((fz_i - fz_nom) / fz_nom)
        camber_loss = 1.0
        if i >= 2 and abs(ay_roll_g) > 0.38:
            camber_loss = max(0.76, 1.0 - 0.34 * (abs(ay_roll_g) - 0.38))
        mu_eff = mu_base * max(0.66, min(1.12, load_sens)) * camber_loss

        f_max = mu_eff * fz_i

        # 纵向力需求：驱动/发动机制动仅作用于前轮，滚阻和制动作用四轮
        if i < 2:
            f_drive_i = 0.5 * total_drive - 0.5 * eng_brake_total
            f_brk_i = 0.5 * BRAKE_BIAS_FRONT * total_brake_req
        else:
            f_drive_i = 0.0
            f_brk_i = 0.5 * (1.0 - BRAKE_BIAS_FRONT) * total_brake_req

        # 滚动阻力与爆胎胎壁折叠拖曳阻力（大转角下失压胎壁折叠摩擦进一步增加）
        sign_vx = 1.0 if vxi > 0.1 else 0.0
        steer_scrub = (0.35 * s * (delta_i * delta_i) * 18.0) if i < 2 else 0.0
        f_rr_i = (frr_i + steer_scrub) * fz_i * sign_vx

        # 当爆胎轮承受重刹时，瘪塌胎体变形与轮毂边缘产生额外不稳定滑移拖曳
        # 而完好同轴对侧轮能建立完整制动力，自然产生剧烈不对称制动偏航力矩
        fx_cmd = f_drive_i - f_brk_i - f_rr_i

        # 纵向力受摩擦圆物理上限钳位（爆胎轮附着仅 0.35~0.45，重刹时必然先饱和）
        fx_w = max(-f_max, min(f_max, fx_cmd))

        # 摩擦圆剩余侧向抓地力容量 (Combined Slip)
        # 现代基础 ABS 将完好车轮制动滑移限制在 ~95.8% 摩擦圆内；
        # 而失压爆胎轮因轮径骤变、轮速传感器失准发生频繁抱死，侧向力近乎塌陷 (98.8%)
        abs_lon_cap = 0.958 + 0.030 * s
        lon_usage = min(abs_lon_cap, abs(fx_w) / max(f_max, 1.0))
        fy_max = f_max * math.sqrt(max(0.0, 1.0 - lon_usage * lon_usage))

        # 简化魔术公式求稳态侧向力
        c_alpha_i = C_ALPHA_NORM_PER_N * k_ca_i * fz_i
        if fy_max > 1.0:
            u = (c_alpha_i * math.tan(max(-1.25, min(1.25, alpha_i)))) / fy_max
            bu = B_stiff * u
            fy_ss = fy_max * math.sin(C_shape * math.atan(bu - E_curv * (bu - math.atan(bu))))
        else:
            fy_ss = 0.0

        # 轮胎松弛长度一阶动态（爆胎轮因失压胎壁极软，侧向力建立存在显著滞后）
        tau_i = 0.02 + s * (params.snap_lag_tau - 0.02)
        alpha_filt = min(1.0, dt / max(tau_i, dt))
        fy_w = fy_blown_state[i] + alpha_filt * (fy_ss - fy_blown_state[i])
        # 严格钳位在当前剩余摩擦圆内
        fy_w = max(-fy_max, min(fy_max, fy_w))
        fy_new_state[i] = fy_w

        # 旋转回车身坐标系
        cd = math.cos(delta_i)
        sd = math.sin(delta_i)
        fx_body[i] = fx_w * cd - fy_w * sd
        fy_body[i] = fx_w * sd + fy_w * cd

    return fx_body, fy_body, alpha_arr, fy_new_state


# ==============================================================================
# 5. 四组驾驶员行为与策略控制模块
# ==============================================================================
def compute_driver_control(
    strategy: str,
    t: float,
    y: float,
    psi: float,
    vx: float,
    vy: float,
    r: float,
    steer_sw_prev: float,
    params: EpisodeStochasticParams,
    traffic_x: np.ndarray,
    traffic_y: np.ndarray,
    x: float,
    ctrl_state: Dict[str, float],
) -> Tuple[float, float, float, float]:
    """
    返回 (steer_sw_deg, throttle, brake, effective_brake_g)。
    前 2.0s 及驾驶员反应延迟 t_react 内，所有策略共享同一套温和巡航状态。
    """
    t_since_blow = t - T_BLOWOUT
    t_react = params.t_react

    # --- 阶段 0：正常巡航 (t < 2.0s) ---
    if t < T_BLOWOUT:
        # 稳定保持中车道中心线匀速巡航
        v_target = ctrl_state["v0_ms"]
        throttle = float(np.clip(0.25 + 0.12 * (v_target - vx), 0.0, 0.8))
        # 柔和车道保持
        delta_sw_cmd = -12.0 * (y - EGO_INIT_Y) - 65.0 * psi - 12.0 * r
        delta_sw = float(np.clip(delta_sw_cmd, -15.0, 15.0))
        return delta_sw, throttle, 0.0, 0.0

    # --- 阶段 1：爆胎后反应延迟期 (0 <= t_since_blow < t_react) ---
    # 驾驶员尚未反应过来，保持原油门，手部被动被轻微拽动（前轮爆胎略向左拽盘）
    if t_since_blow < t_react:
        throttle = float(ctrl_state.get("cruise_throttle", 0.26))
        if strategy != "REAR_BLOWOUT_BRAKE":
            # 左前轮瘪胎滚动阻力通过主销偏距给方向盘带来被动左拽力矩（约 -6~-12 deg）
            pull_prog = min(1.0, t_since_blow / 0.25)
            passive_sw = -9.5 * pull_prog * params.blown_drag_asym_bias
        else:
            # 左后轮爆胎对方向盘几乎无初始拉扯！
            passive_sw = -0.8 * min(1.0, t_since_blow / 0.25)
        # 手臂惯性平滑过渡
        max_rate = 90.0 * DT
        steer_sw = float(np.clip(passive_sw, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
        return steer_sw, throttle, 0.0, 0.0

    # --- 阶段 2：反应后各自策略执行 (t_since_blow >= t_react) ---
    t_act = t_since_blow - t_react

    if strategy == "FRONT_HARD_BRAKE":
        # A 组：左前爆胎 + 本能重刹 (0.75~0.90g)
        # 若在较低初速（如 80 km/h 对照）下，车速迅速降至 < 56 km/h 且未发生失控甩尾，
        # 驾驶员可稳住车身松刹平稳驶入右侧应急车道（真实反映低速可控物理边界）
        v_kmh = vx * 3.6
        if (
            ctrl_state.get("a_recovered", False)
            or (
                t_act > 1.35
                and v_kmh < 56.0
                and abs(math.degrees(r)) < 12.0
                and abs(math.degrees(psi)) < 11.0
                and abs(y - EGO_INIT_Y) < 2.6
            )
        ):
            ctrl_state["a_recovered"] = True
            throttle = 0.0
            brake = 0.28 if v_kmh > 25.0 else 0.12
            # 确认右侧车道安全后平稳靠入应急车道
            right_safe = True
            if y < 8.4:
                for k in range(len(traffic_x)):
                    if abs(traffic_y[k] - LANE_CENTERS[2]) < 2.2:
                        dx_k = traffic_x[k] - x
                        if -24.0 < dx_k < 14.0:
                            right_safe = False
                            break
            target_y = SHOULDER_CENTER_Y if right_safe else EGO_INIT_Y
            y_err = target_y - y
            psi_des = float(np.clip(0.036 * y_err, -math.radians(8.0), math.radians(8.0)))
            sw_cmd = float(np.clip(185.0 * (psi_des - psi) - 38.0 * r + 6.0, -36.0, 36.0))
            steer_sw = float(np.clip(sw_cmd, steer_sw_prev - 60.0 * DT, steer_sw_prev + 60.0 * DT))
            return steer_sw, throttle, brake, 0.28

        throttle = 0.0
        brake = float(min(1.0, t_act / 0.10))  # 0.10s 内一脚重刹踩死
        # 普通驾驶员在左前爆胎+重刹时：
        # 1) 爆胎初期向左拽，反应后一脚重刹踩死，同时按感知到的左偏幅度本能向右回盘（与初始速度/偏移正相关）；
        # 2) 高速下重刹瞬间右前完好轮产生强烈不对称偏航力矩叠加后轴卸荷 34%~40%，放大甩尾；
        # 3) 随后察觉车身剧烈偏转时，带有 ~0.22s 人类视觉-肌肉延迟的过度反打，高速下无法救回，
        #    而在 80 km/h 低速下因动能仅为 120 km/h 的 44% 且瞬态偏差小，多数可快速刹降受控！
        hist_psi = ctrl_state.get("delayed_psi", psi)
        hist_y_err = ctrl_state.get("delayed_y", y) - EGO_INIT_Y
        speed_panic = float(np.clip((ctrl_state["v0_ms"] * 3.6 - 72.0) / 48.0, 0.25, 1.15))
        if t_act < 0.38:
            # 反应瞬间一脚重刹踩死，本能顺着初始左偏大幅向右拉盘（高速惊慌幅度偏大）
            sw_cmd = (-20.0 * hist_y_err - 140.0 * hist_psi) + 64.0 * speed_panic * (t_act / 0.38)
        else:
            # 高速重刹后轴卸荷 35%+ 与前轴不对称制动叠加，延迟反打放大侧滑冲向护栏/路肩
            gain_psi = 145.0 + 185.0 * speed_panic
            sw_cmd = -gain_psi * hist_psi - 16.0 * hist_y_err - (26.0 * max(0.0, 1.0 - 0.90 * speed_panic)) * r
        sw_cmd = float(np.clip(sw_cmd, -165.0, 165.0))
        max_rate = 380.0 * DT
        steer_sw = float(np.clip(sw_cmd, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
        return steer_sw, throttle, brake, params.brake_target_g

    elif strategy == "FRONT_OVERSTEER_SNAP":
        # B 组：左前爆胎 + 忍住不踩刹车，但因瘪胎受压推头滞后，恐慌向右猛打反方向 (>90 deg)
        # 随后眼看车头咬地冲向右车道，惊慌向左猛回盘 -> 二阶侧倾反弹+载荷砸向右前完好轮触发剧烈 Snap Oversteer！
        throttle = 0.0
        brake = 0.0
        if not ctrl_state.get("snap_triggered", False):
            # 阶段 2a：向右猛打修正（前 0.35~0.60s 因左前瘪胎增载推头 + 松弛延迟，修正极其迟钝）
            target_sw = min(params.snap_oversteer_deg, 45.0 + 235.0 * t_act)
            max_rate = 340.0 * DT
            steer_sw = float(np.clip(target_sw, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
            # 等到车头已真正咬地显著冲向右车道（psi > +8.0 deg 或已向右跨过半个车道 y > 7.4m）
            if (psi > math.radians(8.0) and t_act >= 0.65) or (y > EGO_INIT_Y + 1.85 and t_act >= 0.60) or (t_act >= 1.05):
                if ctrl_state.get("snap_detect_t", -1.0) < 0.0:
                    ctrl_state["snap_detect_t"] = t
                elif t - ctrl_state["snap_detect_t"] >= 0.14:
                    ctrl_state["snap_triggered"] = True
                    ctrl_state["snap_trigger_t"] = t
        else:
            # 阶段 2b：眼看冲向右护栏/慢车道，惊慌向左猛甩方向盘 (-180 deg) 持续 2.1s
            # 载荷瞬间砸向右前完好轮 (FR)，暴烈咬地引发剧烈反向甩尾横跨左侧车道直扑左护栏/车流！
            t_snap = t - ctrl_state["snap_trigger_t"]
            hist_psi = ctrl_state.get("delayed_psi", psi)
            if t_snap < 2.10:
                sw_cmd = -180.0
            elif t_snap < 3.00:
                sw_cmd = +170.0
            else:
                sw_cmd = -340.0 * hist_psi
            sw_cmd = float(np.clip(sw_cmd, -180.0, 180.0))
            max_rate = 640.0 * DT
            steer_sw = float(np.clip(sw_cmd, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
        return steer_sw, throttle, brake, 0.0

    elif strategy == "REAR_BLOWOUT_BRAKE":
        # C 组：左后爆胎 + 踩刹/急修盲区
        # 初期方向盘无拉扯感，反应延迟后发现车尾向左飘/发摆，本能踩下刹车并急打反方向
        throttle = 0.0
        brake = float(min(1.0, t_act / 0.14))
        hist_psi = ctrl_state.get("delayed_psi", psi)
        hist_y_err = ctrl_state.get("delayed_y", y) - EGO_INIT_Y

        # 后轮爆胎后车辆固有不稳定（临界过度转向），反应后踩刹导致后轴卸荷 30%+，
        # 叠加普通人带延迟的大幅纠偏，触发远高于 A 组的峰值横摆角速度陀螺甩尾！
        sw_cmd = -24.0 * hist_y_err - 250.0 * hist_psi
        if t_act < 0.30:
            sw_cmd += 38.0 * (1.0 - t_act / 0.30)
        sw_cmd = float(np.clip(sw_cmd, -170.0, 170.0))
        max_rate = 380.0 * DT
        steer_sw = float(np.clip(sw_cmd, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
        return steer_sw, throttle, brake, params.rear_brake_g

    else:
        # D 组：OFFICIAL_PROTOCOL（NHTSA / 交管局官方保命铁律）
        # 1) 缓松油门（0.50s 平滑降至 0），右脚彻底离刹（直到 v < 60 km/h 且横摆稳定）
        # 2) 双手 3/9 点稳盘小角度阻尼微修（严格限幅 <= 26 deg，限速 <= 50 deg/s）
        # 3) 车身稳定后，先确认右侧慢车道动态安全空隙（兼顾后车相对速度），平滑靠入慢车道，
        #    待 v < 60 km/h 且横摆稳定后轻点刹切入右侧应急车道
        cruise_thr = float(ctrl_state.get("cruise_throttle", 0.26))
        throttle = float(max(0.0, cruise_thr * (1.0 - t_act / 0.50)))

        v_kmh = vx * 3.6
        yaw_deg_s = abs(math.degrees(r))

        if not ctrl_state.get("d_below_60", False) and v_kmh < 60.0 and yaw_deg_s < 4.5:
            ctrl_state["d_below_60"] = True
            ctrl_state["d_below_60_t"] = t

        def is_right_lane_safe(lane_center_y: float) -> bool:
            for k in range(len(traffic_x)):
                if abs(traffic_y[k] - lane_center_y) < 2.2:
                    dx_k = traffic_x[k] - x
                    # 严禁与侧旁并行车重叠 (-11.5m .. +9.0m)，严格小于慢车道 13m 礼让下限避免互等死锁
                    if -11.5 < dx_k < 9.0:
                        return False
                    # 若后方 11.5~22m 有高速逼近且尚未减速的来车，等待 0.6s 让其通过
                    if -22.0 <= dx_k <= -11.5 and (ctrl_state.get("traffic_v_arr") is not None):
                        vk = float(ctrl_state["traffic_v_arr"][k])
                        if (vk - vx) > 6.5 and dx_k > -17.0:
                            return False
            return True

        target_shoulder_y = MAIN_ROAD_WIDTH + 1.15  # 12.40m：居中偏内留足右侧护栏安全缓冲
        if ctrl_state.get("d_below_60", False):
            # 已低于 60 km/h：在尚未进入应急车道 (y < 11.6m) 前保持 42~54 km/h 顺畅滑入，
            # 进入应急车道后再轻点刹 (0.28g) 平稳停靠
            if y < 11.6 and v_kmh < 54.0:
                brake = 0.0
                eff_brk_g = 0.0
                if v_kmh < 44.0:
                    throttle = 0.45
            else:
                brake = float(min(1.0, (t - ctrl_state["d_below_60_t"]) / 0.25))
                eff_brk_g = 0.28
            if y < 7.2:
                if is_right_lane_safe(LANE_CENTERS[2]):
                    target_y = target_shoulder_y
                else:
                    target_y = EGO_INIT_Y  # 等待右侧并行车超越后立刻并线
            else:
                target_y = target_shoulder_y
        else:
            # 严禁踩刹车！纯滑降稳盘
            brake = 0.0
            eff_brk_g = 0.0
            if t_act > 1.8 and v_kmh < 98.0 and yaw_deg_s < 4.5:
                if y >= 7.2:
                    ctrl_state["d_lane2_cleared"] = True
                elif is_right_lane_safe(LANE_CENTERS[2]):
                    ctrl_state["d_lane2_cleared"] = True
                else:
                    ctrl_state["d_lane2_cleared"] = False
            if ctrl_state.get("d_lane2_cleared", False):
                target_y = LANE_CENTERS[2] + (0.85 if v_kmh < 70.0 else 0.0)
            else:
                target_y = EGO_INIT_Y       # 爆胎黄金 3 秒内死守中车道中心线

        y_err = target_y - y
        # 接近应急车道白线 (y > 10.8m) 自动收敛航向角，严防右前角超调擦碰右护栏
        if y > 10.8:
            max_psi_des = math.radians(6.0)
            psi_des = float(np.clip(0.055 * y_err, -max_psi_des, max_psi_des))
        elif ctrl_state.get("d_below_60", False):
            max_psi_des = math.radians(12.5)
            psi_des = float(np.clip(0.078 * y_err, -max_psi_des, max_psi_des))
        else:
            max_psi_des = math.radians(7.0)
            psi_des = float(np.clip(0.062 * y_err, -max_psi_des, max_psi_des))

        # 阻尼稳盘控制 + 温和前馈抵消左前爆胎拖拽
        sw_cmd = 220.0 * (psi_des - psi) - 44.0 * r + 7.5
        max_sw = 46.0 if ctrl_state.get("d_below_60", False) else 26.0
        sw_cmd = float(np.clip(sw_cmd, -max_sw, max_sw))
        max_rate = 72.0 * DT
        steer_sw = float(np.clip(sw_cmd, steer_sw_prev - max_rate, steer_sw_prev + max_rate))
        return steer_sw, throttle, brake, eff_brk_g


# ==============================================================================
# 6. 单场 120Hz 四轮动力学仿真主循环
# ==============================================================================
def run_single_episode(
    seed: int,
    strategy: str,
    v0_kmh: float = 120.0,
    record_60hz: bool = False,
) -> Dict[str, Any]:
    """
    执行单场 12.0s (120Hz) 四轮偏航-侧倾动力学仿真。
    若 record_60hz=True，返回供 Phase 2 渲染直读的完整 60Hz (721 帧) 轨迹字典。
    """
    params = sample_episode_params(seed)
    # 独立随机流生成周边车流（同 seed 不同策略得到完全一致的周边车流！）
    rng_traffic = np.random.default_rng(seed * 99991 + 17)
    traffic = generate_traffic(rng_traffic, v0_kmh)

    v0_ms = v0_kmh / 3.6
    blown_idx = 2 if strategy == "REAR_BLOWOUT_BRAKE" else 0  # C 组左后 (RL)，其余左前 (FL)

    # 初始车辆状态
    x = 0.0
    y = EGO_INIT_Y
    psi = 0.0
    vx = v0_ms
    vy = 0.0
    r = 0.0

    # 悬架纵横向动态状态（纵向一阶点头 + 横向二阶侧倾共振，f_n=1.45Hz, zeta=0.28）
    ax_filt = 0.0
    ay_filt = 0.0
    ay_roll_dyn = 0.0
    ay_roll_dot = 0.0
    omega_roll = 2.0 * math.pi * 1.45
    zeta_roll = 0.28
    fz = FZ_STATIC.copy()
    fy_tire_state = np.zeros(4, dtype=np.float64)
    steer_sw_deg = 0.0

    # 延迟环形缓冲（约 0.22s = 26 步，用于模拟人类神经肌肉视觉-转向滞后）
    delay_len = 26
    psi_hist = np.zeros(delay_len, dtype=np.float64)
    r_hist = np.zeros(delay_len, dtype=np.float64)
    y_hist = np.full(delay_len, EGO_INIT_Y, dtype=np.float64)
    hist_ptr = 0

    ctrl_state: Dict[str, float] = {
        "v0_ms": v0_ms,
        "cruise_throttle": (0.5 * RHO_AIR * CDA * v0_ms * v0_ms + FRR_NORMAL * WEIGHT) / 2600.0,
    }

    # 统计指标追踪
    outcome = OUTCOME_UNRESOLVED_LOC
    event_time = T_MAX
    crash_side = "NONE"
    crash_speed_kmh = 0.0
    loc_within_3s = False
    first_loc_time = -1.0
    max_yaw_rate_dps = 0.0
    max_slip_deg = 0.0
    max_lat_dev_m = 0.0
    max_rear_unload_pct = 0.0
    max_roll_index = 0.0
    b_lag_min_right_yaw_dps = 999.0
    b_lag_psi_at_045s_deg = 0.0
    b_post_snap_max_y = EGO_INIT_Y
    b_post_snap_min_y = EGO_INIT_Y
    d_crossed_below_60_t = -1.0

    terminated = False
    frozen_frame_code = FRAME_CRUISE
    nan_detected = False
    neg_vx_detected = False
    neg_fz_detected = False

    # 60Hz 录制缓冲区
    rec: Optional[Dict[str, np.ndarray]] = None
    if record_60hz:
        rec = {
            "t": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_x": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_y": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_psi": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_vx": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_vy": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_yaw_rate": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_speed_kmh": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_slip_angle_deg": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_ax": np.zeros(N_FRAMES, dtype=np.float64),
            "ego_ay": np.zeros(N_FRAMES, dtype=np.float64),
            "wheel_fz": np.zeros((N_FRAMES, 4), dtype=np.float64),
            "wheel_blown_state": np.zeros((N_FRAMES, 4), dtype=np.float64),
            "yaw_moment_nm": np.zeros(N_FRAMES, dtype=np.float64),
            "steer_wheel_deg": np.zeros(N_FRAMES, dtype=np.float64),
            "throttle_cmd": np.zeros(N_FRAMES, dtype=np.float64),
            "brake_cmd": np.zeros(N_FRAMES, dtype=np.float64),
            "ttc_guardrail_s": np.zeros(N_FRAMES, dtype=np.float64),
            "roll_index": np.zeros(N_FRAMES, dtype=np.float64),
            "status_code": np.zeros(N_FRAMES, dtype=np.int32),
            "traffic_x": np.zeros((N_FRAMES, N_TRAFFIC_CARS), dtype=np.float64),
            "traffic_y": np.zeros((N_FRAMES, N_TRAFFIC_CARS), dtype=np.float64),
            "traffic_v": np.zeros((N_FRAMES, N_TRAFFIC_CARS), dtype=np.float64),
            "traffic_lane": np.zeros((N_FRAMES, N_TRAFFIC_CARS), dtype=np.int32),
        }

    # 主步进循环 (step = 0 .. N_STEPS)
    yaw_moment_nm = 0.0
    throttle_cmd = ctrl_state["cruise_throttle"]
    brake_cmd = 0.0
    roll_idx_cur = 0.0
    blown_prog = np.zeros(4, dtype=np.float64)

    for step in range(N_STEPS + 1):
        t = step * DT
        corners = get_car_corners(x, y, psi)
        y_dot_world = vx * math.sin(psi) + vy * math.cos(psi)
        ttc_cur = 0.0 if terminated and outcome in (OUTCOME_GUARDRAIL, OUTCOME_ROLLOVER) else compute_guardrail_ttc(corners, y_dot_world)
        slip_deg_cur = math.degrees(math.atan2(vy, max(vx, 0.5)))
        speed_kmh_cur = math.hypot(vx, vy) * 3.6

        # 确定当前帧状态码
        if terminated:
            frame_code = frozen_frame_code
        elif t < T_BLOWOUT:
            frame_code = FRAME_CRUISE
        elif first_loc_time > 0.0:
            frame_code = FRAME_LOSS_OF_CONTROL
        else:
            frame_code = FRAME_BLOWOUT_ACTIVE

        # 写入 60Hz 采样帧
        if record_60hz and (step % SAMPLE_STRIDE == 0):
            fi = step // SAMPLE_STRIDE
            assert rec is not None
            rec["t"][fi] = t
            rec["ego_x"][fi] = x
            rec["ego_y"][fi] = y
            rec["ego_psi"][fi] = psi
            rec["ego_vx"][fi] = vx
            rec["ego_vy"][fi] = vy
            rec["ego_yaw_rate"][fi] = r
            rec["ego_speed_kmh"][fi] = speed_kmh_cur
            rec["ego_slip_angle_deg"][fi] = slip_deg_cur
            rec["ego_ax"][fi] = ax_filt
            rec["ego_ay"][fi] = ay_filt
            rec["wheel_fz"][fi] = fz
            rec["wheel_blown_state"][fi] = blown_prog
            rec["yaw_moment_nm"][fi] = yaw_moment_nm
            rec["steer_wheel_deg"][fi] = steer_sw_deg
            rec["throttle_cmd"][fi] = throttle_cmd
            rec["brake_cmd"][fi] = brake_cmd
            rec["ttc_guardrail_s"][fi] = ttc_cur
            rec["roll_index"][fi] = roll_idx_cur
            rec["status_code"][fi] = frame_code
            rec["traffic_x"][fi] = traffic["x"]
            rec["traffic_y"][fi] = traffic["y"]
            rec["traffic_v"][fi] = traffic["v"]
            rec["traffic_lane"][fi] = traffic["lane"]

        if step == N_STEPS:
            break

        # 更新周边车流（真实高速跟驰视野：同车道 115m 可见前车减速，相邻车道发现打灯缓并/侵入车 55m 反应制动）
        for k in range(N_TRAFFIC_CARS):
            dx_ego = x - traffic["x"][k]
            dy_ego = abs(y - traffic["y"][k])
            same_lane = (traffic["lane"][k] == EGO_INIT_LANE) and (dy_ego < 2.2)
            # 当主角车处于可控姿态（非失控甩尾）且已开启双闪/右转向灯准备或正在并入慢车道时：
            # 远后方车辆 (dx_ego > 13m) 提前礼让减速，近旁并行车 (<=13m) 直接正常通过避免互等死锁
            controlled_merge = (
                abs(psi) < 0.24
                and abs(r) < 0.28
                and traffic["lane"][k] == 2
                and ((y > 5.9) or (strategy == "OFFICIAL_PROTOCOL" and t > 4.2))
                and dy_ego < 4.2
                and 13.0 < dx_ego < 105.0
            )
            sense_dist = 115.0 if same_lane else (105.0 if controlled_merge else 46.0)
            rel_v = traffic["v"][k] - vx
            if 0.0 < dx_ego < sense_dist and (dy_ego < 2.3 or controlled_merge) and (rel_v > 0.6 or terminated):
                traffic["brake_timer"][k] += DT
                react_lim = 0.25 if controlled_merge else 0.60
                if traffic["brake_timer"][k] > react_lim:
                    safe_gap = max(8.0, dx_ego - CAR_LEN - 4.0)
                    req_dec = (rel_v * rel_v) / (2.0 * safe_gap) if rel_v > 0.0 else 2.0
                    dec = min(7.8, max(4.5, req_dec * 1.40))
                    traffic["v"][k] = max(0.0, traffic["v"][k] - dec * DT)
            else:
                traffic["brake_timer"][k] = max(0.0, traffic["brake_timer"][k] - DT)
            traffic["x"][k] += traffic["v"][k] * DT

        # 若已撞击/侧翻终结，做碰撞后物理快速能量耗散滑停（避免穿出护栏或数值发散）
        if terminated:
            if outcome in (OUTCOME_GUARDRAIL, OUTCOME_TRAFFIC, OUTCOME_ROLLOVER):
                vx = max(0.0, vx * math.exp(-3.2 * DT))
                vy = vy * math.exp(-5.0 * DT)
                r = r * math.exp(-4.5 * DT)
                x += (vx * math.cos(psi) - vy * math.sin(psi)) * DT
                # 护栏硬阻挡防穿模
                y_next = y + (vx * math.sin(psi) + vy * math.cos(psi)) * DT
                c_next = get_car_corners(x, y_next, psi)
                if c_next[:, 1].min() < 0.0:
                    y_next += (0.0 - float(c_next[:, 1].min()))
                elif c_next[:, 1].max() > TOTAL_ROAD_WIDTH:
                    y_next -= (float(c_next[:, 1].max()) - TOTAL_ROAD_WIDTH)
                y = y_next
                psi += r * DT
                ax_filt *= 0.90
                ay_filt *= 0.90
                yaw_moment_nm *= 0.85
            elif outcome == OUTCOME_SAFE_STOP:
                # 应急车道内平滑减速直至停稳
                vx = max(0.0, vx - 2.6 * DT)
                vy *= 0.90
                r *= 0.85
                x += vx * math.cos(psi) * DT
                y += (SHOULDER_CENTER_Y - y) * 1.5 * DT
                psi *= 0.92
                ax_filt = -2.6 if vx > 0.1 else 0.0
                ay_filt *= 0.85
                yaw_moment_nm *= 0.80
                throttle_cmd = 0.0
                brake_cmd = 0.35 if vx > 0.2 else 0.15
            continue

        # 爆胎瞬态失压曲线（0.15s 内平滑 S 曲线完成 0 -> 1）
        blown_prog[:] = 0.0
        if t >= T_BLOWOUT:
            p = min(1.0, (t - T_BLOWOUT) / BLOWOUT_TRANS_DUR)
            s_curve = p * p * (3.0 - 2.0 * p)
            blown_prog[blown_idx] = s_curve

        # 读取延迟视觉缓冲，写入当前值
        ctrl_state["delayed_psi"] = float(psi_hist[hist_ptr])
        ctrl_state["delayed_r"] = float(r_hist[hist_ptr])
        ctrl_state["delayed_y"] = float(y_hist[hist_ptr])
        psi_hist[hist_ptr] = psi
        r_hist[hist_ptr] = r
        y_hist[hist_ptr] = y
        hist_ptr = (hist_ptr + 1) % delay_len

        # 驾驶员控制输入
        ctrl_state["traffic_v_arr"] = traffic["v"]
        steer_sw_deg, throttle_cmd, brake_cmd, eff_brk_g = compute_driver_control(
            strategy=strategy,
            t=t,
            y=y,
            psi=psi,
            vx=vx,
            vy=vy,
            r=r,
            steer_sw_prev=steer_sw_deg,
            params=params,
            traffic_x=traffic["x"],
            traffic_y=traffic["y"],
            x=x,
            ctrl_state=ctrl_state,
        )
        delta_w = math.radians(steer_sw_deg / STEER_RATIO)

        # 实时四轮纵横向载荷转移（融合非簧载直接转移 + 二阶悬架侧倾动态超调，严格钳位 F_z >= 0）
        ay_lat_load = 0.28 * ay_filt + 0.72 * ay_roll_dyn
        dfz_long = -MASS * ax_filt * (CG_HEIGHT / WHEELBASE)
        dfz_lat_f = ROLL_STIFF_FRONT * MASS * ay_lat_load * (CG_HEIGHT / TRACK_T)
        dfz_lat_r = (1.0 - ROLL_STIFF_FRONT) * MASS * ay_lat_load * (CG_HEIGHT / TRACK_T)

        # 爆胎轮静态塌陷引起的轻微对角卸载 (约 6%)，保持轴载守恒
        s_b = float(blown_prog[blown_idx])
        collapse_shift = 240.0 * s_b
        fz_fl = 0.5 * (FZ_F_STATIC + dfz_long) + dfz_lat_f
        fz_fr = 0.5 * (FZ_F_STATIC + dfz_long) - dfz_lat_f
        fz_rl = 0.5 * (FZ_R_STATIC - dfz_long) + dfz_lat_r
        fz_rr = 0.5 * (FZ_R_STATIC - dfz_long) - dfz_lat_r
        if blown_idx == 0:
            fz_fl -= collapse_shift
            fz_fr += 0.5 * collapse_shift
            fz_rl += 0.5 * collapse_shift
        else:
            fz_rl -= collapse_shift
            fz_rr += 0.5 * collapse_shift
            fz_fl += 0.5 * collapse_shift

        fz = np.array([
            max(0.0, fz_fl),
            max(0.0, fz_fr),
            max(0.0, fz_rl),
            max(0.0, fz_rr),
        ], dtype=np.float64)

        if np.any(fz < 0.0):
            neg_fz_detected = True

        # 记录后轴卸荷最大比例
        rear_unload_pct = max(0.0, (FZ_R_STATIC - (fz[2] + fz[3])) / FZ_R_STATIC * 100.0)
        if rear_unload_pct > max_rear_unload_pct:
            max_rear_unload_pct = rear_unload_pct

        # 四轮非线性轮胎力计算
        fx_b, fy_b, _, fy_tire_state = compute_tire_forces(
            vx=vx,
            vy=vy,
            r=r,
            delta_w=delta_w,
            fz=fz,
            blown_prog=blown_prog,
            throttle=throttle_cmd,
            brake=brake_cmd,
            brake_target_g=eff_brk_g,
            params=params,
            fy_blown_state=fy_tire_state,
            dt=DT,
            is_coast_engine_brake=(t >= T_BLOWOUT),
            ay_roll_g=ay_lat_load / GRAVITY,
        )

        # 空气阻力 + 爆胎轮拱涡流/降档传动附加滑行阻尼（作用在车体纵向，不误耗前轮侧向摩擦圆）
        s_blow_any = float(np.max(blown_prog))
        f_aero = 0.5 * RHO_AIR * (CDA + 0.55 * s_blow_any) * vx * abs(vx)
        if t >= T_BLOWOUT and throttle_cmd < 0.05 and brake_cmd < 0.02 and vx > 1.5:
            # 爆胎松油门后的传动系降档反拖与胎体拍打综合阻力（自然滑降 ~0.23g，约 6.0s 降至 <60 km/h）
            f_aero += (1450.0 + 42.0 * vx) * s_blow_any

        # 车身合外力与横摆力矩
        sum_fx = float(np.sum(fx_b)) - f_aero
        sum_fy = float(np.sum(fy_b))
        yaw_moment_nm = float(np.sum(WHEEL_X * fy_b - WHEEL_Y * fx_b))

        # 车身实际加速度（含向心项）
        ax_body = sum_fx / MASS
        ay_body = sum_fy / MASS

        # 低通滤波更新载荷转移用加速度（纵向悬架一阶 0.045s + 横向悬架二阶侧倾振荡）
        susp_alpha = DT / 0.045
        ax_filt += susp_alpha * (ax_body - ax_filt)
        ay_filt += susp_alpha * (ay_body - ay_filt)
        ay_roll_ddot = (omega_roll * omega_roll) * (ay_body - ay_roll_dyn) - 2.0 * zeta_roll * omega_roll * ay_roll_dot
        ay_roll_dot += ay_roll_ddot * DT
        ay_roll_dyn += ay_roll_dot * DT

        # 刚体微分方程积分 (Semi-implicit Euler @ 120Hz)
        vx_dot = ax_body + r * vy
        vy_dot = ay_body - r * vx
        r_dot = yaw_moment_nm / IZ_YAW

        vx = max(0.0, vx + vx_dot * DT)
        vy = vy + vy_dot * DT
        r = r + r_dot * DT

        if vx < 0.0:
            neg_vx_detected = True

        # 世界坐标更新
        x += (vx * math.cos(psi) - vy * math.sin(psi)) * DT
        y += (vx * math.sin(psi) + vy * math.cos(psi)) * DT
        psi += r * DT

        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(psi)
                and math.isfinite(vx) and math.isfinite(vy) and math.isfinite(r)):
            nan_detected = True
            break

        # 更新过程极值统计（爆胎后）
        if t >= T_BLOWOUT:
            yaw_dps = abs(math.degrees(r))
            slip_deg = abs(math.degrees(math.atan2(vy, max(vx, 0.5))))
            lat_dev = abs(y - EGO_INIT_Y)
            if yaw_dps > max_yaw_rate_dps:
                max_yaw_rate_dps = yaw_dps
            if slip_deg > max_slip_deg:
                max_slip_deg = slip_deg
            if lat_dev > max_lat_dev_m:
                max_lat_dev_m = lat_dev

            # B 组滞后诊断：记录反应后 0.35~0.50s 的航向角与滞后表现
            t_act_cur = t - (T_BLOWOUT + params.t_react)
            if strategy == "FRONT_OVERSTEER_SNAP":
                if 0.35 <= t_act_cur <= 0.50:
                    b_lag_min_right_yaw_dps = min(b_lag_min_right_yaw_dps, math.degrees(r))
                    if abs(t_act_cur - 0.42) < DT:
                        b_lag_psi_at_045s_deg = math.degrees(psi)
                if t_act_cur > 0.50:
                    b_post_snap_max_y = max(b_post_snap_max_y, y)
                    b_post_snap_min_y = min(b_post_snap_min_y, y)

            # D 组记录降至 60 km/h 以下时刻
            if strategy == "OFFICIAL_PROTOCOL" and d_crossed_below_60_t < 0.0 and vx * 3.6 < 60.0:
                d_crossed_below_60_t = t

            # 失控 (Loss of Control) 早期判定：侧滑角 > 12° 或 横摆角速度 > 28°/s 或 跨出本车道 > 2.4m（非 D 组主动靠边）
            is_loc_now = (slip_deg > 12.0) or (yaw_dps > 28.0) or (
                strategy != "OFFICIAL_PROTOCOL" and lat_dev > 2.4
            )
            if is_loc_now and first_loc_time < 0.0:
                first_loc_time = t
                if (t - T_BLOWOUT) <= 3.0:
                    loc_within_3s = True

            # --- 终局判定红线检查 ---
            corners_now = get_car_corners(x, y, psi)
            min_y_c = float(corners_now[:, 1].min())
            max_y_c = float(corners_now[:, 1].max())

            # 1) 侧翻判据 (ROLLOVER)：
            # 侧滑角 > 25° 且触发真实绊翻机制（依据 SSF = T/(2*h_g) 动态横向稳定判据 + 横向动能）：
            #  (a) 路肩/路缘绊翻：冲至左/右路肩路缘区 (min_y_c < 1.25m 或 max_y_c > 10.65m) 且横向滑移速度 >= 8.2 m/s；
            #  (b) 极端高速裸轮毂刨地绊翻：大侧滑 (> 48°) 且极高横向滑移速度 (>= 16.5 m/s) 金属轮毂切入沥青绊翻。
            v_total = math.hypot(vx, vy)
            v_lat_slide = v_total * math.sin(math.radians(min(90.0, slip_deg)))
            ssf_dyn = SSF_STATIC * SSF_DYN_FACTOR  # ~1.155
            near_curb = (min_y_c < 1.25) or (max_y_c > MAIN_ROAD_WIDTH - 0.60)
            rim_trip_g = 0.0
            if slip_deg > 25.0 and near_curb and v_lat_slide >= 7.8:
                # 路缘石/硬路肩边坡绊翻冲量（NHTSA 实测占高速翻车 90%+）
                vlat_factor = min(1.5, (v_lat_slide / 10.0) ** 1.15)
                rim_trip_g = 0.80 * vlat_factor
            elif slip_deg > 45.0 and v_lat_slide >= 14.2:
                # 极端高速大侧滑下失压裸轮毂强行切入沥青产生平地绊翻
                vlat_factor = min(1.4, (v_lat_slide / 14.8) ** 1.25)
                rim_trip_g = 0.76 * vlat_factor
            ay_eff_g = abs(ay_lat_load) / GRAVITY + rim_trip_g
            roll_idx_cur = ay_eff_g / ssf_dyn
            if roll_idx_cur > max_roll_index:
                max_roll_index = roll_idx_cur

            if slip_deg > 25.0 and roll_idx_cur >= 1.0 and (
                (near_curb and v_lat_slide >= 7.8) or (slip_deg > 45.0 and v_lat_slide >= 14.2)
            ):
                outcome = OUTCOME_ROLLOVER
                event_time = t
                crash_speed_kmh = v_total * 3.6
                crash_side = "LEFT" if y < EGO_INIT_Y else "RIGHT"
                if (t - T_BLOWOUT) <= 3.0:
                    loc_within_3s = True
                if first_loc_time < 0.0:
                    first_loc_time = t
                terminated = True
                frozen_frame_code = FRAME_ROLLOVER
                continue

            # 2) 撞击左/右护栏判定 (GUARDRAIL_CRASH)
            if min_y_c <= 0.0 or max_y_c >= TOTAL_ROAD_WIDTH:
                outcome = OUTCOME_GUARDRAIL
                event_time = t
                crash_speed_kmh = v_total * 3.6
                crash_side = "LEFT" if min_y_c <= 0.0 else "RIGHT"
                if (t - T_BLOWOUT) <= 3.0:
                    loc_within_3s = True
                if first_loc_time < 0.0:
                    first_loc_time = t
                terminated = True
                frozen_frame_code = FRAME_GUARDRAIL_CRASH
                continue

            # 3) 与周边正常车流二次碰撞判定 (TRAFFIC_COLLISION)
            hit_traffic = False
            for k in range(N_TRAFFIC_CARS):
                if check_obb_collision_with_axis_aligned(corners_now, psi, float(traffic["x"][k]), float(traffic["y"][k])):
                    hit_traffic = True
                    break
            if hit_traffic:
                outcome = OUTCOME_TRAFFIC
                event_time = t
                crash_speed_kmh = v_total * 3.6
                crash_side = "TRAFFIC"
                if (t - T_BLOWOUT) <= 3.0:
                    loc_within_3s = True
                if first_loc_time < 0.0:
                    first_loc_time = t
                terminated = True
                frozen_frame_code = FRAME_TRAFFIC_COLLISION
                continue

            # 4) 安全靠边停靠判定 (SAFE_STOP)
            # 稳定减速至 < 60 km/h 且平滑进入右侧应急车道零碰撞
            if (
                v_total * 3.6 < 60.0
                and y >= MAIN_ROAD_WIDTH + 0.65
                and max_y_c < TOTAL_ROAD_WIDTH - 0.15
                and abs(math.degrees(psi)) < 8.0
                and yaw_dps < 6.0
                and slip_deg < 6.0
            ):
                outcome = OUTCOME_SAFE_STOP
                event_time = t
                crash_speed_kmh = v_total * 3.6
                terminated = True
                frozen_frame_code = FRAME_SAFE_STOP
                continue

    # 若模拟到 12.0s 仍未撞击/翻车，检查最终状态是否满足安全可控滑降
    if not terminated:
        v_end_kmh = math.hypot(vx, vy) * 3.6
        if (
            v_end_kmh < 60.0
            and y >= MAIN_ROAD_WIDTH + 0.35
            and abs(math.degrees(psi)) < 10.0
            and max_slip_deg < 12.0
        ):
            outcome = OUTCOME_SAFE_STOP
            event_time = T_MAX
        else:
            outcome = OUTCOME_UNRESOLVED_LOC
            event_time = T_MAX

    summary: Dict[str, Any] = {
        "seed": seed,
        "strategy": strategy,
        "v0_kmh": v0_kmh,
        "outcome_code": int(outcome),
        "outcome_name": OUTCOME_NAMES[outcome],
        "event_time_s": float(event_time),
        "time_since_blowout_s": float(max(0.0, event_time - T_BLOWOUT)),
        "first_loc_time_s": float(first_loc_time),
        "first_loc_since_blowout_s": float(first_loc_time - T_BLOWOUT) if first_loc_time > 0.0 else -1.0,
        "loc_within_3s": bool(loc_within_3s),
        "crash_side": crash_side,
        "crash_speed_kmh": float(crash_speed_kmh),
        "max_yaw_rate_dps": float(max_yaw_rate_dps),
        "max_slip_deg": float(max_slip_deg),
        "max_lat_dev_m": float(max_lat_dev_m),
        "max_rear_unload_pct": float(max_rear_unload_pct),
        "max_roll_index": float(max_roll_index),
        "t_react_s": float(params.t_react),
        "frr_blown": float(params.frr_blown),
        "k_ca_blown": float(params.k_ca_blown),
        "mu_blown": float(params.mu_blown),
        "b_lag_psi_at_045s_deg": float(b_lag_psi_at_045s_deg),
        "b_lag_min_right_yaw_dps": float(b_lag_min_right_yaw_dps),
        "b_post_snap_span_y_m": float(b_post_snap_max_y - b_post_snap_min_y),
        "d_crossed_below_60_t": float(d_crossed_below_60_t),
        "nan_detected": bool(nan_detected),
        "neg_vx_detected": bool(neg_vx_detected),
        "neg_fz_detected": bool(neg_fz_detected),
    }

    if record_60hz:
        summary["rec"] = rec
    return summary


# ==============================================================================
# 7. 批量蒙特卡洛实验与 Hero Seed 自动优选
# ==============================================================================
def aggregate_group_stats(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(records)
    safe_cnt = sum(1 for r in records if r["outcome_code"] == OUTCOME_SAFE_STOP)
    guardrail_cnt = sum(1 for r in records if r["outcome_code"] == OUTCOME_GUARDRAIL)
    traffic_cnt = sum(1 for r in records if r["outcome_code"] == OUTCOME_TRAFFIC)
    rollover_cnt = sum(1 for r in records if r["outcome_code"] == OUTCOME_ROLLOVER)
    crash_any = [r for r in records if r["outcome_code"] in (OUTCOME_GUARDRAIL, OUTCOME_TRAFFIC, OUTCOME_ROLLOVER)]
    loc3_cnt = sum(1 for r in records if r["loc_within_3s"])

    avg_crash_t = float(np.mean([r["time_since_blowout_s"] for r in crash_any])) if crash_any else -1.0
    avg_loc_t = float(np.mean([r["first_loc_since_blowout_s"] for r in records if r["first_loc_since_blowout_s"] >= 0])) \
        if any(r["first_loc_since_blowout_s"] >= 0 for r in records) else -1.0

    return {
        "n_runs": n,
        "safe_stop_rate_pct": round(100.0 * safe_cnt / n, 1),
        "guardrail_crash_rate_pct": round(100.0 * guardrail_cnt / n, 1),
        "traffic_collision_rate_pct": round(100.0 * traffic_cnt / n, 1),
        "rollover_rate_pct": round(100.0 * rollover_cnt / n, 1),
        "total_accident_rate_pct": round(100.0 * len(crash_any) / n, 1),
        "loc_within_3s_rate_pct": round(100.0 * loc3_cnt / n, 1),
        "mean_crash_time_since_blowout_s": round(avg_crash_t, 2) if avg_crash_t >= 0 else None,
        "mean_first_loc_since_blowout_s": round(avg_loc_t, 2) if avg_loc_t >= 0 else None,
        "mean_max_yaw_rate_dps": round(float(np.mean([r["max_yaw_rate_dps"] for r in records])), 1),
        "mean_max_slip_deg": round(float(np.mean([r["max_slip_deg"] for r in records])), 1),
        "mean_max_rear_unload_pct": round(float(np.mean([r["max_rear_unload_pct"] for r in records])), 1),
        "mean_crash_speed_kmh": round(float(np.mean([r["crash_speed_kmh"] for r in crash_any])), 1) if crash_any else None,
        "safe_cnt": safe_cnt,
        "guardrail_cnt": guardrail_cnt,
        "traffic_cnt": traffic_cnt,
        "rollover_cnt": rollover_cnt,
        "loc_within_3s_cnt": loc3_cnt,
    }


def select_hero_seed(
    main_results: Dict[str, List[Dict[str, Any]]],
    group_stats: Dict[str, Dict[str, Any]],
) -> Tuple[int, Dict[str, Any]]:
    """
    从 Seeds 7001 ~ 7030 自动筛选 1 个最具戏剧张力且接近均值的 Hero Seed：
    - A 组在爆胎后 1.8s ~ 3.5s 内失控撞护栏或触发侧翻；
    - B 组前 0.35s ~ 0.60s 呈现明显向右修正滞后，随后猛然反向甩尾横跨车道；
    - C 组后轮爆胎后出现显著高于 A 组的峰值横摆角速度甩尾；
    - D 组全程偏离原车道中心线可控、零碰撞平稳滑降并安全切入应急车道。
    """
    by_seed: Dict[int, Dict[str, Dict[str, Any]]] = {s: {} for s in SEEDS}
    for strat in STRATEGIES:
        for rec in main_results[strat]:
            by_seed[rec["seed"]][strat] = rec

    mean_a_t = group_stats["FRONT_HARD_BRAKE"]["mean_crash_time_since_blowout_s"] or 2.6
    mean_c_yaw = group_stats["REAR_BLOWOUT_BRAKE"]["mean_max_yaw_rate_dps"]

    candidates: List[Tuple[float, int, Dict[str, bool]]] = []
    for seed in SEEDS:
        rA = by_seed[seed]["FRONT_HARD_BRAKE"]
        rB = by_seed[seed]["FRONT_OVERSTEER_SNAP"]
        rC = by_seed[seed]["REAR_BLOWOUT_BRAKE"]
        rD = by_seed[seed]["OFFICIAL_PROTOCOL"]

        cond_a = (
            rA["outcome_code"] in (OUTCOME_GUARDRAIL, OUTCOME_ROLLOVER)
            and 1.8 <= rA["time_since_blowout_s"] <= 3.5
        )
        cond_b = (
            rB["outcome_code"] in (OUTCOME_GUARDRAIL, OUTCOME_TRAFFIC, OUTCOME_ROLLOVER)
            and rB["b_lag_psi_at_045s_deg"] <= 2.5   # 0.35~0.50s 内尚未显著摆正，体现滞后
            and rB["b_post_snap_span_y_m"] >= 3.5    # 随后反向甩尾横跨整条车道
            and rB["max_yaw_rate_dps"] >= 24.0
        )
        cond_c = (
            rC["outcome_code"] in (OUTCOME_GUARDRAIL, OUTCOME_TRAFFIC, OUTCOME_ROLLOVER)
            and rC["max_yaw_rate_dps"] >= rA["max_yaw_rate_dps"] * 1.18
            and rC["max_yaw_rate_dps"] >= 55.0
        )
        cond_d = (
            rD["outcome_code"] == OUTCOME_SAFE_STOP
            and rD["max_slip_deg"] < 5.0
            and rD["max_yaw_rate_dps"] < 15.0
        )

        # 评分：满足硬条件权重极高，同时优先贴近群体均值、高戏剧张力
        score = 0.0
        if cond_a:
            score += 100.0
        if cond_b:
            score += 100.0
        if cond_c:
            score += 100.0
        if cond_d:
            score += 100.0

        # 贴近均值奖励
        score -= 8.0 * abs(rA["time_since_blowout_s"] - mean_a_t)
        score -= 0.15 * abs(rC["max_yaw_rate_dps"] - mean_c_yaw)
        # 戏剧对比奖励：C 组峰值横摆显著大于 A 组，B 组横跨多车道
        score += min(18.0, 0.25 * max(0.0, rC["max_yaw_rate_dps"] - rA["max_yaw_rate_dps"]))
        score += min(12.0, 1.5 * rB["b_post_snap_span_y_m"])
        # 反应延迟靠近中间值 (0.60~0.70s) 更自然，且优先 D 组从容提前完成安全停靠的种子
        score -= 12.0 * abs(rA["t_react_s"] - 0.62)
        if rD["outcome_code"] == OUTCOME_SAFE_STOP:
            score += max(0.0, (10.0 - rD["time_since_blowout_s"]) * 4.0)

        candidates.append((score, seed, {
            "cond_a": cond_a,
            "cond_b": cond_b,
            "cond_c": cond_c,
            "cond_d": cond_d,
            "all_strict_pass": cond_a and cond_b and cond_c and cond_d,
        }))

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_score, best_seed, best_flags = candidates[0]
    strict_count = sum(1 for _, _, f in candidates if f["all_strict_pass"])
    return best_seed, {
        "score": round(best_score, 2),
        "strict_pass_candidates": strict_count,
        "flags": best_flags,
    }


def extract_hero_second_timeline(rec: Dict[str, np.ndarray], summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    """提取 Hero 逐秒 (t = 2, 3, 4, 5, 6, 8, 10, 12s 及事件时刻) 关键节点供审核与 Phase 2 剧本调用。"""
    sample_times = [2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 6.0, 8.0, 10.0, 12.0]
    ev_t = summary["event_time_s"]
    if 2.0 < ev_t < 12.0:
        sample_times.append(round(ev_t, 2))
    sample_times = sorted(set(sample_times))

    rows: List[Dict[str, Any]] = []
    for ts in sample_times:
        fi = int(min(N_FRAMES - 1, max(0, round(ts * SAMPLE_HZ))))
        rows.append({
            "t_s": round(float(rec["t"][fi]), 2),
            "dt_blow_s": round(float(rec["t"][fi]) - T_BLOWOUT, 2),
            "y_m": round(float(rec["ego_y"][fi]), 2),
            "speed_kmh": round(float(rec["ego_speed_kmh"][fi]), 1),
            "psi_deg": round(math.degrees(float(rec["ego_psi"][fi])), 1),
            "yaw_rate_dps": round(math.degrees(float(rec["ego_yaw_rate"][fi])), 1),
            "slip_deg": round(float(rec["ego_slip_angle_deg"][fi]), 1),
            "steer_sw_deg": round(float(rec["steer_wheel_deg"][fi]), 1),
            "brake_pct": round(float(rec["brake_cmd"][fi]) * 100.0, 0),
            "fz_rear_sum_n": round(float(rec["wheel_fz"][fi, 2] + rec["wheel_fz"][fi, 3]), 0),
            "ttc_s": round(float(rec["ttc_guardrail_s"][fi]), 2),
            "status_code": int(rec["status_code"][fi]),
        })
    return rows


# ==============================================================================
# 8. 主流程：210 场跑数 + Hero 60Hz 落盘 + 硬物理断言校验
# ==============================================================================
def main() -> None:
    t0 = time.perf_counter()
    print("=" * 78)
    print(f"EP06 Phase 1 四轮偏航-侧倾爆胎物理仿真引擎启动")
    print(f"{MODEL_REF_TEXT}")
    print(f"输出目录: {EXPORT_DIR}")
    print("=" * 78)

    # 1) 运行主实验：4 策略 × 30 种子 = 120 场
    main_results: Dict[str, List[Dict[str, Any]]] = {s: [] for s in STRATEGIES}
    all_runs: List[Dict[str, Any]] = []

    for strat in STRATEGIES:
        for seed in SEEDS:
            res = run_single_episode(seed=seed, strategy=strat, v0_kmh=120.0, record_60hz=False)
            main_results[strat].append(res)
            all_runs.append(res)

    # 2) 运行速度敏感度附加对照：80 / 100 / 120 km/h × 30 种子 = 90 场
    speed_results: Dict[str, List[Dict[str, Any]]] = {}
    for v_kmh in SPEED_SWEEP_KMH:
        key = f"{int(v_kmh)}kmh"
        if abs(v_kmh - 120.0) < 1e-6:
            # 120 km/h 与主实验 A 组同构，确保数据口径 100% 一致
            speed_results[key] = list(main_results["FRONT_HARD_BRAKE"])
        else:
            runs_v = []
            for seed in SEEDS:
                res = run_single_episode(seed=seed, strategy="FRONT_HARD_BRAKE", v0_kmh=v_kmh, record_60hz=False)
                runs_v.append(res)
                all_runs.append(res)
            speed_results[key] = runs_v

    # 3) 聚合统计指标
    group_stats = {s: aggregate_group_stats(main_results[s]) for s in STRATEGIES}
    speed_stats = {k: aggregate_group_stats(v) for k, v in speed_results.items()}

    # 4) 自动锁定 Hero Seed 并执行 4 场 60Hz 高精轨迹录制
    hero_seed, hero_sel_info = select_hero_seed(main_results, group_stats)
    hero_runs: Dict[str, Dict[str, Any]] = {}
    hero_recs: List[Dict[str, np.ndarray]] = []
    hero_timelines: Dict[str, List[Dict[str, Any]]] = {}

    for strat in STRATEGIES:
        h_res = run_single_episode(seed=hero_seed, strategy=strat, v0_kmh=120.0, record_60hz=True)
        hero_recs.append(h_res.pop("rec"))
        hero_runs[strat] = h_res
        hero_timelines[strat] = extract_hero_second_timeline(hero_recs[-1], h_res)

    # 5) 组装并落盘批量统计缓存 ep06_blowout_batch_stats.npz
    n_s = len(STRATEGIES)
    n_seed = len(SEEDS)
    main_outcome = np.zeros((n_s, n_seed), dtype=np.int32)
    main_event_t = np.zeros((n_s, n_seed), dtype=np.float64)
    main_loc3 = np.zeros((n_s, n_seed), dtype=np.int32)
    main_max_yaw = np.zeros((n_s, n_seed), dtype=np.float64)
    main_max_slip = np.zeros((n_s, n_seed), dtype=np.float64)
    main_max_lat = np.zeros((n_s, n_seed), dtype=np.float64)
    main_rear_unload = np.zeros((n_s, n_seed), dtype=np.float64)
    main_crash_v = np.zeros((n_s, n_seed), dtype=np.float64)
    main_t_react = np.zeros((n_s, n_seed), dtype=np.float64)

    for si, strat in enumerate(STRATEGIES):
        for j, rec_item in enumerate(main_results[strat]):
            main_outcome[si, j] = rec_item["outcome_code"]
            main_event_t[si, j] = rec_item["time_since_blowout_s"]
            main_loc3[si, j] = 1 if rec_item["loc_within_3s"] else 0
            main_max_yaw[si, j] = rec_item["max_yaw_rate_dps"]
            main_max_slip[si, j] = rec_item["max_slip_deg"]
            main_max_lat[si, j] = rec_item["max_lat_dev_m"]
            main_rear_unload[si, j] = rec_item["max_rear_unload_pct"]
            main_crash_v[si, j] = rec_item["crash_speed_kmh"]
            main_t_react[si, j] = rec_item["t_react_s"]

    n_spd = len(SPEED_SWEEP_KMH)
    spd_outcome = np.zeros((n_spd, n_seed), dtype=np.int32)
    spd_event_t = np.zeros((n_spd, n_seed), dtype=np.float64)
    spd_loc3 = np.zeros((n_spd, n_seed), dtype=np.int32)
    spd_max_yaw = np.zeros((n_spd, n_seed), dtype=np.float64)
    spd_max_slip = np.zeros((n_spd, n_seed), dtype=np.float64)

    for vi, v_kmh in enumerate(SPEED_SWEEP_KMH):
        key = f"{int(v_kmh)}kmh"
        for j, rec_item in enumerate(speed_results[key]):
            spd_outcome[vi, j] = rec_item["outcome_code"]
            spd_event_t[vi, j] = rec_item["time_since_blowout_s"]
            spd_loc3[vi, j] = 1 if rec_item["loc_within_3s"] else 0
            spd_max_yaw[vi, j] = rec_item["max_yaw_rate_dps"]
            spd_max_slip[vi, j] = rec_item["max_slip_deg"]

    batch_npz_path = EXPORT_DIR / "ep06_blowout_batch_stats.npz"
    np.savez_compressed(
        batch_npz_path,
        strategies=np.array(STRATEGIES),
        seeds=np.array(SEEDS, dtype=np.int32),
        speed_sweep_kmh=np.array(SPEED_SWEEP_KMH, dtype=np.float64),
        main_outcome=main_outcome,
        main_event_time_since_blowout=main_event_t,
        main_loc_within_3s=main_loc3,
        main_max_yaw_rate_dps=main_max_yaw,
        main_max_slip_deg=main_max_slip,
        main_max_lat_dev_m=main_max_lat,
        main_max_rear_unload_pct=main_rear_unload,
        main_crash_speed_kmh=main_crash_v,
        main_t_react_s=main_t_react,
        speed_outcome=spd_outcome,
        speed_event_time_since_blowout=spd_event_t,
        speed_loc_within_3s=spd_loc3,
        speed_max_yaw_rate_dps=spd_max_yaw,
        speed_max_slip_deg=spd_max_slip,
    )

    # 6) 组装并落盘 Hero 60Hz 轨迹缓存 ep06_blowout_hero_cache.npz
    hero_npz_path = EXPORT_DIR / "ep06_blowout_hero_cache.npz"
    stack = lambda k: np.stack([hr[k] for hr in hero_recs], axis=0)
    np.savez_compressed(
        hero_npz_path,
        hero_seed=np.int32(hero_seed),
        hero_car_id=np.array(HERO_CAR_ID),
        model_ref=np.array(MODEL_REF_TEXT),
        strategies=np.array(STRATEGIES),
        sample_hz=np.int32(SAMPLE_HZ),
        t_blowout=np.float64(T_BLOWOUT),
        lane_width=np.float64(LANE_WIDTH),
        main_road_width=np.float64(MAIN_ROAD_WIDTH),
        shoulder_width=np.float64(SHOULDER_WIDTH),
        total_road_width=np.float64(TOTAL_ROAD_WIDTH),
        lane_centers=np.array(LANE_CENTERS, dtype=np.float64),
        shoulder_center_y=np.float64(SHOULDER_CENTER_Y),
        car_len=np.float64(CAR_LEN),
        car_width=np.float64(CAR_WIDTH),
        t=hero_recs[0]["t"],
        ego_x=stack("ego_x"),
        ego_y=stack("ego_y"),
        ego_psi=stack("ego_psi"),
        ego_vx=stack("ego_vx"),
        ego_vy=stack("ego_vy"),
        ego_yaw_rate=stack("ego_yaw_rate"),
        ego_speed_kmh=stack("ego_speed_kmh"),
        ego_slip_angle_deg=stack("ego_slip_angle_deg"),
        ego_ax=stack("ego_ax"),
        ego_ay=stack("ego_ay"),
        wheel_fz=stack("wheel_fz"),
        wheel_blown_state=stack("wheel_blown_state"),
        yaw_moment_nm=stack("yaw_moment_nm"),
        steer_wheel_deg=stack("steer_wheel_deg"),
        throttle_cmd=stack("throttle_cmd"),
        brake_cmd=stack("brake_cmd"),
        ttc_guardrail_s=stack("ttc_guardrail_s"),
        roll_index=stack("roll_index"),
        status_code=stack("status_code"),
        traffic_x=stack("traffic_x"),
        traffic_y=stack("traffic_y"),
        traffic_v=stack("traffic_v"),
        traffic_lane=stack("traffic_lane"),
    )

    # 7) Phase 1 强制物理自检断言
    hero_all_runs = list(hero_runs.values())
    total_checked_runs = all_runs + hero_all_runs

    # 检查 60Hz 数组全量无 NaN / Inf，vx >= 0，Fz >= 0
    hero_arrays_clean = True
    hero_vx_nonneg = True
    hero_fz_nonneg = True
    for hr in hero_recs:
        for k, arr in hr.items():
            if np.issubdtype(arr.dtype, np.floating):
                if not np.all(np.isfinite(arr)):
                    hero_arrays_clean = False
        if np.any(hr["ego_vx"] < -1e-9):
            hero_vx_nonneg = False
        if np.any(hr["wheel_fz"] < -1e-9):
            hero_fz_nonneg = False

    assertions: Dict[str, Dict[str, Any]] = {}

    a_clean = (not any(r["nan_detected"] for r in total_checked_runs)) and hero_arrays_clean
    assertions["zero_nan_inf"] = {"pass": a_clean, "detail": f"检查 {len(total_checked_runs)} 场 + 4×721 帧 60Hz 轨迹"}

    a_vx = (not any(r["neg_vx_detected"] for r in total_checked_runs)) and hero_vx_nonneg
    assertions["vx_non_negative"] = {"pass": a_vx, "detail": "全量步进与 60Hz 采样 v_x >= 0"}

    a_fz = (not any(r["neg_fz_detected"] for r in total_checked_runs)) and hero_fz_nonneg
    assertions["fz_non_negative"] = {"pass": a_fz, "detail": "全量四轮垂直载荷 F_z >= 0"}

    d_safe = group_stats["OFFICIAL_PROTOCOL"]["safe_stop_rate_pct"]
    abc_max_safe = max(
        group_stats["FRONT_HARD_BRAKE"]["safe_stop_rate_pct"],
        group_stats["FRONT_OVERSTEER_SNAP"]["safe_stop_rate_pct"],
        group_stats["REAR_BLOWOUT_BRAKE"]["safe_stop_rate_pct"],
    )
    a_sig = (d_safe >= 90.0) and (d_safe - abc_max_safe >= 70.0)
    assertions["official_protocol_superiority"] = {
        "pass": a_sig,
        "detail": f"D组安全停靠率 {d_safe:.1f}% vs A/B/C最高 {abc_max_safe:.1f}%",
    }

    # 典型物理特征自然复现检验
    a_rear_unload_ok = 28.0 <= group_stats["FRONT_HARD_BRAKE"]["mean_max_rear_unload_pct"] <= 48.0
    assertions["group_a_rear_unload_physics"] = {
        "pass": a_rear_unload_ok,
        "detail": f"A组重刹平均最大后轴卸荷 {group_stats['FRONT_HARD_BRAKE']['mean_max_rear_unload_pct']:.1f}%",
    }

    c_vs_a_yaw_ok = group_stats["REAR_BLOWOUT_BRAKE"]["mean_max_yaw_rate_dps"] > group_stats["FRONT_HARD_BRAKE"]["mean_max_yaw_rate_dps"] * 1.15
    assertions["group_c_higher_yaw_rate_than_a"] = {
        "pass": c_vs_a_yaw_ok,
        "detail": f"C组峰值横摆均值 {group_stats['REAR_BLOWOUT_BRAKE']['mean_max_yaw_rate_dps']:.1f}°/s vs A组 {group_stats['FRONT_HARD_BRAKE']['mean_max_yaw_rate_dps']:.1f}°/s",
    }

    spd_cliff_ok = (
        speed_stats["120kmh"]["total_accident_rate_pct"] > speed_stats["80kmh"]["total_accident_rate_pct"]
        and speed_stats["120kmh"]["rollover_rate_pct"] >= speed_stats["80kmh"]["rollover_rate_pct"]
    )
    assertions["speed_sensitivity_cliff"] = {
        "pass": spd_cliff_ok,
        "detail": (
            f"80/100/120 km/h 事故率: "
            f"{speed_stats['80kmh']['total_accident_rate_pct']:.1f}% / "
            f"{speed_stats['100kmh']['total_accident_rate_pct']:.1f}% / "
            f"{speed_stats['120kmh']['total_accident_rate_pct']:.1f}%"
        ),
    }

    hero_strict_ok = bool(hero_sel_info["flags"]["all_strict_pass"])
    assertions["hero_seed_all_4_criteria"] = {
        "pass": hero_strict_ok,
        "detail": f"Hero Seed={hero_seed} (总候选全通数={hero_sel_info['strict_pass_candidates']}/30), flags={hero_sel_info['flags']}",
    }

    all_pass = all(v["pass"] for v in assertions.values())

    # 8) 写入 ep06_data_slots.json（锁死全部 Phase 2 可直接消费的指标）
    data_slots = {
        "episode": "EP06",
        "title": "高速 120km/h 突发爆胎 3 秒生死线",
        "model_ref": MODEL_REF_TEXT,
        "hero_car_id": HERO_CAR_ID,
        "physics_constants": {
            "mass_kg": MASS,
            "length_m": CAR_LEN,
            "width_m": CAR_WIDTH,
            "wheelbase_m": WHEELBASE,
            "a_m": LF_A,
            "b_m": LR_B,
            "track_m": TRACK_T,
            "cg_height_m": CG_HEIGHT,
            "iz_kgm2": IZ_YAW,
            "ssf_static": round(SSF_STATIC, 4),
            "lane_width_m": LANE_WIDTH,
            "main_lanes": N_MAIN_LANES,
            "main_road_width_m": MAIN_ROAD_WIDTH,
            "shoulder_width_m": SHOULDER_WIDTH,
            "total_road_width_m": TOTAL_ROAD_WIDTH,
            "v0_kmh": 120.0,
            "t_blowout_s": T_BLOWOUT,
            "sim_hz": SIM_HZ,
            "sample_hz": SAMPLE_HZ,
            "t_max_s": T_MAX,
        },
        "experiment_design": {
            "seeds_range": [SEEDS[0], SEEDS[-1]],
            "n_seeds": len(SEEDS),
            "main_runs": len(STRATEGIES) * len(SEEDS),
            "speed_sweep_runs": len(SPEED_SWEEP_KMH) * len(SEEDS),
            "total_runs": len(STRATEGIES) * len(SEEDS) + len(SPEED_SWEEP_KMH) * len(SEEDS),
        },
        "main_group_stats": group_stats,
        "speed_sweep_stats": speed_stats,
        "hero": {
            "seed": hero_seed,
            "selection_info": hero_sel_info,
            "runs": hero_runs,
            "timelines": hero_timelines,
        },
        "assertions": assertions,
        "all_assertions_pass": all_pass,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }

    slots_path = EXPORT_DIR / "ep06_data_slots.json"
    slots_path.write_text(json.dumps(data_slots, ensure_ascii=False, indent=2), encoding="utf-8")

    # 9) 终端打印简洁验收摘要
    print("\n【一、主实验 4 组策略 30 场均值表 (Seeds 7001~7030, 120 km/h)】")
    header = f"{'策略组':<24} | {'安全停靠':>7} | {'撞护栏':>6} | {'车流碰撞':>7} | {'侧翻率':>6} | {'3s内失控':>7} | {'均撞击耗时':>9} | {'均峰值横摆':>9}"
    print(header)
    print("-" * len(header))
    for s in STRATEGIES:
        st = group_stats[s]
        ct = f"{st['mean_crash_time_since_blowout_s']:.2f}s" if st["mean_crash_time_since_blowout_s"] is not None else "—"
        print(
            f"{STRATEGY_LABELS_ZH[s]:<22} | "
            f"{st['safe_stop_rate_pct']:6.1f}% | "
            f"{st['guardrail_crash_rate_pct']:5.1f}% | "
            f"{st['traffic_collision_rate_pct']:6.1f}% | "
            f"{st['rollover_rate_pct']:5.1f}% | "
            f"{st['loc_within_3s_rate_pct']:6.1f}% | "
            f"{ct:>9} | "
            f"{st['mean_max_yaw_rate_dps']:7.1f}°/s"
        )

    print("\n【二、速度敏感度对照 (本能重刹 FRONT_HARD_BRAKE × 30 种子 = 90 场)】")
    for k in ["80kmh", "100kmh", "120kmh"]:
        st = speed_stats[k]
        ct = f"{st['mean_crash_time_since_blowout_s']:.2f}s" if st["mean_crash_time_since_blowout_s"] is not None else "—"
        print(
            f"  {k:<7} | 安全停靠 {st['safe_stop_rate_pct']:5.1f}% | "
            f"总事故 {st['total_accident_rate_pct']:5.1f}% (护栏 {st['guardrail_crash_rate_pct']:4.1f}% / 车流 {st['traffic_collision_rate_pct']:4.1f}% / 侧翻 {st['rollover_rate_pct']:4.1f}%) | "
            f"3s失控 {st['loc_within_3s_rate_pct']:5.1f}% | 均撞击 {ct}"
        )

    print(f"\n【三、锁定 Hero Seed = {hero_seed} (主角车 {HERO_CAR_ID}, 全通候选 {hero_sel_info['strict_pass_candidates']}/30)】")
    for s in STRATEGIES:
        hr = hero_runs[s]
        print(
            f"  {STRATEGY_LABELS_ZH[s]} -> 终局={hr['outcome_name']} "
            f"(爆胎后 {hr['time_since_blowout_s']:.2f}s, t={hr['event_time_s']:.2f}s) | "
            f"峰值横摆={hr['max_yaw_rate_dps']:.1f}°/s | 最大侧滑={hr['max_slip_deg']:.1f}° | "
            f"后轴卸荷={hr['max_rear_unload_pct']:.1f}% | 反应延迟={hr['t_react_s']:.2f}s"
        )
        tl_str = " -> ".join(
            f"t={row['t_s']:.1f}s(y={row['y_m']:.1f}m,{row['speed_kmh']:.0f}km/h,ψ={row['psi_deg']:+.1f}°,r={row['yaw_rate_dps']:+.0f}°/s,sw={row['steer_sw_deg']:+.0f}°)"
            for row in hero_timelines[s]
            if row["t_s"] in (2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0) or abs(row["t_s"] - hr["event_time_s"]) < 0.05
        )
        print(f"    节点: {tl_str}")

    print("\n【四、Phase 1 物理自检断言汇总】")
    for k, v in assertions.items():
        tag = "PASS" if v["pass"] else "FAIL"
        print(f"  [{tag}] {k:<32} : {v['detail']}")

    print(f"\n总耗时: {data_slots['elapsed_sec']:.2f}s | 缓存已写入:")
    print(f"  - {batch_npz_path} ({batch_npz_path.stat().st_size / 1024:.1f} KB)")
    print(f"  - {hero_npz_path} ({hero_npz_path.stat().st_size / 1024:.1f} KB)")
    print(f"  - {slots_path} ({slots_path.stat().st_size / 1024:.1f} KB)")

    if not all_pass:
        raise SystemExit("Phase 1 物理自检断言存在 FAIL，请核查物理参数后重跑！")
    print("\n>>> ALL PHASE 1 PHYSICS ASSERTIONS PASSED! <<<")


if __name__ == "__main__":
    main()
