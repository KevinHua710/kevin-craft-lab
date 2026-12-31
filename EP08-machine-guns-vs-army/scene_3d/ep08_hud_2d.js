/**
 * EP08《4 挺重机枪 vs 10000 古代大军》屏幕空间 2D 纯母语大字 HUD (ep08_hud_2d.js)
 *
 * 严格遵守 Kevin造物局 L2 3D HUD 视觉红线：
 * 1. 中文版严格通过 auto_qc_master.check_zh_ui_purity()，右上角仅允许白名单 "REC CAM-01"，
 *    严禁出现 OVERVIEW / CRITICAL / RPM 等非白名单英文词与括号英文；
 * 2. 英文版严格 0 CJK 中文残留，连接符统一 ">>"（无缺字 Unicode 箭头）；
 * 3. 右侧紧凑战术面板严格压在 y <= 72% 之内，屏幕底部 y >= 85% 绝对净空（1440p 下严避 y=1295~1309px 隔离带与硬字幕区）；
 * 4. 内置 S02 左下角 6 秒静默溯源印记（位于 y=81.5% 安全带上方）与第三幕结尾「240 场 8 组终局矩阵阶梯墙」。
 */

function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

export const MODEL_REF_TEXT =
  'MODEL REF: BALLISTIC BEATEN-ZONE / BARREL THERMODYNAMICS & MORALE CONTAGION SIM (N=10,000)';

