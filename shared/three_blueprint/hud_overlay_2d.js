/**
 * Kevin造物局 · 屏幕空间 2D 纯母语大字 HUD 底座 (hud_overlay_2d.js)
 * 适用范围：EP08+ 正式工程底座 (_episode_template/l2_3d_engine/)
 *
 * 严格落实以下 2 项精修规范：
 * - 精修③｜彻底清除中文版多余英文残留：
 *   * 中文版严禁出现 OVERVIEW、CRITICAL 等非白名单英文词，右上角仅用白名单 "REC CAM-01"；
 *   * 与 auto_qc_master.py 的 check_zh_ui_purity() 规则 100% 兼容；
 *   * 英文版 0 CJK 中文残留，连接符统一使用 ">>"（禁用缺字 Unicode 箭头）。
 * - 精修④｜放大移动端易读字号 + 严格预留底部安全带：
 *   * 右侧遥测小标题与方向盘转角读数整体放大 +20%，确保 260px 手机双列小窗清晰可辨；
 *   * 屏幕底部 y >= 85% 保持绝对净空（2560x1440 下严格避让 y=1295~1309px 隔离带与硬字幕区）；
 *   * 3D 主角仅保留极简单号签（如 #120），彻底杜绝 3D 空间歪斜小字框。
 */

import * as THREE from 'three';

function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

export const HUD_STRINGS = Object.freeze({
  zh: {
    badge: '3D 战术蓝图',
    camTag: 'REC CAM-01',
    statusCruise: '120号车 · 高速巡航',
    statusBlowout: '120号车 · 左前轮爆胎',
    statusHardBrake: pct => `踩死重刹 · 后轴卸荷 -${pct}%`,
    statusRollover: '侧倾失控触发翻车',
    lblSpeed: '实时车速',
    lblYawRate: '横摆角速度',
    lblRoll: '车身侧倾角',
    lblCockpit: '驾驶舱输入',
    brakeHard: '重刹踩死',
    brakeLight: '轻踩刹车',
    brakeOff: '未踩刹车',
  },
  en: {
    badge: '3D BLUEPRINT',
    camTag: 'REC CAM-01',
    statusCruise: '#120 >> 120 KM/H CRUISE',
    statusBlowout: '#120 >> FRONT-LEFT BLOWOUT',
    statusHardBrake: pct => `HARD BRAKE >> REAR UNLOAD -${pct}%`,
    statusRollover: 'ROLLOVER TRIGGERED',
    lblSpeed: 'SPEED',
    lblYawRate: 'YAW RATE',
    lblRoll: 'BODY ROLL',
    lblCockpit: 'COCKPIT INPUT',
    brakeHard: 'HARD BRAKE',
    brakeLight: 'LIGHT BRAKE',
    brakeOff: 'OFF BRAKE',
  },
});

/**
 * 导出全部静态文案列表，供 render_3d_blueprint.py 送入 auto_qc_master.check_zh_ui_purity() 与 0 CJK 校验。
 */
export function getHudStaticTexts(lang = 'zh') {
  const s = HUD_STRINGS[lang === 'en' ? 'en' : 'zh'];
  return {
    badge: s.badge,
    camTag: s.camTag,
    statusCruise: s.statusCruise,
    statusBlowout: s.statusBlowout,
    statusHardBrake: s.statusHardBrake('31.5'),
    statusRollover: s.statusRollover,
    lblSpeed: s.lblSpeed,
    lblYawRate: s.lblYawRate,
    lblRoll: s.lblRoll,
    lblCockpit: s.lblCockpit,
    brakeHard: s.brakeHard,
    brakeLight: s.brakeLight,
    brakeOff: s.brakeOff,
  };
}

export class HudOverlay2D {
  constructor(canvasEl, { lang = 'zh', customBadge = null } = {}) {
    this.canvas = canvasEl;
    this.ctx = canvasEl.getContext('2d');
    this.lang = lang === 'en' ? 'en' : 'zh';
    this.customBadge = customBadge;
  }

