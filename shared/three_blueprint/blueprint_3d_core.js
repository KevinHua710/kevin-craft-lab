/**
 * Kevin造物局 · L2 3D 战术蓝图核心渲染引擎 (blueprint_3d_core.js)
 * 适用范围：EP08+ 正式工程底座 (_episode_template/l2_3d_engine/)
 *
 * 核心能力与视觉铁律：
 * 1. 深海暗黑美学 (#0A111D ~ #070C16) + 校准 UnrealBloomPass (threshold=0.72, strength=0.42, radius=0.35)；
 * 2. 统一资产加载与自动回退 loadBlueprintAsset(name, fallbackBuilder)：优先加载 assets/models/<name>.glb
 *    并自动剥离原贴图覆写为 #0E1F38 (opacity 0.78) + 高饱和冷青 #22D3EE EdgesGeometry(18) 工业蓝图；
 * 3. 精修①：拉远 20° 俯冲距离 (+18%) 保留充裕四周呼吸边距 + 近相机自动淡出机制 (< 8.0m 彻底隐身) 消灭立柱穿镜；
 * 4. 精修②：车道线亮度压暗 30% + 提纯主角冷青 #22D3EE 线框（侧翻平滑过渡至 #F43F5E）+ 3D 弹跳火花加密 2.8x；
 * 5. 通用物理弹簧阻尼相机云台 (SpringDampedCameraRig) 与 0.12s 微顿帧/10% 暗猩红瞬闪控制器 (HitStopController)。
 */

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

export const PALETTE = Object.freeze({
  BG_DEEP: 0x070C16,
  ASPHALT: 0x0A111D,
  GRID_FAINT: 0x142236,
  BODY_MATTE_BLUE: 0x0E1F38,
  // 压暗 30% 后的高架车道虚线与实线（严防背景线条抢主角视觉焦点）
  LANE_DASH: 0x294358,
  LANE_SOLID: 0x304E66,
  GUARDRAIL_BODY: 0x132234,
  GUARDRAIL_TRIM: 0x16384F,
  // 提纯高饱和冷青 #22D3EE（HDR 低红高青蓝，绝不发白）与警示猩红 #F43F5E
  HERO_CYAN_HDR: new THREE.Color(0.08, 1.08, 1.34),
  HERO_CRIMSON_HDR: new THREE.Color(1.42, 0.16, 0.30),
  TRAFFIC_CYAN_DIM: new THREE.Color(0.028, 0.31, 0.39), // 背景车流维持 30%~35% 暗青低亮度
});

