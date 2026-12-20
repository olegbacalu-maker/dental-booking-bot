import { CONTROL, hasControl, type Room } from './move'

/* Дорожка Control по времени: колонка делится только там, где плитки совпали, в остальное время Control — кромка.
   Совпадение считается по НАРИСОВАННОЙ длине: плитка Control дотянута до читаемой высоты и задевает соседа ниже. */

/** Доля Control рядом с одной основной дорожкой там, где визиты совпали. */
export const CONTROL_SPLIT = 0.48
/** Кромка Control вне совпадений: место, куда ставить второй визит. */
export const CONTROL_EDGE_PX = 16
/** Плитка Control не ниже этого даже на 10 минут: иначе фамилию не прочесть. */
export const CONTROL_MIN_PX = 34
/** Сколько высоты плитка теряет на зазоры сверху и снизу (`Block` канвы). */
export const TILE_GAP_PX = 6

/** Край по ширине: `f·W + px`, где W — ширина колонки без полей (`100% - 8px` канвы). */
export interface LaneX { f: number; px: number }

export interface LaneBox { room: string; from: LaneX; to: LaneX }

/** Отрезок колонки по времени, `[from, to)` в минутах от полуночи; `split` — Control рядом с основной. */
export interface LaneSpan { from: number; to: number; split: boolean; lanes: LaneBox[] }

/** Плитка канвы — поля `DashBlock`, которые нужны модели. */
export interface LaneTile {
  id: number
  min: number
  dur: number
  /** Высота сервера в долях часа: в ней уже пол `canvas.FLOOR_MIN`. */
  height: number
  kind?: string
  room_id?: string
}

/** Нарисованная длина плитки и её отрезок: плитка всегда целиком в одном. */
export interface LaneTileAt { from: number; to: number; span: number }

export interface LaneModel { spans: LaneSpan[]; tiles: Map<number, LaneTileAt> }

/* `+ 0` снимает −0: иначе края у первой дорожки отличались бы от нуля при сравнении */
const x = (f: number, px: number): LaneX => ({ f: f + 0, px: px + 0 })

const lerp = (a: LaneX, b: LaneX, t: number): LaneX => x(a.f + (b.f - a.f) * t, a.px + (b.px - a.px) * t)

const NO_LANE: Room[] = [{ id: '', name: '' }]

/** Края там, где визиты совпали: каждая дорожка кабинета против Control — как 52 к 48. */
export function splitLanes(rooms: readonly Room[]): LaneBox[] {
  const list = rooms.length ? rooms : NO_LANE
  const w = list.map((r) => (r.control ? CONTROL_SPLIT / (1 - CONTROL_SPLIT) : 1))
  const sum = w.reduce((a, b) => a + b, 0)
  let at = 0
  return list.map((r, i) => {
    const from = at
    at = i === list.length - 1 ? 1 : at + w[i]! / sum
    return { room: r.id, from: x(from, 0), to: x(at, 0) }
  })
}

/** Края вне совпадений: кабинеты делят ширину без кромки, Control — кромка у правого края. */
export function edgeLanes(rooms: readonly Room[]): LaneBox[] {
  if (!hasControl(rooms)) return splitLanes(rooms)
  const m = rooms.filter((r) => !r.control).length || 1
  let k = 0
  return rooms.map((r) => {
    if (r.control) return { room: r.id, from: x(1, -CONTROL_EDGE_PX), to: x(1, 0) }
    const box = { room: r.id, from: x(k / m, (-CONTROL_EDGE_PX * k) / m),
      to: x((k + 1) / m, (-CONTROL_EDGE_PX * (k + 1)) / m) }
    k += 1
    return box
  })
}

const inControl = (t: LaneTile): boolean => t.kind !== 'note' && t.room_id === CONTROL