  setLang(lang) {
    this.lang = lang === 'en' ? 'en' : 'zh';
  }

  resize(width, height) {
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
    }
  }

  draw(frame, meta, camera) {
    const ctx = this.ctx;
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    // 基于 1080p 基准分辨率矢量等比缩放（完美兼容 1920x1080 与 2560x1440 2K！）
    const sc = ch / 1080.0;
    const isEn = this.lang === 'en';
    const S = HUD_STRINGS[this.lang];

    const fontText = isEn
      ? '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif'
      : '"NotoSansSCBoldLocal", "Noto Sans SC", "Microsoft YaHei", sans-serif';
    const fontNum = '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif';

    ctx.clearRect(0, 0, cw, ch);

    const e = frame.ego;
    const tSim = frame.t_sim;
    const hitImp = frame.hit_imp || 0.0;

    // 底部 15% 硬字幕净空红线 (y >= 0.85 * ch 绝对不绘制任何 HUD 元素！)
    const safeMaxY = ch * 0.84;

    // 1) t=5.31s 侧翻瞬间克制的 10% 外圈暗猩红瞬闪（仅外围边缘，绝不发灰污染中心画面）
    if (hitImp > 0.01) {
      const rg = ctx.createRadialGradient(cw * 0.5, ch * 0.48, ch * 0.36, cw * 0.5, ch * 0.48, cw * 0.62);
      rg.addColorStop(0.0, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(0.70, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(1.0, `rgba(215, 22, 56, ${(0.105 * hitImp).toFixed(3)})`);
      ctx.fillStyle = rg;
      ctx.fillRect(0, 0, cw, ch);
    }

    // 2) 仅在 #120 车体正上方绘制极简高对比单号签（无大框、无碎字、不侵底部安全带）
    const worldTop = new THREE.Vector3(
      e.x,
      1.92 + Math.sin(THREE.MathUtils.degToRad(Math.abs(e.roll_deg))) * 0.35,
      e.y
    );
    worldTop.project(camera);
    if (worldTop.z < 1.0) {
      const sx = (worldTop.x * 0.5 + 0.5) * cw;
      const sy = (-worldTop.y * 0.5 + 0.5) * ch - 18 * sc;
      if (sx > 80 * sc && sx < cw - 420 * sc && sy > 96 * sc && sy < safeMaxY - 24 * sc) {
        const heroId = meta.hero_car_id || '#120';
        ctx.save();
        ctx.font = `700 ${Math.round(36 * sc)}px ${fontNum}`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'bottom';
        ctx.lineWidth = 6 * sc;
        ctx.strokeStyle = 'rgba(6, 12, 22, 0.94)';
        ctx.strokeText(heroId, sx, sy);
        ctx.fillStyle = tSim >= meta.t_rollover ? '#FF4D6D' : '#E0F7FF';
        ctx.fillText(heroId, sx, sy);
        // 极简向下指示尖针
        ctx.fillStyle = tSim >= meta.t_rollover ? '#F43F5E' : '#22D3EE';
        ctx.beginPath();
        ctx.moveTo(sx - 7 * sc, sy + 2 * sc);
        ctx.lineTo(sx + 7 * sc, sy + 2 * sc);
        ctx.lineTo(sx, sy + 11 * sc);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
      }
    }

    // 计算真实后轴载荷卸荷百分比
    const rearFz = e.wheel_fz[2] + e.wheel_fz[3];
    const rearUnloadPct = Math.max(0.0, (7134.55 - rearFz) / 7134.55 * 100.0);

    // 3) 左上角：极简版本签 + 顶部超大纯母语核心状态横幅
    const bx = 28 * sc;
    const by = 24 * sc;
    const badgeTxt = this.customBadge || S.badge;
    ctx.save();
    ctx.font = `700 ${Math.round(30 * sc)}px ${fontText}`;
    const bw = ctx.measureText(badgeTxt).width + 62 * sc;
    const bh = 54 * sc;
    roundRectPath(ctx, bx, by, bw, bh, 12 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2.5 * sc;
    ctx.strokeStyle = 'rgba(34, 211, 238, 0.92)';
    ctx.stroke();

    roundRectPath(ctx, bx + 12 * sc, by + 11 * sc, 7 * sc, bh - 22 * sc, 3 * sc);
    ctx.fillStyle = '#22D3EE';
    ctx.fill();
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(badgeTxt, bx + 30 * sc, by + bh * 0.52);

    let statusLine = S.statusCruise;
    let statusCol = '#38BDF8';
    let statusBorder = 'rgba(56, 189, 248, 0.80)';
    let statusBg = 'rgba(8, 18, 34, 0.84)';
    if (tSim >= meta.t_rollover) {
      statusLine = S.statusRollover;
      statusCol = '#FF3B5C';
      statusBorder = 'rgba(244, 63, 94, 0.96)';
      statusBg = 'rgba(40, 10, 20, 0.88)';
    } else if (tSim >= meta.t_brake_start) {
      statusLine = S.statusHardBrake(rearUnloadPct.toFixed(1));
      statusCol = '#FF4D6D';
      statusBorder = 'rgba(244, 63, 94, 0.92)';
      statusBg = 'rgba(34, 10, 20, 0.86)';
    } else if (tSim >= meta.t_blowout) {
      statusLine = S.statusBlowout;
      statusCol = '#FACC15';
      statusBorder = 'rgba(250, 204, 21, 0.92)';
      statusBg = 'rgba(34, 24, 8, 0.86)';
    }

    const sy0 = by + bh + 14 * sc;
    ctx.font = `700 ${Math.round((isEn ? 44 : 52) * sc)}px ${fontText}`;
    const sw = ctx.measureText(statusLine).width + 58 * sc;
    const sh = 84 * sc;
    roundRectPath(ctx, bx, sy0, sw, sh, 14 * sc);
    ctx.fillStyle = statusBg;
    ctx.fill();
    ctx.lineWidth = 3 * sc;
    ctx.strokeStyle = statusBorder;
    ctx.stroke();
    ctx.fillStyle = statusCol;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(statusLine, bx + 28 * sc, sy0 + sh * 0.52);
    ctx.restore();

    // 4) 右侧紧凑透明战术面板（精修④：小标题与方向盘转角放大 +20%，严格锁死 y <= 73% < 85% 硬字幕净空带！）
    const pw = 388 * sc;
    const ph = 724 * sc; // y_max = 24 + 724 = 748 (仅占 69.3% 画面高度，严离 85% 安全带!)
    const px = cw - pw - 28 * sc;
    const py = 24 * sc;

    ctx.save();
    roundRectPath(ctx, px, py, pw, ph, 16 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.80)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(42, 86, 126, 0.80)';
    ctx.stroke();

    // 面板顶栏：精修③ 纯净白名单 "REC CAM-01"（零 OVERVIEW 残留）+ 爆胎计时
    const dtB = tSim - meta.t_blowout;
    const tLbl = dtB >= 0 ? `T +${dtB.toFixed(2)}s` : `T -${Math.abs(dtB).toFixed(2)}s`;
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(px + 24 * sc, py + 30 * sc, 5.5 * sc, 0, Math.PI * 2);
    ctx.fill();

    ctx.font = `700 ${Math.round(22 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.camTag, px + 38 * sc, py + 31 * sc);

    ctx.font = `700 ${Math.round(26 * sc)}px ${fontNum}`;
    ctx.fillStyle = dtB >= 0 ? '#FF4D6D' : '#38BDF8';
    ctx.textAlign = 'right';
    ctx.fillText(tLbl, px + pw - 22 * sc, py + 31 * sc);

    ctx.strokeStyle = 'rgba(42, 82, 118, 0.55)';
    ctx.lineWidth = 1.5 * sc;
    ctx.beginPath();
    ctx.moveTo(px + 18 * sc, py + 56 * sc);
    ctx.lineTo(px + pw - 18 * sc, py + 56 * sc);
    ctx.stroke();

    // 三组遥测卡（小标题放大 +20%: 29px @ 1080p，数字 54px @ 1080p）
    const cards = [
      {
        lbl: S.lblSpeed,
        val: `${e.speed_kmh.toFixed(1)}`,
        unit: 'km/h',
        col: e.speed_kmh >= 100 && tSim >= meta.t_blowout ? '#FF4D6D' : '#FACC15',
        frac: clamp(e.speed_kmh / 125.0, 0, 1),
      },
      {
        lbl: S.lblYawRate,
        val: `${Math.abs(e.yaw_rate_dps).toFixed(1)}`,
        unit: '°/s',
        col: Math.abs(e.yaw_rate_dps) >= 32 ? '#FF4D6D' : (Math.abs(e.yaw_rate_dps) >= 12 ? '#FACC15' : '#22D3EE'),
        frac: clamp(Math.abs(e.yaw_rate_dps) / 95.0, 0, 1),
      },
      {
        lbl: S.lblRoll,
        val: `${Math.abs(e.roll_deg).toFixed(1)}`,
        unit: '°',
        col: Math.abs(e.roll_deg) >= 20 ? '#FF3B5C' : (Math.abs(e.roll_deg) >= 8 ? '#FACC15' : '#38BDF8'),
        frac: clamp(Math.abs(e.roll_deg) / 85.0, 0, 1),
      },
    ];

    let cy = py + 72 * sc;
    const cardH = 132 * sc;
    for (const c of cards) {
      roundRectPath(ctx, px + 18 * sc, cy, pw - 36 * sc, cardH, 12 * sc);
      ctx.fillStyle = 'rgba(13, 24, 42, 0.84)';
      ctx.fill();
      ctx.lineWidth = 1.5 * sc;
      ctx.strokeStyle = 'rgba(44, 82, 120, 0.58)';
      ctx.stroke();

      // 精修④：右侧遥测小标题放大 +20% (29px @ 1080p / 39px @ 1440p)
      ctx.font = `700 ${Math.round((isEn ? 26 : 29) * sc)}px ${fontText}`;
      ctx.fillStyle = '#CBD5E1';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(c.lbl, px + 32 * sc, cy + 12 * sc);

      ctx.font = `700 ${Math.round(54 * sc)}px ${fontNum}`;
      ctx.fillStyle = c.col;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'alphabetic';
      const unitW = (c.unit === 'km/h' ? 74 : (c.unit === '°/s' ? 50 : 28)) * sc;
      ctx.fillText(c.val, px + pw - 32 * sc - unitW, cy + 98 * sc);

      ctx.font = `700 ${Math.round(26 * sc)}px ${fontNum}`;
      ctx.fillStyle = '#94A3B8';
      ctx.fillText(c.unit, px + pw - 30 * sc, cy + 95 * sc);

      const barX = px + 32 * sc, barY = cy + 111 * sc, barW = pw - 64 * sc;
      roundRectPath(ctx, barX, barY, barW, 9 * sc, 4 * sc);
      ctx.fillStyle = 'rgba(8, 15, 26, 0.94)';
      ctx.fill();
      if (c.frac > 0.01) {
        roundRectPath(ctx, barX, barY, Math.max(9 * sc, barW * c.frac), 9 * sc, 4 * sc);
        ctx.fillStyle = c.col;
        ctx.fill();
      }
      cy += cardH + 12 * sc;
    }

    // 底部极简「方向盘实时转角（放大 +20%）+ 刹车红灯」微型驾驶舱图标
    const mcY = cy + 4 * sc;
    const mcH = py + ph - mcY - 18 * sc;
    roundRectPath(ctx, px + 18 * sc, mcY, pw - 36 * sc, mcH, 12 * sc);
    ctx.fillStyle = 'rgba(11, 20, 36, 0.88)';
    ctx.fill();
    ctx.lineWidth = 1.5 * sc;
    ctx.strokeStyle = 'rgba(46, 88, 130, 0.68)';
    ctx.stroke();

    const wcx = px + 98 * sc;
    const wcy = mcY + mcH * 0.44;
    const wr = 48 * sc;
    const swDeg = e.steer_wheel_deg;
    const swRad = THREE.MathUtils.degToRad(swDeg);
    const rimCol = Math.abs(swDeg) > 60 ? '#FF3B5C' : '#22D3EE';

    ctx.strokeStyle = rimCol;
    ctx.lineWidth = 6.5 * sc;
    ctx.beginPath();
    ctx.arc(wcx, wcy, wr, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = '#142640';
    ctx.beginPath();
    ctx.arc(wcx, wcy, 11 * sc, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = rimCol;
    ctx.lineWidth = 2 * sc;
    ctx.stroke();

    ctx.strokeStyle = '#94B8D8';
    ctx.lineWidth = 4.5 * sc;
    for (const baseDeg of [-180, 0, 90]) {
      const ang = THREE.MathUtils.degToRad(baseDeg) + swRad;
      ctx.beginPath();
      ctx.moveTo(wcx, wcy);
      ctx.lineTo(wcx + Math.cos(ang) * (wr - 3 * sc), wcy + Math.sin(ang) * (wr - 3 * sc));
      ctx.stroke();
    }
    const topAng = -Math.PI * 0.5 + swRad;
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(wcx + Math.cos(topAng) * wr, wcy + Math.sin(topAng) * wr, 5.8 * sc, 0, Math.PI * 2);
    ctx.fill();

    // 精修④：方向盘下方转角读数放大 +20% (29px @ 1080p)
    ctx.font = `700 ${Math.round(30 * sc)}px ${fontNum}`;
    ctx.fillStyle = Math.abs(swDeg) > 60 ? '#FF4D6D' : '#F8FAFC';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'bottom';
    ctx.fillText(`${swDeg >= 0 ? '+' : ''}${Math.round(swDeg)}°`, wcx, mcY + mcH - 8 * sc);

    // 右侧刹车红灯指示块
    const brkX = px + 174 * sc;
    const brkW = pw - 174 * sc - 32 * sc;
    const brkOn = e.brake_cmd > 0.12;
    const brkHard = e.brake_cmd > 0.55;

    ctx.font = `700 ${Math.round((isEn ? 24 : 27) * sc)}px ${fontText}`;
    ctx.fillStyle = '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblCockpit, brkX, mcY + 14 * sc);

    const lampY = mcY + 56 * sc;
    roundRectPath(ctx, brkX, lampY, brkW, 60 * sc, 10 * sc);
    ctx.fillStyle = brkHard
      ? 'rgba(244, 48, 82, 0.92)'
      : (brkOn ? 'rgba(245, 158, 11, 0.76)' : 'rgba(22, 34, 52, 0.86)');
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = brkHard ? '#FF8098' : (brkOn ? '#FACC15' : 'rgba(72, 102, 134, 0.65)');
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 26 : 30) * sc)}px ${fontText}`;
    ctx.fillStyle = brkOn ? '#FFFFFF' : '#64748B';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(
      brkHard ? S.brakeHard : (brkOn ? S.brakeLight : S.brakeOff),
      brkX + brkW * 0.5,
      lampY + 31 * sc
    );

    const pBarY = lampY + 72 * sc;
    roundRectPath(ctx, brkX, pBarY, brkW, 13 * sc, 6 * sc);
    ctx.fillStyle = 'rgba(8, 15, 26, 0.94)';
    ctx.fill();
    if (e.brake_cmd > 0.02) {
      roundRectPath(ctx, brkX, pBarY, Math.max(10 * sc, brkW * clamp(e.brake_cmd, 0, 1)), 13 * sc, 6 * sc);
      ctx.fillStyle = '#FF3B5C';
      ctx.fill();
    }
    ctx.restore();
  }
}
