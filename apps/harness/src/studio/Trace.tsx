import { useEffect, useRef, useState } from 'react'
import {useMemo} from 'react'

export const cases = [
  {
    id: 'JsBEAT1',
    zh: '茉莉',
    en: 'Jasmine',
    latin: 'Jasminum sambac',
    ref: 'UJH94663.1',
    type: 'protein',
    color: 0,
  },
  {
    id: 'PhCFAT',
    zh: '矮牵牛',
    en: 'Petunia',
    latin: 'Petunia hybrida',
    ref: 'DQ767969',
    type: 'nuccore',
    color: 1,
  },
  { id: 'DBAT', zh: '红豆杉属', en: 'Yew', latin: 'Taxus', ref: 'AF193765', type: 'nuccore', color: 2 },
].map(item => ({ ...item, source: 'https://www.ncbi.nlm.nih.gov/'+item.type+'/'+item.ref }))
export type View = { angle: number; tilt: number; zoom: number }
export const initialView: View = { angle: -0.48, tilt: 0.22, zoom: 1 }
const palettes = [
  [
    [21, 68, 86],
    [12, 132, 127],
    [75, 179, 147],
    [232, 166, 66],
  ],
  [
    [56, 55, 109],
    [101, 97, 174],
    [178, 143, 211],
    [225, 155, 126],
  ],
  [
    [122, 60, 45],
    [205, 97, 65],
    [234, 166, 87],
    [94, 141, 120],
  ],
]
// A smoothed C-alpha trace, never a reconstructed full-atom model.
function prepare(list: number[][]) {
  const mid = [0, 1, 2].map((k) => list.reduce((sum, p) => sum + p[k], 0) / list.length)
  const pts = list.map((p) => p.map((x, k) => x - mid[k]))
  const at = (i: number) => pts[Math.min(pts.length - 1, Math.max(0, i))]
  const samples: number[][] = []
  for (let i = 0; i < list.length - 1; i++) {
    const a = at(i - 1),
      b = at(i),
      c = at(i + 1),
      d = at(i + 2)
    for (let j = 0; j < 4; j++) {
      const t = j / 4
      samples.push(
        b.map(
          (v, k) =>
            v +
            0.5 *
              t *
              (c[k] - a[k] + t * (2 * a[k] - 5 * v + 4 * c[k] - d[k] + t * (3 * v - 3 * c[k] + d[k] - a[k]))),
        ),
      )
    }
  }
  samples.push(at(list.length - 1))
  return { samples, radius: Math.max(...samples.map((p) => Math.hypot(...p))) }
}
function draw(el: HTMLCanvasElement, geometry: ReturnType<typeof prepare>, view: View) {
  const { samples, radius } = geometry
  const ctx = el.getContext('2d')
  if (!ctx || !el.clientWidth || !el.clientHeight) return
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  const w = Math.round(el.clientWidth * dpr),
    h = Math.round(el.clientHeight * dpr)
  if (el.width !== w || el.height !== h) {
    el.width = w
    el.height = h
  }
  ctx.clearRect(0, 0, w, h)
  const { angle, tilt, zoom } = view
  const scale = ((Math.min(w, h) * 0.52) / radius) * zoom,
    cs = Math.cos(angle),
    sn = Math.sin(angle),
    ct = Math.cos(tilt),
    st = Math.sin(tilt)
  const project = samples.map(([x, y, z]) => {
    const z1 = z * cs - x * sn
    return [
      (x * cs + z * sn) * scale + w * 0.5,
      (y * ct - z1 * st) * scale + h * 0.5,
      (y * st + z1 * ct) / radius,
    ]
  })
  const order = project
    .slice(1)
    .map((p, i) => [i, (p[2] + project[i][2]) * 0.5])
    .sort((a, b) => a[1] - b[1])
  ctx.lineCap = 'round'
  const colors = palettes[0]
  for (const [i, z] of order) {
    const [x, y] = project[i],
      [u, v] = project[i + 1]
    const k = (i / (project.length - 1)) * 3,
      part = Math.floor(k),
      mix = k - part
    const shade = 0.93 + z * 0.24
    const rgb = colors[part].map((val, c) =>
      Math.round((val * (1 - mix) + colors[part + 1][c] * mix) * shade),
    )
    const thick = Math.max(1.5, scale * (2.6 + z * .55))
    const stroke = (width: number, col: string, offset = 0) => {
      ctx.lineWidth = width
      ctx.strokeStyle = col
      ctx.beginPath()
      ctx.moveTo(x, y + offset)
      ctx.lineTo(u, v + offset)
      ctx.stroke()
    }
    const paint = (factor: number) => 'rgb(' + rgb.map((q) => Math.round(q * factor)).join(',') + ')'
    stroke(thick, paint(0.87))
    stroke(thick * 0.81, paint(1.03), -thick * 0.09)
  }
}
export function Trace({
  points,
  view,
  onView,
  label,
}: {
  points: number[][]
  view?: View
  onView?: (view: View) => void
  label: string
}) {
  const geometry = useMemo(()=>prepare(points),[points])
  const canvas = useRef<HTMLCanvasElement>(null)
  const [local, setLocal] = useState(initialView)
  const current = view ?? local
  const change = onView ?? setLocal
  useEffect(() => {
    const el = canvas.current!
    const redraw = () => draw(el, geometry, current)
    const observer = new ResizeObserver(redraw)
    observer.observe(el)
    redraw()
    return () => observer.disconnect()
  }, [geometry, current])
  const last = useRef([0, 0])
  return (
    <canvas
      ref={canvas}
      className="trace"
      aria-label={label}
      tabIndex={onView ? 0 : -1}
      onKeyDown={(e) => {
        const i = ['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown'].indexOf(e.key)
        if (i < 0) return
        e.preventDefault()
        change({
          ...current,
          angle: current.angle + [0.18, -0.18, 0, 0][i],
          tilt: current.tilt + [0, 0, 0.18, -0.18][i],
        })
      }}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId)
        last.current = [e.clientX, e.clientY]
      }}
      onPointerMove={(e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
        change({
          ...current,
          angle: current.angle + (e.clientX - last.current[0]) * 0.012,
          tilt: current.tilt + (e.clientY - last.current[1]) * 0.012,
        })
        last.current = [e.clientX, e.clientY]
      }}
    />
  )
}