export function clamp(v, lo, hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

export function lerp(a, b, t) {
  return a + (b - a) * t;
}

export function smoothstep(x) {
  const t = clamp(x, 0, 1);
  return t * t * (3 - 2 * t);
}

export function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// ============================================================================
// 1. 0.12s 暴击微顿帧 (Hit-Stop) + 10% 外圈暗猩红瞬闪控制器
// ============================================================================
export class HitStopController {
  /**
   * @param {Array<{tEventVid: number, holdDur?: number, recDur?: number, slowRate?: number}>} events
   */
  constructor(events = []) {
    this.events = events.map(ev => ({
      tEventVid: ev.tEventVid,
      holdDur: ev.holdDur ?? 0.12,
      recDur: ev.recDur ?? 0.28,
      slowRate: ev.slowRate ?? 0.08,
    }));
  }

  /**
   * 输入线性视频时间 tVid 与起始仿真时间 tSimStart，返回 { tSim, hitIntensity ∈ [0, 1] }。
   */
  evaluate(tVid, tSimStart) {
    let totalLag = 0.0;
    let maxImp = 0.0;
    for (const ev of this.events) {
      const dt = tVid - ev.tEventVid;
      if (dt <= 0) continue;
      const maxLag = ev.holdDur * (1.0 - ev.slowRate);
      if (dt <= ev.holdDur) {
        totalLag += dt * (1.0 - ev.slowRate);
        maxImp = Math.max(maxImp, 1.0 - 0.15 * (dt / ev.holdDur));
      } else if (dt <= ev.holdDur + ev.recDur) {
        const u = (dt - ev.holdDur) / ev.recDur;
        totalLag += maxLag * 0.5 * (1.0 + Math.cos(Math.PI * u));
        maxImp = Math.max(maxImp, Math.exp(-u * 4.8) * 0.85);
      }
    }
    return { tSim: tSimStart + tVid - totalLag, hitIntensity: maxImp };
  }
}

// ============================================================================
// 2. 通用资产加载器 + 自动回退槽 loadBlueprintAsset(name, fallbackBuilder)
// ============================================================================
const _glbCache = new Map();

export async function preloadGlbAsset(name, modelsBaseUrl = '../assets/models') {
  const key = `${modelsBaseUrl}/${name}.glb`;
  if (_glbCache.has(key)) return _glbCache.get(key);
  try {
    const resp = await fetch(key, { method: 'HEAD' });
    if (resp.ok) {
      const loader = new GLTFLoader();
      const gltf = await loader.loadAsync(key);
      _glbCache.set(key, gltf.scene);
      return gltf.scene;
    }
  } catch (_) {
    // 无外部 GLB 时静默回退程序化几何体
  }
  _glbCache.set(key, null);
  return null;
}

/**
 * 统一加载并工业蓝图化 3D 资产：
 * - 若 assets/models/<name>.glb 存在，自动剥离原贴图并统一覆写为深海哑光蓝 #0E1F38 + #22D3EE EdgesGeometry(18)；
 * - 若不存在，则无缝调用 fallbackBuilder(options) 构建程序化流线工业蓝图几何体。
 */
export async function loadBlueprintAsset(name, fallbackBuilder, options = {}) {
  const {
    isHero = true,
    modelsBaseUrl = '../assets/models',
    targetLength = 4.65,
    edgeThresholdAngle = 18,
  } = options;

  const glbScene = await preloadGlbAsset(name, modelsBaseUrl);
  if (!glbScene) {
    return fallbackBuilder({ ...options, isHero });
  }

  const root = new THREE.Group();
  const chassisPivot = new THREE.Group();
  root.add(chassisPivot);

  const bodyMat = new THREE.MeshStandardMaterial({
    color: isHero ? PALETTE.BODY_MATTE_BLUE : 0x0A1629,
    emissive: isHero ? 0x051324 : 0x020811,
    emissiveIntensity: isHero ? 0.50 : 0.22,
    roughness: 0.84,
    metalness: 0.16,
    transparent: true,
    opacity: isHero ? 0.78 : 0.68,
    side: THREE.DoubleSide,
  });
  const wireMat = new THREE.LineBasicMaterial({
    color: isHero ? PALETTE.HERO_CYAN_HDR.clone() : PALETTE.TRAFFIC_CYAN_DIM.clone(),
    transparent: true,
    opacity: isHero ? 0.98 : 0.72,
  });

  const clone = glbScene.clone(true);
  const box = new THREE.Box3().setFromObject(clone);
  const sz = box.getSize(new THREE.Vector3());
  const scale = targetLength / Math.max(0.01, Math.max(sz.x, sz.z));
  clone.scale.setScalar(scale);
  const box2 = new THREE.Box3().setFromObject(clone);
  const ctr = box2.getCenter(new THREE.Vector3());
  clone.position.set(-ctr.x, -box2.min.y, -ctr.z);

  clone.traverse(obj => {
    if (obj.isMesh && obj.geometry) {
      // 剥离原材质与贴图，强制统一频道暗黑工业蓝图风格
      obj.material = bodyMat;
      const edges = new THREE.LineSegments(
        new THREE.EdgesGeometry(obj.geometry, edgeThresholdAngle),
        wireMat
      );
      obj.add(edges);
    }
  });
  chassisPivot.add(clone);
  return { root, chassisPivot, wireMat, tlMat: null, wheelPivots: [], usingGlb: true };
}

// ============================================================================
// 3. 程序化流线工业蓝图几何体工具库（四门溜背轿车 / 重卡 / 电动车 / 人形）
// ============================================================================
function buildLoftedGeometry(sections) {
  const nSec = sections.length;
  const nRing = sections[0].length;
  const positions = [];
  const indices = [];

  for (let s = 0; s < nSec; s++) {
    for (let r = 0; r < nRing; r++) {
      const p = sections[s][r];
      positions.push(p.x, p.y, p.z);
    }
  }
  for (let s = 0; s < nSec - 1; s++) {
    for (let r = 0; r < nRing; r++) {
      const rn = (r + 1) % nRing;
      const a = s * nRing + r;
      const b = s * nRing + rn;
      const c = (s + 1) * nRing + rn;
      const d = (s + 1) * nRing + r;
      indices.push(a, b, c, a, c, d);
    }
  }
  const capStart = positions.length / 3;
  let cx0 = 0, cy0 = 0, cz0 = 0;
  for (const p of sections[0]) { cx0 += p.x; cy0 += p.y; cz0 += p.z; }
  positions.push(cx0 / nRing, cy0 / nRing, cz0 / nRing);
  for (let r = 0; r < nRing; r++) indices.push(capStart, (r + 1) % nRing, r);

  const capEnd = positions.length / 3;
  const last = sections[nSec - 1];
  let cx1 = 0, cy1 = 0, cz1 = 0;
  for (const p of last) { cx1 += p.x; cy1 += p.y; cz1 += p.z; }
  positions.push(cx1 / nRing, cy1 / nRing, cz1 / nRing);
  const baseLast = (nSec - 1) * nRing;
  for (let r = 0; r < nRing; r++) indices.push(capEnd, baseLast + r, baseLast + ((r + 1) % nRing));

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

let _sharedSedanGeos = null;
let _sharedHeadlightTex = null;
let _sharedSparkDotTex = null;

function getSharedHeadlightConeTexture() {
  if (_sharedHeadlightTex) return _sharedHeadlightTex;
  const c = document.createElement('canvas');
  c.width = 256;
  c.height = 128;
  const g = c.getContext('2d');
  const grad = g.createLinearGradient(0, 64, 256, 64);
  grad.addColorStop(0.0, 'rgba(110, 218, 255, 0.50)');
  grad.addColorStop(0.35, 'rgba(34, 211, 238, 0.20)');
  grad.addColorStop(1.0, 'rgba(10, 38, 70, 0.0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 256, 128);
  g.globalCompositeOperation = 'destination-in';
  const vGrad = g.createLinearGradient(0, 0, 0, 128);
  vGrad.addColorStop(0.0, 'rgba(0,0,0,0)');
  vGrad.addColorStop(0.24, 'rgba(0,0,0,1)');
  vGrad.addColorStop(0.76, 'rgba(0,0,0,1)');
  vGrad.addColorStop(1.0, 'rgba(0,0,0,0)');
  g.fillStyle = vGrad;
  g.fillRect(0, 0, 256, 128);
  _sharedHeadlightTex = new THREE.CanvasTexture(c);
  return _sharedHeadlightTex;
}

export function getSharedSparkDotTexture() {
  if (_sharedSparkDotTex) return _sharedSparkDotTex;
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 64;
  const g = c.getContext('2d');
  const rg = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  rg.addColorStop(0.0, 'rgba(255, 255, 238, 1.0)');
  rg.addColorStop(0.30, 'rgba(255, 198, 78, 0.94)');
  rg.addColorStop(0.65, 'rgba(255, 96, 22, 0.42)');
  rg.addColorStop(1.0, 'rgba(255, 36, 0, 0.0)');
  g.fillStyle = rg;
  g.fillRect(0, 0, 64, 64);
  _sharedSparkDotTex = new THREE.CanvasTexture(c);
  return _sharedSparkDotTex;
}

function getSharedSedanGeos() {
  if (_sharedSedanGeos) return _sharedSedanGeos;

  // 1) 下车身带四轮切空轮拱 + 3 段流线倒角 + 3D 鼻尾收窄 (4.65m × 1.85m × 1.42m)
  const lowerShape = new THREE.Shape();
  const xRear = -2.325, xFront = +2.325;
  const rxRear = -1.38, rxFront = +1.36;
  const archR = 0.425, archCy = 0.34;

  lowerShape.moveTo(xFront - 0.04, 0.21);
  lowerShape.lineTo(rxFront + archR + 0.03, 0.20);
  for (let i = 0; i <= 12; i++) {
    const ang = (i / 12) * Math.PI;
    lowerShape.lineTo(rxFront + Math.cos(ang) * archR, Math.max(0.20, archCy + Math.sin(ang) * archR));
  }
  lowerShape.lineTo(rxRear + archR + 0.03, 0.20);
  for (let i = 0; i <= 12; i++) {
    const ang = (i / 12) * Math.PI;
    lowerShape.lineTo(rxRear + Math.cos(ang) * archR, Math.max(0.20, archCy + Math.sin(ang) * archR));
  }
  lowerShape.lineTo(xRear + 0.06, 0.24);
  lowerShape.lineTo(xRear, 0.42);
  lowerShape.lineTo(xRear + 0.04, 0.78);
  lowerShape.quadraticCurveTo(xRear + 0.14, 0.90, -1.78, 0.89);
  lowerShape.lineTo(+1.12, 0.82);
  lowerShape.quadraticCurveTo(+1.78, 0.75, +2.24, 0.56);
  lowerShape.quadraticCurveTo(+2.34, 0.44, xFront - 0.04, 0.21);

  const lowerGeo = new THREE.ExtrudeGeometry(lowerShape, {
    depth: 1.59,
    bevelEnabled: true,
    bevelThickness: 0.13,
    bevelSize: 0.075,
    bevelSegments: 3,
  });
  lowerGeo.translate(0, 0, -1.59 * 0.5);
  const posL = lowerGeo.attributes.position;
  for (let i = 0; i < posL.count; i++) {
    const px = posL.getX(i);
    const py = posL.getY(i);
    let pz = posL.getZ(i);
    let taper = 1.0;
    if (px > 1.45) {
      const u = clamp((px - 1.45) / (2.35 - 1.45), 0, 1);
      taper -= 0.15 * u * u;
    } else if (px < -1.55) {
      const u = clamp((-1.55 - px) / (2.35 - 1.55), 0, 1);
      taper -= 0.11 * u * u;
    }
    if (py > 0.62) taper -= 0.045 * clamp((py - 0.62) / 0.30, 0, 1);
    posL.setZ(i, pz * taper);
  }
  posL.needsUpdate = true;
  lowerGeo.computeVertexNormals();

  // 2) 流畅溜背温室座舱
  const cabinStations = [
    [+1.16, 0.78, 0.84, 0.78, 0.70],
    [+0.68, 0.80, 1.18, 0.80, 0.64],
    [+0.28, 0.82, 1.39, 0.81, 0.60],
    [-0.22, 0.83, 1.42, 0.81, 0.59],
    [-0.78, 0.85, 1.35, 0.80, 0.58],
    [-1.34, 0.86, 1.12, 0.78, 0.61],
    [-1.82, 0.86, 0.90, 0.75, 0.66],
  ];
  const cabinGeo = buildLoftedGeometry(cabinStations.map(([x, yb, yt, wb, wt]) => {
    const yMid = yb + (yt - yb) * 0.56;
    const wMid = wb * 0.55 + wt * 0.45;
    return [
      { x, y: yb, z: -wb },
      { x, y: yMid, z: -wMid },
      { x, y: yt, z: -wt },
      { x, y: yt + 0.025, z: 0 },
      { x, y: yt, z: +wt },
      { x, y: yMid, z: +wMid },
      { x, y: yb, z: +wb },
    ];
  }));

  function makeQuadGeo(p0, p1, p2, p3) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute([...p0, ...p1, ...p2, ...p3], 3));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    g.computeVertexNormals();
    return g;
  }
  const wsFrontGeo = makeQuadGeo([+1.14, 0.85, -0.68], [+1.14, 0.85, +0.68], [+0.32, 1.38, +0.58], [+0.32, 1.38, -0.58]);
  const wsRearGeo = makeQuadGeo([-0.82, 1.34, -0.56], [-0.82, 1.34, +0.56], [-1.76, 0.91, +0.64], [-1.76, 0.91, -0.64]);

  function makeSideWindowGeo(s) {
    const g = new THREE.BufferGeometry();
    const verts = [
      +0.88, 0.89, s * 0.775, +0.02, 0.89, s * 0.795, +0.02, 1.33, s * 0.620, +0.36, 1.33, s * 0.625,
      -0.06, 0.89, s * 0.795, -1.26, 0.91, s * 0.765, -0.78, 1.29, s * 0.615, -0.06, 1.33, s * 0.620,
    ];
    g.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
    g.setIndex(s > 0 ? [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7] : [0, 2, 1, 0, 3, 2, 4, 6, 5, 4, 7, 6]);
    g.computeVertexNormals();
    return g;
  }

  const tireGeo = new THREE.CylinderGeometry(0.34, 0.34, 0.25, 24);
  tireGeo.rotateX(Math.PI * 0.5);
  const rimRingGeo = new THREE.TorusGeometry(0.23, 0.016, 8, 24);
  const hubCapGeo = new THREE.CylinderGeometry(0.065, 0.065, 0.265, 12);
  hubCapGeo.rotateX(Math.PI * 0.5);
  const spokeGeo = new THREE.BoxGeometry(0.43, 0.024, 0.024);
  const mirrorGeo = new THREE.BoxGeometry(0.18, 0.10, 0.22);

  _sharedSedanGeos = {
    lowerGeo,
    cabinGeo,
    wsFrontGeo,
    wsRearGeo,
    sideWinL: makeSideWindowGeo(-1),
    sideWinR: makeSideWindowGeo(+1),
    tireGeo,
    rimRingGeo,
    hubCapGeo,
    spokeGeo,
    mirrorGeo,
  };
  return _sharedSedanGeos;
}

/**
 * 程序化四门溜背工业蓝图轿车构建器 (4.65m × 1.85m × 1.42m)
 */
export function createProceduralSedanBuilder({ isHero = true } = {}) {
  const geos = getSharedSedanGeos();
  const root = new THREE.Group();
  const chassisPivot = new THREE.Group();
  root.add(chassisPivot);

  const bodyMat = new THREE.MeshStandardMaterial({
    color: isHero ? PALETTE.BODY_MATTE_BLUE : 0x0A1629,
    emissive: isHero ? 0x051324 : 0x020811,
    emissiveIntensity: isHero ? 0.52 : 0.22,
    roughness: 0.84,
    metalness: 0.16,
    transparent: true,
    opacity: isHero ? 0.78 : 0.68,
    side: THREE.DoubleSide,
  });

  // 精修②：提纯高饱和冷青 #22D3EE 结构线框（周边车流保持 30%~35% 低亮度）
  const wireMat = new THREE.LineBasicMaterial({
    color: isHero ? PALETTE.HERO_CYAN_HDR.clone() : PALETTE.TRAFFIC_CYAN_DIM.clone(),
    transparent: true,
    opacity: isHero ? 0.98 : 0.70,
  });

  const glassMat = new THREE.MeshStandardMaterial({
    color: 0x06101E,
    roughness: 0.35,
    metalness: 0.28,
    transparent: true,
    opacity: 0.86,
    side: THREE.DoubleSide,
  });
  const glassWireMat = new THREE.LineBasicMaterial({
    color: isHero ? 0x16B8D4 : 0x0D4257,
    transparent: true,
    opacity: isHero ? 0.78 : 0.40,
  });

  const lowerMesh = new THREE.Mesh(geos.lowerGeo, bodyMat);
  lowerMesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geos.lowerGeo, 18), wireMat));
  chassisPivot.add(lowerMesh);

  const cabinMesh = new THREE.Mesh(geos.cabinGeo, bodyMat);
  cabinMesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geos.cabinGeo, 18), wireMat));
  chassisPivot.add(cabinMesh);

  for (const wg of [geos.wsFrontGeo, geos.wsRearGeo, geos.sideWinL, geos.sideWinR]) {
    const wm = new THREE.Mesh(wg, glassMat);
    wm.add(new THREE.LineSegments(new THREE.EdgesGeometry(wg, 15), glassWireMat));
    chassisPivot.add(wm);
  }

  const hoodLinesGeo = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(+1.10, 0.835, -0.58), new THREE.Vector3(+2.14, 0.605, -0.44),
    new THREE.Vector3(+1.10, 0.835, +0.58), new THREE.Vector3(+2.14, 0.605, +0.44),
    new THREE.Vector3(+0.92, 0.56, -0.92), new THREE.Vector3(-0.96, 0.60, -0.92),
    new THREE.Vector3(+0.92, 0.56, +0.92), new THREE.Vector3(-0.96, 0.60, +0.92),
  ]);
  chassisPivot.add(new THREE.LineSegments(hoodLinesGeo, glassWireMat));

  for (const s of [-1, 1]) {
    const mMesh = new THREE.Mesh(geos.mirrorGeo, bodyMat);
    mMesh.position.set(+0.80, 0.90, s * 0.96);
    mMesh.rotation.y = s * 0.22;
    mMesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geos.mirrorGeo, 20), wireMat));
    chassisPivot.add(mMesh);
  }

  // 锐利前大灯眉 + 淡圆锥体积前照灯光束
  const hlMat = new THREE.MeshBasicMaterial({
    color: isHero ? new THREE.Color(1.15, 1.48, 1.65) : new THREE.Color(0.45, 0.65, 0.78),
  });
  for (const sz of [-0.56, +0.56]) {
    const hl = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.055, 0.34), hlMat);
    hl.position.set(+2.26, 0.53, sz);
    hl.rotation.y = sz > 0 ? -0.22 : 0.22;
    chassisPivot.add(hl);
  }

  const beamLen = isHero ? 8.2 : 6.2;
  const beamW = isHero ? 2.85 : 2.20;
  const beam = new THREE.Mesh(
    new THREE.PlaneGeometry(beamLen, beamW),
    new THREE.MeshBasicMaterial({
      map: getSharedHeadlightConeTexture(),
      transparent: true,
      opacity: isHero ? 0.28 : 0.12,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
  );
  beam.rotation.x = -Math.PI * 0.5;
  beam.position.set(+2.30 + beamLen * 0.5, 0.04, 0);
  chassisPivot.add(beam);

  // 贴合车尾轮廓的极细 LED 猩红尾灯带（绝不画大红球！）
  const tlMat = new THREE.MeshBasicMaterial({
    color: isHero ? new THREE.Color(0.30, 0.04, 0.08) : new THREE.Color(0.46, 0.07, 0.12),
  });
  for (const sz of [-0.54, +0.54]) {
    const tl = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.055, 0.48), tlMat);
    tl.position.set(-2.30, 0.74, sz);
    tl.rotation.y = sz > 0 ? 0.16 : -0.16;
    chassisPivot.add(tl);
  }

  // 四轮：暗色橡胶胎 + 细冷青多辐轮毂圈
  const wheelSpecs = [
    [+1.36, 0.34, -0.84],
    [+1.36, 0.34, +0.84],
    [-1.38, 0.34, -0.84],
    [-1.38, 0.34, +0.84],
  ];
  const wheelPivots = [];
  const tireMat = new THREE.MeshStandardMaterial({ color: 0x090F1A, roughness: 0.92, metalness: 0.08 });
  const hubMat = new THREE.MeshBasicMaterial({ color: isHero ? 0x166A86 : 0x0B2E3D });

  for (let wi = 0; wi < 4; wi++) {
    const wp = new THREE.Group();
    const [wx, wy, wz] = wheelSpecs[wi];
    wp.position.set(wx, wy, wz);
    const spinGroup = new THREE.Group();
    wp.add(spinGroup);

    spinGroup.add(new THREE.Mesh(geos.tireGeo, tireMat));
    const rimMat = new THREE.MeshBasicMaterial({
      color: isHero ? new THREE.Color(0.10, 0.88, 1.06) : new THREE.Color(0.05, 0.25, 0.33),
    });
    const sideOut = wz < 0 ? -0.125 : +0.125;
    const rimRing = new THREE.Mesh(geos.rimRingGeo, rimMat);
    rimRing.position.z = sideOut;
    spinGroup.add(rimRing);
    spinGroup.add(new THREE.Mesh(geos.hubCapGeo, hubMat));
    for (let si = 0; si < 5; si++) {
      const sp = new THREE.Mesh(geos.spokeGeo, rimMat);
      sp.position.z = sideOut * 0.92;
      sp.rotation.z = (si / 5) * Math.PI;
      spinGroup.add(sp);
    }
    chassisPivot.add(wp);
    wheelPivots.push({ pivot: wp, spinGroup, rimMat, basePos: new THREE.Vector3(wx, wy, wz) });
  }

  return { root, chassisPivot, wireMat, tlMat, wheelPivots, usingGlb: false };
}

