/**
 * EP07《密闭电梯锂电池热失控》L2 3D 专属屏幕空间 2D 纯母语大字 HUD (ep07_hud_2d.js)
 * 严格对齐 _episode_template/l2_3d_engine/hud_overlay_2d.js 光学与语言纯净规范：
 * 1. 中文版严格通过 auto_qc_master.check_zh_ui_purity()，仅保留白名单技术符号，0 括号英文，0 OVERVIEW/CRITICAL；
 * 2. 英文版 0 CJK 中文残留，连接符统一用 ">>"（0 Unicode 易缺字箭头）；
 * 3. 右侧必保模块：实时联动垂直烟层剖面高度仪 (0~2.30m) + 1.55m/0.55m 虚线标尺 + FED 致死剂量条 + 楼层开门倒计时；
 * 4. 所有 HUD 严格止于 y <= 84%（底部 y >= 85% 绝对净空；中文版在 y=1314~1426px 精准烧录原版 ZH SRT，严保 y=1295~1309px 0 入侵）。
 */

import * as THREE from 'three';

function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

export const EP07_HUD_STRINGS = Object.freeze({
  zh: {
    badge: '3D 战术蓝图',
    camTag: 'REC CAM-01',
    heroTag: '1号',
    corridorSign: '安全走廊',
    modelRef: 'MODEL REF: FDNY / UL 2849 / ISO 13571 THERMAL-TOXIC SIM (5.5m3)',
    actS01Hook: '3秒定生死 · 210场热失控仿真',
    actS01Vent: '密闭电梯锂电池泄压冒白烟',
    actS01Ign: '3.14秒轰然爆燃 · 烟温飙升峰值451°C',
    grpA: 'A组 · 本能缩角落干等8F',
    grpAFail: 'A组 7.50秒毒烟失能 · 8F门16.55秒才开',
    grpAStat: '30场测试: 0% 逃生 (全军覆没)',
    grpB: 'B组 · 上前推车扑火',
    grpBFail: 'B组 4.35秒射流正面击倒 (早死2.33秒)',
    grpBJam: '车体卡死电梯门 · 30场22次卡门 / 0%逃生',
    grpC: 'C组 · 拍2F键但直立硬扛 (1.55m)',
    grpCSmoke: '3.60秒 剧毒高温烟层压过口鼻 · 致命窗口',
    grpCFail: '5.37秒射流击倒 · 2F门6.25秒打开',
    grpCMiss: '仅差 0.88 秒 · 73.3%倒在门前 / 0%安全脱险',
    grpD: 'D组 · 拍全近层键 + 背对贴地趴 (0.55m)',
    grpDCrouch: '0.55m 清气呼吸区 · 赢下 +4.5秒黄金生路',
    grpDWin: '7.08秒贴地冲出 · 100%逃生 / 93.3%毫发无伤',
    profileTitle: '垂直烟层剖面 (0~2.30m)',
    lblStand: '1.55m 直立线',
    lblCrouch: '0.55m 贴地线',
    lblSmokeTop: '上层均温',
    lblPeakTag: '峰值451°C',
    lblCleanAir: '下层清气',
    lblGolden: '+4.5秒黄金呼吸差',
    lblFed: 'FED 致死剂量',
    lblIncapTag: '射流核心直击',
    lblToxicFedSub: '毒气累计',
    lblFloor: '当前楼层',
    lblDoorWait: '距开门',
    lblDoorOpen: '门已打开',
    lblDoorJam: '车体卡死门缝',
    cStatTitle: 'C组 30场直立实测结局',
    cStatBars: [
      { lbl: '门前倒地失能', val: '22场 (73.3%)', pct: 73.3, col: '#FF3B5C' },
      { lbl: '重伤踉跄爬出', val: '8场 (26.7%)', pct: 26.7, col: '#FB923C' },
      { lbl: '毫发无伤脱险', val: '0场 (0.0%)', pct: 0.0, col: '#34D399' },
    ],
    summaryTitle: '120场 4组本能逃生率总榜',
    summarySub: '同源30组随机种子 · 仅D组实现100%全员逃生',
    summaryBars: [
      { lbl: 'A组 · 缩角落干等', val: '0.0%', pct: 0.0, col: '#BE123C' },
      { lbl: 'B组 · 上前推车卡门', val: '0.0%', pct: 0.0, col: '#F43F5E' },
      { lbl: 'C组 · 拍2F键直立硬扛', val: '26.7%', pct: 26.7, col: '#FB923C' },
      { lbl: 'D组 · 拍近层+背对贴地', val: '100%', pct: 100.0, col: '#34D399' },
    ],
    cliffTitle: '90场「反应延迟断崖」物理实测',
    cliffSub: '同样执行D组最优动作 · 犹豫3秒电梯越站直冲4F，逃生率暴跌 93.3%',
    cliffBars: [
      { lbl: '1秒内动手', sub: '稳停2F · 开门6.22秒', val: '100%', pct: 100.0, col: '#34D399' },
      { lbl: '犹豫3秒掏手机', sub: '越站冲4F · 开门9.67秒', val: '6.7%', pct: 6.7, col: '#F43F5E' },
      { lbl: '拖延至5秒', sub: '越站5F+ · 彻底归零', val: '0.0%', pct: 0.0, col: '#BE123C' },
    ],
    cliffDropTag: '暴跌 -93.3%',
    mantraMain: '拍近层 · 背对趴',
    mantraSub: '闻到刺鼻甜味或看见白烟 >> 第一秒立刻动手',
  },
  en: {
    badge: '3D BLUEPRINT',
    camTag: 'REC CAM-01',
    heroTag: '#01',
    corridorSign: 'CORRIDOR EXIT',
    modelRef: 'MODEL REF: FDNY / UL 2849 / ISO 13571 THERMAL-TOXIC SIM (5.5m3)',
    actS01Hook: '3 SECONDS TO SURVIVE >> 210 RUNS',
    actS01Vent: 'ELEVATOR E-BIKE BATTERY VENTING SMOKE',
    actS01Ign: '3.14s THERMAL RUNAWAY >> PEAK 451 C SMOKE',
    grpA: 'GROUP A >> CORNER WAIT FOR FLOOR 8',
    grpAFail: 'INCAPACITATED AT 7.50s >> 8F OPENS 16.55s',
    grpAStat: '30 RUNS: 0% SURVIVED',
    grpB: 'GROUP B >> FIGHT FIRE OR DRAG E-BIKE',
    grpBFail: 'HIT BY JET CORE AT 4.35s (2.33s FASTER)',
    grpBJam: 'SENSOR ALERT: BIKE JAMS DOOR! 22/30 JAMS',
    grpC: 'GROUP C >> MASH 2F BUT STAND AT 1.55m',
    grpCSmoke: '3.60s SUPERHEATED TOXIC SMOKE ENGULFS HEAD',
    grpCFail: 'JET CORE HIT AT 5.37s >> 2F OPENS 6.25s',
    grpCMiss: 'MISSED BY 0.88s >> 73.3% COLLAPSED / 0% CLEAN',
    grpD: 'GROUP D >> MASH NEAR FLOORS + DROP TO 0.55m',
    grpDCrouch: '0.55m CLEAN AIR >> +4.5s GOLDEN WINDOW',
    grpDWin: 'ESCAPED AT 7.08s >> 100% SURVIVED / 93.3% CLEAN',
    profileTitle: 'VERTICAL SMOKE PROFILE',
    lblStand: '1.55m STAND',
    lblCrouch: '0.55m CROUCH',
    lblSmokeTop: 'UPPER AVG',
    lblPeakTag: 'PEAK 451 C',
    lblCleanAir: 'CLEAN AIR',
    lblGolden: '+4.5s GOLDEN WINDOW',
    lblFed: 'FED LETHAL DOSE',
    lblIncapTag: 'JET CORE HIT',
    lblToxicFedSub: 'TOXIC',
    lblFloor: 'FLOOR',
    lblDoorWait: 'DOOR IN',
    lblDoorOpen: 'DOOR OPEN',
    lblDoorJam: 'DOOR JAMMED',
    cStatTitle: 'GROUP C: 30 UPRIGHT RUNS',
    cStatBars: [
      { lbl: 'COLLAPSED AT DOOR', val: '22 (73.3%)', pct: 73.3, col: '#FF3B5C' },
      { lbl: 'INJURED ESCAPE', val: '8 (26.7%)', pct: 26.7, col: '#FB923C' },
      { lbl: 'CLEAN ESCAPE', val: '0 (0.0%)', pct: 0.0, col: '#34D399' },
    ],
    summaryTitle: '120-RUN 4-STRATEGY SURVIVAL BOARD',
    summarySub: '30 MATCHED SEEDS EACH >> ONLY GROUP D HITS 100% ESCAPE',
    summaryBars: [
      { lbl: 'GROUP A >> CORNER WAIT', val: '0.0%', pct: 0.0, col: '#BE123C' },
      { lbl: 'GROUP B >> PUSH E-BIKE', val: '0.0%', pct: 0.0, col: '#F43F5E' },
      { lbl: 'GROUP C >> STAND AT 1.55m', val: '26.7%', pct: 26.7, col: '#FB923C' },
      { lbl: 'GROUP D >> DROP TO 0.55m', val: '100%', pct: 100.0, col: '#34D399' },
    ],
    cliffTitle: '90-RUN REACTION DELAY CLIFF',
    cliffSub: 'SAME OPTIMAL GROUP D ACTIONS >> 3s HESITATION OVERSHOOTS TO 4F (-93.3%)',
    cliffBars: [
      { lbl: '1s REACT', sub: 'STOPS 2F | 6.22s', val: '100%', pct: 100.0, col: '#34D399' },
      { lbl: '3s HESITATE', sub: 'OVERSHOOTS 4F | 9.67s', val: '6.7%', pct: 6.7, col: '#F43F5E' },
      { lbl: '5s TOO LATE', sub: 'FLOOR 5+ | ZERO', val: '0.0%', pct: 0.0, col: '#BE123C' },
    ],
    cliffDropTag: '-93.3% CRASH',
    mantraMain: 'MASH >> TURN >> DROP LOW',
    mantraSub: 'SWEET CHEMICAL SMELL OR WHITE SMOKE >> MOVE IN 1 SECOND',
  },
});

