/**
 * EP06《高速 120km/h 突发爆胎 3 秒生死线》L2 3D 屏幕空间 2D 纯母语大字 HUD
 * (l2_3d_remaster/ep06_hud_2d.js)
 *
 * 严格遵循底座与 SOP 2.2/2.3 红线：
 * 1. 引用并继承 _episode_template/l2_3d_engine/hud_overlay_2d.js 的字号放大 (+20%) 与视觉规范；
 * 2. 中文版 100% 通过 auto_qc_master.check_zh_ui_purity()（0 OVERVIEW / 0 CRITICAL / 0 多余英文）；
 * 3. 英文版 0 CJK 中文残留，连接符统一用 ">>"（0 易缺字 Unicode 箭头）；
 * 4. 所有 HUD 与统计卡严控 y <= 84%，底部 y = 85.5%~90% 平滑渐黑、y >= 90% (1295~1440px) 纯净暗带
 *    （中文版仅在 y=1320~1422 烧录原 SRT 硬字幕，隔离带 y=1295~1309px 0 像素入侵；英文版底带 100% 净空）。
 */

import * as THREE from 'three';

function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function smoothstep(x) {
  const t = clamp(x, 0, 1);
  return t * t * (3 - 2 * t);
}

function easeOutCubic(x) {
  const t = clamp(x, 0, 1);
  return 1 - Math.pow(1 - t, 3);
}

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

