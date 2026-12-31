# -*- coding: utf-8 -*-
"""
EP03《汽车落水 60 秒黄金自救》共享 2.5D 暗黑战术蓝图侧剖面渲染库
供 2K 60fps 视频渲染引擎与 4 套纯横屏主力封面脚本共享调用，保证视觉美学 100% 统一。
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ==============================================================================
# 0. 字体与色彩常量（严格执行全局规范）
# ==============================================================================
FONT_ZH_BOLD = r"C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf"
FONT_ZH_MED = r"C:\Windows\Fonts\Noto Sans SC Medium (TrueType).otf"
FONT_EN_MAIN = r"C:\Windows\Fonts\bahnschrift.ttf"

# 备用字体回退
if not Path(FONT_ZH_BOLD).exists():
    FONT_ZH_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
if not Path(FONT_ZH_MED).exists():
    FONT_ZH_MED = r"C:\Windows\Fonts\msyh.ttc"
if not Path(FONT_EN_MAIN).exists():
    FONT_EN_MAIN = FONT_ZH_BOLD

# 核心战术蓝图配色 (RGB / RGBA)
COL_BG = (7, 16, 28)               # #07101C 深海蓝底
COL_BG_DARK = (4, 10, 18)          # #040A12 纯净字幕暗带
COL_GRID = (15, 36, 58)            # 战术细网格
COL_GRID_MAJ = (22, 52, 82)        # 战术主网格
COL_CYAN = (34, 211, 238)          # #22D3EE 发光青色线框
COL_CYAN_SOFT = (103, 232, 249)    # #67E8F9 浅青高光
COL_SWOC = (56, 189, 248)          # #38BDF8 冷蓝 (SWOC)
COL_CALL = (250, 204, 21)          # #FACC15 柠檬金 (CALL_FIRST)
COL_PUSH = (251, 146, 60)          # #FB923C 焦橙 (PUSH_DOOR)
COL_RED = (255, 59, 78)            # #FF3B4E 猩红 (WAIT_FILL / 高压危情)
COL_CORAL = (252, 165, 165)        # #FCA5A5 暗底警示提亮浅珊瑚红
COL_MINT = (52, 211, 153)          # #34D399 脱险安全绿
COL_WHITE = (248, 250, 252)        # #F8FAFC 素白
COL_MUTED = (148, 163, 184)        # #94A3B8 蓝灰副标
COL_PANEL = (10, 23, 39, 218)      # 半透明卡片底
COL_PANEL_BORDER = (38, 78, 114, 220)

# 车辆几何常数（与 Phase 1 引擎 100% 同步）
CAR_LEN = 4.65
CAR_HEIGHT = 1.46
Z_SILL = 0.28
Z_WIN_BOT = 0.92
Z_WIN_TOP = 1.38
Z_ROOF_INT = 1.40


@lru_cache(maxsize=64)
def get_font_zh(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_ZH_BOLD if bold else FONT_ZH_MED, size)


@lru_cache(maxsize=64)
def get_font_en(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_EN_MAIN, size)


# ==============================================================================
# 1. 基础 UI 与蓝图底板绘制原语
# ==============================================================================
@lru_cache(maxsize=8)
def create_blueprint_bg(width: int, height: int, safe_bottom_y: int = 1300) -> Image.Image:
    """生成带深海径向微光、战术网格与纯净底部字幕暗带的缓存底图。"""
    y_grid, x_grid = np.mgrid[0:height, 0:width].astype(np.float32)
    cx, cy = width * 0.5, height * 0.44
    dist = np.sqrt(((x_grid - cx) / (width * 0.62)) ** 2 + ((y_grid - cy) / (height * 0.62)) ** 2)
    vign = np.clip(1.0 - 0.52 * (dist ** 1.6), 0.42, 1.0)

    r = np.clip(7.0 + 7.0 * vign, 0, 255).astype(np.uint8)
    g = np.clip(15.0 + 17.0 * vign, 0, 255).astype(np.uint8)
    b = np.clip(27.0 + 28.0 * vign, 0, 255).astype(np.uint8)
    arr = np.stack([r, g, b], axis=-1)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)

    # 战术细/主网格（仅绘制在安全区上方）
    grid_h = min(height, safe_bottom_y)
    step_minor = 40
    step_major = 160
    for x in range(0, width, step_minor):
        col = COL_GRID_MAJ if (x % step_major == 0) else COL_GRID
        draw.line([(x, 0), (x, grid_h)], fill=col, width=1)
    for y in range(0, grid_h, step_minor):
        col = COL_GRID_MAJ if (y % step_major == 0) else COL_GRID
        draw.line([(0, y), (width, y)], fill=col, width=1)

    # 十字准星微饰
    for x in range(step_major, width, step_major * 2):
        for y in range(step_major, grid_h, step_major * 2):
            draw.line([(x - 7, y), (x + 7, y)], fill=(38, 86, 126), width=1)
            draw.line([(x, y - 7), (x, y + 7)], fill=(38, 86, 126), width=1)

    # 底部纯净字幕暗带 (y = safe_bottom_y .. height)
    if safe_bottom_y < height:
        draw.rectangle([0, safe_bottom_y, width, height], fill=COL_BG_DARK)
        draw.line([(0, safe_bottom_y), (width, safe_bottom_y)], fill=(28, 85, 118), width=2)

    return img


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> Tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    bg_rgba: Tuple[int, int, int, int],
    fg_rgb: Tuple[int, int, int] = COL_WHITE,
    border_rgba: Optional[Tuple[int, int, int, int]] = None,
    pad_x_left: int = 16,
    pad_x_right: int = 24,  # 右侧预留 >= +14px 缓冲防末位数字裁切
    pad_y: int = 8,
    radius: int = 10,
) -> Tuple[int, int]:
    """绘制防裁切战术胶囊标签（基于 textbbox 扣除顶部/左侧偏移实现严格视觉垂直居中），返回 (right_x, bottom_y)。"""
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    box = [x, y, x + pad_x_left + tw + pad_x_right, y + th + pad_y * 2]
    draw.rounded_rectangle(box, radius=radius, fill=bg_rgba, outline=border_rgba, width=2 if border_rgba else 0)
    tx = x + pad_x_left - bbox[0]
    ty = y + pad_y - bbox[1]
    draw.text((tx, ty), text, font=font, fill=fg_rgb)
    return int(box[2]), int(box[3])


def draw_panel(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    fill: Tuple[int, int, int, int] = COL_PANEL,
    outline: Tuple[int, int, int, int] = COL_PANEL_BORDER,
    radius: int = 14,
    accent_bar_rgb: Optional[Tuple[int, int, int]] = None,
) -> None:
    """绘制暗黑战术数据卡片。"""
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=outline, width=2)
    if accent_bar_rgb is not None:
        draw.rounded_rectangle([x0 + 2, y0 + 10, x0 + 8, y1 - 10], radius=3, fill=accent_bar_rgb)


def draw_top_header(
    draw: ImageDraw.ImageDraw,
    width: int,
    title_zh: str,
    subtitle_en: str,
    sim_time_text: str,
    phase_badge: str = "SIM 20Hz -> 60FPS",
    rec_blink: bool = True,
) -> None:
    """
    绘制统一双语顶部 HUD（左上角强制使用 REC CAM-01 SECTION，严禁传统监控四字母缩写）。
    """
    # 顶部半透明渐变条
    draw.rectangle([0, 0, width, 96], fill=(6, 15, 26, 224))
    draw.line([(0, 96), (width, 96)], fill=(30, 80, 114, 200), width=2)

    # 左上角 REC CAM-01 SECTION 录制角标
    rx, ry = 36, 26
    dot_col = COL_RED if rec_blink else (120, 28, 38)
    draw.ellipse([rx, ry + 10, rx + 16, ry + 26], fill=dot_col)
    f_rec = get_font_en(26)
    draw.text((rx + 26, ry + 4), "REC CAM-01 SECTION", font=f_rec, fill=COL_CYAN_SOFT)

    # 中央双语标题
    f_zh = get_font_zh(38)
    f_en = get_font_en(21)
    tw_zh, _ = text_size(draw, title_zh, f_zh)
    tw_en, _ = text_size(draw, subtitle_en, f_en)
    cx = width // 2
    draw.text((cx - tw_zh // 2, 10), title_zh, font=f_zh, fill=COL_WHITE)
    draw.text((cx - tw_en // 2, 58), subtitle_en, font=f_en, fill=COL_CYAN_SOFT)

    # 右上角时间与模式胶囊（预留充足右侧缓冲）
    f_tm = get_font_en(28)
    f_bg = get_font_en(20)
    tw_tm, _ = text_size(draw, sim_time_text, f_tm)
    draw_pill(
        draw,
        width - tw_tm - 90,
        22,
        sim_time_text,
        f_tm,
        bg_rgba=(14, 34, 56, 235),
        fg_rgb=COL_WHITE,
        border_rgba=(34, 211, 238, 210),
        pad_x_left=18,
        pad_x_right=26,
        pad_y=8,
    )
    tw_b, _ = text_size(draw, phase_badge, f_bg)
    draw.text((width - tw_tm - tw_b - 125, 34), phase_badge, font=f_bg, fill=COL_MUTED)


def draw_hardsub_bar(
    img: Image.Image,
    text: str,
    y_center: int = 1368,
    font_size: int = 46,
) -> None:
    """
    在底部纯净暗带 y = 1312 ~ 1422px 内精准居中绘制中文硬字幕（白字 Noto Sans SC Bold + 深黑描边）。
    与 y <= 1294px 的所有画面元素 0 像素重叠。
    """
    if not text:
        return
    draw = ImageDraw.Draw(img)
    font = get_font_zh(font_size, bold=True)
    w = img.width
    tw, th = text_size(draw, text, font)
    # 若极少数长句超过 2360px，自动略缩字号防越界
    if tw > w - 160:
        font = get_font_zh(int(font_size * (w - 160) / max(1, tw)), bold=True)
        tw, th = text_size(draw, text, font)
    tx = (w - tw) // 2
    ty = max(1314, min(1420 - th, y_center - th // 2 - 4))
    draw.text(
        (tx, ty),
        text,
        font=font,
        fill=COL_WHITE,
        stroke_width=4,
        stroke_fill=(2, 6, 12),
    )


# ==============================================================================
# 2. 2.5D 沉水轿车侧剖面高精度矢量引擎
# ==============================================================================
# 车身外轮廓局部坐标 (车厢中点 x=0, 车头向右 +2.325m, 车底 z=0, 车顶 z=1.46m)
CAR_BODY_LOCAL: List[Tuple[float, float]] = [
    (-2.28, 0.24),  # 后保险杠底
    (-2.32, 0.56),  # 后尾灯下
    (-2.22, 0.92),  # 后备箱顶沿
    (-1.62, 0.96),  # 后挡风底
    (-1.12, 1.43),  # C柱顶
    (0.56, 1.46),   # A柱顶
    (1.18, 0.96),   # 前挡风底
    (2.14, 0.84),   # 机舱盖前沿
    (2.32, 0.56),   # 前进气格栅
    (2.28, 0.24),   # 前唇底
    (1.78, 0.22),   # 前轮拱前
    (1.06, 0.22),   # 前轮拱后
    (-1.08, 0.22),  # 后轮拱前
    (-1.80, 0.22),  # 后轮拱后
]

# 乘员舱内部轮廓（用于精准裁切绘制车内液面）
CABIN_INNER_LOCAL: List[Tuple[float, float]] = [
    (-1.42, 0.30),
    (-1.42, 0.92),
    (-1.05, 1.38),
    (0.52, 1.40),
    (1.06, 0.92),
    (1.06, 0.30),
]

# 前置发动机橙色配重块 (清晰解释入水前倾物理根源)
ENGINE_BLOCK_LOCAL: List[Tuple[float, float]] = [
    (1.24, 0.32),
    (2.04, 0.32),
    (2.04, 0.74),
    (1.24, 0.78),
]

# 前门轮廓 (x ∈ [-0.15, +0.85], 宽 1.00m; z ∈ [0.28, 1.36], 高 1.08m)
FRONT_DOOR_LOCAL: List[Tuple[float, float]] = [
    (-0.15, 0.28),
    (0.85, 0.28),
    (0.85, 0.92),
    (0.50, 1.36),
    (-0.15, 1.36),
]

# 前侧窗玻璃槽 (z ∈ [0.92, 1.38])
FRONT_WIN_RECT = (-0.10, 0.92, 0.78, 1.36)
# 后侧窗玻璃槽
REAR_WIN_RECT = (-1.18, 0.92, -0.22, 1.36)


def _clip_polygon_below_world_y(
    poly_world: List[Tuple[float, float]],
    y_level: float,
) -> List[Tuple[float, float]]:
    """Sutherland-Hodgman 半平面裁切：保留世界坐标 y <= y_level（水下部分）。"""
    if not poly_world:
        return []
    out: List[Tuple[float, float]] = []
    n = len(poly_world)
    for i in range(n):
        p1 = poly_world[i]
        p2 = poly_world[(i + 1) % n]
        in1 = p1[1] <= y_level
        in2 = p2[1] <= y_level
        if in1 and in2:
            out.append(p2)
        elif in1 and not in2:
            t = (y_level - p1[1]) / (p2[1] - p1[1] + 1e-12)
            out.append((p1[0] + t * (p2[0] - p1[0]), y_level))
        elif not in1 and in2:
            t = (y_level - p1[1]) / (p2[1] - p1[1] + 1e-12)
            out.append((p1[0] + t * (p2[0] - p1[0]), y_level))
            out.append(p2)
    return out


def draw_arrow_thick(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    color: Tuple[int, int, int, int],
    width: int = 5,
    head_len: float = 16.0,
    head_w: float = 11.0,
) -> None:
    """绘制发光高对比水压箭头。"""
    dx = x1 - x0
    dy = y1 - y0
    L = math.hypot(dx, dy)
    if L < 4.0:
        return
    ux, uy = dx / L, dy / L
    bx = x1 - ux * head_len
    by = y1 - uy * head_len
    px, py = -uy, ux
    draw.line([(x0, y0), (bx, by)], fill=color, width=width)
    tri = [
        (x1, y1),
        (bx + px * head_w, by + py * head_w),
        (bx - px * head_w, by - py * head_w),
    ]
    draw.polygon(tri, fill=color)


def draw_submerged_car_scene(
    canvas_rgba: Image.Image,
    viewport: Tuple[int, int, int, int],
    state: Dict[str, Any],
    accent_rgb: Tuple[int, int, int] = COL_CYAN,
    t_anim: float = 0.0,
    scale_px_per_m: Optional[float] = None,
    waterline_frac: float = 0.34,
    show_sill_line: bool = True,
    show_pressure_arrows: bool = True,
    show_depth_ruler: bool = True,
    show_engine_label: bool = False,
    glass_type: str = "TEMPERED",
    is_kids_mode: bool = False,
    highlight_crack_surge: bool = False,
    cover_mode: bool = False,
) -> Dict[str, Tuple[float, float]]:
    """
    在指定 viewport (vx0, vy0, vx1, vy1) 内绘制完整的 2.5D 侧剖面沉水场景。
    返回关键锚点屏幕像素坐标（如 door_center, win_center, car_center），便于调用方精确贴注标签。
    """
    vx0, vy0, vx1, vy1 = viewport
    vw = vx1 - vx0
    vh = vy1 - vy0
    layer = Image.new("RGBA", (vw, vh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    # 比例尺（像素/米）与世界水面 y 坐标（局部于 layer）
    if scale_px_per_m is None:
        scale = min(vw / 6.3, vh / 4.4)
    else:
        scale = scale_px_per_m

    water_y_px = vh * waterline_frac
    car_cx_px = vw * (0.49 if not cover_mode else 0.50)

    draft = float(state.get("draft", 0.58))
    pitch_deg = float(state.get("pitch_deg", 8.0))
    water_int = float(state.get("water_int", 0.28))
    fill_frac = float(state.get("fill_frac", 0.0))
    door_load = float(state.get("door_hydro_load_kg", 0.0))
    win_open = float(state.get("window_open_ratio", 0.0))
    win_jammed = bool(state.get("window_jammed", False))
    elec_alive = bool(state.get("elec_alive", True))
    occ_state = int(state.get("occupant_state", 0))
    breath_pct = float(state.get("breath_remain_pct", 100.0))
    is_inverted = bool(state.get("is_inverted", False))
    rescued_count = int(state.get("rescued_count", 0))

    # 沉底深度压缩映射，确保车沉到 4m 水底时仍优雅留在视口内部可见
    max_vis_depth_m = max(2.2, (vh - water_y_px - 38.0) / scale)
    vis_draft = min(draft, max_vis_depth_m * 0.84)

    # 局部坐标 (x_car, z_car) -> 世界坐标 (xw, yw, yw=0 为水面, 向下为负) -> 屏幕坐标 (sx, sy)
    # 车头向右 (+x_car)，前倾 pitch_deg > 0 表示车头向下旋转
    pitch_rad = math.radians(pitch_deg)
    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)

    def local_to_world(lx: float, lz: float) -> Tuple[float, float]:
        # 若沉底翻扣，车厢沿纵轴/侧倾呈颠倒警示姿态
        lz_eff = (CAR_HEIGHT - lz) if is_inverted else lz
        xw = lx * cp + lz_eff * sp
        yw = -vis_draft - lx * sp + lz_eff * cp
        return xw, yw

    def world_to_px(xw: float, yw: float) -> Tuple[float, float]:
        return car_cx_px + xw * scale, water_y_px - yw * scale

    def local_to_px(lx: float, lz: float) -> Tuple[float, float]:
        xw, yw = local_to_world(lx, lz)
        return world_to_px(xw, yw)

    # 2.5D 立体景深偏移（向左上微偏，展现轿车剖面内壁厚度）
    depth_dx = -scale * 0.14
    depth_dy = -scale * 0.09

    # ------------------------------------------------------------------
    # 1) 绘制水域背景层（深海半透明蓝青渐变 + 动态波浪水面 + 水底线）
    # ------------------------------------------------------------------
    wave_pts: List[Tuple[float, float]] = []
    n_wave = 64
    for i in range(n_wave + 1):
        wx = (i / n_wave) * vw
        wy = (
            water_y_px
            + 3.5 * math.sin(wx * 0.022 + t_anim * 2.8)
            + 2.0 * math.sin(wx * 0.053 - t_anim * 4.1)
        )
        wave_pts.append((wx, wy))
    water_poly = wave_pts + [(vw, vh), (0, vh)]
    draw.polygon(water_poly, fill=(10, 46, 74, 150))

    # 深层水域分层压暗（表现 4 米深水的冰冷压迫感）
    deep_y = water_y_px + (vh - water_y_px) * 0.48
    draw.rectangle([0, int(deep_y), vw, vh], fill=(5, 22, 42, 95))

    # 水底标线 (4.0m BED)
    bed_y = vh - 18
    draw.line([(0, bed_y), (vw, bed_y)], fill=(45, 92, 128, 175), width=2)
    if show_depth_ruler:
        f_tiny = get_font_en(max(13, int(scale * 0.12)))
        draw.text((12, int(water_y_px) - 22), "SURFACE 0.0m", font=f_tiny, fill=COL_CYAN_SOFT)
        draw.text((12, int(bed_y) - 20), "BED -4.0m", font=f_tiny, fill=COL_MUTED)

    # ------------------------------------------------------------------
    # 2) 绘制 2.5D 轿车远侧立体内壁线框（先画远壁再画内水与前景骨架）
    # ------------------------------------------------------------------
    body_px = [local_to_px(lx, lz) for lx, lz in CAR_BODY_LOCAL]
    body_back_px = [(px + depth_dx, py + depth_dy) for px, py in body_px]
    draw.polygon(body_back_px, fill=(12, 26, 44, 195), outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 95))

    # 远近侧关键角点连接肋线（2.5D CAD 透视感）
    for idx in (2, 4, 5, 7, 8):
        draw.line([body_back_px[idx], body_px[idx]], fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 125), width=2)

    # 车身主体半透明舱体填充
    draw.polygon(body_px, fill=(14, 32, 52, 205))

    # 前置发动机橙色配重块
    eng_px = [local_to_px(lx, lz) for lx, lz in ENGINE_BLOCK_LOCAL]
    draw.polygon(eng_px, fill=(249, 115, 22, 165), outline=(253, 186, 116, 235))
    # 引擎散热斜纹
    for k in range(1, 4):
        frac = k / 4.0
        p_top = local_to_px(1.24 + 0.80 * frac, 0.74)
        p_bot = local_to_px(1.24 + 0.80 * frac, 0.34)
        draw.line([p_top, p_bot], fill=(255, 237, 213, 150), width=2)
    if show_engine_label:
        ex, ey = local_to_px(1.64, 0.54)
        f_eng = get_font_en(max(13, int(scale * 0.13)))
        tw_e, th_e = text_size(draw, "ENGINE", f_eng)
        draw.text((ex - tw_e / 2, ey - th_e / 2), "ENGINE", font=f_eng, fill=COL_WHITE)

    # 前后排座椅侧剖面轮廓
    seat_front = [
        local_to_px(0.05, 0.32), local_to_px(0.45, 0.32), local_to_px(0.45, 0.48),
        local_to_px(0.12, 0.48), local_to_px(-0.02, 1.04), local_to_px(-0.14, 1.02),
    ]
    seat_rear = [
        local_to_px(-1.12, 0.32), local_to_px(-0.56, 0.32), local_to_px(-0.56, 0.48),
        local_to_px(-0.98, 0.48), local_to_px(-1.16, 1.02), local_to_px(-1.28, 1.00),
    ]
    draw.polygon(seat_front, fill=(28, 52, 78, 220), outline=(100, 150, 195, 190))
    draw.polygon(seat_rear, fill=(28, 52, 78, 220), outline=(100, 150, 195, 190))

    # 方向盘简笔
    sw_c = local_to_px(0.76, 0.88)
    sw_top = local_to_px(0.68, 1.00)
    sw_bot = local_to_px(0.84, 0.76)
    draw.line([sw_top, sw_bot], fill=(148, 185, 218, 220), width=max(2, int(scale * 0.03)))
    draw.line([sw_c, local_to_px(1.02, 0.78)], fill=(120, 155, 190, 200), width=max(2, int(scale * 0.025)))

    # ------------------------------------------------------------------
    # 3) 绘制乘员 / 儿童动态剪影（随状态机响应）
    # ------------------------------------------------------------------
    def _draw_person(lx_hip: float, lz_hip: float, head_r_m: float, col: Tuple[int, int, int, int]) -> None:
        # 躯干
        p_hip = local_to_px(lx_hip, lz_hip)
        p_sh = local_to_px(lx_hip - 0.06, lz_hip + head_r_m * 3.1)
        p_hd = local_to_px(lx_hip - 0.03, lz_hip + head_r_m * 4.3)
        p_kn = local_to_px(lx_hip + head_r_m * 2.1, lz_hip + 0.04)
        w_body = max(3, int(scale * head_r_m * 1.15))
        draw.line([p_hip, p_sh], fill=col, width=w_body)
        draw.line([p_hip, p_kn], fill=col, width=max(2, int(w_body * 0.85)))
        hr = max(4, int(scale * head_r_m))
        draw.ellipse([p_hd[0] - hr, p_hd[1] - hr, p_hd[0] + hr, p_hd[1] + hr], fill=col)

    occ_col = (240, 249, 255, 235)
    if occ_state == 12:  # TRAPPED
        occ_col = (255, 95, 109, 230)
    elif occ_state == 11:  # ESCAPED -> 在车外水面上方绘制已脱险标示
        pass

    if occ_state != 11:
        # 驾驶员位置（跨排转移时移动至后排）
        if occ_state == 6:  # SHIFTING_TO_REAR
            _draw_person(-0.52, 0.56, 0.115, (254, 215, 170, 235))
        elif occ_state == 7:  # RESCUING_KIDS
            _draw_person(-0.40, 0.54, 0.115, (186, 230, 253, 235))
        else:
            _draw_person(0.22, 0.50, 0.115, occ_col)

        # 状态高亮图标：打电话发光手机 / 猛推车门冲击环 / 破窗火花
        if occ_state == 1:  # CALLING_PHONE
            ph_p = local_to_px(0.46, 0.90)
            pr = max(4, int(scale * 0.07))
            draw.rounded_rectangle([ph_p[0] - pr, ph_p[1] - pr * 1.4, ph_p[0] + pr, ph_p[1] + pr * 1.4],
                                   radius=3, fill=(250, 204, 21, 245))
            # 信号波纹
            for r_i in range(1, 3):
                rr = pr * (1.6 + r_i * 1.1) + (t_anim * 18) % 10
                draw.ellipse([ph_p[0] - rr, ph_p[1] - rr, ph_p[0] + rr, ph_p[1] + rr],
                             outline=(250, 204, 21, 150), width=2)
        elif occ_state == 5:  # PUSHING_DOOR
            pu_p = local_to_px(0.55, 0.72)
            pulse = (t_anim * 6.0) % 1.0
            rr = scale * (0.08 + 0.18 * pulse)
            draw.ellipse([pu_p[0] - rr, pu_p[1] - rr, pu_p[0] + rr, pu_p[1] + rr],
                         outline=(251, 146, 60, int(220 * (1.0 - pulse))), width=3)

    # C2 模式：后排 2 名儿童（大孩 7岁 + 幼童 3岁安全座椅）
    if is_kids_mode:
        # 幼童安全座椅蓝色高亮底座
        cs_px = [local_to_px(-1.02, 0.44), local_to_px(-0.74, 0.44),
                 local_to_px(-0.78, 0.84), local_to_px(-1.06, 0.84)]
        draw.polygon(cs_px, fill=(56, 189, 248, 125), outline=(125, 211, 252, 220))
        if rescued_count < 1:
            _draw_person(-0.68, 0.50, 0.085, (167, 243, 208, 240))  # 7岁大孩
        if rescued_count < 2:
            _draw_person(-0.90, 0.54, 0.068, (253, 224, 71, 240))   # 3岁幼童

    # 脱险成功者在上方水面附近绘出游动脱险标识
    if occ_state in (10, 11) or (is_kids_mode and rescued_count > 0):
        n_out = rescued_count if is_kids_mode else (1 if occ_state == 11 else 0)
        for k in range(n_out):
            sx = car_cx_px - scale * (1.15 - k * 0.42)
            sy = water_y_px - scale * 0.16 + 3.0 * math.sin(t_anim * 4.0 + k)
            rr = max(6, int(scale * 0.095))
            draw.ellipse([sx - rr, sy - rr, sx + rr, sy + rr], fill=(52, 211, 153, 240), outline=COL_WHITE, width=2)

    # ------------------------------------------------------------------
    # 4) 绘制车厢内部实时水平液面 + 进水气泡 + 门缝喷涌水流
    # ------------------------------------------------------------------
    if fill_frac > 0.01:
        cabin_world = [local_to_world(lx, lz) for lx, lz in CABIN_INNER_LOCAL]
        # 车内液面世界高程：按车内平均水位 water_int 随倾角映射到车厢参考点
        _, y_int_world = local_to_world(0.0, water_int)
        # 如果已经满水 (>=0.98)，直接铺满整个乘员舱
        if fill_frac >= 0.975:
            water_in_world = cabin_world
        else:
            water_in_world = _clip_polygon_below_world_y(cabin_world, y_int_world)
        if len(water_in_world) >= 3:
            win_px_poly = [world_to_px(xw, yw) for xw, yw in water_in_world]
            in_col = (24, 152, 198, 165) if fill_frac < 0.90 else (18, 92, 136, 195)
            draw.polygon(win_px_poly, fill=in_col)
            # 车内气泡粒子
            n_bub = min(14, max(3, int(fill_frac * 16)))
            for bi in range(n_bub):
                bx_l = -0.95 + ((bi * 0.37 + t_anim * 0.18) % 1.85)
                bz_l = 0.34 + ((bi * 0.23 + t_anim * 0.55) % max(0.08, water_int - 0.34))
                bp = local_to_px(bx_l, bz_l)
                br = max(2, int(scale * (0.018 + (bi % 3) * 0.008)))
                draw.ellipse([bp[0] - br, bp[1] - br, bp[0] + br, bp[1] + br], outline=(186, 240, 255, 190), width=1)

    # 若半淹强推门缝触发急坠：绘制门缝高压青白水柱狂涌效果
    if highlight_crack_surge:
        p_crack = local_to_px(0.32, 0.56)
        for j in range(7):
            ang = math.radians(-22 + j * 8)
            plen = scale * (0.28 + 0.18 * math.sin(t_anim * 16.0 + j))
            p_end = (p_crack[0] - math.cos(ang) * plen, p_crack[1] + math.sin(ang) * plen * 0.55)
            draw.line([p_crack, p_end], fill=(186, 246, 255, 225), width=max(2, int(scale * 0.025)))

    # ------------------------------------------------------------------
    # 5) 绘制车门框、前/后侧窗玻璃（升降、钢化碎裂、夹层蛛网）与车身发光主线框
    # ------------------------------------------------------------------
    door_px = [local_to_px(lx, lz) for lx, lz in FRONT_DOOR_LOCAL]
    draw.polygon(door_px, outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 230), width=max(2, int(scale * 0.024)))
    # 门把手
    hb0 = local_to_px(-0.02, 0.84)
    hb1 = local_to_px(0.12, 0.84)
    draw.line([hb0, hb1], fill=COL_WHITE, width=max(2, int(scale * 0.025)))

    # 前侧窗玻璃（根据 window_open_ratio 垂直滑入车门内部）
    wx0, wz0, wx1, wz1 = FRONT_WIN_RECT
    glass_h = (wz1 - wz0) * max(0.0, 1.0 - win_open)
    if glass_h > 0.02:
        g_top = wz0 + glass_h
        g_poly = [
            local_to_px(wx0, wz0),
            local_to_px(wx1, wz0),
            local_to_px(wx1 - 0.18 * (glass_h / (wz1 - wz0)), g_top),
            local_to_px(wx0, g_top),
        ]
        if glass_type == "LAMINATED" and occ_state in (4, 6, 9, 12):
            # 夹层玻璃蛛网裂纹（只裂不穿！）
            draw.polygon(g_poly, fill=(148, 163, 184, 130), outline=(252, 165, 165, 240))
            gc = local_to_px((wx0 + wx1) * 0.5, wz0 + glass_h * 0.5)
            for k in range(10):
                ang = k * (2.0 * math.pi / 10.0) + 0.2
                r_cr = scale * (0.14 + (k % 3) * 0.05)
                draw.line([gc, (gc[0] + math.cos(ang) * r_cr, gc[1] + math.sin(ang) * r_cr)],
                          fill=(248, 250, 252, 235), width=2)
            draw.ellipse([gc[0] - 12, gc[1] - 12, gc[0] + 12, gc[1] + 12], outline=(255, 255, 255, 220), width=2)
        else:
            g_fill = (125, 211, 252, 92) if not win_jammed else (255, 59, 78, 105)
            g_out = (186, 230, 253, 210) if not win_jammed else (255, 95, 109, 245)
            draw.polygon(g_poly, fill=g_fill, outline=g_out)
    else:
        # 车窗已打开/击碎：绘出青绿色“生门畅通”开口虚线边框
        open_poly = [
            local_to_px(wx0, wz0), local_to_px(wx1, wz0),
            local_to_px(wx1 - 0.18, wz1), local_to_px(wx0, wz1),
        ]
        draw.polygon(open_poly, outline=(52, 211, 153, 225), width=2)

    # 后侧窗玻璃
    rx0, rz0, rx1, rz1 = REAR_WIN_RECT
    r_poly = [
        local_to_px(rx0, rz0), local_to_px(rx1, rz0),
        local_to_px(rx1, rz1), local_to_px(rx0 + 0.18, rz1),
    ]
    if is_kids_mode and win_open > 0.7:
        draw.polygon(r_poly, outline=(52, 211, 153, 225), width=2)
    else:
        draw.polygon(r_poly, fill=(125, 211, 252, 72), outline=(148, 210, 240, 175))

    # 车轮（前后轮，暗蓝胎面 + 发光青轮毂）
    wheel_r = max(10, int(scale * 0.31))
    for wx_c in (-1.44, 1.42):
        wc = local_to_px(wx_c, 0.30)
        draw.ellipse([wc[0] - wheel_r, wc[1] - wheel_r, wc[0] + wheel_r, wc[1] + wheel_r],
                     fill=(10, 18, 28, 245), outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 210), width=3)
        ir = int(wheel_r * 0.52)
        draw.ellipse([wc[0] - ir, wc[1] - ir, wc[0] + ir, wc[1] + ir],
                     outline=(148, 195, 230, 190), width=2)

    # 车身外轮廓双层发光主线框
    line_w = max(3, int(scale * 0.032))
    draw.polygon(body_px, outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 250), width=line_w)

    # ------------------------------------------------------------------
    # 6) 水面发光高光波纹线 + 窗沿水位红线标尺 (WINDOW SILL)
    # ------------------------------------------------------------------
    draw.line(wave_pts, fill=(103, 232, 249, 245), width=max(3, int(scale * 0.03)))
    if show_sill_line:
        p_sill = local_to_px(0.18, Z_WIN_BOT)
        sill_y = p_sill[1]
        # 绘制细虚线标记前侧窗下沿基准高程
        dash_col = (255, 80, 96, 210) if sill_y >= water_y_px else (250, 204, 21, 170)
        for dx in range(int(p_sill[0] - scale * 1.45), int(p_sill[0] + scale * 1.65), 18):
            draw.line([(dx, sill_y), (dx + 9, sill_y)], fill=dash_col, width=2)

    # ------------------------------------------------------------------
    # 7) 随静水压力变粗变亮的成排猩红水压箭头 (#FF3B4E)
    # ------------------------------------------------------------------
    door_center_px = local_to_px(0.35, 0.72)
    win_center_px = local_to_px(0.32, 1.12)
    if show_pressure_arrows and door_load > 12.0:
        # 压力归一化强度 [0, 1]（0 -> 260kg 饱和，越高压越粗越亮）
        inten = min(1.0, door_load / 210.0)
        n_arrows = 3 if door_load < 80 else (4 if door_load < 150 else 5)
        for ai in range(n_arrows):
            frac_z = 0.12 + 0.80 * (ai / max(1, n_arrows - 1))
            # 越接近门槛底部静水压越大，箭头越长越粗（三角形水压分布！）
            depth_weight = 1.15 - 0.55 * frac_z
            target_pt = local_to_px(0.86, Z_SILL + 0.82 * frac_z)
            # 仅在水面以下的箭头才绘制
            if target_pt[1] < water_y_px - 2:
                continue
            arr_len = scale * (0.28 + 0.65 * inten) * depth_weight
            arr_w = max(3, int((3.0 + 6.0 * inten) * (0.85 + 0.35 * depth_weight)))
            if cover_mode:
                arr_len *= 1.35
                arr_w = max(arr_w, 8)
            alpha = int(175 + 80 * inten)
            # 箭头从右侧指向前门外板，或按车体左侧视口指向车门中心
            x1 = target_pt[0] + 6
            x0 = x1 + arr_len
            y_pos = target_pt[1]
            draw_arrow_thick(
                draw,
                x0,
                y_pos,
                x1,
                y_pos,
                color=(255, 59, 78, alpha),
                width=arr_w,
                head_len=max(12.0, arr_w * 2.2),
                head_w=max(8.0, arr_w * 1.45),
            )

    # 合成至目标画布
    canvas_rgba.alpha_composite(layer, (vx0, vy0))

    return {
        "door_center": (vx0 + door_center_px[0], vy0 + door_center_px[1]),
        "win_center": (vx0 + win_center_px[0], vy0 + win_center_px[1]),
        "water_y": (vx0 + car_cx_px, vy0 + water_y_px),
        "car_center": (vx0 + car_cx_px, vy0 + water_y_px + vis_draft * scale * 0.5),
    }