export const EP08_HUD_STRINGS = Object.freeze({
  zh: {
    badge: '三维战术推演',
    camTag: 'REC CAM-01',
    secGuns: '四挺机枪实时遥测',
    lblTempBarrel: '枪管',
    lblTempWater: '水套',
    lblBelt: '弹链',
    stateFiring: '连射中',
    stateReady: '待命',
    stateReload: '换弹链',
    stateSwap: '抢换备管',
    stateRelay: '重架转向',
    stateJam: '卡壳排除',
    stateDisabled: '阵地失能',
    lblForce: '敌军态势',
    lblCharge: '冲锋',
    lblFlee: '溃逃',
    lblDown: '战损',
    lblMinDist: '最近敌距',
    lblAmmo: '累计耗弹',
    lblSwaps: '累计换管',
    unitM: '米',
    unitRounds: '发',
    unitKg: '公斤',
    unitTimes: '次',
    unitSec: '秒',
    bannerOverheat: '全线破五百度过热 · 十四秒集体死寂',
    bannerStagger: '二加二交错轮射 · 零静默火网',
    bannerWaterBoil: '四升水套沸腾冒汽 · 全程零换管',
    bannerFearWave: '恐惧传染波炸开 · 万人逆流踩踏',
    bannerCanyon: '三十米绝地峡谷 · 倒地高阻锁死',
    bannerCavAir: '五秒轻架快转 · 十六米贴脸击退',
    bannerCavMaxim: '十四秒重架转向真空 · 骑兵踏平阵地',
    bannerFogArrow: '六十米夜雾致盲 · 盲区金色箭雨反杀',
    bannerBreached: '防线失守 · 阵地已被吞没',
    bannerRouted: '大军全线溃逃 · 防线守住',
    bannerAnnihilated: '战损超九成五 · 物理全歼',
    scTitles: {
      A1_SYNC_OVERHEAT: '第一组 · 同步齐射过热',
      A2_STAGGER_CROSSFIRE: '第二组 · 交错斜射火网',
      A3_MAXIM_WATERCOOLED: '第三组 · 水冷马克沁对照',
      B1_MORALE_OPEN: '第四组 · 开启人类恐惧波',
      B2_CANYON_30M: '第五组 · 三十米窄峡谷',
      C1_CAVALRY_AIRCOOLED: '第六组 · 两翼骑兵对气冷',
      C1_CAVALRY_MAXIM: '第七组 · 两翼骑兵对马克沁',
      C2_NIGHT_SMOKE_ARROWS: '第八组 · 夜雾散兵配箭雨',
    },
    matrixTitle: '两百四十场蒙特卡洛终局胜率矩阵',
    matrixSubtitle: '八组对照各三十场实测 · 零超时真实决胜',
    matrixColSc: '对照场景',
    matrixColHold: '守住率',
    matrixColTime: '终局耗时',
    matrixColCas: '敌军战损',
    matrixColAmmo: '耗弹重量',
    matrixColVerdict: '核心物理结论',
    matrixVerdicts: {
      A1_SYNC_OVERHEAT: '过热死寂遭冲垮',
      A2_STAGGER_CROSSFIRE: '多撑七十秒仍失守',
      A3_MAXIM_WATERCOOLED: '零换管难敌平地人海',
      B1_MORALE_OPEN: '恐惧波省弹七成七',
      B2_CANYON_30M: '窄口拥堵全歼万人',
      C1_CAVALRY_AIRCOOLED: '五秒快转险守防线',
      C1_CAVALRY_MAXIM: '十四秒重架遭踏平',
      C2_NIGHT_SMOKE_ARROWS: '夜雾曲射破直射',
    },
    mgNamesAir: ['一号枪', '二号枪', '三号枪', '四号枪'],
    mgNamesWater: ['水冷一', '水冷二', '水冷三', '水冷四'],
    eventCallouts: {
      evtHookZero: '首轮三十场复测 · 守住率百分之零',
      evtBlackout14: '十四秒全线哑火 · 步兵无伤狂飙五十米',
      evtStagger70: '交错火网多撑七十秒 · 换管二十四次',
      evtWaterBoil: '四升水套沸腾冒汽 · 零换管死撑四分钟',
      evtFearBurst: '第四十三点三秒 · 恐惧波逆向炸穿方阵',
      evtAmmoSave: '七十六秒全线溃逃 · 省弹百分之七十七',
      evtCanyonLock: '正面缩窄八成五 · 死士钉死百米外',
      evtCanyonCost: '物理全歼代价 · 耗弹二百六十九公斤',
      evtCavAir: '轻架五秒快转 · 十六米生死线险守',
      evtMaximBlind: '重架转向十四秒 · 铁骑狂飙百八十米',
      evtFogMuzzle: '枪口火光暴露坐标 · 两千弓手盲区抛射',
      evtNextAct2: '下幕悬念 · 开启人类恐惧波能否翻盘',
      evtNextAct3: '终局悬念 · 古代名将三招如何反杀',
    },
  },
  en: {
    badge: '3D BLUEPRINT SIM',
    camTag: 'REC CAM-01',
    secGuns: '4 MG LIVE TELEMETRY',
    lblTempBarrel: 'BBL',
    lblTempWater: 'H2O',
    lblBelt: 'BELT',
    stateFiring: 'FIRING',
    stateReady: 'READY',
    stateReload: 'RELOAD',
    stateSwap: 'HOT SWAP',
    stateRelay: 'RE-LAY',
    stateJam: 'JAM',
    stateDisabled: 'DOWN',
    lblForce: 'ARMY STATUS',
    lblCharge: 'CHG',
    lblFlee: 'ROUT',
    lblDown: 'DOWN',
    lblMinDist: 'CLOSEST ENEMY',
    lblAmmo: 'AMMO EXPENDED',
    lblSwaps: 'BARREL SWAPS',
    unitM: 'm',
    unitRounds: 'rds',
    unitKg: 'kg',
    unitTimes: 'x',
    unitSec: 's',
    bannerOverheat: 'ALL 4 BARRELS > 500C >> 14s BLACKOUT',
    bannerStagger: '2+2 STAGGERED CROSSFIRE >> ZERO GAP',
    bannerWaterBoil: '4L JACKET BOILING 100C >> 0 SWAPS',
    bannerFearWave: 'MORALE CONTAGION >> REVERSE STAMPEDE',
    bannerCanyon: '30m CHOKE POINT >> OBSTACLE LOCKDOWN',
    bannerCavAir: '5s LIGHT TRIPOD PIVOT >> 16m STOP',
    bannerCavMaxim: '14s HEAVY SLEIGH BLIND >> OVERRUN',
    bannerFogArrow: '60m NIGHT FOG >> INDIRECT ARROW RAIN',
    bannerBreached: 'LINE BREACHED >> GUNS OVERRUN',
    bannerRouted: 'ARMY ROUTED >> LINE HELD',
    bannerAnnihilated: '95% CASUALTIES >> ANNIHILATED',
    scTitles: {
      A1_SYNC_OVERHEAT: 'G1 >> SYNC OVERHEAT',
      A2_STAGGER_CROSSFIRE: 'G2 >> STAGGER CROSSFIRE',
      A3_MAXIM_WATERCOOLED: 'G3 >> WATER-COOLED MAXIM',
      B1_MORALE_OPEN: 'G4 >> MORALE CONTAGION',
      B2_CANYON_30M: 'G5 >> 30m NARROW CANYON',
      C1_CAVALRY_AIRCOOLED: 'G6 >> CAVALRY vs AIR-COOLED',
      C1_CAVALRY_MAXIM: 'G7 >> CAVALRY vs MAXIM',
      C2_NIGHT_SMOKE_ARROWS: 'G8 >> NIGHT FOG & ARROWS',
    },
    matrixTitle: '240 MONTE CARLO RUNS >> FINAL MATRIX',
    matrixSubtitle: '8 SCENARIOS x 30 SEEDS >> ZERO TIMEOUTS',
    matrixColSc: 'SCENARIO',
    matrixColHold: 'HOLD',
    matrixColTime: 'TIME',
    matrixColCas: 'LOSSES',
    matrixColAmmo: 'AMMO',
    matrixColVerdict: 'PHYSICS VERDICT',
    matrixVerdicts: {
      A1_SYNC_OVERHEAT: '14s BLACKOUT OVERRUN',
      A2_STAGGER_CROSSFIRE: '+70s YET OVERWHELMED',
      A3_MAXIM_WATERCOOLED: '0 SWAPS >> FLAT LIMIT',
      B1_MORALE_OPEN: '77% LESS AMMO ROUT',
      B2_CANYON_30M: '95% ANNIHILATION',
      C1_CAVALRY_AIRCOOLED: '5s PIVOT HELD AT 16m',
      C1_CAVALRY_MAXIM: '14s SLEIGH OVERRUN',
      C2_NIGHT_SMOKE_ARROWS: 'FOG & ARROWS BREACH',
    },
    mgNamesAir: ['MG-1', 'MG-2', 'MG-3', 'MG-4'],
    mgNamesWater: ['MX-1', 'MX-2', 'MX-3', 'MX-4'],
    eventCallouts: {
      evtHookZero: '30 BASELINE RUNS >> 0% HOLD RATE',
      evtBlackout14: '14s TOTAL BLACKOUT >> +50m FREE SURGE',
      evtStagger70: 'STAGGERED FIRE >> +70s & 24 SWAPS',
      evtWaterBoil: '100C BOILING JACKET >> 0 SWAPS FOR 4 MIN',
      evtFearBurst: '43.3s BREAKING POINT >> REVERSE STAMPEDE',
      evtAmmoSave: '76s FULL ROUT >> 77% AMMO SAVED',
      evtCanyonLock: '85% NARROWER FRONT >> PINNED AT 136m',
      evtCanyonCost: 'ANNIHILATION BILL >> 269kg & 49 SWAPS',
      evtCavAir: '5s LIGHT PIVOT >> STOPPED AT 16m',
      evtMaximBlind: '14s HEAVY HAUL >> CAVALRY GAINS 180m',
      evtFogMuzzle: 'MUZZLE FLASH EXPOSED >> 2,000 ARCHERS',
      evtNextAct2: 'NEXT ACT >> SWITCHING HUMAN FEAR ON',
      evtNextAct3: 'FINAL ACT >> ANCIENT GENERAL COUNTERS',
    },
  },
});

