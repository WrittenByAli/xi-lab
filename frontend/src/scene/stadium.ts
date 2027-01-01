/*
 * The XI-Lab stadium: one 3D scene behind both sites.
 *
 * A floodlit ground at night with a crowd, eleven fielders, a batter and a bowler, and a
 * leather ball that floats in front of the camera. The page sets the view (by scroll or by
 * route) and the camera flies there. `bowl()` plays one delivery.
 *
 * It runs in a worker where the browser allows it (client.ts, serveStadium below), so
 * neither building the ground nor drawing it holds up the page. createStadium compiles
 * every material and uploads every texture before it resolves: nothing is left to prepare
 * the first time the camera reaches a place. For the same reason the set of lights never
 * changes while it runs, as three.js rebuilds every lit material when it does.
 *
 * Everything is built here in code: no model files, no downloaded textures. The Selection
 * Room loads this module as a built file (agentic/scene/stadium.js, see
 * scripts/build-scene.mjs); the React app imports it directly.
 *
 * It is decoration. Nothing in it carries information the page does not also give as text,
 * and the deliveries are random, not forecasts.
 */
import {
  ACESFilmicToneMapping,
  AdditiveBlending,
  BackSide,
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  CapsuleGeometry,
  CatmullRomCurve3,
  CircleGeometry,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  DoubleSide,
  Group,
  HemisphereLight,
  InstancedMesh,
  LatheGeometry,
  LineBasicMaterial,
  LineSegments,
  MathUtils,
  Mesh,
  MeshBasicMaterial,
  MeshPhysicalMaterial,
  MeshStandardMaterial,
  Object3D,
  PMREMGenerator,
  PerspectiveCamera,
  PlaneGeometry,
  Points,
  RepeatWrapping,
  SRGBColorSpace,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  Texture,
  TorusGeometry,
  TubeGeometry,
  Vector2,
  Vector3,
  WebGLRenderer,
} from 'three'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'

export type ViewName = 'hero' | 'room' | 'meeting' | 'limits' | 'network' | 'side'
export type Outcome = '0' | '1' | '2' | '4' | '6' | 'W'
export type Speaker = 'selector' | 'challenger' | null

export interface StadiumOptions {
  /** 'full' animates; 'step' draws one frame per change; 'fixed' draws one still view. */
  motion?: 'full' | 'step' | 'fixed'
  view?: ViewName
  /** CSS pixels of the canvas, and the screen's pixel ratio. A worker cannot ask. */
  width: number
  height: number
  dpr?: number
  cores?: number
  /** Called if the scene cannot keep a usable frame rate, or the GPU is lost. */
  onFail?: () => void
  /** Called as the work of building the ground moves on. */
  onStep?: (step: Step) => void
  /** Called when a delivery is over and another can be bowled. */
  onIdle?: () => void
}

export type Step = 'build' | 'light' | 'draw'

export interface Stadium {
  /** Begin to move. Until then the first picture stands still. */
  start: () => void
  /** False while the page is hidden. */
  show: (on: boolean) => void
  /** How much the page covers the scene, 0 to 1. Covered, it draws half as often. */
  veil: (amount: number) => void
  setView: (view: ViewName) => void
  /** Blend two views: 0 is `from`, 1 is `to`. */
  blend: (from: ViewName, to: ViewName, t: number) => void
  pointer: (x: number, y: number) => void
  bowl: (outcome?: Outcome) => Promise<Outcome | null>
  playing: () => boolean
  busy: (on: boolean) => void
  speaker: (who: Speaker) => void
  cheer: () => void
  resize: (width: number, height: number, dpr?: number) => void
  dispose: () => void
}

interface View {
  pos: [number, number, number]
  look: [number, number, number]
  fov: number
  /** The floating ball in camera space: x and y as shares of the half-screen, then depth. */
  ball: [number, number, number]
  /** The same for a tall, narrow screen. */
  ballTall: [number, number, number]
  drift: number
}

const VIEWS: Record<ViewName, View> = {
  hero: { pos: [-19, 3.4, 47], look: [6, 9, -14], fov: 44, ball: [0.5, 0.02, 4.6], ballTall: [0.42, 0.66, 7.4], drift: 1 },
  room: { pos: [4, 62, 74], look: [0, 0, 2], fov: 42, ball: [0.94, 0.72, 13], ballTall: [0.82, 0.8, 17], drift: 0.6 },
  meeting: { pos: [-9.5, 3.1, 15.5], look: [1.5, 2.6, -2], fov: 48, ball: [0.93, 0.5, 12], ballTall: [0.8, 0.82, 18], drift: 0.5 },
  limits: { pos: [34, 11, 28], look: [-60, 26, -46], fov: 46, ball: [-0.93, 0.62, 13], ballTall: [0.8, 0.82, 18], drift: 0.8 },
  network: { pos: [120, 250, 330], look: [0, 0, -60], fov: 46, ball: [0.88, 0.62, 9], ballTall: [0.72, 0.78, 14], drift: 1.4 },
  side: { pos: [46, 7, 40], look: [-14, 9, -18], fov: 44, ball: [0.86, 0.68, 11], ballTall: [0.8, 0.84, 17], drift: 0.7 },
}

const RUST = '#d06a4c'
const GREEN = '#8fbf7f'
const CREAM = '#efe8dc'
const ROPE = 68

/** Fielding places as [x, z]. The batter stands at +z. The first is the keeper. */
const FIELD: [number, number][] = [
  [0, 14.5], [4.2, 15.5], [-21, 4], [-17, -15], [17, -17], [24, 5], [34, 31], [-30, 30], [-38, -40], [36, -44],
]

const smooth = (t: number) => t * t * (3 - 2 * t)
const clamp01 = (t: number) => Math.min(1, Math.max(0, t))