/** 通用程序化回退：重卡 / 电动车 / 人形（供 EP08+ 多题材直接复用） */
export function createProceduralTruckBuilder({ isHero = false } = {}) {
  const root = new THREE.Group();
  const chassisPivot = new THREE.Group();
  root.add(chassisPivot);
  const bodyMat = new THREE.MeshStandardMaterial({
    color: PALETTE.BODY_MATTE_BLUE, roughness: 0.85, metalness: 0.15, transparent: true, opacity: 0.78,
  });
  const wireMat = new THREE.LineBasicMaterial({
    color: isHero ? PALETTE.HERO_CYAN_HDR.clone() : PALETTE.TRAFFIC_CYAN_DIM.clone(),
  });
  for (const [geo, pos] of [
    [new THREE.BoxGeometry(6.8, 2.4, 2.45), [-1.1, 1.85, 0]],
    [new THREE.BoxGeometry(2.1, 2.1, 2.35), [+3.45, 1.65, 0]],
  ]) {
    const m = new THREE.Mesh(geo, bodyMat);
    m.position.set(...pos);
    m.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo, 18), wireMat));
    chassisPivot.add(m);
  }
  return { root, chassisPivot, wireMat, tlMat: null, wheelPivots: [], usingGlb: false };
}

export function createProceduralEbikeBuilder({ isHero = true } = {}) {
  const root = new THREE.Group();
  const chassisPivot = new THREE.Group();
  root.add(chassisPivot);
  const bodyMat = new THREE.MeshStandardMaterial({
    color: PALETTE.BODY_MATTE_BLUE, roughness: 0.84, metalness: 0.16, transparent: true, opacity: 0.78,
  });
  const wireMat = new THREE.LineBasicMaterial({
    color: isHero ? PALETTE.HERO_CYAN_HDR.clone() : PALETTE.TRAFFIC_CYAN_DIM.clone(),
  });
  for (const [geo, pos] of [
    [new THREE.BoxGeometry(1.55, 0.42, 0.52), [0, 0.56, 0]],
    [new THREE.BoxGeometry(0.42, 0.55, 0.46), [+0.52, 0.86, 0]],
  ]) {
    const m = new THREE.Mesh(geo, bodyMat);
    m.position.set(...pos);
    m.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo, 18), wireMat));
    chassisPivot.add(m);
  }
  return { root, chassisPivot, wireMat, tlMat: null, wheelPivots: [], usingGlb: false };
}

export function createProceduralHumanBuilder({ isHero = false } = {}) {
  const root = new THREE.Group();
  const chassisPivot = new THREE.Group();
  root.add(chassisPivot);
  const bodyMat = new THREE.MeshStandardMaterial({
    color: PALETTE.BODY_MATTE_BLUE, roughness: 0.84, metalness: 0.12, transparent: true, opacity: 0.78,
  });
  const wireMat = new THREE.LineBasicMaterial({
    color: isHero ? PALETTE.HERO_CYAN_HDR.clone() : PALETTE.TRAFFIC_CYAN_DIM.clone(),
  });
  const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.20, 0.92, 4, 10), bodyMat);
  torso.position.set(0, 0.86, 0);
  torso.add(new THREE.LineSegments(new THREE.EdgesGeometry(torso.geometry, 18), wireMat));
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.13, 10, 8), bodyMat);
  head.position.set(0, 1.56, 0);
  chassisPivot.add(torso, head);
  return { root, chassisPivot, wireMat, tlMat: null, wheelPivots: [], usingGlb: false };
}

// ============================================================================
// 4. 弹簧阻尼电影运镜控制器 (SpringDampedCameraRig)
//    支持 40° 战术斜俯视 <-> 20° 贴地俯冲 (+18% 呼吸距离) <-> 32° 侧后跟拍 <-> Free Orbit
// ============================================================================
export class SpringDampedCameraRig {
  constructor(camera, controls, { wn = 8.4, zeta = 0.68 } = {}) {
    this.camera = camera;
    this.controls = controls;
    this.wn = wn;
    this.zeta = zeta;
    this.trajectory = [];
    this.freeOrbit = false;
  }

  /**
   * 预积分相对车体局部偏移的物理二阶弹簧阻尼轨迹（100% 确定性且不丢车裁切）。
   * @param {Array} frames - 帧数组
   * @param {Function} evalOffsetFn - (frame) => { off: Vector3, lookOff: Vector3, shake: number }
   */
  precompute(frames, evalOffsetFn) {
    this.trajectory = [];
    if (!frames.length) return;
    const init0 = evalOffsetFn(frames[0]);
    const curOff = init0.off.clone();
    const velOff = new THREE.Vector3();
    const curLookOff = init0.lookOff.clone();
    const velLookOff = new THREE.Vector3();

    const subSteps = 4;
    const dtSub = (1.0 / 60.0) / subSteps;
    const wn = this.wn;
    const zeta = this.zeta;

    for (let fi = 0; fi < frames.length; fi++) {
      const fr = frames[fi];
      const e = fr.ego;
      const tgt = evalOffsetFn(fr);
      if (fi > 0) {
        for (let s = 0; s < subSteps; s++) {
          const accP = tgt.off.clone().sub(curOff).multiplyScalar(wn * wn)
            .sub(velOff.clone().multiplyScalar(2 * zeta * wn));
          velOff.addScaledVector(accP, dtSub);
          curOff.addScaledVector(velOff, dtSub);

          const wnL = wn * 1.15;
          const accL = tgt.lookOff.clone().sub(curLookOff).multiplyScalar(wnL * wnL)
            .sub(velLookOff.clone().multiplyScalar(2 * 0.78 * wnL));
          velLookOff.addScaledVector(accL, dtSub);
          curLookOff.addScaledVector(velLookOff, dtSub);
        }
      }
      const pos = new THREE.Vector3(e.x + curOff.x, curOff.y, e.y + curOff.z);
      const look = new THREE.Vector3(e.x + curLookOff.x, curLookOff.y, e.y + curLookOff.z);
      const shake = tgt.shake || 0.0;
      if (shake > 0.004) {
        const tv = fr.t_vid;
        pos.x += Math.sin(tv * 83.0) * shake;
        pos.y += Math.cos(tv * 97.0) * shake * 0.7;
        pos.z += Math.sin(tv * 71.0) * shake;
      }
      this.trajectory.push({ pos, look });
    }
  }

  /**
   * 标准高速 4 段式电影运镜预设（已落实精修①：20° 俯冲距离拉远 +18%，四周留足呼吸边距）
   */
  static defaultHighwayOffsetFn(fr) {
    const tVid = fr.t_vid;

    // 1) 40° 战术斜俯视跟拍 (0.00~0.50s)
    const offA = new THREE.Vector3(-12.2, 13.8, +10.8);
    const lookA = new THREE.Vector3(+2.2, 0.72, +0.2);

    // 2) 20° 左前低机位贴地俯冲 (0.50~1.65s)：距离较 v2 (+6.8,3.55,-7.8) 拉远 ~18%，绝不贴脸或切角！
    const offB = new THREE.Vector3(+8.0, 4.18, -9.2);
    const lookB = new THREE.Vector3(+0.3, 0.80, -0.10);

    // 3) 32° 侧后方动态跟拍 (1.65~3.60s)
    const offC = new THREE.Vector3(-11.8, 8.8, -8.8);
    const lookC = new THREE.Vector3(+1.0, 0.85, +0.15);

    // 4) 翻车全景稳态构图 (3.60~5.00s)
    const offD = new THREE.Vector3(-13.6, 9.4, +11.2);
    const lookD = new THREE.Vector3(-0.3, 0.85, +0.30);

    const off = new THREE.Vector3();
    const lookOff = new THREE.Vector3();
    if (tVid < 0.50) {
      const u = tVid / 0.50;
      off.copy(offA).add(new THREE.Vector3(u * 0.9, -u * 0.4, -u * 0.5));
      lookOff.copy(lookA);
    } else if (tVid < 1.65) {
      const u = smoothstep((tVid - 0.50) / 0.82);
      off.lerpVectors(offA, offB, u);
      off.y -= Math.sin(u * Math.PI) * 1.1;
      lookOff.lerpVectors(lookA, lookB, u);
      if (tVid > 1.32) {
        const u2 = smoothstep((tVid - 1.32) / 0.33);
        off.x -= u2 * 1.1;
        off.y += u2 * 0.25;
      }
    } else if (tVid < 3.60) {
      const u = smoothstep((tVid - 1.65) / 1.55);
      const offBEnd = offB.clone().add(new THREE.Vector3(-1.1, 0.25, 0));
      off.lerpVectors(offBEnd, offC, u);
      off.z -= Math.sin(u * Math.PI) * 2.3;
      lookOff.lerpVectors(lookB, lookC, u);
    } else {
      const u = smoothstep((tVid - 3.60) / 1.25);
      off.lerpVectors(offC, offD, u);
      off.x -= Math.sin(u * Math.PI) * 2.6;
      lookOff.lerpVectors(lookC, lookD, u);
    }

    let shake = 0.0;
    if (tVid >= 0.50 && tVid < 1.05) shake += 0.14 * Math.exp(-(tVid - 0.50) * 5.8);
    if (tVid >= 3.81 && tVid < 4.55) shake += 0.22 * Math.exp(-(tVid - 3.81) * 5.0);
    return { off, lookOff, shake };
  }

  applyFrame(fi, ego, forceCinema = false) {
    if (!this.freeOrbit || forceCinema) {
      const pose = this.trajectory[clamp(fi, 0, this.trajectory.length - 1)];
      if (pose) {
        this.camera.position.copy(pose.pos);
        this.camera.lookAt(pose.look);
      }
    } else if (this.controls) {
      this.controls.target.set(ego.x, 0.9, ego.y);
      this.controls.update();
    }
    this.camera.updateMatrixWorld();
  }
}