/**
 * 导出全部静态文案给 auto_qc_master.check_zh_ui_purity() 与英文 0 CJK / 零缺字硬校验。
 */
export function getEp08HudStaticTexts(lang = 'zh') {
  const S = EP08_HUD_STRINGS[lang === 'en' ? 'en' : 'zh'];
  const out = {};
  for (const [k, v] of Object.entries(S)) {
    if (typeof v === 'string') {
      out[k] = v;
    } else if (Array.isArray(v)) {
      v.forEach((item, idx) => { out[`${k}_${idx}`] = item; });
    } else if (v && typeof v === 'object') {
      for (const [sk, sv] of Object.entries(v)) {
        out[`${k}_${sk}`] = sv;
      }
    }
  }
  out.modelRef = MODEL_REF_TEXT;
  return out;
}

export class Ep08HudOverlay2D {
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

  draw(state) {
    const ctx = this.ctx;
    const cw = this.canvas.width;
    const ch = this.canvas.height;
    const sc = ch / 1080.0;
    const isEn = this.lang === 'en';
    const S = EP08_HUD_STRINGS[this.lang];

    const fontText = isEn
      ? '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif'
      : '"NotoSansSCBoldLocal", "Noto Sans SC", "Microsoft YaHei", sans-serif';
    const fontNum = '"BahnschriftLocal", "Bahnschrift", "Segoe UI", sans-serif';

    ctx.clearRect(0, 0, cw, ch);

    // 1) 暴击瞬闪（严格外圈 10% 暗猩红，绝不灰蒙中心画面）
    const hitImp = state.hitImp || 0.0;
    if (hitImp > 0.01) {
      const rg = ctx.createRadialGradient(cw * 0.5, ch * 0.48, ch * 0.36, cw * 0.5, ch * 0.48, cw * 0.62);
      rg.addColorStop(0.0, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(0.72, 'rgba(180, 16, 44, 0.0)');
      rg.addColorStop(1.0, `rgba(225, 29, 72, ${(0.11 * hitImp).toFixed(3)})`);
      ctx.fillStyle = rg;
      ctx.fillRect(0, 0, cw, ch);
    }

    // 2) 若为第三幕结尾「240 场 8 组终局矩阵阶梯墙」，在动态 3D 背景上层绘制高清 2D 矩阵墙（严格停在 y <= 82%）
    if (state.matrixMode && state.batchSummary) {
      this._drawMatrixWall(ctx, cw, ch, sc, isEn, S, fontText, fontNum, state.batchSummary, state.matrixProgress ?? 1.0);
      if (state.showModelRef) {
        this._drawModelRef(ctx, cw, ch, sc, fontNum);
      }
      return;
    }

    const scName = state.scenario;
    const tSim = state.tSim || 0.0;
    const isWater = scName === 'A3_MAXIM_WATERCOOLED' || scName === 'C1_CAVALRY_MAXIM';
    const tel = state.telemetry;

    // 3) 左上角：极简版本签 + 场景名称 + 战情动态大字横幅
    const bx = 28 * sc;
    const by = 24 * sc;

    ctx.save();
    ctx.font = `700 ${Math.round(28 * sc)}px ${fontText}`;
    const scLabel = S.scTitles[scName] || scName;
    const badgeW = ctx.measureText(S.badge).width + 52 * sc;
    const bh = 48 * sc;
    roundRectPath(ctx, bx, by, badgeW, bh, 10 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2.2 * sc;
    ctx.strokeStyle = 'rgba(34, 211, 238, 0.90)';
    ctx.stroke();
    roundRectPath(ctx, bx + 11 * sc, by + 10 * sc, 6 * sc, bh - 20 * sc, 3 * sc);
    ctx.fillStyle = '#22D3EE';
    ctx.fill();
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.badge, bx + 26 * sc, by + bh * 0.52);

    // 紧挨右侧的当前实验组胶囊
    const scX = bx + badgeW + 12 * sc;
    const scW = ctx.measureText(scLabel).width + 44 * sc;
    roundRectPath(ctx, scX, by, scW, bh, 10 * sc);
    ctx.fillStyle = 'rgba(12, 24, 42, 0.86)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(125, 211, 252, 0.65)';
    ctx.stroke();
    ctx.fillStyle = '#E0F2FE';
    ctx.fillText(scLabel, scX + 22 * sc, by + bh * 0.52);

    // 核心战术状态大横幅
    const banner = this._resolveBanner(scName, tSim, tel, S, state.customBannerKey);
    const sy0 = by + bh + 12 * sc;
    ctx.font = `700 ${Math.round((isEn ? 36 : 44) * sc)}px ${fontText}`;
    const sw = Math.min(cw * 0.62, ctx.measureText(banner.text).width + 54 * sc);
    const sh = 74 * sc;
    roundRectPath(ctx, bx, sy0, sw, sh, 12 * sc);
    ctx.fillStyle = banner.bg;
    ctx.fill();
    ctx.lineWidth = 2.8 * sc;
    ctx.strokeStyle = banner.border;
    ctx.stroke();
    ctx.fillStyle = banner.color;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(banner.text, bx + 26 * sc, sy0 + sh * 0.52);

    // v4 关键转折点屏幕级大字事件标尺（位于左上横幅下方 y=170*sc，极度克制不遮主体、手机小屏一眼看懂关键数字！）
    const evKey = state.eventKey;
    const evTxt = evKey && S.eventCallouts ? S.eventCallouts[evKey] : null;
    if (evTxt) {
      const evY = sy0 + sh + 12 * sc;
      const isAlertEv = evKey === 'evtHookZero' || evKey === 'evtBlackout14' || evKey === 'evtFearBurst' || evKey === 'evtMaximBlind' || evKey === 'evtFogMuzzle';
      const isPreviewEv = evKey === 'evtNextAct2' || evKey === 'evtNextAct3';
      const evCol = isAlertEv ? '#FACC15' : (isPreviewEv ? '#F43F5E' : '#67E8F9');
      const evBar = isAlertEv ? '#F43F5E' : (isPreviewEv ? '#FACC15' : '#22D3EE');
      ctx.font = `700 ${Math.round((isEn ? 28 : 32) * sc)}px ${fontText}`;
      const evW = Math.min(cw * 0.56, ctx.measureText(evTxt).width + 54 * sc);
      const evH = 54 * sc;
      roundRectPath(ctx, bx, evY, evW, evH, 10 * sc);
      ctx.fillStyle = isAlertEv ? 'rgba(34, 12, 18, 0.88)' : 'rgba(8, 20, 36, 0.88)';
      ctx.fill();
      ctx.lineWidth = 2.0 * sc;
      ctx.strokeStyle = isAlertEv ? 'rgba(250, 204, 21, 0.85)' : 'rgba(34, 211, 238, 0.78)';
      ctx.stroke();
      roundRectPath(ctx, bx + 10 * sc, evY + 10 * sc, 6 * sc, evH - 20 * sc, 3 * sc);
      ctx.fillStyle = evBar;
      ctx.fill();
      ctx.fillStyle = evCol;
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(evTxt, bx + 26 * sc, evY + evH * 0.52);
    }
    ctx.restore();

    // 4) 右侧紧凑战术面板（硬红线：底沿 <= 72% 画面高度 = 778px @ 1080p，绝对净空底部 85% 硬字幕区！）
    const pw = 408 * sc;
    const ph = 740 * sc; // y = 24 .. 764 (70.7% < 72%!)
    const px = cw - pw - 28 * sc;
    const py = 24 * sc;

    ctx.save();
    roundRectPath(ctx, px, py, pw, ph, 14 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.82)';
    ctx.fill();
    ctx.lineWidth = 2 * sc;
    ctx.strokeStyle = 'rgba(42, 86, 126, 0.82)';
    ctx.stroke();

    // 顶栏：仅白名单 REC CAM-01 + 仿真时钟 T = xx.xs
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(px + 22 * sc, py + 26 * sc, 5 * sc, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = `700 ${Math.round(21 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.camTag, px + 36 * sc, py + 27 * sc);

    ctx.font = `700 ${Math.round(26 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#38BDF8';
    ctx.textAlign = 'right';
    ctx.fillText(`T = ${tSim.toFixed(1)}s`, px + pw - 20 * sc, py + 27 * sc);

    ctx.strokeStyle = 'rgba(42, 82, 118, 0.55)';
    ctx.lineWidth = 1.5 * sc;
    ctx.beginPath();
    ctx.moveTo(px + 16 * sc, py + 48 * sc);
    ctx.lineTo(px + pw - 16 * sc, py + 48 * sc);
    ctx.stroke();

    // 4A) 四挺机枪实时微型状态条（弹链余量 + 枪管/水套温度 + 换管/转架倒计时）
    ctx.font = `700 ${Math.round((isEn ? 21 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.secGuns, px + 18 * sc, py + 56 * sc);

    const mgNames = isWater ? S.mgNamesWater : S.mgNamesAir;
    let gy = py + 88 * sc;
    const mgRowH = 66 * sc;
    for (let g = 0; g < 4; g++) {
      const reason = tel.mgReason[g];
      const downSec = tel.mgDowntime[g];
      const firing = tel.mgFiring[g] > 0;
      const bTemp = tel.mgBarrelTemp[g];
      const wTemp = tel.mgWaterTemp[g];
      const belt = tel.mgBelt[g];

      const isHot = !isWater && bTemp >= 440;
      const isBoil = isWater && wTemp >= 98;
      const isAlert = reason !== 0;

      roundRectPath(ctx, px + 16 * sc, gy, pw - 32 * sc, mgRowH - 6 * sc, 9 * sc);
      ctx.fillStyle = reason === 5
        ? 'rgba(52, 12, 22, 0.85)'
        : (isAlert ? 'rgba(42, 22, 12, 0.84)' : 'rgba(13, 24, 42, 0.84)');
      ctx.fill();
      ctx.lineWidth = 1.4 * sc;
      ctx.strokeStyle = reason === 5
        ? 'rgba(244, 63, 94, 0.85)'
        : (isAlert ? 'rgba(250, 204, 21, 0.82)' : (firing ? 'rgba(34, 211, 238, 0.72)' : 'rgba(44, 82, 120, 0.48)'));
      ctx.stroke();

      // 枪号 + 实时状态标签
      ctx.font = `700 ${Math.round((isEn ? 20 : 22) * sc)}px ${fontText}`;
      ctx.fillStyle = '#F1F5F9';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(mgNames[g], px + 26 * sc, gy + 7 * sc);

      let stTxt = firing ? S.stateFiring : S.stateReady;
      let stCol = firing ? '#22D3EE' : '#64748B';
      if (reason === 1) { stTxt = `${S.stateReload} ${downSec.toFixed(1)}${S.unitSec}`; stCol = '#FACC15'; }
      else if (reason === 2) { stTxt = `${S.stateSwap} ${downSec.toFixed(1)}${S.unitSec}`; stCol = '#FF4D6D'; }
      else if (reason === 3) { stTxt = `${S.stateRelay} ${downSec.toFixed(1)}${S.unitSec}`; stCol = '#FF4D6D'; }
      else if (reason === 4) { stTxt = `${S.stateJam} ${downSec.toFixed(1)}${S.unitSec}`; stCol = '#FB923C'; }
      else if (reason === 5) { stTxt = S.stateDisabled; stCol = '#FF3B5C'; }

      ctx.font = `700 ${Math.round((isEn ? 19 : 21) * sc)}px ${fontText}`;
      ctx.fillStyle = stCol;
      ctx.textAlign = 'right';
      ctx.fillText(stTxt, px + pw - 26 * sc, gy + 7 * sc);

      // 下排左：弹链余量小进度条；下排右：枪管或水套温度条
      const subY = gy + 36 * sc;
      const barW = 148 * sc;
      const barH = 11 * sc;

      // 弹链条
      ctx.font = `700 ${Math.round(17 * sc)}px ${fontNum}`;
      ctx.fillStyle = '#94A3B8';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${belt}/250`, px + 26 * sc, subY + 5 * sc);

      const bBarX = px + 98 * sc;
      const bBarW = 86 * sc;
      roundRectPath(ctx, bBarX, subY, bBarW, barH, 4 * sc);
      ctx.fillStyle = 'rgba(6, 12, 22, 0.92)';
      ctx.fill();
      if (belt > 0) {
        roundRectPath(ctx, bBarX, subY, Math.max(6 * sc, bBarW * clamp(belt / 250, 0, 1)), barH, 4 * sc);
        ctx.fillStyle = belt < 50 ? '#FACC15' : '#38BDF8';
        ctx.fill();
      }

      // 温度条
      const showTemp = isWater ? wTemp : bTemp;
      const tFrac = isWater ? clamp((wTemp - 20) / 80, 0, 1) : clamp((bTemp - 20) / 480, 0, 1);
      const tCol = isWater
        ? (isBoil ? '#E0F2FE' : '#38BDF8')
        : (bTemp >= 460 ? '#FF3B5C' : (bTemp >= 300 ? '#FB923C' : '#22D3EE'));

      const tBarX = px + 198 * sc;
      const tBarW = 104 * sc;
      roundRectPath(ctx, tBarX, subY, tBarW, barH, 4 * sc);
      ctx.fillStyle = 'rgba(6, 12, 22, 0.92)';
      ctx.fill();
      if (tFrac > 0.01) {
        roundRectPath(ctx, tBarX, subY, Math.max(6 * sc, tBarW * tFrac), barH, 4 * sc);
        ctx.fillStyle = tCol;
        ctx.fill();
      }

      ctx.font = `700 ${Math.round(18 * sc)}px ${fontNum}`;
      ctx.fillStyle = tCol;
      ctx.textAlign = 'right';
      ctx.fillText(`${Math.round(showTemp)}°C`, px + pw - 26 * sc, subY + 5 * sc);

      gy += mgRowH;
    }

    // 4B) 大字跳动 4 项核心战情卡（2×2 网格布局，紧凑清晰，严格压在 y <= 71%！）
    const kpiY0 = gy + 8 * sc;
    const kpiGap = 10 * sc;
    const kpiW = (pw - 32 * sc - kpiGap) * 0.5;
    const kpiH = 122 * sc;

    // 卡片 1（横跨整行宽）：冲锋 / 溃逃 / 战损三项大字态势条
    const forceH = 114 * sc;
    roundRectPath(ctx, px + 16 * sc, kpiY0, pw - 32 * sc, forceH, 10 * sc);
    ctx.fillStyle = 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.lineWidth = 1.5 * sc;
    ctx.strokeStyle = 'rgba(44, 82, 120, 0.65)';
    ctx.stroke();

    const aliveCnt = tel.alive;
    const downCnt = tel.down;
    const fleeCnt = Math.round(aliveCnt * tel.fleeRatio);
    const chargeCnt = Math.max(0, aliveCnt - fleeCnt);

    const triCols = [
      { lbl: S.lblCharge, val: chargeCnt, col: '#22D3EE' },
      { lbl: S.lblFlee, val: fleeCnt, col: fleeCnt > 50 ? '#FF4D6D' : '#64748B' },
      { lbl: S.lblDown, val: downCnt, col: '#FACC15' },
    ];
    const colW = (pw - 48 * sc) / 3;
    for (let i = 0; i < 3; i++) {
      const cx = px + 24 * sc + colW * (i + 0.5);
      ctx.font = `700 ${Math.round((isEn ? 20 : 22) * sc)}px ${fontText}`;
      ctx.fillStyle = '#CBD5E1';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(triCols[i].lbl, cx, kpiY0 + 10 * sc);

      ctx.font = `700 ${Math.round(42 * sc)}px ${fontNum}`;
      ctx.fillStyle = triCols[i].col;
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(triCols[i].val.toLocaleString('en-US'), cx, kpiY0 + 82 * sc);
    }
    // 底部 10,000 人比例堆叠条
    const sbX = px + 28 * sc, sbY = kpiY0 + 94 * sc, sbW = pw - 56 * sc, sbH = 10 * sc;
    const wChg = sbW * (chargeCnt / 10000);
    const wFlee = sbW * (fleeCnt / 10000);
    roundRectPath(ctx, sbX, sbY, sbW, sbH, 4 * sc);
    ctx.fillStyle = '#334155';
    ctx.fill();
    if (wChg > 1) {
      ctx.fillStyle = '#22D3EE';
      ctx.fillRect(sbX, sbY, wChg, sbH);
    }
    if (wFlee > 1) {
      ctx.fillStyle = '#F43F5E';
      ctx.fillRect(sbX + wChg, sbY, wFlee, sbH);
    }

    // 卡片 2 & 3（左：最近敌距 m；右：累计换管次数）
    const r2Y = kpiY0 + forceH + kpiGap;
    const r2H = 114 * sc;
    // 左卡：最近敌距
    roundRectPath(ctx, px + 16 * sc, r2Y, kpiW, r2H, 10 * sc);
    ctx.fillStyle = tel.minDist < 30 ? 'rgba(54, 12, 24, 0.88)' : 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.strokeStyle = tel.minDist < 30 ? 'rgba(244, 63, 94, 0.88)' : 'rgba(44, 82, 120, 0.65)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 20 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblMinDist, px + 28 * sc, r2Y + 12 * sc);

    ctx.font = `700 ${Math.round(48 * sc)}px ${fontNum}`;
    ctx.fillStyle = tel.minDist < 30 ? '#FF3B5C' : (tel.minDist < 120 ? '#FACC15' : '#22D3EE');
    ctx.textAlign = 'right';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(`${tel.minDist.toFixed(1)}`, px + 16 * sc + kpiW - 42 * sc, r2Y + 94 * sc);
    ctx.font = `700 ${Math.round(24 * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.fillText(S.unitM, px + 16 * sc + kpiW - 12 * sc, r2Y + 92 * sc);

    // 右卡：累计换管次数
    const r2X2 = px + 16 * sc + kpiW + kpiGap;
    roundRectPath(ctx, r2X2, r2Y, kpiW, r2H, 10 * sc);
    ctx.fillStyle = 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(44, 82, 120, 0.65)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 20 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblSwaps, r2X2 + 14 * sc, r2Y + 12 * sc);

    ctx.font = `700 ${Math.round(48 * sc)}px ${fontNum}`;
    ctx.fillStyle = isWater ? '#38BDF8' : (tel.cumSwaps > 0 ? '#FB923C' : '#E2E8F0');
    ctx.textAlign = 'right';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(`${tel.cumSwaps}`, r2X2 + kpiW - 42 * sc, r2Y + 94 * sc);
    ctx.font = `700 ${Math.round(24 * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.fillText(S.unitTimes, r2X2 + kpiW - 12 * sc, r2Y + 92 * sc);

    // 卡片 4（底部整行）：累计耗弹发数 + 弹药重量 kg
    const r3Y = r2Y + r2H + kpiGap;
    const r3H = py + ph - r3Y - 14 * sc;
    roundRectPath(ctx, px + 16 * sc, r3Y, pw - 32 * sc, r3H, 10 * sc);
    ctx.fillStyle = 'rgba(13, 24, 42, 0.88)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(44, 82, 120, 0.65)';
    ctx.stroke();

    ctx.font = `700 ${Math.round((isEn ? 21 : 23) * sc)}px ${fontText}`;
    ctx.fillStyle = '#CBD5E1';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.lblAmmo, px + 28 * sc, r3Y + 11 * sc);

    ctx.font = `700 ${Math.round(44 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#FACC15';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(`${tel.totalRounds.toLocaleString('en-US')}`, px + 28 * sc, r3Y + r3H - 16 * sc);

    ctx.font = `700 ${Math.round(22 * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.fillText(S.unitRounds, px + 165 * sc, r3Y + r3H - 18 * sc);

    ctx.font = `700 ${Math.round(38 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#38BDF8';
    ctx.textAlign = 'right';
    ctx.fillText(`${tel.ammoKg.toFixed(1)}`, px + pw - 74 * sc, r3Y + r3H - 16 * sc);

    ctx.font = `700 ${Math.round(22 * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.fillText(S.unitKg, px + pw - 26 * sc, r3Y + r3H - 18 * sc);

    ctx.restore();

    // 5) 左下角 S02 静默溯源印记（严格定位在 y = 81.5%，绝对不触碰底部 85% 隔离带与硬字幕区！）
    if (state.showModelRef) {
      this._drawModelRef(ctx, cw, ch, sc, fontNum);
    }
  }

  _drawModelRef(ctx, cw, ch, sc, fontNum) {
    ctx.save();
    ctx.font = `700 ${Math.round(17 * sc)}px ${fontNum}`;
    const tw = ctx.measureText(MODEL_REF_TEXT).width + 28 * sc;
    const th = 32 * sc;
    const x = 28 * sc;
    const y = ch * 0.805; // 80.5% ~ 83.5%，严格高于 85% 隔离红线！
    roundRectPath(ctx, x, y, tw, th, 6 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.72)';
    ctx.fill();
    ctx.lineWidth = 1.2 * sc;
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.42)';
    ctx.stroke();
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(MODEL_REF_TEXT, x + 14 * sc, y + th * 0.52);
    ctx.restore();
  }

  _resolveBanner(scName, tSim, tel, S, customKey) {
    const cyan = { color: '#38BDF8', border: 'rgba(56, 189, 248, 0.85)', bg: 'rgba(8, 18, 34, 0.86)' };
    const amber = { color: '#FACC15', border: 'rgba(250, 204, 21, 0.90)', bg: 'rgba(34, 24, 8, 0.88)' };
    const red = { color: '#FF4D6D', border: 'rgba(244, 63, 94, 0.95)', bg: 'rgba(42, 10, 20, 0.90)' };

    if (customKey && S[customKey]) {
      const isDanger = customKey.includes('Overheat') || customKey.includes('Breached') || customKey.includes('Maxim') || customKey.includes('Fog') || customKey.includes('Fear');
      return { text: S[customKey], ...(isDanger ? red : cyan) };
    }
    if (scName === 'A1_SYNC_OVERHEAT') {
      if (tSim >= 128) return { text: S.bannerBreached, ...red };
      if (tel.mgReason.every(r => r !== 0) || (tSim >= 20.5 && tSim <= 35.5)) return { text: S.bannerOverheat, ...red };
      return { text: S.scTitles[scName], ...amber };
    }
    if (scName === 'A2_STAGGER_CROSSFIRE') {
      if (tSim >= 198) return { text: S.bannerBreached, ...red };
      return { text: S.bannerStagger, ...cyan };
    }
    if (scName === 'A3_MAXIM_WATERCOOLED') {
      if (tSim >= 236) return { text: S.bannerBreached, ...red };
      if (tSim >= 78) return { text: S.bannerWaterBoil, ...cyan };
      return { text: S.scTitles[scName], ...cyan };
    }
    if (scName === 'B1_MORALE_OPEN') {
      if (tSim >= 74) return { text: S.bannerRouted, ...cyan };
      if (tSim >= 42) return { text: S.bannerFearWave, ...red };
      return { text: S.scTitles[scName], ...amber };
    }
    if (scName === 'B2_CANYON_30M') {
      if (tSim >= 370) return { text: S.bannerAnnihilated, ...cyan };
      return { text: S.bannerCanyon, ...cyan };
    }
    if (scName === 'C1_CAVALRY_AIRCOOLED') {
      if (tSim >= 60) return { text: S.bannerRouted, ...cyan };
      return { text: S.bannerCavAir, ...amber };
    }
    if (scName === 'C1_CAVALRY_MAXIM') {
      if (tSim >= 35.5) return { text: S.bannerBreached, ...red };
      return { text: S.bannerCavMaxim, ...red };
    }
    if (scName === 'C2_NIGHT_SMOKE_ARROWS') {
      if (tSim >= 117) return { text: S.bannerBreached, ...red };
      return { text: S.bannerFogArrow, ...red };
    }
    return { text: S.scTitles[scName] || scName, ...cyan };
  }

  _drawMatrixWall(ctx, cw, ch, sc, isEn, S, fontText, fontNum, batchSummary, progress) {
    const order = [
      'A1_SYNC_OVERHEAT',
      'A2_STAGGER_CROSSFIRE',
      'A3_MAXIM_WATERCOOLED',
      'B1_MORALE_OPEN',
      'B2_CANYON_30M',
      'C1_CAVALRY_AIRCOOLED',
      'C1_CAVALRY_MAXIM',
      'C2_NIGHT_SMOKE_ARROWS',
    ];
    // 严格控制在 y = 4% .. 80% 之间，绝不侵犯底部 85% 硬字幕区！
    const padX = 76 * sc;
    const topY = 40 * sc;
    const panelW = cw - padX * 2;
    const panelH = ch * 0.742;

    ctx.save();
    roundRectPath(ctx, padX, topY, panelW, panelH, 18 * sc);
    ctx.fillStyle = 'rgba(7, 13, 24, 0.84)';
    ctx.fill();
    ctx.lineWidth = 2.5 * sc;
    ctx.strokeStyle = 'rgba(34, 211, 238, 0.78)';
    ctx.stroke();

    // 标题栏
    ctx.font = `700 ${Math.round((isEn ? 42 : 48) * sc)}px ${fontText}`;
    ctx.fillStyle = '#F8FAFC';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(S.matrixTitle, padX + 36 * sc, topY + 24 * sc);

    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#38BDF8';
    ctx.fillText(S.matrixSubtitle, padX + 36 * sc, topY + 84 * sc);

    // 右上白名单 REC CAM-01
    ctx.fillStyle = '#FF3B5C';
    ctx.beginPath();
    ctx.arc(padX + panelW - 180 * sc, topY + 42 * sc, 5.5 * sc, 0, Math.PI * 2);
    ctx.fill();
    ctx.font = `700 ${Math.round(22 * sc)}px ${fontNum}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.camTag, padX + panelW - 166 * sc, topY + 43 * sc);

    // 表头
    const hdrY = topY + 128 * sc;
    const colsX = [
      padX + 36 * sc,
      padX + 465 * sc,
      padX + 745 * sc,
      padX + 925 * sc,
      padX + 1125 * sc,
      padX + 1320 * sc,
    ];
    ctx.font = `700 ${Math.round((isEn ? 22 : 24) * sc)}px ${fontText}`;
    ctx.fillStyle = '#94A3B8';
    ctx.textBaseline = 'middle';
    ctx.fillText(S.matrixColSc, colsX[0], hdrY);
    ctx.fillText(S.matrixColHold, colsX[1], hdrY);
    ctx.fillText(S.matrixColTime, colsX[2], hdrY);
    ctx.fillText(S.matrixColCas, colsX[3], hdrY);
    ctx.fillText(S.matrixColAmmo, colsX[4], hdrY);
    ctx.fillText(S.matrixColVerdict, colsX[5], hdrY);

    ctx.strokeStyle = 'rgba(56, 189, 248, 0.35)';
    ctx.lineWidth = 1.6 * sc;
    ctx.beginPath();
    ctx.moveTo(padX + 28 * sc, hdrY + 22 * sc);
    ctx.lineTo(padX + panelW - 28 * sc, hdrY + 22 * sc);
    ctx.stroke();

    const rowH = (panelH - 178 * sc) / 8;
    const visibleCount = Math.max(1, Math.ceil(order.length * clamp(progress, 0.1, 1.0)));

    for (let i = 0; i < visibleCount; i++) {
      const scKey = order[i];
      const rec = batchSummary[scKey];
      if (!rec) continue;
      const ry = hdrY + 32 * sc + i * rowH;
      const holdPct = Math.round(rec.defense_hold_rate * 100);
      const isWin = holdPct >= 50;

      roundRectPath(ctx, padX + 26 * sc, ry, panelW - 52 * sc, rowH - 8 * sc, 10 * sc);
      ctx.fillStyle = isWin ? 'rgba(10, 32, 46, 0.78)' : 'rgba(42, 12, 22, 0.72)';
      ctx.fill();
      ctx.lineWidth = 1.5 * sc;
      ctx.strokeStyle = isWin ? 'rgba(34, 211, 238, 0.52)' : 'rgba(244, 63, 94, 0.52)';
      ctx.stroke();

      const midY = ry + (rowH - 8 * sc) * 0.52;
      ctx.font = `700 ${Math.round((isEn ? 23 : 26) * sc)}px ${fontText}`;
      ctx.fillStyle = '#F8FAFC';
      ctx.textAlign = 'left';
      ctx.fillText(S.scTitles[scKey] || scKey, colsX[0], midY);

      // 守住率进度条 + 百分比
      const barW = 148 * sc;
      const barH = 14 * sc;
      roundRectPath(ctx, colsX[1], midY - barH * 0.5, barW, barH, 6 * sc);
      ctx.fillStyle = 'rgba(6, 12, 22, 0.90)';
      ctx.fill();
      if (holdPct > 0) {
        roundRectPath(ctx, colsX[1], midY - barH * 0.5, barW * (holdPct / 100), barH, 6 * sc);
        ctx.fillStyle = '#22D3EE';
        ctx.fill();
      } else {
        roundRectPath(ctx, colsX[1], midY - barH * 0.5, 10 * sc, barH, 5 * sc);
        ctx.fillStyle = '#F43F5E';
        ctx.fill();
      }
      ctx.font = `700 ${Math.round(28 * sc)}px ${fontNum}`;
      ctx.fillStyle = isWin ? '#22D3EE' : '#FF4D6D';
      ctx.fillText(`${holdPct}%`, colsX[1] + barW + 14 * sc, midY + 1 * sc);

      ctx.font = `700 ${Math.round(27 * sc)}px ${fontNum}`;
      ctx.fillStyle = '#E2E8F0';
      ctx.fillText(`${rec.end_time_mean.toFixed(1)}s`, colsX[2], midY + 1 * sc);
      ctx.fillStyle = '#FACC15';
      ctx.fillText(`${Math.round(rec.casualties_mean).toLocaleString('en-US')}`, colsX[3], midY + 1 * sc);
      ctx.fillStyle = '#7DD3FC';
      ctx.fillText(`${rec.ammo_kg_mean.toFixed(1)} kg`, colsX[4], midY + 1 * sc);

      ctx.font = `700 ${Math.round((isEn ? 21 : 24) * sc)}px ${fontText}`;
      ctx.fillStyle = isWin ? '#67E8F9' : '#FCA5A5';
      ctx.fillText(S.matrixVerdicts[scKey] || '', colsX[5], midY);
    }
    ctx.restore();
  }
}