export function getEp07HudStaticTexts(lang = 'zh') {
  const s = EP07_HUD_STRINGS[lang === 'en' ? 'en' : 'zh'];
  const flat = {};
  for (const [k, v] of Object.entries(s)) {
    if (Array.isArray(v)) {
      v.forEach((item, idx) => {
        flat[`${k}_${idx}_lbl`] = item.lbl;
        flat[`${k}_${idx}_sub`] = item.sub;
        flat[`${k}_${idx}_val`] = item.val;
      });
    } else {
      flat[k] = v;
    }
  }
  return flat;
}

export class Ep07HudOverlay2D {
  constructor(canvasEl, { lang = 'zh' } = {}) {
    this.canvas = canvasEl;
    this.ctx = canvasEl.getContext('2d');
    this.lang = lang === 'en' ? 'en' : 'zh';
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

  draw(ctxState, camera) {
    const ctx = this.ctx;
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    const sc = ch / 1080.0;
    const isEn = this.lang === 'en';
    const S = EP07_HUD_STRINGS[this.lang];

    const fontText = isEn
      ? '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif'
      : '"NotoSansSCBoldLocal", "Noto Sans SC", "Microsoft YaHei", sans-serif';
    const fontNum = '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif';

    ctx.clearRect(0, 0, cw, ch);

    if (ctxState.hideHud) return;

    const sim = ctxState.sim;
    const hitImp = ctxState.hitImp || 0.0;
    const safeMaxY = ch * 0.845; // 严格保底部 y >= 85% 净空！

    // 1) Hit-Stop 瞬间 10% 外圈暗猩红瞬闪（仅边缘，绝不发灰污染中心）
    if (hitImp > 0.01) {
      const rg = ctx.createRadialGradient(cw * 0.5, ch * 0.46, ch * 0.34, cw * 0.5, ch * 0.46, cw * 0.62);
      rg.addColorStop(0.0, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(0.68, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(1.0, `rgba(220, 24, 58, ${(0.11 * hitImp).toFixed(3)})`);
      ctx.fillStyle = rg;
      ctx.fillRect(0, 0, cw, ch);
    }

    // 2) 3D 主角头顶防压脸高悬引线标牌 (1号 / #01)：标牌抬至头顶 +0.24m，极细垂直引线锚定至 +0.04m，严禁压脸！
    const headTopW = ctxState.heroHeadTopWorld || ctxState.heroHeadWorld;
    if (!ctxState.cliffMode && !ctxState.groupSummaryMode && headTopW) {
      const pAnchorW = headTopW.clone().add(new THREE.Vector3(0, 0.04, 0));
      const pLabelW = headTopW.clone().add(new THREE.Vector3(0, 0.24, 0));
      const pA = pAnchorW.project(camera);
      const pL = pLabelW.project(camera);
      if (pA.z < 1.0 && pL.z < 1.0) {
        const ax = (pA.x * 0.5 + 0.5) * cw;
        const ay = (-pA.y * 0.5 + 0.5) * ch;
        const lx = ax;
        // 保证最小视觉引线长度 >= 26px，无论远近机位绝不压在头面上！
        const ly = Math.min((-pL.y * 0.5 + 0.5) * ch, ay - 26 * sc);
        if (lx > 52 * sc && lx < cw - 440 * sc && ly > 36 * sc && ay < safeMaxY - 12 * sc) {
          ctx.save();
          const tagCol = sim.st === 2 ? '#FF4D6D' : (sim.st === 1 || sim.pos === 3 ? '#34D399' : '#22D3EE');
          // 极细垂直引线 + 锚点微圆点
          ctx.strokeStyle = tagCol;
          ctx.lineWidth = 1.8 * sc;
          ctx.globalAlpha = 0.88;
          ctx.beginPath();
          ctx.moveTo(lx, ly + 4 * sc);
          ctx.lineTo(ax, ay);
          ctx.stroke();

          ctx.fillStyle = tagCol;
          ctx.beginPath();
          ctx.arc(ax, ay, 3.2 * sc, 0, Math.PI * 2);
          ctx.fill();

          ctx.globalAlpha = 1.0;
          ctx.font = `700 ${Math.round(30 * sc)}px ${isEn ? fontNum : fontText}`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'bottom';
          ctx.lineWidth = 5.5 * sc;
          ctx.strokeStyle = 'rgba(6, 12, 22, 0.94)';
          ctx.strokeText(S.heroTag, lx, ly);
          ctx.fillStyle = tagCol;
          ctx.fillText(S.heroTag, lx, ly);
          ctx.restore();
        }
      }
    }

    // 3) 左上角：极简 3D 战术蓝图签 + 核心大字阶段状态栏
    const bx = 28 * sc;
    const by = 22 * sc;
    ctx.save();
    ctx.font = `700 ${Math.round(27 * sc)}px ${fontText}`;
    const bw = ctx.measureText(S.badge).width + 54 * sc;
    const bh = 48 * sc;
    roundRectPath(ctx, bx, by, bw, bh, 11 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2.2 * sc;
    ctx.strokeStyle = 'rgba(34, 211, 238, 0.92)';
    ctx.stroke();
    roundRectPath(ctx, bx + 11 * sc, by + 10 * sc, 6 * sc, bh - 20 * sc, 3 * sc);
    ctx.fillStyle = '#22D3EE';
    ctx.fill();
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.badge, bx + 26 * sc, by + bh * 0.52);

    // 阶段核心大字横幅
    const bannerTxt = ctxState.bannerText || '';
    const bannerCol = ctxState.bannerColor || '#38BDF8';
    if (bannerTxt) {
      const sy0 = by + bh + 12 * sc;
      const bFontSz = Math.round((isEn ? 34 : 40) * sc);
      ctx.font = `700 ${bFontSz}px ${fontText}`;
      const maxBW = cw - 470 * sc;
      const rawW = ctx.measureText(bannerTxt).width + 48 * sc;
      const sw = Math.min(maxBW, rawW);
      const sh = 68 * sc;
      roundRectPath(ctx, bx, sy0, sw, sh, 12 * sc);
      ctx.fillStyle = 'rgba(8, 16, 30, 0.86)';
      ctx.fill();
      ctx.lineWidth = 2.6 * sc;
      ctx.strokeStyle = bannerCol;
      ctx.stroke();
      ctx.fillStyle = bannerCol;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(bannerTxt, bx + 22 * sc, sy0 + sh * 0.52, maxBW - 44 * sc);
    }

    // 冲突/战绩次级提示卡（紧贴状态横幅下方，绝不与主标重复且绝不靠近底部安全带！）
    if (ctxState.calloutText && ctxState.calloutText !== bannerTxt && !ctxState.cliffMode) {
      const cy0 = by + bh + 92 * sc;
      const cCol = ctxState.calloutColor || '#FF4D6D';
      ctx.font = `700 ${Math.round((isEn ? 28 : 33) * sc)}px ${fontText}`;
      const maxCW = cw - 470 * sc;
      const cwBox = Math.min(maxCW, ctx.measureText(ctxState.calloutText).width + 46 * sc);
      const chBox = 56 * sc;
      roundRectPath(ctx, bx, cy0, cwBox, chBox, 11 * sc);
      ctx.fillStyle = cCol === '#34D399' ? 'rgba(10, 48, 42, 0.90)' : 'rgba(56, 12, 24, 0.92)';
      ctx.fill();
      ctx.lineWidth = 2.4 * sc;
      ctx.strokeStyle = cCol;
      ctx.stroke();
      ctx.fillStyle = '#FFFFFF';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(ctxState.calloutText, bx + 22 * sc, cy0 + chBox * 0.52, maxCW - 44 * sc);
    }

    // S02 前 6 秒左下角静默权威印记（严守 y <= 83% 绝不入侵底部 85% 安全带！）
    if (ctxState.showModelRef && !ctxState.cliffMode) {
      const refY = ch * 0.805;
      ctx.font = `700 ${Math.round(18 * sc)}px ${fontNum}`;
      const rw = ctx.measureText(S.modelRef).width + 28 * sc;
      roundRectPath(ctx, bx, refY, rw, 34 * sc, 7 * sc);
      ctx.fillStyle = 'rgba(7, 13, 24, 0.80)';
      ctx.fill();
      ctx.lineWidth = 1.2 * sc;
      ctx.strokeStyle = 'rgba(56, 118, 165, 0.65)';
      ctx.stroke();
      ctx.fillStyle = 'rgba(176, 206, 232, 0.92)';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(S.modelRef, bx + 14 * sc, refY + 17 * sc);
    }
    ctx.restore();

    // 4) 右侧紧凑透明战术面板 / 阶段数据卡（严守 y <= 84% 绝不入侵底部隔离带！）
    if (ctxState.groupSummaryMode) {
      this._drawGroupSummaryOverlay(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState);
    } else if (ctxState.cliffMode) {
      // S04 后半段：前景通透 90 场延迟断崖阶梯对比榜（背景 3D 透明轿厢清晰可见，0 静态死帧！）
      this._drawDelayCliffOverlay(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState);
    } else {
      this._drawRightTacticalPanel(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState);
      if (ctxState.cStatProg > 0.01) {
        this._drawCGroupStatCard(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState.cStatProg);
      }
    }

    // 5) 底部隔离带与中文硬字幕
    //    - 2560x1440 下，y=1295~1309px 对应归一化 0.8993~0.9090，硬锁纯净暗蓝 #070C16 (7,12,22) 保证 0 入侵！
    if (!isEn) {
      const isoY0 = Math.floor(ch * (1294.0 / 1440.0));
      const isoY1 = Math.ceil(ch * (1310.0 / 1440.0));
      ctx.fillStyle = '#070C16';
      ctx.fillRect(0, isoY0, cw, ch - isoY0);
      // 细微分隔装饰线位于 1292px（在隔离带上方，绝不入侵 1295~1309px！）
      ctx.fillStyle = 'rgba(34, 86, 128, 0.55)';
      ctx.fillRect(0, isoY0 - 2, cw, 2);

      const subTxt = ctxState.hardsubText || '';
      if (subTxt) {
        const subTop = ch * (1312.0 / 1440.0);
        const subH = ch - subTop;
        let fz = Math.round((subTxt.length <= 28 ? 50 : (subTxt.length <= 36 ? 44 : 40)) * (ch / 1440.0));
        ctx.save();
        ctx.font = `700 ${fz}px ${fontText}`;
        const maxSubW = cw - 120 * (ch / 1440.0);
        const measured = ctx.measureText(subTxt).width;
        if (measured > maxSubW) {
          fz = Math.max(Math.round(32 * (ch / 1440.0)), Math.floor(fz * (maxSubW / measured)));
          ctx.font = `700 ${fz}px ${fontText}`;
        }
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineWidth = Math.max(3, Math.round(5 * (ch / 1440.0)));
        ctx.strokeStyle = 'rgba(4, 8, 16, 0.96)';
        const cySub = subTop + subH * 0.46;
        ctx.strokeText(subTxt, cw * 0.5, cySub);
        ctx.fillStyle = '#F8FAFC';
        ctx.fillText(subTxt, cw * 0.5, cySub);
        ctx.restore();
      }
    }

    // 6) SOP 2.2 片尾人声落音后 0.5s 干脆淡黑断电（严禁任何预告条/关注尾卡！）
    if (ctxState.fadeOutAlpha > 0.005) {
      ctx.fillStyle = `rgba(0, 0, 0, ${clamp(ctxState.fadeOutAlpha, 0, 1).toFixed(3)})`;
      ctx.fillRect(0, 0, cw, ch);
    }
  }

  _drawRightTacticalPanel(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState) {
    const sim = ctxState.sim;
    const pw = 398 * sc;
    const ph = 772 * sc; // 底沿 y = 22 + 772 = 794 (73.5% < 85% 安全带!)
    const px = cw - pw - 26 * sc;
    const py = 22 * sc;

    ctx.save();
    roundRectPath(ctx, px, py, pw, ph, 16 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.84)';
    ctx.fill();
    ctx.lineWidth = 2.0 * sc;
    ctx.strokeStyle = ctxState.highlightProfile ? 'rgba(52, 211, 153, 0.95)' : 'rgba(42, 88, 130, 0.84)';
    ctx.stroke();

    // 面板顶栏：REC CAM-01 + 仿真时间
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(px + 22 * sc, py + 26 * sc, 5 * sc, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = `700 ${Math.round(21 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.camTag, px + 36 * sc, py + 27 * sc);

    ctx.font = `700 ${Math.round(25 * sc)}px ${fontNum}`;
    ctx.fillStyle = sim.t_sim >= 3.14 ? '#FF4D6D' : '#38BDF8';
    ctx.textAlign = 'right';
    ctx.fillText(`T = ${sim.t_sim.toFixed(2)}s`, px + pw - 20 * sc, py + 27 * sc);

    ctx.strokeStyle = 'rgba(42, 82, 118, 0.58)';
    ctx.lineWidth = 1.4 * sc;
    ctx.beginPath();
    ctx.moveTo(px + 16 * sc, py + 48 * sc);
    ctx.lineTo(px + pw - 16 * sc, py + 48 * sc);
    ctx.stroke();

    // === 必保模块：实时联动垂直烟层剖面高度仪 (0 ~ 2.30m) ===
    const gxTitleY = py + 64 * sc;
    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#22D3EE';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.profileTitle, px + 18 * sc, gxTitleY);

    const bx0 = px + 68 * sc;
    const by0 = py + 84 * sc;
    const bw = pw - 86 * sc;
    const bh = 382 * sc;
    const by1 = by0 + bh;
    const zToY = z => by1 - (clamp(z, 0, 2.30) / 2.30) * bh;

    roundRectPath(ctx, bx0, by0, bw, bh, 10 * sc);
    ctx.fillStyle = 'rgba(11, 22, 38, 0.94)';
    ctx.fill();
    ctx.lineWidth = 1.8 * sc;
    ctx.strokeStyle = 'rgba(56, 136, 186, 0.78)';
    ctx.stroke();

    // 左侧高度标尺
    ctx.font = `700 ${Math.round(16 * sc)}px ${fontNum}`;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (const [zm, col] of [[2.30, '#94A3B8'], [1.55, '#FACC15'], [0.55, '#34D399'], [0.00, '#94A3B8']]) {
      const yy = zToY(zm);
      ctx.fillStyle = col;
      ctx.fillText(`${zm.toFixed(2)}m`, bx0 - 8 * sc, yy);
    }

    // 实时下压猩红体积毒烟层 (2.30m -> z_int)
    const yInt = zToY(sim.zi);
    const heatU = clamp((sim.tu - 45.0) / 400.0, 0, 1);
    if (yInt > by0 + 2) {
      const grad = ctx.createLinearGradient(0, by0, 0, yInt);
      grad.addColorStop(0.0, `rgba(${Math.round(160 + 84 * heatU)}, ${Math.round(90 - 58 * heatU)}, ${Math.round(115 - 45 * heatU)}, ${(0.55 + 0.30 * heatU).toFixed(2)})`);
      grad.addColorStop(1.0, `rgba(${Math.round(145 + 95 * heatU)}, ${Math.round(80 - 45 * heatU)}, ${Math.round(110 - 38 * heatU)}, ${(0.30 + 0.35 * heatU).toFixed(2)})`);
      ctx.fillStyle = grad;
      ctx.fillRect(bx0 + 2 * sc, by0 + 2 * sc, bw - 4 * sc, Math.max(0, yInt - by0 - 2 * sc));
      // 发光猩红分界水平线
      ctx.strokeStyle = '#FF6B81';
      ctx.lineWidth = 3.2 * sc;
      ctx.beginPath();
      ctx.moveTo(bx0 + 2 * sc, yInt);
      ctx.lineTo(bx0 + bw - 2 * sc, yInt);
      ctx.stroke();
    }

    // 顶部毒烟实时均温 + 热失控峰值双标（消除口播 450°C 与实时均温打架！）
    const tLabel = sim.t_sim >= 3.14
      ? `${S.lblSmokeTop} ${Math.round(sim.tu)}${isEn ? ' C' : '°C'} · ${S.lblPeakTag}`
      : `${S.lblSmokeTop} ${Math.round(sim.tu)}${isEn ? ' C' : '°C'}`;
    ctx.font = `700 ${Math.round((isEn ? 17 : 19) * sc)}px ${fontText}`;
    roundRectPath(ctx, bx0 + 8 * sc, by0 + 10 * sc, bw - 16 * sc, 36 * sc, 7 * sc);
    ctx.fillStyle = 'rgba(28, 10, 18, 0.86)';
    ctx.fill();
    ctx.fillStyle = sim.tu >= 150 || sim.t_sim >= 3.14 ? '#FACC15' : '#FCA5A5';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(tLabel, bx0 + bw * 0.5, by0 + 28 * sc, bw - 26 * sc);

    // 1.55m 直立线 & 0.55m 低姿贴地线（虚线）
    const y155 = zToY(1.55);
    const y055 = zToY(0.55);
    const standHit = sim.zi <= 1.55;
    const lowHit = sim.zi <= 0.55;

    ctx.save();
    ctx.setLineDash([8 * sc, 6 * sc]);
    ctx.lineWidth = 2.4 * sc;
    ctx.strokeStyle = standHit ? '#FF3B5C' : '#FACC15';
    ctx.beginPath(); ctx.moveTo(bx0 + 4 * sc, y155); ctx.lineTo(bx0 + bw - 4 * sc, y155); ctx.stroke();

    ctx.strokeStyle = lowHit ? '#FF3B5C' : '#34D399';
    ctx.beginPath(); ctx.moveTo(bx0 + 4 * sc, y055); ctx.lineTo(bx0 + bw - 4 * sc, y055); ctx.stroke();
    ctx.restore();

    // 两条标尺文字标注
    ctx.font = `700 ${Math.round((isEn ? 17 : 18) * sc)}px ${fontText}`;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    ctx.fillStyle = standHit ? '#FF6B81' : '#FACC15';
    ctx.fillText(S.lblStand, bx0 + bw - 8 * sc, y155 - 4 * sc);

    ctx.textBaseline = 'top';
    ctx.fillStyle = lowHit ? '#FF6B81' : '#34D399';
    ctx.fillText(S.lblCrouch, bx0 + bw - 8 * sc, y055 + 5 * sc);

    // 黄金呼吸差高亮带 (S04 展示)
    if (ctxState.highlightGolden) {
      ctx.fillStyle = 'rgba(52, 211, 153, 0.20)';
      ctx.fillRect(bx0 + 82 * sc, y155, bw - 92 * sc, y055 - y155);
      roundRectPath(ctx, bx0 + 88 * sc, (y155 + y055) * 0.5 - 18 * sc, bw - 102 * sc, 36 * sc, 7 * sc);
      ctx.fillStyle = 'rgba(10, 56, 48, 0.92)';
      ctx.fill();
      ctx.strokeStyle = '#34D399';
      ctx.lineWidth = 1.6 * sc;
      ctx.stroke();
      ctx.font = `700 ${Math.round((isEn ? 16 : 18) * sc)}px ${fontText}`;
      ctx.fillStyle = '#FFFFFF';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(S.lblGolden, bx0 + 88 * sc + (bw - 102 * sc) * 0.5, (y155 + y055) * 0.5);
    }

    // 内嵌主角垂直高度侧影图标（严格随 sim.zh 在 1.55m 与 0.55m 间平滑移动！）
    const pxMan = bx0 + 42 * sc;
    const yHead = zToY(sim.zh);
    const manCol = sim.st === 2 ? '#FF3B5C' : (sim.zh <= 0.78 ? '#34D399' : '#22D3EE');
    ctx.fillStyle = manCol;
    if (sim.st === 2) {
      roundRectPath(ctx, pxMan - 22 * sc, by1 - 18 * sc, 44 * sc, 14 * sc, 5 * sc);
      ctx.fill();
    } else if (sim.zh <= 0.78) {
      roundRectPath(ctx, pxMan - 16 * sc, yHead + 4 * sc, 32 * sc, Math.max(14 * sc, by1 - yHead - 8 * sc), 8 * sc);
      ctx.fill();
      ctx.beginPath(); ctx.arc(pxMan, yHead, 9 * sc, 0, Math.PI * 2); ctx.fill();
    } else {
      ctx.beginPath(); ctx.arc(pxMan, yHead, 10 * sc, 0, Math.PI * 2); ctx.fill();
      roundRectPath(ctx, pxMan - 11 * sc, yHead + 12 * sc, 22 * sc, Math.max(20 * sc, by1 - yHead - 46 * sc), 6 * sc);
      ctx.fill();
      ctx.strokeStyle = manCol;
      ctx.lineWidth = 5 * sc;
      ctx.beginPath();
      ctx.moveTo(pxMan - 5 * sc, by1 - 36 * sc); ctx.lineTo(pxMan - 7 * sc, by1 - 4 * sc);
      ctx.moveTo(pxMan + 5 * sc, by1 - 36 * sc); ctx.lineTo(pxMan + 7 * sc, by1 - 4 * sc);
      ctx.stroke();
    }

    // === 下方 1：大字跳动 FED 致死剂量进度条（已失能态强制红警，杜绝倒地却亮绿条！） ===
    const fedY = by1 + 18 * sc;
    const fedH = 128 * sc;
    const isIncap = sim.st === 2;
    const fedPct = clamp(sim.ft * 100.0, 0, 100);
    const barFillPct = isIncap ? 100.0 : fedPct;
    const fedCol = (isIncap || fedPct >= 75) ? '#FF3B5C' : (fedPct >= 35 ? '#FACC15' : '#34D399');
    roundRectPath(ctx, px + 18 * sc, fedY, pw - 36 * sc, fedH, 12 * sc);
    ctx.fillStyle = isIncap ? 'rgba(56, 12, 24, 0.90)' : 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.lineWidth = (isIncap ? 2.4 : 1.6) * sc;
    ctx.strokeStyle = (isIncap || fedPct >= 75) ? 'rgba(244, 63, 94, 0.92)' : 'rgba(44, 86, 124, 0.65)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 23 : 25) * sc)}px ${fontText}`;
    ctx.fillStyle = isIncap ? '#FCA5A5' : '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblFed, px + 30 * sc, fedY + 12 * sc);

    if (isIncap && fedPct < 99.0) {
      ctx.font = `700 ${Math.round((isEn ? 23 : 27) * sc)}px ${fontText}`;
      ctx.fillStyle = '#FF4D6D';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(S.lblIncapTag, px + pw - 28 * sc, fedY + 86 * sc);

      ctx.font = `700 ${Math.round((isEn ? 18 : 19) * sc)}px ${fontText}`;
      ctx.fillStyle = '#FCA5A5';
      ctx.textAlign = 'left';
      ctx.fillText(`${S.lblToxicFedSub} ${fedPct.toFixed(0)}%`, px + 30 * sc, fedY + 86 * sc);
    } else {
      ctx.font = `700 ${Math.round(50 * sc)}px ${fontNum}`;
      ctx.fillStyle = fedCol;
      ctx.textAlign = 'right';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(`${fedPct.toFixed(0)}%`, px + pw - 30 * sc, fedY + 90 * sc);
    }

    const fbx = px + 30 * sc, fby = fedY + 102 * sc, fbw = pw - 60 * sc;
    roundRectPath(ctx, fbx, fby, fbw, 13 * sc, 5 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.95)';
    ctx.fill();
    if (barFillPct > 0.8) {
      roundRectPath(ctx, fbx, fby, Math.max(12 * sc, fbw * (barFillPct / 100.0)), 13 * sc, 5 * sc);
      ctx.fillStyle = fedCol;
      ctx.fill();
    }

    // === 下方 2：电梯当前楼层 + 距开门倒计时 ===
    const flY = fedY + fedH + 14 * sc;
    const flH = py + ph - flY - 18 * sc;
    roundRectPath(ctx, px + 18 * sc, flY, pw - 36 * sc, flH, 12 * sc);
    ctx.fillStyle = 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.lineWidth = 1.6 * sc;
    ctx.strokeStyle = 'rgba(44, 86, 124, 0.65)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 21 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblFloor, px + 30 * sc, flY + 12 * sc);

    ctx.font = `700 ${Math.round(40 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#FACC15';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'bottom';
    ctx.fillText(`${sim.fl.toFixed(1)}F >> ${sim.stopFloor}F`, px + 30 * sc, flY + flH - 12 * sc);

    // 右侧距开门状态
    let doorStr = '';
    let doorCol = '#38BDF8';
    if (sim.doorJammed && sim.t_sim >= 2.8) {
      doorStr = S.lblDoorJam;
      doorCol = '#FF3B5C';
    } else if (sim.doorPassT > 0 && sim.t_sim < sim.doorPassT) {
      doorStr = `${S.lblDoorWait} ${(sim.doorPassT - sim.t_sim).toFixed(1)}s`;
      doorCol = '#FACC15';
    } else if (sim.doorPassT > 0) {
      doorStr = S.lblDoorOpen;
      doorCol = '#34D399';
    }
    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = doorCol;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'top';
    ctx.fillText(doorStr, px + pw - 28 * sc, flY + 14 * sc);

    ctx.restore();
  }

  _drawCGroupStatCard(ctx, cw, ch, sc, isEn, S, fontText, fontNum, prog) {
    // S03 倒地后门开段左下角紧凑 30 场实测分布卡（严格压在 y <= 82% 安全区内，彻底消除 17s 视觉空转！）
    const p = clamp(prog, 0, 1);
    const cardW = 480 * sc;
    const cardH = 216 * sc;
    const cx0 = 28 * sc;
    const cy0 = ch * 0.825 - cardH;

    ctx.save();
    ctx.globalAlpha = Math.min(1, p * 2.2);
    roundRectPath(ctx, cx0, cy0, cardW, cardH, 14 * sc);
    ctx.fillStyle = 'rgba(8, 15, 28, 0.88)';
    ctx.fill();
    ctx.lineWidth = 2.0 * sc;
    ctx.strokeStyle = 'rgba(244, 63, 94, 0.82)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#FCA5A5';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.cStatTitle, cx0 + 20 * sc, cy0 + 14 * sc);

    const bars = S.cStatBars || [];
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const ry = cy0 + 56 * sc + i * 50 * sc;
      const bwMax = cardW - 40 * sc;
      const anim = clamp((p - i * 0.14) / 0.35, 0, 1);
      ctx.font = `700 ${Math.round((isEn ? 18 : 20) * sc)}px ${fontText}`;
      ctx.fillStyle = '#F8FAFC';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(b.lbl, cx0 + 20 * sc, ry);

      ctx.font = `700 ${Math.round((isEn ? 18 : 20) * sc)}px ${fontNum}`;
      ctx.fillStyle = b.col;
      ctx.textAlign = 'right';
      ctx.fillText(b.val, cx0 + cardW - 20 * sc, ry);

      const byBar = ry + 26 * sc;
      roundRectPath(ctx, cx0 + 20 * sc, byBar, bwMax, 11 * sc, 5 * sc);
      ctx.fillStyle = 'rgba(15, 28, 46, 0.95)';
      ctx.fill();
      if (b.pct > 0 && anim > 0.01) {
        roundRectPath(ctx, cx0 + 20 * sc, byBar, Math.max(10 * sc, bwMax * (b.pct / 100.0) * anim), 11 * sc, 5 * sc);
        ctx.fillStyle = b.col;
        ctx.fill();
      }
    }
    ctx.restore();
  }

  _drawGroupSummaryOverlay(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState) {
    // S04 120 场 4 组本能逃生率总榜（高通透玻璃卡，背景 3D 透明火海清晰可见！）
    const mx = 140 * sc;
    const my = 166 * sc;
    const mw = cw - 280 * sc;
    const mh = ch * 0.83 - my;
    const prog = clamp(ctxState.summaryProg || 0, 0, 1);

    ctx.save();
    roundRectPath(ctx, mx, my, mw, mh, 20 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.68)';
    ctx.fill();
    ctx.lineWidth = 2.4 * sc;
    ctx.strokeStyle = 'rgba(52, 211, 153, 0.78)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 38 : 42) * sc)}px ${fontText}`;
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText(S.summaryTitle, cw * 0.5, my + 26 * sc);

    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#6EE7B7';
    ctx.fillText(S.summarySub, cw * 0.5, my + 80 * sc);

    const bars = S.summaryBars || [];
    const rowH = (mh - 150 * sc) / Math.max(1, bars.length);
    const barX = mx + (isEn ? 410 : 370) * sc;
    const barMaxW = mw - (isEn ? 580 : 540) * sc;

    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const ry = my + 132 * sc + i * rowH;
      const anim = clamp((prog - i * 0.12) / 0.35, 0, 1);

      ctx.font = `700 ${Math.round((isEn ? 25 : 28) * sc)}px ${fontText}`;
      ctx.fillStyle = i === 3 ? '#34D399' : '#E2E8F0';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(b.lbl, barX - 24 * sc, ry + rowH * 0.42);

      const bh = 38 * sc;
      const by0 = ry + rowH * 0.42 - bh * 0.5;
      roundRectPath(ctx, barX, by0, barMaxW, bh, 9 * sc);
      ctx.fillStyle = 'rgba(13, 24, 42, 0.88)';
      ctx.fill();
      ctx.lineWidth = 1.6 * sc;
      ctx.strokeStyle = 'rgba(56, 118, 165, 0.55)';
      ctx.stroke();

      const fillW = b.pct > 0 ? Math.max(14 * sc, barMaxW * (b.pct / 100.0) * anim) : (10 * sc * anim);
      if (fillW > 1) {
        roundRectPath(ctx, barX, by0, fillW, bh, 9 * sc);
        ctx.fillStyle = b.col;
        ctx.fill();
      }

      ctx.font = `700 ${Math.round(36 * sc)}px ${fontNum}`;
      ctx.fillStyle = b.pct >= 90 ? '#34D399' : (b.pct > 0 ? '#FB923C' : '#FCA5A5');
      ctx.textAlign = 'left';
      ctx.fillText(b.val, barX + barMaxW + 22 * sc, ry + rowH * 0.42);
    }
    ctx.restore();
  }

  _drawDelayCliffOverlay(ctx, cw, ch, sc, isEn, S, fontText, fontNum, ctxState) {
    // 高通透战情室玻璃面板（背景 3D 透明电梯火海清晰可见，0 死板黑幕感！）
    const mx = 110 * sc;
    const my = 158 * sc;
    const mw = cw - 220 * sc;
    const mh = ch * 0.835 - my; // 底沿严格锁定 y = 83.5% < 85% 安全带!

    ctx.save();
    roundRectPath(ctx, mx, my, mw, mh, 20 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.66)';
    ctx.fill();
    ctx.lineWidth = 2.4 * sc;
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.78)';
    ctx.stroke();

    // 标题与副标
    ctx.font = `700 ${Math.round((isEn ? 38 : 42) * sc)}px ${fontText}`;
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText(S.cliffTitle, cw * 0.5, my + 24 * sc);

    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#FCA5A5';
    ctx.fillText(S.cliffSub, cw * 0.5, my + 78 * sc);

    // 阶梯柱状图区域
    const prog = clamp(ctxState.cliffProg || 0, 0, 1);
    const baseY = my + mh - (ctxState.showMantra ? 200 : 122) * sc;
    const maxH = (ctxState.showMantra ? 255 : 320) * sc;
    const colXs = [cw * 0.28, cw * 0.50, cw * 0.72];
    const barW = 190 * sc;

    // 水平参考线
    ctx.strokeStyle = 'rgba(42, 74, 110, 0.55)';
    ctx.lineWidth = 1.4 * sc;
    for (const p of [0, 50, 100]) {
      const yy = baseY - (maxH * p) / 100.0;
      ctx.beginPath(); ctx.moveTo(mx + 80 * sc, yy); ctx.lineTo(mx + mw - 80 * sc, yy); ctx.stroke();
    }

    const visArr = [
      clamp(prog / 0.22, 0, 1),
      ctxState.show3s ? clamp((prog - 0.22) / 0.25, 0, 1) : 0,
      ctxState.show5s ? clamp((prog - 0.52) / 0.20, 0, 1) : 0,
    ];
    const tops = [];
    for (let i = 0; i < 3; i++) {
      const b = S.cliffBars[i];
      const v = visArr[i];
      if (v <= 0.01) continue;
      const bh = Math.max(12 * sc, maxH * (b.pct / 100.0) * v);
      const bx0 = colXs[i] - barW * 0.5;
      const by0 = baseY - bh;
      roundRectPath(ctx, bx0, by0, barW, bh, 10 * sc);
      ctx.fillStyle = b.col;
      ctx.fill();
      ctx.lineWidth = 2.2 * sc;
      ctx.strokeStyle = 'rgba(248, 250, 252, 0.85)';
      ctx.stroke();

      ctx.font = `700 ${Math.round(52 * sc)}px ${fontNum}`;
      ctx.fillStyle = b.pct > 0 ? b.col : '#FCA5A5';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(b.val, colXs[i] + (i === 1 ? 26 * sc : 0), by0 - 8 * sc);

      ctx.font = `700 ${Math.round((isEn ? 26 : 29) * sc)}px ${fontText}`;
      ctx.fillStyle = '#F8FAFC';
      ctx.textBaseline = 'top';
      ctx.fillText(b.lbl, colXs[i], baseY + 12 * sc);

      ctx.font = `700 ${Math.round((isEn ? 21 : 23) * sc)}px ${fontText}`;
      ctx.fillStyle = '#CBD5E1';
      ctx.fillText(b.sub, colXs[i], baseY + 48 * sc);
      tops.push({ x: colXs[i], y: by0 });
    }

    // 暴跌红折线（避开 6.7% 数字，0 压字！）
    if (tops.length >= 2) {
      const p0 = { x: tops[0].x + 76 * sc, y: tops[0].y + 18 * sc };
      const p1 = { x: tops[1].x - 76 * sc, y: tops[1].y - 8 * sc };
      ctx.strokeStyle = '#F43F5E';
      ctx.lineWidth = 5 * sc;
      ctx.beginPath(); ctx.moveTo(p0.x, p0.y); ctx.lineTo(p1.x, p1.y); ctx.stroke();

      const lx = (p0.x + p1.x) * 0.5 - 6 * sc;
      const ly = (p0.y + p1.y) * 0.5 - 24 * sc;
      ctx.font = `700 ${Math.round(26 * sc)}px ${fontText}`;
      const tw = ctx.measureText(S.cliffDropTag).width + 38 * sc;
      roundRectPath(ctx, lx - tw * 0.5, ly - 24 * sc, tw, 48 * sc, 10 * sc);
      ctx.fillStyle = 'rgba(148, 16, 40, 0.96)';
      ctx.fill();
      ctx.strokeStyle = '#FACC15';
      ctx.lineWidth = 2.4 * sc;
      ctx.stroke();
      ctx.fillStyle = '#FACC15';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(S.cliffDropTag, lx, ly);
    }

    // 6 字保命口诀金框（仅口播末句高亮弹出，绝无预告条/关注尾卡！）
    if (ctxState.showMantra) {
      const boxY = my + mh - 120 * sc;
      const boxW = Math.min(mw - 120 * sc, 920 * sc);
      const boxX = cw * 0.5 - boxW * 0.5;
      roundRectPath(ctx, boxX, boxY, boxW, 68 * sc, 14 * sc);
      ctx.fillStyle = 'rgba(16, 52, 46, 0.94)';
      ctx.fill();
      ctx.lineWidth = 3 * sc;
      ctx.strokeStyle = '#FACC15';
      ctx.stroke();
      ctx.font = `700 ${Math.round((isEn ? 38 : 44) * sc)}px ${fontText}`;
      ctx.fillStyle = '#FACC15';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(S.mantraMain, cw * 0.5, boxY + 35 * sc);

      ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
      ctx.fillStyle = '#22D3EE';
      ctx.textBaseline = 'top';
      ctx.fillText(S.mantraSub, cw * 0.5, boxY + 76 * sc);
    }

    ctx.restore();
  }
}