export const EP06_HUD_TEXTS = Object.freeze({
  zh: {
    camTag: 'REC CAM-01',
    // 各幕版本签（纯中文，无多余英文）
    badgeS01: 'S01 · 3D 绝境开局',
    badgeS02: 'A组 · 左前爆胎重刹',
    badgeS03B: 'B组 · 不刹猛打反盘',
    badgeS03C: 'C组 · 左后轮爆胎',
    badgeS04D: 'D组 · 官方保命铁律',
    badgeBoard: '120场实测终局榜',
    // 动态状态横幅
    stS01Blow: '120号车 · 左前轮瞬间爆胎',
    stS01Spin: '踩死刹车 · 3秒内失控翻车',
    stS02Cruise: '120号车 · 高速 120 km/h 巡航',
    stS02Blow: '左前轮突发爆胎 · 车头向左猛拽',
    stS02Brake: '踩死重刹 · 后轴卸荷 -38.6%',
    stS02Roll: '爆胎 3.31秒 · 侧倾失控翻车',
    stS03BStart: '右脚离刹 · 向右狂打 +76°',
    stS03BLag: '瘪胎响应滞后 · 前0.45秒车头不动',
    stS03BBite: '右前好胎咬地 · 弹弓反向甩尾',
    stS03BCrash: '横跨 5.52m · 67 km/h 撞击左护栏',
    stS03CCalm: '左后轮爆胎 · 第1秒方向盘假稳态',
    stS03CBrake: '轻触刹车 · 后轴防甩尾归零',
    stS03CRoll: '横摆 113.9°/s (2.37倍) · 2.23秒翻车',
    stS04DHold: '双手3/9点稳盘微调 · 右脚离刹',
    stS04DStable: '黄金3秒稳态 · 最大侧滑仅 3.4°',
    stS04DRadar: '车速低于 60 km/h · 扫描右侧盲区',
    stS04DStop: '8.45秒平安停入应急车道 · 零碰撞',
    // S01 反差大字卡
    s01CardSub: '高速 120 km/h 本能踩刹车 · 上百场实测',
    s01CardMain: '90% 3秒失控 · 0% 安全停靠',
    // S02/S03 30场统计锚点
    s02StatTitle: 'A组 30场实测统计',
    s02StatLine: '90.0% 3秒失控 / 53.3% 车流碰撞 / 0.0% 安全停靠',
    s03BStatTitle: 'B组 30场实测统计',
    s03BStatLine: '56.7% 撞护栏 / 43.3% 撞车流 / 0.0% 安全停靠',
    s03CStatTitle: 'C组 30场实测统计',
    s03CStatLine: '96.7% 陀螺侧翻 / 100% 3秒失控 / 0.0% 安全停靠',
    s04DStatTitle: 'D组 30场同台实测',
    s04DStatLine: '90.0% 安全停靠 / 0% 3秒失控 / 仅10%栽在右盲区',
    // 右侧遥测卡（+20% 大字）
    lblSpeed: '实时车速',
    lblYawRate: '横摆角速度',
    lblRoll: '车身侧倾角',
    lblSlip: '车身侧滑角',
    lblCockpit: '驾驶舱输入',
    brakeHard: '重刹踩死',
    brakeLight: '轻踩刹车',
    brakeOff: '未踩刹车',
    hold39Tag: '双手 3/9 点稳盘',
    // S04 120 场终局榜 + 速度断崖 + 胎压自查
    boardTitle: '120 场同台实测终局榜 · 高速 120 km/h 爆胎',
    boardSub: '同批 30 组随机种子 · 四策略安全停靠率与 3 秒失控对比',
    colLeftHdr: '四策略安全停靠率排行 (每组 30 场)',
    rowDLbl: 'D组 · 官方保命铁律 (稳盘离刹滑降)',
    rowDNote: '3秒失控 0% · 仅10%栽在变道未看右盲区',
    rowALbl: 'A组 · 左前爆胎 + 本能重刹',
    rowANote: '3秒失控 90.0% · 53.3% 车流碰撞 · 30.0% 侧翻',
    rowBLbl: 'B组 · 左前爆胎 + 不刹猛打反盘',
    rowBNote: '56.7% 撞护栏 · 43.3% 撞车流 · 全军覆没',
    rowCLbl: 'C组 · 左后爆胎 + 踩刹甩尾',
    rowCNote: '96.7% 陀螺侧翻 · 均横摆 104.2°/s · 3秒全失控',
    colRightHdr: '速度断崖 · 本能重刹事故率 (90场)',
    spd80Note: '侧翻 0% · 安全停靠 26.7%',
    spd100Note: '3秒失控 63.3% · 事故风险翻倍',
    spd120Note: '3秒失控 90.0% · 侧翻飙至 30.0%',
    keyHdr: '3 秒生死线 · 核心物理结论',
    keyL1: '1. 左前重刹：后轴卸荷超三成，车尾直接甩翻',
    keyL2: '2. 猛打反盘：瘪胎滞后 0.45秒，右胎咬地反甩',
    keyL3: '3. 唯一生路：右脚离刹 + 稳盘微调 + 看右盲区',
    tireHdr: '上车前 10 秒 · 轮胎气压自查',
    tireL1: '高速爆胎大半源于长期亏气引发胎壁驻波过热',
    tireL2: '每天上车前绕车瞄一眼四轮气压，防患于未然',
    tireCallout: '胎压自查重点：冷态胎压保持在标准值',
  },
  en: {
    camTag: 'REC CAM-01',
    badgeS01: 'S01 >> 3D IMPACT',
    badgeS02: 'GROUP A >> HARD BRAKE',
    badgeS03B: 'GROUP B >> SNAP OVERSTEER',
    badgeS03C: 'GROUP C >> REAR BLOWOUT',
    badgeS04D: 'GROUP D >> SAFE PROTOCOL',
    badgeBoard: '120-RUN BENCHMARK',
    stS01Blow: '#120 >> FRONT-LEFT TIRE BLOWOUT',
    stS01Spin: 'HARD BRAKE >> SPIN OUT IN 3 SECONDS',
    stS02Cruise: '#120 >> 120 KM/H MIDDLE LANE',
    stS02Blow: 'FRONT-LEFT BLOWOUT >> HARD LEFT DRAG',
    stS02Brake: 'HARD BRAKE >> REAR AXLE UNLOAD -38.6%',
    stS02Roll: '3.31S POST-BLOWOUT >> ROLLOVER TRIGGERED',
    stS03BStart: 'OFF BRAKE >> SHARP +76 DEG RIGHT STEER',
    stS03BLag: 'FLAT-TIRE LAG >> 0.45S NOSE BARELY MOVES',
    stS03BBite: 'RIGHT TIRE BITES >> SNAP OVERSTEER',
    stS03BCrash: '5.52M SNAP >> 67 KM/H GUARDRAIL IMPACT',
    stS03CCalm: 'REAR-LEFT BLOWOUT >> 1ST SEC CALM TRAP',
    stS03CBrake: 'LIGHT BRAKE >> REAR STABILITY VANISHES',
    stS03CRoll: '113.9 DEG/S SPIN (2.37X) >> 2.23S ROLLOVER',
    stS04DHold: 'HANDS 9 & 3 STEADY >> FOOT OFF BRAKE',
    stS04DStable: 'CRITICAL 3S >> MAX SLIP ANGLE 3.4 DEG',
    stS04DRadar: 'BELOW 60 KM/H >> CHECK RIGHT BLIND SPOT',
    stS04DStop: '8.45S SAFE STOP ON SHOULDER >> ZERO HIT',
    s01CardSub: '120 KM/H INSTINCTIVE BRAKING // 100+ RUNS',
    s01CardMain: '90% SPIN OUT IN 3S · 0% SAFE STOP',
    s02StatTitle: 'GROUP A // 30-RUN BENCHMARK',
    s02StatLine: '90.0% 3S LOSS / 53.3% TRAFFIC HIT / 0.0% SAFE STOP',
    s03BStatTitle: 'GROUP B // 30-RUN BENCHMARK',
    s03BStatLine: '56.7% GUARDRAIL / 43.3% TRAFFIC HIT / 0.0% SAFE STOP',
    s03CStatTitle: 'GROUP C // 30-RUN BENCHMARK',
    s03CStatLine: '96.7% ROLLOVER / 100% 3S LOSS / 0.0% SAFE STOP',
    s04DStatTitle: 'GROUP D // 30-RUN BENCHMARK',
    s04DStatLine: '90.0% SAFE STOP / 0% 3S LOSS / 10% BLIND SPOT HIT',
    lblSpeed: 'SPEED',
    lblYawRate: 'YAW RATE',
    lblRoll: 'BODY ROLL',
    lblSlip: 'SLIP ANGLE',
    lblCockpit: 'COCKPIT INPUT',
    brakeHard: 'HARD BRAKE',
    brakeLight: 'LIGHT BRAKE',
    brakeOff: 'OFF BRAKE',
    hold39Tag: 'HANDS AT 9 & 3',
    boardTitle: '120-RUN BENCHMARK >> 120 KM/H TIRE BLOWOUT',
    boardSub: '30 RANDOM SEEDS // SAFE STOP RATE vs 3-SEC LOSS OF CONTROL',
    colLeftHdr: 'SAFE STOP RATE BY PROTOCOL (30 RUNS EACH)',
    rowDLbl: 'GROUP D >> OFFICIAL PROTOCOL (HOLD + OFF BRAKE)',
    rowDNote: '0% 3S LOSS // 10% CRASHED SKIPPING RIGHT BLIND SPOT',
    rowALbl: 'GROUP A >> FRONT BLOWOUT + HARD BRAKE',
    rowANote: '90.0% 3S LOSS // 53.3% TRAFFIC HIT // 30.0% ROLLOVER',
    rowBLbl: 'GROUP B >> FRONT BLOWOUT + PANIC STEER',
    rowBNote: '56.7% GUARDRAIL // 43.3% TRAFFIC HIT // 0% SAFE',
    rowCLbl: 'GROUP C >> REAR BLOWOUT + BRAKE SPIN',
    rowCNote: '96.7% ROLLOVER // 104.2 DEG/S AVG YAW // 100% 3S LOSS',
    colRightHdr: 'SPEED CLIFF >> HARD BRAKE CRASH RATE (90 RUNS)',
    spd80Note: '0% ROLLOVER // 26.7% SAFE STOP',
    spd100Note: '63.3% 3S LOSS // CRASH RISK DOUBLES',
    spd120Note: '90.0% 3S LOSS // ROLLOVER JUMPS TO 30.0%',
    keyHdr: 'THE 3-SECOND RULE >> KEY TAKEAWAY',
    keyL1: '1. HARD BRAKE >> UNLOADS REAR AXLE >30%, TRIGGERS SPIN',
    keyL2: '2. HARD STEER >> 0.45S FLAT LAG TRIGGERS SNAP OVERSTEER',
    keyL3: '3. PROTOCOL >> OFF BRAKE + STEADY HANDS + BLIND SPOT',
    tireHdr: 'PRE-DRIVE CHECK >> TIRE PRESSURE',
    tireL1: 'MOST HIGHWAY BLOWOUTS START WITH UNDERINFLATED TIRES',
    tireL2: 'GLANCE AT ALL FOUR TIRES TOMORROW BEFORE YOU DRIVE',
    tireCallout: 'CHECK TIRE PRESSURE BEFORE HIGHWAY DRIVING',
  },
});

