import type { PlacedTooth, Vec3 } from './arch'
import type { Cls } from './toothGeometry'

/* Постановка зуба: tip к мезиальной (по Andrews, смягчён), torque (кривая Уилсона) и шейка к корню — вершины в одну
   окклюзионную плоскость. Поворот вокруг середины шейки; мезиальная у сетки — всегда −x: зеркала 2 и 4 верны сами. */

interface PoseSpec { tip: number; torque: number; extra: number }

const UPPER: Record<Cls, PoseSpec> = {
  incisor_c: { tip: 2, torque: 7, extra: -0.2 },
  incisor_l: { tip: 3, torque: 6, extra: 0.7 },
  canine: { tip: 4, torque: 3, extra: 0 },
  premolar: { tip: 1, torque: -4, extra: 0.1 },
  molar: { tip: 2, torque: -7, extra: 0 },
}
const LOWER: Record<Cls, PoseSpec> = {
  incisor_c: { tip: 1, torque: 4, extra: 0 },
  incisor_l: { tip: 1, torque: 4, extra: 0 },
  canine: { tip: 3, torque: -3, extra: 0.2 },
  premolar: { tip: 1, torque: -7, extra: 0.7 },
  molar: { tip: 1, torque: -12, extra: 0 },
}

const rad = (d: number): number => (d * Math.PI) / 180

/** Добавочный torque, градусы (+ — коронка к щеке/губе): поверх `posed` с torque b — то же место, что torque b + Δ. */
export function torqued(p: PlacedTooth, deg: number): PlacedTooth {
  if (!deg) return p
  // квадранты 2 и 4 зеркальные: поворот в базисе зуба идёт в мире в другую сторону
  const a = (p.mirror ? -1 : 1) * rad(deg)
  const k = p.xAxis
  const c = Math.cos(a)
  const s = Math.sin(a)
  const rot = (v: Vec3): Vec3 => {
    const d = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
    const cr: Vec3 = [k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0]]
    return [v[0] * c + cr[0] * s + k[0] * d * (1 - c), v[1] * c + cr[1] * s + k[1] * d * (1 - c), v[2] * c + cr[2] * s + k[2] * d * (1 - c)]
  }
  return { ...p, yAxis: rot(p.yAxis), zAxis: rot(p.zAxis) }
}

/** Место зуба с наклоном и сдвигом шейки. `tip` — вершина этой коронки над
 *  шейкой, `tipRef` — у первого моляра той же челюсти (он остаётся на месте). */
export function posed(p: PlacedTooth, cls: Cls, upper: boolean, tip: number, tipRef: number): PlacedTooth {
  const spec = (upper ? UPPER : LOWER)[cls]
  const a = rad(spec.tip)
  const b = rad(spec.torque)
  const ex: Vec3 = [Math.cos(a), Math.sin(a), 0]
  const ey: Vec3 = [-Math.sin(a) * Math.cos(b), Math.cos(a) * Math.cos(b), Math.sin(b)]
  const ez: Vec3 = [Math.sin(a) * Math.sin(b), -Math.cos(a) * Math.sin(b), Math.cos(b)]
  const B = (v: Vec3): Vec3 => [
    p.xAxis[0] * v[0] + p.yAxis[0] * v[1] + p.zAxis[0] * v[2],
    p.xAxis[1] * v[0] + p.yAxis[1] * v[1] + p.zAxis[1] * v[2],
    p.xAxis[2] * v[0] + p.yAxis[2] * v[1] + p.zAxis[2] * v[2],
  ]
  // к корню — против окклюзионной оси; выше эталона не больше чем на 2,5 мм: своя модель моляра на ~2 мм ниже
  // формулы, по которой стоит плоскость, а коронка-обломок не должна подлетать к плоскости
  const shift = Math.max(-2.5, tip - tipRef + spec.extra)
  const position: Vec3 = [
    p.position[0] - p.yAxis[0] * shift,
    p.position[1] - p.yAxis[1] * shift,
    p.position[2] - p.yAxis[2] * shift,
  ]
  return { ...p, position, xAxis: B(ex), yAxis: B(ey), zAxis: B(ez) }
}