// ============================================================================
// 5. 核心舞台管理器 Blueprint3DCore（含近相机防穿镜淡出 + 加密 3D 弹跳火花）
// ============================================================================
export class Blueprint3DCore {
  constructor(hostEl, { width = 1920, height = 1080, captureMode = false } = {}) {
    this.width = width;
    this.height = height;
    this.captureMode = captureMode;

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: 'high-performance',
      preserveDrawingBuffer: true,
    });
    this.renderer.setPixelRatio(1);
    this.renderer.setSize(width, height, false);
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.00;
    hostEl.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(PALETTE.BG_DEEP);
    this.scene.fog = new THREE.FogExp2(PALETTE.BG_DEEP, 0.0068);

    this.camera = new THREE.PerspectiveCamera(42, width / height, 0.2, 420);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.enabled = false;

    this.composer = new EffectComposer(this.renderer);
    this.composer.setSize(width, height);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    // 校准后的标准 Bloom 参数
    this.bloomPass = new UnrealBloomPass(
      new THREE.Vector2(width, height),
      0.42, // strength
      0.35, // radius
      0.72  // threshold
    );
    this.composer.addPass(this.bloomPass);
    this.composer.addPass(new OutputPass());

    // 深海暗黑战情室克制照明
    this.scene.add(new THREE.AmbientLight(0x102036, 0.92));
    this.scene.add(new THREE.HemisphereLight(0x28628c, 0x050912, 0.62));
    const keyLight = new THREE.DirectionalLight(0x6fb8e8, 0.82);
    keyLight.position.set(110, 58, -32);
    this.scene.add(keyLight);

    this.sparkLight = new THREE.PointLight(0xff8420, 0.0, 10.5, 1.7);
    this.scene.add(this.sparkLight);
    this.brakeLight = new THREE.PointLight(0xff1e46, 0.0, 7.2, 2.0);
    this.scene.add(this.brakeLight);

    // 精修①：近相机自动淡出障碍物注册表（路灯杆、高架门架、支柱等）
    this._fadeObstacles = [];
    this.cameraRig = new SpringDampedCameraRig(this.camera, this.controls);
  }

  resize(w, h) {
    this.width = w;
    this.height = h;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h, false);
    this.composer.setSize(w, h);
  }

  /**
   * 注册一个可能遮挡/穿镜的垂直结构件（路灯杆/门架/支柱/建筑立柱）。
   * 当相机距离 < fadeEnd (8.0m) 或位于相机与主角连线近轴通道内时，平滑透明直至彻底隐身。
   */
  registerProximityFadeObject(group, anchorPos, { fadeStart = 11.5, fadeEnd = 8.0, rayClearRadius = 2.4 } = {}) {
    const mats = [];
    group.traverse(obj => {
      if (obj.isMesh && obj.material) {
        const cloned = obj.material.clone();
        cloned.transparent = true;
        obj.material = cloned;
        mats.push({ mat: cloned, baseOpacity: cloned.opacity ?? 1.0 });
      }
    });
    this._fadeObstacles.push({
      group,
      anchor: anchorPos.clone(),
      fadeStart,
      fadeEnd,
      rayClearRadius,
      mats,
    });
  }

  updateProximityFade(heroFocusPos = null) {
    const camPos = this.camera.position;
    const segVec = heroFocusPos ? heroFocusPos.clone().sub(camPos) : null;
    const segLenSq = segVec ? Math.max(1e-4, segVec.lengthSq()) : 1.0;

    for (const item of this._fadeObstacles) {
      // 垂直柱体取同高度段最近点（x,z 距离 + y 夹紧到柱体范围 [0, 7.8]）
      const nearY = clamp(camPos.y, 0.0, 7.8);
      const dx = camPos.x - item.anchor.x;
      const dy = camPos.y - nearY;
      const dz = camPos.z - item.anchor.z;
      const dist = Math.hypot(dx, dy, dz);

      let alpha = 1.0;
      if (dist <= item.fadeEnd) {
        alpha = 0.0;
      } else if (dist < item.fadeStart) {
        alpha = smoothstep((dist - item.fadeEnd) / (item.fadeStart - item.fadeEnd));
      }

      // 额外视线走廊防穿帮检测：若杆柱挡在相机与主角之间且距视线轴 < rayClearRadius，同样淡出剔除
      if (alpha > 0.0 && heroFocusPos && segVec) {
        const toObs = new THREE.Vector3(item.anchor.x - camPos.x, 0, item.anchor.z - camPos.z);
        const tProj = clamp((toObs.x * segVec.x + toObs.z * segVec.z) / segLenSq, 0.0, 1.0);
        if (tProj > 0.02 && tProj < 0.96) {
          const px = camPos.x + segVec.x * tProj;
          const pz = camPos.z + segVec.z * tProj;
          const perpD = Math.hypot(item.anchor.x - px, item.anchor.z - pz);
          if (perpD < item.rayClearRadius) {
            alpha = Math.min(alpha, smoothstep((perpD - item.rayClearRadius * 0.55) / (item.rayClearRadius * 0.45)));
          }
        }
      }

      if (alpha <= 0.015) {
        item.group.visible = false;
      } else {
        item.group.visible = true;
        for (const m of item.mats) {
          m.mat.opacity = m.baseOpacity * alpha;
        }
      }
    }
  }

  /**
   * 构建标准暗黑三车道高架桥（#0A111D 炭蓝哑光路面 + 压暗 30% 车道线 + 自动淡出路灯杆与桥墩）
   */
  buildHighwayEnvironment(meta) {
    const ROAD_X0 = -20;
    const ROAD_X1 = 260;
    const ROAD_LEN = ROAD_X1 - ROAD_X0;
    const ROAD_XC = (ROAD_X0 + ROAD_X1) * 0.5;
    const ROAD_W = meta.total_road_width;
    const MAIN_W = meta.main_road_width;
    const LANE_W = meta.lane_width;

    // 低对比度暗柏油 + #142236 极淡战术辅助网格
    const c = document.createElement('canvas');
    c.width = 512;
    c.height = 512;
    const g = c.getContext('2d');
    g.fillStyle = '#0A111D';
    g.fillRect(0, 0, 512, 512);
    for (let i = 0; i < 16000; i++) {
      const rx = (i * 1973 + ((i * 31) & 511)) & 511;
      const ry = (i * 3517 + ((i * 17) & 511)) & 511;
      const delta = ((i * 73) % 11) - 5;
      g.fillStyle = `rgb(${clamp(10 + delta, 5, 20)},${clamp(17 + delta, 9, 28)},${clamp(29 + delta, 16, 42)})`;
      g.fillRect(rx, ry, 2, 2);
    }
    g.strokeStyle = 'rgba(20, 34, 54, 0.78)';
    g.lineWidth = 1.2;
    for (let k = 0; k <= 512; k += 64) {
      g.beginPath(); g.moveTo(k, 0); g.lineTo(k, 512); g.stroke();
      g.beginPath(); g.moveTo(0, k); g.lineTo(512, k); g.stroke();
    }
    g.strokeStyle = 'rgba(25, 44, 70, 0.85)';
    g.lineWidth = 1.6;
    g.strokeRect(1, 1, 510, 510);

    const tex = new THREE.CanvasTexture(c);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.repeat.set(ROAD_LEN / 10.0, ROAD_W / 10.0);
    tex.anisotropy = 8;

    const bridgeGroup = new THREE.Group();
    this.scene.add(bridgeGroup);

    const deckGeo = new THREE.BoxGeometry(ROAD_LEN, 0.95, ROAD_W);
    const deckMesh = new THREE.Mesh(
      deckGeo,
      new THREE.MeshStandardMaterial({ map: tex, roughness: 0.90, metalness: 0.06 })
    );
    deckMesh.position.set(ROAD_XC, -0.475, ROAD_W * 0.5);
    bridgeGroup.add(deckMesh);

    const deckEdges = new THREE.LineSegments(
      new THREE.EdgesGeometry(deckGeo),
      new THREE.LineBasicMaterial({ color: 0x132F46, transparent: true, opacity: 0.60 })
    );
    deckEdges.position.copy(deckMesh.position);
    bridgeGroup.add(deckEdges);

    // 应急车道
    const shMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(ROAD_LEN, meta.shoulder_width),
      new THREE.MeshStandardMaterial({ color: 0x0C1626, roughness: 0.92, metalness: 0.05 })
    );
    shMesh.rotation.x = -Math.PI * 0.5;
    shMesh.position.set(ROAD_XC, 0.006, MAIN_W + meta.shoulder_width * 0.5);
    bridgeGroup.add(shMesh);

    // 精修②：压暗 30% 的车道虚线与实线
    const dashMat = new THREE.MeshBasicMaterial({ color: PALETTE.LANE_DASH });
    const dashGeo = new THREE.PlaneGeometry(4.2, 0.14);
    const dashCountPerLane = Math.floor(ROAD_LEN / 10.0);
    const dashInst = new THREE.InstancedMesh(dashGeo, dashMat, dashCountPerLane * 2);
    const tmpM = new THREE.Matrix4();
    const qFlat = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI * 0.5, 0, 0));
    let di = 0;
    for (let li = 1; li <= 2; li++) {
      const lz = li * LANE_W;
      for (let k = 0; k < dashCountPerLane; k++) {
        tmpM.compose(new THREE.Vector3(ROAD_X0 + k * 10.0 + 2.1, 0.012, lz), qFlat, new THREE.Vector3(1, 1, 1));
        dashInst.setMatrixAt(di++, tmpM);
      }
    }
    bridgeGroup.add(dashInst);

    const solidLineMat = new THREE.MeshBasicMaterial({ color: PALETTE.LANE_SOLID });
    for (const sz of [0.22, MAIN_W, ROAD_W - 0.22]) {
      const sLine = new THREE.Mesh(new THREE.PlaneGeometry(ROAD_LEN, sz === MAIN_W ? 0.18 : 0.12), solidLineMat);
      sLine.rotation.x = -Math.PI * 0.5;
      sLine.position.set(ROAD_XC, 0.013, sz);
      bridgeGroup.add(sLine);
    }

    // 压暗立体金属波形护栏 + 护栏钢柱
    const railMat = new THREE.MeshStandardMaterial({ color: PALETTE.GUARDRAIL_BODY, metalness: 0.55, roughness: 0.68 });
    const railTrimMat = new THREE.MeshBasicMaterial({ color: PALETTE.GUARDRAIL_TRIM });
    for (const gz of [-0.14, ROAD_W + 0.14]) {
      const rTop = new THREE.Mesh(new THREE.BoxGeometry(ROAD_LEN, 0.26, 0.15), railMat);
      rTop.position.set(ROAD_XC, 0.64, gz);
      bridgeGroup.add(rTop);
      const rTrim = new THREE.Mesh(new THREE.BoxGeometry(ROAD_LEN, 0.035, 0.04), railTrimMat);
      rTrim.position.set(ROAD_XC, 0.79, gz);
      bridgeGroup.add(rTrim);
    }
    const postGeo = new THREE.BoxGeometry(0.13, 0.84, 0.16);
    const nPosts = Math.floor(ROAD_LEN / 4.0);
    const postInst = new THREE.InstancedMesh(postGeo, railMat, nPosts * 2);
    let pi = 0;
    for (const gz of [-0.16, ROAD_W + 0.16]) {
      for (let k = 0; k < nPosts; k++) {
        tmpM.makeTranslation(ROAD_X0 + k * 4.0, 0.42, gz);
        postInst.setMatrixAt(pi++, tmpM);
      }
    }
    bridgeGroup.add(postInst);

    // 精修①：每根路灯杆独立成组并接入「近相机 < 8.0m 自动淡出剔除机制」，彻底根治穿镜黑柱！
    const poleBaseMat = new THREE.MeshStandardMaterial({ color: 0x112032, metalness: 0.4, roughness: 0.72 });
    const lampBaseMat = new THREE.MeshBasicMaterial({ color: 0x265E78 });
    const pierMat = new THREE.MeshStandardMaterial({ color: 0x091321, roughness: 0.9 });

    for (let lx = ROAD_X0 + 12; lx <= ROAD_X1 - 12; lx += 30) {
      for (const side of [0, 1]) {
        const pz = side === 0 ? -0.38 : ROAD_W + 0.38;
        const inward = side === 0 ? 1.35 : -1.35;
        const lampGroup = new THREE.Group();
        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.10, 7.6, 6), poleBaseMat);
        pole.position.set(lx, 3.8, pz);
        const arm = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.09, Math.abs(inward) + 0.15), poleBaseMat);
        arm.position.set(lx, 7.55, pz + inward * 0.5);
        const lamp = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.08, 0.20), lampBaseMat);
        lamp.position.set(lx, 7.47, pz + inward);
        lampGroup.add(pole, arm, lamp);
        bridgeGroup.add(lampGroup);

        // 注册近相机自动淡出（距相机 < 8.0m 或位于视线走廊内平滑隐身归零！）
        this.registerProximityFadeObject(
          lampGroup,
          new THREE.Vector3(lx, 3.8, pz),
          { fadeStart: 12.0, fadeEnd: 8.0, rayClearRadius: 2.6 }
        );
      }
      const pier = new THREE.Mesh(new THREE.BoxGeometry(1.4, 16, 1.8), pierMat);
      pier.position.set(lx, -8.95, ROAD_W * 0.5);
      bridgeGroup.add(pier);
    }

    const underGrid = new THREE.GridHelper(340, 68, 0x0E2233, 0x091321);
    underGrid.position.set(ROAD_XC, -11.0, ROAD_W * 0.5);
    this.scene.add(underGrid);
    return bridgeGroup;
  }

  /**
   * 精修②：构建加密 2.8x 的 3D 物理弹跳火花粒子系统（拉丝线 + 金橙高光核）
   */
  createBouncingSparkSystem(frames, meta, { maxSparks = 1050, emitPerFrame = 62, seed = 70093 } = {}) {
    const rand = mulberry32(seed);
    const pool = [];
    const dt = 1.0 / 60.0;
    const snapshots = [];

    for (let fi = 0; fi < frames.length; fi++) {
      const fr = frames[fi];
      const e = fr.ego;
      const blown = e.wheel_blown[0] > 0.12;
      const rolling = fr.t_sim >= meta.t_rollover;
      const cp = Math.cos(e.psi), sp = Math.sin(e.psi);
      const flx = e.x + 1.36 * cp - (-0.88) * sp;
      const flz = e.y + 1.36 * sp + (-0.88) * cp;

      // 爆胎喷射密度提升 2.8x (62 枚/帧)，确保 260px 小窗爆发感一眼拉满
      const emitN = blown ? (rolling ? Math.round(emitPerFrame * 1.05) : emitPerFrame) : 0;
      for (let k = 0; k < emitN; k++) {
        const isRollScrape = rolling && k >= Math.round(emitN * 0.58);
        const sx = isRollScrape ? e.x + (rand() - 0.5) * 3.1 : flx + (rand() - 0.5) * 0.14;
        const sz = isRollScrape ? e.y + (rand() - 0.5) * 1.4 : flz + (rand() - 0.5) * 0.14;
        const sy = isRollScrape ? 0.08 + rand() * 0.18 : 0.06 + rand() * 0.14;

        // 严格收敛在车尾左后方 ±28° 窄扇形锥内
        const coneOffsetRad = THREE.MathUtils.degToRad((rand() * 2.0 - 1.0) * 28.0 + 10.0);
        const coneAng = e.psi + Math.PI + coneOffsetRad;
        const spdFactor = Math.max(0.28, e.speed_kmh / 120.0);
        const ejectSpd = (13.0 + rand() * 16.5) * spdFactor;
        const vx = Math.cos(coneAng) * ejectSpd + e.vx * 0.34;
        const vz = Math.sin(coneAng) * ejectSpd + e.vy * 0.34;
        const vy = 1.6 + rand() * 4.4;

        pool.push({
          x: sx, y: sy, z: sz,
          px: sx, py: sy, pz: sz,
          vx, vy, vz,
          age: 0,
          life: 0.26 + rand() * 0.42,
          hot: rand(),
        });
      }

      const alive = [];
      for (const p of pool) {
        p.px = p.x; p.py = p.y; p.pz = p.z;
        p.vy -= 12.2 * dt;
        p.vx *= 0.974;
        p.vz *= 0.974;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
        if (p.y < 0.03) {
          p.y = 0.03;
          p.vy = Math.abs(p.vy) * (0.44 + rand() * 0.24);
          p.vx *= 0.86;
          p.vz *= 0.86;
        }
        p.age += dt;
        if (p.age < p.life) alive.push(p);
      }
      pool.length = 0;
      for (let i = Math.max(0, alive.length - maxSparks); i < alive.length; i++) pool.push(alive[i]);

      const pos = new Float32Array(maxSparks * 6);
      const col = new Float32Array(maxSparks * 6);
      const ptPos = new Float32Array(maxSparks * 3);
      const ptCol = new Float32Array(maxSparks * 3);
      const n = Math.min(pool.length, maxSparks);
      for (let i = 0; i < n; i++) {
        const p = pool[i];
        const fade = Math.max(0, 1.0 - p.age / p.life);
        // 强化拖尾长度 3.4x，增强高速拉丝冲击感
        const tx = p.x - (p.x - p.px) * 3.4;
        const ty = Math.max(0.02, p.y - (p.y - p.py) * 3.4);
        const tz = p.z - (p.z - p.pz) * 3.4;
        pos[i * 6 + 0] = tx; pos[i * 6 + 1] = ty; pos[i * 6 + 2] = tz;
        pos[i * 6 + 3] = p.x; pos[i * 6 + 4] = p.y; pos[i * 6 + 5] = p.z;

        // 强化金橙高光芯 HDR 配色
        const r = 2.65 * fade;
        const g = (p.hot > 0.42 ? 1.98 : 1.08) * fade;
        const b = (p.hot > 0.72 ? 0.88 : 0.16) * fade;
        col[i * 6 + 0] = r * 0.48; col[i * 6 + 1] = g * 0.34; col[i * 6 + 2] = b * 0.18;
        col[i * 6 + 3] = r;        col[i * 6 + 4] = g;        col[i * 6 + 5] = b;

        ptPos[i * 3 + 0] = p.x; ptPos[i * 3 + 1] = p.y; ptPos[i * 3 + 2] = p.z;
        ptCol[i * 3 + 0] = r;   ptCol[i * 3 + 1] = g;   ptCol[i * 3 + 2] = b;
      }
      snapshots.push({ pos, col, ptPos, ptCol, count: n });
    }

    const lineGeo = new THREE.BufferGeometry();
    lineGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(maxSparks * 6), 3));
    lineGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(maxSparks * 6), 3));
    const lines = new THREE.LineSegments(
      lineGeo,
      new THREE.LineBasicMaterial({ vertexColors: true, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false })
    );
    this.scene.add(lines);

    const ptGeo = new THREE.BufferGeometry();
    ptGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(maxSparks * 3), 3));
    ptGeo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(maxSparks * 3), 3));
    const points = new THREE.Points(
      ptGeo,
      new THREE.PointsMaterial({
        size: 0.28,
        map: getSharedSparkDotTexture(),
        vertexColors: true,
        blending: THREE.AdditiveBlending,
        transparent: true,
        depthWrite: false,
        sizeAttenuation: true,
      })
    );
    this.scene.add(points);

    return {
      update(fi) {
        const sf = snapshots[clamp(fi, 0, snapshots.length - 1)];
        lineGeo.attributes.position.array.set(sf.pos);
        lineGeo.attributes.color.array.set(sf.col);
        lineGeo.attributes.position.needsUpdate = true;
        lineGeo.attributes.color.needsUpdate = true;
        lineGeo.setDrawRange(0, sf.count * 2);

        ptGeo.attributes.position.array.set(sf.ptPos);
        ptGeo.attributes.color.array.set(sf.ptCol);
        ptGeo.attributes.position.needsUpdate = true;
        ptGeo.attributes.color.needsUpdate = true;
        ptGeo.setDrawRange(0, sf.count);
      },
    };
  }

  /**
   * 路面实时四轮渐隐胎印（爆胎与甩尾段转为高亮猩红摩擦轨迹）
   */
  createFourWheelMarks(nFrames) {
    const offsets = [[+1.36, -0.84], [+1.36, +0.84], [-1.38, -0.84], [-1.38, +0.84]];
    const ribbons = offsets.map(() => {
      const posArr = new Float32Array(nFrames * 2 * 3);
      const colArr = new Float32Array(nFrames * 2 * 3);
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(posArr, 3));
      geo.setAttribute('color', new THREE.BufferAttribute(colArr, 3));
      const idx = [];
      for (let i = 0; i < nFrames - 1; i++) {
        const b = i * 2;
        idx.push(b, b + 1, b + 2, b + 1, b + 3, b + 2);
      }
      geo.setIndex(idx);
      const mesh = new THREE.Mesh(
        geo,
        new THREE.MeshBasicMaterial({
          vertexColors: true,
          transparent: true,
          opacity: 0.84,
          blending: THREE.AdditiveBlending,
          side: THREE.DoubleSide,
          depthWrite: false,
        })
      );
      this.scene.add(mesh);
      return { geo, posArr, colArr };
    });

    return {
      update(frames, fi) {
        const halfW = 0.11;
        for (let wi = 0; wi < 4; wi++) {
          const rib = ribbons[wi];
          const [lx, lz] = offsets[wi];
          const startF = Math.max(0, fi - 150);
          let count = 0;
          for (let k = startF; k <= fi; k++) {
            const e = frames[k].ego;
            const cp = Math.cos(e.psi), sp = Math.sin(e.psi);
            const wx = e.x + lx * cp - lz * sp;
            const wz = e.y + lx * sp + lz * cp;
            const nx = -sp, nz = cp;

            const ageFade = smoothstep((k - startF) / Math.max(1, fi - startF));
            const isFLBlown = wi === 0 && e.wheel_blown[0] > 0.12;
            const slipAmp = clamp((Math.abs(e.slip_angle_deg) - 2.5) / 18.0, 0, 1);
            const brkAmp = clamp(e.brake_cmd, 0, 1);
            const danger = clamp(Math.max(isFLBlown ? 0.92 : 0.0, slipAmp * 0.95, brkAmp * 0.50), 0, 1);

            let r, g, b;
            if (danger > 0.08) {
              const intens = ageFade * (0.28 + 0.72 * danger);
              r = (isFLBlown && brkAmp < 0.2 ? 1.25 : 1.15) * intens;
              g = (isFLBlown && brkAmp < 0.2 ? 0.42 : 0.12) * intens;
              b = (isFLBlown && brkAmp < 0.2 ? 0.10 : 0.24) * intens;
            } else {
              const faint = ageFade * 0.06;
              r = 0.08 * faint; g = 0.30 * faint; b = 0.44 * faint;
            }
            const bi = count * 6;
            rib.posArr[bi + 0] = wx + nx * halfW; rib.posArr[bi + 1] = 0.024; rib.posArr[bi + 2] = wz + nz * halfW;
            rib.posArr[bi + 3] = wx - nx * halfW; rib.posArr[bi + 4] = 0.024; rib.posArr[bi + 5] = wz - nz * halfW;
            rib.colArr[bi + 0] = r; rib.colArr[bi + 1] = g; rib.colArr[bi + 2] = b;
            rib.colArr[bi + 3] = r; rib.colArr[bi + 4] = g; rib.colArr[bi + 5] = b;
            count++;
          }
          rib.geo.attributes.position.needsUpdate = true;
          rib.geo.attributes.color.needsUpdate = true;
          rib.geo.setDrawRange(0, Math.max(0, (count - 1) * 6));
        }
      },
    };
  }

  /**
   * 贴地 3D 发光猩红偏航力矩弯箭头
   */
  createYawMomentArrow() {
    const group = new THREE.Group();
    this.scene.add(group);
    const mat = new THREE.MeshBasicMaterial({
      color: new THREE.Color(1.55, 0.16, 0.30),
      transparent: true,
      opacity: 0.92,
      side: THREE.DoubleSide,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    let mesh = null;
    return {
      update(ego) {
        if (mesh) {
          group.remove(mesh);
          mesh.geometry.dispose();
          mesh = null;
        }
        const ym = ego.yaw_moment_nm;
        if (Math.abs(ym) < 150) return;
        const sign = ym > 0 ? 1 : -1;
        const strength = clamp(Math.abs(ym) / 2400.0, 0.15, 1.0);
        const rIn = 3.05;
        const rOut = 3.42 + 0.20 * strength;
        const span = THREE.MathUtils.degToRad(24 + 42 * strength);
        const segs = 22;
        const a0 = ego.psi;
        const a1 = ego.psi + sign * span;

        const verts = [];
        const indices = [];
        for (let i = 0; i <= segs; i++) {
          const ang = a0 + (a1 - a0) * (i / segs);
          const ca = Math.cos(ang), sa = Math.sin(ang);
          verts.push(ego.x + ca * rIn, 0.12, ego.y + sa * rIn);
          verts.push(ego.x + ca * rOut, 0.12, ego.y + sa * rOut);
          if (i < segs) {
            const b = i * 2;
            indices.push(b, b + 1, b + 2, b + 1, b + 3, b + 2);
          }
        }
        const rMid = (rIn + rOut) * 0.5;
        const tipAng = a1 + sign * 0.17;
        const baseV = verts.length / 3;
        verts.push(ego.x + Math.cos(a1) * (rIn - 0.34), 0.13, ego.y + Math.sin(a1) * (rIn - 0.34));
        verts.push(ego.x + Math.cos(a1) * (rOut + 0.34), 0.13, ego.y + Math.sin(a1) * (rOut + 0.34));
        verts.push(ego.x + Math.cos(tipAng) * rMid, 0.13, ego.y + Math.sin(tipAng) * rMid);
        indices.push(baseV, baseV + 1, baseV + 2);

        const g = new THREE.BufferGeometry();
        g.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
        g.setIndex(indices);
        mesh = new THREE.Mesh(g, mat);
        group.add(mesh);
      },
    };
  }

  render() {
    this.composer.render();
  }
}

// ============================================================================
// 4. 工业碰撞假人级纯代码 3D 全息人体组件 (createBlueprintHuman)
//    - 彻底关闭 wireframe 与球面经纬线，采用「深度预写实芯 + 锐利菲涅尔边缘光 Shader」
//    - 标准 1.70m 解剖比例（直立口鼻精确 1.55m），平滑放样躯干 + Capsule 双段关节四肢
//    - 内置 2-Bone 解析 IK 精准拍键、口鼻水平预警环、4 种自然人体力学姿态
// ============================================================================
const _HOLO_HUMAN_VERT = `
  varying vec3 vViewNormal;
  varying vec3 vViewDir;
  void main() {
    vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
    vViewNormal = normalize(normalMatrix * normal);
    vViewDir = normalize(-mvPos.xyz);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const _HOLO_HUMAN_FRAG = `
  uniform vec3 uCoreColor;
  uniform vec3 uRimColor;
  uniform float uRimPower;
  uniform float uRimStrength;
  uniform float uOpacity;
  varying vec3 vViewNormal;
  varying vec3 vViewDir;
  void main() {
    vec3 N = normalize(vViewNormal);
    vec3 V = normalize(vViewDir);
    float ndotv = clamp(abs(dot(N, V)), 0.0, 1.0);
    float fresnel = pow(1.0 - ndotv, uRimPower);
    // 微妙顶部漫射塑造立体肌肉与肩胸轮廓，杜绝死平黑剪影
    float topShade = 0.72 + 0.28 * clamp(N.y * 0.5 + 0.5, 0.0, 1.0);
    vec3 core = uCoreColor * topShade;
    vec3 rim = uRimColor * (fresnel * uRimStrength);
    // 内芯微透亮边过渡，保证主体边界在暗底与烟雾中极度锐利
    vec3 col = core + rim;
    float alpha = clamp(uOpacity + fresnel * (1.0 - uOpacity) * 0.85, 0.0, 1.0);
    gl_FragColor = vec4(col, alpha);
  }
`;

let _sharedHumanGeos = null;

function buildSculptedTorsoGeometry() {
  // 多截面平滑椭圆放样（28 环细分）：圆润骨盆 -> 自然收腰 (0.26m) -> 宽胸 -> 自然斜肩 (0.42m) -> 收颈
  // 局部原点 Y=0 位于髋/骨盆中心，向上至 Y=0.52m 锁骨顶
  const stations = [
    // [y, halfW (X), halfD (Z), zOffset]
    [-0.070, 0.115, 0.078,  0.000],
    [-0.025, 0.155, 0.100,  0.002],
    [ 0.040, 0.162, 0.102,  0.004],
    [ 0.110, 0.142, 0.092,  0.005],
    [ 0.175, 0.130, 0.086,  0.004], // 收腰 0.26m
    [ 0.255, 0.156, 0.098,  0.008],
    [ 0.345, 0.184, 0.112,  0.012], // 宽胸
    [ 0.425, 0.208, 0.102,  0.004], // 斜肩 0.42m
    [ 0.478, 0.182, 0.084, -0.002],
    [ 0.515, 0.108, 0.068, -0.004],
    [ 0.535, 0.062, 0.056, -0.004], // 接脖颈
  ];
  const nRing = 28;
  const sections = stations.map(([y, rx, rz, zOff]) => {
    const ring = [];
    for (let i = 0; i < nRing; i++) {
      const a = (i / nRing) * Math.PI * 2;
      // 胸背微扁椭圆廓形（四次超椭圆微修，肩胸更有工业测试假人雕塑感）
      const ca = Math.cos(a), sa = Math.sin(a);
      const sx = Math.sign(ca) * Math.pow(Math.abs(ca), 0.92);
      const sz = Math.sign(sa) * Math.pow(Math.abs(sa), 0.94);
      ring.push({ x: sx * rx, y, z: sz * rz + zOff });
    }
    return ring;
  });
  return buildLoftedGeometry(sections);
}

function getSharedHumanGeos() {
  if (_sharedHumanGeos) return _sharedHumanGeos;

  const torso = buildSculptedTorsoGeometry();

  // 光滑微椭球头（无经纬线！精确缩放 0.095 × 0.118 × 0.105）
  const head = new THREE.SphereGeometry(1.0, 28, 22);
  head.scale(0.095, 0.118, 0.105);

  const neck = new THREE.CylinderGeometry(0.048, 0.056, 0.105, 22);

  // 双段关节手臂 (L1=0.28m 上臂, L2=0.285m 前臂+手掌) —— 关节连接球统一缩小 28% 消除积木感
  const shoulderBall = new THREE.SphereGeometry(0.0396, 20, 16);
  const upperArm = new THREE.CapsuleGeometry(0.042, 0.194, 10, 20);
  const elbowBall = new THREE.SphereGeometry(0.0288, 18, 14);
  const foreArm = new THREE.CapsuleGeometry(0.034, 0.175, 10, 20);
  const hand = new THREE.SphereGeometry(0.040, 16, 12);
  hand.scale(0.82, 1.32, 0.50);

  // 双段关节腿部 (髋=0.91m -> 膝=0.47m -> 踝=0.075m -> 脚底=0.00m) —— 髋/膝球统一缩小 28%
  const hipBall = new THREE.SphereGeometry(0.0490, 20, 16);
  const thigh = new THREE.CapsuleGeometry(0.062, 0.312, 10, 20);
  const kneeBall = new THREE.SphereGeometry(0.0389, 18, 14);
  const shin = new THREE.CapsuleGeometry(0.047, 0.295, 10, 20);
  const foot = new THREE.CapsuleGeometry(0.039, 0.135, 10, 18);
  foot.rotateX(Math.PI * 0.5);

  // 极细收敛工业战术关节环（同步缩小 28%）
  const ringShoulder = new THREE.TorusGeometry(0.0418, 0.0024, 8, 28);
  const ringElbow = new THREE.TorusGeometry(0.0310, 0.0022, 8, 24);
  const ringHip = new THREE.TorusGeometry(0.0504, 0.0025, 8, 28);
  const ringKnee = new THREE.TorusGeometry(0.0410, 0.0023, 8, 24);

  // 口鼻呼吸高度水平预警环 (半径 0.19m, 线粗 0.005m)
  const breathRing = new THREE.TorusGeometry(0.19, 0.005, 12, 56);
  breathRing.rotateX(Math.PI * 0.5);

  // 贴地低姿背部平滑抗辐射弧光（非 wireframe！）
  const backShield = new THREE.SphereGeometry(0.32, 24, 16, -Math.PI * 0.34, Math.PI * 0.68, Math.PI * 0.28, Math.PI * 0.44);

  _sharedHumanGeos = {
    torso, head, neck,
    shoulderBall, upperArm, elbowBall, foreArm, hand,
    hipBall, thigh, kneeBall, shin, foot,
    ringShoulder, ringElbow, ringHip, ringKnee,
    breathRing, backShield,
  };
  return _sharedHumanGeos;
}

/**
 * 2-Bone 解析逆向运动学（精确求解上臂与前臂局部四元数，根治“直臂捅空气”）：
 * @param {THREE.Vector3} shoulderPos 局部肩关节中心（位于 torsoGrp 空间）
 * @param {THREE.Vector3} targetPos   局部目标触点（已转换至 torsoGrp 空间）
 * @param {number} len1 上臂长度 (m)
 * @param {number} len2 前臂+手掌长度 (m)
 * @param {THREE.Vector3} poleDir 肘关节自然外弯偏好方向（局部空间单位向量）
 */
function solveTwoBoneArmIK(shoulderPos, targetPos, len1, len2, poleDir) {
  const toT = new THREE.Vector3().subVectors(targetPos, shoulderPos);
  const rawDist = toT.length();
  const minD = Math.abs(len1 - len2) + 0.025;
  const maxD = len1 + len2 - 0.004;
  const d = clamp(rawDist, minD, maxD);
  const dir = rawDist > 1e-5 ? toT.clone().divideScalar(rawDist) : new THREE.Vector3(0, 0, 1);

  // 构建正交弯肘平面：将 poleDir 投影到垂直于 dir 的平面上
  const bendDir = poleDir.clone().addScaledVector(dir, -poleDir.dot(dir));
  if (bendDir.lengthSq() < 1e-6) bendDir.set(1, -1, 0).addScaledVector(dir, -dir.x + dir.y);
  bendDir.normalize();

  // 余弦定理求肩-肘夹角
  const cosA = clamp((len1 * len1 + d * d - len2 * len2) / (2.0 * len1 * d), -1.0, 1.0);
  const sinA = Math.sqrt(Math.max(0.0, 1.0 - cosA * cosA));

  const elbowPos = shoulderPos.clone()
    .addScaledVector(dir, len1 * cosA)
    .addScaledVector(bendDir, len1 * sinA);

  const upperDir = new THREE.Vector3().subVectors(elbowPos, shoulderPos).normalize();
  const lowerDir = new THREE.Vector3().subVectors(
    shoulderPos.clone().addScaledVector(dir, d),
    elbowPos
  ).normalize();

  const down = new THREE.Vector3(0, -1, 0);
  const qUpper = new THREE.Quaternion().setFromUnitVectors(down, upperDir);
  const lowerInUpper = lowerDir.clone().applyQuaternion(qUpper.clone().invert()).normalize();
  const qLower = new THREE.Quaternion().setFromUnitVectors(down, lowerInUpper);

  return { qUpper, qLower, reachable: rawDist <= (len1 + len2 + 0.06), distErr: Math.max(0, rawDist - maxD) };
}

/**
 * 创建工业碰撞假人级纯代码 3D 全息人体 (createBlueprintHuman)
 * @param {object} options
 * @param {'hero'|'bystander'} [options.role='hero'] 主角或暗背景配角
 */
export function createBlueprintHuman({ role = 'hero' } = {}) {
  const isHero = role === 'hero';
  const geos = getSharedHumanGeos();

  const root = new THREE.Group();
  const bodyPivot = new THREE.Group();
  root.add(bodyPivot);

  // 两遍防自透穿渲染：Pass 1 仅写深度防自身叠层脏影；Pass 2 绘制深海实芯 + 菲涅尔边缘光
  const depthOnlyMat = new THREE.MeshBasicMaterial({
    colorWrite: false,
    depthWrite: true,
    side: THREE.FrontSide,
  });

  const heroCyanRim = new THREE.Color(0.133, 0.827, 0.933);     // #22D3EE
  const heroCrimsonRim = new THREE.Color(0.957, 0.247, 0.369);  // #F43F5E
  const heroSafeMint = new THREE.Color(0.16, 0.86, 0.72);
  const bystanderRim = new THREE.Color(0.118, 0.227, 0.373);    // #1E3A5F (约主角 22% 亮度)

  const holoMat = new THREE.ShaderMaterial({
    vertexShader: _HOLO_HUMAN_VERT,
    fragmentShader: _HOLO_HUMAN_FRAG,
    uniforms: {
      uCoreColor: { value: new THREE.Color(isHero ? 0x0B2239 : 0x071320) },
      uRimColor: { value: (isHero ? heroCyanRim : bystanderRim).clone() },
      uRimPower: { value: 2.4 },
      uRimStrength: { value: isHero ? 1.48 : 0.33 }, // 配角边缘光严格降至主角 ~22%
      uOpacity: { value: isHero ? 0.90 : 0.86 },
    },
    transparent: true,
    depthWrite: false,
    depthTest: true,
    depthFunc: THREE.LessEqualDepth,
    side: THREE.FrontSide,
  });

  // 关节球专用暗化菲涅尔材质（显著压低膝盖/大腿根/肩肘球边缘发光亮度，彻底消除跪姿亮球积木感！）
  const jointHoloMat = new THREE.ShaderMaterial({
    vertexShader: _HOLO_HUMAN_VERT,
    fragmentShader: _HOLO_HUMAN_FRAG,
    uniforms: {
      uCoreColor: { value: new THREE.Color(isHero ? 0x091A2C : 0x06101B) },
      uRimColor: { value: (isHero ? heroCyanRim : bystanderRim).clone() },
      uRimPower: { value: 3.1 },
      uRimStrength: { value: isHero ? 0.54 : 0.18 },
      uOpacity: { value: isHero ? 0.80 : 0.72 },
    },
    transparent: true,
    depthWrite: false,
    depthTest: true,
    depthFunc: THREE.LessEqualDepth,
    side: THREE.FrontSide,
  });

  const jointRingMat = new THREE.MeshBasicMaterial({
    color: isHero ? new THREE.Color(0.08, 0.58, 0.74) : new THREE.Color(0.08, 0.18, 0.28),
    transparent: true,
    opacity: isHero ? 0.22 : 0.12,
    depthWrite: false,
  });

  // 严禁 wireframe: true！仅构造光滑实芯 + 深度预写双层体
  function makeBodyPart(geo, isJoint = false) {
    const grp = new THREE.Group();
    const zMesh = new THREE.Mesh(geo, depthOnlyMat);
    zMesh.renderOrder = isHero ? 10 : 6;
    const cMesh = new THREE.Mesh(geo, isJoint ? jointHoloMat : holoMat);
    cMesh.renderOrder = isHero ? 11 : 7;
    grp.add(zMesh, cMesh);
    return grp;
  }

  function makeJointRing(geo, rotX = Math.PI * 0.5, rotY = 0) {
    const m = new THREE.Mesh(geo, jointRingMat);
    m.rotation.set(rotX, rotY, 0);
    m.renderOrder = isHero ? 12 : 8;
    return m;
  }

  // === 骨架层级 (总高 1.70m, 直立口鼻高度精确 1.55m) ===
  const pelvis = new THREE.Group();
  pelvis.position.set(0, 0.91, 0);
  bodyPivot.add(pelvis);

  // 躯干 (放样流线雕塑体)
  const torsoGrp = new THREE.Group();
  pelvis.add(torsoGrp);
  torsoGrp.add(makeBodyPart(geos.torso));

  // 脖颈 + 头部（头中心 Y = 0.91 + 0.68 = 1.59m, 头顶 1.708m, 口鼻 1.550m）
  const neckMesh = makeBodyPart(geos.neck);
  neckMesh.position.set(0, 0.565, -0.002);
  torsoGrp.add(neckMesh);

  const headGrp = new THREE.Group();
  headGrp.position.set(0, 0.680, 0.008);
  headGrp.rotation.x = 0.06; // 自然微前倾
  headGrp.add(makeBodyPart(geos.head));
  torsoGrp.add(headGrp);

  // 局部精准锚点：口鼻高度对称中心 (精确 Y=1.550m) 与头顶最高点 (Y=1.708m)
  const mouthAnchor = new THREE.Object3D();
  mouthAnchor.position.set(0, -0.040, 0.012);
  headGrp.add(mouthAnchor);

  const headTopAnchor = new THREE.Object3D();
  headTopAnchor.position.set(0, 0.122, 0.0);
  headGrp.add(headTopAnchor);

  // 左右双段关节手臂 (L1=0.28m, L2=0.285m)
  const ARM_L1 = 0.280;
  const ARM_L2 = 0.285;
  function buildArm(side) {
    const shoulder = new THREE.Group();
    shoulder.position.set(side * 0.215, 0.448, 0.0);
    shoulder.add(makeBodyPart(geos.shoulderBall, true));
    shoulder.add(makeJointRing(geos.ringShoulder, 0, Math.PI * 0.5));

    const upperMesh = makeBodyPart(geos.upperArm);
    upperMesh.position.y = -ARM_L1 * 0.5;
    shoulder.add(upperMesh);

    const elbow = new THREE.Group();
    elbow.position.set(0, -ARM_L1, 0);
    elbow.add(makeBodyPart(geos.elbowBall, true));
    elbow.add(makeJointRing(geos.ringElbow, Math.PI * 0.5, 0));

    const foreMesh = makeBodyPart(geos.foreArm);
    foreMesh.position.y = -0.122;
    elbow.add(foreMesh);

    const handMesh = makeBodyPart(geos.hand);
    handMesh.position.y = -0.258;
    elbow.add(handMesh);

    const palmAnchor = new THREE.Object3D();
    palmAnchor.position.set(0, -ARM_L2, 0);
    elbow.add(palmAnchor);

    shoulder.add(elbow);
    torsoGrp.add(shoulder);
    return { shoulder, elbow, palmAnchor };
  }
  const armL = buildArm(-1);
  const armR = buildArm(+1);

  // 左右双段关节腿部 (大腿 0.44m, 小腿 0.395m, 脚底贴 Y=0.00m)
  const LEG_L1 = 0.440;
  const LEG_L2 = 0.395;
  function buildLeg(side) {
    const hip = new THREE.Group();
    hip.position.set(side * 0.095, -0.015, 0);
    hip.add(makeBodyPart(geos.hipBall, true));
    hip.add(makeJointRing(geos.ringHip, Math.PI * 0.5, 0));

    const thighMesh = makeBodyPart(geos.thigh);
    thighMesh.position.y = -LEG_L1 * 0.5;
    hip.add(thighMesh);

    const knee = new THREE.Group();
    knee.position.set(0, -LEG_L1, 0);
    knee.add(makeBodyPart(geos.kneeBall, true));
    knee.add(makeJointRing(geos.ringKnee, Math.PI * 0.5, 0));

    const shinMesh = makeBodyPart(geos.shin);
    shinMesh.position.y = -LEG_L2 * 0.5;
    knee.add(shinMesh);

    const footGrp = new THREE.Group();
    footGrp.position.set(0, -LEG_L2 - 0.020, 0.048);
    footGrp.add(makeBodyPart(geos.foot));
    knee.add(footGrp);

    hip.add(knee);
    pelvis.add(hip);
    return { hip, knee, footGrp };
  }
  const legL = buildLeg(-1);
  const legR = buildLeg(+1);

  // 主角专属附件：口鼻呼吸高度水平预警环 + 背部光滑菲涅尔抗辐射弧光 + 失能地面红环
  let breathRingMesh = null;
  let breathRingMat = null;
  let backShieldMesh = null;
  let backShieldMat = null;
  let incapRingMesh = null;

  if (isHero) {
    breathRingMat = new THREE.MeshBasicMaterial({
      color: new THREE.Color(0.14, 1.18, 1.35), // 清亮冷青 #22D3EE
      transparent: true,
      opacity: 0.90,
      depthWrite: false,
    });
    breathRingMesh = new THREE.Mesh(geos.breathRing, breathRingMat);
    breathRingMesh.renderOrder = 14;
    root.add(breathRingMesh);

    // 光滑半透明抗辐射弧光（彻底杜绝 wireframe 网格线！）
    backShieldMat = new THREE.ShaderMaterial({
      vertexShader: _HOLO_HUMAN_VERT,
      fragmentShader: _HOLO_HUMAN_FRAG,
      uniforms: {
        uCoreColor: { value: new THREE.Color(0x093836) },
        uRimColor: { value: new THREE.Color(0.20, 1.25, 1.02) },
        uRimPower: { value: 2.0 },
        uRimStrength: { value: 1.15 },
        uOpacity: { value: 0.14 },
      },
      transparent: true,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    backShieldMesh = new THREE.Mesh(geos.backShield, backShieldMat);
    backShieldMesh.position.set(0, 0.28, -0.06);
    backShieldMesh.rotation.y = Math.PI;
    backShieldMesh.visible = false;
    backShieldMesh.renderOrder = 13;
    torsoGrp.add(backShieldMesh);

    incapRingMesh = new THREE.Mesh(
      new THREE.RingGeometry(0.32, 0.37, 40),
      new THREE.MeshBasicMaterial({
        color: PALETTE.HERO_CRIMSON_HDR.clone(),
        transparent: true,
        opacity: 0.56,
        side: THREE.DoubleSide,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      })
    );
    incapRingMesh.rotation.x = -Math.PI * 0.5;
    incapRingMesh.position.y = 0.022;
    incapRingMesh.visible = false;
    root.add(incapRingMesh);
  }

  function resetJoints() {
    bodyPivot.position.set(0, 0, 0);
    bodyPivot.rotation.set(0, 0, 0);
    pelvis.position.set(0, 0.91, 0);
    pelvis.rotation.set(0, 0, 0);
    torsoGrp.position.set(0, 0, 0);
    torsoGrp.rotation.set(0, 0, 0);
    headGrp.rotation.set(0.06, 0, 0);
    for (const a of [armL, armR]) {
      a.shoulder.quaternion.identity();
      a.elbow.quaternion.identity();
    }
    for (const lg of [legL, legR]) {
      lg.hip.rotation.set(0, 0, 0);
      lg.knee.rotation.set(0, 0, 0);
      lg.footGrp.rotation.set(0, 0, 0);
    }
    if (backShieldMesh) backShieldMesh.visible = false;
    if (incapRingMesh) incapRingMesh.visible = false;
  }

  function setArmEuler(arm, sx, sy, sz, ex) {
    arm.shoulder.quaternion.setFromEuler(new THREE.Euler(sx, sy, sz, 'XYZ'));
    arm.elbow.quaternion.setFromEuler(new THREE.Euler(ex, 0, 0, 'XYZ'));
  }

  /**
   * 更新全息假人姿态与光学状态：
   * @param {object} cfg
   * @param {number} cfg.x 世界 X
   * @param {number} cfg.z 世界 Z
   * @param {number} cfg.rotY 朝向角 (rad, +Z 为正前方)
   * @param {'stand'|'press_button'|'crouch_shield'|'collapsed'|'push_bike'|'walk'} cfg.pose 姿态名
   * @param {number} [cfg.zHead=1.55] 目标口鼻高度 (m)
   * @param {number} [cfg.smokeInterfaceY=2.30] 当前毒烟底界面高度 z_int(t) (m)
   * @param {number} [cfg.dangerMix=0] 0=冷青安全 -> 1=警示猩红失能/热毒
   * @param {number} [cfg.tAnim=0] 动画时间 (s)
   * @param {THREE.Vector3|null} [cfg.buttonWorldPos=null] press_button 模式下的目标按钮世界坐标
   * @param {boolean} [cfg.coverMouth=false] 直立时是否轻抬左手护口鼻
   * @param {boolean} [cfg.showBreathRing=true] 是否显示口鼻高度预警环
   */
  function setPose(cfg) {
    const {
      x = 0,
      z = 0,
      rotY = 0,
      pose = 'stand',
      zHead = 1.55,
      smokeInterfaceY = 2.30,
      dangerMix = 0,
      tAnim = 0,
      buttonWorldPos = null,
      coverMouth = false,
      showBreathRing = true,
      firing = false,
      dimDisabled = false,
    } = cfg;

    root.position.set(x, 0, z);
    root.rotation.set(0, rotY, 0);
    resetJoints();

    let buttonTouching = false;
    const breathWave = Math.sin(tAnim * 2.8);

    if (pose === 'mg_fire') {
      // EP08 v3 正射手：严格居中跪于机枪枪尾后中轴，躯干微前倾瞄准，双臂前伸精准对齐枪尾双握把 (y≈0.98m)
      const recoil = firing ? Math.sin(tAnim * 54.0) * 0.024 : 0.0;
      const recoilKickZ = firing ? -Math.abs(Math.sin(tAnim * 54.0)) * 0.018 : 0.0;
      pelvis.position.set(0, 0.54, recoilKickZ);
      torsoGrp.rotation.set(0.30 + recoil * 0.7, 0, 0);
      headGrp.rotation.set(-0.22 - recoil * 0.4, 0, 0);
      // 左脚前踩稳固、右膝低跪贴地 (Y >= 0.02m 零穿地)
      legL.hip.rotation.set(-1.14, 0.08, -0.08);
      legL.knee.rotation.set(1.26, 0, 0);
      legL.footGrp.rotation.set(-0.12, 0, 0);
      legR.hip.rotation.set(0.16, -0.05, 0.08);
      legR.knee.rotation.set(1.66, 0, 0);
      legR.footGrp.rotation.set(-0.34, 0, 0);
      // 双臂沿中轴正前向内收拢约 0.14m，左右手精准贴合枪尾双握把（绝不偏出枪身右侧抓空气！）
      setArmEuler(armL, -1.32 + recoil, +0.26, 0.06, -0.34 - recoil * 0.6);
      setArmEuler(armR, -1.32 + recoil, -0.26, -0.06, -0.34 - recoil * 0.6);
    } else if (pose === 'mg_feed') {
      // EP08 v3 副射手：跪蹲于机枪左后侧，向机枪内转 ~30°，双手自然前伸贴近左侧供弹弹链位置
      const feedOsc = firing ? Math.sin(tAnim * 14.0) * 0.05 : Math.sin(tAnim * 3.0) * 0.02;
      pelvis.position.set(0, 0.52, 0);
      torsoGrp.rotation.set(0.34, -0.10, 0.0);
      headGrp.rotation.set(-0.18, -0.12, 0);
      legL.hip.rotation.set(-1.10, 0.10, -0.10);
      legL.knee.rotation.set(1.28, 0, 0);
      legR.hip.rotation.set(0.18, -0.06, 0.10);
      legR.knee.rotation.set(1.68, 0, 0);
      setArmEuler(armL, -1.16 + feedOsc, -0.12, 0.12, -0.44);
      setArmEuler(armR, -1.22 - feedOsc, +0.16, -0.10, -0.38);
    } else if (pose === 'mg_swap_gunner') {
      // EP08 v3 过热换管——主射手微侧身起身抬手掀开受弹机盖/解锁枪管卡笋，绝不穿模
      const urg = Math.sin(tAnim * 9.5) * 0.12;
      pelvis.position.set(0, 0.60, 0.02);
      torsoGrp.rotation.set(0.36, -0.14, 0);
      headGrp.rotation.set(-0.16, -0.12, 0);
      legL.hip.rotation.set(-0.92, 0.08, -0.08);
      legL.knee.rotation.set(1.06, 0, 0);
      legR.hip.rotation.set(0.10, -0.05, 0.08);
      legR.knee.rotation.set(1.48, 0, 0);
      setArmEuler(armL, -1.48 + urg, -0.14, 0.18, -0.48);
      setArmEuler(armR, -1.26 - urg * 0.5, +0.16, -0.14, -0.58);
    } else if (pose === 'mg_swap_loader') {
      // EP08 v3 过热换管——副射手于机枪左侧外延单膝跪立，双臂水平前伸托举备用枪管（绝不穿入机匣或人体）
      const lift = Math.sin(tAnim * 6.5) * 0.06;
      pelvis.position.set(0, 0.58, 0);
      torsoGrp.rotation.set(0.24, -0.08, 0);
      headGrp.rotation.set(-0.12, -0.10, 0);
      legL.hip.rotation.set(-0.98, 0.08, -0.08);
      legL.knee.rotation.set(1.12, 0, 0);
      legR.hip.rotation.set(0.12, -0.06, 0.08);
      legR.knee.rotation.set(1.52, 0, 0);
      setArmEuler(armL, -1.36 + lift, -0.10, 0.10, -0.36);
      setArmEuler(armR, -1.36 + lift, +0.10, -0.10, -0.36);
    } else if (pose === 'mg_lift_pivot') {
      // EP08 v3 水冷马克沁 14s 重架转向——正副射手分立 60kg 重脚架左右外侧俯身紧握两侧抬把缓慢吃力转向
      const heave = Math.sin(tAnim * 4.5) * 0.055;
      pelvis.position.set(0, 0.64 + heave * 0.4, 0);
      torsoGrp.rotation.set(0.62 - heave * 0.6, 0, 0);
      headGrp.rotation.set(-0.24, 0, 0);
      legL.hip.rotation.set(-0.74, 0.12, -0.14);
      legL.knee.rotation.set(0.94, 0, 0);
      legR.hip.rotation.set(-0.56, -0.12, 0.14);
      legR.knee.rotation.set(0.84, 0, 0);
      setArmEuler(armL, -0.72 - heave, 0.08, 0.18, -0.42);
      setArmEuler(armR, -0.72 - heave, -0.08, -0.18, -0.42);
    } else if (pose === 'collapsed') {
      // 姿态 4：自然屈肢侧卧/俯倒在轿厢地面（严禁僵硬木板直挺拍地！）
      bodyPivot.position.set(0, 0.145, 0);
      bodyPivot.rotation.set(1.42, 0.10, 0.44);
      pelvis.position.set(0, 0, 0);
      torsoGrp.rotation.set(0.18, -0.16, 0.14);
      headGrp.rotation.set(-0.22, 0.42, -0.25);
      // 自然弯曲的左右膝与双肘
      legL.hip.rotation.set(-0.68, 0.08, -0.22);
      legL.knee.rotation.set(1.18, 0, 0);
      legR.hip.rotation.set(-0.28, -0.06, 0.18);
      legR.knee.rotation.set(0.58, 0, 0);
      setArmEuler(armL, -0.82, 0.15, 0.36, -1.15);
      setArmEuler(armR, -1.35, -0.20, -0.45, -0.85);
      if (incapRingMesh) {
        incapRingMesh.visible = true;
        incapRingMesh.scale.setScalar(1.0 + 0.09 * Math.sin(tAnim * 8.5));
      }
    } else if (pose === 'crouch_shield') {
      // 姿态 3：背对火源深度屈膝低姿蜷缩（口鼻精确压至 zHead=0.55m，双膝脚掌稳贴地板 Y>=0.02m 零穿地！）
      const crouchU = clamp((1.55 - zHead) / 1.00, 0.35, 1.0);
      pelvis.position.set(0, lerp(0.86, 0.365, crouchU), 0);
      torsoGrp.rotation.set(lerp(0.28, 1.24, crouchU) + 0.015 * breathWave, 0, 0);
      headGrp.rotation.set(-0.22, 0, 0);
      // 深度屈髋 + 屈膝收拢，精确保证膝盖与双脚贴地绝不穿入地板
      legL.hip.rotation.set(-lerp(0.55, 1.48, crouchU), 0.12, -0.16);
      legL.knee.rotation.set(lerp(0.85, 2.08, crouchU), 0, 0);
      legL.footGrp.rotation.set(-0.45, 0, 0);
      legR.hip.rotation.set(-lerp(0.45, 1.38, crouchU), -0.12, 0.16);
      legR.knee.rotation.set(lerp(0.78, 1.98, crouchU), 0, 0);
      legR.footGrp.rotation.set(-0.45, 0, 0);
      // 双臂自然屈肘抬至头脸前形成护头护颈姿态
      setArmEuler(armL, -1.45, 0.34, 0.32, -1.46);
      setArmEuler(armR, -1.45, -0.34, -0.32, -1.46);
      if (backShieldMesh) {
        backShieldMesh.visible = true;
        backShieldMat.uniforms.uOpacity.value = 0.14 + 0.05 * Math.sin(tAnim * 6.0);
      }
    } else if (pose === 'press_button' && buttonWorldPos) {
      // 姿态 2：2-Bone 解析 IK 精准拍键（微前倾自然屈肘，手掌精准按在目标按钮面上！）
      pelvis.position.set(0, 0.895, 0);
      torsoGrp.rotation.set(0.18, 0.08, 0);
      legL.hip.rotation.set(-0.16, 0, -0.04);
      legL.knee.rotation.set(0.24, 0, 0);
      legR.hip.rotation.set(0.14, 0, 0.04);
      legR.knee.rotation.set(0.14, 0, 0);
      // 左臂自然微屈垂于身侧
      setArmEuler(armL, -0.22, 0.0, 0.14, -0.58);

      // 将世界按钮坐标转换至 torsoGrp 局部空间并叠加 1.6cm 高频急促拍击往复微动
      root.updateMatrixWorld(true);
      const tapPulse = 0.5 + 0.5 * Math.sin(tAnim * 22.0);
      const targetW = buttonWorldPos.clone();
      // 拍击微动：0 = 紧贴键面，1 = 回抽 2.5cm 蓄力再拍
      const pullBack = (1.0 - tapPulse) * 0.028;
      const toPerson = new THREE.Vector3().subVectors(root.position, targetW).setY(0).normalize();
      targetW.addScaledVector(toPerson, pullBack);
      const targetLocal = torsoGrp.worldToLocal(targetW.clone());

      // 右肘自然向外下方弯折的极向量
      const poleLocal = new THREE.Vector3(0.55, -0.78, -0.18).normalize();
      const ik = solveTwoBoneArmIK(armR.shoulder.position, targetLocal, ARM_L1, ARM_L2, poleLocal);
      armR.shoulder.quaternion.copy(ik.qUpper);
      armR.elbow.quaternion.copy(ik.qLower);
      buttonTouching = ik.reachable && tapPulse > 0.52;
    } else if (pose === 'push_bike') {
      // B 组：弯腰前倾双臂屈肘试图推车/扑火
      pelvis.position.set(0, 0.82, 0);
      torsoGrp.rotation.set(0.46, 0, 0);
      legL.hip.rotation.set(-0.32, 0, -0.06);
      legL.knee.rotation.set(0.42, 0, 0);
      legR.hip.rotation.set(0.18, 0, 0.06);
      legR.knee.rotation.set(0.24, 0, 0);
      const pushOsc = 0.10 * Math.sin(tAnim * 11.0);
      setArmEuler(armL, -1.05 + pushOsc, 0.12, 0.16, -0.52);
      setArmEuler(armR, -1.12 - pushOsc, -0.12, -0.16, -0.48);
    } else {
      // 姿态 1：自然直立 (口鼻精确 1.55m)，微微呼吸起伏、双臂自然微屈（可选护口鼻）
      const isWalk = pose === 'walk';
      const walkAmp = isWalk ? 0.42 : 0.0;
      pelvis.position.set(0, 0.91 + 0.005 * breathWave, 0);
      torsoGrp.rotation.set(0.03 + 0.012 * breathWave, 0, 0);
      legL.hip.rotation.set(Math.sin(tAnim * 10.5) * walkAmp - 0.04, 0, -0.02);
      legL.knee.rotation.set(Math.max(0.06, -Math.cos(tAnim * 10.5) * walkAmp * 0.7 + 0.06), 0, 0);
      legR.hip.rotation.set(-Math.sin(tAnim * 10.5) * walkAmp - 0.02, 0, 0.02);
      legR.knee.rotation.set(Math.max(0.06, Math.cos(tAnim * 10.5) * walkAmp * 0.7 + 0.06), 0, 0);

      if (coverMouth) {
        // 本能抬起左前臂捂口鼻，右臂自然微屈
        setArmEuler(armL, -0.92, 0.36, 0.24, -1.62);
        setArmEuler(armR, -0.10, 0.0, -0.10, -0.34);
      } else {
        setArmEuler(armL, -0.08 - Math.sin(tAnim * 10.5) * walkAmp * 0.5, 0, 0.09, -0.30);
        setArmEuler(armR, -0.08 + Math.sin(tAnim * 10.5) * walkAmp * 0.5, 0, -0.09, -0.30);
      }
    }

    // 实时更新全息边缘光色彩与口鼻高度预警环
    root.updateMatrixWorld(true);
    const mouthW = new THREE.Vector3();
    mouthAnchor.getWorldPosition(mouthW);

    if (isHero) {
      const dm = clamp(dangerMix, 0, 1);
      if (pose === 'crouch_shield' && dm < 0.2) {
        holoMat.uniforms.uRimColor.value.copy(heroCyanRim).lerp(heroSafeMint, 0.35);
      } else {
        holoMat.uniforms.uRimColor.value.copy(heroCyanRim).lerp(heroCrimsonRim, dm);
      }
      holoMat.uniforms.uRimStrength.value = dimDisabled ? 0.58 : (pose.startsWith('mg_') ? 1.65 : 1.48);
      holoMat.uniforms.uOpacity.value = dimDisabled ? 0.62 : 0.92;
      jointHoloMat.uniforms.uRimColor.value.copy(holoMat.uniforms.uRimColor.value);
      jointHoloMat.uniforms.uRimStrength.value = dimDisabled ? 0.26 : 0.50;
      jointRingMat.color.copy(holoMat.uniforms.uRimColor.value);

      if (breathRingMesh) {
        const showRing = showBreathRing && pose !== 'collapsed';
        breathRingMesh.visible = showRing;
        if (showRing) {
          // 精确环绕在主角口鼻实时高度 (1.55m / 0.55m)
          const mouthLocal = root.worldToLocal(mouthW.clone());
          breathRingMesh.position.set(mouthLocal.x, mouthLocal.y, mouthLocal.z);
          const engulfed = smokeInterfaceY <= mouthW.y + 0.02;
          if (engulfed) {
            const pulse = 0.5 + 0.5 * Math.sin(tAnim * 24.0);
            breathRingMat.color.setRGB(1.65 + 0.55 * pulse, 0.16, 0.30);
            breathRingMat.opacity = 0.72 + 0.28 * pulse;
            breathRingMesh.scale.setScalar(1.0 + 0.08 * pulse);
          } else {
            breathRingMat.color.setRGB(0.14, 1.18, 1.35);
            breathRingMat.opacity = 0.84;
            breathRingMesh.scale.setScalar(1.0);
          }
        }
      }
    }

    return {
      buttonTouching,
      mouthWorldPos: mouthW,
      palmWorldPos: armR.palmAnchor.getWorldPosition(new THREE.Vector3()),
    };
  }

  function getHeadTopWorldPos() {
    root.updateMatrixWorld(true);
    return headTopAnchor.getWorldPosition(new THREE.Vector3());
  }

  function getMouthWorldPos() {
    root.updateMatrixWorld(true);
    return mouthAnchor.getWorldPosition(new THREE.Vector3());
  }

  return {
    root,
    holoMat,
    setPose,
    getHeadTopWorldPos,
    getMouthWorldPos,
    usingGlb: false,
  };
}