/**
 * 供 Python 渲染器与 auto_qc_master.check_zh_ui_purity() 执行 100% 全量文案预检。
 */
export function getEp06HudStaticTexts(lang = 'zh') {
  return { ...EP06_HUD_TEXTS[lang === 'en' ? 'en' : 'zh'] };
}

export class Ep06HudOverlay2D {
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

  /**
   * 绘制单帧 2D HUD + 底部安全隔离渐变遮罩 + 终局榜 + 断电收尾
   */
  draw(state, meta, camera) {
    const ctx = this.ctx;
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    const sc = ch / 1080.0;
    const isEn = this.lang === 'en';
    const S = EP06_HUD_TEXTS[this.lang];

    const fontText = isEn
      ? '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif'
      : '"NotoSansSCBoldLocal", "Noto Sans SC", "Microsoft YaHei", sans-serif';
    const fontNum = '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif';

    ctx.clearRect(0, 0, cw, ch);

    if (state.hideAllHud) return;

    const e = state.ego;
    const tSim = state.tSim;
    const hitImp = state.hitImp || 0.0;
    const safeMaxY = ch * 0.84;

    // -------------------------------------------------------------------------
    // 0) 底部电影级暗带遮罩：y = 85.2%~89.7% 平滑渐黑，y >= 89.8% (1293~1440px@2K) 锁死纯暗 #070C16
    //    确保中文硬字幕区极致清晰、隔离带 y=1295~1309 0入侵、英文底带 y=1312~1426 0像素违规！
    // -------------------------------------------------------------------------
    const gradY0 = Math.floor(ch * 0.848);
    const solidY0 = Math.floor(ch * 0.896); // 1290px @ 1440p (严格在 1295 之上)
    const botGrad = ctx.createLinearGradient(0, gradY0, 0, solidY0);
    botGrad.addColorStop(0.0, 'rgba(7, 12, 22, 0.0)');
    botGrad.addColorStop(0.55, 'rgba(7, 12, 22, 0.72)');
    botGrad.addColorStop(1.0, 'rgba(7, 12, 22, 1.0)');
    ctx.fillStyle = botGrad;
    ctx.fillRect(0, gradY0, cw, solidY0 - gradY0);
    ctx.fillStyle = '#070C16';
    ctx.fillRect(0, solidY0, cw, ch - solidY0);

    // 极微细战术底界线（放于 y = 89.2% = 1284px @ 1440p，严格在 1295 之上！）
    ctx.strokeStyle = 'rgba(34, 72, 106, 0.42)';
    ctx.lineWidth = Math.max(1, 1.5 * sc);
    ctx.beginPath();
    ctx.moveTo(0, Math.floor(ch * 0.891));
    ctx.lineTo(cw, Math.floor(ch * 0.891));
    ctx.stroke();

    // 1) 暴击 0.12s Hit-Stop 期间：克制的 10% 外圈暗猩红瞬闪（仅作用在安全带之上）
    if (hitImp > 0.01) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, cw, solidY0 - 4);
      ctx.clip();
      const rg = ctx.createRadialGradient(cw * 0.5, ch * 0.44, ch * 0.34, cw * 0.5, ch * 0.44, cw * 0.62);
      rg.addColorStop(0.0, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(0.70, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(1.0, `rgba(215, 22, 56, ${(0.105 * hitImp).toFixed(3)})`);
      ctx.fillStyle = rg;
      ctx.fillRect(0, 0, cw, solidY0);
      ctx.restore();
    }

    // -------------------------------------------------------------------------
    // 分支 A：S04 终局 120 场阶梯榜 + 速度断崖（背景保持 3D 运镜，前景半透明战术层）
    // -------------------------------------------------------------------------
    if (state.boardAlpha > 0.02 || state.tireFocusAlpha > 0.02) {
      if (state.boardAlpha > 0.02) {
        this._drawLeaderboardOverlay(ctx, cw, ch, sc, state, S, fontText, fontNum, isEn);
      }
      // 末尾胎压聚焦提示浮签（在终局榜渐隐后干净露出 3D 轮胎冷青高亮圈）
      if (state.tireFocusAlpha > 0.02) {
        this._drawTireFocusBanner(ctx, cw, ch, sc, state.tireFocusAlpha, S, fontText);
      }
      this._applyFadeOut(ctx, cw, ch, state.fadeOutAlpha);
      return;
    }

    // -------------------------------------------------------------------------
    // 分支 B：S01~S04 3D 实景推演态（车顶单号签 + 左上状态 + 左下锚点/印记 + 右侧大字遥测）
    // -------------------------------------------------------------------------
    // 2) #120 车顶极简单号签（防越界、防入侵底部安全带）
    if (!state.hideHeroTag) {
      const worldTop = new THREE.Vector3(
        e.x,
        1.94 + Math.sin(THREE.MathUtils.degToRad(Math.abs(e.roll_deg))) * 0.35,
        e.y
      );
      worldTop.project(camera);
      if (worldTop.z < 1.0) {
        const sx = (worldTop.x * 0.5 + 0.5) * cw;
        const sy = (-worldTop.y * 0.5 + 0.5) * ch - 18 * sc;
        if (sx > 80 * sc && sx < cw - 420 * sc && sy > 96 * sc && sy < safeMaxY - 26 * sc) {
          const heroId = meta.hero_car_id || '#120';
          const isDanger = state.isCrimsonWire;
          ctx.save();
          ctx.font = `700 ${Math.round(36 * sc)}px ${fontNum}`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'bottom';
          ctx.lineWidth = 6 * sc;
          ctx.strokeStyle = 'rgba(6, 12, 22, 0.94)';
          ctx.strokeText(heroId, sx, sy);
          ctx.fillStyle = isDanger ? '#FF4D6D' : '#E0F7FF';
          ctx.fillText(heroId, sx, sy);
          ctx.fillStyle = isDanger ? '#F43F5E' : '#22D3EE';
          ctx.beginPath();
          ctx.moveTo(sx - 7 * sc, sy + 2 * sc);
          ctx.lineTo(sx + 7 * sc, sy + 2 * sc);
          ctx.lineTo(sx, sy + 11 * sc);
          ctx.closePath();
          ctx.fill();
          ctx.restore();
        }
      }
    }

    // 3) 左上角：版本/幕次签 + 超大纯母语核心状态横幅
    const bx = 28 * sc;
    const by = 24 * sc;
    const badgeTxt = S[state.badgeKey] || S.badgeS02;
    const accentCol = state.accentCol || '#22D3EE';

    ctx.save();
    ctx.font = `700 ${Math.round((isEn ? 28 : 30) * sc)}px ${fontText}`;
    const bw = ctx.measureText(badgeTxt).width + 60 * sc;
    const bh = 54 * sc;
    roundRectPath(ctx, bx, by, bw, bh, 12 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2.5 * sc;
    ctx.strokeStyle = accentCol;
    ctx.stroke();

    roundRectPath(ctx, bx + 12 * sc, by + 11 * sc, 7 * sc, bh - 22 * sc, 3 * sc);
    ctx.fillStyle = accentCol;
    ctx.fill();
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(badgeTxt, bx + 30 * sc, by + bh * 0.52);

    const statusLine = S[state.statusKey] || S.stS02Cruise;
    const statusCol = state.statusCol || '#38BDF8';
    const statusBorder = state.statusBorder || 'rgba(56, 189, 248, 0.85)';
    const statusBg = state.statusBg || 'rgba(8, 18, 34, 0.86)';

    const sy0 = by + bh + 14 * sc;
    let statusFs = (isEn ? 40 : 48) * sc;
    ctx.font = `700 ${Math.round(statusFs)}px ${fontText}`;
    let sw = ctx.measureText(statusLine).width + 54 * sc;
    const maxSw = cw - 460 * sc;
    if (sw > maxSw) {
      statusFs *= (maxSw / sw);
      ctx.font = `700 ${Math.round(statusFs)}px ${fontText}`;
      sw = ctx.measureText(statusLine).width + 50 * sc;
    }
    const sh = 82 * sc;
    roundRectPath(ctx, bx, sy0, sw, sh, 14 * sc);
    ctx.fillStyle = statusBg;
    ctx.fill();
    ctx.lineWidth = 3 * sc;
    ctx.strokeStyle = statusBorder;
    ctx.stroke();
    ctx.fillStyle = statusCol;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(statusLine, bx + 26 * sc, sy0 + sh * 0.52);
    ctx.restore();

    // 4) S01 核心反差大字卡 或 S02/S03/S04 30场统计锚点卡（严格压在 y <= 82% 绝不碰底部安全带！）
    if (state.calloutCard) {
      const card = state.calloutCard;
      const alpha = clamp(card.alpha ?? 1.0, 0, 1);
      if (alpha > 0.02) {
        ctx.save();
        ctx.globalAlpha = alpha;
        const subTxt = S[card.subKey];
        const mainTxt = S[card.mainKey];
        const colMain = card.mainCol || '#FACC15';
        const colBorder = card.borderCol || '#FF3B5C';
        const bgCol = card.bgCol || 'rgba(26, 10, 22, 0.88)';

        const fsSub = Math.round((isEn ? 24 : 27) * sc);
        let fsMain = Math.round((isEn ? (card.big ? 44 : 30) : (card.big ? 50 : 34)) * sc);
        ctx.font = `700 ${fsMain}px ${fontText}`;
        let mw = ctx.measureText(mainTxt).width;
        ctx.font = `700 ${fsSub}px ${fontText}`;
        let sw2 = ctx.measureText(subTxt).width;
        const maxCardW = cw - 470 * sc;
        if (mw + 58 * sc > maxCardW) {
          fsMain = Math.round(fsMain * ((maxCardW - 58 * sc) / mw));
          ctx.font = `700 ${fsMain}px ${fontText}`;
          mw = ctx.measureText(mainTxt).width;
        }
        const cardW = Math.min(maxCardW, Math.max(mw, sw2) + 58 * sc);
        const cardH = (card.big ? 132 : 112) * sc;
        const cx0 = bx;
        // 放在左下角安全带上方 (y = 82.8% - cardH)，与左上角状态条错开，中心 3D 车体绝对不被挡！
        const cy0 = Math.min(safeMaxY - cardH - 18 * sc, ch * 0.825 - cardH);

        roundRectPath(ctx, cx0, cy0, cardW, cardH, 14 * sc);
        ctx.fillStyle = bgCol;
        ctx.fill();
        ctx.lineWidth = 3 * sc;
        ctx.strokeStyle = colBorder;
        ctx.stroke();

        ctx.font = `700 ${fsSub}px ${fontText}`;
        ctx.fillStyle = card.subCol || '#FCA5A5';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText(subTxt, cx0 + 26 * sc, cy0 + 16 * sc);

        ctx.font = `700 ${fsMain}px ${fontText}`;
        ctx.fillStyle = colMain;
        ctx.textBaseline = 'bottom';
        ctx.fillText(mainTxt, cx0 + 26 * sc, cy0 + cardH - 16 * sc);
        ctx.restore();
      }
    }

    // 5) S02 前 6 秒左下角静默权威溯源印记（严格 y <= 84% 绝不越界！）
    if (state.modelRefAlpha > 0.01) {
      ctx.save();
      ctx.globalAlpha = clamp(state.modelRefAlpha, 0, 1);
      const refStr = meta.model_ref || 'MODEL REF: NHTSA TIREWISE / 4-WHEEL YAW-ROLL BLOWOUT DYNAMICS (120 KM/H)';
      ctx.font = `700 ${Math.round(18 * sc)}px ${fontNum}`;
      const rw = ctx.measureText(refStr).width + 32 * sc;
      const rh = 36 * sc;
      const rx = bx;
      const ry = safeMaxY - rh - 10 * sc;
      roundRectPath(ctx, rx, ry, rw, rh, 8 * sc);
      ctx.fillStyle = 'rgba(7, 13, 24, 0.82)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(56, 110, 152, 0.55)';
      ctx.lineWidth = 1.5 * sc;
      ctx.stroke();
      ctx.fillStyle = '#94B8D8';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(refStr, rx + 16 * sc, ry + rh * 0.52);
      ctx.restore();
    }

    // 6) 右侧紧凑透明战术面板（+20% 大字，严格锁死 y <= 70% < 85% 安全带！）
    const pw = 392 * sc;
    const ph = 728 * sc;
    const px = cw - pw - 28 * sc;
    const py = 24 * sc;

    ctx.save();
    roundRectPath(ctx, px, py, pw, ph, 16 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.82)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(42, 86, 126, 0.82)';
    ctx.stroke();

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
    ctx.fillStyle = dtB >= 0 ? (state.groupIdx === 3 ? '#34D399' : '#FF4D6D') : '#38BDF8';
    ctx.textAlign = 'right';
    ctx.fillText(tLbl, px + pw - 22 * sc, py + 31 * sc);

    ctx.strokeStyle = 'rgba(42, 82, 118, 0.55)';
    ctx.lineWidth = 1.5 * sc;
    ctx.beginPath();
    ctx.moveTo(px + 18 * sc, py + 56 * sc);
    ctx.lineTo(px + pw - 18 * sc, py + 56 * sc);
    ctx.stroke();

    // 第三张遥测卡：D组/B组展示「车身侧滑角」，A组/C组展示「车身侧倾角」
    const showSlipInsteadOfRoll = (state.groupIdx === 1 || state.groupIdx === 3);
    const thirdVal = showSlipInsteadOfRoll ? Math.abs(e.slip_angle_deg) : Math.abs(e.roll_deg);
    const thirdCol = showSlipInsteadOfRoll
      ? (thirdVal >= 12 ? '#FF4D6D' : (thirdVal >= 5 ? '#FACC15' : '#34D399'))
      : (thirdVal >= 20 ? '#FF3B5C' : (thirdVal >= 8 ? '#FACC15' : '#38BDF8'));

    const cards = [
      {
        lbl: S.lblSpeed,
        val: `${e.speed_kmh.toFixed(1)}`,
        unit: 'km/h',
        col: e.speed_kmh < 60 && state.groupIdx === 3 ? '#34D399' : (e.speed_kmh >= 100 && tSim >= meta.t_blowout ? '#FF4D6D' : '#FACC15'),
        frac: clamp(e.speed_kmh / 125.0, 0, 1),
      },
      {
        lbl: S.lblYawRate,
        val: `${Math.abs(e.yaw_rate_dps).toFixed(1)}`,
        unit: '°/s',
        col: Math.abs(e.yaw_rate_dps) >= 35 ? '#FF4D6D' : (Math.abs(e.yaw_rate_dps) >= 14 ? '#FACC15' : '#22D3EE'),
        frac: clamp(Math.abs(e.yaw_rate_dps) / 115.0, 0, 1),
      },
      {
        lbl: showSlipInsteadOfRoll ? S.lblSlip : S.lblRoll,
        val: `${thirdVal.toFixed(1)}`,
        unit: '°',
        col: thirdCol,
        frac: clamp(thirdVal / (showSlipInsteadOfRoll ? 30.0 : 85.0), 0, 1),
      },
    ];

    let cy = py + 72 * sc;
    const cardH = 132 * sc;
    for (const c of cards) {
      roundRectPath(ctx, px + 18 * sc, cy, pw - 36 * sc, cardH, 12 * sc);
      ctx.fillStyle = 'rgba(13, 24, 42, 0.86)';
      ctx.fill();
      ctx.lineWidth = 1.5 * sc;
      ctx.strokeStyle = 'rgba(44, 82, 120, 0.58)';
      ctx.stroke();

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

    // 底部微型驾驶舱（方向盘实时转角放大 +20% + 刹车红灯；D 组标出 3/9 点稳盘绿点）
    const mcY = cy + 4 * sc;
    const mcH = py + ph - mcY - 18 * sc;
    roundRectPath(ctx, px + 18 * sc, mcY, pw - 36 * sc, mcH, 12 * sc);
    ctx.fillStyle = 'rgba(11, 20, 36, 0.90)';
    ctx.fill();
    ctx.lineWidth = 1.5 * sc;
    ctx.strokeStyle = state.highlight39 ? 'rgba(52, 211, 153, 0.85)' : 'rgba(46, 88, 130, 0.68)';
    ctx.stroke();

    const wcx = px + 98 * sc;
    const wcy = mcY + mcH * 0.43;
    const wr = 48 * sc;
    const swDeg = e.steer_wheel_deg;
    const swRad = THREE.MathUtils.degToRad(swDeg);
    const rimCol = state.highlight39 ? '#34D399' : (Math.abs(swDeg) > 60 ? '#FF3B5C' : '#22D3EE');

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
    // 12 点回正标
    const topAng = -Math.PI * 0.5 + swRad;
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(wcx + Math.cos(topAng) * wr, wcy + Math.sin(topAng) * wr, 5.5 * sc, 0, Math.PI * 2);
    ctx.fill();

    // D 组 3/9 点稳盘绿光手位高亮
    if (state.highlight39) {
      for (const hDeg of [0, 180]) {
        const ang = THREE.MathUtils.degToRad(hDeg) + swRad;
        ctx.fillStyle = '#34D399';
        ctx.beginPath();
        ctx.arc(wcx + Math.cos(ang) * wr, wcy + Math.sin(ang) * wr, 7.5 * sc, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    ctx.font = `700 ${Math.round(30 * sc)}px ${fontNum}`;
    ctx.fillStyle = Math.abs(swDeg) > 60 ? '#FF4D6D' : (state.highlight39 ? '#34D399' : '#F8FAFC');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'bottom';
    ctx.fillText(`${swDeg >= 0 ? '+' : ''}${Math.round(swDeg)}°`, wcx, mcY + mcH - 8 * sc);

    // 右侧刹车指示灯（D组为轻点刹车靠边，仅在极高阈值以上才标重刹）
    const brkX = px + 174 * sc;
    const brkW = pw - 174 * sc - 32 * sc;
    const brkOn = e.brake_cmd > 0.12;
    const brkHard = state.groupIdx === 3 ? (e.brake_cmd > 0.92) : (e.brake_cmd > 0.55);

    ctx.font = `700 ${Math.round((isEn ? 23 : 26) * sc)}px ${fontText}`;
    ctx.fillStyle = state.highlight39 ? '#34D399' : '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(state.highlight39 ? S.hold39Tag : S.lblCockpit, brkX, mcY + 14 * sc);

    const lampY = mcY + 56 * sc;
    roundRectPath(ctx, brkX, lampY, brkW, 60 * sc, 10 * sc);
    ctx.fillStyle = brkHard
      ? 'rgba(244, 48, 82, 0.92)'
      : (brkOn ? 'rgba(245, 158, 11, 0.78)' : 'rgba(22, 34, 52, 0.88)');
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = brkHard ? '#FF8098' : (brkOn ? '#FACC15' : 'rgba(72, 102, 134, 0.65)');
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 25 : 30) * sc)}px ${fontText}`;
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
      ctx.fillStyle = brkHard ? '#FF3B5C' : '#FACC15';
      ctx.fill();
    }
    ctx.restore();

    this._applyFadeOut(ctx, cw, ch, state.fadeOutAlpha);
  }

  _drawLeaderboardOverlay(ctx, cw, ch, sc, state, S, fontText, fontNum, isEn) {
    const alpha = clamp(state.boardAlpha, 0, 1);
    const prog = clamp(state.boardProg ?? 1.0, 0, 1);
    const grow = easeOutCubic(Math.min(1.0, prog * 2.4));

    ctx.save();
    ctx.globalAlpha = alpha;

    // 轻暗半透明战术背板（透出背后 3D 高速缓慢巡航动感，零死静帧！严格压在 y <= 84.5%）
    const safeH = Math.floor(ch * 0.848);
    ctx.fillStyle = 'rgba(6, 12, 22, 0.72)';
    ctx.fillRect(0, 0, cw, safeH);

    // 顶部主副标
    ctx.font = `700 ${Math.round((isEn ? 38 : 42) * sc)}px ${fontText}`;
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.boardTitle, cw * 0.5, 56 * sc);

    ctx.font = `700 ${Math.round((isEn ? 21 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#7DD3FC';
    ctx.fillText(S.boardSub, cw * 0.5, 96 * sc);

    // 左栏：120 场四组安全停靠阶梯榜 (x=48..1190, y=126..900 @ 1080p)
    const lx0 = 48 * sc, ly0 = 124 * sc, lw = 1136 * sc, lh = 772 * sc;
    roundRectPath(ctx, lx0, ly0, lw, lh, 16 * sc);
    ctx.fillStyle = 'rgba(10, 19, 34, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(48, 92, 138, 0.88)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 24 : 26) * sc)}px ${fontText}`;
    ctx.fillStyle = '#7DD3FC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.colLeftHdr, lx0 + 28 * sc, ly0 + 22 * sc);

    const rows = [
      { lbl: S.rowDLbl, val: 90.0, vtxt: '90.0%', note: S.rowDNote, col: '#34D399', win: true },
      { lbl: S.rowALbl, val: 0.0, vtxt: '0.0%', note: S.rowANote, col: '#F43F5E', win: false },
      { lbl: S.rowBLbl, val: 0.0, vtxt: '0.0%', note: S.rowBNote, col: '#FB923C', win: false },
      { lbl: S.rowCLbl, val: 0.0, vtxt: '0.0%', note: S.rowCNote, col: '#FF3B5C', win: false },
    ];

    let ry = ly0 + 70 * sc;
    const rowH = 166 * sc;
    for (const r of rows) {
      roundRectPath(ctx, lx0 + 24 * sc, ry, lw - 48 * sc, rowH - 14 * sc, 12 * sc);
      ctx.fillStyle = r.win ? 'rgba(12, 42, 46, 0.90)' : 'rgba(22, 16, 30, 0.88)';
      ctx.fill();
      ctx.lineWidth = (r.win ? 3 : 2) * sc;
      ctx.strokeStyle = r.col;
      ctx.stroke();

      ctx.font = `700 ${Math.round((isEn ? 23 : 26) * sc)}px ${fontText}`;
      ctx.fillStyle = '#F8FAFC';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(r.lbl, lx0 + 46 * sc, ry + 18 * sc);

      ctx.font = `700 ${Math.round(40 * sc)}px ${fontNum}`;
      ctx.fillStyle = r.col;
      ctx.textAlign = 'right';
      ctx.fillText(r.vtxt, lx0 + lw - 46 * sc, ry + 14 * sc);

      const bx0 = lx0 + 46 * sc, by0 = ry + 66 * sc, bwBar = lw - 240 * sc, bhBar = 28 * sc;
      roundRectPath(ctx, bx0, by0, bwBar, bhBar, 8 * sc);
      ctx.fillStyle = 'rgba(8, 15, 26, 0.96)';
      ctx.fill();
      const fw = r.val > 0 ? Math.max(12 * sc, bwBar * (r.val / 100.0) * grow) : 12 * sc;
      roundRectPath(ctx, bx0, by0, fw, bhBar, 8 * sc);
      ctx.fillStyle = r.col;
      ctx.fill();

      ctx.font = `700 ${Math.round((isEn ? 19 : 21) * sc)}px ${fontText}`;
      ctx.fillStyle = r.win ? '#6EE7B7' : '#FCA5A5';
      ctx.textAlign = 'left';
      ctx.fillText(r.note, lx0 + 46 * sc, ry + 108 * sc);
      ry += rowH;
    }

    // 右上栏：80 / 100 / 120 km/h 速度断崖
    const rx0 = lx0 + lw + 26 * sc, rw = cw - rx0 - 48 * sc, rhTop = 460 * sc;
    roundRectPath(ctx, rx0, ly0, rw, rhTop, 16 * sc);
    ctx.fillStyle = 'rgba(10, 19, 34, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(48, 92, 138, 0.88)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 22 : 25) * sc)}px ${fontText}`;
    ctx.fillStyle = '#FACC15';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.colRightHdr, rx0 + 26 * sc, ly0 + 22 * sc);

    const spds = [
      { lbl: '80 km/h', val: 36.7, vtxt: '36.7%', note: S.spd80Note, col: '#22D3EE' },
      { lbl: '100 km/h', val: 76.7, vtxt: '76.7%', note: S.spd100Note, col: '#FACC15' },
      { lbl: '120 km/h', val: 86.7, vtxt: '86.7%', note: S.spd120Note, col: '#FF3B5C' },
    ];
    let sy = ly0 + 68 * sc;
    const spH = 124 * sc;
    for (const sp of spds) {
      roundRectPath(ctx, rx0 + 24 * sc, sy, rw - 48 * sc, spH - 12 * sc, 12 * sc);
      ctx.fillStyle = 'rgba(15, 25, 42, 0.90)';
      ctx.fill();
      ctx.lineWidth = 2 * sc;
      ctx.strokeStyle = sp.col;
      ctx.stroke();

      ctx.font = `700 ${Math.round(28 * sc)}px ${fontNum}`;
      ctx.fillStyle = '#F8FAFC';
      ctx.textAlign = 'left';
      ctx.fillText(sp.lbl, rx0 + 42 * sc, sy + 12 * sc);

      ctx.font = `700 ${Math.round(34 * sc)}px ${fontNum}`;
      ctx.fillStyle = sp.col;
      ctx.textAlign = 'right';
      ctx.fillText(sp.vtxt, rx0 + rw - 42 * sc, sy + 10 * sc);

      const sbx = rx0 + 42 * sc, sby = sy + 54 * sc, sbw = rw - 84 * sc;
      roundRectPath(ctx, sbx, sby, sbw, 18 * sc, 6 * sc);
      ctx.fillStyle = 'rgba(8, 15, 26, 0.96)';
      ctx.fill();
      roundRectPath(ctx, sbx, sby, Math.max(10 * sc, sbw * (sp.val / 100.0) * grow), 18 * sc, 6 * sc);
      ctx.fillStyle = sp.col;
      ctx.fill();

      ctx.font = `700 ${Math.round((isEn ? 17 : 19) * sc)}px ${fontText}`;
      ctx.fillStyle = '#CBD5E1';
      ctx.textAlign = 'left';
      ctx.fillText(sp.note, rx0 + 42 * sc, sy + 80 * sc);
      sy += spH;
    }

    // 右下栏：核心物理结论 / 胎压自查（严禁下期预告/关注按钮！）
    const ky0 = ly0 + rhTop + 22 * sc;
    const kh = ly0 + lh - ky0;
    const isTire = Boolean(state.showTireCheck);
    const kCol = isTire ? '#34D399' : '#22D3EE';
    roundRectPath(ctx, rx0, ky0, rw, kh, 16 * sc);
    ctx.fillStyle = 'rgba(10, 26, 40, 0.90)';
    ctx.fill();
    ctx.lineWidth = 2.5 * sc;
    ctx.strokeStyle = kCol;
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 23 : 26) * sc)}px ${fontText}`;
    ctx.fillStyle = kCol;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(isTire ? S.tireHdr : S.keyHdr, rx0 + 26 * sc, ky0 + 22 * sc);

    const kLines = isTire ? [S.tireL1, S.tireL2] : [S.keyL1, S.keyL2, S.keyL3];
    let ly = ky0 + 74 * sc;
    const lStep = isTire ? 74 * sc : 64 * sc;
    ctx.font = `700 ${Math.round((isEn ? 19 : 22) * sc)}px ${fontText}`;
    ctx.fillStyle = '#F8FAFC';
    for (const ln of kLines) {
      ctx.fillText(ln, rx0 + 26 * sc, ly);
      ly += lStep;
    }

    ctx.restore();
  }

  _drawTireFocusBanner(ctx, cw, ch, sc, alpha, S, fontText) {
    ctx.save();
    ctx.globalAlpha = clamp(alpha, 0, 1);
    const txt = S.tireCallout;
    ctx.font = `700 ${Math.round(34 * sc)}px ${fontText}`;
    const tw = ctx.measureText(txt).width + 64 * sc;
    const th = 72 * sc;
    const x0 = (cw - tw) * 0.5;
    const y0 = 62 * sc;
    roundRectPath(ctx, x0, y0, tw, th, 14 * sc);
    ctx.fillStyle = 'rgba(8, 28, 38, 0.88)';
    ctx.fill();
    ctx.lineWidth = 3 * sc;
    ctx.strokeStyle = '#22D3EE';
    ctx.stroke();
    ctx.fillStyle = '#E0F7FF';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(txt, cw * 0.5, y0 + th * 0.52);
    ctx.restore();
  }

  _applyFadeOut(ctx, cw, ch, fadeOutAlpha) {
    if (fadeOutAlpha > 0.01) {
      ctx.fillStyle = `rgba(0, 0, 0, ${clamp(fadeOutAlpha, 0, 1).toFixed(3)})`;
      ctx.fillRect(0, 0, cw, ch);
    }
  }
}