/** Отрезки колонки по времени и нарисованная длина плиток; `cellPx` — высота часа, от неё растёт короткий Control. */
export function controlLanes(tiles: readonly LaneTile[], rooms: readonly Room[], cellPx: number,
  day: { from: number; to: number }): LaneModel {
  const out: LaneModel = { spans: [], tiles: new Map() }
  if (day.to <= day.from) return out
  const ctl = hasControl(rooms)
  const need = ctl && cellPx > 0 ? Math.ceil(((CONTROL_MIN_PX + TILE_GAP_PX) * 60) / cellPx) : 0
  const starts = tiles.filter(inControl).map((t) => t.min)

  const ext = tiles.map((t) => {
    const real = t.min + (t.dur || 60)
    const base = t.min + Math.max(t.dur || 60, Math.round(t.height * 60))
    if (!ctl || !inControl(t)) return { t, from: t.min, to: Math.max(real, Math.min(base, day.to)) }
    /* следующую плитку Control не накрывать — как пол сервера `canvas.pos` */
    const next = Math.min(...starts.filter((s) => s >= real && s > t.min))
    return { t, from: t.min, to: Math.max(real, Math.min(Math.max(base, t.min + need), next, day.to)) }
  }).sort((a, b) => a.from - b.from || a.to - b.to)

  const split: { from: number; to: number }[] = []
  let group: { from: number; to: number; ctl: boolean } | null = null
  const close = () => {
    if (!group?.ctl) return
    const from = Math.max(group.from, day.from)
    const to = Math.min(group.to, day.to)
    const last = split[split.length - 1]
    if (last && last.to >= from) last.to = Math.max(last.to, to)
    else if (to > from) split.push({ from, to })
  }
  for (const e of ext) {
    if (group && e.from < group.to) {
      group.to = Math.max(group.to, e.to)
      group.ctl ||= ctl && inControl(e.t)
    } else {
      close()
      group = { from: e.from, to: e.to, ctl: ctl && inControl(e.t) }
    }
  }
  close()

  const edge = edgeLanes(rooms)
  const lanes = splitLanes(rooms)
  let at = day.from
  for (const s of split) {
    if (s.from > at) out.spans.push({ from: at, to: s.from, split: false, lanes: edge })
    out.spans.push({ from: s.from, to: s.to, split: true, lanes })
    at = s.to
  }
  if (at < day.to) out.spans.push({ from: at, to: day.to, split: false, lanes: edge })

  for (const e of ext) {
    const span = spanAt(out.spans, Math.min(Math.max(e.from, day.from), day.to - 1))
    out.tiles.set(e.t.id, { from: e.from, to: e.to, span })
  }
  return out
}

/** Отрезок под минутой; `-1` — вне дня колонки. */
export function spanAt(spans: readonly LaneSpan[], min: number): number {
  return spans.findIndex((s) => min >= s.from && min < s.to)
}

/** Дорожка под координатой `px` от левого края W; правее последней — последняя. */
export function laneAtX(span: LaneSpan, px: number, w: number): number {
  const i = span.lanes.findIndex((l) => px < l.to.f * w + l.to.px)
  return i < 0 ? span.lanes.length - 1 : i
}

const before = (a: LaneX, b: LaneX) => a.f < b.f || (a.f === b.f && a.px <= b.px)

/** Пока место дорожки `lane` из отрезка `i` остаётся в той же дорожке: соседние отрезки, где она не у́же. */
export function reach(spans: readonly LaneSpan[], i: number, lane: number): { from: number; to: number } {
  const box = spans[i]!.lanes[lane]!
  const holds = (s: LaneSpan | undefined) => {
    const l = s?.lanes[lane]
    return !!l && before(l.from, box.from) && before(box.to, l.to)
  }
  let a = i, b = i
  while (holds(spans[a - 1])) a--
  while (holds(spans[b + 1])) b++
  return { from: spans[a]!.from, to: spans[b]!.to }
}

/** Место плитки по `col`/`of` сервера (`canvas._lane_places`: дорожка × одновременные в ней). */
export function tileBox(span: LaneSpan, col: number, of: number): { from: LaneX; to: LaneX } {
  const n = span.lanes.length
  const per = Math.max(1, Math.round(of / n))
  const i = Math.min(n - 1, Math.floor(col / per))
  const j = col - i * per
  const lane = span.lanes[i]!
  return { from: lerp(lane.from, lane.to, j / per), to: lerp(lane.from, lane.to, (j + 1) / per) }
}

/** Весь день одним делением: на время переноса дорожка Control видна целиком. */
export function wholeSpan(rooms: readonly Room[], day: { from: number; to: number }): LaneSpan {
  return { from: day.from, to: day.to, split: true, lanes: splitLanes(rooms) }
}

/** Место в колонке канвы: края по W = `100% - 8px`, поля 4 px, у плитки — зазор 2 px справа. */
export function laneCss(box: { from: LaneX; to: LaneX }, gap = 2): { left: string; width: string } {
  const { from: a, to: b } = box
  return {
    left: `calc(${a.f}*(100% - 8px) + ${a.px + 4}px)`,
    width: `calc(${b.f - a.f}*(100% - 8px) + ${b.px - a.px - gap}px)`,
  }
}

/** Рамка свободного отрезка в ячейке — те же края переменными (`panel.css` › `.gcol[data-ctl] .gcell`). */
export function laneVars(box: { from: LaneX; to: LaneX }): Record<string, number> {
  return { '--fl': box.from.f, '--flp': box.from.px, '--fr': 1 - box.to.f, '--frp': -box.to.px }
}

/** Дорожка под точкой ячейки: `x` — от левого края колонки, `w` — её ширина. */
export function laneAtCol(span: LaneSpan, x: number, w: number): number {
  return laneAtX(span, x - 4, w - 8)
}

export const isControlLane = (box: LaneBox | undefined): boolean => box?.room === CONTROL