/** A repeatable random stream, so the crowd and the stars sit in the same places each visit. */
function seeded(seed: number) {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = Math.imul(s ^ (s >>> 15), 1 | s)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function paint(w: number, h: number, draw: (g: CanvasRenderingContext2D) => void, colour = true): CanvasTexture {
  const inPage = typeof document !== 'undefined'
  const c = inPage ? document.createElement('canvas') : new OffscreenCanvas(w, h)
  c.width = w
  c.height = h
  draw(c.getContext('2d') as CanvasRenderingContext2D)
  const t = new CanvasTexture(c as HTMLCanvasElement)
  if (colour) t.colorSpace = SRGBColorSpace
  t.anisotropy = 8
  return t
}

function tint(geometry: BufferGeometry, colour: string): BufferGeometry {
  const g = geometry.index ? geometry.toNonIndexed() : geometry
  const c = new Color(colour)
  const n = g.attributes.position.count
  const a = new Float32Array(n * 3)
  for (let i = 0; i < n; i++) c.toArray(a, i * 3)
  g.setAttribute('color', new BufferAttribute(a, 3))
  return g
}

// ── The leather ball ────────────────────────────────────────────────────────────────────

function leatherBall(quality: number): Group {
  const ball = new Group()
  const rnd = seeded(7)
  const W = quality > 0 ? 1024 : 512
  const H = W / 2
  const colour = paint(W, H, (g) => {
    g.fillStyle = '#8d1713'
    g.fillRect(0, 0, W, H)
    for (let i = 0; i < 1500; i++) {
      const light = rnd() > 0.5
      g.fillStyle = light ? `rgba(190,52,40,${rnd() * 0.09})` : `rgba(40,4,4,${rnd() * 0.14})`
      g.beginPath()
      g.ellipse(rnd() * W, rnd() * H, 4 + rnd() * 40, 2 + rnd() * 16, rnd() * 3, 0, 7)
      g.fill()
    }
    // Scuffs from the pitch.
    g.lineCap = 'round'
    for (let i = 0; i < 46; i++) {
      g.strokeStyle = `rgba(232,196,170,${0.04 + rnd() * 0.12})`
      g.lineWidth = 0.6 + rnd() * 1.6
      const x = rnd() * W
      const y = rnd() * H
      g.beginPath()
      g.moveTo(x, y)
      g.lineTo(x + (rnd() - 0.5) * 60, y + (rnd() - 0.5) * 22)
      g.stroke()
    }
    // The maker's stamp, in worn gold.
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    g.fillStyle = 'rgba(236,196,120,.86)'
    for (const x of [W * 0.25, W * 0.75]) {
      g.font = `600 ${W * 0.062}px Georgia, serif`
      g.fillText('XI·LAB', x, H * 0.29)
      g.font = `600 ${W * 0.017}px Georgia, serif`
      g.fillText('SELECTION ROOM', x, H * 0.37)
      g.fillText('★  T20  ★', x, H * 0.215)
    }
  })
  const bump = paint(
    W,
    H,
    (g) => {
      g.fillStyle = '#808080'
      g.fillRect(0, 0, W, H)
      for (let i = 0; i < 26000 * (W / 1024); i++) {
        const v = 95 + rnd() * 75
        g.fillStyle = `rgba(${v},${v},${v},.5)`
        g.beginPath()
        g.arc(rnd() * W, rnd() * H, 0.8 + rnd() * 2.2, 0, 7)
        g.fill()
      }
      // The quarter seam: a groove across each cup.
      g.strokeStyle = '#303030'
      g.lineWidth = 3
      for (const x of [W * 0.5, W]) {
        g.beginPath()
        g.moveTo(x - 1, 0)
        g.lineTo(x - 1, H)
        g.stroke()
      }
    },
    false,
  )
  const skin = new MeshPhysicalMaterial({
    map: colour,
    bumpMap: bump,
    bumpScale: 1.4,
    roughness: 0.42,
    clearcoat: 0.75,
    clearcoatRoughness: 0.28,
    envMapIntensity: 1.1,
  })
  ball.add(new Mesh(new SphereGeometry(1, quality > 0 ? 96 : 56, quality > 0 ? 64 : 36), skin))

  const band = new Mesh(new TorusGeometry(0.985, 0.034, 10, 120), new MeshStandardMaterial({ color: '#74120f', roughness: 0.6 }))
  band.rotation.x = Math.PI / 2
  ball.add(band)

  // Six rows of stitching, three each side of the join.
  const rows = [-0.115, -0.072, -0.028, 0.028, 0.072, 0.115]
  const per = quality > 0 ? 96 : 64
  const thread = new InstancedMesh(
    new CapsuleGeometry(0.0085, 0.032, 3, 6),
    new MeshStandardMaterial({ color: '#efe3c8', roughness: 0.75 }),
    rows.length * per,
  )
  const o = new Object3D()
  let k = 0
  rows.forEach((lat, r) => {
    const up = Math.abs(lat) < 0.05 ? 1.018 : 1.004
    for (let i = 0; i < per; i++) {
      const a = ((i + (r % 2) / 2) / per) * Math.PI * 2
      const y = Math.sin(lat)
      const c = Math.cos(lat)
      o.position.set(Math.cos(a) * c * up, y * up, Math.sin(a) * c * up)
      o.lookAt(o.position.clone().multiplyScalar(2))
      o.rotateZ(r < 3 ? 0.5 : -0.5)
      o.updateMatrix()
      thread.setMatrixAt(k++, o.matrix)
    }
  })
  ball.add(thread)
  return ball
}

// ── People ──────────────────────────────────────────────────────────────────────────────

function figure(shirt: string, trousers: string, cap: string, helmet = false): BufferGeometry {
  const part = (g: BufferGeometry, colour: string, x: number, y: number, z: number, rz = 0, rx = 0) => {
    g.rotateX(rx)
    g.rotateZ(rz)
    g.translate(x, y, z)
    return tint(g, colour)
  }
  const skin = '#a8714f'
  const parts = [
    part(new CapsuleGeometry(0.105, 0.66, 3, 8), trousers, -0.14, 0.46, 0, -0.07),
    part(new CapsuleGeometry(0.105, 0.66, 3, 8), trousers, 0.14, 0.46, 0, 0.07),
    part(new CapsuleGeometry(0.235, 0.4, 4, 10), shirt, 0, 1.18, 0),
    part(new CapsuleGeometry(0.075, 0.46, 3, 8), shirt, -0.33, 1.14, 0.07, -0.32, -0.25),
    part(new CapsuleGeometry(0.075, 0.46, 3, 8), shirt, 0.33, 1.14, 0.07, 0.32, -0.25),
    part(new SphereGeometry(0.075, 8, 8), skin, -0.44, 0.86, 0.15),
    part(new SphereGeometry(0.075, 8, 8), skin, 0.44, 0.86, 0.15),
    part(new SphereGeometry(0.155, 14, 12), skin, 0, 1.71, 0),
    part(new SphereGeometry(helmet ? 0.19 : 0.17, 14, 8, 0, Math.PI * 2, 0, Math.PI / 2), cap, 0, 1.735, 0),
    part(new CylinderGeometry(0.15, 0.15, 0.025, 12), cap, 0, 1.745, 0.12),
  ]
  return mergeGeometries(parts)
}

// ── The ground ──────────────────────────────────────────────────────────────────────────

function turf(size: number): CanvasTexture {
  const rnd = seeded(21)
  return paint(size, size, (g) => {
    const mid = size / 2
    const m = size / 180 // pixels a metre; the texture covers 180 m
    g.fillStyle = '#27431f'
    g.fillRect(0, 0, size, size)
    for (let i = -14; i < 14; i++) {
      g.fillStyle = i % 2 ? '#2f5226' : '#274620'
      g.fillRect(mid + i * 6.5 * m, 0, 6.5 * m, size)
    }
    g.globalAlpha = 0.35
    for (let i = -14; i < 14; i++) {
      if (i % 2) continue
      g.fillStyle = '#1d3718'
      g.fillRect(0, mid + i * 6.5 * m, size, 6.5 * m)
    }
    g.globalAlpha = 1
    for (let i = 0; i < 26000; i++) {
      g.fillStyle = rnd() > 0.5 ? 'rgba(150,190,110,.06)' : 'rgba(8,20,6,.1)'
      g.fillRect(rnd() * size, rnd() * size, 2, 2)
    }
    // The square and the strip.
    g.fillStyle = 'rgba(120,120,70,.28)'
    g.fillRect(mid - 13 * m, mid - 12.5 * m, 26 * m, 25 * m)
    g.fillStyle = '#a58d5f'
    g.fillRect(mid - 1.6 * m, mid - 11.5 * m, 3.2 * m, 23 * m)
    for (let i = 0; i < 700; i++) {
      g.fillStyle = rnd() > 0.5 ? 'rgba(226,206,160,.12)' : 'rgba(84,62,34,.16)'
      g.fillRect(mid - 1.6 * m + rnd() * 3.2 * m, mid - 11.5 * m + rnd() * 23 * m, 1 + rnd() * 3, 2 + rnd() * 7)
    }
    g.strokeStyle = 'rgba(250,245,232,.92)'
    g.lineWidth = Math.max(1, 0.12 * m)
    for (const s of [-1, 1]) {
      g.beginPath()
      g.moveTo(mid - 1.5 * m, mid + s * 8.9 * m)
      g.lineTo(mid + 1.5 * m, mid + s * 8.9 * m)
      g.moveTo(mid - 1.3 * m, mid + s * 10.1 * m)
      g.lineTo(mid + 1.3 * m, mid + s * 10.1 * m)
      g.stroke()
    }
    // The thirty-yard circle, as dots.
    g.fillStyle = 'rgba(250,245,232,.85)'
    for (let i = 0; i < 64; i++) {
      const a = (i / 64) * Math.PI * 2
      g.beginPath()
      g.arc(mid + Math.cos(a) * 27.4 * m, mid + Math.sin(a) * 27.4 * m, 0.3 * m, 0, 7)
      g.fill()
    }
  })
}

function glow(colour: string): Texture {
  return paint(128, 128, (g) => {
    const r = g.createRadialGradient(64, 64, 0, 64, 64, 64)
    r.addColorStop(0, '#fff')
    r.addColorStop(0.12, colour)
    r.addColorStop(0.42, `${colour}38`)
    r.addColorStop(1, `${colour}00`)
    g.fillStyle = r
    g.fillRect(0, 0, 128, 128)
  })
}

const CROWD_VERTEX = `
attribute vec3 tone; attribute float seed;
uniform float time, wave, scale, cheer;
varying vec3 vTone; varying float vFlash;
void main() {
  vec3 p = position;
  float a = atan(p.z, p.x);
  float w = exp(-pow(sin((a - wave) * .5) * 4.2, 2.)) * step(.001, wave);
  p.y += w * 1.5 + (cheer + .12) * abs(sin(time * (3. + seed * 3.) + seed * 40.)) * .8;
  vec4 mv = modelViewMatrix * vec4(p, 1.);
  float f = fract(seed * 91.7 + time * .11);
  vFlash = smoothstep(.988, 1., f) * step(.8, seed);
  vTone = tone * (.62 + w * .9 + cheer * .35);
  gl_PointSize = clamp(scale * (.66 + vFlash * .7) / -mv.z, 1., 16.);
  gl_Position = projectionMatrix * mv;
}`
const CROWD_FRAGMENT = `
varying vec3 vTone; varying float vFlash;
void main() {
  float d = length(gl_PointCoord - .5);
  if (d > .5) discard;
  gl_FragColor = vec4(mix(vTone, vec3(1.6), vFlash), 1.);
  #include <colorspace_fragment>
}`

const SKY_FRAGMENT = `
varying vec3 vDir;
void main() {
  float h = clamp(vDir.y, 0., 1.);
  vec3 low = vec3(.034, .02, .014), high = vec3(.0034, .003, .0042);
  vec3 c = mix(low, high, pow(h, .34));
  c += vec3(.05, .017, .008) * pow(1. - h, 9.) * (.6 + .4 * vDir.x);
  gl_FragColor = vec4(c, 1.);
  #include <colorspace_fragment>
}`

const ARC_FRAGMENT = `
uniform float time, offset, fade; uniform vec3 tone; varying vec2 vUv;
void main() {
  float head = fract(time * .22 + offset);
  float d = head - vUv.x; d += step(d, 0.);
  float pulse = pow(1. - d, 9.);
  gl_FragColor = vec4(tone * (.28 + pulse * 2.4), (.24 + pulse) * fade);
}`
const UV_VERTEX = `varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`

interface Play {
  outcome: Outcome
  t: number
  /** Where the ball lands or stops. */
  target: Vector3
  height: number
  flight: number
  chaser: number
  done: (o: Outcome | null) => void
  called: boolean
}

/** The most pixels to draw. More than this is not worth its cost on a soft night scene. */
const PIXELS = [1_000_000, 2_200_000]
/** Let the thread answer before the next piece of work. */
const breathe = () => new Promise((done) => setTimeout(done))

export async function createStadium(canvas: HTMLCanvasElement | OffscreenCanvas, options: StadiumOptions): Promise<Stadium> {
  const motion = options.motion ?? 'full'
  let { width, height, dpr = 1 } = options
  const small = Math.min(width, height) < 620
  const quality = small || (options.cores || 8) <= 4 ? 0 : 1
  options.onStep?.('build')

  const renderer = new WebGLRenderer({ canvas: canvas as HTMLCanvasElement, antialias: true, powerPreference: 'high-performance' })
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.08
  renderer.shadowMap.enabled = quality > 0
  // Drawn by hand, every few frames: the shadows of people who barely move.
  renderer.shadowMap.autoUpdate = false
  /** Lowered step by step on a slow machine. */
  let detail = 1

  const scene = new Scene()
  const camera = new PerspectiveCamera(44, 1, 0.1, 1600)
  scene.add(camera)
  const rnd = seeded(3)
  const time = { value: 0 }

  // Reflections: a dark room with a few bright panels, like floodlights.
  const room = new Scene()
  const panel = (colour: string, power: number, x: number, y: number, z: number, w: number, h: number) => {
    const m = new Mesh(new PlaneGeometry(w, h), new MeshBasicMaterial({ color: new Color(colour).multiplyScalar(power), side: DoubleSide }))
    m.position.set(x, y, z)
    m.lookAt(0, 0, 0)
    room.add(m)
  }
  room.add(new Mesh(new SphereGeometry(30, 16, 12), new MeshBasicMaterial({ color: '#15100d', side: BackSide })))
  panel('#fff1dc', 16, -9, 10, 7, 7, 4)
  panel('#ffd9bd', 11, 12, 7, 3, 4, 5)
  panel('#dfeaff', 7, 2, 12, -11, 8, 3)
  panel(RUST, 5, 10, -4, -8, 6, 5)
  panel(GREEN, 2.4, -12, -3, -5, 5, 5)
  const pmrem = new PMREMGenerator(renderer)
  const environment = pmrem.fromScene(room, 0.035).texture
  pmrem.dispose()

  // Sky and stars.
  const sky = new Mesh(
    new SphereGeometry(1200, 24, 16),
    new ShaderMaterial({
      side: BackSide,
      depthWrite: false,
      vertexShader: `varying vec3 vDir; void main() { vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }`,
      fragmentShader: SKY_FRAGMENT,
    }),
  )
  scene.add(sky)

  const crowdMaterial = new ShaderMaterial({
    uniforms: { time, wave: { value: 0 }, cheer: { value: 0 }, scale: { value: 700 } },
    vertexShader: CROWD_VERTEX,
    fragmentShader: CROWD_FRAGMENT,
  })
  const cloud = (positions: number[], tones: number[]) => {
    const g = new BufferGeometry()
    const n = positions.length / 3
    g.setAttribute('position', new BufferAttribute(new Float32Array(positions), 3))
    g.setAttribute('tone', new BufferAttribute(new Float32Array(tones), 3))
    g.setAttribute('seed', new BufferAttribute(Float32Array.from({ length: n }, () => rnd()), 1))
    const p = new Points(g, crowdMaterial)
    p.frustumCulled = false
    return p
  }
  {
    const pos: number[] = []
    const g = new BufferGeometry()
    for (let i = 0; i < 700; i++) {
      const a = rnd() * Math.PI * 2
      const y = 0.08 + rnd() * 0.9
      const r = Math.sqrt(1 - Math.min(0.98, y * y)) * 1100
      pos.push(Math.cos(a) * r, y * 1100, Math.sin(a) * r)
    }
    g.setAttribute('position', new BufferAttribute(new Float32Array(pos), 3))
    const stars = new Points(g, new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { time },
      vertexShader: `uniform float time; varying float a; void main() { a = .35 + .4 * abs(sin(position.x * 7. + time * .7)); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); gl_PointSize = 1.6 + fract(position.z) * 1.4; }`,
      fragmentShader: `varying float a; void main() { gl_FragColor = vec4(1., .93, .84, a); }`,
    }))
    scene.add(stars)
  }

  // Grass, with the dark country beyond it.
  const grass = new MeshStandardMaterial({ map: turf(quality > 0 ? 2048 : 1024), roughness: 0.96 })
  // The texture covers 180 m; the ground is the middle 154 m of it.
  grass.map?.repeat.setScalar(154 / 180)
  grass.map?.offset.setScalar(13 / 180)
  const field = new Mesh(new CircleGeometry(77, 96), grass)
  field.rotation.x = -Math.PI / 2
  field.receiveShadow = true
  scene.add(field)
  const plain = new Mesh(new CircleGeometry(1150, 48), new MeshBasicMaterial({ color: '#090807' }))
  plain.rotation.x = -Math.PI / 2
  plain.position.y = -0.4
  scene.add(plain)

  // Towns in the dark, seen from the air.
  const towns: number[] = []
  const townTones: number[] = []
  for (let i = 0; i < 34; i++) {
    const a = rnd() * Math.PI * 2
    const d = 210 + rnd() * 560
    const spread = 12 + rnd() * 46
    for (let j = 0; j < 46; j++) {
      const b = rnd() * Math.PI * 2
      const e = Math.pow(rnd(), 1.7) * spread
      towns.push(Math.cos(a) * d + Math.cos(b) * e, 0.4, Math.sin(a) * d + Math.sin(b) * e)
      const v = 0.25 + rnd() * 0.9
      townTones.push(v, v * 0.68, v * 0.38)
    }
  }
  const country = cloud(towns, townTones)
  scene.add(country)

  const rope = new Mesh(new TorusGeometry(ROPE, 0.22, 6, 160), new MeshStandardMaterial({ color: CREAM, roughness: 0.7, emissive: CREAM, emissiveIntensity: 0.16 }))
  rope.rotation.x = Math.PI / 2
  rope.position.y = 0.2
  scene.add(rope)

  // The LED boards.
  const boards = paint(2048, 64, (g) => {
    g.fillStyle = '#120c09'
    g.fillRect(0, 0, 2048, 64)
    g.textBaseline = 'middle'
    g.font = '700 38px Inter, "Segoe UI", sans-serif'
    const words: [string, string][] = [['XI·LAB', '#ff9a78'], ['SELECTION ROOM', '#efe8dc'], ['PICK', '#a9dd97'], ['CHALLENGE', '#ff9a78'], ['TEST', '#efe8dc'], ['PUBLISH', '#a9dd97']]
    let x = 24
    for (const [w, c] of words) {
      g.fillStyle = c
      g.fillText(w, x, 34)
      x += g.measureText(w).width + 130
      g.fillStyle = '#47342b'
      g.fillRect(x - 78, 26, 26, 14)
    }
  })
  boards.wrapS = RepeatWrapping
  boards.repeat.set(-6, 1)
  const boardRing = new Mesh(new CylinderGeometry(73, 73, 1.7, 120, 1, true), new MeshBasicMaterial({ map: boards, side: BackSide, toneMapped: false }))
  boardRing.position.y = 0.95
  scene.add(boardRing)

  // Two tiers of stand, and people in them.
  const tiers: [number, number][] = [[76, 0], [76, 2.4], [96, 13], [96, 17.5], [99, 17.5], [118, 31], [118, 33], [121, 33], [121, 0]]
  const stand = new Mesh(
    new LatheGeometry(tiers.map(([r, y]) => new Vector2(r, y)), 72),
    new MeshStandardMaterial({ color: '#1c1815', roughness: 0.95, side: DoubleSide, flatShading: true }),
  )
  scene.add(stand)
  {
    const pos: number[] = []
    const tone: number[] = []
    const shirts = [CREAM, RUST, GREEN, '#5b9bd5', '#d2a85a', '#7d7266', '#5d534a', '#8a4a38'].map((c) => new Color(c))
    const seats = quality > 0 ? 15000 : 6000
    for (let i = 0; i < seats; i++) {
      const upper = rnd() > 0.46
      const rows = upper ? 15 : 14
      const row = Math.floor(rnd() * rows) / rows
      const r = (upper ? 100 : 77.5) + row * 18
      const y = (upper ? 18.4 : 3.6) + row * (upper ? 12.8 : 9.6)
      const a = rnd() * Math.PI * 2
      // Gangways.
      if (Math.abs(((a * 12) / Math.PI) % 1) < 0.07) continue
      pos.push(Math.cos(a) * r, y, Math.sin(a) * r)
      const c = shirts[Math.floor(rnd() * shirts.length)]
      const v = 0.35 + rnd() * 0.5
      tone.push(c.r * v, c.g * v, c.b * v)
    }
    scene.add(cloud(pos, tone))
  }
  const rim = new Mesh(new TorusGeometry(119.5, 0.16, 4, 120), new MeshBasicMaterial({ color: new Color(RUST).multiplyScalar(1.5) }))
  rim.rotation.x = Math.PI / 2
  rim.position.y = 33.4
  scene.add(rim)

  // Floodlights: a mast, a bank of lamps, its glow and its beam.
  const warmGlow = glow('#ffdcb4')
  const beam = new ShaderMaterial({
    transparent: true,
    depthWrite: false,
    side: DoubleSide,
    blending: AdditiveBlending,
    vertexShader: UV_VERTEX,
    fragmentShader: `varying vec2 vUv; uniform float time; void main() { float edge = sin(vUv.x * 6.2832) * .5 + .5; gl_FragColor = vec4(1., .86, .68, pow(vUv.y, 2.2) * (.075 + .035 * edge)); }`,
    uniforms: { time },
  })
  const lampGlows: Sprite[] = []
  const steel = new MeshStandardMaterial({ color: '#2b2622', roughness: 0.8 })
  const lamp = new MeshBasicMaterial({ color: new Color('#fff0d8').multiplyScalar(2.4) })
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2 + 0.42
    const tower = new Group()
    tower.position.set(Math.cos(a) * 127, 0, Math.sin(a) * 127)
    const mast = new Mesh(new CylinderGeometry(0.7, 1.5, 62, 6), steel)
    mast.position.y = 31
    tower.add(mast)
    const head = new Group()
    head.position.y = 64
    const frame = new Mesh(new BoxGeometry(15, 9, 0.8), steel)
    head.add(frame)
    const lamps = new InstancedMesh(new CircleGeometry(0.95, 14), lamp, 24)
    const o = new Object3D()
    for (let j = 0; j < 24; j++) {
      o.position.set((j % 6) * 2.35 - 5.9, Math.floor(j / 6) * 2.15 - 3.2, 0.45)
      o.updateMatrix()
      lamps.setMatrixAt(j, o.matrix)
    }
    head.add(lamps)
    tower.add(head)
    scene.add(tower)
    tower.updateMatrixWorld()
    head.lookAt(0, 8, 0)
    const s = new Sprite(new SpriteMaterial({ map: warmGlow, blending: AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.8 }))
    s.scale.setScalar(52)
    s.position.set(Math.cos(a) * 125, 64, Math.sin(a) * 125)
    scene.add(s)
    lampGlows.push(s)
    const g = new ConeGeometry(34, 118, 28, 1, true)
    g.translate(0, -59, 0)
    const cone = new Mesh(g, beam)
    cone.position.copy(s.position)
    cone.quaternion.setFromUnitVectors(new Vector3(0, -1, 0), new Vector3(0, 0, 0).sub(s.position).normalize())
    scene.add(cone)
  }

  // Light.
  scene.add(new HemisphereLight('#ffe9cf', '#1c2a16', 0.85))
  const key = new DirectionalLight('#fff0dc', 2.5)
  key.position.set(-46, 62, 38)
  if (quality > 0) {
    key.castShadow = true
    key.shadow.mapSize.set(2048, 2048)
    Object.assign(key.shadow.camera, { left: -52, right: 52, top: 52, bottom: -52, near: 10, far: 170 })
    key.shadow.bias = -0.0006
  }
  scene.add(key)
  const cool = new DirectionalLight('#cfdcff', 0.9)
  cool.position.set(50, 50, -46)
  scene.add(cool)

  // People. One geometry each for the fielding side, the bowler and the batters.
  const cloth = new MeshStandardMaterial({ vertexColors: true, roughness: 0.82 })
  const people = new Group()
  scene.add(people)
  const person = (g: BufferGeometry, x: number, z: number) => {
    const m = new Mesh(g, cloth)
    m.position.set(x, 0, z)
    m.scale.setScalar(1.32)
    m.castShadow = quality > 0
    people.add(m)
    return m
  }
  const fieldKit = figure('#e6dccb', '#d9cfbd', RUST)
  const fielders = FIELD.map(([x, z]) => {
    const m = person(fieldKit, x, z)
    m.lookAt(0, 0, 8)
    return m
  })
  const bowler = person(fieldKit, 1.1, -24)
  const arm = new Mesh(tint(new CapsuleGeometry(0.075, 0.6, 3, 8).translate(0, 0.34, 0), '#e6dccb'), cloth)
  arm.position.set(0.3, 1.42, 0)
  bowler.add(arm)
  const batKit = figure('#4d8fce', '#3b74ab', '#234a70', true)
  const batter = person(batKit, -0.75, 9.3)
  batter.rotation.y = Math.PI * 0.62
  const runner = person(batKit, 1.9, -9.6)
  runner.rotation.y = 0
  const batPivot = new Group()
  const bat = mergeGeometries([
    tint(new BoxGeometry(0.16, 0.62, 0.06).translate(0, -0.78, 0), '#d9b57c'),
    tint(new CylinderGeometry(0.028, 0.028, 0.42, 8).translate(0, -0.28, 0), '#33241b'),
  ])
  batPivot.add(new Mesh(bat, cloth))
  batPivot.position.set(-0.36, 1.32, 9.35)
  batPivot.scale.setScalar(1.35)
  people.add(batPivot)

  // The two captains who talk in the meeting.
  const captain = (shirt: string, x: number, turn: number) => {
    const m = new Mesh(figure(shirt, '#2b2622', shirt), cloth)
    m.position.set(x, 0, 2.5)
    m.rotation.y = turn
    m.scale.setScalar(1.7)
    m.castShadow = quality > 0
    // Lit from within, with a pool of light at their feet. A real light here would cost
    // every lit pixel of the ground, and switching it would rebuild every material.
    const own = cloth.clone()
    own.emissive = new Color(shirt)
    own.emissiveIntensity = 0
    m.material = own
    const pool = new Mesh(
      new PlaneGeometry(13, 13),
      new MeshBasicMaterial({ map: glow(shirt), transparent: true, opacity: 0, blending: AdditiveBlending, depthWrite: false }),
    )
    pool.rotation.x = -Math.PI / 2
    pool.position.set(x, 0.05, 2.5)
    const ring = new Mesh(
      new TorusGeometry(1.15, 0.035, 6, 48),
      new MeshBasicMaterial({ color: new Color(shirt).multiplyScalar(1.6), transparent: true }),
    )
    ring.rotation.x = Math.PI / 2
    ring.position.set(x, 0.07, 2.5)
    const g = new Group()
    g.add(m, pool, ring)
    scene.add(g)
    return { group: g, m, own, pool, ring, level: 0 }
  }
  const selector = captain(GREEN, -2.6, Math.PI / 2 - 0.35)
  const challenger = captain(RUST, 2.6, -Math.PI / 2 + 0.35)

  // Wickets.
  const wood = new MeshStandardMaterial({ color: '#e9c98d', roughness: 0.55, emissive: '#5a3413', emissiveIntensity: 0.3 })
  const wickets = new Group()
  const stumps: Mesh[] = []
  for (const z of [-10.06, 10.06]) {
    for (const x of [-0.17, 0, 0.17]) {
      const s = new Mesh(new CylinderGeometry(0.035, 0.035, 1.05, 8), wood)
      s.position.set(x, 0.52, z)
      s.castShadow = quality > 0
      wickets.add(s)
      if (z > 0) stumps.push(s)
    }
    const bail = new Mesh(new CylinderGeometry(0.022, 0.022, 0.38, 6), wood)
    bail.rotation.z = Math.PI / 2
    bail.position.set(0, 1.07, z)
    wickets.add(bail)
    if (z > 0) stumps.push(bail)
  }
  scene.add(wickets)
  const stumpHome = stumps.map((s) => ({ p: s.position.clone(), r: s.rotation.clone() }))

  // The match ball, its glow and its trail.
  const matchBall = new Mesh(new SphereGeometry(0.17, 16, 12), new MeshStandardMaterial({ color: '#fff4e4', emissive: '#ffb08c', emissiveIntensity: 1.6 }))
  const ballGlow = new Sprite(new SpriteMaterial({ map: glow('#ff9a70'), blending: AdditiveBlending, depthWrite: false, transparent: true }))
  ballGlow.scale.setScalar(4.2)
  matchBall.add(ballGlow)
  matchBall.visible = false
  scene.add(matchBall)
  const TRAIL = 44
  const trailPos = new Float32Array(TRAIL * 6)
  const trailCol = new Float32Array(TRAIL * 6)
  const trail = new LineSegments(
    new BufferGeometry().setAttribute('position', new BufferAttribute(trailPos, 3)).setAttribute('color', new BufferAttribute(trailCol, 3)),
    new LineBasicMaterial({ vertexColors: true, transparent: true, blending: AdditiveBlending, depthWrite: false }),
  )
  trail.frustumCulled = false
  trail.visible = false
  scene.add(trail)
  const trailPoints: Vector3[] = []

  // The big leather ball, fixed to the camera, with its own lights in the reflections.
  const hero = leatherBall(quality)
  hero.traverse((o) => {
    const m = (o as Mesh).material as MeshStandardMaterial | undefined
    if (m) {
      m.envMap = environment
      m.needsUpdate = true
    }
  })
  const heroSpin = new Group()
  heroSpin.add(hero)
  camera.add(heroSpin)
  hero.rotation.set(0.5, 0.2, 0.42)

  // Dust in the lights.
  const dustCount = quality > 0 ? 420 : 160
  const dust = new BufferGeometry()
  dust.setAttribute('position', new BufferAttribute(Float32Array.from({ length: dustCount * 3 }, (_, i) => (i % 3 === 1 ? rnd() * 26 : (rnd() - 0.5) * 110)), 3))
  const motes = new Points(
    dust,
    new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: AdditiveBlending,
      uniforms: { time },
      vertexShader: `uniform float time; varying float a; void main() { vec3 p = position; p.x += sin(time * .23 + position.y) * 2.; p.y = mod(p.y + time * .35, 26.); p.z += cos(time * .19 + position.x) * 2.; vec4 mv = modelViewMatrix * vec4(p, 1.); a = .35 * (1. - p.y / 26.) * smoothstep(1., 6., -mv.z); gl_PointSize = clamp(90. / -mv.z, 1., 7.); gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `varying float a; void main() { float d = length(gl_PointCoord - .5); gl_FragColor = vec4(1., .84, .66, a * smoothstep(.5, 0., d)); }`,
    }),
  )
  motes.frustumCulled = false
  scene.add(motes)

  // Other grounds across the country, joined to this one: the "for agent sites" view.
  const network = new Group()
  scene.add(network)
  const arcs: ShaderMaterial[] = []
  const nodeGlows = [glow('#8fbf7f'), glow('#d06a4c')]
  const places: [number, number][] = [[-250, -170], [210, -250], [-120, -380], [330, -70], [-330, 40], [60, -470], [-210, 170], [270, 110]]
  places.forEach(([x, z], i) => {
    const colour = i % 2 ? RUST : GREEN
    const ring = new Mesh(new TorusGeometry(13, 0.7, 5, 40), new MeshBasicMaterial({ color: new Color(colour).multiplyScalar(1.4), transparent: true }))
    ring.rotation.x = Math.PI / 2
    ring.position.set(x, 1, z)
    const s = new Sprite(new SpriteMaterial({ map: nodeGlows[i % 2], blending: AdditiveBlending, depthWrite: false, transparent: true, opacity: 0.8 }))
    s.scale.setScalar(74)
    s.position.set(x, 6, z)
    const from = new Vector3(0, 34, 0)
    const to = new Vector3(x, 2, z)
    const mid = from.clone().lerp(to, 0.5)
    mid.y = 60 + from.distanceTo(to) * 0.3
    const m = new ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: AdditiveBlending,
      uniforms: { time, offset: { value: i * 0.137 }, fade: { value: 0 }, tone: { value: new Color(colour) } },
      vertexShader: UV_VERTEX,
      fragmentShader: ARC_FRAGMENT,
    })
    arcs.push(m)
    network.add(ring, s, new Mesh(new TubeGeometry(new CatmullRomCurve3([from, mid, to]), 48, 0.75, 5), m))
  })

  // Confetti for a published XI.
  const CONFETTI = quality > 0 ? 260 : 120
  const paper = new InstancedMesh(new PlaneGeometry(0.05, 0.085), new MeshBasicMaterial({ side: DoubleSide }), CONFETTI)
  const bits = Array.from({ length: CONFETTI }, (_, i) => {
    paper.setColorAt(i, new Color([RUST, GREEN, CREAM, '#5b9bd5', '#d2a85a'][i % 5]))
    return { p: new Vector3(), v: new Vector3(), spin: rnd() * 9 }
  })
  paper.visible = false
  paper.frustumCulled = false
  camera.add(paper)
  let confettiT = 99
  const scrap = new Object3D()

  // ── State ───────────────────────────────────────────────────────────────────────────
  let from: ViewName = options.view ?? 'hero'
  let to: ViewName = from
  let mix = 0
  const cam = { pos: new Vector3(), look: new Vector3(), fov: 44, ball: new Vector3() }
  const goal = { pos: new Vector3(), look: new Vector3(), fov: 44, ball: new Vector3(), drift: 1 }
  const mouse = { x: 0, y: 0, sx: 0, sy: 0 }
  let play: Play | null = null
  let playMix = 0
  let isBusy = false
  let busyLevel = 0
  let talking: Speaker = null
  let cheerLevel = 0
  let waveT = 0
  let captains = 0
  let seat = 0
  const watch = new Vector3(0, 1.8, 6)
  let disposed = false
  let settled = false

  const v1 = new Vector3()
  const v2 = new Vector3()
  const place = (target: Vector3, a: [number, number, number], b: [number, number, number], t: number) =>
    target.set(MathUtils.lerp(a[0], b[0], t), MathUtils.lerp(a[1], b[1], t), MathUtils.lerp(a[2], b[2], t))

  function aim() {
    const a = VIEWS[from]
    const b = VIEWS[to]
    const t = smooth(clamp01(mix))
    const tall = camera.aspect < 0.95
    place(goal.pos, a.pos, b.pos, t)
    place(goal.look, a.look, b.look, t)
    goal.fov = MathUtils.lerp(a.fov, b.fov, t) * (tall ? 1.32 : 1)
    const [ba, bb] = tall ? [a.ballTall, b.ballTall] : [a.ball, b.ball]
    place(goal.ball, ba, bb, t)
    goal.drift = MathUtils.lerp(a.drift, b.drift, t)
    network.visible = goal.pos.y > 95
    country.visible = network.visible
    const meeting = (from === 'meeting' ? 1 - t : 0) + (to === 'meeting' ? t : 0)
    captains = from === to ? (to === 'meeting' ? 1 : 0) : meeting
    const far = clamp01((goal.pos.y - 110) / 110)
    for (const m of arcs) m.uniforms.fade.value = far
  }

  function landing(outcome: Outcome): { target: Vector3; height: number; flight: number; chaser: number } {
    // Away from the camera's seat behind the bowler, so the shot stays in view.
    const angle = (0.16 + Math.random() * 0.68) * Math.PI
    const reach = outcome === '6' ? 97 : outcome === '4' ? 71 : outcome === '2' ? 46 : outcome === '1' ? 30 : 9
    const target = new Vector3(Math.cos(angle) * reach, outcome === '6' ? 16 : 0.2, -Math.sin(angle) * reach * 0.86 + 9)
    let chaser = 1
    let best = Infinity
    fielders.forEach((f, i) => {
      if (i === 0) return
      const d = Math.hypot(FIELD[i][0] - target.x, FIELD[i][1] - target.z)
      if (d < best) {
        best = d
        chaser = i
      }
      f.position.y = 0
    })
    return {
      target,
      height: outcome === '6' ? 34 : outcome === '4' ? 4.5 : 1.6,
      flight: outcome === '6' ? 2.5 : outcome === '4' ? 1.9 : 1.5,
      chaser,
    }
  }

  const RELEASE = 1.25
  const BOUNCE = RELEASE + 0.4
  const HIT = BOUNCE + 0.26

  function resetPlay() {
    bowler.position.set(1.1, 0, -24)
    bowler.rotation.y = 0
    arm.rotation.x = 0
    batPivot.rotation.set(0.35, 0, 0)
    stumps.forEach((s, i) => {
      s.position.copy(stumpHome[i].p)
      s.rotation.copy(stumpHome[i].r)
    })
    fielders.forEach((f, i) => {
      f.position.set(FIELD[i][0], 0, FIELD[i][1])
      f.lookAt(0, 0, 8)
    })
    matchBall.visible = false
    trail.visible = false
    trailPoints.length = 0
  }
  resetPlay()

  function stepPlay(dt: number) {
    if (!play) return
    play.t += dt
    const { t, outcome, target } = play
    // The bowler's run and the turn of the arm.
    const run = clamp01(t / RELEASE)
    bowler.position.z = MathUtils.lerp(-24, -10.8, run)
    bowler.position.y = run < 1 ? Math.abs(Math.sin(t * 13)) * 0.2 : Math.max(0, 0.2 - (t - RELEASE))
    arm.rotation.x = MathUtils.lerp(-2.6, 2.5, smooth(clamp01((t - RELEASE + 0.22) / 0.36)))

    const release = v1.set(0.7, 2.9, -10.4)
    const bounce = v2.set(0.15, 0.17, 5.4)
    matchBall.visible = t > RELEASE
    if (t > RELEASE && t <= BOUNCE) {
      const k = (t - RELEASE) / (BOUNCE - RELEASE)
      matchBall.position.lerpVectors(release, bounce, k)
      matchBall.position.y = MathUtils.lerp(release.y, bounce.y, k * k)
    } else if (t > BOUNCE && t <= HIT) {
      const k = (t - BOUNCE) / (HIT - BOUNCE)
      matchBall.position.set(MathUtils.lerp(0.15, 0, k), 0.17 + Math.sin(k * 1.7) * 0.78, MathUtils.lerp(5.4, outcome === 'W' ? 10 : 9.1, k))
    } else if (t > HIT) {
      const k = clamp01((t - HIT) / play.flight)
      if (outcome === 'W') {
        matchBall.position.set(0.1 * k, Math.max(0.17, 0.9 - k * 1.6), 10 + k * 4)
        const s = t - HIT
        stumps.forEach((m, i) => {
          const side = (i - 1.2) * 0.9
          m.position.set(stumpHome[i].p.x + side * s, Math.max(0.05, stumpHome[i].p.y + s * (3.2 + i * 0.5) - 4.9 * s * s), stumpHome[i].p.z + s * (2.6 + i * 0.4))
          if (m.position.y > 0.06) m.rotation.x = stumpHome[i].r.x - s * (5 + i)
        })
      } else {
        const ease = outcome === '6' ? k : 1 - Math.pow(1 - k, 1.7)
        matchBall.position.set(target.x * ease, 0, MathUtils.lerp(9.1, target.z, ease))
        const air = outcome === '6' ? Math.sin(Math.PI * k) : Math.abs(Math.sin(Math.PI * k * 3)) * Math.pow(1 - k, 1.4)
        matchBall.position.y = 0.2 + MathUtils.lerp(0.75, target.y, k) * (outcome === '6' ? 1 : 1 - k) + play.height * air
        // The nearest fielder goes after it.
        const f = fielders[play.chaser]
        const [hx, hz] = FIELD[play.chaser]
        const run2 = smooth(clamp01((t - HIT - 0.2) / (play.flight + 0.2)))
        const stop = outcome === '6' || outcome === '4' ? 0.72 : 0.97
        const lim = Math.min(1, 65 / Math.max(1, Math.hypot(target.x, target.z)))
        f.position.set(MathUtils.lerp(hx, target.x * lim, run2 * stop), Math.abs(Math.sin(t * 12)) * 0.2 * (run2 > 0 && run2 < 1 ? 1 : 0), MathUtils.lerp(hz, target.z * lim, run2 * stop))
        f.lookAt(matchBall.position.x, 0, matchBall.position.z)
      }
    }
    // The bat comes through the line.
    const swing = clamp01((t - HIT + 0.17) / 0.34)
    batPivot.rotation.x = 0.35 + Math.sin(clamp01((t - HIT + 0.5) / 0.33) * Math.PI * 0.5) * 1.2 * (1 - swing) - smooth(swing) * 2.1
    if (t > HIT + 1.4) batPivot.rotation.x = MathUtils.lerp(-1.75, 0.35, smooth(clamp01((t - HIT - 1.4) / 0.6)))

    if (matchBall.visible) {
      trailPoints.unshift(matchBall.position.clone())
      if (trailPoints.length > TRAIL) trailPoints.pop()
      trail.visible = trailPoints.length > 2
      for (let i = 0; i < TRAIL; i++) {
        const p = trailPoints[Math.min(i, trailPoints.length - 1)]
        const q = trailPoints[Math.min(i + 1, trailPoints.length - 1)]
        p.toArray(trailPos, i * 6)
        q.toArray(trailPos, i * 6 + 3)
        const f = Math.pow(1 - i / TRAIL, 1.6)
        trailCol.set([f * 1.3, f * 0.6, f * 0.36, f * 1.2, f * 0.54, f * 0.32], i * 6)
      }
      trail.geometry.attributes.position.needsUpdate = true
      trail.geometry.attributes.color.needsUpdate = true
    }

    if (!play.called && t > HIT + (outcome === 'W' ? 0.25 : play.flight * 0.72)) {
      play.called = true
      if (outcome === '4' || outcome === '6' || outcome === 'W') {
        cheerLevel = 1
        waveT = 0.001
      }
      play.done(outcome)
    }
    if (t > HIT + play.flight + 0.9) {
      play = null
      resetPlay()
      options.onIdle?.()
    }
  }

  function draw(dt: number) {
    time.value += dt
    const now = time.value
    aim()
    stepPlay(dt)
    playMix = MathUtils.damp(playMix, play ? 1 : 0, play ? 3.4 : 2.4, dt)
    busyLevel = MathUtils.damp(busyLevel, isBusy ? 1 : 0, 2.5, dt)
    cheerLevel = MathUtils.damp(cheerLevel, 0, 0.7, dt)
    crowdMaterial.uniforms.cheer.value = cheerLevel
    if (waveT > 0) {
      waveT += dt * 2.5
      if (waveT > Math.PI * 4) waveT = 0
    }
    crowdMaterial.uniforms.wave.value = waveT
    boards.offset.x = (boards.offset.x + dt * (0.018 + busyLevel * 0.05)) % 1

    // Camera: follow the goal, look at the play when there is one, and sway a little.
    const rate = settled ? 3.2 : 1e6
    for (const k of ['pos', 'look', 'ball'] as const) {
      cam[k].x = MathUtils.damp(cam[k].x, goal[k].x, rate, dt || 1)
      cam[k].y = MathUtils.damp(cam[k].y, goal[k].y, rate, dt || 1)
      cam[k].z = MathUtils.damp(cam[k].z, goal[k].z, rate, dt || 1)
    }
    cam.fov = MathUtils.damp(cam.fov, goal.fov, rate, dt || 1)
    settled = true
    mouse.sx = MathUtils.damp(mouse.sx, mouse.x, 3, dt)
    mouse.sy = MathUtils.damp(mouse.sy, mouse.y, 3, dt)

    const reach = Math.max(1, cam.pos.length() / 50)
    const pos = v1.copy(cam.pos)
    pos.x += (Math.sin(now * 0.13) * 1.6 + mouse.sx * 2.6) * reach * goal.drift
    pos.y += (Math.sin(now * 0.19) * 0.35 - mouse.sy * 1.1) * reach * goal.drift
    const look = v2.copy(cam.look)
    if (playMix > 0.001) {
      const e = smooth(clamp01(playMix))
      // Eased, so neither the hit nor the end of a delivery makes the picture jump.
      seat = MathUtils.damp(seat, play && play.t > HIT ? 1 : play ? 0 : seat, 2.2, dt)
      const px = 2.7 + seat * 1.4
      pos.set(MathUtils.lerp(pos.x, px, e), MathUtils.lerp(pos.y, 3.7 + seat * 5, e), MathUtils.lerp(pos.z, -27.5 - seat * 7, e))
      const seen = play && matchBall.visible ? matchBall.position : null
      watch.x = MathUtils.damp(watch.x, seen ? seen.x * 0.8 : play ? 0 : watch.x, 9, dt)
      watch.y = MathUtils.damp(watch.y, seen ? 1.4 + Math.min(17, seen.y * 0.62) : play ? 1.8 : watch.y, 9, dt)
      watch.z = MathUtils.damp(watch.z, seen ? Math.max(-22, seen.z) : play ? 6 : watch.z, 9, dt)
      look.set(MathUtils.lerp(look.x, watch.x, e), MathUtils.lerp(look.y, watch.y, e), MathUtils.lerp(look.z, watch.z, e))
    }
    camera.position.copy(pos)
    camera.position.y = Math.max(1.2, camera.position.y)
    camera.lookAt(look)
    camera.fov = MathUtils.lerp(cam.fov, 33 + seat * 13, smooth(clamp01(playMix)))
    camera.updateProjectionMatrix()

    // The floating ball: placed by share of the screen, so it sits right at any size.
    const depth = cam.ball.z
    const half = Math.tan(MathUtils.degToRad(camera.fov / 2)) * depth
    heroSpin.position.set(cam.ball.x * half * camera.aspect + mouse.sx * 0.12, cam.ball.y * half - mouse.sy * 0.09 + Math.sin(now * 0.9) * 0.05, -depth)
    heroSpin.scale.setScalar(Math.max(0.0001, 1 - smooth(clamp01(playMix * 1.7))))
    heroSpin.visible = playMix < 0.6
    hero.rotation.y += dt * (0.32 + busyLevel * 3.4)
    heroSpin.rotation.x = mouse.sy * 0.35 + Math.sin(now * 0.31) * 0.16
    heroSpin.rotation.z = -mouse.sx * 0.25 + mix * 1.4
    heroSpin.rotation.y = mouse.sx * 0.5

    // The captains: the one speaking is lit and leans in.
    for (const [c, who] of [[selector, 'selector'], [challenger, 'challenger']] as const) {
      c.level = MathUtils.damp(c.level, talking === who ? 1 : talking ? 0.12 : 0.4, 4, dt)
      c.own.emissiveIntensity = 0.42 * c.level
      ;(c.pool.material as MeshBasicMaterial).opacity = 0.5 * c.level
      c.ring.scale.setScalar(1 + (talking === who ? (now * 0.8) % 1 : 0) * 0.5)
      ;(c.ring.material as MeshBasicMaterial).opacity = talking === who ? 1 - ((now * 0.8) % 1) * 0.8 : 0.5
      c.m.rotation.x = talking === who ? Math.sin(now * 3.1) * 0.05 : 0
      c.m.position.y = talking === who ? Math.abs(Math.sin(now * 3.1)) * 0.06 : 0
      // In the delivery's way otherwise.
      c.group.visible = playMix < 0.25 && captains > 0.35
    }

    // The field breathes when nothing is being bowled.
    if (!play) {
      fielders.forEach((f, i) => {
        f.position.x = FIELD[i][0] + Math.sin(now * 0.5 + i * 2.1) * 0.5
        f.position.z = FIELD[i][1] + Math.cos(now * 0.42 + i * 1.3) * 0.5
      })
    }
    const flicker = 0.74 + busyLevel * 0.2 * Math.sin(now * 7) + cheerLevel * 0.25
    lampGlows.forEach((s, i) => ((s.material as SpriteMaterial).opacity = flicker + Math.sin(now * 1.3 + i) * 0.04))

    if (confettiT < 5) {
      confettiT += dt
      const o = scrap
      bits.forEach((b, i) => {
        b.v.y -= 2.3 * dt
        b.v.multiplyScalar(1 - dt * 0.75)
        b.p.addScaledVector(b.v, dt)
        o.position.copy(b.p)
        o.rotation.set(now * b.spin, now * 2, b.spin)
        o.updateMatrix()
        paper.setMatrixAt(i, o.matrix)
      })
      paper.instanceMatrix.needsUpdate = true
      paper.visible = confettiT < 5
    }
    renderer.render(scene, camera)
  }

  // ── The loop, and staying smooth on a slow machine ──────────────────────────────────
  let frame = 0
  let last = 0
  let running = false
  let shown = true
  let covered = 0
  let shadowIn = 0
  let steps = 0
  let counted = -12 // the first frames are not typical
  let late = 0
  let halfRate = false

  /** Nothing to look at closely: the page covers the scene and the camera is at rest. */
  const calm = () => covered > 0.5 && !play && confettiT > 5 && cam.pos.distanceToSquared(goal.pos) < 0.02 * Math.max(1, goal.pos.lengthSq() / 2500)

  function tick(at: number) {
    frame = requestAnimationFrame(tick)
    const want = halfRate || calm() ? 1000 / 30 : 1000 / 60
    const gap = last ? at - last : want
    // Never faster than wanted, on any screen. 4 ms of slack for uneven timers.
    if (gap < want - 4) return
    last = at
    if (shadowIn-- <= 0 && quality > 0 && steps < 4) {
      renderer.shadowMap.needsUpdate = true
      shadowIn = play ? 0 : 5
    }
    draw(Math.min(gap / 1000, 0.05))
    // A long gap is a hidden tab or a busy computer, not a slow scene.
    if (gap > 400) return
    counted += 1
    if (counted > 0) late += gap - want
    if (counted < 24) return
    const mean = late / counted
    counted = late = 0
    if (mean > 5) slower(mean)
  }
  /** One step down in cost. None of them rebuilds a material. */
  function slower(mean: number) {
    steps += 1
    if (detail > 0.5) {
      detail *= 0.78
      fit()
    } else if (!halfRate) {
      steps = Math.max(steps, 4)
      halfRate = true
    } else if (mean > 60 && steps > 8) {
      stop()
      options.onFail?.()
    }
  }
  const start = () => {
    if (motion !== 'full' || frame || disposed || !running || !shown) return
    last = 0
    frame = requestAnimationFrame(tick)
  }
  const stop = () => {
    cancelAnimationFrame(frame)
    frame = 0
  }
  /** Without a running loop, draw once, jumping straight to the view. */
  let queued = false
  const still = () => {
    if (motion === 'full' || queued || disposed) return
    queued = true
    requestAnimationFrame(() => {
      queued = false
      if (disposed) return
      settled = false
      renderer.shadowMap.needsUpdate = true
      draw(0)
    })
  }
  function fit() {
    const most = Math.sqrt(PIXELS[quality] / (width * height))
    renderer.setPixelRatio(motion === 'full' ? Math.min(dpr, 1.6, most) * detail : Math.min(1, most))
    renderer.setSize(width, height, false)
    camera.aspect = width / height
    crowdMaterial.uniforms.scale.value = height * renderer.getPixelRatio() * 1.05
  }
  const lost = (e: Event) => {
    e.preventDefault()
    stop()
    options.onFail?.()
  }
  canvas.addEventListener('webglcontextlost', lost)

  // ── Get everything ready: compile, upload, then draw the first picture ──────────────
  options.onStep?.('light')
  await breathe()
  const hidden: Object3D[] = []
  const culled: Object3D[] = []
  scene.traverse((o) => {
    if (!o.visible) hidden.push(o)
    if (o.frustumCulled) culled.push(o)
    o.visible = true
    o.frustumCulled = false
  })
  await renderer.compileAsync(scene, camera)
  options.onStep?.('draw')
  await breathe()
  // One tiny picture of everything at once sends every mesh and texture to the GPU.
  fit()
  renderer.setViewport(0, 0, 8, 8)
  renderer.shadowMap.needsUpdate = true
  renderer.render(scene, camera)
  for (const o of hidden) o.visible = false
  for (const o of culled) o.frustumCulled = true
  fit()
  renderer.shadowMap.needsUpdate = true
  draw(0)

  return {
    start() {
      running = true
      start()
    },
    show(on) {
      shown = on
      if (on) start()
      else stop()
    },
    veil(amount) {
      covered = amount
    },
    setView(view) {
      if (motion === 'fixed') return
      // Fly from wherever the camera is now: only the goal changes.
      from = to = view
      mix = 0
      still()
    },
    blend(a, b, t) {
      if (motion === 'fixed') return
      from = a
      to = b
      mix = t
      still()
    },
    pointer(x, y) {
      mouse.x = x
      mouse.y = y
    },
    bowl(outcome) {
      if (play || motion !== 'full' || !frame) return Promise.resolve(null)
      const bag: Outcome[] = ['0', '1', '1', '2', '4', '4', '6', '6', 'W']
      const o = outcome ?? bag[Math.floor(Math.random() * bag.length)]
      resetPlay()
      seat = 0
      watch.set(0, 1.8, 6)
      return new Promise((done) => {
        play = { outcome: o, t: -0.35, ...landing(o), done, called: false }
      })
    },
    playing: () => play !== null,
    busy(on) {
      isBusy = on
    },
    speaker(who) {
      talking = who
    },
    cheer() {
      cheerLevel = 1
      waveT = 0.001
      if (motion !== 'full') return
      confettiT = 0
      bits.forEach((b, i) => {
        const side = i % 2 ? 1 : -1
        b.p.set(side * 1.7 * Math.min(1, camera.aspect), -1.3, -3.2)
        b.v.set(-side * (0.4 + Math.random() * 2.4), 2.4 + Math.random() * 2.6, -Math.random() * 1.2)
      })
    },
    resize(w, h, ratio) {
      if (!w || !h) return
      width = w
      height = h
      dpr = ratio ?? dpr
      fit()
      if (motion === 'full') draw(0) // a resized canvas is blank until it is drawn
      else still()
    },
    dispose() {
      disposed = true
      stop()
      play?.done(null)
      canvas.removeEventListener('webglcontextlost', lost)
      scene.traverse((o) => {
        const m = o as Mesh
        m.geometry?.dispose()
        for (const x of Array.isArray(m.material) ? m.material : m.material ? [m.material] : []) {
          ;(x as MeshStandardMaterial).map?.dispose()
          x.dispose()
        }
      })
      environment.dispose()
      renderer.dispose()
    },
  }
}

// ── In a worker ─────────────────────────────────────────────────────────────────────────

/** What the page sends: first `open`, then calls by name. */
export type Order =
  | { open: OffscreenCanvas; options: Omit<StadiumOptions, 'onFail' | 'onStep' | 'onIdle'> }
  | { call: Exclude<keyof Stadium, 'bowl' | 'playing'>; args: unknown[] }
  | { bowl: number; outcome?: Outcome }
/** What the worker answers. */
export type News = { step: Step } | { ready: true } | { fail: string } | { idle: true } | { bowl: number; outcome: Outcome | null }

/** Run the scene in this worker, for client.ts. */
export function serveStadium() {
  const page = self as unknown as { postMessage: (n: News) => void; onmessage: ((e: MessageEvent<Order>) => void) | null }
  let stadium: Stadium | null = null
  const waiting: Order[] = []
  const obey = (order: Order) => {
    if (!stadium || 'open' in order) return
    if ('bowl' in order) {
      void stadium.bowl(order.outcome).then((outcome) => {
        page.postMessage({ bowl: order.bowl, outcome })
        if (!outcome) page.postMessage({ idle: true })
      })
    } else (stadium[order.call] as (...a: unknown[]) => void)(...order.args)
  }
  page.onmessage = async ({ data }) => {
    if (!('open' in data)) {
      if (stadium) obey(data)
      else waiting.push(data)
      return
    }
    try {
      if (typeof requestAnimationFrame !== 'function') throw new Error('no animation frames in workers here')
      stadium = await createStadium(data.open, {
        ...data.options,
        onStep: (step) => page.postMessage({ step }),
        onFail: () => page.postMessage({ fail: 'too slow, or the graphics were lost' }),
        onIdle: () => page.postMessage({ idle: true }),
      })
      waiting.splice(0).forEach(obey)
      page.postMessage({ ready: true })
    } catch (error) {
      page.postMessage({ fail: error instanceof Error ? error.message : String(error) })
    }
  }
}
